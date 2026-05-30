"""
Multi-Asset Mean-Reversion Bot

Strategy:
  - Scan configured assets every 5 minutes
  - Compute price z-score vs rolling SMA
  - Enter LONG when z-score <= -entry_z (price oversold)
  - Enter SHORT when z-score >= +entry_z (price overbought)
  - Exit when z-score reverts to exit_z, or after max_hold_minutes, or stop-loss
  - Max 3 concurrent positions across different assets

Backtest-proven config (Apr 25 - May 25, 2026):
  - lookback: 10 candles
  - entry_z: 2.0
  - exit_z: 0.0
  - stop_loss_pct: 3%
  - max_hold: 25 minutes (5 candles)
  - risk_per_trade: 5% of balance
"""

from __future__ import annotations

import signal
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd

from .config import Settings
from .exchange_client import ExchangeClient
from .logger import logger
from .portfolio_manager import PortfolioManager
from .report_generator import ReportGenerator
from .risk_management import RiskManager
from .utils import utc_now


class MeanReversionBot:
    """Production mean-reversion bot for multi-asset crypto trading."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.client = ExchangeClient(settings)
        self.risk = RiskManager(settings)
        self.portfolio = PortfolioManager(settings)
        self.reporter = ReportGenerator(settings)
        self._active_positions: dict[str, dict] = {}  # product_id -> position
        self._stopped = False

        signal.signal(signal.SIGINT, self._handle_signal)
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, self._handle_signal)

        logger.info(
            "MeanReversionBot initialized | sandbox=%s | products=%s",
            settings.sandbox,
            settings.products,
        )

    def _handle_signal(self, signum, _frame) -> None:
        logger.info("Received signal %s – shutting down gracefully", signum)
        self._stopped = True

    def _get_balance(self) -> Decimal:
        """Get USD balance from exchange or default."""
        try:
            return self.client.get_account_balance("USD")
        except Exception as exc:
            logger.warning("Failed to get balance: %s", exc)
            return Decimal("10000")

    def _fetch_candles(self, product_id: str, lookback: int = 20) -> pd.DataFrame:
        """Fetch recent candles for a product."""
        try:
            df = self.client.get_candles(
                product_id=product_id,
                granularity="FIVE_MINUTE",
            )
            if len(df) < lookback:
                logger.warning("Only %d candles for %s (need %d)", len(df), product_id, lookback)
            return df
        except Exception as exc:
            logger.error("Failed to fetch candles for %s: %s", product_id, exc)
            return pd.DataFrame()

    def _compute_zscore(self, df: pd.DataFrame, lookback: int = 10) -> float | None:
        """Compute current price z-score."""
        if len(df) < lookback + 1:
            return None
        past = df.iloc[-lookback - 1 : -1]  # everything except current candle
        current = df.iloc[-1]
        sma = past["close"].mean()
        std = past["close"].std() + 1e-9
        z = (current["close"] - sma) / std
        return float(z)

    def _check_exits(self, balance: Decimal) -> list[dict]:
        """Evaluate exits for active positions."""
        exits = []
        sl_pct = float(self.settings.stop_loss_pct)
        max_hold = getattr(self.settings, "mr_max_hold_minutes", 25)

        for pid, pos in list(self._active_positions.items()):
            df = self._fetch_candles(pid)
            if df.empty or len(df) < 2:
                continue

            current = df.iloc[-1]
            cur_close = float(current["close"])
            cur_low = float(current["low"])
            cur_high = float(current["high"])

            # Compute current z-score for exit condition
            z = self._compute_zscore(df)
            if z is None:
                continue

            exited = False
            exit_price = cur_close
            exit_reason = ""

            # Stop loss
            if pos["side"] == "LONG":
                stop = pos["entry_price"] * (1 - sl_pct)
                if cur_low <= stop:
                    exit_price = stop
                    exit_reason = "stop_loss"
                    exited = True
            else:  # SHORT
                stop = pos["entry_price"] * (1 + sl_pct)
                if cur_high >= stop:
                    exit_price = stop
                    exit_reason = "stop_loss"
                    exited = True

            # Reversion exit
            if not exited:
                exit_z = getattr(self.settings, "mr_exit_z", 0.0)
                if pos["side"] == "LONG" and z >= -exit_z:
                    exit_price = cur_close
                    exit_reason = "reversion"
                    exited = True
                elif pos["side"] == "SHORT" and z <= exit_z:
                    exit_price = cur_close
                    exit_reason = "reversion"
                    exited = True

            # Time limit
            if not exited:
                elapsed = (utc_now() - pos["entry_time"]).total_seconds() / 60
                if elapsed >= max_hold:
                    exit_price = cur_close
                    exit_reason = "time_limit"
                    exited = True

            if exited:
                if pos["side"] == "LONG":
                    pnl = pos["size"] * (exit_price - pos["entry_price"])
                else:
                    pnl = pos["size"] * (pos["entry_price"] - exit_price)

                trade = {
                    "timestamp": utc_now().isoformat(),
                    "product_id": pid,
                    "side": "SELL" if pos["side"] == "LONG" else "COVER",
                    "size": str(pos["size"]),
                    "entry_price": str(pos["entry_price"]),
                    "exit_price": str(exit_price),
                    "paper": True,
                    "pnl": str(pnl),
                    "confidence": str(pos.get("entry_z", 0)),
                    "probs": f'{{"exit_reason": "{exit_reason}", "entry_z": {pos.get("entry_z", 0)}}}',
                }
                self.risk.log_trade(trade)
                exits.append(trade)
                del self._active_positions[pid]

                logger.info(
                    "EXIT %s @ %.4f | reason=%s | pnl=$%.2f | held %.1fm",
                    pid, exit_price, exit_reason, pnl,
                    (utc_now() - pos["entry_time"]).total_seconds() / 60,
                )

        return exits

    def _scan_and_enter(self, balance: Decimal) -> list[dict]:
        """Scan products for mean-reversion signals and enter positions."""
        entries = []
        entry_z = getattr(self.settings, "mr_entry_z", 2.0)
        lookback = getattr(self.settings, "mr_lookback", 10)
        max_positions = self.settings.max_open_trades
        risk_pct = getattr(self.settings, "mr_risk_per_trade", Decimal("0.05"))

        # Skip if at max positions
        if len(self._active_positions) >= max_positions:
            return entries

        # Score each asset
        candidates = []
        for pid in self.settings.products:
            if pid in self._active_positions:
                continue

            df = self._fetch_candles(pid, lookback + 1)
            z = self._compute_zscore(df, lookback)
            if z is None:
                continue

            # Signal strength = abs(z) - entry_z (how far beyond threshold)
            signal_strength = abs(z) - entry_z
            if signal_strength > 0:
                side = "LONG" if z < -entry_z else "SHORT"
                candidates.append({
                    "product_id": pid,
                    "side": side,
                    "zscore": z,
                    "strength": signal_strength,
                    "price": float(df.iloc[-1]["close"]),
                })

        if not candidates:
            return entries

        # Sort by strongest signal, take top N
        candidates.sort(key=lambda x: x["strength"], reverse=True)
        slots = max_positions - len(self._active_positions)

        for c in candidates[:slots]:
            pid = c["product_id"]
            price = Decimal(str(c["price"]))
            if price <= 0:
                continue

            # Compute position size
            risk_amount = balance * risk_pct
            size = float(risk_amount) / float(price)

            # Record position
            self._active_positions[pid] = {
                "side": c["side"],
                "entry_time": utc_now(),
                "entry_price": float(price),
                "size": size,
                "entry_z": c["zscore"],
            }

            trade = {
                "timestamp": utc_now().isoformat(),
                "product_id": pid,
                "side": "BUY" if c["side"] == "LONG" else "SELL",
                "size": str(size),
                "entry_price": str(price),
                "paper": True,
                "pnl": "0",
                "confidence": str(abs(c["zscore"])),
                "probs": f'{{"zscore": {c["zscore"]}, "lookback": {lookback}}}',
            }
            self.risk.log_trade(trade)
            entries.append(trade)

            logger.info(
                "ENTER %s %s @ %.4f | z=%.2f | size=%.6f | risk=$%.2f",
                c["side"], pid, float(price), c["zscore"], size, float(risk_amount),
            )

        return entries

    def run_cycle(self) -> dict:
        """Single bot cycle: check exits, scan for entries."""
        balance = self._get_balance()
        exits = self._check_exits(balance)
        entries = self._scan_and_enter(balance)

        return {
            "timestamp": utc_now().isoformat(),
            "balance": str(balance),
            "active_positions": len(self._active_positions),
            "exits": len(exits),
            "entries": len(entries),
            "positions": list(self._active_positions.keys()),
        }

    def run(self) -> None:
        """Main loop - runs until interrupted. Generates daily reports at 00:00 UTC."""
        interval = self.settings.poll_interval_seconds
        logger.info("MeanReversionBot started | interval=%ss | products=%s", interval, self.settings.products)
        
        last_report_date = ""
        cycles = 0

        while not self._stopped:
            try:
                result = self.run_cycle()
                cycles += 1
                logger.info(
                    "Cycle %d complete | active=%d | entries=%d | exits=%d | balance=%s",
                    cycles, result["active_positions"], result["entries"], result["exits"], result["balance"],
                )
                
                # Generate daily report at midnight UTC
                current_date = utc_now().strftime("%Y-%m-%d")
                if current_date != last_report_date and cycles > 1:
                    try:
                        report_path = self.reporter.generate_daily_report()
                        tweet_path = self.reporter.generate_summary_tweet()
                        logger.info(
                            "Daily report generated | report=%s | tweet=%s",
                            report_path, tweet_path,
                        )
                        last_report_date = current_date
                    except Exception as exc:
                        logger.warning("Failed to generate daily report: %s", exc)
                        
            except Exception as exc:
                logger.exception("Cycle error: %s", exc)

            # Sleep until next interval
            for _ in range(interval):
                if self._stopped:
                    break
                time.sleep(1)

        logger.info("MeanReversionBot shut down gracefully")
