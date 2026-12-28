# Drop counts tied to another issuer

`symbol_of_other_issuer` marks a count whose cover names the ticker of a
company that was reporting for itself, such as FutureFuel's `F`. The count
has no `security_id`. A filer whose name does not match the security is no
longer tied by the reference list's CIK alone.

`unit_error` now also covers a first count above 50 billion securities, a
rise of about a thousandfold blurred by an issue of shares, and the 1 to
1,000 shares a parent holds. Market values follow the last usable count, or
are empty without one.

Run `useq sync` to rebuild share counts and valuations. The `market_cap`
pool changes on days when a wrong count had put a company in it.
