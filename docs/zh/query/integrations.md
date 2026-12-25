# 行情与外部接入

## 行情

```sh
uv run useq quote AAPL MSFT
uv run useq quote SPY --intraday
uv run useq quote --board nasdaq --sort pct_change --top 20
```

行情查询使用 Alpaca 凭证，结果不写入数据湖。交易时段的实时最新价来自 IEX，只覆盖一个交易场所。用 `--source alpaca_delayed` 可以获取延迟 15 分钟的全市场合并行情，加上 `--watch 5` 可每五秒刷新一次。在 Python 中，可以给已有日线补上当天的临时行情。

```python
import usequity

bars = usequity.bars("AAPL", start="2024-01-01", adjust="qfq", include_now=True)
print(bars.select("trade_date", "origin", "adj_close", "adj_is_exact").tail())
```

临时行的 `origin` 为 `"realtime"`。除权日的复权因子可能仍是估算值，使用前请检查 `adj_is_exact`。

## MCP

MCP 客户端可在仓库根目录通过标准输入输出启动 `uv run useq mcp`。先用 `describe_lake` 查看数据，再用 `resolve_symbol`、`query_bars`、`query_fundamentals`、`query_dataset` 或 `run_sql` 在本地查询。`get_quote`、`get_market_snapshot`、`get_intraday` 以及启用 `include_now` 的 `query_bars` 会访问 Alpaca。

配置示例，从仓库根目录启动：

```json
{
  "mcpServers": {
    "usequity": { "command": "uv", "args": ["run", "useq", "mcp"] }
  }
}
```

## Yahoo 与 OpenBB

- **Yahoo** 的非官方接口无需密钥。没有本地湖时，`usequity.bars("AAPL", start="2024-01-01")` 从 Yahoo 获取未复权日线。也可以用 [Yahoo 插件](https://github.com/rootSunc/USEquity/blob/main/plugins/yahoo/README.md)同步自选股。两种方式都按当前代码查询，缺少退市历史。
- **OpenBB** 可通过 [openbb-usequity](https://github.com/rootSunc/USEquity/blob/main/plugins/openbb/README.md) 读取本地日线。
