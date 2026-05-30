"""Pydantic-based application settings for the Mean-Reversion Bot."""

from decimal import Decimal
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuration for the multi-asset mean-reversion trading bot."""

    # Coinbase CDP API
    api_key_name: str
    api_private_key: str
    sandbox: bool = True

    # Trading products
    product_id: str = "BTC-USD"
    products: list[str] = []

    @property
    def active_products(self) -> list[str]:
        """Return list of products to trade."""
        return self.products if self.products else [self.product_id]

    # Mean-Reversion Strategy Parameters
    mr_lookback: int = 10  # candles for z-score rolling window
    mr_entry_z: float = 2.0  # z-score threshold to enter
    mr_exit_z: float = 0.0  # z-score level to exit (reversion target)
    mr_max_hold_minutes: int = 25  # max time to hold a position
    mr_risk_per_trade: Decimal = Decimal("0.05")  # % of balance per trade

    # Risk Management
    stop_loss_pct: Decimal = Decimal("0.03")
    max_daily_loss_pct: Decimal = Decimal("0.05")
    trade_size_pct_of_balance: Decimal = Decimal("0.05")
    max_open_trades: int = 3

    # Data & Logging
    db_path: str = "data/trades.db"
    log_level: str = "INFO"
    poll_interval_seconds: int = 300
    candle_limit_per_request: int = 300
    candle_cache_dir: str = "data/candles"
    commission_pct: float = 0.001
    slippage_pct: float = 0.0005

    # Portfolio
    max_portfolio_risk_pct: Decimal = Decimal("0.15")
    single_pair_max_risk_pct: Decimal = Decimal("0.10")
    cross_correlation_lookback: int = 100
    max_correlated_pairs: int = 3

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


_settings: Settings | None = None


def get_settings() -> Settings:
    """Singleton accessor for Settings."""
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
