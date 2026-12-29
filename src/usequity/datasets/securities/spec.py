from __future__ import annotations

from datetime import time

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
        "changes. It is the share-class FIGI (BBG...) when one is known; otherwise US and ten "
        "hexadecimal digits of a hash of the first ticker and the day it started. Both are "
        "the same in every lake built from the same sources; an identifier the sources no "
        "longer support is kept in `security_aliases`."
    ),
    columns={
        "security_id": "VARCHAR",
        # The ticker it trades under now, or last traded under.
        "symbol": "VARCHAR",
        "name": "VARCHAR",
        # The reference source's type code: CS, ADRC, ETF, FUND, PFD, WARRANT, ...
        "asset_type": "VARCHAR",
        # vendor; or name, where the vendor gave none and the name and ticker read as common
        # stock (usequity.datasets.securities.types).
        "type_basis": "VARCHAR",
        "exchange": "VARCHAR",
        "cik": "VARCHAR",
        "figi": "VARCHAR",
        "share_class_figi": "VARCHAR",
        # Who gave the FIGIs: the reference list's vendor, or openfigi.
        "figi_source": "VARCHAR",
        "active": "BOOLEAN",
        "delist_date": "DATE",
        "source": "VARCHAR",
        # Whether `cik` is the issuer's, checked against SEC (usequity.datasets.securities.ciks):
        # ok, name_only, mismatch (`cik` removed), sec_ticker (SEC's list gives the listed
        # ticker to another registrant, whose CIK it takes), unknown or none.
        "cik_check": "VARCHAR",
        # The reference list's CIK where `cik` is not it: removed, or replaced by the CIK of
        # SEC's list or of the registrant that filed reports while the security traded.
        "vendor_cik": "VARCHAR",
    },
    key=("security_id",),
    coverage=WEEKLY,
    ready_at=time(6, 30),
    rules=(
        Rule(
            "cik_check_known",
            "cik_check IS NULL OR cik_check IN "
            "('ok', 'name_only', 'mismatch', 'sec_ticker', 'unknown', 'none')",
        ),
        Rule("type_basis_known", "type_basis IS NULL OR type_basis IN ('vendor', 'name')"),
        Rule("mismatch_has_no_cik", "cik_check IS DISTINCT FROM 'mismatch' OR cik IS NULL"),
    ),
)

ATTRIBUTES = DatasetSpec(
    name="security_attributes",
    description=(
        "The tickers each security traded under, from when to when (both days included), "
        "with what the reference list says of each ticker. An empty `end_date` is still "
        "running; an empty `start_date` means the start is not known (the security was "
        "trading when the lake's bars begin, or has no bars). One ticker never means two "
        "securities on one day; a ticker on a day outside every interval is not identified. "
        "`name`, `asset_type` and `exchange` are the ticker's current or last values from the "
        "reference list (it keeps no history of them), empty for a ticker it no longer lists."
    ),
    columns={
        "symbol": "VARCHAR",
        "start_date": "DATE",
        "end_date": "DATE",
        "security_id": "VARCHAR",
        "name": "VARCHAR",
        "asset_type": "VARCHAR",
        "exchange": "VARCHAR",
        # What ties the interval to its security: directory, name_change, figi, retired,
        # earlier_holder, exchange, dated_directory (the reference list as of a day inside
        # it) or dated_cusip (the CUSIP of its fails to deliver).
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
    ready_at=time(6, 30),
    interval=Interval(over=("symbol",)),
    rules=(
        Rule("start_basis_known", "start_basis IN ('stated', 'first_bar', 'unknown')"),
        Rule("status_known", "status IN ('listed', 'renamed', 'delisted')"),
        Rule("line_known", "line IN ('regular', 'when_issued')"),
        Rule("start_known_or_said", "(start_date IS NULL) = (start_basis = 'unknown')"),
    ),
)

ALIASES = DatasetSpec(
    name="security_aliases",
    description=(
        "Identifiers the lake no longer uses, each with the security that holds its "
        "intervals now: a security that gained, changed or lost its share-class FIGI, or "
        "whose first ticker or start the sources changed, and the lake's own identifiers "
        "from before the hashed ones (`id_rule`). `since` is the day the alias was made."
    ),
    columns={
        "alias": "VARCHAR",
        "security_id": "VARCHAR",
        "since": "DATE",
        # figi_gained, figi_changed, figi_lost, key_changed or id_rule.
        "reason": "VARCHAR",
    },
    key=("alias",),
    coverage=WEEKLY,
    ready_at=time(6, 30),
    rules=(
        Rule(
            "reason_known",
            "reason IN ('figi_gained', 'figi_changed', 'figi_lost', 'key_changed', 'id_rule')",
        ),
        Rule("alias_is_not_its_holder", "alias <> security_id"),
    ),
)
