from __future__ import annotations

from equitylake_core.coverage import Coverage
from equitylake_core.intervals import Interval
from equitylake_core.spec import DatasetSpec, Rule

#: Rebuilt as a whole once a week.
WEEKLY = Coverage("week", by="write")

SECURITIES = DatasetSpec(
    name="securities",
    description=(
        "One row per security the lake knows of, listed or delisted, with the attributes "
        "of its latest ticker. `security_id` stays with the security through ticker "
        "changes. It is the share-class FIGI (BBG...) when one is known, the same in every "
        "lake; otherwise it is this lake's own (US and seven digits)."
    ),
    columns={
        "security_id": "VARCHAR",
        # The ticker it trades under now, or last traded under.
        "symbol": "VARCHAR",
        "name": "VARCHAR",
        # The reference source's type code: CS, ADRC, ETF, FUND, PFD, WARRANT, ...
        "type": "VARCHAR",
        "exchange": "VARCHAR",
        "cik": "VARCHAR",
        "figi": "VARCHAR",
        "share_class_figi": "VARCHAR",
        # Who gave the FIGIs: the reference list's vendor, or openfigi.
        "figi_source": "VARCHAR",
        "active": "BOOLEAN",
        "delisted": "DATE",
        "source": "VARCHAR",
    },
    key=("security_id",),
    coverage=WEEKLY,
)

ATTRIBUTES = DatasetSpec(
    name="security_attributes",
    description=(
        "The tickers each security traded under, from when to when (both days included), "
        "with what the reference list says of each ticker. An empty `end_date` is still "
        "running; an empty `start_date` means the start is not known (the security was "
        "trading when the lake's bars begin, or has no bars). One ticker never means two "
        "securities on one day; a ticker on a day outside every interval is not identified. "
        "`name`, `type` and `exchange` are the ticker's current or last values from the "
        "reference list (it keeps no history of them), empty for a ticker it no longer lists."
    ),
    columns={
        "symbol": "VARCHAR",
        "start_date": "DATE",
        "end_date": "DATE",
        "security_id": "VARCHAR",
        "name": "VARCHAR",
        "type": "VARCHAR",
        "exchange": "VARCHAR",
        # What ties the interval to its security: directory, name_change, figi, retired
        # or earlier_holder.
        "basis": "VARCHAR",
        # Where `start_date` comes from: stated (a ticker change or a handover says so),
        # first_bar (the first stored bar, after the lake's first session) or unknown.
        "start_basis": "VARCHAR",
        # How the interval ended: listed (still running), renamed (the security went on
        # under another ticker) or delisted.
        "status": "VARCHAR",
        # regular, or when_issued: a ticker with a `w` suffix that traded the security
        # before its issue, beside the regular-way ticker. Reads by security leave its rows
        # out, so a security has one bar a day.
        "line": "VARCHAR",
    },
    key=("symbol", "start_date"),
    coverage=WEEKLY,
    interval=Interval(over=("symbol",)),
    rules=(
        Rule("start_basis_known", "start_basis IN ('stated', 'first_bar', 'unknown')"),
        Rule("status_known", "status IN ('listed', 'renamed', 'delisted')"),
        Rule("line_known", "line IN ('regular', 'when_issued')"),
        Rule("start_known_or_said", "(start_date IS NULL) = (start_basis = 'unknown')"),
    ),
)
