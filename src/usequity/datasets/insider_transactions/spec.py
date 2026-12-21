from __future__ import annotations

from datetime import date, time, timedelta

from equitylake_core.coverage import Coverage
from equitylake_core.spec import DatasetSpec, Lookup, Rule

#: What a line of a Form 3, 4 or 5 is: a change in holdings, or a holding as it stands.
ENTRIES = ("transaction", "holding")

SPEC = DatasetSpec(
    name="insider_transactions",
    description=(
        "Every line of every Form 3, 4 and 5 (and amendment) an insider filed about an issuer: "
        "officers, directors and ten-percent owners reporting what they bought, sold, were "
        "granted or exercised (`entry` = transaction), or what they hold (`entry` = holding). "
        "`derivative` tells the two tables of the form apart (shares and options, warrants, "
        "units); `line` numbers the lines of a table. `code` is the SEC transaction code "
        "(P open-market purchase, S sale, A grant, M exercise, F tax withholding, G gift, ...), "
        "`acquired_disposed` A or D, `ownership` D direct or I indirect. Footnote texts are "
        "in `insider_footnotes`. Quarters from 2006 come from SEC's insider transactions data sets (`package`), "
        "which round prices and amounts to two decimals; filings since the last of them "
        "are read from the filing itself, exactly as filed, and kept when their quarter "
        "is published. Known as of the "
        "filing's `accepted_at` in `filings`, so a filing about an issuer the lake does not "
        "follow is never known as of a moment."
    ),
    columns={
        "cik": "VARCHAR",
        "accession": "VARCHAR",
        "derivative": "BOOLEAN",
        "entry": "VARCHAR",
        "line": "INTEGER",
        "form": "VARCHAR",
        "filed": "DATE",
        "period": "DATE",
        "security_title": "VARCHAR",
        "transaction_date": "DATE",
        "deemed_execution_date": "DATE",
        # The form the line is reported on ("4", "5"): a Form 5 line can be one owed on a 4.
        "form_type": "VARCHAR",
        "code": "VARCHAR",
        "equity_swap": "BOOLEAN",
        # E early, L late; null when on time.
        "timeliness": "VARCHAR",
        "shares": "DOUBLE",
        "price": "DOUBLE",
        # Derivative lines given as a value rather than a count of shares.
        "value": "DOUBLE",
        "acquired_disposed": "VARCHAR",
        "shares_after": "DOUBLE",
        "value_after": "DOUBLE",
        "ownership": "VARCHAR",
        "ownership_nature": "VARCHAR",
        "conversion_price": "DOUBLE",
        "exercise_date": "DATE",
        "expiration_date": "DATE",
        "underlying_title": "VARCHAR",
        "underlying_shares": "DOUBLE",
        "underlying_value": "DOUBLE",
        # Whether the filer checked the Rule 10b5-1 plan box (forms from 2023).
        "aff10b5one": "BOOLEAN",
        "package": "VARCHAR",
        "source": "VARCHAR",
    },
    key=("cik", "accession", "derivative", "entry", "line"),
    time="filed",
    partition="year",
    sort=("cik", "filed", "accession", "derivative", "entry", "line"),
    rules=(
        Rule("cik_is_ten_digits", "length(cik) = 10"),
        Rule("entry_declared", "entry IN ('transaction', 'holding')"),
        Rule("line_from_one", "line >= 1"),
        Rule(
            "acquired_or_disposed",
            "acquired_disposed IS NULL OR acquired_disposed IN ('A', 'D')",
        ),
        Rule("ownership_direct_or_indirect", "ownership IS NULL OR ownership IN ('D', 'I')"),
    ),
    available=Lookup("filings", ("cik", "accession"), "accepted_at"),
    coverage=Coverage("quarter", start=date(2006, 1, 1), lag=timedelta(days=14)),
    ready_at=time(6, 30),
)
