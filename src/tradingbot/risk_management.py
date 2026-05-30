"""Risk controls: position sizing, stop-losses, daily loss limits."""

import sqlite3
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from .config import Settings
from .logger import logger


class RiskManager:
    """Monitors and enforces risk rules using an local SQLite log."""

    def __init__(self, settings: Settings, db_path: str | None = None):
        self.settings = settings
        self.db_path = db_path or settings.db_path
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS positions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    product_id TEXT NOT NULL,
                    side TEXT NOT NULL,
                    size TEXT NOT NULL,
                    entry_price TEXT NOT NULL,
                    open_time TEXT NOT NULL,
                    exit_price TEXT,
                    close_time TEXT,
                    pnl TEXT,
                    status TEXT NOT NULL DEFAULT 'open'
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    product_id TEXT NOT NULL,
                    side TEXT NOT NULL,
                    size TEXT NOT NULL,
                    entry_price TEXT,
                    exit_price TEXT,
                    paper INTEGER NOT NULL DEFAULT 1,
                    pnl TEXT,
                    confidence TEXT,
                    probs TEXT
                )
            """)
            conn.commit()

    def compute_position_size(
        self,
        balance: Decimal,
        price: Decimal,
        signal_strength: float = 1.0,
    ) -> Decimal:
        """Compute capped position size scaled by signal strength."""
        if price <= 0:
            logger.warning("Price is zero or negative – returning zero size")
            return Decimal("0")
        base_size = balance * self.settings.trade_size_pct_of_balance
        scale = Decimal(str(min(max(signal_strength, 0.5), 2.0)))
        size = base_size * scale / price  # base units (BTC, ETH, etc.)
        return size.quantize(Decimal("0.000001"))

    def check_stop_loss(
        self,
        entry_price: Decimal,
        current_price: Decimal,
        side: str,
    ) -> bool:
        """Return True if stop-loss was breached."""
        if side.upper() == "BUY":
            return current_price <= entry_price * (Decimal(1) - self.settings.stop_loss_pct)
        # SELL (short) side check would flip sign – not implemented
        return False

    def check_daily_loss_limit(self) -> bool:
        """Return True if we have hit the max allowable daily loss."""
        daily_pnl = self.get_daily_pnl()
        limit = self.settings.max_daily_loss_pct
        return daily_pnl < -limit

    def can_open_new_trade(self) -> bool:
        """True if under max_open_trades and daily loss limit not hit."""
        if self.check_daily_loss_limit():
            logger.warning("Daily loss limit hit – no new trades")
            return False
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM positions WHERE status = 'open'"
            ).fetchone()
            open_trades = row[0] if row else 0
        return open_trades < self.settings.max_open_trades

    def log_trade(self, trade: dict) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO trades (timestamp, product_id, side, size, entry_price, paper, pnl, confidence, probs)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trade.get("timestamp", datetime.now(timezone.utc).isoformat()),
                    trade.get("product_id", self.settings.product_id),
                    trade.get("side", "BUY"),
                    str(trade.get("size", "0")),
                    str(trade.get("entry_price", "0")),
                    1 if self.settings.sandbox else 0,
                    str(trade.get("pnl", "0")),
                    str(trade.get("confidence", "0")),
                    str(trade.get("probs", "{}")),
                ),
            )
            conn.commit()

    def get_daily_pnl(self) -> Decimal:
        """Sum pnl for today."""
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(pnl), 0) FROM trades WHERE DATE(timestamp) = ?",
                (today,),
            ).fetchone()
        return Decimal(str(row[0])) if row and row[0] else Decimal("0")
