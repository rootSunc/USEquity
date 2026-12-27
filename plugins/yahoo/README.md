# usequity-yahoo

A [usequity](https://github.com/rootSunc/USEquity) plugin: the daily bars, splits and cash dividends of a
watchlist from Yahoo Finance's chart endpoint, with no key.

The chart endpoint is unofficial and can change without notice. Check the
provider's terms before requesting or storing data. History uses today's
ticker and omits delisted tickers, so a watchlist lake has survivorship
bias. For full-market coverage, see the Alpaca source in USEquity.

Install USEquity and this plugin from PyPI in an active Python 3.11+ virtual
environment:

```sh
python -m pip install usequity usequity-yahoo
```

From a local USEquity checkout, run `uv sync --locked` to install the workspace
(and prefix commands with `uv run`), or install directly with
`python -m pip install . ./plugins/yahoo`.

Then turn it on in the lake's `lake.toml`:

```toml
[sources.yahoo]
enabled = true

[watchlist]
symbols = ["AAPL", "MSFT", "BRK.B"]
```

Without an Alpaca key, `useq sync` fills `daily_bars` from Yahoo. Without a Massive
key, it also fills `corporate_actions`. A lake already filled from another source
switches with `useq sync --start 2016-01-01 --replace`.
