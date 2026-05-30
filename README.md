# Crypto Mean-Reversion Bot — Public Track Record

> **Status**: Paper trading (sandbox mode)  
> **Strategy**: Statistical mean-reversion on 5m crypto candles  
> **Assets**: SOL-USD, ETH-USD, DOGE-USD  
> **Started**: 2026-05-30

## Strategy

When an asset's price deviates >2 standard deviations from its 10-candle SMA, enter in the direction of mean reversion (short if above +2z, long if below -2z). Exit when z-score reverts toward 0, or after 25 minutes, or at 3% stop-loss.

## Cumulative Performance (30-Day Backtest)

| Metric | Value |
|--------|-------|
| Total Trades | 2,396 |
| Win Rate | 60.5% |
| Gross PnL | +$219.10 |
| Avg per Trade | +$0.09 |
| Sharpe (ann) | ~22 |
| Max Drawdown | -$118 |

## Live Track Record

Daily reports are auto-generated in `reports/` while paper trading.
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
