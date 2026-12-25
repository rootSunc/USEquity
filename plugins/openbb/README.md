# openbb-usequity

An OpenBB provider that reads a local USEquity lake. It asks no vendor and
writes nothing.

From the USEquity repository root, activate a fresh Python 3.11 or later
virtual environment. Install the local market package and provider together
with OpenBB, then rebuild the OpenBB extensions in the same environment.

```sh
python -m pip install . ./plugins/openbb openbb
openbb-build
```

```python
from openbb import obb

obb.usequity.historical(symbol="AAPL", start_date="2024-01-02", end_date="2024-01-31")
```

The lake is `$USEQUITY_ROOT`, or `~/usequity`. Prices are the stored
`daily_bars` rows: `close` is the official close where the lake has one.
