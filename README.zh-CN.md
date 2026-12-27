# USEquity

[![CI](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml/badge.svg)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](pyproject.toml)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-green)](LICENSE)

[English](README.md) · **简体中文** · [日本語](README.ja.md) · [Español](README.es.md) · [Français](README.fr.md)

**USEquity 是面向美股回测的本地数据库。** 你可以跨交易代码追踪同一只股票，把退市收益计入组合，按 SEC 受理时间查询当时已披露的财报。

日线、公司行动和 SEC 申报以 Parquet 文件保存在本地，由 [DuckLake](https://ducklake.select/) 管理。支持 Python、SQL 和 `useq` 命令行查询。

[运行示例](#运行示例) · [接入数据源](#接入数据源) · [查询历史数据](#查询历史数据) · [数据覆盖](#数据覆盖) · [日常运维](docs/en/operations/runbook.md)

## 运行示例

2024 年 1 月，用 **10,000 美元**买入 4 只虚构股票，每个交易日等权调仓。如果只算到每只股票的最后收盘价，月末有 **11,159 美元**（+11.59%）。计入退市收益后，还剩 **9,759 美元**（−2.41%）。

![1 月 12 日，DEAD 以最后收盘价的一半退市。期初同为 1 万美元的两条曲线从这天起分开，月末相差约 1,400 美元。](docs/assets/delisting-returns.svg)

用 Python 3.11+ 和 [uv](https://docs.astral.sh/uv/) 复现这两种收益率，无需注册账号或申请密钥。

```sh
git clone https://github.com/rootSunc/USEquity.git
cd USEquity
uv sync --locked
uv run python examples/delisting_returns.py
```

### 1,400 美元的差额从哪里来？

脚本会创建或复用 `sample-lake/`。运行 `uv run useq --root sample-lake serve --open`，打开 **returns**，把起止日期都设为 **2024 年 1 月 12 日**。第一行显示，`DEAD` 当天收盘涨了 1%，但现金收购价只有收盘价的一半。

![1 月 12 日的控制台记录显示，DEAD 的 ret 为 0.01，delisting_return 为 −0.5，退市原因为现金收购。](docs/assets/console-returns.png)

示例只覆盖一个月，控制台可能提示日历过期或数据有缺口。按 Ctrl+C 关闭控制台，再用 DuckDB SQL 查看两条退市记录。

```sh
uv run useq --root sample-lake query "
  SELECT trade_date, symbol,
         delisting_return,
         delisting_basis
  FROM returns
  WHERE delisting_return IS NOT NULL
  ORDER BY trade_date"
```

| 股票 | 退市收益率 | 兑付依据 |
| --- | ---: | --- |
| `DEAD` | −50% | 1 月 12 日，现金收购价只有最后收盘价的一半 |
| `LATE` | 0% | 1 月 24 日，按最后收盘价估算 |

### 盘后发布的财报，哪天才能用？

`WIN` 在纽约时间 **1 月 17 日 16:05** 发布业绩，比收盘晚了 5 分钟。研究收盘价对公告的反应，首个可用的交易日是 1 月 18 日。

![1 月 17 日 16:00 收盘，16:05 发布业绩，1 月 18 日收盘价才可能反映这条消息。](docs/assets/earnings-timing.svg)

在同一目录运行 `uv run python`，查看 Polars 数据框中的 `reaction_date`。

```python
from usequity import open_lake

lake = open_lake("sample-lake")
events = lake.load(
    "earnings_announcements",
    columns=[
        "event_date",
        "timing",
        "reaction_date",
    ],
)
print(events)
```

还可以用同一份数据运行[财报后漂移和动量示例](examples/README.md)。

## 接入数据源

另建一个数据库存放真实数据。按需设置下表中的环境变量，也可以把密钥放在仓库外的[凭证文件](docs/en/getting-started/configuration.md)中。

| 需要的数据 | 数据源与配置 |
| --- | --- |
| SEC 申报和财务数据 | 在 `SEC_USER_AGENT` 中填写姓名和联系邮箱 |
| 全市场行情和公司行动 | 为 [Alpaca](https://alpaca.markets/) 设置 `APCA_API_KEY_ID` 和 `APCA_API_SECRET_KEY`，为 [Massive](https://massive.com/) 设置 `MASSIVE_API_KEY` |
| 自选股行情 | 在 `lake.toml` 中配置非官方 [Yahoo 插件](plugins/yahoo/README.md)。无需密钥，缺少退市股票历史 |

以下命令默认使用 `~/usequity`。要更换位置，请在初始化前设置 `USEQUITY_ROOT`。

> **Windows 用户请先选好固定目录。** 请勿移动、重命名或复制数据库目录。移动或重命名后，数据库会找不到文件。副本仍指向原始文件，清理副本可能会删除原始数据。

```sh
uv run useq init      # 只需初始化一次
uv run useq doctor    # 检查配置
uv run useq sources   # 确认数据源
uv run useq sync      # 首次 SEC 同步约 3 GB
uv run useq status    # 查看覆盖范围和缺口
```

**回补历史行情。** 配好 Alpaca 和 Massive，并确认 `status` 中的 `security_attributes` 已有数据后，先下载 FB 更名为 META 当月的日线，再补齐官方收盘价。

```sh
uv run useq sync --start 2022-06-01 --end 2022-06-30
uv run useq sync --official-closes --start 2022-06-01 --end 2022-06-30
```

运行 `uv run useq sync --start 2016-01-01 --detach` 可在后台回补 2016 年以来的日线。运行 `uv run useq schedule install` 可设置[每日更新](docs/en/operations/runbook.md)，默认在纽约时间 06:30 执行。

## 查询历史数据

**跨代码追踪同一只股票。** 加载 2022 年 6 月的行情后，查询 `META` 可以看到当月的代码从 `FB` 变成 `META`，而 `security_id` 保持不变。

![2022 年 6 月 7 日和 8 日的代码为 FB，9 日和 10 日为 META，四个交易日的 security_id 相同。](docs/assets/ticker-history.svg)

```python
from usequity import open_lake

lake = open_lake()
bars = lake.load(
    "daily_bars",
    symbols=["META"],
    start="2022-06-01",
    end="2022-06-30",
    adjust="total_return",
)
prices = bars.select(
    "trade_date", "security_id",
    "symbol", "close", "adj_close",
)
print(prices)
```

**按披露时间筛选财务数据。** 下载 SEC 数据后，用 `as_of` 只读取截至纽约时间 2024 年 5 月 2 日收盘时 EDGAR 已受理的申报。

```python
from usequity import open_lake

facts = open_lake().load(
    "fundamentals",
    symbols=["AAPL"],
    as_of="2024-05-02T16:00:00-04:00",
)
print(facts.head())
```

**复现研究结果。** `snapshot` 指定读取哪个版本的数据，`as_of` 限定当时能看到哪些信息。长期研究请在例行清理旧快照前[保存查询所用的数据，以便重放](docs/en/query/guide.md#reproduce-a-result)。

## 数据覆盖

| 主题 | 数据 |
| --- | --- |
| 行情与收益 | 2016 年以来的常规交易时段日线、官方收盘价、拆股、分红、复权因子和退市收益 |
| 证券历史 | 上市名录、历史代码、退市记录和行业代码 |
| 财务 | SEC 申报、XBRL 数据、部分美国会计准则（US GAAP）和国际财务报告准则（IFRS）指标、股数和财报日期 |
| 持股 | 内部人交易（表格 3、4、5）和机构持仓（13F） |
| 卖空 | 场外卖空成交量、空头持仓和交收失败 |
| 市场广度与估值 | `market_breadth` 统计涨跌家数和含息收益口径的 52 周新高新低。`valuation_metrics` 提供市值、市盈率、市净率和市销率 |
| 利率与宏观数据 | 每日美国国债收益率曲线，以及 `macro_indicators` 中来自 FRED 的 VIX、高收益债利差和有效联邦基金利率 |

FRED 的高收益债利差仅提供最近三年的下载。`end` 按观察日期筛选。由于 CSV 缺少发布时间和历史修订版本，`macro_indicators` 会拒绝 `as_of` 查询。

行情覆盖交易所上市的股票、ADR、ETF 和封闭式基金，不含场外交易（OTC）、期权和盘前盘后行情。

计算收益前，先检查 `security_id` 是否为空。再查看 `returns.flags` 中的标记。`delisting_return_estimated` 表示按最后收盘价估算，`delisting_return_missing` 表示最终兑付金额未知，请保留为缺失值。

[研究口径与已知缺口](docs/methodology.md) · [数据表与字段](contracts/v1.0.0.json) · [Python 与 SQL 指南](docs/en/query/guide.md)

## 相关资源

- **安装与维护** · [快速开始](docs/en/getting-started/quickstart.md) · [日常运维](docs/en/operations/runbook.md)
- **工具接入** · [只读 MCP 服务](docs/en/query/integrations.md#mcp) · [OpenBB](plugins/openbb/README.md) · [Alpaca 行情](docs/en/query/integrations.md#quotes)
- **项目** · [更新日志](CHANGELOG.md) · [安全策略](SECURITY.md) · [A 股姊妹项目 CNEquity](https://github.com/rootSunc/CNEquity)

代码采用 [Apache 2.0](LICENSE) 许可证。各数据源有独立的使用条款，分享数据或商用前请先核对。本项目不提供投资建议。
