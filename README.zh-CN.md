<div align="center">

<img src="docs/assets/logo.svg" width="60" height="60" alt="USEquity Logo">

# USEquity

### 开源本地美股量化数据库 — CRSP 与 Compustat 的免费替代方案

**告别幸存者偏差：完整保留退市股、历史代码更名与复用隔离、CRSP 风格退市收益与严格按 EDGAR 披露时间截断的 SEC 财报。**

<sub>`4.42 亿+ 行真实数据` · `33 个机构级数据集` · `21,500+ 只退市美股` · `Point-in-Time SEC` · `Python · DuckDB SQL · Web 研究台 · MCP`</sub>

<br>

[![PyPI](https://img.shields.io/pypi/v/usequity?label=PyPI&style=for-the-badge&color=00775f&labelColor=0d151e)](https://pypi.org/project/usequity/)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-00775f?style=for-the-badge&labelColor=0d151e)](pyproject.toml)
[![Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-00775f?style=for-the-badge&labelColor=0d151e)](LICENSE)
[![CI](https://img.shields.io/github/actions/workflow/status/rootSunc/USEquity/ci.yml?branch=main&style=for-the-badge&label=CI&labelColor=0d151e)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![Open in Colab](https://img.shields.io/badge/Colab-在线体验-f59e0b?style=for-the-badge&logo=googlecolab&logoColor=white&labelColor=0d151e)](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb)

**[在线文档](https://rootsunc.github.io/USEquity/)** · **[60 秒体验](#60-秒零门槛体验)** · **[产品界面](#内置本地研究探索台)** · **[AI Agent / MCP](#ai-agent-与-mcp)** · **[33 个数据集](#33-个数据集一览)**

[English](README.md) | **简体中文** | [繁體中文](README.zh-TW.md) | [日本語](README.ja.md) | [한국어](README.ko.md) | [Español](README.es.md) | [Français](README.fr.md) | [Deutsch](README.de.md) | [Português (Brasil)](README.pt-BR.md)

<br>

<img src="docs/assets/useq-demo.gif" width="960" alt="USEquity 本地研究探索台动图演示：硅谷银行 SIVB −100% 退市归零、FB → META 无缝更名与代码复用隔离、Point-in-Time SEC 财报与毫秒级 DuckDB SQL、4.42 亿行十年覆盖率热力图。">

<br>

**无需 API Key，不用克隆仓库，一行命令立刻体验：**

```sh
uvx --from usequity useq demo --open
```

</div>

---

## 为什么免费行情回测都在“撒谎”？实测十年虚增 +34.8 个百分点

在 2016 年首个交易日等权买入当时全部 **4,649 只**美股普通股，持有十年。到 2025 年底，其中 **2,133 只（占比 45.9%）已经退市**——包括破产清零的硅谷银行（`SIVB`）、3B 家居（`BBBY`），以及现金/换股收购的推特（`TWTR`）、动视暴雪（`ATVI`）、Splunk（`SPLK`）等。如果像免费行情脚本那样只拿今天还在市的股票回测，收益会凭空虚增 **+34.8 个百分点**。

<p align="center">
  <img src="docs/assets/survivorship-bias-real.svg#zh-CN" width="960" alt="2016–2025 真实美股全市场幸存者偏差实测图：4,649 只普通股十年间有 2,133 只退市（45.9%），全市场真实收益 +185.8%（$28,581），仅留幸存者虚高至 +220.7%（$32,065），虚增 +34.8 个百分点。">
</p>

| 持有区间 | 初始买入股票数 | 期间退市股票数 | 全市场真实收益 | 仅留幸存者（失真） | 收益虚增 |
| --- | ---: | ---: | ---: | ---: | ---: |
| **2016–2020** | 4,649 | 1,387 (29.8%) | +85.7% | +89.8% | **+4.2 pp** |
| **2021–2025** | 4,947 | 1,330 (26.9%) | +40.2% | +45.6% | **+5.4 pp** |
| **2016–2025** | 4,649 | 2,133 (45.9%) | **+185.8%** | **+220.7%** | **+34.8 pp** |

<sub>退市兑付款自动按比例再投资至剩余持仓，未知兑付按最后收盘价计。搭建完整数据湖后，可随时运行 [`examples/survivorship_bias.py`](examples/survivorship_bias.py) 逐行复现。</sub>

---

## 内置本地研究探索台

运行 `useq serve --open`（或 `useq demo --open`）即可在浏览器打开本地量化研究台——支持检索现存与已退市美股、追踪代码更名谱系、穿越查看 Point-in-Time SEC 财报、执行只读沙箱 DuckDB SQL，并查看十年 33 张表的覆盖率热力图。**100% 本地运行、严格只读、深浅双色、中英双语切换。**

<table>
  <tr>
    <td width="50%" valign="top">
      <a href="docs/assets/console-delisting.png">
        <img src="docs/assets/console-delisting.png" alt="研究探索台展示退市股 SIVB（硅谷银行）完整走势与 −100% worthless 退市收益">
      </a>
      <br>
      <b>完整保留退市股（<code>SIVB −100%</code>）</b><br>
      <sub>还原退市前完整走势，并附带 CRSP 风格 <code>delisting_return</code> 与结算口径（<code>worthless</code> / <code>cash_merger</code> / <code>stock_merger</code>）。</sub>
    </td>
    <td width="50%" valign="top">
      <a href="docs/assets/console-explore.png">
        <img src="docs/assets/console-explore.png" alt="研究探索台展示 META 从 FB 更名至 META 的无缝曲线与同名 ETF 隔离">
      </a>
      <br>
      <b>代码更名与复用隔离（<code>FB → META</code>）</b><br>
      <sub>基于稳定 <code>security_id</code> 自动串联 <code>FB → META</code> 历史行情，同时彻底隔离曾复用 <code>FB</code>/<code>META</code> 代码的无关 ETF。</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <a href="docs/assets/console-returns.png">
        <img src="docs/assets/console-returns.png" alt="Point-in-Time SEC 财报与本地毫秒级 DuckDB SQL 实验室">
      </a>
      <br>
      <b>Point-in-Time SEC 财报 + DuckDB SQL 实验室</b><br>
      <sub>支持按 <code>as_of</code> 时间戳穿越查账，并在浏览器内直接对千万级 Parquet 表执行只读 <code>SELECT</code> SQL 查询。</sub>
    </td>
    <td width="50%" valign="top">
      <a href="docs/assets/console-overview.png">
        <img src="docs/assets/console-overview.png" alt="4.42 亿行数据湖总览与 33 个数据集十年月度覆盖率热力图">
      </a>
      <br>
      <b>4.42 亿行 · 33 个数据集十年覆盖率热力图</b><br>
      <sub>一眼掌控全库行数密度、缺口会话、已知数据源缺失与 DuckLake 快照版本演进。</sub>
    </td>
  </tr>
</table>

<details>
<summary><b>展开查看：日常自动化运维与质量巡检面板</b>（<code>/ops</code>）</summary>
<br>
<p align="center">
  <img src="docs/assets/console-ops.png" width="900" alt="USEquity 运维面板，展示数据就绪度、每日定时调度、收盘价核实依据与质量检查。">
</p>
</details>

---

## USEquity vs. `yfinance` vs. WRDS (CRSP / Compustat)

| 核心能力 | **USEquity** | `yfinance` | WRDS (CRSP / Compustat) |
| --- | :---: | :---: | :---: |
| 去幸存者偏差历史股票池（`listed_common` / `liquid_common` / `market_cap`） | ✅ | ❌ | ✅ |
| CRSP 风格退市收益（`delisting_return` / `otc_settlements`） | ✅ | ❌ | ✅ |
| 跨更名与代码复用隔离（统一 `security_id`，如 `FB` → `META`） | ✅ | ❌ | ✅ |
| 严格按 EDGAR 受理时间戳截断的 Point-in-Time 财报（`as_of`） | ✅ | ❌ | ✅ |
| 本地毫秒级 DuckDB SQL + Polars + 交互式 Web 研究探索台 | ✅ | ❌ | ❌ *（仅远程）* |
| 内置防幻觉护栏的只读 AI Agent MCP 服务 | ✅ | ❌ | ❌ |
| 快照级研究冻结与逐行复现收据（`useq snapshot`） | ✅ | ❌ | ❌ |
| 全市场日线历史起点 | **2016 年** | 不固定 *（仅在市）* | 1925 年 *（CRSP）* |
| 使用成本 | **免费开源 Apache 2.0** | 免费 *（非官方）* | 机构高额授权 |

### 机构级研究口径保障

- **真实历史股票池** — `universe="listed_common"` 与 `universe="liquid_common"` 逐日还原当时上市股票，绝不遗漏日后退市标的。
- **代码变更无断层** — 查询 2022 年 6 月的 `META`，自动跨过 [FB → META](docs/assets/ticker-history.svg) 更名边界，绝不混入同名 ETF。
- **零未来函数财报** — 传带时区的 `as_of` 给 `fundamentals`，自动排除收盘后 EDGAR 才受理的财报与后续重述修订。
- **盘后业绩精准归日** — `earnings_announcements` 将盘后发布（如美东 [16:05](docs/assets/earnings-timing.svg)）的财报自动映射至次日 `reaction_date`。

---

## 60 秒零门槛体验

### 1. 一行命令跑完退市偏差演示（无需 API Key）

```sh
uvx --from usequity useq demo --open
```

自动生成自包含的 `sample-lake/`，即时对比 2024 年 1 月等权组合收益（按最后收盘价 **+11.59%** vs 计入退市兑付 **−2.41%**，剔除 **−14.00 pp** 偏差），并直接在浏览器打开本地研究探索台。

<p align="center">
  <img src="docs/assets/cli-quickstart.gif" width="880" alt="终端演示：一行命令运行 uvx --from usequity useq demo --open 与 DuckDB SQL 退市收益查询。">
</p>

<details>
<summary>或使用 pip 安装、打开 Google Colab，以及查看样本退市对比图</summary>

```sh
pip install usequity
useq demo --open
```

也支持在 [Google Colab](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb) 中零配置运行，或在本地体验 [`examples/quickstart.ipynb`](examples/quickstart.ipynb) 与[动量 / 财报后漂移示例](examples/README.md)。

<p align="center">
  <img src="docs/assets/delisting-returns.svg#zh-CN" width="860" alt="模拟 10,000 美元组合：按最后收盘价为 11,159 美元，计入现金收购退市款后为 9,759 美元。">
</p>

</details>

### 2. 用 Python (Polars) 或 DuckDB SQL 查询

```python
from usequity import open_lake

lake = open_lake("sample-lake")

# 读取 CRSP 风格含退市总收益
rows = lake.load("returns", symbols=["DEAD"], start="2024-01-12")
print(rows.select("trade_date", "symbol", "ret", "delisting_return", "delisting_basis"))
```

```sh
useq --root sample-lake query "
  SELECT symbol, trade_date, ret, delisting_return, delisting_basis
  FROM returns
  WHERE delisting_return IS NOT NULL
  ORDER BY trade_date"
```

> **暂不建湖、想直接拉前复权行情？** 直接调用 `usequity.bars("AAPL", start="2024-01-01", adjust="split", lake=False)`（走 Yahoo 非官方接口，仅含当前在市代码）。在数据湖中，`adjust` 同时支持 `"split"`（等价 `"qfq"` 前复权）、`"backward"`（等价 `"hfq"` 后复权）、`"split_only"` 与 `"total_return"`（含分红全收益）。

---

## AI Agent 与 MCP

USEquity 内置只读 **Model Context Protocol (MCP)** 服务（`useq mcp`），专为金融场景设计 4 重防幻觉护栏：

<p align="center">
  <img src="docs/assets/mcp-guardrails.svg" width="960" alt="USEquity MCP 四重金融防幻觉护栏：启动复权契约、强制 as_of 截断、诚实分页总数与只读沙箱 DuckDB SQL。">
</p>

直接复制到 **Claude Desktop**、**Cursor**、**Claude Code** 或任意 MCP 客户端：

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

<sub>初始化完整数据湖 <code>~/usequity</code> 后，去掉 <code>"--root", "sample-lake"</code> 即可直连全市场数据。详见 <a href="docs/en/query/integrations.md">MCP 与实时行情接入指南</a>。</sub>

---

## 33 个数据集一览

<p align="center">
  <img src="docs/assets/data-flow.svg" width="960" alt="USEquity 架构图：Alpaca、Massive、SEC EDGAR、FINRA、美债、FRED 与 Yahoo 写入本地 DuckLake Parquet，统一服务 Python/Polars、DuckDB SQL、Web 研究台与 MCP。">
</p>

| 分类 | 数据集 | 核心研究能力 |
| --- | --- | --- |
| **行情与收益** | `daily_bars`, `official_closes`, `returns`, `otc_settlements`, `corporate_actions`, `adj_factors`, `market_breadth`, `valuation_metrics` | 联合报价官方收盘价、拆股/分红/分拆、CRSP 风格含退市总收益、52 周市场宽度、滚动估值指标 |
| **SEC 财报与公告** | `fundamentals`, `financial_facts`, `filings`, `filing_events`, `earnings_announcements`, `cover_pages`, `shares_outstanding`, `issuers`, `industry_classification` | 严格按 EDGAR `accepted_at` 截断的 US GAAP / IFRS 财报与盘后业绩 `reaction_date` |
| **内部人与机构持仓** | `insider_transactions`, `insider_owners`, `insider_footnotes`, `institutional_holdings`, `institutional_reports`, `security_cusips` | Form 4 内部人买卖与附注、Form 13F 机构季度持仓 |
| **卖空与微观结构** | `short_volume`, `short_interest`, `fails_to_deliver` | FINRA 每日场外卖空量、半月空头持仓、SEC CNS 交割失败（FTD） |
| **证券主数据与日历** | `trading_calendar`, `securities`, `security_attributes`, `security_aliases`, `security_events` | 历史代码有效期、交易所与证券类型变迁、上市/更名/退市事件 |
| **宏观与利率** | `treasury_rates`, `macro_indicators` | 美债收益率曲线、VIX 恐慌指数、高收益债信用利差、联邦基金有效利率 |

<sub>完整字段与计算口径见 [`docs/methodology.md`](docs/methodology.md) 与 [`contracts/v1.3.0.json`](contracts/v1.3.0.json)。</sub>

---

## 搭建个人全市场数据湖

从 **0 商业 API Key** 起步（SEC EDGAR、FINRA、美债、FRED + 可选 [`usequity-yahoo`](plugins/yahoo/README.md) 自选股），或配置 **Alpaca + Massive 免费套餐密钥**解锁 2016 年至今全美股无幸存者偏差数据：

| 数据源 | 提供数据 | 接入要求 |
| --- | --- | --- |
| **SEC EDGAR** | 财报、Form 4 内部人交易、13F 持仓、FTD | 姓名和邮箱（`SEC_USER_AGENT`）· **无需密钥** |
| **FINRA** | 场外卖空量、未平仓空头股数 | **无需密钥** |
| **美国财政部、FRED** | 美债收益率曲线、VIX、高收益债利差、联邦基金利率 | **无需密钥** |
| **Yahoo 插件**（[`usequity-yahoo`](plugins/yahoo/README.md)） | 自选股日线、拆股与分红（仅在市） | **无需密钥** *（非官方接口）* |
| **Alpaca**、**Massive** *（原 Polygon.io）* | 2016 年以来全市场日线、官方收盘、公司行动与退市历史 | **两家均提供免费套餐** *（API 密钥）* |

```sh
pip install usequity          # 或：uv tool install usequity
useq init                     # 初始化 ~/usequity（只需执行一次）
useq doctor && useq sources   # 检查 DuckDB 扩展与数据源状态
useq sync                     # 增量更新并自动补齐缺口
useq serve --open             # 启动本地 Web 研究台与运维面板
```

- **回补全市场历史：** [配置免费 Alpaca 与 Massive 密钥](docs/en/getting-started/configuration.md)，然后[从 2016 年开始回补](docs/en/getting-started/quickstart.md#add-price-history)。
- **跳过首次约 3 GB SEC 下载：** 先用 `useq sec verify <路径或URL>` 校验预构建副本，再用 `useq sec import <路径或URL>` 导入。

> **Windows 注意事项：** 请勿移动、重命名或复制数据湖目录，副本仍指向原始数据文件，清理副本可能导致原数据丢失。

---

## 生态集成与社区

- **OpenBB 平台** — 通过 [`openbb-usequity`](plugins/openbb/README.md) 直接在 OpenBB 中读取本地 USEquity 数据。
- **盘中实时行情** — `useq quote AAPL MSFT`、`useq quote --board nasdaq --top 20`，以及 `usequity.bars("AAPL", adjust="split", include_now=True)`。
- **A 股姊妹项目** — [CNEquity](https://github.com/rootSunc/CNEquity) 共享同一套 DuckLake 内核与 MCP 工具契约。

[在线文档](https://rootsunc.github.io/USEquity/) · [日常运维手册](docs/en/operations/runbook.md) · [开发指南](docs/en/development.md) · [贡献指南](CONTRIBUTING.md) · [更新日志](CHANGELOG.md) · [安全策略](SECURITY.md)

<sub>代码采用 <a href="LICENSE">Apache 2.0</a> 许可证。数据使用须遵守各提供方条款。本项目不提供投资建议。</sub>
