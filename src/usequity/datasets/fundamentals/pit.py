"""SQL counterpart of derive for a pinned, possibly pre-v2 snapshot.

The query cutoff limits visible filings. Each subtraction also has its own,
usually earlier ceiling: the acceptance of the cumulative statement itself.
"""

from __future__ import annotations

from usequity.datasets.fundamentals.derive import (
    COLUMNS,
    COMMON,
    ITEMS,
    MINORITY,
    MINORITY_BALANCES,
    MINORITY_PARTS,
    NET,
    PROFIT,
    QUARTER,
    YEAR,
)


def _items() -> str:
    # All literals come from the market's static concept list.
    rows = [
        f"('us-gaap', '{item.name}', '{item.kind}', '{item.unit}', '{concept}', {rank})"
        for item in ITEMS
        for rank, concept in enumerate(item.concepts)
    ]
    rows.extend(
        f"('ifrs-full', '{item.name}', '{item.kind}', '{item.unit}', '{concept}', {len(item.concepts) + rank})"
        for item in ITEMS
        for rank, concept in enumerate(item.ifrs_concepts)
    )
    return ",\n".join(rows)


def _parent_profit(facts: str) -> str:
    """``derive._parent_profit``: facts like ``financial_facts``, with the value as net income."""
    minority = ", ".join(f"'{c}'" for c in (MINORITY, *MINORITY_PARTS, *MINORITY_BALANCES))

    net = ", ".join(f"'{c}'" for c in NET)

    def stated(concept: str) -> str:
        return (
            f"max(value) FILTER (taxonomy = 'us-gaap' AND concept = '{concept}' AND days > 0)"
            " OVER same_period"
        )

    return f"""
        SELECT * EXCLUDE (share, common, net) REPLACE (value - share AS value)
        FROM (
            SELECT *,
                   coalesce({stated(MINORITY)},
                            {stated(MINORITY_PARTS[0])} + {stated(MINORITY_PARTS[1])},
                            CASE WHEN NOT bool_or(taxonomy = 'us-gaap' AND concept IN ({minority}) AND value <> 0)
                                      OVER same_filing THEN 0 END) AS share,
                   {stated(COMMON)} AS common,
                   bool_or(concept IN ({net}) AND days > 0
                           AND (concept <> '{PROFIT}' OR taxonomy <> 'us-gaap'))
                       OVER same_filing AS net
            FROM {facts}
            WHERE taxonomy IN ('us-gaap', 'ifrs-full') AND unit = 'USD' AND period_end <= filed
              AND concept IN ({minority}, {net}, '{PROFIT}', '{COMMON}')
            WINDOW same_filing AS (PARTITION BY cik, accession),
                   same_period AS (PARTITION BY cik, accession, period_start, period_end)
        )
        WHERE taxonomy = 'us-gaap' AND concept = '{PROFIT}' AND days > 0 AND NOT net AND share IS NOT NULL
          AND coalesce(common - (value - share) <= 0.01 * abs(value - share), true)"""


def vintages(filings: str, *, keep_unknown: bool = False, facts: str = "financial_facts") -> str:
    """One row per filing and fact, before picking the latest visible filing.

    *facts* names the relation to derive from: a rebuild passes some issuers at a time.
    """
    # DuckDB otherwise materializes both shared CTEs before applying an
    # outer issuer filter, even for one ticker. The offline rebuild needs
    # every issuer and can reuse the full intermediate tables.
    hint = "" if keep_unknown else "NOT MATERIALIZED"
    lo, hi = QUARTER
    columns = ", ".join(c for c in COLUMNS if c != "derived")
    return f"""
    WITH mapping(taxonomy, item, kind, unit, concept, preference) AS (VALUES {_items()}),
    named AS {hint} (
        SELECT f.*, m.item, m.kind, m.preference
        FROM {facts} f JOIN mapping m USING (taxonomy, concept, unit)
        UNION ALL
        SELECT *, 'net_income', 'flow', 0 FROM ({_parent_profit(facts)})
    ), mapped AS {hint} (
        SELECT f.* EXCLUDE (source, frame), a.accepted_at,
               strftime(f.period_end - 15, '%Y-%m') AS period,
               CASE WHEN f.days = 0 THEN 'instant'
                    WHEN f.days BETWEEN {lo} AND {hi} THEN 'quarter'
                    WHEN f.days BETWEEN {YEAR[0]} AND {YEAR[1]} THEN 'year'
               END AS period_type
        FROM named f
        {"LEFT" if keep_unknown else "INNER"} JOIN {filings} a USING (cik, accession)
        WHERE f.taxonomy IN ('us-gaap', 'ifrs-full') AND f.period_end <= f.filed
          AND ((f.kind = 'balance' AND f.days = 0) OR (f.kind <> 'balance' AND f.days > 0))
    ), picked AS {hint} (
        SELECT * FROM mapped
        QUALIFY row_number() OVER (
            PARTITION BY cik, accession, item, period, period_type, days
            ORDER BY preference, period_end, value
        ) = 1
    ), differences AS (
        SELECT l.* REPLACE (e.period_end + 1 AS period_start,
                            l.period_end - e.period_end AS days,
                            'quarter' AS period_type, l.value - e.value AS value),
               l.days AS span
        FROM picked l JOIN mapped e
          ON l.cik = e.cik AND l.taxonomy = e.taxonomy
         AND l.item = e.item AND l.concept = e.concept
         AND l.period_start = e.period_start
         AND l.period_end - e.period_end BETWEEN {lo} AND {hi}
         AND e.accepted_at <= l.accepted_at
        WHERE l.kind = 'flow' AND l.days > {hi}
        QUALIFY row_number() OVER (
            PARTITION BY l.cik, l.item, l.accession, l.period_end, l.days
            ORDER BY e.accepted_at DESC, (e.accession = l.accession) DESC,
                     e.accession DESC, e.period_end DESC
        ) = 1
    ), candidates AS (
        SELECT {columns}, false AS derived, accepted_at, preference, 0 AS span
        FROM picked WHERE period_type IS NOT NULL
        UNION ALL
        SELECT {columns}, true AS derived, accepted_at, 0, span FROM differences
    )
    SELECT * EXCLUDE (preference, span) FROM candidates
    QUALIFY row_number() OVER (
        PARTITION BY cik, item, period, period_type, accession
        ORDER BY derived, preference, span DESC, period_end, days, value
    ) = 1
    """


def macro() -> str:
    return f"""CREATE OR REPLACE TEMP MACRO fundamentals_as_of(as_of) AS TABLE (
        SELECT * EXCLUDE (accepted_at) FROM ({vintages("filings_as_of(as_of)")}) v
        QUALIFY row_number() OVER (
            PARTITION BY cik, item, period, period_type
            ORDER BY accepted_at DESC, accession DESC
        ) = 1
    )"""
