# usequity-yahoo

A [usequity](../../README.md) plugin: the daily bars, splits and cash dividends of a
watchlist from Yahoo Finance's chart endpoint, with no key.

Yahoo is unofficial. Nothing promises it keeps working, it publishes no limits, and
its terms do not cover building a database from it. It keys history by today's
ticker and has no delisted tickers, so a watchlist lake is not survivorship-bias
free. For the whole market, use usequity's Alpaca source.

```sh
pip install usequity-yahoo
```

Then turn it on in the lake's `lake.toml`:

```toml
[sources.yahoo]
enabled = true

[watchlist]
symbols = ["AAPL", "MSFT", "BRK.B"]
```

With no Alpaca key, `usequity update` fills `daily_bars` from Yahoo; with no Massive
key, it also fills `corporate_actions`. A lake already filled from another source
switches with `usequity backfill --start 2016-01-01 --replace`.
