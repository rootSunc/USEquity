# Python 与 SQL

在仓库根目录[创建示例湖](../getting-started/quickstart.md)，再用 `uv run python` 试读日线。

```python
from usequity import open_lake

lake = open_lake("sample-lake")
bars = lake.load("daily_bars", symbols=["WIN"], start="2024-01-02")
print(bars.select("trade_date", "symbol", "close").head())
```

使用只读 DuckDB 查询，按交易代码统计存储行数。

```sh
uv run useq --root sample-lake query "SELECT symbol, count(*) FROM daily_bars GROUP BY 1 ORDER BY 1"
```

## 历史身份和可知时间

代码可能被复用。跨期研究时要按对应时间区间解析 `security_id`。
在有 SEC 数据的真实湖上，可按精确受理时刻查询当时已知的财务数据。

```python
facts = open_lake().load("fundamentals", symbols=["AAPL"], as_of="2024-05-02T16:00:00-04:00")
```

保留的 `snapshot` 确定读取哪一版存储行，`as_of` 限定可见信息。参见
[字段定义](../datasets/schema.md#fundamentals)和[研究口径](../methodology.md)。
