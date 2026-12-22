"""Coverage at a single stored snapshot. Identity is resolved on the observation day."""

from __future__ import annotations

from usequity.datasets.returns.spec import DELISTING_RETURN_ESTIMATED, DELISTING_RETURN_MISSING
from usequity.sql import Views

_HOLDS = (
    "a.symbol = b.symbol AND (a.start_date IS NULL OR a.start_date <= b.trade_date) "
    "AND (a.end_date IS NULL OR a.end_date >= b.trade_date)"
)

# The global and type totals are computed independently. A security may recur
# across years or types, so summing the distinct counts would overstate them.
_GROUPS = """
GROUP BY GROUPING SETS ((), (kind), (yr), (yr, kind))
ORDER BY grouping(yr) DESC, yr, grouping(kind) DESC, kind
"""
_KEYS = """
    yr AS year, CASE WHEN grouping(kind) THEN 'all' ELSE kind END AS type,
"""

_BARS = f"""
WITH cells AS (
  SELECT year(b.trade_date) yr, b.symbol, a.security_id,
         CASE WHEN a.security_id IS NULL THEN 'unresolved'
              ELSE coalesce(a.asset_type, 'unknown') END AS kind, count(*) n
  FROM daily_bars b LEFT JOIN security_attributes a ON {_HOLDS}
  GROUP BY ALL
)
SELECT {_KEYS} coalesce(sum(n),0)::BIGINT AS records,
    count(DISTINCT security_id) AS securities,
    coalesce(sum(n) FILTER (WHERE security_id IS NULL),0)::BIGINT AS unresolved,
    count(DISTINCT symbol) FILTER (WHERE security_id IS NULL) AS unresolved_tickers,
    coalesce(sum(n) FILTER (WHERE kind IN ('WARRANT','UNIT','RIGHT','PFD')),0)::BIGINT AS other_listings
FROM cells {_GROUPS}
"""

_DELISTINGS = f"""
WITH terminals AS (
  SELECT a.security_id, b.trade_date,
         bool_or(b.delisting_return IS NOT NULL) AS valued,
         bool_or(b.delisting_return IS NOT NULL AND
           coalesce(list_contains(b.flags, '{DELISTING_RETURN_ESTIMATED}'), false)) AS estimated
  FROM returns b JOIN security_attributes a ON {_HOLDS}
  WHERE b.delisting_return IS NOT NULL OR list_contains(b.flags, '{DELISTING_RETURN_MISSING}')
  GROUP BY a.security_id, b.trade_date
), events AS (
  SELECT year(e.event_date) yr, coalesce(s.asset_type, 'unknown') kind,
         e.security_id, e.last_trade, t.valued, t.estimated
  FROM security_events e LEFT JOIN securities s USING (security_id)
  LEFT JOIN terminals t ON t.security_id = e.security_id AND t.trade_date = e.last_trade
  WHERE e.event_type = 'delisting'
)
SELECT {_KEYS} count(*) AS events, count(DISTINCT security_id) AS securities,
    count(last_trade) AS with_last_trade, count(*) - count(last_trade) AS no_last_trade,
    count(*) FILTER (WHERE valued AND NOT estimated) AS unestimated,
    count(*) FILTER (WHERE estimated) AS estimated,
    count(*) FILTER (WHERE last_trade IS NOT NULL AND valued IS NOT TRUE) AS missing,
    count(*) FILTER (WHERE last_trade IS NOT NULL AND valued IS NULL) AS unmarked,
    count(DISTINCT security_id) FILTER (WHERE last_trade IS NOT NULL AND valued IS NOT TRUE)
        AS missing_securities
FROM events {_GROUPS}
"""

_SHARES = f"""
WITH counts AS (
  SELECT year(c.filed) yr, c.security_id, c.accepted_at,
         CASE WHEN c.security_id IS NULL THEN 'unresolved'
              ELSE coalesce(s.asset_type, 'unknown') END AS kind
  FROM shares_outstanding c LEFT JOIN securities s USING (security_id)
)
SELECT {_KEYS} count(*) AS records, count(security_id) AS assigned,
    count(DISTINCT security_id) AS securities,
    count(*) - count(security_id) AS unresolved,
    count(*) - count(accepted_at) AS no_acceptance
FROM counts {_GROUPS}
"""

_INSIDERS = f"""
WITH lines AS (
  SELECT cik, accession, year(filed) yr, coalesce(form, 'unknown') kind, count(*) n
  FROM insider_transactions GROUP BY ALL
), visible AS (
  SELECT l.yr, l.kind, l.accession, l.n,
         f.accession IS NULL AS absent, f.accepted_at IS NULL AS hidden
  FROM lines l LEFT JOIN filings f ON f.cik = l.cik AND f.accession = l.accession
)
SELECT {_KEYS} coalesce(sum(n),0)::BIGINT AS records,
    count(DISTINCT accession) AS filings,
    count(DISTINCT accession) FILTER (WHERE absent) AS no_filing,
    count(DISTINCT accession) FILTER (WHERE hidden AND NOT absent) AS no_acceptance,
    coalesce(sum(n) FILTER (WHERE hidden),0)::BIGINT AS hidden_records
FROM visible {_GROUPS}
"""


def breakdown(found: Views) -> dict[str, list[dict]]:
    """One row per year and type plus totals. Insider identity is a filing, never a ticker."""
    reports = {
        "delistings": (
            {"security_events", "securities", "returns", "security_attributes"},
            _DELISTINGS,
        ),
        "bars": ({"daily_bars", "security_attributes"}, _BARS),
        "shares": ({"shares_outstanding", "securities"}, _SHARES),
        "insiders": ({"insider_transactions", "filings"}, _INSIDERS),
    }
    results = {}
    for name, (required, query) in reports.items():
        if not required.issubset(found.datasets):
            continue
        if name != "insiders":
            results[name] = found.frame(query).to_dicts()
            continue
        # Each worker holds distinct accession sets for each grouping.
        # Limit the concurrent sets during this query on large filing archives.
        workers = int(found.value("SELECT current_setting('threads')"))
        try:
            if workers > 2:
                found.con.execute("SET threads = 2")
            results[name] = found.frame(query).to_dicts()
        finally:
            if workers > 2:
                found.con.execute(f"SET threads = {workers}")
    return results
