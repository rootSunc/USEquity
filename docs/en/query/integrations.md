# Quotes and integrations

## Quotes

```sh
uv run useq quote AAPL MSFT
uv run useq quote SPY --intraday
uv run useq quote --board nasdaq --sort pct_change --top 20
```

Quotes use Alpaca credentials and stay outside the lake. During trading, the live
last price comes from IEX, a single venue. Use `--source alpaca_delayed` for the
consolidated feed with a 15-minute delay. Add `--watch 5` to poll every five seconds.
In Python, request a provisional bar for the current session alongside stored bars.

```python
import usequity

bars = usequity.bars("AAPL", start="2024-01-01", adjust="split", include_now=True)
print(bars.select("trade_date", "origin", "adj_close", "adj_is_exact").tail())
```

An appended row has `origin="realtime"`. Its adjustment can be provisional on an
ex-date, so check `adj_is_exact` before using it.

## MCP

MCP clients can start `useq mcp` over stdio without cloning the repository (via `uvx` or an
installed `usequity` environment). Start with `describe_lake`, then use `resolve_symbol`,
`query_bars`, `query_fundamentals`, `query_dataset` or `run_sql` for local reads.
`get_quote`, `get_market_snapshot`, `get_intraday` and `query_bars` with `include_now`
contact Alpaca.

Client configuration using `uvx`:

```json
{
  "mcpServers": {
    "usequity": {
      "command": "uvx",
      "args": ["--from", "usequity", "useq", "mcp"]
    }
  }
}
```

From a local checkout, you can also run `"command": "uv", "args": ["run", "useq", "mcp"]`.
Pass `"--root", "sample-lake"` inside `args` to point an agent at the zero-key demo lake.

## Yahoo and OpenBB

- **Yahoo** provides an unofficial, keyless shortcut. Without a lake,
  `usequity.bars("AAPL", start="2024-01-01")` fetches unadjusted prices.
  The [Yahoo plugin](https://github.com/rootSunc/USEquity/blob/main/plugins/yahoo/README.md) syncs a watchlist. Both use
  today's tickers and lack delisted history.
- **OpenBB** can read stored daily bars through [openbb-usequity](https://github.com/rootSunc/USEquity/blob/main/plugins/openbb/README.md).
