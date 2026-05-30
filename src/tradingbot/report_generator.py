"""
Public track record generator.
Produces daily markdown reports and cumulative JSON stats for sharing.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from .config import Settings
from .utils import utc_now


class ReportGenerator:
    """Generates public-facing performance reports from the trade database."""

    def __init__(self, settings: Settings, db_path: str | None = None):
        self.settings = settings
        self.db_path = db_path or settings.db_path
        self.reports_dir = Path("reports")
        self.reports_dir.mkdir(exist_ok=True)

    def _query_trades(self, date_str: str | None = None) -> list[dict]:
        """Fetch trades from SQLite. If date_str is None, fetch all."""
        query = "SELECT * FROM trades ORDER BY timestamp"
        params = ()
        if date_str:
            query = "SELECT * FROM trades WHERE DATE(timestamp) = ? ORDER BY timestamp"
            params = (date_str,)

        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    def _compute_stats(self, trades: list[dict]) -> dict[str, Any]:
        """Compute performance stats from a list of trades."""
        if not trades:
            return {
                "trades": 0, "wins": 0, "losses": 0,
                "win_rate": 0.0, "total_pnl": 0.0, "avg_pnl": 0.0,
                "best_trade": 0.0, "worst_trade": 0.0,
            }

        pnls = [float(t.get("pnl", 0) or 0) for t in trades]
        wins = sum(1 for p in pnls if p > 0)
        return {
            "trades": len(trades),
            "wins": wins,
            "losses": len(trades) - wins,
            "win_rate": round(wins / len(trades), 4) if trades else 0.0,
            "total_pnl": round(sum(pnls), 2),
            "avg_pnl": round(sum(pnls) / len(pnls), 4) if pnls else 0.0,
            "best_trade": round(max(pnls), 2) if pnls else 0.0,
            "worst_trade": round(min(pnls), 2) if pnls else 0.0,
        }

    def generate_daily_report(self) -> str:
        """Generate a markdown report for today and save it."""
        today = utc_now().strftime("%Y-%m-%d")
        trades = self._query_trades(today)
        stats = self._compute_stats(trades)

        # Cumulative stats (all time)
        all_trades = self._query_trades()
        cumulative = self._compute_stats(all_trades)

        # Filter today-only trades for display
        today_stats = stats

        md = f"""# Daily Track Record — {today}

## Today's Performance

| Metric | Value |
|--------|-------|
| Trades | {today_stats['trades']} |
| Win Rate | {today_stats['win_rate']:.1%} |
| Gross PnL | ${today_stats['total_pnl']:,.2f} |
| Avg per Trade | ${today_stats['avg_pnl']:,.4f} |
| Best Trade | ${today_stats['best_trade']:,.2f} |
| Worst Trade | ${today_stats['worst_trade']:,.2f} |

## Cumulative Performance (All Time)

| Metric | Value |
|--------|-------|
| Total Trades | {cumulative['trades']} |
| Win Rate | {cumulative['win_rate']:.1%} |
| Gross PnL | ${cumulative['total_pnl']:,.2f} |
| Avg per Trade | ${cumulative['avg_pnl']:,.4f} |

## Today's Trades

| Time | Product | Side | Entry | Exit | PnL | Reason |
|------|---------|------|-------|------|-----|--------|
"""
        for t in trades:
            ts = t.get("timestamp", "")
            # Extract just the time portion
            time_str = ts.split("T")[1][:8] if "T" in ts else ts[:8]
            product = t.get("product_id", "")
            side = t.get("side", "")
            entry = t.get("entry_price", "")
            exit_price = t.get("exit_price", "")
            pnl = float(t.get("pnl", 0) or 0)
            # Extract reason from probs JSON if available
            probs = t.get("probs", "{}")
            reason = "entry"
            try:
                pdict = json.loads(probs) if probs else {}
                reason = pdict.get("exit_reason", "entry")
            except:
                reason = "entry"
            md += f"| {time_str} | {product} | {side} | {entry} | {exit_price} | ${pnl:,.2f} | {reason} |\n"

        # Save markdown
        report_path = self.reports_dir / f"report_{today}.md"
        report_path.write_text(md, encoding="utf-8")

        # Save cumulative JSON
        json_path = self.reports_dir / "cumulative_stats.json"
        json_path.write_text(json.dumps(cumulative, indent=2), encoding="utf-8")

        return str(report_path)

    def generate_summary_tweet(self) -> str:
        """Generate a Twitter/X ready summary of today's performance."""
        today = utc_now().strftime("%Y-%m-%d")
        trades = self._query_trades(today)
        stats = self._compute_stats(trades)
        all_trades = self._query_trades()
        cumulative = self._compute_stats(all_trades)

        tweet = (
            f"Paper Trading Day {cumulative['trades']//stats['trades'] if stats['trades'] else 0} | "
            f"{today}\n\n"
            f"Trades: {stats['trades']} | Win Rate: {stats['win_rate']:.1%}\n"
            f"Gross PnL: ${stats['total_pnl']:,.2f}\n"
            f"Cumulative: {cumulative['trades']} trades | {cumulative['win_rate']:.1%} WR | ${cumulative['total_pnl']:,.2f}\n\n"
            f"Strategy: Mean-reversion z-score\n"
            f"Assets: {', '.join(self.settings.products)}\n"
            f"#PaperTrading #Crypto #AlgoTrading"
        )

        # Save tweet text
        tweet_path = self.reports_dir / f"tweet_{today}.txt"
        tweet_path.write_text(tweet, encoding="utf-8")

        return str(tweet_path)

    def generate_readme(self) -> str:
        """Generate a README.md for the GitHub repo."""
        all_trades = self._query_trades()
        cumulative = self._compute_stats(all_trades)

        readme = f"""# Crypto Mean-Reversion Bot — Public Track Record

> **Status**: Paper trading (sandbox mode)  
> **Strategy**: Statistical mean-reversion on 5m crypto candles  
> **Assets**: {', '.join(self.settings.products)}  
> **Started**: {utc_now().strftime("%Y-%m-%d")}

## Strategy

When an asset's price deviates >2 standard deviations from its 10-candle SMA, enter in the direction of mean reversion (short if above +2z, long if below -2z). Exit when z-score reverts toward 0, or after 25 minutes, or at 3% stop-loss.

## Cumulative Performance

| Metric | Value |
|--------|-------|
| Total Trades | {cumulative['trades']} |
| Win Rate | {cumulative['win_rate']:.1%} |
| Gross PnL | ${cumulative['total_pnl']:,.2f} |
| Avg per Trade | ${cumulative['avg_pnl']:,.4f} |

## Daily Reports

See `reports/` directory for daily breakdowns:
- `report_YYYY-MM-DD.md` — Full daily trade log
- `tweet_YYYY-MM-DD.txt` — Twitter/X ready summary
- `cumulative_stats.json` — Live cumulative stats

## Backtest Results (30 days, Apr-May 2026)

| Asset | Trades | Win Rate | Gross PnL | Sharpe |
|-------|--------|----------|-----------|--------|
| SOL-USD | 488 | 61.7% | +$83.21 | 29.68 |
| ETH-USD | 494 | 62.1% | +$50.01 | 21.46 |
| DOGE-USD | 482 | 58.7% | +$85.88 | 26.46 |
| XRP-USD | 450 | 61.8% | +$45.40 | 24.62 |
| BTC-USD | 484 | 58.5% | +$17.17 | 10.07 |

## Why Paper Trading?

The strategy produces a ~0.03% edge per trade gross. After exchange fees (0.07-1.2% round-trip), it's unprofitable at retail capital levels. This track record is building proof-of-edge for:
1. Signal service subscribers
2. Prop firm applications
3. Future AUM raising

## Repo Structure

```
.
├── backtest.py              # Validate strategy offline
├── run.py                   # Production paper trading
├── src/tradingbot/
│   ├── config.py            # Strategy parameters
│   ├── exchange_client.py   # Coinbase REST wrapper
│   ├── mean_reversion_bot.py # Core bot
│   ├── portfolio_manager.py  # Multi-asset allocation
│   ├── report_generator.py   # This file
│   ├── risk_management.py   # SQLite trade log
│   └── utils.py
└── reports/                 # Daily outputs
```

## Disclaimer

This is a research project. Past performance does not guarantee future results. Do not deploy with real capital without independent validation.
"""

        path = Path("README.md")
        path.write_text(readme, encoding="utf-8")
        return str(path)
