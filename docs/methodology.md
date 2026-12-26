# Reading the datasets

Use `useq status` to check which dates are in your lake. Run `useq check`
to find gaps before using the data. In Python, inspect a table with
`open_lake().registry["returns"].description`.

## Calendar and identity

### `trading_calendar`

Use this table to align daily series to US trading sessions. It lists
regular opens and closes from 1994 through the end of next year. Check
the closing time for early closes at 13:00 New York time.

### `securities`, `security_attributes`, `security_aliases`

Group observations by `security_id` to follow a share class across ticker
changes. A ticker can later belong to a different company. Check the
dates in `security_attributes` for the ticker in use on a given day.
A missing start date means the exact start is unknown.

For example, `load("daily_bars", symbols=["META"])` can return both FB and
META rows. Check for missing IDs before joining tables. Use
`security_aliases` to look up earlier identifiers.

### The liquid universe

Set `universe="liquid"` to select up to 1,000 securities by dollar volume
over the previous 21 trading sessions. A rename carries turnover forward.
A watchlist ticker without an identity history cannot be linked across
renames. A member can have no bar on the selection day, so the number
of prices you load may be smaller than the membership count.

### `security_events`

Look up listings, ticker changes and delistings. Check the reported reason
and the last trading date before interpreting the final return.

## Prices and actions

### `daily_bars`

Read unadjusted regular-session prices from 2016, one row per ticker per
session. `symbol` is the ticker on that day. `close` uses the official close
when available and falls back to the last sale. `last` always shows the
last sale.

Filter by asset type and date when selecting common stocks. Some tickers
belong to preferred shares, warrants, rights or units. A reference type may
be the last known value. OTC prices are unavailable.

Alpaca bars can be readable while a session is still unverified. Check
`useq status` and retry `useq sync` after the reference source recovers.

### `official_closes`

Use this table to check the closing price reported on the consolidated
tape. It can differ from the last sale. Load missing history with
`useq sync --official-closes --start YYYY-MM-DD --end YYYY-MM-DD`.

### `corporate_actions`, `adj_factors`

Review splits, dividends, spin-offs, mergers, rights and removals here.
Use `adjust="qfq"` or `adjust="hfq"` for split-adjusted prices.
Use `adjust="total_return"` to include cash dividends and spin-offs.

Check the ex-date and security when a ticker has changed hands.
`split_redated` marks a change in the effective date. Verify inferred
splits marked `split_inferred` against the issuer's disclosures before use.

### `returns`

`ret` includes cash dividends and spin-offs. `retx` excludes distributions.
Both measure the change since the preceding bar of the same security.
Expect missing values on the first observation, after long trading gaps
and on some flagged prices or inferred splits.

Check `delisting_return` on the last bar of a delisted security. Treat
`delisting_return_estimated` as a last-close estimate and
`delisting_return_missing` as an unknown payout. See the
[delisting example](https://github.com/rootSunc/USEquity/blob/main/examples/README.md).

### Interpreting coverage

After `useq check`, open the console or inspect `quality` in
`logs/verify.json`. A blank year or type `all` indicates a subtotal.
A security can appear in more than one group.

- Review delistings without a last trade and unmatched records marked
  `unmarked`. A value without an estimate flag may still need verification.
- Check unresolved tickers separately. The percentage of share-count rows
  linked to a security does not measure market capitalization coverage.
- For insider trades, distinguish filing counts from transaction counts.
  Rows without a filing or acceptance time are unavailable in dated queries.

## Rates

### `treasury_rates`

The daily Treasury par yield curve starts in 1990. Yields are annual
percentages. The bond and equity calendars can differ. Use the latest
observation published by the date of your query.

## Short selling

### `short_volume`

FINRA short-sale volume starts in 2016. `short_volume / total_volume`
measures the fraction of reported off-exchange volume sold short (TRF/ADF).
It does not cover the whole market.

Use exact ticker case in MCP `query_dataset`. For example, `TpC` and `TPC`
identify different securities. Class separators appear as dots. Older
imports may still contain uppercase suffixes.

### `short_interest`

FINRA short interest covers listed and OTC securities twice a month
from December 29, 2017. For historical queries, `published` uses the
tenth session after settlement. This can be later than actual publication.

### `fails_to_deliver`, `security_cusips`

SEC failures to deliver start in July 2009. Look up a CUSIP or a ticker
without punctuation, such as `BRKB`. Check coverage by month. Equity
markets can trade on settlement holidays with no file.

For historical reads, `published` is one month after the end of the
reporting half-month. Use `security_cusips` to link a CUSIP to a security.
Some CUSIPs have no match, including those retired before 2016.

## SEC

### `issuers`, `filings`

Use `filings.accepted_at` to check when EDGAR accepted a disclosure.
Filings cover the issuers tracked by your lake.

### `financial_facts`, `fundamentals`

Use `financial_facts` for reported XBRL facts without dimensions.
`fundamentals` covers selected US GAAP items. Some quarterly amounts
come from year-to-date figures. IFRS filers are absent from this table.

Pass `as_of` to limit the query to filings accepted by the end of a
New York date or at or before a timestamp with a UTC offset. Later
amendments are excluded. Rows with unknown acceptance times are unavailable.
After importing older SEC data, refresh stored quarters with
`useq repair --fundamentals`.

### `industry_classification`

Look up an issuer's SEC SIC code. Historical coverage begins when the
lake started following that issuer.

### `filing_events`, `earnings_announcements`

Use `filing_events` for individual 8-K items. For earnings studies,
`reaction_date` is the first session whose close follows acceptance.
A press release may precede the filing by minutes or hours. Releases
without an 8-K are absent.

### `cover_pages`, `shares_outstanding`

Share counts appear as reported, without adjustment for later splits.
Check flags for unmatched shares and use `useq check` to review the
percentage linked to a security.

### `insider_transactions`, `insider_owners`, `insider_footnotes`

Read Forms 3, 4 and 5. Quarterly SEC data from 2006 rounds prices and
amounts to two decimals. Check the original filing for footnote references.
Coverage of older XML filings starts on June 30, 2003.

Run `useq status` to review deferred requests and remaining work. A
`degraded` run can leave historical filings incomplete. Run `useq check`
to see how many rows lack an acceptance time for historical queries.

### `institutional_holdings`, `institutional_reports`

Form 13F coverage starts in April 2013. Values are in dollars. Check
`value_unit` and join to securities through `security_cusips`. For dated
reads, holdings become available at the end of the filing day.

A new lake can take several syncs to fill this history. Run `useq check`
to see the latest filing date and the share of reported value linked to
a security.
