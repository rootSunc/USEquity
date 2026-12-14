# USEquity

自托管的美股研究数据湖，使用 EquityLake Core。需要 Python 3.11+ 和 uv。

```sh
uv sync --locked
uv run usequity init
uv run usequity update
uv run usequity status
uv run usequity load trading_calendar --start 2026-01-02
```

用 `--root` 或 `USEQUITY_ROOT` 选择湖目录。设置写在湖的 `lake.toml`，凭证来自环境变量或 `configs/credentials.example.toml` 所示的凭证文件。用 `usequity config` 查看位置，`usequity sources` 查看来源。Yahoo 自选清单日线是单独的插件，见 [`plugins/yahoo`](plugins/yahoo/README.md)。

```python
from usequity import open_lake

bars = open_lake().load("daily_bars", symbols=["META"], start="2020-01-01")
```

运行 `sh scripts/check.sh` 执行离线检查。
