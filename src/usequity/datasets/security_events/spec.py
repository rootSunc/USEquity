from __future__ import annotations

from equitylake_core.spec import DatasetSpec, Rule

LISTING, RENAME, DELISTING = "listing", "rename", "delisting"
EVENTS = (LISTING, RENAME, DELISTING)
#: Why a security left its exchange, from its issuer's filings around the day (first match).
REASONS = (
    "merger",
    "de_spac",
    "spac_liquidation",
    "bankruptcy",
    "exchange_removal",
    "voluntary",
    "continues",
    "foreign_filer",
    "no_filings",
    "unknown",
    "no_cik",
)


def _listed(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


SPEC = DatasetSpec(
    name="security_events",
    schema_version=2,
    description=(
        "What happened to each security, derived from `security_attributes`, `securities`, "
        "`filings` and `daily_bars`, recomputed when they change. `listing`: its first ticker "
        "began on `event_date` (only where that start is known; `basis` says how). `rename`: it went "
        "from `symbol` to `new_symbol` on `event_date`. `delisting`: its last ticker ended on `event_date`, "
        "its last bar was `last_trade`, and `reason` is read from its issuer's filings from a "
        "year before to 90 days after: merger, de_spac, spac_liquidation, bankruptcy, "
        "exchange_removal, voluntary, continues (another security of the same issuer and type "
        "trades on; `successor`), foreign_filer, no_filings, unknown, or no_cik. `accession` "
        "and `form` name the filing that decided it. When-issued tickers make no events."
    ),
    columns={
        "security_id": "VARCHAR",
        "event_date": "DATE",
        "event_type": "VARCHAR",
        "symbol": "VARCHAR",
        "new_symbol": "VARCHAR",
        "basis": "VARCHAR",
        "last_trade": "DATE",
        "reason": "VARCHAR",
        "cik": "VARCHAR",
        "form": "VARCHAR",
        "accession": "VARCHAR",
        "successor": "VARCHAR",
    },
    key=("security_id", "event_date", "event_type"),
    time="event_date",
    rules=(
        Rule("event_known", f"event_type IN ({_listed(EVENTS)})"),
        Rule("reason_only_for_delisting", f"(reason IS NULL) = (event_type <> '{DELISTING}')"),
        Rule("reason_known", f"reason IN ({_listed(REASONS)})"),
        Rule(
            "rename_names_both",
            f"event_type <> '{RENAME}' OR (symbol IS NOT NULL AND new_symbol IS NOT NULL)",
        ),
    ),
)
