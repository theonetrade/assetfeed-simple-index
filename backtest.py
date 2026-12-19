#!/usr/bin/env python3
"""Backtest of the ready-index example: periodic cross-sectional long/short book.

Rules (same as signals.py):
  - I(coin, day) is the ready AssetFeed Sentiment Index 0..100 from get_chart_data kind=index (null days skipped);
  - raw z of a day = (I - mu) / sigma over the previous Z_WINDOW=30 available days strictly before the day (ddof=1),
    defined once Z_MIN_DAYS=20 days exist;
  - signal z = mean of raw z over the day and the previous SMOOTH_DAYS-1=2 calendar days (the day itself must have a
    raw z; missing previous days are skipped);
  - every REBALANCE_DAYS=7 calendar days rank coins by the smoothed z (ties by name): top ceil(n*0.20) long, bottom
    floor(n*0.20) short, without a sign filter, when at least MIN_COINS=8 coins have z and a price at the formation;
    equal weights within each leg, one unit per leg; between rebalances weights stay unchanged;
  - entries/exits at the 00:00 UTC close over the next day's log return; fee FEE_BPS=10 per side on turnover
    (sum of |weight change|).

Prints a JSON summary; --out writes the daily book to CSV. This is an example of the mechanics only, not a promise of
any result: outcomes depend on the data, period and fees.

usage: python3 backtest.py --index index_assetfeed.parquet --prices prices_1h.parquet [--fee-bps 10] [--out daily.csv]
"""
from __future__ import annotations

import argparse
import json
import math
import sys

import numpy as np
import pandas as pd

from common import (BOTTOM_FRACTION, DAY, FEE_BPS, MIN_COINS, REBALANCE_DAYS, SMOOTH_DAYS, TOP_FRACTION, Z_MIN_DAYS,
                    Z_WINDOW, load_index, load_prices)


def build_z(values, days, coins):
    """Raw z matrix and smoothed signal z matrix (mean of raw z over SMOOTH_DAYS calendar days, current day required)."""
    raw = np.full(values.shape, np.nan, dtype=float)
    for j in range(len(coins)):
        for k in range(len(days)):
            current = values[k, j]
            if np.isnan(current):
                continue
            history_idx = np.flatnonzero(~np.isnan(values[:k, j]))
            if len(history_idx) < Z_MIN_DAYS:
                continue
            hist = values[history_idx[-Z_WINDOW:], j]
            mu, sigma = float(hist.mean()), float(hist.std(ddof=1))
            if sigma > 0:
                raw[k, j] = float((current - mu) / sigma)
    smoothed = np.full(values.shape, np.nan, dtype=float)
    for j in range(len(coins)):
        for k in range(len(days)):
            if np.isnan(raw[k, j]):
                continue
            vals = [raw[k - offset, j] for offset in range(SMOOTH_DAYS) if k - offset >= 0 and not np.isnan(raw[k - offset, j])]
            smoothed[k, j] = float(np.mean(vals))
    return raw, smoothed


def z_cross_section(smoothed, raw, values, day_idx, coins):
    out = {}
    for j, coin in enumerate(coins):
        if np.isnan(smoothed[day_idx, j]) or np.isnan(values[day_idx, j]):
            continue
        out[coin] = {"z": float(smoothed[day_idx, j]), "raw_z": float(raw[day_idx, j]), "index": float(values[day_idx, j])}
    return out


def backtest(index, px, universe, fee_bps=FEE_BPS):
    coins = sorted(universe)
    coin_idx = {c: i for i, c in enumerate(coins)}
    symbols = [universe[c] for c in coins]

    start_day = min(index["date"].min(), px.index.min().floor("D"))
    end_day = max(index["date"].max(), px.index.max().floor("D"))
    days = pd.date_range(start_day, end_day, freq="D", tz="UTC")
    day_idx = {d: i for i, d in enumerate(days)}
    values = np.full((len(days), len(coins)), np.nan, dtype=float)
    for row in index.itertuples(index=False):
        j = coin_idx.get(row.coin)
        if j is not None and not pd.isna(row.value):
            values[day_idx[row.date], j] = float(row.value)
    raw_z, smoothed_z = build_z(values, days, coins)

    formations = pd.date_range(index["date"].min() + DAY, px.index.max().floor("D"), freq="D", tz="UTC")
    weights_prev = np.zeros(len(coins), dtype=float)
    last_rebalance = None
    rows = []
    rebalances = 0

    for e in formations:
        if e not in px.index:
            continue
        e_next = e + DAY
        if e_next not in px.index:
            continue
        d = e - DAY
        k = day_idx.get(d)
        if k is None:
            continue
        z = z_cross_section(smoothed_z, raw_z, values, k, coins)
        price_e = px.loc[e]
        price_next = px.loc[e_next]
        eligible = [c for c, r in z.items()
                    if not pd.isna(price_e.get(universe[c])) and not pd.isna(price_next.get(universe[c]))]
        eligible.sort(key=lambda c: (-z[c]["z"], c))

        due = last_rebalance is None or (e - last_rebalance).days >= REBALANCE_DAYS
        if due:
            if len(eligible) >= MIN_COINS:
                n = len(eligible)
                top_size = math.ceil(n * TOP_FRACTION)
                bottom_size = math.floor(n * BOTTOM_FRACTION)
                top = eligible[:top_size]
                bottom = eligible[n - bottom_size:] if bottom_size else []
                w = np.zeros(len(coins), dtype=float)
                if top:
                    w[[coin_idx[c] for c in top]] = 1.0 / len(top)
                if bottom:
                    w[[coin_idx[c] for c in bottom]] = -1.0 / len(bottom)
                last_rebalance = e
                rebalances += 1
                weights = w
            else:
                if last_rebalance is None and weights_prev.sum() == 0:
                    continue
                weights = weights_prev
        else:
            weights = weights_prev

        rr = np.zeros(len(coins), dtype=float)
        for j, symbol in enumerate(symbols):
            if weights[j] != 0 and not pd.isna(price_e.get(symbol)) and not pd.isna(price_next.get(symbol)):
                rr[j] = math.log(float(price_next[symbol]) / float(price_e[symbol]))
        gross = float(np.dot(weights, rr)) * 1e4
        turnover = float(np.abs(weights - weights_prev).sum())
        net = gross - turnover * fee_bps
        if np.any(weights != 0):
            rows.append({
                "date": e.isoformat(), "long_count": int((weights > 0).sum()), "short_count": int((weights < 0).sum()),
                "gross_bps": gross, "turnover": turnover, "net_bps": net,
                "long": [c for c in coins if weights[coin_idx[c]] > 0], "short": [c for c in coins if weights[coin_idx[c]] < 0],
            })
        weights_prev = weights

    daily = pd.DataFrame(rows)
    if daily.empty:
        return {"formations": 0, "rebalances": 0, "active_days": 0, "fee_bps_per_side": fee_bps}, daily
    gross_mean = float(daily["gross_bps"].mean())
    turnover_mean = float(daily["turnover"].mean())
    net_mean = float(daily["net_bps"].mean())
    summary = {
        "formations": len(daily),
        "rebalances": rebalances,
        "first_formation": daily["date"].iloc[0],
        "last_formation": daily["date"].iloc[-1],
        "active_days": int(len(daily)),
        "coins_long_mean": round(float(daily["long_count"].mean()), 1),
        "coins_short_mean": round(float(daily["short_count"].mean()), 1),
        "book_gross_bps_per_day": round(gross_mean, 2),
        "turnover_per_day": round(turnover_mean, 2),
        "break_even_fee_bps": round(gross_mean / turnover_mean, 2) if turnover_mean > 0 else None,
        "book_net_bps_per_day": round(net_mean, 2),
        "book_cumulative_net_pct": round(float(daily["net_bps"].sum()) / 100, 2),
        "fee_bps_per_side": fee_bps,
    }
    return summary, daily


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--index", required=True)
    ap.add_argument("--prices", required=True)
    ap.add_argument("--fee-bps", type=float, default=FEE_BPS, help="fee per side on turnover")
    ap.add_argument("--out", help="write daily book rows to this CSV")
    args = ap.parse_args()

    px, universe = load_prices(args.prices)
    index = load_index(args.index)
    summary, daily = backtest(index, px, universe, fee_bps=args.fee_bps)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.out:
        daily.to_csv(args.out, index=False)
        print(f"daily book written to {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
