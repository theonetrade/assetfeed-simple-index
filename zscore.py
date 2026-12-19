#!/usr/bin/env python3
"""The smoothed z-score of one coin's ready AssetFeed Sentiment Index on one UTC day.

Raw z of a day = (index - mu) / sigma, mu/sigma (ddof=1) over the previous Z_WINDOW available index days strictly before
the day (defined once Z_MIN_DAYS days exist). The signal z is the average of the raw z values of the day and the previous
SMOOTH_DAYS-1 calendar days (the day itself must have a raw z; missing previous days are skipped).

usage: python3 zscore.py --index index_assetfeed.parquet --coin BTC --day 2026-12-15
"""
from __future__ import annotations

import argparse
import json
import sys

import pandas as pd

from common import SMOOTH_DAYS, Z_MIN_DAYS, Z_WINDOW, load_index, series_by_coin, smoothed_zscore


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--index", required=True)
    ap.add_argument("--coin", default="BTC")
    ap.add_argument("--day", default="2026-12-15")
    args = ap.parse_args()
    index = load_index(args.index)
    coin = args.coin.upper()
    day = pd.Timestamp(args.day, tz="UTC").floor("D")
    result, why = smoothed_zscore(series_by_coin(index).get(coin, {}), day)
    output = {
        "coin": coin, "day": day.date().isoformat(),
        "rule": f"raw z = (index - mu) / sigma over the previous {Z_WINDOW} available index days strictly before the day "
                f"(ddof=1; at least {Z_MIN_DAYS} days); signal z = mean of raw z over the day and previous {SMOOTH_DAYS - 1} calendar days",
    }
    output.update(result if result else {"z": None, "why": why})
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
