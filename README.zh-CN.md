# USEquity

**把美股行情、公司行动和 SEC 申报存进你自己电脑上的数据库，让回测结果经得起推敲。**

[![CI](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml/badge.svg)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](pyproject.toml)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-green)](LICENSE)

[English](README.md) · 简体中文

很多免费行情会悄悄漏掉已退市的公司，把先后用过同一代码的公司混在一起，还会让你提前看到当时尚未披露的财报。USEquity 会处理这三个问题。

| 回测需要 | USEquity 的做法 |
| --- | --- |
| 包含已经消失的公司 | 保留退市证券，记录持有人最终拿到多少；无法确定时会标记出来 |
| 公司换代码后仍能连续追踪 | 用同一个 `security_id` 串起 `FB` 和 `META` |
| 只用当天已知的信息 | 按 EDGAR 受理每份申报的时刻读取财务数据 |
| 明年还能得到同样的结果 | 保存结果背后的数据，随时重放 |

你可以用 Python、SQL 或 `useq` 命令查询。数据以 Parquet 文件存在本地，由 [DuckLake](https://ducklake.select/) 管理。

## 几分钟试用

不需要注册账号或申请密钥。先安装 [uv](https://docs.astral.sh/uv/)，再运行：

```sh
git clone https://github.com/rootSunc/USEquity.git
cd USEquity
uv sync --locked
uv run python examples/delisting_returns.py
```

脚本会建一个小型示例库，里面有 4 只虚构股票，然后把同一个组合算两遍：

| 如何处理退市股票 | 组合收益 |
| --- | ---: |
| 只算到最后收盘价 | +11.59% |
| 计入持有人实际拿到的钱 | **−2.41%** |

运行 `uv run useq --root sample-lake serve --open`，可以在浏览器里查看示例数据。示例只有 2024 年 1 月的数据，出现数据缺口或日历过期的提示属于正常现象。

## 能做什么

下面的例子需要先[搭建自己的数据库](#搭建自己的数据库)。

**跨代码追踪一家公司**

```python
from usequity import open_lake

lake = open_lake()
bars = lake.load("daily_bars", symbols=["META"], start="2022-06-01", end="2022-06-30",
                 adjust="total_return")
print(bars.select("trade_date", "security_id", "symbol", "close", "adj_close"))
```

2022 年 6 月的结果先显示 `FB`，后显示 `META`，两者的 `security_id` 相同。

**只看收盘时已经披露的财务数据**

```python
facts = lake.load("fundamentals", symbols=["AAPL"], start="2023-01-01",
                  as_of="2024-05-02T16:00:00-04:00")
```

**在命令行里用 SQL**

```sh
uv run useq query "SELECT trade_date, symbol, close, adj_close
  FROM daily_bars_qfq('2022-06-01', '2022-06-30', symbols := ['META'])"
```

更多用法见 [Python 与 SQL 指南](docs/zh/query/guide.md)和[动量、财报示例](examples/README.md)。

## 搭建自己的数据库

**1. 按需要选择数据源。**

| 我想要 | 需要设置的环境变量 |
| --- | --- |
| SEC 申报和财务数据 | `SEC_USER_AGENT`，按 SEC 的要求填姓名和邮箱 |
| 再加上全市场行情 | 另设 `APCA_API_KEY_ID`、`APCA_API_SECRET_KEY`（[Alpaca](https://alpaca.markets/)）和 `MASSIVE_API_KEY`（[Massive](https://massive.com/)） |
| 少量自选股的行情，不想申请密钥 | 无需设置。使用非官方的 [Yahoo 插件](plugins/yahoo/README.md)，不含退市股票 |

密钥也可以写在文件里，见[数据源与密钥](docs/zh/getting-started/configuration.md)。

**2. 创建数据库并下载。** 默认保存在 `~/usequity`，可用 `USEQUITY_ROOT` 更换位置。

```sh
uv run useq init      # 只需一次
uv run useq doctor    # 检查环境和配置
uv run useq sync      # 首次下载 SEC 数据约 3 GB
uv run useq status    # 查看已有数据和缺口
```

**3. 补齐历史行情。** 先确认 `status` 中 `security_attributes` 已有数据。

```sh
uv run useq sync --start 2016-01-01 --detach
```

**4. 保持更新。** 运行 `uv run useq schedule install`，以后每天纽约时间 06:30 自动更新。

## 包含哪些数据

| 主题 | 内容 |
| --- | --- |
| 行情 | 2016 年以来的日线、官方收盘价、拆股、分红、复权因子、计入退市的收益 |
| 公司 | 上市名录、历史代码、退市记录、行业代码 |
| 财务 | SEC 申报、XBRL 数据、标准化财务指标、股数、财报日期 |
| 持股 | 内部人交易（表格 3、4、5）、机构持仓（13F） |
| 卖空 | 场外卖空成交量、空头持仓、交收失败 |
| 利率 | 每日美国国债收益率曲线 |

所有表和字段见[数据契约](contracts/v0.2.0.json)。

## 使用前请了解

- 行情覆盖交易所上市的股票、ADR、ETF 和封闭式基金，不含场外交易（OTC）、期权和盘前盘后。
- 部分退市股票查不到最终兑付金额。请检查 `delisting_return_missing` 标记，不要直接当作零。
- 部分证券无法确认身份。计算收益前，请先检查 `security_id` 是否为空。
- 标准化财务指标只覆盖部分美国会计准则科目。
- **在 Windows 上，请不要移动、重命名或复制数据库目录。** 移动后会找不到自己的文件；复制出来的目录仍在使用原目录的文件，清理副本时可能把原文件删掉。Linux 和 macOS 不受影响。

各表的起始日期、延迟和已知缺口见[研究口径](docs/methodology.zh-CN.md)。

## 配合其他工具

- **AI 助手**：通过只读的 [MCP 服务](docs/zh/query/integrations.md#mcp)查询
- **[OpenBB](plugins/openbb/README.md)**：读取日线
- **[实时行情](docs/zh/query/integrations.md)**：使用你自己的 Alpaca 账户

## 了解更多

[快速开始](docs/zh/getting-started/quickstart.md) · [日常运维](docs/zh/operations/runbook.md) · [更新日志](CHANGELOG.md) · [贡献指南](CONTRIBUTING.md) · [安全策略](SECURITY.md)

想找 A 股数据？请看姊妹项目 [CNEquity](https://github.com/rootSunc/CNEquity)。

## 许可证

代码采用 [Apache 2.0](LICENSE)。数据不在此列：各数据源有自己的条款，分享数据或商用前请先核对。本项目不提供投资建议。
