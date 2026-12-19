#!/usr/bin/env python3
"""Shared constants and helpers for the ready-index example.

Uses the AssetFeed Sentiment Index of one coin per day (0 = very bearish, 100 = very bullish) from the Market Data API:
  - daily valuation day D is known at the formation midnight UTC at the end of D and enters the calculation for later days;
  - z = (I - mu) / sigma over the previous Z_WINDOW available (non-null) index days strictly before the day,
    mu and sigma with ddof=1, defined once at least Z_MIN_DAYS days exist;
  - every REBALANCE_DAYS calendar days rank coins by z: top TOP_FRACTION long, bottom BOTTOM_FRACTION short,
    equal weights within each leg, one unit of capital per leg, fee FEE_BPS per side on turnover.
"""
from __future__ import annotations

import re

import pandas as pd

Z_WINDOW = 30
Z_MIN_DAYS = 20
SMOOTH_DAYS = 3
TOP_FRACTION = 0.20
BOTTOM_FRACTION = 0.20
REBALANCE_DAYS = 7
FEE_BPS = 10.0
MIN_COINS = 8
DAY = pd.Timedelta(days=1)


def load_index(path):
    """Read index_assetfeed.parquet with columns date, coin, value."""
    frame = pd.read_parquet(path)
    missing = {"date", "coin", "value"} - set(frame.columns)
    if missing:
        raise SystemExit(f"index file lacks columns: {sorted(missing)}")
    frame = frame.copy()
    frame["date"] = pd.to_datetime(frame["date"], utc=True).dt.floor("D")
    frame["coin"] = frame["coin"].astype(str).str.upper()
    frame["value"] = pd.to_numeric(frame["value"], errors="coerce")
    return frame


def load_prices(path):
    """Read hourly closes (ts, symbol, close) and return (ts x ticker pivot, {ticker: symbol})."""
    prices = pd.read_parquet(path)
    missing = {"ts", "symbol", "close"} - set(prices.columns)
    if missing:
        raise SystemExit(f"prices file lacks columns: {sorted(missing)}")
    prices = prices.copy()
    prices["ts"] = pd.to_datetime(prices["ts"], utc=True)
    px = prices.pivot(index="ts", columns="symbol", values="close").sort_index()
    return px, {ticker(s): s for s in px.columns}


def ticker(symbol):
    """BTCUSDT -> BTC: the coin tag the index uses."""
    return re.sub(r"-?(USDT|USDC|USD|BUSD)$", "", symbol, flags=re.I).upper()


def series_by_coin(index):
    """coin -> {day -> value}, dropping null index days (days without enough posts)."""
    out = {}
    for coin, group in index.dropna(subset=["value"]).groupby("coin", sort=False):
        out[coin] = {day: float(value) for day, value in zip(group["date"], group["value"])}
    return out


def zscore_for_day(index_of_coin, day):
    """Raw z of day against the coin's previous Z_WINDOW available index days strictly before the day."""
    if day not in index_of_coin:
        return None, "no index value for the day (maybe too few posts)"
    history = sorted(d for d in index_of_coin if d < day)[-Z_WINDOW:]
    if len(history) < Z_MIN_DAYS:
        return None, f"only {len(history)} index days before the day, {Z_MIN_DAYS} needed"
    values = pd.Series([index_of_coin[d] for d in history])
    mu, sigma = float(values.mean()), float(values.std(ddof=1))
    if not sigma > 0:
        return None, "sigma is zero"
    index = index_of_coin[day]
    return {
        "index": index, "mu": mu, "sigma": sigma, "z": (index - mu) / sigma,
        "history_days": len(history),
        "history": [{"day": d.date().isoformat(), "value": index_of_coin[d]} for d in history],
    }, None


def smoothed_zscore(index_of_coin, day):
    """Signal z: mean of raw z over day and the previous SMOOTH_DAYS-1 calendar days (requires the day's own raw z)."""
    raws = []
    current = None
    for offset in range(SMOOTH_DAYS):
        d = day - pd.Timedelta(days=offset)
        result, why = zscore_for_day(index_of_coin, d)
        if offset == 0:
            if result is None:
                return None, why
            current = result
        if result is not None:
            raws.append(result["z"])
    return {
        "raw_z": current["z"], "z": float(sum(raws) / len(raws)), "smooth_days": len(raws),
        "raw_z_values": raws, **{k: current[k] for k in ("index", "mu", "sigma", "history_days", "history")},
    }, None
