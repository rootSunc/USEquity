"""Whether a security's CIK is its issuer's, checked against SEC.

The reference list gives a CIK per ticker. About 2% of them belong to someone
else, mostly investment advisers and 13F filers (measured 2026-12-09:
682 of 28,552). Each security is checked:

1. A listed ticker SEC's own list gives to another registrant takes SEC's
   CIK (``sec_ticker``): PBT's new trust, Liberty's tracking stocks.
2. The security's name shares a word with the registrant's name or one of
   its former names: ``ok``.
3. It does not, but the registrant files an issuer's or a fund's reports: a
   rename SEC does not show, a SPAC or a reverse merger: ``name_only``, kept.
4. Neither: ``mismatch``. The CIK is removed; ``vendor_cik`` keeps what the
   reference list said.

``unknown`` is a CIK SEC's registrants the lake follows do not include, and
``none`` a security without a CIK.
"""

from __future__ import annotations

import re

import polars as pl

CHECKS = ("ok", "name_only", "mismatch", "sec_ticker", "unknown", "none")
#: Forms an issuer of listed securities, or a fund, files.
ISSUER_FORMS = (
    "10-K", "10-Q", "20-F", "40-F", "8-K", "6-K", "S-1", "F-1", "S-4", "10-K405", "424B2",
    "N-CSR", "N-CSRS", "485BPOS", "NPORT-P", "497K", "N-1A", "S-6", "N-2", "S-3",
)  # fmt: skip
_STOP = frozenset(
    {
        "inc", "corp", "corporation", "co", "company", "ltd", "limited", "holdings", "holding",
        "group", "plc", "the", "common", "stock", "class", "shares", "ordinary", "llc", "lp",
        "trust", "sa", "nv", "ag", "de", "new", "and", "of", "com", "par", "value", "fund", "etf",
        "units", "unit", "warrants", "warrant", "rights", "preferred", "depositary", "series",
        "each", "representing", "american", "sponsored", "adr", "ads", "share", "interest",
        "notes",
    }
)  # fmt: skip


def words(name: str | None) -> set[str]:
    """The distinctive words of a name, lower case."""
    return {
        word
        for word in re.findall(r"[a-z0-9]+", (name or "").lower())
        if word not in _STOP and len(word) > 1
    }


def check(
    securities: pl.DataFrame, issuers: pl.DataFrame, filers: set[str]
) -> tuple[pl.DataFrame, dict[str, int]]:
    """*securities* with ``cik`` checked, ``cik_check`` and ``vendor_cik``; and the counts.

    *issuers* is the stored ``issuers`` (``cik``, ``name``, ``former_names``,
    ``tickers``); *filers* the CIKs that filed one of :data:`ISSUER_FORMS`.
    """
    names: dict[str, set[str]] = {}
    by_ticker: dict[str, set[str]] = {}
    for row in issuers.iter_rows(named=True):
        found = words(row["name"])
        for former in row.get("former_names") or []:
            found |= words(former)
        names[row["cik"]] = found
        for ticker in row.get("tickers") or []:
            by_ticker.setdefault(ticker.upper().replace("-", "."), set()).add(row["cik"])
    out_cik, out_check, out_vendor = [], [], []
    for row in securities.select("symbol", "name", "cik", "active").iter_rows(named=True):
        cik, vendor = row["cik"], row["cik"]
        sec = by_ticker.get(row["symbol"] or "", set())
        if row["active"] and len(sec) == 1 and cik not in sec:
            cik, verdict = next(iter(sec)), "sec_ticker"
        elif cik is None:
            verdict = "none"
        elif cik not in names:
            verdict = "unknown"
        elif words(row["name"]) & names[cik]:
            verdict = "ok"
        elif cik in filers:
            verdict = "name_only"
        else:
            cik, verdict = None, "mismatch"
        out_cik.append(cik)
        out_check.append(verdict)
        out_vendor.append(vendor if vendor != cik else None)
    checked = securities.with_columns(
        pl.Series("cik", out_cik, dtype=pl.String),
        pl.Series("cik_check", out_check, dtype=pl.String),
        pl.Series("vendor_cik", out_vendor, dtype=pl.String),
    )
    counts = dict(checked.group_by("cik_check").len().iter_rows())
    return checked, counts
