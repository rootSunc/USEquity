# Recompute returns across ticker handovers

Fourteen tickers that another company took over overnight now belong to two
securities, such as GOLD on January 2, 2019. The false return of that day is
gone, and the earlier holder has a delisting return where the terms are
known. A security's first return follows the first bar it traded in. About
350 ticker changes dated late by the source start on their first session, so
no return stretches across the days between.

`missing_spin_off_price` marks a bar on which shares of another company were
distributed at a price the lake does not hold. `ret` leaves their value out
and is too low. Filter these bars or supply the value yourself.

About 1,180 more delisted securities have a `delisting_return`. Some 270
mergers and ticker changes use the terms in the filing. Cash paid with a
contingent value right that never traded is a floor under the last close, and
a merger without terms or a price for its shares takes the last close. These
estimates carry `delisting_return_estimated`. Leave them out if a study needs
only confirmed proceeds.

About 100 securities whose ticker someone else took over later gain returns
and a delisting value; their bars had no `security_id` before. Shares exchanged
for others under the same ticker are priced on the new shares' first bar, and a
separation the source also calls a merger takes the last close.

A merger the source reports in several rows is worth all of what holders got,
not one row alone. Where they chose between cash and shares, the value is the
choice nearest the last close, or that close where it is more than 10% from
each. It carries `delisting_return_estimated`: a holder who chose otherwise got
another amount.

The source gives some mergers in part. Closing dividends, a second company's
shares and contingent value rights now count, from the filing (such as MDP,
GLOP and AUY). Terms no filing confirms that are more than 25% from the last
close, such as the redemption price of a warrant, are no longer used: the value
is that close, with `delisting_return_estimated`.

Every delisted security with a known last bar now has a `delisting_return`
or `delisting_return_missing`. Run `useq upgrade --apply`, then `useq sync`.
