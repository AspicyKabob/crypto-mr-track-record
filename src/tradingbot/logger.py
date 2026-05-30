"""Structured logging setup via loguru."""

import sys
from pathlib import Path

from loguru import logger

from .config import get_settings


def setup_logger() -> None:
    """Configure loguru with console sink and optional file rotation."""
    settings = get_settings()
    logger.remove()
    logger.add(
        sys.stdout,
        level=settings.log_level,
        format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {name}:{function}:{line} | {message}",
    )
    log_dir = Path("logs")
    log_dir.mkdir(parents=True, exist_ok=True)
    logger.add(
        log_dir / "tradingbot.log",
        rotation="10 MB",
        retention="14 days",
        level=settings.log_level,
        serialize=True,  # JSON lines for structured logging
    )
    logger.info("Logger initialized")
