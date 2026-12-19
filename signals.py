#!/usr/bin/env python3
"""Cross-section of one formation (midnight UTC at the end of --day) from the ready AssetFeed index.

For every coin with the index value on the day, computes raw z over the previous 30 available index days and the
smoothed signal z (mean of raw z over the day and previous 2 calendar days); requires a price at the formation.
Ranks by smoothed z descending (ties by name): top ceil(n * 0.20) long, bottom floor(n * 0.20) short with no sign
filter, once at least 8 coins qualify. Equal weights within each leg in backtest.py.

usage: python3 signals.py --index index_assetfeed.parquet --prices prices_1h.parquet --day 2026-12-15
"""
from __future__ import annotations

import argparse
import json
import math
import sys

import pandas as pd

from common import (BOTTOM_FRACTION, DAY, MIN_COINS, SMOOTH_DAYS, TOP_FRACTION, load_index, load_prices,
                    series_by_coin, smoothed_zscore)


def signals(index, px, universe, day):
    formation = day + DAY
    by_coin = series_by_coin(index)
    cross = {}
    for coin, symbol in universe.items():
        result = smoothed_zscore(by_coin.get(coin, {}), day)
        if result is None:
            continue
        r, _why = result
        has_price = formation in px.index and symbol in px.columns and not pd.isna(px.at[formation, symbol])
        if r is not None and has_price:
            cross[coin] = r
    ranked = sorted(cross.items(), key=lambda kv: (-kv[1]["z"], kv[0]))
    n = len(ranked)
    is_sorted = n >= MIN_COINS
    top_size = math.ceil(n * TOP_FRACTION) if is_sorted else 0
    bottom_size = math.floor(n * BOTTOM_FRACTION) if is_sorted else 0
    rows = []
    for rank, (coin, r) in enumerate(ranked, start=1):
        side = "long" if rank <= top_size else "short" if rank > n - bottom_size else "none"
        rows.append({"rank": rank, "coin": coin, "side": side, **r, "price_at_formation": float(px.at[formation, universe[coin]])})
    return {
        "index_day": day.date().isoformat(), "formation_utc": formation.isoformat(),
        "rule": f"rank by smoothed z (mean of raw z over day and previous {SMOOTH_DAYS - 1} calendar days) descending, ties by name; top ceil(n*0.20) long, bottom floor(n*0.20) short, no sign filter",
        "coins_with_z": n, "sorted": is_sorted, "top_size": top_size, "bottom_size": bottom_size,
        "long": [r["coin"] for r in rows if r["side"] == "long"],
        "short": [r["coin"] for r in rows if r["side"] == "short"],
        "cross_section": rows,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--index", required=True)
    ap.add_argument("--prices", required=True)
    ap.add_argument("--day", default="2026-12-15")
    args = ap.parse_args()
    px, universe = load_prices(args.prices)
    index = load_index(args.index)
    day = pd.Timestamp(args.day, tz="UTC").floor("D")
    print(json.dumps(signals(index, px, universe, day), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
