# Python and SQL

From the repository root, [create the sample](../getting-started/quickstart.md) first.
Use `uv run python` for this session.

```python
from usequity import open_lake

lake = open_lake("sample-lake")
bars = lake.load("daily_bars", symbols=["WIN"], start="2024-01-02")
print(bars.select("trade_date", "symbol", "close").head())
```

Count the stored rows for each ticker using a read-only DuckDB query.

```sh
uv run useq --root sample-lake query "SELECT symbol, count(*) FROM daily_bars GROUP BY 1 ORDER BY 1"
```

## Historical identity and availability

A ticker can change owners. For a longitudinal study resolve its `security_id` over the
relevant interval. On a lake with SEC data, ask what was known at an exact acceptance cutoff.

```python
facts = open_lake().load("fundamentals", symbols=["AAPL"], as_of="2024-05-02T16:00:00-04:00")
```

A retained `snapshot` fixes the stored rows. For datasets with a known availability
time, `as_of` limits what a query can see. See [field definitions](../datasets/schema.md#fundamentals) and
[research limitations](../methodology.md).

For `macro_indicators`, `end` filters observation dates. This example selects
observations through May 1, including any revisions stored in the chosen snapshot.

```python
macro = open_lake().load("macro_indicators", end="2025-05-01")
```

The FRED CSVs lack historical publication times and revisions. Passing
`as_of` or `useq load macro_indicators --as-of` raises an error. For a
historical trading decision, use a source that records when each value was available.

## Read options

`load` returns a Polars DataFrame. Use `scan` for a lazy read and `.collect()` to get the result.

`close` uses the official close when available and falls back to `last`, the last
sale. `adjust` adds `adj_*` columns alongside the raw prices. If factors are missing,
run `uv run useq sync --actions`.

| Read option | Effect |
| --- | --- |
| `adjust="split"` (alias `"qfq"` / `"forward"`) | Account for splits on the scale of the last bar in the query (matches current price levels) |
| `adjust="backward"` (alias `"hfq"`) | Account for splits on the scale of the security's first bar (stable across future splits) |
| `adjust="total_return"` | Include splits, USD cash dividends and spin-offs (first-bar scale) |
| `universe="listed_common"` or `"listed_etf"` | Keep common stocks or ETFs listed on each session |
| `universe="liquid"` | Select up to 1,000 securities by dollar volume over the prior 21 sessions |
| `universe="market_cap"` | Select up to 1,000 common stocks by prior close times previously filed shares, restated for recorded share changes through that close |

## Query or export from the shell

```sh
uv run useq load daily_bars --symbols META --start 2022-06-01 --end 2022-06-30 \
  --adjust split --out meta.parquet
uv run useq query "
  SELECT trade_date, symbol, close, adj_close
  FROM daily_bars_qfq('2022-06-01', '2022-06-30', symbols := ['META'])
  ORDER BY trade_date"
```

Both commands accept `--snapshot` and `--out` with a CSV or Parquet path.
Plain SQL views expose stored rows. Use table macros such as `daily_bars_qfq`,
`fundamentals_as_of` and `members` for adjusted prices, filing cutoffs and universe
membership.

## Reproduce a result

A read receipt records parameters, input revisions and code versions.
`receipt.same_rows(other)` checks whether two reads have equivalent inputs.
Routine cleanup keeps the five newest revisions of each dataset that were current
within the past seven days. For a longer study, save a separate copy before the
snapshot expires.

```sh
uv run useq --root sample-lake snapshot create --dataset returns --out ~/delisting-study
uv run useq snapshot replay ~/delisting-study
```

Replay verifies all 67 rows in the sample's `returns` table, including four initial
observations without a prior close. It checks the recorded versions, schema, row
order and values. Keep the entire folder and the original code.
See [receipts and replay](https://github.com/rootSunc/USEquity/blob/main/contracts/migrations/1.0.0/receipts.md)
for filtered reads and older versions.
