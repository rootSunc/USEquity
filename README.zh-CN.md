# USEquity

[![CI](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml/badge.svg)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](pyproject.toml)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-green)](LICENSE)

[English](README.md) · **简体中文** · [日本語](README.ja.md) · [Español](README.es.md) · [Français](README.fr.md)

**面向美股回测的本地数据库。** 追踪股票代码变更，计入退市收益，按 SEC 受理时间查询当时已披露的财报。

![USEquity 将行情、SEC 申报和宏观数据同步到本地，由 DuckLake 管理 Parquet 文件，支持 Python、DuckDB SQL 和 useq 命令行查询。](docs/assets/data-flow.svg)

[快速开始](docs/en/getting-started/quickstart.md) · [Python 与 SQL](docs/en/query/guide.md) · [数据口径](docs/methodology.md) · [示例](examples/README.md) · [运维](docs/en/operations/runbook.md)

## 运行示例

需要 Python 3.11+ 和 [uv](https://docs.astral.sh/uv/)。脚本在 `sample-lake/` 中生成 4 只虚构股票的数据，无需 API 密钥。

```sh
git clone https://github.com/rootSunc/USEquity.git
cd USEquity
uv sync --locked
uv run python examples/delisting_returns.py
```

这个组合每天等权调仓。按最后收盘价计算，2024 年 1 月的收益率为 <strong>+11.59%</strong>，计入退市兑付后为 <strong>−2.41%</strong>。[对比收益曲线](docs/assets/delisting-returns.svg)

差异来自 1 月 12 日的现金收购。`DEAD` 当天收盘涨了 1%，收购价却只有收盘价的一半。运行 `uv run python`，用 Polars 查看这两项收益。

```python
from usequity import open_lake

lake = open_lake("sample-lake")
rows = lake.load(
    "returns", symbols=["DEAD"],
    start="2024-01-12",
)
print(rows.select("ret", "delisting_return", "delisting_basis"))
```

回到命令行，运行 `uv run useq --root sample-lake serve --open` 即可在浏览器中查看[收益表](docs/assets/console-returns.png)。

## 查询历史数据

| 参数或字段 | 用法举例 |
| :--- | :--- |
| `universe` | 设为 `listed_common`，按交易日筛选当时上市的普通股，包含后来退市的股票。 |
| `security_id` | 用 `symbols=["META"]` 读取 `daily_bars`，可以查到同一证券标识下的 [FB 和 META 行情](docs/assets/ticker-history.svg)。 |
| `as_of` | 查询 `fundamentals` 时传入带时区的收盘时间，只读取截至当时 EDGAR 已受理的申报。 |
| `reaction_date` | 示例中，`WIN` 在 [1 月 17 日盘后](docs/assets/earnings-timing.svg)公布业绩，最早能反映这条消息的是 1 月 18 日的收盘价。 |

[DuckLake](https://ducklake.select/) 管理本地 Parquet 文件，`snapshot` 指定数据版本。如需长期复现结果，请在快照过期前[保存查询数据](docs/en/query/guide.md#reproduce-a-result)。

## 同步真实数据

[配置数据源](docs/en/getting-started/configuration.md)后，另建数据库存放真实数据。默认目录为 `~/usequity`。

- 下载 **SEC 申报**需在 `SEC_USER_AGENT` 中填写姓名和联系邮箱。首次完整下载约 3 GB。
- 配置 Alpaca 和 Massive 凭证后，可回补 2016 年以来的**全市场日线**。

> **Windows 用户请勿移动、重命名或复制数据库目录。** 副本仍指向原始文件，清理副本可能会删除原始数据。

```sh
uv run useq init
uv run useq doctor
uv run useq sources
uv run useq sync
uv run useq status
```

[回补行情](docs/en/getting-started/quickstart.md#add-price-history) · [定时更新](docs/en/operations/runbook.md#schedule-a-daily-sync) · [MCP 与 OpenBB](docs/en/query/integrations.md) · [Yahoo 自选股](plugins/yahoo/README.md)

## 参与项目

[贡献指南](CONTRIBUTING.md) · [目录结构与开发检查](docs/en/development.md) · [更新日志](CHANGELOG.md) · [安全策略](SECURITY.md) · [A 股姊妹项目 CNEquity](https://github.com/rootSunc/CNEquity)

代码采用 [Apache 2.0](LICENSE) 许可证。数据使用须遵守各提供方的条款。本项目不提供投资建议。
