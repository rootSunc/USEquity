# Count delistings the source leaves undated

The reference list gives no delisting date for some inactive securities,
Anadarko and U.S. Steel among them. They now have a `delisting` event on the
day after their last bar, with a reason like any other. `delist_date` in
`securities` stays empty for them.

Run `useq sync` to rebuild. Counts of delistings per year and reason rise,
and some `continues` reasons change because an inactive security without a
date no longer counts as a successor.
