# Adjustment factors rule v3 and contract v2

The new rule pairs the cash distribution and reverse split in
[Nasdaq ECA2026-839](https://www.nasdaqtrader.com/TraderNews.aspx?id=ECA2026-839)
when the security history links RLYB to AVZO on the applicable dates.
A cash amount of 13.90 USD per old share corresponds to 27.80 USD per
new share. The cash leg masks the split in unadjusted closes. Both factors
apply on November 23, 2026. No price is assigned to the contingent right.

The dataset version records the changed rule. Keys and columns stay the same.
With the old history present, refresh corporate actions and run the price
derivations with the same version. The incremental refresh checks notices
even when the vendor window starts after the event. Check for one cash
payment and one effective split, inspect the successor's first return and
confirm that no price derivation remains due. Preserve earlier snapshots
for research using the original information set.
