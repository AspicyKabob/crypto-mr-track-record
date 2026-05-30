"""Coinbase Advanced Trade REST client wrapper."""

from decimal import Decimal
from typing import Optional

import pandas as pd
from coinbase.rest import RESTClient

from .config import Settings
from .logger import logger
from .utils import retry_on_rate_limit


# Map numeric seconds to Coinbase SDK granularity strings
GRANULARITY_MAP = {
    60: "ONE_MINUTE",
    300: "FIVE_MINUTE",
    900: "FIFTEEN_MINUTE",
    3600: "ONE_HOUR",
    21600: "SIX_HOUR",
    86400: "ONE_DAY",
}


def _to_granularity_str(seconds: int) -> str:
    """Convert numeric seconds to Coinbase SDK granularity string."""
    return GRANULARITY_MAP.get(seconds, "FIVE_MINUTE")


class ExchangeClient:
    """Wraps coinbase-advanced-py REST client with rate-limit resilience."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self._client = RESTClient(
            api_key=settings.api_key_name,
            api_secret=settings.api_private_key,
        )
        logger.info("ExchangeClient initialized for %s", settings.product_id)

    def _paginate_candles(
        self,
        product_id: str,
        start: str,
        end: str,
        granularity: str,
        limit: int,
    ) -> list[dict]:
        all_candles: list[dict] = []
        cursor: Optional[str] = None
        while True:
            logger.debug("Fetching candles page cursor=%s", cursor)
            resp = self._client.get_candles(
                product_id=product_id,
                start=start,
                end=end,
                granularity=granularity,
                limit=limit,
                cursor=cursor,
            )
            candles = getattr(resp, "candles", None) or []
            if not candles:
                break
            all_candles.extend([c.to_dict() if hasattr(c, "to_dict") else c for c in candles])
            has_next = getattr(resp, "has_next", False)
            next_cursor = getattr(resp, "cursor", None)
            cursor = has_next and next_cursor
            if not cursor:
                break
        return all_candles

    @retry_on_rate_limit(max_retries=5, backoff_factor=1.5)
    def get_candles(
        self,
        product_id: str | None = None,
        start: str | None = None,
        end: str | None = None,
        granularity: str | None = None,
    ) -> pd.DataFrame:
        product_id = product_id or self.settings.product_id
        # Convert numeric seconds to Coinbase SDK string (e.g. 300 = "FIVE_MINUTE")
        if granularity is None:
            granularity = _to_granularity_str(self.settings.granularity_seconds)
        elif granularity.isdigit():
            granularity = _to_granularity_str(int(granularity))
        limit = self.settings.candle_limit_per_request

        raw = self._paginate_candles(
            product_id=product_id,
            start=start or "",
            end=end or "",
            granularity=granularity,
            limit=limit,
        )
        df = pd.DataFrame(raw)
        if df.empty:
            return pd.DataFrame(columns=["start", "low", "high", "open", "close", "volume"])

        for col in ["start", "low", "high", "open", "close", "volume"]:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")
        df["start"] = pd.to_datetime(df["start"], unit="s", utc=True)
        df.sort_values("start", inplace=True)
        df.reset_index(drop=True, inplace=True)
        return df

    @retry_on_rate_limit(max_retries=3, backoff_factor=2.0)
    def get_account_balance(self, currency: str) -> Decimal:
        """Return available balance for a given currency."""
        accounts = self._client.get_accounts()
        if hasattr(accounts, "accounts"):
            for a in accounts.accounts:
                if getattr(a, "currency", None) == currency:
                    bal = getattr(a, "available_balance", {})
                    if isinstance(bal, dict):
                        return Decimal(bal.get("value", "0"))
                    return Decimal(str(bal))
        for a in accounts.get("accounts", []):
            if a.get("currency") == currency:
                return Decimal(a.get("available_balance", {}).get("value", "0"))
        return Decimal("0")

    @retry_on_rate_limit(max_retries=3, backoff_factor=2.0)
    def place_market_order(
        self,
        product_id: str,
        side: str,
        quote_size: Decimal | None = None,
        base_size: Decimal | None = None,
    ) -> dict:
        """Place a market order on Coinbase Advanced Trade."""
        size_map: dict[str, str] = {}
        if quote_size is not None:
            size_map["quote_size"] = str(quote_size)
        if base_size is not None:
            size_map["base_size"] = str(base_size)

        resp = self._client.create_order(
            client_order_id=f"{product_id}-{side}-{pd.Timestamp.utcnow().isoformat()}",
            product_id=product_id,
            side=side.upper(),
            order_configuration={"market_market_ioc": size_map},
        )
        logger.info("Placed %s market order on %s: %s", side, product_id, resp.get("order_id"))
        return resp

    @retry_on_rate_limit(max_retries=3, backoff_factor=2.0)
    def get_product_ticker(self, product_id: str | None = None) -> dict:
        """Get latest ticker for a product.

        Returns a plain dict with at least a 'price' key so callers don't need
        to handle SDK return-type differences (raw dict vs response object).
        """
        raw = self._client.get_product(product_id=product_id or self.settings.product_id)
        if isinstance(raw, dict):
            return raw
        price = getattr(raw, "price", None) or getattr(raw, "prices", {}).get("price", None)
        return {"price": str(price) if price is not None else "0"}
