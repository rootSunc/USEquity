# Research examples

Start interactively with [quickstart.ipynb](quickstart.ipynb) (or launch it in
[Google Colab](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb)),
or run the one-command CLI showcase (`uvx --from usequity useq demo`).

Run the scripts without a lake path to create or reuse an invented January 2024 lake in
`sample-lake/`. Use an empty working directory to try a fresh sample.

```sh
uv run python examples/momentum.py
uv run python examples/earnings_drift.py
uv run python examples/delisting_returns.py
uv run python examples/survivorship_bias.py
```

They all accept a lake path, inclusive session bounds and an optional retained
`--snapshot` number. Limit the dates for a large lake. Each script prints coverage and
at most ten names or events. The Python `run` result includes the full selections.

```sh
uv run python examples/momentum.py /path/to/lake --start 2024-01-02 --end 2024-01-31
uv run python examples/earnings_drift.py /path/to/lake --start 2024-01-02 --end 2024-01-31
uv run python examples/delisting_returns.py /path/to/lake --start 2024-01-02 --end 2024-01-31
uv run python examples/survivorship_bias.py /path/to/lake --start 2021-01-04 --end 2025-12-31
```

- Momentum ranks common stocks at the middle session. Require positive volume and a
  usable return that day. Compound observed formation returns and report missing rows.
  On January 17, DEAD has already left and LATE is still trading. Later delistings
  appear only in the retrospective count.
- Drift counts one observation per filing and eligible common share class. Follow the
  security across ticker changes. Require the reaction session and the next two exchange
  sessions, each with a trade and a return from the preceding session. Report out-of-sample
  reactions, short windows, unmatched identities and incomplete or halted pairs separately.
- The portfolio rebalances to equal weights each day. Drop missing ordinary returns
  and explicitly missing terminal values from both legs. Compound the terminal value
  only in the second leg. Last-close estimates are included and counted separately.
  Empty samples return null. Missing categories can overlap.
- Survivorship buys every common stock trading on the first session in equal amounts and
  holds. Each delisting payout is spread across the remaining stocks. A second portfolio
  keeps only stocks that still trade on the last session. An unknown payout or ordinary
  return keeps the last known value, and `unknown_payouts` counts the affected departures.
