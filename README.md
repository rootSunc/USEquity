# USEquity

开源、自托管的美股数据湖，面向个人投资研究。它是 [EquityLake Core](https://github.com/rootSunc/CNEquity/tree/main/src/equitylake_core) 上的美股市场包，与 [CNEquity](https://github.com/rootSunc/CNEquity) 共用同一个引擎。

0.2 基于 EquityLake Core。

## 原则

**宽松接入、明确质量、保留来源、谨慎推导。** 目标是可信地使用不完美的免费数据，而不是提供专业终端级别的保证。

- 缺失就是缺失：不补造、不插值，来源暂时不可用时保留旧数据。
- 只有结构性错误才拒收一行数据（主键缺失、类型损坏、`high < low` 一类的悖论）；其余问题作为标记随数据保存。
- 质量等级是使用建议，不是入库门槛。详见[共享数据质量契约](https://github.com/rootSunc/CNEquity/blob/main/docs/zh/architecture/data-quality-contract.md)。

## 第一版范围

全市场（NMS 上市的普通股、ADR、ETF、封闭式基金）、日频、2016 年起，全部来自免费来源。

| 数据集 | 内容 | 状态 |
|---|---|---|
| `trading_calendar` | 交易日、开收盘时间、半日市 | 可用 |
| `securities`、`security_attributes`、`security_aliases` | 证券身份，代码在哪段时间指向哪只证券；起点不知道时为空。编号是股类 FIGI，没有 FIGI 的是首个代码和起点的 hash，换掉的旧编号在 `security_aliases` | 可用；2020 年以前的更名只有部分能接上 |
| `security_events` | 上市、换代码、退市（原因从 SEC 申报分类：并购、交易所摘牌、SPAC 清算、破产等；未知和无 CIK 单列） | 由证券主表、申报和日线推导；输入变了就重算 |
| `daily_bars` | 未复权日线 | 日更可用；2016-01-04 起已回补 |
| `official_closes` | 官方收盘价：上市交易所发布的收盘价，没有时取其收盘集合竞价成交价 | 日更可用；历史回补见下 |
| `corporate_actions`、`adj_factors` | 拆股、反向拆股、送股、现金分红（常规/特别）、拆分（spin-off）、并购、配股权、注销；价格、股数、分红三种复权因子 | 可用；读取时 `adjust="split"` 或 `"total_return"` |
| `returns` | 日收益（含分红和拆分的总收益、不含分配的价格收益，CRSP 口径），退市证券最后一根日线上的退市收益（并购对价、换股、注销；估算和缺失有标记） | 由日线、复权因子、公司行动、退市事件推导；输入变了就重算 |
| `cover_pages`、`shares_outstanding` | 申报封面页的流通股数（按股类，带封面上的交易代码），对到证券；对不上的（发行人合计、未上市股类等）保留并标记 | 来自 SEC Financial Statement and Notes 数据集（2015 年起）和 companyfacts；每月新包，输入变了就重算 |
| `issuers`、`filings`、`financial_facts`、`fundamentals` | SEC 发行人、申报（含受理时刻）、XBRL 财务事实、标准化财务科目 | 可用；只需 SEC 联系信息，不需要密钥 |

不做：盘前盘后、分钟线、逐笔、OTC、实时行情。

## 安装

需要 Python 3.11 及以上和 [uv](https://docs.astral.sh/uv/)。在项目根目录安装，uv 会按锁文件从 CNEquity 获取固定提交的 EquityLake Core。

```sh
uv sync --locked
```

## 使用

```sh
uv run usequity init      # 建一个空湖，默认在 ~/usequity
uv run usequity update    # 把所有数据集更新到今天；没有变化就不产生新版本
uv run usequity status    # 每个数据集有多少行、覆盖哪段时间、还缺什么，以及最近几次更新
uv run usequity schedule install   # 每天自动 update（macOS、Linux）
uv run usequity load trading_calendar --start 2026-11-01 --end 2026-11-30
```

湖目录依次取自 `--root`、环境变量 `USEQUITY_ROOT`、`~/usequity`。`usequity config` 打印湖、设置和凭证各在哪里，以及每个来源用不用、为什么。

### 不填任何密钥先试试

```sh
uv run usequity init --profile demo   # 建在 ~/usequity-demo，约 10 秒；设了 SEC_USER_AGENT 约 20 秒
```

演示湖不需要任何密钥：10 只股票 2016 年起的日线、拆股和分红来自 Yahoo（非官方，只用于自选清单），设了 `SEC_USER_AGENT` 的话再加上这几家公司的 SEC 申报和财务。`status` 会注明这样的日线按今天的代码存储：Yahoo 把一只证券的历史都挂在它现在的代码上（`META` 包含它叫 FB 时的行情），也不给已退市的代码，所以它只是演示和自选清单的来源，不是全市场、无幸存者偏差的数据。自选清单在湖的 `lake.toml` 的 `[watchlist] symbols` 下，Yahoo 要在 `[sources.yahoo]` 下写 `enabled = true` 才会使用。

一张表只来自一个来源。填了 Alpaca 密钥后，`update` 会提示切换来源。`usequity backfill --start 2016-01-01 --replace` 先在临时湖回补指定日期范围的日线和已启用的官方收盘价，再用一次提交替换整张表及相关派生结果。`--end` 可指定日线和收盘价的最后一天。回补失败或覆盖校验不通过时，现有湖仍可读取原来的数据，同一命令可以重跑。

### 数据源凭证

日线来自 [Alpaca](https://alpaca.markets/) 的免费行情接口，[Massive](https://massive.com/) 的免费接口用来发现当天有哪些代码并核对价格。把 `configs/credentials.example.toml` 复制为 `~/.config/usequity/credentials.toml`，`chmod 600` 后填入密钥；也可以用环境变量 `APCA_API_KEY_ID`、`APCA_API_SECRET_KEY`、`MASSIVE_API_KEY`（环境变量优先）。有密钥的来源就会被使用；没有 Alpaca 密钥时 `update` 不抓日线，其余照常。

SEC 的数据不需要密钥，但 SEC 要求每个客户端报上名字和联系邮箱：在凭证文件的 `[sec]` 下写 `user_agent = "my-research-app you@example.com"`，或设环境变量 `SEC_USER_AGENT`。第一次 `update` 会从 SEC 的两个夜间批量包（约 3 GB，下载后即删）填入发行人、全部申报和 XBRL 事实；之后每天按 SEC 的当日索引只问当天有申报的发行人。落后超过 30 天时自动改用批量包，`update --sec-fill` 可以强制重填。

```python
lake.load("fundamentals", symbols=["AAPL"])                      # 每个科目每个期间取最新申报的值
lake.load("fundamentals", symbols=["AAPL"], as_of="2024-03-01")  # 只用当天已经申报的
lake.load("fundamentals", symbols=["AAPL"], as_of="2024-05-02T16:00:00-04:00")
lake.load("financial_facts", symbols=["AAPL"])                   # 原始事实，每份申报各一行
```

`as_of` 传日期时包含整个申报日。传带时区的时间戳时，`filings`、`financial_facts` 和 `fundamentals` 只使用 EDGAR 在该时刻或之前受理的申报；没有受理时间的事实无法进入精确时点查询。季度差分按受理时间选择较早的累计值。CLI 的 `load --as-of` 同样接受日期和时间戳。

财务事实只含不带维度的（没有分部、股类拆分）。标准化科目只使用报告期在申报日或之前结束的事实。季度值缺失时由累计值相减得到（`derived` 为真）。按 IFRS 申报的外国公司暂不进标准化科目。

每个数据集有一个主源，另有可选的核对源或补充源。`usequity sources` 列出每个角色由谁来填、空着的角色意味着少了什么，例如没有 Massive 密钥时日线照常日更，但每天只问上一个交易日的代码、不做双源核对，身份表和公司行动不再刷新。湖的 `lake.toml` 可以指定或空出某个角色（`[datasets.daily_bars]` 下写 `verify = false`）。

设置分三处，互不混放：仓库里只有代码；湖目录里的 `lake.toml` 说这个湖抓什么（例如 `[sources.massive]` 下写 `enabled = false` 关掉一个来源），它跟着数据走；密钥只在环境变量或上面的凭证文件里，不进湖也不进仓库。

`update` 会补上最近 10 天里缺日线的交易日（`--since 2026-10-01` 可以看得更远，Massive 免费层只有近两年）。一个交易日约 10 个请求；每个来源的原始响应都保存在湖目录的 `raw/` 下。两个来源的开高低收不一致的行带 `cross_source_divergence` 标记，存的是 Alpaca 的值。

`usequity backfill --start 2016-01-01` 按月补没有日线的交易日，每个月问身份表里的全部代码。`--uncovered` 则只补已经有日线的交易日里、身份区间覆盖不到的代码（代码被后来的证券复用时，前任的行情在这里）。

`update` 和 `backfill` 都会重试已登记的日线缺口。Massive 有成交记录、Alpaca 缺少对应日线时，已有行情照常保存，`status` 会显示缺口，重试时只向 Alpaca 请求缺失代码。可用 `usequity repair --coverage-only` 从既有 Massive 归档登记历史缺口。缺少归档对照的历史日期仍按是否有日线记录统计。

```python
from usequity import open_lake

lake = open_lake()
calendar = lake.load("trading_calendar", start="2026-01-01")   # Polars DataFrame
lake.load("trading_calendar", snapshot=3)                      # 钉住湖的一个版本
bars = lake.load("daily_bars", symbols=["META"], start="2020-01-01")
```

### 收盘价：`close` 和 `official_close`

`daily_bars.close` 是 Alpaca 的最后成交价；交易所、指数和多数数据商说的“收盘价”是上市交易所的官方收盘价。两者在约 5% 的行上不同：低流动性证券的收盘集合竞价只成交了零股，以及 2022 年年中以前流动性好的基金（Alpaca 取到了竞价之后的成交，SPY 在 2016–2022 年有 924 天差 1 美分以上）。

`official_closes` 从成交数据里挑出官方收盘价：2021-06-10 起是上市交易所发布的官方收盘价（条件 M），之前是它收盘集合竞价的成交（条件 6，取规模最大的那笔，即上市交易所的竞价），两者都没有的证券没有这一行。读日线时结果里多两列：`official_close` 和 `close_basis`（`official_close` 或 `closing_auction`）。复权会一并调整 `official_close`，分红因子也按官方收盘价计算。

```sh
uv run usequity backfill --official-closes --start 2016-01-04   # 一次性，约 2,700 个交易日；可中断后重跑
```

之后每天的 `update` 会顺带取当天的官方收盘价（约 20–40 个请求）。

### 代码不是证券

美股代码会更名，也会被别的证券复用。日线按**当天的交易代码**存储，读取结果里另有一列 `security_id`，它跟着证券走，不随代码变。

- `symbols=["META"]` 指的是现在叫 META 的那只证券：结果包含它还叫 FB 时的行，不包含更早用过 META 这个代码的另一只基金。要按某一天的代码查，加 `as_of="2021-06-30"`。
- 跨时间分析请按 `security_id` 分组，不要按 `symbol` 分组。
- `security_id` 是证券的 share-class FIGI（`BBG` 开头）：它属于公有领域，换代码、换交易所都不变，也不会给别的证券，所以不同的人各自建的湖对同一只证券给出同一个编号。找不到 FIGI 的证券用湖自己的编号（`US` 加七位数字），只在这个湖里有意义。
- `security_id` 为空表示身份表里没有覆盖这一行的区间，数据照常返回。
- 身份来自 Massive 的参考数据（每个代码只有现持有者或最后一个持有者）和 Alpaca 的更名记录（2020 年起才密集）。更早的更名只有新旧代码的 FIGI 相同才能接上。Massive 没给 FIGI 的证券（多是早年退市的）由 [OpenFIGI](https://www.openfigi.com/api) 按代码补上，名称对得上才采用。落在所有区间之外的行情照样保存，`security_id` 为空，不会算到现在的持有者头上；区间从 1970 年起、中间没有断点的代码，前任的行情仍会算到现持有者头上，除非同一 FIGI 的旧代码表明它是哪天接过来的（如 CHFC 2019 年改名 TCF，之前的 TCF 行情归原来的 TCF Financial）。同一 FIGI 下同时交易的两个代码（股票和它的配股权、ETN 的新旧两期）只有一个用 FIGI。Massive 每个代码只留一条记录，代码被别的证券复用后旧持有者就从它的列表里消失（ANSS 现在是一只 ETF，Ansys 不见了）；湖会记住见过的旧持有者，让它保留这个代码到退市那天。

每个数据集声明自己欠什么：日线每个交易日一行（2016 年起），身份表每周重建一次，公司行动和 SEC 数据每天刷新一次。`update` 只做到期的事，`status` 的 coverage 一列说明每个数据集是否到期、缺哪些交易日。`--identity`、`--actions` 强制立即刷新。

OpenFIGI 不要密钥也能用，但每分钟只答 25 个请求、每个 10 个代码，第一次补全要一个多小时（一个全市场湖约 1.7 万个代码、70 分钟）；**建议申请它的免费密钥**（[openfigi.com/api](https://www.openfigi.com/api)，填进凭证文件的 `[openfigi] api_key` 或 `OPENFIGI_API_KEY`），之后每分钟 250 个请求、每个 100 个代码，几分钟就够。之后每周重建只问新出现的代码，和仍在上市却还没有 FIGI 的代码。

每次成功的 `update` 结束时清理旧快照：保留最新的、最近 7 天的和每个数据集最近一次写入的快照，其余过期，只被它们用到的文件 24 小时后删除（`usequity clean` 手动执行，`--dry-run` 只看不删）。钉住更早的快照读取（`snapshot=`）在清理之后会失败。

`usequity schedule install` 每天纽约时间 06:30 运行 `update`（这时上一个交易日的行情已定，SEC 也发布了前一天的索引）。macOS 用 launchd，Linux 用 systemd 用户定时器，电脑睡着错过的会在醒来后补跑。输出写在湖的 `logs/update.log`，每次运行的结果记在 `logs/runs.jsonl`。`schedule status` 查看，`schedule remove` 移除。macOS 上按本机时间计划，美国和本地夏令时切换日期不同的几周里会差一小时。

## 开发

```sh
sh scripts/check.sh
```

本地与 CI 共用同一检查脚本，覆盖锁文件、Ruff、临时湖的 CLI 流程和 pytest。首次准备环境时先运行 `uv sync --locked`，并在临时湖执行一次 `usequity init` 以缓存 DuckDB 扩展。检查流程使用本地缓存和测试数据，无需供应商凭证。

`src/usequity/datasets/` 定义表结构、覆盖要求和派生规则，`sources/` 负责供应商接口和原始响应解析。`market.py` 集中注册数据集和来源角色，`update.py` 编排日更与回补，`open_lake()` 是 Python 读取入口。新增数据集时在 `market.py` 注册，并将需要自动刷新的任务接入更新流程。
