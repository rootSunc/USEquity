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

A retained `snapshot` fixes the stored rows. `as_of` limits the information visible to
a query. See [field definitions](../datasets/schema.md#fundamentals) and
[research limitations](../methodology.md).
