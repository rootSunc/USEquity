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
and the last trading date before interpreting the final return. A delisting
the source leaves undated is placed on the day after the last bar.

## Prices and actions

### `daily_bars`

Read unadjusted regular-session prices from 2016, one row per ticker per
session. `symbol` is the ticker on that day. `close` uses the official close
when available and falls back to the last sale. `last` always shows the
last sale. An official close more than about 20% outside the day's range is
not used when the stock traded; `official_closes` keeps it as reported.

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

### `otc_settlements`

This optional table records reviewed outcomes for shares that continued
over the counter. Follow FINRA Daily List moves and subsequent ticker
changes. Check the original share class, all intervening distributions,
split units and any rights retained by holders. A cancellation can still
entitle holders to warrants or a trust distribution. Record zero only when
the plan or a payment notice establishes that holders received nothing.

For cash and plan reviews, pass the class decisions and the full Daily List
history for the ticker chain to `validate_review`. Check the effective plan
and its exhibits against the [FINRA UPC advisory](https://www.finra.org/filing-reporting/regulatory-filing-systems/uniform-practice-code-upc/advisories)
and the paying agent's final terms. A reference identifies a document.
The reviewer must establish what that document grants the original class.
Leave conflicting terms, residual claims and elections without a known
allocation unresolved. A nontransferable subscription that expired without
exercise can be recorded separately in the decision.

Use the final USD rate per share outstanding at payment. Reconcile revisions
by distribution ID, including changes that remove an ex-date. Count each
distribution once at the share quantity then outstanding. Carry fractional
units through pure stock splits for the per-share return. Do not apply that
convention to a reverse/forward transaction with holder-specific cash-outs.
The publication date must cover the last supporting document, including a
later confirmation of an earlier bankruptcy outcome.

Use `otc_settlements_as_of` to limit the evidence by publication date.
Except for `property_estimate`, `proceeds` is cash per original share. A stock merger also delivers
`new_shares` of `recipient_id`. The Daily List effective date can precede
a frozen final exchange bar. ORF volume and the previous close in a fails
file can help model a hypothetical sale. Neither establishes terminal proceeds.

#### Warrants and stock distributed together

For a mandatory noncash distribution, pass a `warrants.WarrantPackage` to
`validate_review`. Keep the original issue filing, audited fresh-start
valuation, independent rate evidence and complete FINRA chain. Check the
holder class, all deliveries, any special election and the date of the
last evidence. The review digest binds those findings to the stored value.
The [Federal Register](https://www.govinfo.gov/app/collection/FR)
and [OTC Markets](https://www.otcmarkets.com/) provide public filings
that can document actual distribution rates and subsequent terminations.
Use `documents.public_pdf` with the permanent report link. Check the
issuer, series and dates in the report before using the figures.

Price each delivered series once at its issuer fair value on emergence.
For each series multiply units per original share by the value of the
series divided by the matching number issued. If the issuer reports only
a joint value allocated exclusively to old common, divide that amount by
the old common count once. Never average distinct strikes across different
claimant classes. Leave missing any unpriced leg, unresolved election,
conditional royalty or holder-dependent entitlement.

For `property_estimate`, `proceeds` is the resulting USD estimate per old
share. Exclude it from cash totals. The return basis `otc_property_estimate`
always carries `delisting_return_estimated`. This is a retrospective
estimate before rounding. A particular account may receive no whole
warrants. Track exercise costs, stock received on exercise, later cash
distributions, cancellations and expiry separately. Expiry of an unexercised
warrant does not establish its value on delivery.

### `returns`

`ret` includes cash dividends and spin-offs. `retx` excludes distributions.
Both measure the change since the preceding bar of the same security.
Expect missing values on the first observation, after long trading gaps
and on some flagged prices or inferred splits.

`missing_spin_off_price` marks a `ret` that leaves out shares received at an
unknown price.

Check `delisting_return` on the last bar of a delisted security. Treat
`delisting_return_estimated` as an estimate of the last close, redemption,
pro rata stock or delivered property, or merger terms where holders also got
a right that never traded or chose between cash and shares, and
`delisting_return_missing` as an unknown payout. A `continuation` bridges a
change in trading line. An `otc_` basis includes the later OTC holding
period. Both are retrospective. Avoid counting a handover, distribution or
simulated sale twice. See the
[delisting example](https://github.com/rootSunc/USEquity/blob/main/examples/README.md).

### Checking a distribution after an OTC transfer

Start with the security ID and last exchange bar. In
`usequity.datasets.otc_settlements`, `finra.follow_notices(fetcher, moves)`
takes verified market transfers and queries both sides of each reachable
ticker change. `finra.holding_path` traces a holding through dated actions
and stops at a new listing or terminal event. Check interim payments
separately. A cancellation can replace an announcement under a new list ID.
The distribution master ID links those revisions.

For manual review, `documents.public_pdf(documents.exhibit_fetcher(), url)`
reads supported public exhibits, including Canadian monitor filings and
publicly shared court PDFs. Access varies by case. Save the original, its
permanent link and the page that identifies the old common class. Record a
manual reading separately if only the public page can be inspected.
`broker.tracker()` returns the US public tracker page and its dated notices.
`broker.cash_notice` checks a reviewed USD rate at the precision displayed by
the broker. A pending action, stock election or write-off has no cash rate.
Never apply a quoted foreign-currency amount as USD.

For a new class review, bind two distinct citations to a `ClassProof`.
Record the governing terms, evidence of completion, beneficiary, effective
date and any remaining rights. Document the assumptions for an ordinary
public holder, including record dates and exclusions. A residual claim,
partial distribution, unresolved election or shareholder threshold keeps
the payout open. A court order can extinguish old shares well after an
asset sale. Check the monitor's closing certificate before recording zero.

Use the proof digest as the decision document and include it and both
references in the ledger evidence. Pass the decisions and archived documents
to `validate_review`. For a broker confirmation, retain the dated record
and the original page under `broker.URL` for replay. Keep the final FINRA
notice in its own column. Publication cannot precede the evidence used.
Returns include distributions per original share, with split adjustments
and no reinvestment. These retrospective values cannot establish what a
holder knew or could trade on the last exchange date.

#### Conditional rights and later payments

For a plan offering a voluntary alternative, review the position of a
continuing ordinary public shareholder who makes no affirmative election.
In `holders.Election`, identify the action and what a successful participant
receives. A default is admissible only when independent of account size and
registration, with no transferable choice and no remaining claim for that
holder. Include `Holder non-electing` in the evidence and the election in
`ClassProof`. A fixed cash default needs a separate broker confirmation.
An explicit zero here applies only to the non-electing branch. Exclude these
rows when studying participants in a settlement or a different election.
The marker is available in `otc_settlements.evidence` by security and last
trade date.

Do not infer a waiver from missing tax forms or assume that a holder opted
out of a release. Aggregate merger percentages do not give the allocation
to a non-electing account. For a quantity-dependent cash-out, use
`holders.CashOut` only with the verified registered, participant or plan
holder count. For example, a fewer-than-250 rule has a last eligible count
of 249. The larger position follows a different branch. Keep these
scenarios out of the security-level ledger.

Use `broker.escrow_payment` to verify a single USD payment on each leg of
a cash merger with a one-for-one escrow. The original paragraph must name
the separate escrow code, including its trailing caret. The later paragraph
must liquidate that same code. Verify the units, sale of all residual rights
and absence of other payments separately. Use `cash_with_escrow`, with the
two dated broker records stored together as the confirmation. The evidence
date must cover the last payment. A partial credit, a write-off, or a CVR
expiry alone leaves the total unresolved.

The public exhibit reader also accepts numbered
[OCC memos](https://infomemo.theocc.com/infomemos?number=47948), Omni Agent
Solutions case PDFs, and selected issuer and trustee attachments including
the [GWG trust agreement](https://gwgholdingstrust.com/wp-content/uploads/2023/08/GWG-Wind-Down-Trust-Agreement.pdf).
Check for superseding notices. Use statements about the underlying common
share. A rounded option deliverable for a contract on 100 shares can be
zero even when an individual share carries a fractional entitlement.
An exercise price, option expiration or delayed settlement cannot establish
the value of that entitlement.

#### Allocations, successor shares and fractions

Compare the exchange instructions with the issuer's acquisition table and
any subsequent adjustments. Keep the aggregate shares issued and cash paid
separate from an account's final allocation. Option payouts and cash for
fractions can be included in the accounting total. Check the named agent
in the final mailing, which can differ from the original agreement.
`broker.stock_notice` verifies one dated stock leg, including both tickers
and the exact published ratio. It cannot establish the fraction of a
non-elector's position assigned to that leg.

Use `holders.Allocation` for a confirmed account split. The two counts of
outgoing shares must sum to the eligible position. Interim dividends accrue
on the full position. Apply the holder's own cash-in-lieu provisions after
the exchange. A broker may retain fractions for beneficial owners while the
registered holder receives cash. For a plan requiring whole units, apply
`holders.whole_units` at each step to the verified aggregate holding.

A mandatory distribution of successor common stock can lead to another
OTC listing and a later stock merger. For this path, supply a
`bridge.StockBridge` to `review.validate_review`. Archive the class-specific
UPC table, the filing confirming issuance and the filing confirming the
merger. Check the units against the table heading. Debt and common stock
can share a notice. Check the transfer, cancellation, new listing and
merger as four distinct events, including any intervening distributions.
Exclude holder elections, cash-out branches and residual rights.

The security-level estimate multiplies both per-share ratios before
rounding and values the recipient at the first qualifying traded close
from the final FINRA effective date. It includes no separate fractional
cash payment. Look for `Pro rata estimate` in the settlement evidence and
`delisting_return_estimated` in the return flags. An account subject to
rounding can receive zero even when the estimate is positive.

The public exhibit reader accepts selected issuer Forms 8937 and DBS
custody notices. Distinguish effective-date tax valuations from sale
proceeds. For an outstanding escrow, search `institutional_holdings` by
its exact CUSIP and check the manager's later filings and amendments.
A zero reported value or a later omission cannot confirm extinguishment.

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

### `market_breadth`

Daily breadth covers regular-line common stocks and ADRs (`CS`, `ADRC`).
The advance ratio excludes unchanged securities. Moving averages use
50 or 200 sessions. The 52-week highs and lows use 252 sessions of
compounded total returns (`returns.ret`) across ticker changes. Dividends
are included, so a high can differ from a high based on closing prices alone.

### `valuation_metrics`

Daily point-in-time market capitalization and trailing valuation ratios
for regular-line common stocks and ADRs (`CS`, `ADRC`). Filings enter on
a session only when EDGAR acceptance is at or before 16:00 Eastern Time;
after-hours filings take effect on the following session. Filings without a
known acceptance time are excluded. Class share
counts are restated to the session's share units via non-inferred
`adj_factors.share_factor`. `issuer_market_cap` combines listed common
classes and cover-page unlisted classes so `pe_ttm`, `pb` and `ps_ttm`
stay consistent for multi-class issuers. If a share count is flagged, the
last eligible count can still be used for up to 400 days after its filing.
The `market_cap` universe ranks securities using the previous close and
requires both filing and acceptance before the selection day in New York.

## Rates

### `treasury_rates`

The daily Treasury par yield curve starts in 1990. Yields are annual
percentages. The bond and equity calendars can differ. Use the latest
observation published by the date of your query.

### `macro_indicators`

FRED supplies Cboe VIX (`VIXCLS`), ICE BofA US High Yield OAS
(`BAMLH0A0HYM2`) and the effective federal funds rate (`DFF`) as CSVs
without an API key. Missing observations are omitted. Since April 2026,
[FRED limits the high-yield spread download to the most recent three years](https://fred.stlouisfed.org/series/BAMLH0A0HYM2).
An existing lake can retain earlier downloads.

`obs_date` dates the observation. Publication may follow later, and a
refresh can replace a value with a revision. The CSVs lack release times
and [historical vintages](https://fred.stlouisfed.org/docs/api/fred/realtime_period.html).
Python and the CLI reject `as_of` for this table. Use `end` to select
observation dates and `snapshot` to reproduce a stored download. Neither
establishes what a trader knew on the observation date.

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
`fundamentals` maps selected US GAAP and IFRS (`ifrs-full`) concepts to
standard items. Coverage varies by item. Monetary facts must be reported
in USD, with no currency conversion. Some quarterly amounts come from
cumulative figures for the same taxonomy, concept and period start.

Pass `as_of` to limit the query to filings accepted by the end of a
New York date or at or before a timestamp with a UTC offset. Later
amendments are excluded. Rows with unknown acceptance times are unavailable.
After importing older SEC data, refresh stored quarters with
`useq repair --fundamentals`.

SEC's companyfacts service omits some reports, about one in twelve in
2026. Daily updates read those from the filing's own XBRL file. For older
reports, run `useq repair --filing-facts 2025-01-01`. It can be stopped
and run again. These rows have no `frame`.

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

An earlier filing can identify a share class for a later report. A later
filing cannot supply the missing mapping for an earlier report.

Some covers tag the count in the wrong unit, such as 89.8 billion shares
for 89.8 million. The `unit_error` check compares a new count with the last
usable count for the security or unmapped class. It checks jumps near a
factor of 1,000 and moves larger than about 3,162 times in either direction.
The first report has no comparison, so only one above 50 billion securities
is flagged. So are the 1 to 1,000 shares a parent holds. A genuine change may
be flagged.

`symbol_of_other_issuer` marks a cover that names the ticker of a company
reporting for itself. Its count has no `security_id`.

Consecutive filings on the new scale can confirm it. A decrease needs two
reports, an increase four because overstated counts can persist for several
quarters. The confirming report is usable from that point forward. It never
clears a flag on a previous report.

Depositary shares count the issuer's ordinary shares. Divide `shares` by
`shares_per_security` to get listed securities. The ratio comes from the
security title on the same cover, which most filings before 2020 lack. Rows
without one carry `ads_ratio_unknown`. The `market_cap` pool and
`valuation_metrics` skip both flags and use the ratio.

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

### Deferred cash from an exchange exit

`cash_distribution` measures the proceeds of a settled non-traded right
per original share for a continuing eligible public holder. The original
class and last exchange date must match. A known cash merger with a CVR
must also match the dated right identifier, ratio and initial cash.
The combined amount replaces that merger value. Do not add a separate
sale or another payment for the same right.

For example, the [SMTA trustee](https://www.smtaliquidatingtrust.com/)
reported three distributions of $0.50, $0.52 and $0.11 per unit. Each
outgoing share received one unit. The Reith CVR calculation for Steel
Connect applies to ordinary shares eligible for the litigation proceeds.
It excludes waived shares. Both outcomes use later evidence and are
unsuitable as contemporaneous signals on the last trading date.
