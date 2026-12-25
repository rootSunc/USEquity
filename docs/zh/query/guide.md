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

## 查询参数

`load` 返回 Polars DataFrame。需要延迟读取时用 `scan`，再调用 `.collect()` 取回结果。

`close` 优先取官方收盘价，缺失时取最后成交价 `last`。`adjust` 会在原价旁增加 `adj_*` 列。如果缺少复权因子，运行 `uv run useq sync --actions`。

| 查询参数 | 作用 |
| --- | --- |
| `adjust="qfq"` 或 `"hfq"` | 按拆股做前复权或后复权，分别以查询结果的最后一根日线或该证券的第一根日线为基准 |
| `adjust="total_return"` | 计入拆股、美元现金分红和分拆所得 |
| `universe="listed_common"` 或 `"listed_etf"` | 选取各交易日上市的普通股或 ETF |
| `universe="liquid"` | 按前 21 个交易日的成交额选取前 1,000 只证券 |
| `universe="market_cap"` | 用前收盘价乘以选股日之前已申报的股数，选取市值前 1,000 的普通股 |

## 用命令行查询或导出

```sh
uv run useq load daily_bars --symbols META --start 2022-06-01 --end 2022-06-30 \
  --adjust qfq --out meta.parquet
uv run useq query "
  SELECT trade_date, symbol, close, adj_close
  FROM daily_bars_qfq('2022-06-01', '2022-06-30', symbols := ['META'])
  ORDER BY trade_date"
```

两个命令都能用 `--snapshot` 指定快照，用 `--out` 导出 CSV 或 Parquet。直接查询 SQL 视图得到的是表中存储的行。要获取复权日线、按时点读取财务指标或查询股票池成员，可以分别使用 `daily_bars_qfq`、`fundamentals_as_of` 和 `members` 表宏。

## 复现研究结果

读取凭证记录查询参数、依赖表的修订版本和代码版本。用 `receipt.same_rows(other)` 可以检查两次读取的输入是否等价。例行清理时，每张表保留最近七天内生效过的最新五个修订版本。长期研究应在快照过期前另存副本。

```sh
uv run useq --root sample-lake snapshot create --dataset returns --out ~/delisting-study
uv run useq snapshot replay ~/delisting-study
```

重放时会核对版本、表结构、行序和数值。示例湖的 `returns` 共有 67 行，其中 4 行是每只股票的首条记录，没有前收盘价，因此开头的回测用了 63 行。请保留完整目录和当时使用的代码。带筛选条件的查询和旧版本重放方法见[读取凭证与重放](https://github.com/rootSunc/USEquity/blob/main/contracts/migrations/0.2.0/receipts.md)。
