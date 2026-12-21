# openbb-usequity

An OpenBB provider that reads a local USEquity lake. It asks no vendor and
writes nothing.

```sh
pip install openbb openbb-usequity
openbb-build
```

```python
from openbb import obb

obb.usequity.historical(symbol="AAPL", start_date="2024-01-02", end_date="2024-01-31")
```

The lake is `$USEQUITY_ROOT`, or `~/usequity`. Prices are the stored
`daily_bars` rows: `close` is the official close where the lake has one.
