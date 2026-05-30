"""Production runner for the Mean-Reversion Bot."""
import sys
sys.path.insert(0, r"C:\Users\tyeva\OneDrive\Desktop\tradingbot\src")

from tradingbot.config import get_settings
from tradingbot.logger import setup_logger
from tradingbot.mean_reversion_bot import MeanReversionBot

setup_logger()
settings = get_settings()

# Force sandbox unless explicitly disabled
settings.sandbox = True

# Default to profitable mean-reversion portfolio if not configured
if not settings.products:
    settings.products = ["BTC-USD", "ETH-USD", "DOGE-USD", "SOL-USD", "XRP-USD"]

bot = MeanReversionBot(settings)
bot.run()
