#!/usr/bin/env python3
"""Print the ready AssetFeed Sentiment Index of one coin on one UTC day from index_assetfeed.parquet.

usage: python3 daily_index.py --index index_assetfeed.parquet --coin BTC --day 2026-12-15
"""
from __future__ import annotations

import argparse
import json
import sys

import pandas as pd

from common import load_index


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--index", required=True)
    ap.add_argument("--coin", default="BTC")
    ap.add_argument("--day", default="2026-12-15")
    args = ap.parse_args()
    index = load_index(args.index)
    coin = args.coin.upper()
    day = pd.Timestamp(args.day, tz="UTC").floor("D")
    row = index[(index["coin"] == coin) & (index["date"] == day)]
    value = None if row.empty or pd.isna(row["value"].iloc[0]) else float(row["value"].iloc[0])
    print(json.dumps({
        "coin": coin, "day": day.date().isoformat(), "index": value,
        "why": None if value is not None else "no value for the day (too few posts or not in the downloaded window)",
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
