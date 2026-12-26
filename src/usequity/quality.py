"""Coverage at a single stored snapshot. Identity is resolved on the observation day."""

from __future__ import annotations

from uuid import uuid4

import polars as pl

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
              ELSE coalesce(s.asset_type, 'unknown') END AS kind,
         coalesce(list_contains(c.flags, 'unit_error'), false) AS wrong_unit,
         coalesce(list_contains(c.flags, 'ads_ratio_unknown'), false) AS no_ratio
  FROM shares_outstanding c LEFT JOIN securities s USING (security_id)
)
SELECT {_KEYS} count(*) AS records, count(security_id) AS assigned,
    count(DISTINCT security_id) AS securities,
    count(*) - count(security_id) AS unresolved,
    count(*) - count(accepted_at) AS no_acceptance,
    count(*) FILTER (WHERE wrong_unit) AS unit_errors,
    count(*) FILTER (WHERE no_ratio) AS ads_ratio_unknown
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


def extreme_returns(found: Views) -> pl.DataFrame:
    """Review candidates with point-in-time ownership and actual trading evidence.

    Review is separate from return calculation. A large warrant move or a
    penny price is neither proof of a bad print nor a reason to erase one.
    """
    return found.frame(f"""
        WITH jumps AS (
           SELECT symbol, trade_date, prev_date, retx FROM returns
           WHERE len(flags)=0 AND (retx <= -0.9 OR retx >= 9)
        )
        SELECT b.trade_date,b.symbol,a.security_id,a.asset_type,b.prev_date,b.retx,
               p.close AS prev_close, c.close, c.volume, c.close_basis,
               CASE WHEN a.security_id IS NULL THEN 'unresolved'
                    WHEN c.volume=0 OR p.volume=0 THEN 'zero_volume'
                    WHEN a.asset_type IN ('WARRANT','RIGHT','UNIT') THEN 'warrant_right_unit'
                    WHEN least(p.close,c.close)<0.1 THEN 'below_ten_cents'
                    WHEN a.asset_type='CS' THEN 'common_stock'
                    ELSE 'other' END AS review
        FROM jumps b LEFT JOIN security_attributes a ON {_HOLDS}
        LEFT JOIN daily_bars c ON b.symbol=c.symbol AND b.trade_date=c.trade_date
        LEFT JOIN daily_bars p ON b.symbol=p.symbol AND b.prev_date=p.trade_date
        ORDER BY b.trade_date,b.symbol
    """)


def delisting_gaps(found: Views) -> pl.DataFrame:
    """One outstanding exit per event with a last bar, and the missing evidence.

    The filing-based reason is a routing hint. A successor with the same CIK
    need not represent the same holding. A known cash leg does not settle a
    contingent right or a stock deal whose receiving security cannot be priced.
    """
    from usequity.datasets.returns.derive import MERGER_BEFORE, MERGER_DAYS

    return found.frame(f"""
        WITH terminals AS (
            SELECT a.security_id,b.trade_date,b.symbol,b.delisting_return,b.delisting_basis
            FROM returns b JOIN security_attributes a ON {_HOLDS}
            WHERE b.delisting_return IS NOT NULL OR list_contains(b.flags,'{DELISTING_RETURN_MISSING}')
        ), missing AS (
            SELECT e.security_id,e.symbol,e.last_trade,e.event_date,e.reason,e.cik,
                   e.successor,e.accession,s.asset_type,t.symbol AS last_symbol,t.delisting_basis
            FROM security_events e LEFT JOIN securities s USING(security_id)
            LEFT JOIN terminals t ON e.security_id=t.security_id AND e.last_trade=t.trade_date
            WHERE e.event_type='delisting' AND e.last_trade IS NOT NULL
            QUALIFY row_number() OVER (
                PARTITION BY e.security_id,e.event_date
                ORDER BY t.delisting_return IS NULL,t.symbol<>e.symbol,t.symbol
            )=1 AND t.delisting_return IS NULL
        ), candidates AS (
            SELECT m.*,c.ex_date,c.new_symbol,c.new_shares,c.cash,c.currency,c.source
            FROM missing m LEFT JOIN corporate_actions c
              ON c.symbol IN (m.last_symbol,m.symbol)
              AND c.action_type='stock_merger'
              AND c.ex_date BETWEEN m.last_trade-{MERGER_BEFORE.days} AND m.event_date+{MERGER_DAYS.days}
            QUALIFY row_number() OVER (
                PARTITION BY m.security_id,m.event_date ORDER BY c.ex_date,c.seq,c.symbol
            )=1
        )
        SELECT *,CASE
            WHEN last_symbol IS NULL THEN 'terminal_row'
            WHEN ex_date IS NOT NULL AND new_symbol IS NULL THEN 'recipient_identity'
            WHEN regexp_matches(new_symbol,'^[0-9A-Z]{{3}}(CVR|ESC)[0-9A-Z]{{3}}$') THEN 'contingent_right'
            WHEN ex_date IS NOT NULL OR delisting_basis='continuation' THEN 'recipient_quote'
            WHEN reason='bankruptcy' THEN 'plan_recovery'
            WHEN reason='continues' THEN 'class_continuity'
            WHEN reason='merger' THEN 'closing_terms'
            WHEN reason IN ('exchange_removal','voluntary') THEN 'post_exchange_outcome'
            WHEN reason='de_spac' THEN 'combination_or_redemption'
            WHEN reason='no_cik' THEN 'issuer_identity'
            WHEN reason='foreign_filer' THEN 'foreign_settlement'
            WHEN reason='no_filings' THEN 'filing_window'
            ELSE 'unclassified' END AS obstacle
        FROM candidates ORDER BY last_trade,security_id
    """)


def review(found: Views) -> dict[str, list[dict]]:
    """Machine-readable evidence to accompany aggregate verification counts."""
    have = set(found.datasets)
    reports = {}
    for table in ("insider_owners", "insider_footnotes"):
        if {"filings", table} <= have:
            reports[table] = found.frame(f"""
                SELECT count(*) AS records,
                    count(*) FILTER (WHERE f.accepted_at IS NULL) AS hidden_records,
                    count(DISTINCT r.accession) FILTER (WHERE f.accepted_at IS NULL) AS hidden_filings
                FROM {table} r LEFT JOIN filings f USING(cik,accession)
            """).to_dicts()
    if {
        "security_events",
        "securities",
        "security_attributes",
        "returns",
        "corporate_actions",
    } <= have:
        reports["delisting_gaps"] = (
            delisting_gaps(found)
            .group_by("asset_type", "reason", "obstacle")
            .len("records")
            .sort("asset_type", "reason", "obstacle")
            .to_dicts()
        )
    if "corporate_actions" in have:
        reports["action_sources"] = found.frame("""
            SELECT year(ex_date) AS year,source,action_type,count(*) AS records,
                count(*) FILTER(WHERE cross_check='ratio_differs') AS disagreements
            FROM corporate_actions GROUP BY ALL ORDER BY 1,2,3
        """).to_dicts()
    if {"returns", "security_attributes", "daily_bars"} <= have:
        records = extreme_returns(found)
        reports["extreme_returns"] = [
            dict(
                row,
                trade_date=str(row["trade_date"]),
                prev_date=str(row["prev_date"]) if row["prev_date"] else None,
            )
            for row in records.iter_rows(named=True)
        ]
    if "daily_bars" in have:
        # Keep the numerator and denominator. Half days can change turnover
        # without changing the number of listed or actively trading symbols.
        reports["sessions"] = found.frame("""
           SELECT trade_date::VARCHAR AS session,count(*) AS bars,
                  count(*) FILTER(WHERE volume>0) AS traded, count(*) FILTER(WHERE volume=0) AS idle,
                  count(*) FILTER(WHERE volume>0 AND close_basis='last_sale') AS last_sale
           FROM daily_bars GROUP BY trade_date ORDER BY trade_date DESC LIMIT 21
        """).to_dicts()
    return reports


def _positions(found: Views, holdings: pl.DataFrame, query: str) -> pl.DataFrame:
    """Bind the caller's sample for one query without shadowing a lake table."""
    positions = holdings.select("trade_date", "security_id", pl.col("weight").cast(pl.Float64))
    if (
        positions.schema["trade_date"] != pl.Date
        or positions.schema["security_id"] != pl.String
        or any(positions.null_count().row(0))
        or not positions["weight"].is_finite().all()
        or positions.select("trade_date", "security_id").is_duplicated().any()
    ):
        raise ValueError("Supply one dated, finite weight per security")
    name = "_positions_" + uuid4().hex
    found.con.register(name, positions)
    try:
        return found.frame(query.replace("{positions}", name))
    finally:
        found.con.unregister(name)


def research_coverage(found: Views, holdings: pl.DataFrame) -> pl.DataFrame:
    """Per selection date, count holdings and gross weights passing each data filter.

    Supply trade_date, security_id, weight. Use the same share window as
    market-cap membership. A complete statement needs all four non-null
    items at the same period end in the prior 180 days, accepted before the
    selection day in New York. Unknown issuers stay in the denominator.
    """
    return _positions(
        found,
        holdings,
        """
        WITH sample AS (
           SELECT h.trade_date,h.security_id,abs(h.weight) AS weight,s.cik
           FROM {positions} h LEFT JOIN securities s USING(security_id)
        ), share_days AS (
           SELECT DISTINCT h.trade_date,h.security_id
           FROM sample h JOIN shares_outstanding x USING(security_id)
           WHERE h.trade_date-x.filed BETWEEN 1 AND 400 AND x.shares IS NOT NULL
             AND NOT coalesce(list_has_any(x.flags, ['unit_error', 'ads_ratio_unknown']), false)
             AND (x.accepted_at IS NULL OR CAST(x.accepted_at AT TIME ZONE 'America/New_York' AS DATE)<h.trade_date)
        ), observations AS (
           SELECT DISTINCT d.cik,d.period_end,d.item,CAST(f.accepted_at AT TIME ZONE 'America/New_York' AS DATE) AS known
           FROM fundamentals d JOIN filings f USING(cik,accession)
           WHERE d.item IN ('net_income','assets','revenue','operating_cash_flow')
             AND d.period_type IN ('instant','quarter') AND d.value IS NOT NULL
             AND d.period_end<=d.filed AND d.period_end>=(SELECT min(trade_date)-180 FROM sample)
        ), periods AS (
           SELECT h.trade_date,h.cik,d.period_end,
             bool_or(item='revenue') AS rev,bool_or(item='net_income') AS ni,
             bool_or(item='assets') AS assets,bool_or(item='operating_cash_flow') AS ocf
           FROM (SELECT DISTINCT trade_date,cik FROM sample) h JOIN observations d USING(cik)
           WHERE h.trade_date-d.period_end BETWEEN 1 AND 180 AND d.known<h.trade_date
           GROUP BY 1,2,3
        ), facts AS (
           SELECT trade_date,cik,bool_or(rev) AS rev,bool_or(ni) AS ni,bool_or(assets) AS assets,
              bool_or(ocf) AS ocf,bool_or(rev AND ni AND assets AND ocf) AS complete
           FROM periods GROUP BY 1,2
        ), panel AS (
           SELECT h.*,s.security_id IS NOT NULL AS has_shares,f.rev,f.ni,f.assets,f.ocf,f.complete
           FROM sample h LEFT JOIN share_days s USING(trade_date,security_id)
           LEFT JOIN facts f ON f.cik=h.cik AND f.trade_date=h.trade_date
        )
        SELECT trade_date,count(*) AS candidates,sum(weight) AS gross_weight,
           count(*) FILTER(WHERE has_shares) AS with_shares,sum(IF(has_shares,weight,0)) AS shares_weight,
           count(*) FILTER(WHERE ni) AS net_income,count(*) FILTER(WHERE rev) AS revenue,count(*) FILTER(WHERE assets) AS assets,
           count(*) FILTER(WHERE ocf) AS operating_cash_flow,count(*) FILTER(WHERE complete) AS all_four_same_period,
           sum(IF(complete,weight,0)) AS complete_weight,
           count(*) FILTER(WHERE complete AND has_shares) AS with_both,
           sum(IF(complete AND has_shares,weight,0)) AS both_weight
        FROM panel GROUP BY 1 ORDER BY 1
    """,
    )


def exit_exposure(found: Views, holdings: pl.DataFrame) -> pl.DataFrame:
    """Return one row per held exit on its last trade.

    Input weights are fractions of portfolio value at the last close.
    The scenarios change only missing terminal proceeds. Contributions
    are additive within a date, not a compounded multi-period return.
    """
    return _positions(
        found,
        holdings,
        f"""
        WITH terminals AS (
          SELECT a.security_id,b.trade_date,b.delisting_basis,b.delisting_return,
                 list_contains(b.flags,'{DELISTING_RETURN_ESTIMATED}') AS estimated
          FROM returns b JOIN security_attributes a ON {_HOLDS}
          WHERE b.delisting_return IS NOT NULL OR list_contains(b.flags,'{DELISTING_RETURN_MISSING}')
        )
        SELECT h.trade_date,h.security_id,h.weight,e.symbol,e.event_date,e.reason,
               t.delisting_basis,t.delisting_return,
               CASE WHEN t.delisting_return IS NULL THEN 'missing'
                    WHEN t.estimated THEN 'estimated' ELSE 'unestimated' END AS valuation,
               h.weight*coalesce(t.delisting_return,-1) AS no_recovery,
               h.weight*coalesce(t.delisting_return,-0.5) AS half_recovery,
               h.weight*coalesce(t.delisting_return,0) AS full_recovery
        FROM {{positions}} h JOIN security_events e
          ON h.security_id=e.security_id AND h.trade_date=e.last_trade AND e.event_type='delisting'
        LEFT JOIN terminals t ON t.security_id=h.security_id AND h.trade_date=t.trade_date
        ORDER BY h.trade_date,h.security_id
    """,
    )
