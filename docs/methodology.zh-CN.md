# 方法论

各数据集的研究口径：一行代表什么、何时可知、以及来源本身带来的缺口。列的含义见各数据集的
`description`（`open_lake().registry["returns"].description`）。当前这座湖测到的缺口由
`useq check` 报告。

除另有说明外，价格、身份和交易日历从 2016 年起。SEC 表只覆盖湖跟踪的发行人。

## 日历与身份

### `trading_calendar`

1994 年起至明年年底的美股常规交易日，含开盘、收盘，以及是否 13:00 美东收盘。没有行的日子不是交易日。对齐日频序列时用这张日历，不要用工作日。

### `securities`、`security_attributes`、`security_aliases`

证券是股份类别，不是代码。有股份类别 FIGI 时，`security_id` 就是它；否则用首个代码和起始日的哈希，重建时靠 `security_aliases` 保持稳定。`security_attributes` 是代码历史：哪只证券在哪些天持有哪个代码。

更名把同一证券的新旧代码接起来。同一天的对向报告（`GLT`↔`MAGN`）只保留旧代码当天之前确实有成交的那一侧；反向那条会把被重新启用的代码配上另一家公司的行情。两边在互换前一天都有成交的，才是真正的互换，两条都保留。

`load(..., symbols=["META"])` 返回 Meta 在 FB 和 META 下的行。研究按 `security_id` 分组。起始日为空的区间，起点早于湖能确定的日期。

### `security_events`

上市、更名和退市。退市原因从发行人当天前后的申报读取（并购、破产、交易所摘牌、SPAC 清算等）。一只证券最多退市一次。

## 价格与公司行动

### `daily_bars`

2016 年起的未复权常规时段日线，每个代码每个交易日一行。`symbol` 是当天的代码。`close` 在 `official_closes` 有官方收盘时用官方收盘，否则用最后成交；`last` 始终是最后成交。优先股、权证、权利和单位不覆盖。OTC 不覆盖。

### `official_closes`

合并行情里的官方收盘成交，否则用收盘集合竞价。约 5% 的行与最后成交不同。

### `corporate_actions`、`adj_factors`

拆股、分红、分拆、并购、权利和无价值摘牌。`adj_factors` 按除权日重述更早的价格和股数，类似 CRSP 的 `cfacpr` / `cfacshr`。收盘价在更晚的交易日才显示出拆股的，记在那一天（`split_redated`）。来源没有记录的反向拆股，可凭十倍跳价、成交量和 8-K 第 5.03 条推断（`split_inferred`）；没有 8-K 时只标记该日。

### `returns`

每根日线一行。`ret` 是同一证券上一根日线到本根的总收益，含现金分红和分拆；`retx` 不含分配。首根、连续 20 个及以上交易日无成交、次日收回的十倍错价、以及推断拆股当天，收益为空。退市证券最后一根上，`delisting_return` 是持有人实际所得的收益（可知时）。

## 利率

### `treasury_rates`

财政部 1990 年起的每日平价收益率曲线，单位为年化百分比。日期跟债券日历。日度无风险利率取该交易日最近一个已公布日的 1 个月或 3 个月利率。

## 卖空

### `short_volume`

FINRA 2016 年起的每日卖空成交量。只含场外（TRF/ADF），不是全市场，因此 `short_volume / total_volume` 是这一部分的比率。2018-08-01 起用合并文件；此前把各设施文件加总。

### `short_interest`

FINRA 2017-12-29 起每月两次的空头持仓，含交易所上市和 OTC。`published` 取结算后第 10 个交易日，晚于 FINRA 通常发布日，因此时点读取偏晚而不偏早。

### `fails_to_deliver`、`security_cusips`

SEC 2009-07 起的未能交收，按 CUSIP 和当天代码（去掉标点：`BRKB`）。`published` 取半月结束后一个月。哥伦布日、退伍军人节等结算假日是股票交易日但没有 FTD 文件，覆盖按月计。`security_cusips` 在 2016 年起已解析日中至少九成指向同一证券时，把 CUSIP 对到该证券。2016 年前已停用、或从未出现未能交收的 CUSIP 没有行。

## SEC

### `issuers`、`filings`

湖跟踪的发行人，以及 EDGAR 列在其下的全部申报。`accepted_at` 是内容最早可知的时刻。湖未跟踪的发行人的申报不在 `filings` 里。

### `financial_facts`、`fundamentals`

无维度的 XBRL 事实，以及一小套标准科目。数值按申报原样。`fundamentals` 在申报只给年初至今时，对累计现金流和第四季度做差分。IFRS 申报人不在 `fundamentals` 里。

季度差分以累计数所属申报的受理时刻为上限，之后受理的更正不会倒改旧申报的差分。读取截点可以是纽约日期（含当日），也可以是带时区的精确时间。同秒受理时优先用同一申报中的前期数，再按申报编号降序打破平局。缺少受理时刻的事实不参与时点查询或差分。历史快照的时点查询也适用这套规则。完成 SEC 数据填充后，可用 `useq repair --fundamentals` 在新快照里重建存量表。

### `industry_classification`

SEC SIC 随时间的变化。SEC 只公布当前代码，因此历史从湖开始跟踪该发行人那天起算。

### `filing_events`、`earnings_announcements`

每份 8-K 的每个条目作为一个事件，以及以 8-K 提交的财报。`reaction_date` 是受理之后第一个收盘的交易日。从未提交 8-K 的新闻稿不在这里。8-K 往往比新闻稿晚几分钟到几小时。

### `cover_pages`、`shares_outstanding`

封面页股数；封面、股类映射或唯一上市普通股能确定时，对到上市证券。对不上的行保留并打标。股数按申报原样，之后的拆股不调整。`useq check` 报告对上证券的比例。

### `insider_transactions`、`insider_owners`、`insider_footnotes`

表格 3、4、5 的每一行。2006 年起的季度来自 SEC 数据集，价格和数量四舍五入到两位小数。最近一个已公布季度之后的申报，以及 2003-06-30 至 2005-12-31 的权属 XML，从申报原文读取，季度到来后仍保留原文。脚注正文入库；哪一字段引用了脚注仍以申报原文为准。

每轮优先读取近期 XML，最多 5,000 份。历史 XML 和缺失脚注各有独立限额，分别为 500 份和 100 份。历史请求失败后，系统按申报编号等待 12、24、48、96 小时，之后每次最多等待 7 天。重试时间写入湖内 `logs/insider-retries.json`。用 `useq status` 查看每轮请求、成功、空答复、失败、延期和净积压。仅历史请求失败时，运行记录为 `degraded`，允许按原保留规则清理。近期失败或写入异常仍会报错并阻止清理。

一行在 `filings.accepted_at` 可知。季度数据里湖未跟踪的发行人没有 `filings` 行，时点读取看不到它们。`useq check` 报告这一数量、尚未读取的 2003–05 XML，以及 2006 年以来仍欠的 XML。

### `institutional_holdings`、`institutional_reports`

2013-04 起的表格 13F，按申报中的 CUSIP。价值在单位核对后以美元计（`value_unit`）。通过 `security_cusips` 连到证券。`useq check` 报告能连上的 13F 价值占比，以及已存的最晚申报日：日更每次只读一批数据包，新湖要多次运行才能填完 13F。可知时刻为申报日结束。
