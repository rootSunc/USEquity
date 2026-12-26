# Check adjusted prices

If your study covers the RLYB to AVZO ticker change on November 23, 2026,
refresh corporate actions with `useq sync`. Check the first AVZO return
and confirm that the price tables are up to date.

Expect one reverse split and one cash payment. The
[Nasdaq notice](https://www.nasdaqtrader.com/TraderNews.aspx?id=ECA2026-839)
quotes USD 13.90 per old share, equivalent to USD 27.80 per new share.
The return assigns no value to the contingent right. Keep your earlier
snapshot if you need to reproduce the original result.

## Spin-offs and share exchanges

About 90 distributions from 2016 to 2026 that the vendors lack or report as
splits now use the terms in the issuer's filing. `ret` includes the shares
received, `retx` shows the parent's fall, and `share_factor` stays 1 because
the share count did not change. Danaher on July 5, 2016 and IBM on November 4,
2021 are examples. An exchange of every share for new ones under the same
ticker, such as Uniti's on August 4, 2025, now counts as a split.

Run `useq sync` to rebuild corporate actions, factors and returns. Keep your
earlier snapshot if you need to reproduce a result that used share counts,
volume or `retx` across these dates.

## Historical reverse splits

For a security that changed tickers, check the split history under both
tickers. Count each reverse split once. If an earlier migration left gaps,
review the original split archive and the rejected rows. Restore missing
corporate actions before refreshing adjustment factors and returns together.

For RRD on October 3, 2016 and HLT on January 4, 2017, include both
spin-offs with each consolidation. Each distribution is stated per
post-split parent share. For CSCIF on July 7, 2026, the continuing
shares reflect the combined effect of the 1-for-150 and 50-for-1 legs.
The original source reports are kept for comparison.

Match share actions to the class trading on the ex-date. When vendors list
both the current and historical tickers, keep one observation per source
and distinct set of terms. SNMP's July 2023 suspension delays the price
comparison until trading resumed on July 31. Recompute returns after factors.
