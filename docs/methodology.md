# Methodology

Research notes for each dataset: what a row means, when it could be known, and
the gaps that follow from the sources. Column lists live in each dataset's
`description` (`open_lake().registry["returns"].description`). `useq check`
reports the measured gaps of the lake in front of you.

Prices, identity and the trading calendar start in 2016 unless a note says
otherwise. SEC tables follow the issuers the lake tracks.

## Calendar and identity

### `trading_calendar`

Regular sessions of the US listed-equity market from 1994 through the end of
next year, with the open, the close, and whether the close is 13:00 Eastern. A
day without a row is not a trading day. Use this calendar, not weekdays, to
align daily series.

### `securities`, `security_attributes`, `security_aliases`

A security is a share class, not a ticker. `security_id` is the share-class
FIGI when one is known, otherwise a hash of the first ticker and start, kept
stable across rebuilds in `security_aliases`. `security_attributes` is the
ticker history: which security held which ticker on which days.

Name changes join a security's old and new tickers. A same-day reciprocal
report (`GLT`↔`MAGN`) keeps the change whose old ticker actually traded; the
reverse would give the reused ticker the other company's bars. A true swap,
where both tickers traded the day before, keeps both changes.

`load(..., symbols=["META"])` returns Meta's rows under FB and META. Group
research by `security_id`. An interval whose start is empty began before the
lake can date it.

### The liquid universe

For each session we sum unadjusted close times volume across the preceding 21
market sessions per security. We use the interval active on each bar date,
then the regular ticker active on the selection day. A rename carries turnover
forward. A different security reusing that ticker starts with its own trades.
Expired lines, gaps in known identity, null owners and when-issued lines do
not qualify. A watchlist ticker absent from the entire identity table competes
under its own isolated key. Renames and reuse cannot be inferred for such a ticker.

One priced bar with volume in the window suffices. A missing bar consumes a
session without adding turnover. The selection day needs no bar, so loading
daily bars may return fewer rows than the number of members. A security with
multiple regular tickers contributes their combined turnover and uses the
lexicographically first active ticker. Rank by descending turnover, then by
that ticker ascending, keeping at most 1,000 securities.

### `security_events`

Listings, renames and delistings. The delisting reason is read from the
issuer's filings around the day (merger, bankruptcy, exchange removal, SPAC
liquidation, ...). A security is delisted at most once.

## Prices and actions

### `daily_bars`

Unadjusted regular-session bars from 2016, one row per ticker per session.
`symbol` is the ticker of that day. `close` is the listing venue's official
close when `official_closes` has one, otherwise the last sale; `last` is
always the last sale. The effective ticker interval may identify a preferred share, warrant,
right or unit. Some bars have no resolved identity. Filter by interval and asset type
when defining the population. Reference types can be current or last known values.
OTC is not covered.

For Alpaca daily syncs, a missing or unusable reference universe leaves
fallback bars provisional. They remain readable. The session stays incomplete
even when verification is disabled. A normal sync retries explicit gaps beyond
the ten-day window. When the reference recovers, it checks stored last sales,
fetches missing tickers and reopens official closes for new bars. An explicit
date range still limits the request.

### `official_closes`

The official-close print, else the closing auction, from the consolidated
tape. About 5% of rows differ from the last sale.

### `corporate_actions`, `adj_factors`

Splits, dividends, spin-offs, mergers, rights and worthless removals.
`adj_factors` restates earlier prices and share counts the way CRSP's
`cfacpr` / `cfacshr` do, per ex-date. A split the closes show on a later
session is dated to that session (`split_redated`). A reverse split no source
records can be inferred from a tenfold jump, volume and an 8-K item 5.03
(`split_inferred`); without the 8-K the session is only marked.

Massive files dividends under a ticker, which may have had two holders. A
dividend moves to the ticker its payer used on the ex-date unless the filed
ticker was itself trading then. If both were, Alpaca's record of the same day
and amount decides, and one it cannot settle stays as filed.

On November 23, 2026, the two-for-one consolidation of RLYB into AVZO
coincided with a special cash payment. The [Nasdaq notice](https://www.nasdaqtrader.com/TraderNews.aspx?id=ECA2026-839)
specifies 13.90 USD per old share, equivalent to 27.80 USD per new share.
When the two tickers identify the same security, the verified terms take
precedence over the raw price jump. The return includes the cash once and
assigns no price to the contingent value right.

### `returns`

One row per daily bar. `ret` is the total return from the previous bar of
the same security, cash dividends and spin-offs included; `retx` leaves
distributions out. Both are empty on the first bar, after 20 or more
sessions without a trade, on a tenfold print the next bar takes back, and
on a bar where a split is inferred. On a delisted security's last bar,
`delisting_return` is the return to what a holder got, when that is known.

### Interpreting coverage

A whole-lake `useq check` saves `quality` in `logs/verify.json`. The console uses the same
totals. A null year or type `all` denotes a subtotal. Count each security once within a
group. Distinct counts across groups can overlap.

- Delistings use the event year and the security's type. Events without a last trade
  stand alone. Match the rest by security and exact last trade. Values without the
  estimate flag have no independent guarantee. Estimates use the last close.
  Missing includes unmatched terminal records, counted separately as `unmarked`.
  Daily statistics count only terminal values and explicit missing flags.
- Bars use the trade year and inclusive ticker interval. Unresolved tickers are counted
  separately from securities. Share counts use filing year and the assigned security's
  type. Their assignment rate measures rows, so it cannot establish market cap coverage.
- Insider transactions use filing year and form. Match issuer CIK and accession. A
  missing filing or acceptance time hides lines in as-of reads. Count accessions and
  lines separately. Neither counts securities or measures the XML queue.

## Rates

### `treasury_rates`

The Treasury's daily par yield curve from 1990, in percent a year. Days
follow the bond calendar. For a daily risk-free rate take the 1-month or
3-month rate of the session's last published day.

## Short selling

### `short_volume`

FINRA daily short-sale volume from 2016. This is off-exchange trading only
(TRF/ADF), not the whole market, so `short_volume / total_volume` is a ratio
of that part. From 2018-08-01 the consolidated file is used; before that the
facilities' files are summed.

New short volume rows preserve ticker suffix case and convert class slashes
to dots. For example, `TpC` and `TPC` identify different securities. Older
imports uppercased tickers and are left unchanged. Files with a missing or
inconsistent row count, wrong dates or duplicate symbols remain due.
Use the exact case in MCP `query_dataset` for this dataset. Before consolidation,
a facility can report zero trades with a header and zero trailer. Another
facility must provide data for the session to count as answered.

### `short_interest`

FINRA short interest twice a month from 2017-12-29, exchange-listed and OTC.
`published` is the tenth session after settlement, later than FINRA's usual
posting, so a point-in-time read errs late rather than early.

### `fails_to_deliver`, `security_cusips`

SEC fails-to-deliver from 2009-07, by CUSIP and the ticker of the day
(punctuation stripped: `BRKB`). `published` is a month after the half-month
ends. Settlement holidays such as Columbus Day and Veterans Day are equity
sessions with no FTD file; coverage is counted by month. `security_cusips` ties a CUSIP to a security when at least nine in ten
of its resolved days from 2016 name that security. A CUSIP retired before
2016, or that never failed to deliver, has no row.

## SEC

### `issuers`, `filings`

Issuers the lake follows, and every filing EDGAR lists under them.
`accepted_at` is when the contents could first be known. A filing about an
issuer the lake does not follow is not in `filings`.

### `financial_facts`, `fundamentals`

XBRL facts without dimensions, and a small set of standard items. Values are
as reported. `fundamentals` differences cumulative cash-flow and Q4 figures
when a filing only reported the year to date. IFRS filers are not in
`fundamentals`.

Each cumulative difference uses only earlier figures accepted by the time
of its own filing. Later amendments cannot change that vintage. A query
cutoff includes either the whole New York date or the exact timestamp with
offset. The same filing wins ties for the earlier figure, then the greatest
accession. An unknown acceptance cannot enter a timed read or a difference.
This also applies to dated reads of old snapshots. After filling SEC data,
`useq repair --fundamentals` rebuilds stored vintages in a new snapshot.

### `industry_classification`

SEC SIC over time. SEC publishes only the current code, so history starts
when the lake started following the issuer.

### `filing_events`, `earnings_announcements`

Every 8-K item as an event, and earnings releases furnished on 8-K.
`reaction_date` is the first session whose close came after acceptance. A
release that never had an 8-K is not here. The 8-K often follows the
newswire by minutes or hours.

### `cover_pages`, `shares_outstanding`

Cover-page share counts, tied to a listed security when the cover, the
class map or a sole listed common stock identifies it. Untied rows are kept
and flagged. Counts are as reported; a later split is not applied.
`useq check` reports the share of counts that tied.

### `insider_transactions`, `insider_owners`, `insider_footnotes`

Every line of Forms 3, 4 and 5. Quarters from 2006 come from SEC's data
sets, which round prices and amounts to two decimals. Filings since the last
published quarter, and ownership XML from 2003-06-30 to 2005-12-31, are read
from the filing itself and kept when the quarter arrives. Footnote texts are
stored; which field cites a footnote is on the filing.

A run reads up to 5,000 current XML documents first. Separate budgets allow
500 historical filings and 100 missing footnotes. A historical failure
waits 12, 24, 48, 96 hours and then a week between attempts. The next
eligible time per accession is kept in `logs/insider-retries.json`.
`useq status` reports requests, successes, empty answers, failures,
deferrals and backlog change. Historical request failures mark the run
degraded and allow ordinary retention. Current failures and write errors
still fail the update and block cleanup.

A line is known as of `filings.accepted_at`. Quarterly rows whose issuer the
lake does not follow have no `filings` row, so a point-in-time read never
sees them. `useq check` reports that count, the unread 2003–05 XML, and
the XML still owed since 2006.

### `institutional_holdings`, `institutional_reports`

Form 13F from 2013-04, by CUSIP as filed. Values are in dollars after the
unit check (`value_unit`). Join to securities through `security_cusips`.
`useq check` reports the share of 13F value that joins, and the latest
filing stored: the daily update reads a slice of packages, so a new lake
fills 13F over several runs. Known from the end of the filing day.
