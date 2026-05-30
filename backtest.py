"""
Mean-Reversion Backtest — validate strategy config changes offline.

Usage:
    python backtest.py

Fetches historical data from Coinbase public API or uses cached CSVs.
"""
import sys
sys.path.insert(0, r"C:\Users\tyeva\OneDrive\Desktop\tradingbot\src")

import numpy as np
import pandas as pd
import requests

from tradingbot.config import Settings


def fetch_candles(product_id: str, days: int = 30) -> pd.DataFrame:
    """Fetch 5m candles from Coinbase public API."""
    from datetime import datetime, timedelta, timezone
    
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    all_candles = []
    
    chunk_end = end
    while chunk_end > start:
        chunk_start = max(chunk_end - timedelta(days=1), start)
        url = f"https://api.exchange.coinbase.com/products/{product_id}/candles"
        params = {
            "start": chunk_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end": chunk_end.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "granularity": 300,
        }
        try:
            resp = requests.get(url, params=params, timeout=30)
            resp.raise_for_status()
            candles = resp.json()
            all_candles.extend(candles)
        except Exception as exc:
            print(f"Fetch error for {product_id}: {exc}")
            break
        chunk_end = chunk_start
    
    if not all_candles:
        raise RuntimeError(f"No data fetched for {product_id}")
    
    df = pd.DataFrame(all_candles, columns=["time", "low", "high", "open", "close", "volume"])
    df["start"] = pd.to_datetime(df["time"], unit="s", utc=True)
    df = df.sort_values("start").drop_duplicates("start").reset_index(drop=True)
    return df[["start", "open", "high", "low", "close", "volume"]]


def run_backtest(df: pd.DataFrame, lookback=10, entry_z=2.0, exit_z=0.0, stop_pct=0.03, max_hold=5, risk_pct=0.05) -> dict:
    """Run mean-reversion backtest on single asset."""
    df = df.copy()
    df["sma"] = df["close"].rolling(lookback).mean()
    df["std"] = df["close"].rolling(lookback).std()
    df["zscore"] = (df["close"] - df["sma"]) / (df["std"] + 1e-9)
    
    balance = 10000.0
    positions = []
    trades = []
    equity = [balance]
    
    for i in range(lookback, len(df)):
        cur_time = df["start"].iloc[i]
        cur_close = float(df["close"].iloc[i])
        cur_low = float(df["low"].iloc[i])
        cur_high = float(df["high"].iloc[i])
        cur_z = float(df["zscore"].iloc[i])
        
        exited = []
        for pos in positions:
            if pos["side"] == "LONG":
                stop = pos["entry_price"] * (1 - stop_pct)
                if cur_low <= stop:
                    pnl = pos["size"] * (stop - pos["entry_price"])
                    balance += pnl
                    trades.append({"side": pos["side"], "pnl": pnl, "reason": "stop_loss"})
                    exited.append(pos)
                    continue
            else:
                stop = pos["entry_price"] * (1 + stop_pct)
                if cur_high >= stop:
                    pnl = pos["size"] * (pos["entry_price"] - stop)
                    balance += pnl
                    trades.append({"side": pos["side"], "pnl": pnl, "reason": "stop_loss"})
                    exited.append(pos)
                    continue
            
            if pos["side"] == "LONG" and cur_z >= -exit_z:
                pnl = pos["size"] * (cur_close - pos["entry_price"])
                balance += pnl
                trades.append({"side": pos["side"], "pnl": pnl, "reason": "reversion"})
                exited.append(pos)
            elif pos["side"] == "SHORT" and cur_z <= exit_z:
                pnl = pos["size"] * (pos["entry_price"] - cur_close)
                balance += pnl
                trades.append({"side": pos["side"], "pnl": pnl, "reason": "reversion"})
                exited.append(pos)
            
            elapsed = (cur_time - pos["entry_time"]).total_seconds() / 60
            if elapsed >= max_hold * 5:
                if pos["side"] == "LONG":
                    pnl = pos["size"] * (cur_close - pos["entry_price"])
                else:
                    pnl = pos["size"] * (pos["entry_price"] - cur_close)
                balance += pnl
                trades.append({"side": pos["side"], "pnl": pnl, "reason": "time_limit"})
                exited.append(pos)
        
        for pos in exited:
            if pos in positions:
                positions.remove(pos)
        equity.append(balance)
        
        if len(positions) == 0:
            risk_amount = balance * risk_pct
            if cur_z <= -entry_z:
                positions.append({
                    "side": "LONG", "entry_time": cur_time, "entry_price": cur_close,
                    "size": risk_amount / cur_close, "entry_z": cur_z,
                })
            elif cur_z >= entry_z:
                positions.append({
                    "side": "SHORT", "entry_time": cur_time, "entry_price": cur_close,
                    "size": risk_amount / cur_close, "entry_z": cur_z,
                })
    
    for pos in positions:
        fp = float(df["close"].iloc[-1])
        if pos["side"] == "LONG":
            pnl = pos["size"] * (fp - pos["entry_price"])
        else:
            pnl = pos["size"] * (pos["entry_price"] - fp)
        balance += pnl
        trades.append({"side": pos["side"], "pnl": pnl, "reason": "end"})
    equity.append(balance)
    
    pnls = np.array([t["pnl"] for t in trades])
    eq = np.array(equity)
    return {
        "trades": len(trades), "win_rate": float(np.mean(pnls > 0)) if len(pnls) else 0,
        "total_pnl": float(np.sum(pnls)), "avg_pnl": float(np.mean(pnls)) if len(pnls) else 0,
        "sharpe": float(np.mean(pnls) / (np.std(pnls) + 1e-9) * np.sqrt(288 * 365)) if len(pnls) else 0,
        "max_dd": float(np.min(eq - np.maximum.accumulate(eq))), "final": balance,
    }


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--asset", default="DOGE-USD", help="Asset to backtest")
    parser.add_argument("--days", type=int, default=30, help="Days of history")
    parser.add_argument("--lookback", type=int, default=10)
    parser.add_argument("--entry-z", type=float, default=2.0)
    parser.add_argument("--exit-z", type=float, default=0.0)
    parser.add_argument("--stop", type=float, default=0.03)
    parser.add_argument("--hold", type=int, default=5, help="Max hold in candles")
    parser.add_argument("--risk", type=float, default=0.05)
    args = parser.parse_args()
    
    print(f"Fetching {args.days} days of {args.asset} data...")
    df = fetch_candles(args.asset, args.days)
    print(f"Got {len(df)} candles")
    
    result = run_backtest(df, args.lookback, args.entry_z, args.exit_z, args.stop, args.hold, args.risk)
    
    print(f"\n{'='*60}")
    print(f"BACKTEST: {args.asset}")
    print(f"Config: lookback={args.lookback} entry_z={args.entry_z} exit_z={args.exit_z} stop={args.stop:.0%} hold={args.hold*5}m")
    print(f"{'='*60}")
    print(f"Trades:     {result['trades']}")
    print(f"Win rate:   {result['win_rate']:.1%}")
    print(f"Total PnL:  ${result['total_pnl']:,.2f}")
    print(f"Avg/trade:  ${result['avg_pnl']:,.2f}")
    print(f"Sharpe:     {result['sharpe']:.2f}")
    print(f"Max DD:     ${result['max_dd']:,.2f}")
    print(f"Final:      ${result['final']:,.2f}")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
