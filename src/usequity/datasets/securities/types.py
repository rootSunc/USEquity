"""A type for the delisted securities the reference list gives none.

The vendor leaves ``asset_type`` empty on about 6,600 delisted securities, so a pool
by type would leave them out and keep only the survivors. A security with no
type is common stock (``CS``) when its name reads like an issuer's (INC, CORP,
COM, LTD, ...), nothing in it names another kind of security (%, NOTES, PFD,
UNIT, WARRANT, TRUST, ETF, ...), and its ticker has the shape of a common
stock's (up to four letters and a class, or a fifth letter that is not one of
Nasdaq's W, U, R, Z, P suffixes). On the securities the vendor does type, the
rule picks common stock with a precision of 96% (most misses are ADRs and
structured products named after their issuer) and finds 88% of it, measured
2026-12-09. ``type_basis`` says which: ``vendor`` or ``name``.
"""

from __future__ import annotations

import polars as pl

COMMON = "CS"
BASES = ("vendor", "name")

_OTHER = (
    r"(?i)%|\bNOTES?\b|\bDEB|\bPF?D\b|\bPREF|\bPRF\b|\bPR\b|DEPOSITARY|\bDEP\b|\bUNITS?\b"
    r"|\bWTS?\b|WARRANT|\bRIGHTS?\b|\bRTS?\b|\bETF\b|\bFUND\b|NEXTSHARES|\bTR\b|TRUST|\bSER\b"
    r"|SERIES|\bSUB\b|SUBORDINATED|\bDUE\b|\bCAP SECS|\bADR\b|\bADS\b|SPONSORED|\bINDEX\b"
    r"|\bETN\b|\bLP\b|PARTNERS|\bL\.?P\.?$|LINKED|LEVERAGED|\bBASKET|\bMTN\b|STRUCTURED"
    r"|ACCELERATED|\bPLUS\b|ENHANCED|CAPPED"
)
_ISSUER = (
    r"(?i)\bCOM\b|COMMON|\bINC\b|\bCORP|\bLTD\b|LIMITED|\bPLC\b|HOLDINGS?\b|\bCO\b|COMPANY"
    r"|\bGROUP\b|BANCORP|\bCL[- ]?A\b|\bN\.?V\.?\b|\bS\.?A\.?\b|\bAG\b|\bCL\b"
)
_TICKER = r"^[A-Z]{1,4}(\.[A-Z])?$|^[A-Z]{4}[A-OQSTVXY]$"


def infer(securities: pl.DataFrame) -> pl.DataFrame:
    """*securities* with ``asset_type`` filled where the name says common stock, and ``type_basis``."""
    common = (
        pl.col("asset_type").is_null()
        & pl.col("name").str.contains(_ISSUER).fill_null(False)
        & ~pl.col("name").str.contains(_OTHER).fill_null(True)
        & pl.col("symbol").str.contains(_TICKER).fill_null(False)
    )
    return securities.with_columns(
        type_basis=pl.when(pl.col("asset_type").is_not_null())
        .then(pl.lit("vendor"))
        .when(common)
        .then(pl.lit("name")),
        asset_type=pl.when(common).then(pl.lit(COMMON)).otherwise(pl.col("asset_type")),
    )
