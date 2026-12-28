<div align="center">

# USEquity：无幸存者偏差的美股数据

**开源本地美股数据库，面向量化回测，可作为 CRSP 与 Compustat 的替代方案。**

*保留退市股、历史代码和按披露时间截断的 SEC 财报，用 Python、DuckDB SQL 或 AI Agent 查询。*

[![CI](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/usequity?label=PyPI&style=flat-square&color=0969da)](https://pypi.org/project/usequity/)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-0969da?style=flat-square)](pyproject.toml)
[![Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-1a7f37?style=flat-square)](LICENSE)
[![Docs](https://img.shields.io/badge/Docs-GitHub%20Pages-0a7a6a?style=flat-square)](https://rootsunc.github.io/USEquity/)
[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb)

**[在线文档](https://rootsunc.github.io/USEquity/)** · **[快速开始](docs/en/getting-started/quickstart.md)** · **[Python 与 SQL](docs/en/query/guide.md)** · **[AI 与 MCP](#ai-agent-与-mcp)** · **[33 个数据集](#33-个数据集一览)** · **[交互式 Notebook](examples/quickstart.ipynb)**

[English](README.md) | **简体中文** | [日本語](README.ja.md) | [Español](README.es.md) | [Français](README.fr.md)

无需 API 密钥，也不用克隆仓库，直接运行：

```sh
uvx --from usequity useq demo
```

<img src="docs/assets/useq-demo.gif" width="900" alt="一行命令运行 uvx --from usequity useq demo 与 DuckDB SQL 查询的终端动图演示。">

</div>

## 真实美股数据里的幸存者偏差

在 2016 年首个交易日等额买入当时全部美股普通股，持有十年。这 4,569 只股票里，有 2,059 只到 2025 年底已经离开交易所。如果只用今天还在的股票回测，收益会高估 **34 个百分点**，约合每年 1.3 个百分点。

| 持有区间 | 买入股票数 | 后来离开交易所 | 全部股票 | 只留幸存者 | 高估 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2016–2020 | 4,569 | 1,332 | +85.0% | +89.7% | **4.7 个百分点** |
| 2021–2025 | 4,898 | 1,295 | +40.1% | +45.5% | **5.4 个百分点** |
| 2016–2025 | 4,569 | 2,059 | +185.6% | +219.4% | **33.9 个百分点** |

退市所得再投资到剩余股票，金额未知的按最后收盘价计算。有了自己的全市场数据湖，可以用 [survivorship_bias.py](examples/survivorship_bias.py) 重算。

## 为什么选择 USEquity？

常见免费行情脚本会让回测结果悄无声息地失真：退市股消失导致幸存者偏差、重述财报混入未来数据、股票代码复用把两家公司混在一起。商业数据库（如 WRDS / CRSP / Compustat）解决了这些问题，但价格昂贵。**USEquity 将机构级数据口径装进你本地的 Parquet + DuckLake 中。**

| 能力对比 | USEquity | `yfinance` | WRDS (CRSP / Compustat) |
| --- | --- | --- | --- |
| 去幸存者偏差历史股票池（`listed_common`、`liquid`、`market_cap`） | 支持 | 不支持 | 支持 |
| CRSP 风格退市收益（`delisting_return`、`otc_settlements`） | 支持 | 不支持 | 支持 |
| 跨更名与代码复用追踪（统一 `security_id`，如 `FB` → `META`） | 支持 | 不支持 | 支持 |
| 严格按 EDGAR 受理时间戳截断的 Point-in-Time 财报（`as_of`） | 支持 | 不支持 | 支持 |
| 本地毫秒级 DuckDB SQL + Polars + 快照级完全复现 | 支持 | 不支持 | 仅远程 |
| 内置防幻觉护栏的只读 AI Agent MCP 服务 | 支持 | 不支持 | 不支持 |
| 日线历史起点 | 2016 年（全市场） | 因股票而异（仅当前代码） | 1925 年（CRSP） |
| 成本 | 免费开源 Apache 2.0（支持数据源免费套餐） | 免费（非官方接口） | 机构商业授权 |

### 核心特性

- **还原历史股票池** — `universe="listed_common"` 按交易日筛选当时上市的普通股，保留后来退市的股票。
- **追踪代码变更** — 查 2022 年 6 月的 `META` 日线，可以同时看到 [FB 和 META](docs/assets/ticker-history.svg)，两段行情共用同一个 `security_id`。
- **按披露时间查财报** — 查询 `fundamentals` 时将 `as_of` 设为带时区的收盘时间，自动排除 EDGAR 在收盘后才受理的申报和后续修订。
- **盘后业绩精准归日** — 盘后（如纽约时间 [16:05](docs/assets/earnings-timing.svg)）发布的财报自动将 `reaction_date` 映射到下一个交易日，避免当日未来函数。
- **研究结果完全复现** — 用 `snapshot` 固定数据版本，或用 `useq snapshot create` / `replay` 冻结研究快照与数据收据，日后逐行核验。

## 60 秒零门槛体验（无需 API 密钥）

**1. 一行命令跑完退市偏差演示**

准备好 Python 3.11+ 与 [uv](https://docs.astral.sh/uv/)，运行 `uvx --from usequity useq demo`。

<details>
<summary>或用 pip 安装 / 在线运行 Notebook</summary>

```sh
pip install usequity
useq demo --open   # 输出回测对比，并直接在浏览器打开本地 Web 控制台
```

也可以直接在 [Google Colab](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb) 或本地打开 [examples/quickstart.ipynb](examples/quickstart.ipynb) 逐步体验。

</details>

演示会用虚构行情在当前目录生成 `sample-lake/`，并运行 2024 年 1 月的每日等权再平衡组合：按最后收盘价计算收益为 **+11.59%**，计入退市兑付后同一组合变为 **−2.41%**（剔除 **−14.00 个百分点**的退市偏差）。

<p align="center">
<img src="docs/assets/delisting-returns.svg#zh-CN" width="900" alt="2024 年 1 月模拟组合从 10,000 美元起步。按最后收盘价计算，月末为 11,159 美元。计入 1 月 12 日的现金收购款后，月末为 9,759 美元。">
</p>

**2. 用 Python 与 DuckDB SQL 查明差额来源**

```python
from usequity import open_lake

lake = open_lake("sample-lake")
rows = lake.load("returns", symbols=["DEAD"], start="2024-01-12")
print(rows.select("trade_date", "symbol", "ret", "delisting_return", "delisting_basis"))
```

如果暂不建湖、想快速获取复权日线，可直接调用 `usequity.bars("AAPL", start="2024-01-01", adjust="split", lake=False)`（走 Yahoo 非官方接口，仅含当前有效代码）。在数据湖中，`adjust` 同时支持英文惯用名与中文习惯别名：`"split"`（等价 `"qfq"` 前复权）、`"backward"`（等价 `"hfq"` 后复权）和 `"total_return"`（含分红再投资全收益）。

<details>
<summary>用 DuckDB SQL 对比两只退市股</summary>

```sh
useq --root sample-lake query "
  SELECT symbol, trade_date, ret, delisting_return, delisting_basis
  FROM returns
  WHERE delisting_return IS NOT NULL
  ORDER BY trade_date"
```

`DEAD` 在 1 月 12 日收盘上涨 1%，但现金收购价仅为收盘价的一半（退市收益 `−50%`，`cash_merger`）；`LATE` 按最后收盘价估算（`0%`，`last_close`）。

</details>

**3. 在浏览器中可视化探索**

运行 `useq --root sample-lake serve --open`（或 `useq demo --open`）即可在[本地 Web 控制台](docs/assets/console-returns.png)中查看数据表、覆盖率热力图、完整性巡检与更新日志。同一份样本湖还支持运行[动量、财报后漂移与交互式 Notebook 示例](examples/README.md)。

## AI Agent 与 MCP

USEquity 内置只读 **Model Context Protocol (MCP)** 服务（`useq mcp`），专门针对金融场景设计了防幻觉护栏：

- **启动即注入数据契约** — `describe_lake` 主动告知 Agent：日线以未复权存储（跨期比较必须传 `adjust="split"` / `"backward"` / `"total_return"`）、股票代码会更换主体、计算收益优先使用 CRSP 风格 `returns.ret`。
- **强制 Point-in-Time `as_of`** — `query_fundamentals` 强制要求传入知识截断时间，从根源阻断 Agent 用未来财报做历史分析。
- **如实汇报截断** — 所有查询始终返回真实 `total` 行数与 `truncated` 标记，防止模型把前 200 行误当全市场算均值。
- **只读沙箱 DuckDB SQL** — `run_sql` 通过 DuckDB 解析器强制单条 `SELECT`，关闭外部访问并锁定只读 `data/` 目录。

<p align="center">
<img src="docs/assets/mcp-guardrails.svg" width="900" alt="AI Agent 通过只读 MCP 护栏（复权提醒、强制 as_of 截断与只读沙箱 DuckDB SQL）查询本地 DuckLake。">
</p>

可直接复制到 **Claude Desktop**、**Cursor**、**Claude Code** 等 MCP 客户端：

```json
{
  "mcpServers": {
    "usequity": {
      "command": "uvx",
      "args": ["--from", "usequity", "useq", "--root", "sample-lake", "mcp"]
    }
  }
}
```

*（初始化真实数据湖 `~/usequity` 后，去掉 `"--root", "sample-lake"` 即可。详见 [MCP 与实时行情接入指南](docs/en/query/integrations.md)。）*

## 33 个数据集一览

<p align="center">
<img src="docs/assets/data-flow.svg" width="900" alt="USEquity 将行情、SEC 申报和宏观数据写入本地 Parquet 文件，由 DuckLake 管理，支持 Python、DuckDB SQL、useq 命令行与 MCP 查询。">
</p>

全部数据集均以本地 Parquet + DuckLake 管理，详见[数据口径说明](docs/methodology.md)与[数据契约](contracts/v1.1.0.json)。

| 分类 | 数据集 | 核心研究能力 |
| --- | --- | --- |
| **行情与收益** | `daily_bars`, `official_closes`, `returns`, `otc_settlements`, `corporate_actions`, `adj_factors`, `market_breadth`, `valuation_metrics` | 联合报价官方收盘价、拆股/分红/分拆、CRSP 风格含退市总收益、52 周市场宽度、滚动估值指标 |
| **SEC 财报与公告** | `fundamentals`, `financial_facts`, `filings`, `filing_events`, `earnings_announcements`, `cover_pages`, `shares_outstanding`, `issuers`, `industry_classification` | 严格按 EDGAR `accepted_at` 截断的 US GAAP / IFRS 标准化财务报表与盘后业绩 `reaction_date` |
| **内部人与机构持仓** | `insider_transactions`, `insider_owners`, `insider_footnotes`, `institutional_holdings`, `institutional_reports`, `security_cusips` | Form 4 内部人买卖记录与附注、Form 13F 机构季度持仓 |
| **卖空与微观结构** | `short_volume`, `short_interest`, `fails_to_deliver` | FINRA 每日场外卖空量、半月未平仓空头股数、SEC CNS 交割失败（FTD） |
| **证券主数据与日历** | `trading_calendar`, `securities`, `security_attributes`, `security_aliases`, `security_events` | 历史代码有效期、交易所与证券类型变迁、上市/更名/退市事件 |
| **宏观与利率** | `treasury_rates`, `macro_indicators` | 美债收益率曲线、VIX 恐慌指数、高收益债信用利差、联邦基金有效利率 |

## 数据源与分层搭建

你可以从 **0 商业 API Key** 起步，再按需接入免费套餐密钥升级为全市场无幸存者偏差数据湖：

| 数据源 | 主要数据 | 接入要求 |
| --- | --- | --- |
| **SEC EDGAR** | 财务报表、Form 4 内部人交易、13F 机构持仓、FTD | 姓名和联系邮箱（`SEC_USER_AGENT`），**无需密钥** |
| **FINRA** | 场外卖空成交量、未平仓空头股数 | **无需密钥** |
| **美国财政部、FRED** | 美债收益率曲线、VIX、高收益债利差、联邦基金有效利率 | **无需密钥** |
| **Yahoo 插件**（[`usequity-yahoo`](plugins/yahoo/README.md)） | 自选股日线、拆股与分红（仅当前有效代码） | **无需密钥**（非官方接口） |
| **Alpaca**、**Massive** *（原 Polygon.io）* | 2016 年以来的全市场日线、官方收盘价、拆股分红与退市历史 | **两家均提供免费套餐**（配置对应 API 密钥） |

### 搭建个人数据湖

```sh
pip install usequity          # 或：uv tool install usequity
useq init                     # 在 ~/usequity 初始化（只需运行一次）
useq doctor                   # 检查环境与 DuckDB 扩展
useq sources                  # 查看已启用数据源与缺失配置
useq sync                     # 日常增量更新并自动补齐缺口
useq status                   # 查看各表覆盖情况
```

- **不用 API 密钥：** 加装 `usequity-yahoo` 即可同步自选股。SEC EDGAR、FINRA、FRED 与美债数据同样无需密钥。
- **全市场，含退市股：** [配置免费的 Alpaca 与 Massive 密钥](docs/en/getting-started/configuration.md)，再[回补历史行情](docs/en/getting-started/quickstart.md#add-price-history)。
- **跳过首次约 3 GB 的 SEC 下载：** 首次 `sync` 前，先用 `useq sec verify <路径或URL>` 校验预构建副本，再用 `useq sec import <路径或URL>` 导入。

> **Windows 用户请勿移动、重命名或复制数据湖目录。** 副本仍指向原始文件，清理副本可能会删除原始数据。

## 生态集成

- **OpenBB 平台** — 通过 [`openbb-usequity`](plugins/openbb/README.md) 直接在 OpenBB 中读取本地 USEquity 数据。
- **实时行情与分时** — 支持 `useq quote AAPL MSFT`、`useq quote --board nasdaq --sort pct_change --top 20`，以及 `usequity.bars("AAPL", adjust="split", include_now=True)` 拼接盘中实时日线。
- **A 股姊妹项目** — [CNEquity](https://github.com/rootSunc/CNEquity) 与 USEquity 共享同一套 DuckLake 内核与 MCP 工具契约。

## 文档与参与

[在线文档](https://rootsunc.github.io/USEquity/) · [日常运维手册](docs/en/operations/runbook.md) · [开发指南](docs/en/development.md) · [贡献指南](CONTRIBUTING.md) · [更新日志](CHANGELOG.md) · [安全策略](SECURITY.md)

代码采用 [Apache 2.0](LICENSE) 许可证。数据使用须遵守各提供方的条款。本项目不提供投资建议。
