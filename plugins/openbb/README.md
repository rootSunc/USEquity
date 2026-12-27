# openbb-usequity

An OpenBB provider that reads a local USEquity lake. It asks no vendor and
writes nothing.

Activate a fresh Python 3.11 or later virtual environment, install the provider
together with OpenBB, and rebuild the OpenBB extensions in the same environment:

```sh
python -m pip install openbb-usequity openbb
openbb-build
```

From a local USEquity repository checkout, replace `openbb-usequity` with
`. ./plugins/openbb`.

```python
from openbb import obb

obb.usequity.historical(symbol="AAPL", start_date="2024-01-02", end_date="2024-01-31")
```

The lake is `$USEQUITY_ROOT`, or `~/usequity`. Prices are the stored
`daily_bars` rows: `close` is the official close where the lake has one.
