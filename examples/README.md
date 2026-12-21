# Examples

Three reads a paper can cite. Each one runs on the sample lake
(`usequity.sample.build`) and on a lake you keep yourself.

```sh
uv run python examples/momentum.py
uv run python examples/earnings_drift.py
uv run python examples/delisting_returns.py
```

Pass a lake directory to read that lake instead of the sample.

- `momentum.py` ranks listed common stocks by the return they already made.
  A name that later delists stays in the rank for the days it traded.
- `earnings_drift.py` measures the return from `reaction_date`, the first
  session whose close came after the 8-K.
- `delisting_returns.py` compounds an equal-weight book with and without
  `delisting_return`.
