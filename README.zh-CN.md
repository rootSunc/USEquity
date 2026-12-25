# USEquity

**在自己机器上、用免费数据源搭建并维护的美股研究数据库。**

USEquity 把日线、公司行动、证券身份和 SEC 申报抓进本地数据湖（[DuckLake](https://ducklake.select/) 目录加 Parquet 文件），每天更新，供 Python、SQL 和命令行读取。湖保留能识别的退市证券和代码变更。身份未解析、退市收益不完整仍会影响研究样本。

[English](README.md) · [快速开始](docs/zh/getting-started/quickstart.md) · [日常运维](docs/zh/operations/runbook.md) · [构建文档站](#本地文档站)

- **全市场、日频、2016 年起**：NMS 交易所上市的普通股、ADR、ETF 和封闭式基金。
- **按证券，不按代码**：能解析到有效证券的行带有 `security_id`，它跟着证券走，不随改名和代码复用而变。有股类 FIGI 的证券就用 FIGI，所以不同的人各自建的湖编号一致。
- **按时点**：SEC 数据可以按日期或 EDGAR 受理的精确时刻读取；历史身份和资产类型可能反映后来取得的参考信息。
- **可复现**：每次写入是一个快照，保留下来的快照可以再读；`useq check` 检查整个湖。
- **基于 [EquityLake Core](https://pypi.org/project/equitylake-core/)**，与 A 股的 [CNEquity](https://github.com/rootSunc/CNEquity) 共用同一个引擎。

## 数据集

| 数据集 | 内容 |
|---|---|
| `trading_calendar` | 交易日、开收盘时间、半日市 |
| `securities`、`security_attributes`、`security_aliases` | 湖里知道的每只证券、它在哪段时间用过哪些代码，以及它以前用过的编号 |
| `security_events` | 上市、改名、退市；退市原因从 SEC 申报里判断（并购、破产、交易所摘牌、SPAC 清算等） |
| `daily_bars` | 按当天代码存的未复权日线；`close` 有官方收盘价时就是官方收盘价，`last` 是最后成交价 |
| `official_closes` | 每个交易日的官方收盘价（官方收盘印记，没有时取收盘集合竞价） |
| `corporate_actions`、`adj_factors` | 拆股、分红、拆分、并购、配股权、注销；每个除权日的价格、股数和分红因子 |
| `returns` | 日总收益和价格收益（类似 CRSP 的 RET、RETX），以及退市收益 |
| `issuers`、`filings`、`financial_facts`、`fundamentals` | SEC 发行人、带受理时刻的全部申报、XBRL 事实、标准科目（营收、净利润、总资产等） |
| `industry_classification` | 每个发行人随时间变化的 SEC 行业代码（SIC）；SEC 只给当前代码，历史从湖开始运行那天起积累 |
| `filing_events`、`earnings_announcements` | 每份 8-K 的每个条目作为一个事件（财报、破产、更换审计师、财报不可依赖、高管变动等）；财报发布带受理时刻、盘前还是盘后，以及市场能反应的交易日 |
| `cover_pages`、`shares_outstanding` | 申报封面页上的流通股数，按股类，对到证券 |
| `insider_transactions`、`insider_owners`、`insider_footnotes` | 表格 3、4、5：2006 年起内部人每笔买入、卖出、授予、行权（2003 年中起可读 XML），申报人，以及脚注正文 |
| `institutional_holdings`、`institutional_reports` | 表格 13F：2013 年起各机构管理人每季末的持仓，按 CUSIP |
| `fails_to_deliver`、`security_cusips` | 2009-07 起每日未能交收，以及每个 CUSIP 对应的证券（用来连接 13F 持仓） |
| `short_volume`、`short_interest` | FINRA 2016 年起每日场外卖空量，2017-12 起每月两次的空头持仓 |
| `treasury_rates` | 美国财政部 1990 年起的每日平价收益率曲线，1 个月到 30 年：无风险利率 |

每个数据集的说明写明了各行各列的含义（`open_lake().registry["returns"].description`）。研究口径——一行代表什么、何时可知、来源带来的缺口——见 [docs/methodology.zh-CN.md](docs/methodology.zh-CN.md)。不存储：盘前盘后、分钟线、OTC、期权。当前价格随要随取、从不存储（见[行情](#行情)）。

来源本身的已知局限：

- 退市收益覆盖不全。最后一根日线若不知道持有人拿到什么，`delisting_return` 为空，并标 `delisting_return_missing`。全湖 `useq check` 和控制台单列无最后交易日的事件，有末日的再分非估算、估算和缺失。`logs/verify.json` 的 `quality` 按年度和类型列示缺口，含未解析日线、上市类型、股数归属与内部人申报可见性。
- 全湖检查的 `replay` 按来源、表和日期记录最近五个 Alpaca 交易日和近期公司行动除权日。覆盖状态分为已重放、一部分、缺原文和无需保存，与比对结果分别记录。只有明确记录的收盘回补可以免存成交原文。公司行动以最新完整请求为准。控制台与 `useq status` 每次读取都会比较上次检查快照与当前快照。
- 外国申报人（20-F、40-F）的股数常有缺口：年报封面比季报刷新得晚，对不上上市股类的计数保持未分配。
- SIC 历史从湖开始跟踪该发行人那天起算。SEC 只公布当前代码。

每个数据集的列、主键和读取语义由各自的 `spec.py` 生成到 [`contracts/`](contracts/v0.2.0.json)，并带 `schema_version`。改列、改主键或改读取语义都要升这个版本，见 [`contracts/migrations/`](contracts/migrations/README.md)。

## 安装

需要 Python 3.11 及以上和 [uv](https://docs.astral.sh/uv/)。在本仓库的克隆里：

```sh
uv sync --locked
uv run useq doctor
```

`doctor` 逐行检查安装、设置、湖和定时任务。同一套命令也可以继续用旧名 `usequity`。

## 数据源和密钥

| 来源 | 提供什么 | 密钥 |
|---|---|---|
| [SEC EDGAR](https://www.sec.gov/edgar) | 发行人、申报、XBRL 事实、流通股数 | 不要密钥，只要名字和联系邮箱（`SEC_USER_AGENT`） |
| [Alpaca](https://alpaca.markets/) | 日线、官方收盘价、拆分和并购、改名 | 免费账户 |
| [Massive](https://massive.com/) | 每天有哪些代码交易、价格的第二来源、拆股和分红、参考列表 | 免费账户 |
| [OpenFIGI](https://www.openfigi.com/api) | 参考列表里没有 FIGI 的证券的 FIGI | 可选；免费，第一次补全从一小时缩到几分钟 |
| [美国财政部](https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics) | 每日平价收益率曲线 | 不要 |

只设 `SEC_USER_AGENT` 就有完整的 SEC 部分和国债利率；行情需要 Alpaca 和 Massive 的免费密钥。把 `configs/credentials.example.toml` 复制到 `~/.config/usequity/credentials.toml`，`chmod 600` 后填写，或者设置其中列出的环境变量（环境变量优先）。`useq sources` 列出每个角色由哪个来源填、缺了会少什么。

一张表只来自一个来源。新加的密钥会改变某张表的来源时，`sync` 会提示；`useq sync --start 2016-01-01 --replace` 用一个快照整体替换这张表。

## 先取日线，不用建湖

```python
import usequity

bars = usequity.bars("AAPL", start="2024-01-01")
```

有湖时读湖里的日线。没有湖时，向 Yahoo 的 chart 接口取今天这个代码的日线，缓存在 `~/.cache/usequity/bars`，返回未复权价。Yahoo 不是官方来源，没有退市历史，历史也按今天的代码给。需要历史代码和退市记录时应建湖。

## 使用

```sh
uv run useq init                 # 在 ~/usequity 建空湖（或 --root、$USEQUITY_ROOT）
uv run useq sync                 # 把所有数据集更新到今天
uv run useq sync --start 2016-01-01       # 回补 2016 年起的日线，一次一个月
uv run useq sync --official-closes --start 2016-01-04
uv run useq status               # 每个数据集有什么、还欠什么
uv run useq serve --open         # 本地只读控制台，含运维页
uv run useq schedule install     # 每天纽约时间 06:30 运行 sync
```

日更入队前检查已配置的行情源、SEC、FINRA 和美国财政部域名。所有受检域名都无法解析，或 macOS 报告合盖会导致睡眠时，调度器延后领取。仅部分域名失败时最多等待五分钟，再让可用来源继续更新。macOS 日更进程运行时临时阻止空闲睡眠，合盖仍可能中断网络。若定时任务失败并记录了解析错误或网络不可达，当天按纽约时间最多补试两次，依次等待 10 分钟和 30 分钟。每次结果单独保留。待执行状态见 `logs/schedule.json`，原因见 `logs/update.log`。

最后一次定时同步尝试结束后，系统自动执行一次全湖检查并保存 `logs/verify.json`。检查单独记录，保留同步原有的退出码。手动写入后可用 `useq check` 更新报告。

SEC 日索引核对也包括申报日期早于披露日的文件。按发行人和申报编号查不到对应记录时，保留该日待补状态。

可单独启用[跨源监控](docs/cross-source-monitor.md)。纽约时间 07:30 起复核上一交易日的日线差异、开盘前后两分钟和 15:42 成交量，结果写入湖内 `logs/cross-source/`。

配好 SEC 后第一次 `sync` 会下载 SEC 的两个夜间批量包（约 3 GB，用完即删）；之后每天只问当天有申报的发行人。每个来源的原始响应都保存在湖的 `raw/` 下。

写湖的命令（`sync`、`repair`、`clean`、`mark-lost --apply`、`upgrade --apply`、`sec import`）会排队：另一个写入在跑时，新命令等它跑完，并说明在等什么，而不是报错。`--detach` 把 `sync` 或 `repair` 交给后台进程，命令立即返回；定时同步也这样运行，`status` 会列出排队和运行中的任务。

来源永久不再提供某些日子时，`useq mark-lost <数据集> --start … --end … --reason "…" --apply` 把它们记为丢失：之后跳过这些请求，`status`、全湖 `check` 和控制台显示原因。后续入湖的数据仍计入覆盖。用 `--withdraw --apply` 撤销。
日期窗口按整交易日（日线、官方收盘、卖空量）、整月（空头余额、交割失败）或整季度（内部人、13F）选择。共用的 SEC 文件只要触及任一表的丢失季度就暂缓，文件目录仍可查询。文件历史由常规同步补齐，价格历史用 `sync --start`。自选股复权历史与标记重叠时会拒绝请求，价格源切换也要求先撤销相关标记。

`update`、`backfill`、`verify` 已改名为 `sync`、`sync --start`、`check`；旧名在下一个版本之前仍可用，会给出提示。

预构建的 SEC 数据副本可以跳过这次首次填充：`useq sec import <目录或 URL>` 几分钟内把它载入新湖，逐个文件核对 SHA-256，之后 `sync` 从副本的最后一天接着往下走。`useq sec export <目录>` 从一个湖导出副本，附带清单和可直接上传到 Hugging Face 的数据集说明。副本只含 SEC 数据，超过 30 天的副本会被拒绝。可先运行 `useq sec verify <目录或 URL>`，在写湖前核对五表清单、文件摘要、大小、列、来源和行数。文件摘要只能验证文件与清单一致，需另行确认清单可信。

### 读取

```python
from usequity import open_lake

lake = open_lake()
bars = lake.load("daily_bars", symbols=["META"], start="2020-01-01", adjust="total_return")
lake.load("fundamentals", symbols=["AAPL"], as_of="2024-03-01")
lake.load("fundamentals", symbols=["AAPL"], as_of="2024-05-02T16:00:00-04:00")
lake.load("returns", start="2024-01-01", universe="market_cap")
lake.load("daily_bars", snapshot=917)   # 某个保留下来的快照里的湖
lake.scan("daily_bars", symbols=["AAPL"], start="2020-01-01").collect()  # 与 load 相同的行
```

论文或回测可以引用一份冻结：`useq snapshot create --dataset daily_bars --out paper`
复制当前快照上的湖，并保存每次读取的凭证。`useq snapshot replay paper` 先核对版本，再用冻结副本重读，逐列检查类型、行序和数值。

`rows, receipt = lake.load_with_receipt("fundamentals")` 会记录存量财务表和决定最新版本的申报受理时间。传入日期或时间戳时由申报和财务事实重建。复用结果前可用 `receipt.same_rows(other)` 比较凭证。旧包请用 `research.json` 中记录的 USEquity 和 Core 版本重放，详见[凭证版本与参数](contracts/migrations/0.2.0/receipts.md)。

[`examples/`](examples/README.md) 里的例子能在示例湖上跑：动量排名保留后来退市的证券，财报漂移从市场能够反应的那个交易日算起，组合收益分别计入和不计入退市收益。`openbb-usequity` 把同一份日线从本地湖提供给 OpenBB。

- `symbols=["META"]` 指一只证券：包括它叫 FB 时的行，不包括更早用过 META 的另一只证券。加 `as_of` 则指那一天持有这个代码的证券。跨时间分析按 `security_id` 分组，不要按 `symbol`。
- `adjust` 在原价旁边加 `adj_*` 列：`hfq`、`qfq` 只按拆股复权，`total_return` 还计入现金分红和拆分。
- SEC 数据集上的 `as_of` 只保留当时已知的；带时区的时间戳按 EDGAR 受理时刻。
- `universe` 只保留当天在股票池里的代码：`listed_common`、`listed_etf`、`liquid`（按证券汇总前 21 个交易日成交额，取前 1000 名在选股日的常规代码）或 `market_cap`（前一日收盘价乘当天之前申报的股数，普通股前 1000）。

命令行同样可以读，输出表格或 `.parquet`、`.csv` 文件：

```sh
uv run useq load daily_bars --symbols AAPL --start 2026-01-01 --adjust qfq
uv run useq query "SELECT symbol, count(*) FROM daily_bars GROUP BY 1 ORDER BY 2 DESC LIMIT 5"
```

`query` 运行只读的 DuckDB SQL，每个数据集是同一快照下其存储行的视图。复权日线是表宏，结果与 `load` 相同：`daily_bars_hfq`、`daily_bars_qfq`、`daily_bars_total_return(start_date, end_date, symbols := ['AAPL'])`，例如 `SELECT * FROM daily_bars_qfq('2026-01-01', NULL, symbols := ['AAPL'])`。股票池是 `members('listed_common', start_date, end_date)`（还有 `listed_etf`、`liquid`、`market_cap`），返回 `entity`、`first`、`last`。

`useq mcp` 经 stdio 把湖提供给 AI 智能体（Claude、Cursor 等 MCP 客户端），共六个只读工具：`describe_lake`、`resolve_symbol`、`query_bars`、`query_fundamentals`、`query_dataset`、`run_sql`。这六个工具不需要网络，SQL 只能读湖的数据文件，读不到本机其他文件。另有 `get_quote`、`get_market_snapshot`、`get_intraday` 三个工具向 Alpaca 取当前价格（见下）。在客户端配置里写上命令：

```json
{"mcpServers": {"usequity": {"command": "uv", "args": ["run", "useq", "mcp"]}}}
```

### 行情

```bash
uv run useq quote AAPL brk-b "Microsoft Corp"
uv run useq quote --board nasdaq --sort pct_change --top 20
uv run useq quote AAPL MSFT --watch 5
uv run useq quote SPY --intraday
```

```python
usequity.quote(["AAPL", "BRK.B"])            # 列与内核的行情列约定相同
usequity.realtime.market(board="etf", sort="volume", top=10)
usequity.intraday("AAPL")                     # 当天分钟线，04:00 到 20:00
usequity.bars("AAPL", start="2026-01-01", adjust="qfq", include_now=True)  # 湖 + 当天
```

当前价格取自 Alpaca，与日线用同一个密钥，什么都不写进湖。免费档有两路行情，各对一部分（2026-12-18 对成交最多的 1,500 只实测）。IEX 是实时的，但只是一个交易场所：收盘价与官方收盘价相同的只有 29%，成交量只有全市场的 3%。所以交易时段里最新价取 IEX，其余列由湖补。完整的合并行情晚 15 分钟：收盘价 99.7% 相同。行情不再变动时由它回答，用 `--source alpaca_delayed` 也可以指定它；交易时段里它的行标为 `is_stale`。`prev_close` 是湖里前一交易日的官方收盘价，换算到当天的价格水平：当天除权的拆股会计入。几家来源的比例不一致时留空。名称、`total_mcap`、`security_id` 来自湖。没有湖时代码照常可用，名称不行。

`usequity.bars(..., include_now=True)`（MCP 里是 `query_bars` 的 `include_now`）读湖里的日线，再用合并行情补上湖还没有的当天一行：这一行的 `origin` 是 `realtime`，不写进湖。它的复权因子沿用上一根，当天有拆股或美元分红除权（`corporate_actions`）时按比例调整；这种日子 `adj_is_exact` 为假，等湖有了当天再以湖为准。用合并行情重建 2026-12-18，44 只证券在各种复权下都与湖里的行一致（含 3 次反向拆股、40 次分红），只有成交量最多差 1.3%，一只收盘价差 0.7%。

### 检查

`useq check` 在一个快照上检查存储的行：主键只存一次、每个数据集的规则、每张表与行序无关的摘要（两个湖摘要相同就是行相同）、数据集之间的不变量（每根日线一个收益、每只证券最多一次退市和一个退市收益、每个 `security_id` 都在证券表里），以及覆盖情况。有检查失败时退出码为 1。

数据不会被悄悄修正或补造。缺失就是缺失；结构上坏掉的行（没有主键、最高价低于最低价）会被拒收；其他可疑的行照常保存，带上各数据集声明的标记（`cross_source_divergence`、`stale_prev` 等）。纠正只在派生表里做，只用写成代码的规则，每条被纠正的行都带标记：`adj_factors` 把拆股记在收盘价显示它的那一天（`split_redated`），收盘价、成交量和 8-K 第 5.03 项一致时补上来源漏记的反向拆股（`split_inferred`；没有 8-K 只标 `suspected_unrecorded_split`）；`returns` 把次日即回到原价的坏价两天收益置空（`suspected_bad_print`），并标出名称变更前后的跳变（`suspected_reverse_merger`）。来源表从不改写；`useq check` 报告每种标记的数量和没有标记解释的十倍收益。

### 数据就绪时间

`useq readiness report` 离线读取日线、官方收盘和卖空量的到达、空答复及运行记录。首次记录是基线。报告按发布快照关联启动时间，以交易日次日纽约时间 06:30 至 06:35 为正常启动窗口，另列提前、晚启动、历史补数和启动时间未知。跨午夜的时间用交易日 T 和次日 T+1 表示。

```sh
useq readiness plan --start 2026-12-22
useq readiness probe --start 2026-12-22 --journal ~/survey/probes.sqlite
useq readiness report --journal ~/survey/probes.sqlite --trial 05:30
```

`plan` 仅列出 28 个自然日内各交易日的探测计划。需要实测时，用本机定时器每五分钟调用一次 `probe`，起始日期固定。首次探测轮换在收盘后 35、65、95 分钟，之后是收盘后 150 分钟、21:00、次日 03:00 和 05:45。每个窗口开放十分钟，错过不补。每表每窗最多一次请求，当天成功即停，计划结束后不发请求。命令不会安装定时器或修改日更。

探测沿用湖的来源设置与限速，查询 Alpaca 的 SPY 日线与收盘成交、FINRA 的 CNMS 文件。湖外的独立 SQLite 文件只存时间及结果。拒绝、缺页、无有效收盘印记均不作空答复。独立样本按交易日去重，按最近秩计算首次成功的 p50 和 p90。这些时间是抽样对象的可用上界，全市场完整性仍需另验。报告列出最后一次有效空答复。少于 16 个成功交易日、首尾相差小于 24 天、成功只有一个时点或没有上下界配对时，保留 06:30。

`--trial` 仅做历史重放。假设提前请求仍可能为空，比较替换原时点与保留原重试机会的风险。重放以写入过数据的步骤为单位，不能证明供应商在更早的时点已有数据。报告不会自动改时钟。

## 配置

设置分三处，互不混放：仓库里只有代码；湖目录里的 `lake.toml` 说这个湖抓什么（关掉某个来源、空出某个角色、列出自选清单、让 SEC 只跟这份清单）；密钥只在环境变量或凭证文件里。`useq config` 打印它们各在哪里。

每次成功的 `sync` 都会让不再需要的快照过期：每个数据集保留最近 7 天内当过当前版本的最新 5 个修订。`useq clean` 手动做同样的事（`--dry-run` 只看不删）。更早的快照就读不到了。升级后 `useq upgrade` 列出湖欠的格式迁移，`--apply` 先备份目录库再执行。

## 插件

其他包可以通过 `usequity.plugins` 入口加来源。[`usequity-yahoo`](plugins/yahoo/README.md) 插件不用密钥，从 Yahoo Finance 取自选清单的日线、拆股和分红。它是非官方来源，按今天的代码给历史，所以有幸存者偏差。

## 数据条款

[Apache 2.0 许可证](LICENSE)适用于项目代码。行情数据的使用和再分发须遵守各数据源的授权条款。请将密钥、原始响应、日志和本地数据湖保留在版本库之外。共享数据集或用于商业服务前，请先核对数据协议。测试样本使用模拟数据。

## 本地文档站

在仓库中构建两种语言并检查链接。与控制台一起启动后，中文入口为 `/docs/zh/`，英文入口为 `/docs/`。

```sh
uv run --no-project --python 3.12 --with-requirements docs/requirements.txt python scripts/check_docs.py
uv run useq serve --docs-dir site --open
```

在控制台选择「运维」查看纽约时间的调度、写入队列、交易日覆盖和上次检查快照。
省略 `--docs-dir` 也能离线查阅排障指南。没有湖时，构建后可用
`python -m http.server 8000 --bind 127.0.0.1 --directory site` 单独预览文档站。

## 开发

```sh
sh scripts/check.sh
```

本地和 CI（Linux、macOS、Windows）跑同一套离线检查：锁文件、Ruff、临时湖上的命令行流程和测试。不需要任何供应商密钥：解析器用按供应商字段形状写、数字是编的样本来测试。
变更记在 [CHANGELOG.md](CHANGELOG.md)。如何贡献见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 许可

[Apache-2.0](LICENSE)。
