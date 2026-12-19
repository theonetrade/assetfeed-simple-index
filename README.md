<p align="center">
  <img src="./images/logo.png" height="115px" alt="assetfeed-simple-index-example" />
</p>

<p align="center">
  <strong>A ready sentiment index as a cross-sectional crypto signal</strong><br>
  The AssetFeed Sentiment Index per coin, its z-score smoothed over three days, a long/short book rebalanced every seven days.<br>
  Five scripts, one API key, your own prices.
</p>

## Why

AssetFeed computes a daily Sentiment Index for every coin from the posts and headlines about it: a
number from 0 to 100, where 0 is a very negative background and 100 a very positive one. The formula
is not published. The Market Data API returns the ready values, one per UTC day, and `null` on a day
with too few posts. This repository takes that index as given and asks the only question a trader
has about it: does an unusually good or bad day for a coin, relative to the coin's own recent past,
say anything about its return over the next days against the rest of the market?

The answer is measured the same way as in
[crypto-news-zscore](https://github.com/theonetrade/crypto-news-zscore), which builds the index from
raw headlines. Here the index comes ready from the API, so there is no scoring step: each coin's
index is turned into a z against its own last 30 days, the z is averaged over three days, and once a
week the coins are ranked, the top fifth bought and the bottom fifth sold. Long minus short removes
the market; the ranking removes a day when every coin is in good news. The scripts show the
mechanics step by step. The outcome depends on the universe, the period, the fees and the data, and
this repository promises none.

## What is inside

Five scripts and one shared module. Every script reads the parquet files from this folder, prints
JSON to stdout and notes to stderr. The constants, the loaders and the z-score live in `common.py`,
so the rule is written once and the offline scripts and the backtest cannot drift apart.

| Script | What it prints | Reads |
|---|---|---|
| `fetch_index.py` | One request per ticker to the API; writes `index_assetfeed.parquet` and prints a summary: rows, first and last date, how many days came back `null` | the API |
| `daily_index.py` | The index of one coin on one UTC day, or `why` there is none | index |
| `zscore.py` | The z of that coin on that day: the raw z, the three-day smoothed z, μ, σ, the window of the previous 30 available days | index |
| `signals.py` | The signals of one midnight: every coin with a z and a price, the ranking, which go long and which go short | index, prices |
| `backtest.py` | The book over the whole sample: rebalances, gross and net return per day, turnover, break-even fee; `--out` writes the daily book to a CSV | index, prices |
| `common.py` | Nothing on its own: the constants, `load_index`, `load_prices`, the raw and the smoothed z | |

## The data

### The index

`fetch_index.py` calls the daily series endpoint once per entity and keeps the answer as it is,
`null` included:

```
GET https://api.assetfeed.com/api/v2/get_chart_data?class=crypto&identifier=BTC&kind=index&days=90
```

The same index per coin is also returned, with the current value and its zones, by
`get_market_index`; without `class` and `identifier` that endpoint returns the index of the whole
market, with them the index of one coin (`scope: "asset"`):

```
GET https://api.assetfeed.com/api/v2/get_market_index?class=crypto&identifier=BTC&days=30
```

Authorization is `X-Api-Token: <API_KEY>` or `Authorization: Bearer <API_KEY>`; the script sends
both. `days` is limited by the plan: Pro up to 30, Ultra up to 90, Enterprise up to 365. Pass
tickers in `--entities` (`BTC,ETH,SOL`), so that the `coin` column matches the tags derived from
your price symbols. An asset without index data comes back as an API error with the reason.

- REST reference: [market index](https://assetfeed.com/docs/rest#market-index), [chart data](https://assetfeed.com/docs/rest#chart-data)
- API overview: https://assetfeed.com/market-data/api
- The same index as an MCP tool, `get_market_index`: https://assetfeed.com/docs/mcp

### Prices

AssetFeed does not provide prices. Bring the closes of your own provider or aggregator (Binance,
Bybit, CoinMarketCap, CCData and the like) as a parquet file with the columns `ts`, `symbol`,
`close`: `ts` in UTC, hourly or at least every midnight, symbols like `BTCUSDT`. The suffix `USDT`,
`USDC`, `USD` or `BUSD` is cut off when a symbol is matched to the index ticker.

## The rule

The constants are set once in `common.py` and read by every script:

| Constant | Value | Meaning |
|---|---|---|
| `Z_WINDOW` | 30 | z uses the coin's previous 30 available index days, strictly before the day; observed days, `null` days skipped |
| `Z_MIN_DAYS` | 20 | z is defined once 20 such days exist |
| `SMOOTH_DAYS` | 3 | the signal z is the mean of the raw z over the day and the two previous calendar days |
| `TOP_FRACTION`, `BOTTOM_FRACTION` | 0.20 | the top fifth of the ranking goes long, the bottom fifth short |
| `REBALANCE_DAYS` | 7 | the ranking is redone every seven calendar days; between rebalances the weights stay |
| `MIN_COINS` | 8 | a formation rebalances when at least eight coins have a z and a price |
| `FEE_BPS` | 10 | fee a side on every weight change |

1. **The index of the day.** `I(coin, day)` is the ready value from the API, 0 to 100. The value of
   day `D` is known at the formation, midnight UTC at the end of `D`, and enters the book at that
   close.
2. **The coin against itself.** `z_raw = (I − μ) / σ`, with μ and σ (ddof = 1) over the coin's
   previous 30 available days strictly before `D`. A large coin's index is always warmer than a
   memecoin's, so raw indices are not comparable across coins; z says how unusual today is for this
   coin. It needs 20 days of history, so the first three weeks of a fetched window produce no z.
3. **Three days of z.** The signal z is the mean of the raw z over `D` and the two previous calendar
   days. `D` must have its own raw z; a previous day without one is skipped. One day of a sentiment
   index is noisy, and the averaging keeps a coin that was in the news yesterday in today's ranking.
4. **Ranking instead of a threshold.** Every seven calendar days the coins with a signal z and a
   price at the formation are sorted by z descending, ties by name. The top ⌈0.2 n⌉ go long, the
   bottom ⌊0.2 n⌋ go short, with no filter on the sign. On a day when the whole market is in good
   news every z is high, and the relative place in the list removes that common background. It
   takes at least eight coins; with fewer, the previous weights are kept.
5. **Long minus short removes the market.** One unit of capital a leg, equal weights within the
   leg. A move of the whole market adds the same to both legs and cancels.
6. **Hold for a week.** The weights stay unchanged between rebalances, which keeps turnover at the
   weekly reshuffle. Turnover is `Σ |w_t − w_{t−1}|`, and the fee is 10 bps a side on it.

Entries and exits are at the close printed at 00:00 UTC; every day's return is the log return from
one midnight close to the next, weighted by the book.

## Quick start

Requires Python 3.10+ and an AssetFeed API key.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export ASSETFEED_API_KEY="your_key"
```

Fetch the index. The backtest needs eight coins at a formation to rank, so ask for more than that;
`--days` goes up to your plan's window.

```bash
python3 fetch_index.py --entities BTC,ETH,SOL,XRP,DOGE,ADA,AVAX,LINK,DOT,LTC --days 90 --out index_assetfeed.parquet
```

```json
{"out": "index_assetfeed.parquet", "entities_requested": 10, "rows": …, "days": 90,
 "first_date": "…", "last_date": "…", "null_values": …}
```

One coin, one day: the index value.

```bash
python3 daily_index.py --index index_assetfeed.parquet --coin BTC --day 2026-12-15
```

```json
{"coin": "BTC", "day": "2026-12-15", "index": …, "why": null}
```

The z of that day against the coin's previous 30 available days, and the three-day signal z.

```bash
python3 zscore.py --index index_assetfeed.parquet --coin BTC --day 2026-12-15
```

```json
{"coin": "BTC", "day": "2026-12-15", "rule": "…",
 "raw_z": …, "z": …, "smooth_days": 3, "raw_z_values": [… , …, …],
 "index": …, "mu": …, "sigma": …, "history_days": 30,
 "history": [{"day": "…", "value": …}, "… 30 days"]}
```

The signals of the midnight that ends that day. `--day` is the index day; the formation is the
midnight after it, and `price_at_formation` is your close at that timestamp.

```bash
python3 signals.py --index index_assetfeed.parquet --prices prices_1h.parquet --day 2026-12-15
```

```json
{"index_day": "2026-12-15", "formation_utc": "2026-12-16T00:00:00+00:00", "rule": "…",
 "coins_with_z": 10, "sorted": true, "top_size": 2, "bottom_size": 2,
 "long": ["…", "…"], "short": ["…", "…"],
 "cross_section": [{"rank": 1, "coin": "…", "side": "long", "raw_z": …, "z": …, "smooth_days": 3,
                    "raw_z_values": [… , …, …], "index": …, "mu": …, "sigma": …, "history_days": 30,
                    "history": ["…"], "price_at_formation": …}, "…"]}
```

The whole sample.

```bash
python3 backtest.py --index index_assetfeed.parquet --prices prices_1h.parquet --fee-bps 10 --out daily_book.csv
```

```json
{"formations": …, "rebalances": …, "first_formation": "…", "last_formation": "…", "active_days": …,
 "coins_long_mean": …, "coins_short_mean": …,
 "book_gross_bps_per_day": …, "turnover_per_day": …, "break_even_fee_bps": …,
 "book_net_bps_per_day": …, "book_cumulative_net_pct": …, "fee_bps_per_side": 10.0}
```

`--fee-bps` changes the fee a side; `--out` saves the daily book.

## Outputs

| File | Contents |
|---|---|
| stdout | The JSON of every script |
| `index_assetfeed.parquet` | Written by `fetch_index.py`: `date` (UTC day), `coin` (ticker), `value` (0 to 100, or empty for a `null` day) |
| `daily_book.csv` | With `--out` in `backtest.py`: one row per day with a book: `date` of the formation, `long_count`, `short_count`, `gross_bps`, `turnover`, `net_bps`, the `long` and `short` lists |

## Reading the backtest

| Field | Meaning |
|---|---|
| `formations`, `active_days` | days on which the book held positions |
| `rebalances` | formations on which the ranking was redone and the weights set anew |
| `first_formation`, `last_formation` | the first and last midnight with a book |
| `coins_long_mean`, `coins_short_mean` | the mean size of each leg |
| `book_gross_bps_per_day` | the mean daily return of the book before fees, `Σ w · log return`, in bps |
| `turnover_per_day` | the mean of `Σ |w_t − w_{t−1}|`; two on a full reshuffle of both legs, zero on a held day |
| `break_even_fee_bps` | gross divided by turnover: the fee a side at which the book nets zero |
| `book_net_bps_per_day` | gross minus turnover times the fee |
| `book_cumulative_net_pct` | the sum of the daily net returns, in percent |

The first z needs 20 index days, so the first three weeks of any window are warm-up. A 90-day
window (Ultra) leaves about ten weeks of trading and some ten rebalances; a 30-day window (Pro)
leaves about ten days and one or two rebalances, which is enough to see the mechanics and not
enough to judge the signal. A 365-day window (Enterprise), or several fetches merged into one file
with one row per coin and day, gives a sample worth reading. Even then, a signal of some tens of bps
a day against a daily coin volatility of several percent has a tiny signal-to-noise ratio, and the
summary of one period is not an estimate of a live return.

## Bringing your own data

The scripts stop with `index file lacks columns` or `prices file lacks columns` when a parquet file
misses a field. These are the fields and their roles:

| Field | Role |
|---|---|
| `date` | the UTC day of the index value |
| `coin` | the ticker, upper-cased on load; it must equal the tag cut from your price symbol |
| `value` | the index, 0 to 100; empty or `null` for a day without a value, never 0 |
| `ts`, `symbol`, `close` | your closes; the formation takes the close at 00:00 UTC, and `BTCUSDT` maps to the coin tag `BTC` |

The index file does not have to come from AssetFeed. Any daily series per coin works, as long as
the value of a day was knowable at the midnight that ends it, is not revised later, and is not
derived from price, volume or volatility; a score built from returns makes z partly a z of past
returns, which carries no spread.

## Errors

| What you see | What it means |
|---|---|
| `no API key` from `fetch_index.py` | `ASSETFEED_API_KEY` is not set and `--api-key` was not passed |
| `AssetFeed API error HTTP …` | the body names the reason: a wrong key, a `days` above the plan window, an asset without index data; 429 and 5xx are retried four times |
| `"index": null` with a `why` field in `daily_index.py` | the coin has no value on that day: too few posts, or the day is outside the fetched window |
| `"z": null` with a `why` field in `zscore.py` | fewer than 20 index days before the date, no value on the day itself, or a flat window with σ = 0 |
| `"sorted": false` in `signals.py` | fewer than 8 coins have a z and a price at that midnight; no signals |
| `"rebalances": 0` in `backtest.py` | no formation ever had 8 eligible coins: too few tickers fetched, prices that do not cover the index dates, or symbols whose tag does not match the `coin` column |

## Layout

```
fetch_index.py            the index of every coin from the API into index_assetfeed.parquet
common.py                 the constants, the loaders, the raw and the smoothed z
daily_index.py            the index of one coin on one UTC day
zscore.py                 its z against the previous 30 available days, averaged over 3
signals.py                the long and short groups of one midnight
backtest.py               every midnight of the sample, the weekly rebalances, the book
requirements.txt          pandas and pyarrow
assets/images/logo.png
index_assetfeed.parquet   what fetch_index.py writes: date, coin, value
prices_1h.parquet         your closes: ts, symbol, close
```

## Disclaimer

These are research and analysis tools, not trading advice. Past performance does not predict
future returns.
