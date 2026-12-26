# Use the depositary ratio and skip wrong units

Schema 2 adds `shares_per_security` and the flags `unit_error` and
`ads_ratio_unknown`. Before multiplying a count by a price, drop rows with
either flag and divide `shares` by `shares_per_security`. `shares` itself is
still the number the cover reported.

Run `useq sync` to rebuild share counts and valuations. ADRs whose filings
state no ratio lose their `market_cap`, `pe_ttm`, `pb` and `ps_ttm`, which
were wrong before. The `market_cap` pool changes on days when a wrong count
had put a company in it.
