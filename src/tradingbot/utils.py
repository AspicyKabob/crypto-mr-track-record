"""Utility helpers used across the project."""

from datetime import datetime, timezone
from functools import wraps
from typing import Callable

from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from .logger import logger


# Central UTC clock – swap in tests for determinism
_utc_now_func: Callable[[], datetime] = lambda: datetime.now(timezone.utc)


def utc_now() -> datetime:
    return _utc_now_func()


def floor_timestamp(ts: datetime, granularity_seconds: int) -> datetime:
    """Floor a UTC timestamp to the start of the current candle window."""
    epoch = ts.replace(tzinfo=timezone.utc).timestamp()
    floored_epoch = (epoch // granularity_seconds) * granularity_seconds
    return datetime.fromtimestamp(floored_epoch, tz=timezone.utc)


def retry_on_rate_limit(max_retries: int = 5, backoff_factor: float = 1.5):
    """Decorator that retries on HTTP 429 or 5xx using exponential backoff."""
    return retry(
        wait=wait_exponential(multiplier=backoff_factor, min=1, max=10),
        stop=stop_after_attempt(max_retries),
        retry=retry_if_exception_type((ConnectionError, TimeoutError, OSError)),
        before_sleep=lambda retry_state: logger.warning(
            "Retrying after error: %s (attempt %s/%s)",
            retry_state.outcome.exception(),
            retry_state.attempt_number,
            max_retries,
        ),
    )
