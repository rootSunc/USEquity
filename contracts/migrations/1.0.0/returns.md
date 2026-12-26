# Refresh return coverage

If you see `returns inputs` pending after upgrading, check that daily bars
and security history are available. Run `useq sync` and allow space for a
second copy of the table and temporary files. With no sources configured,
the refresh runs offline. A sync with sources enabled can also change the
input data.

Check the coverage report for estimated and missing delisting returns.
Rule version 4 keeps the same keys. When the first bar after a reverse
split arrives more than 30 calendar days later, the row keeps its previous
date and receives `stale_prev`. Both daily returns are empty. The next bar
can use the new close normally.

## Historical ticker and settlement corrections

Rebuild security identities before recomputing returns. An absence of bars
for 180 calendar days, or a gap longer than 30 days with a tenfold price
discontinuity after splits, now produces `stale_prev` and a missing return.
A confirmed cancellation can settle a specific class after the usual merger
window. The loss is recorded on the final bar for retrospective return
measurement. The holder could only learn the final terms when disclosed.
An unconfirmed bankruptcy or a missing acquirer price still has no valuation.

For stock consideration, use the first positive-volume close on or after the
event within ten calendar days. Zero-volume quotes can be carried from a
previous holder of the acquirer's ticker. Keep the valuation missing when
no traded price is available in that window.

## Class-specific proceeds

Rule version 6 uses reviewed issuer filings to bind a receipt to the outgoing
security, ticker and final bar. Refresh corporate actions before rebuilding
returns for historical mergers and cancellations. The price must be in the
units shareholders received. An issuer-confirmed opening date can precede
the receiving class's first directory entry. A conflicting owner still prevents
valuation. A cancellation without recovery may take effect long after trading
stops. Bankruptcy or an exchange deletion alone is insufficient.

Include two further values when reading `delisting_basis`. A `continuation`
bridges two security IDs at the first traded close of the receiving line.
Apply it once when tracking the holding across the change. It is not a
liquidation. A `redemption_estimate` uses the issuer's approximate per-share
proceeds for a full wind-down. It carries `delisting_return_estimated` and
can be nonzero. Filter on the flag to exclude both types of estimate.
None of these retrospective returns should be used as information available
on the last trading day.

## OTC outcomes

Version 7 reads optional `otc_settlements` records. The last exchange row
receives `otc_cash_merger`, `otc_stock_merger`, `otc_liquidation` or `otc_no_recovery` only for
the reviewed security, symbol and last trade. The result includes the
holding period after the exchange exit. Never combine it with a simulated
OTC sale. Use the settlement's publication date when filtering evidence.
Without reviewed rows, existing return calculations continue unchanged.

## Deferred cash on exchange exits

Version 8 adds `cash_distribution`. It includes the final proceeds of
a non-traded right or a liquidating trust unit per original share. Include
the initial merger cash only once. The date of the last exchange bar can
precede the last distribution by years. This value is retrospective.

## Mandatory successor shares

Version 9 flags an `otc_stock_merger` based on a reviewed pro rata stock
distribution followed by a merger as `delisting_return_estimated`.
The ratios are per original share before holder-level rounding. Filter
on the flag to exclude such estimates. Missing recipient prices still
produce a missing return. The columns and basis names are unchanged.

## Mandatory noncash distributions

Schema 7 and return rule 10 add `otc_property_estimate`. Include this
basis when filtering for `delisting_return_estimated`. The amount reflects
the property distributed to the original class at emergence, before holder
rounding. Later exercise decisions, expiration and successor distributions
are outside this return. Resync the derived table once. The existing keys
and daily return calculations are unchanged.
