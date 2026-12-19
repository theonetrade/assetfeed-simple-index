#!/usr/bin/env python3
"""Fetch the ready AssetFeed Sentiment Index per coin and save index_assetfeed.parquet.

Calls GET /api/v2/get_chart_data?class=<class>&identifier=<id>&kind=index&days=<days> for every entity you pass.
The answer is a daily series [{date, value}] in 0..100; null means a day with too few posts for an index value and is
kept as a missing value (the offline scripts ignore null days). Use --class crypto for coins; pass tickers (BTC, ETH)
in --entities so the saved coin column matches the tickers used in your prices file.

The same index per coin is also returned by GET /api/v2/get_market_index?class=crypto&identifier=BTC&days=30 with the
current value and labels; this script uses get_chart_data because it returns a compact [{date, value}] series.

One request is made per entity. The window is limited by your plan: Pro up to 30 days, Ultra up to 90, Enterprise up
to 365. AssetFeed does not provide prices: use your own provider's close prices in prices_1h.parquet.

usage: python3 fetch_index.py --entities BTC,ETH,SOL --days 90 --out index_assetfeed.parquet
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import pandas as pd

DEFAULT_BASE = "https://api.assetfeed.com/api/v2"


def api_get(base_url: str, api_key: str, path: str, params: dict, timeout: int = 60) -> dict:
    url = f"{base_url.rstrip('/')}/{path}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(
        url,
        headers={"X-Api-Token": api_key, "Authorization": f"Bearer {api_key}", "Accept": "application/json", "User-Agent": "assetfeed-index-example/1.0"},
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = json.load(response)
            break
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", "replace")
            if error.code in (429, 502, 503, 504) and attempt < 3:
                time.sleep(2 ** attempt)
                continue
            raise RuntimeError(f"AssetFeed API error HTTP {error.code}: {detail[:500]}") from error
        except urllib.error.URLError as error:
            if attempt < 3:
                time.sleep(2 ** attempt)
                continue
            raise RuntimeError(f"AssetFeed API connection error: {error}") from error
    if not body.get("success"):
        raise RuntimeError(f"AssetFeed API error: {json.dumps(body)[:500]}")
    return body["data"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--entities", required=True, help="comma-separated tickers/identifiers, e.g. BTC,ETH,SOL")
    parser.add_argument("--class", dest="asset_class", default="crypto", help="asset class: crypto, stock, etf, forex or commodity")
    parser.add_argument("--days", type=int, default=30, help="1..365, up to the plan window (Pro 30, Ultra 90)")
    parser.add_argument("--out", default="index_assetfeed.parquet")
    parser.add_argument("--base-url", default=DEFAULT_BASE)
    parser.add_argument("--api-key", default=os.environ.get("ASSETFEED_API_KEY", ""), help="default: ASSETFEED_API_KEY env var, else prompt")
    args = parser.parse_args()

    if not 1 <= args.days <= 365:
        parser.error("--days must be 1..365")
    api_key = args.api_key or (getpass.getpass("AssetFeed API key: ") if sys.stdin.isatty() else "")
    if not api_key:
        parser.error("no API key: set ASSETFEED_API_KEY or pass --api-key")

    entities = [item.strip() for item in args.entities.split(",") if item.strip()]
    rows = []
    for entity in entities:
        print(f"fetching index: {args.asset_class} {entity} days={args.days} ...", file=sys.stderr)
        data = api_get(args.base_url, api_key, "get_chart_data", {"class": args.asset_class, "identifier": entity, "kind": "index", "days": args.days})
        for point in data.get("series", []):
            rows.append({"date": point.get("date"), "coin": entity.upper(), "value": point.get("value")})

    frame = pd.DataFrame(rows, columns=["date", "coin", "value"])
    if len(frame):
        frame["date"] = pd.to_datetime(frame["date"], utc=True).dt.floor("D")
    frame.to_parquet(args.out, index=False)
    summary = {
        "out": args.out, "entities_requested": len(entities), "rows": int(len(frame)),
        "days": args.days, "first_date": frame["date"].min().date().isoformat() if len(frame) else None,
        "last_date": frame["date"].max().date().isoformat() if len(frame) else None,
        "null_values": int(frame["value"].isna().sum()) if len(frame) else 0,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
