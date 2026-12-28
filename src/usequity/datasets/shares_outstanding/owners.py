"""Whether a filer's share count can be a security's: whose name, and who reports for it."""

from __future__ import annotations

import re
from datetime import timedelta
from difflib import SequenceMatcher

import polars as pl

from usequity.datasets.securities.ciks import words

#: The flag of a count whose cover names a security that is another issuer's.
OTHER_ISSUER = "symbol_of_other_issuer"
#: Forms in which an issuer states its own share count.
PERIODIC = ("10-K", "10-Q", "20-F", "40-F", "10-KT", "10-QT")
#: An issuer that filed one within this long reports for itself (an annual filer, and late).
REPORTING = timedelta(days=400)
#: How alike two names are that differ by spelling (``Cenevo, Inc.`` for Cenveo's).
MISSPELT = 0.8


def _words(name: str | None) -> set[str]:
    """The distinctive words of *name*; an apostrophe neither splits nor marks one."""
    return words((name or "").replace("'", ""))


def _joined(name: str | None) -> str:
    """*name*'s distinctive words run together: ``LO JACK CORP`` is ``LOJACK CORP``."""
    kept = _words(name)
    return "".join(
        word
        for word in re.findall(r"[a-z0-9]+", (name or "").replace("'", "").lower())
        if word in kept
    )


def _names(issuers: pl.DataFrame | None) -> dict[str, list[str]]:
    """Each registrant's names, former ones too."""
    if issuers is None or issuers.is_empty():
        return {}
    former = "former_names" in issuers.columns
    found = {}
    for row in issuers.iter_rows(named=True):
        named = [row["name"], *((row["former_names"] or []) if former else [])]
        found[row["cik"]] = [name for name in named if _words(name)]
    return found


def _same(name: str, others: list[str]) -> bool:
    """Whether *name* is one of *others*, or one of the two only says more."""
    own = _words(name)
    return any(
        own <= _words(other) or _words(other) <= own or _joined(name) == _joined(other)
        for other in others
    )


def _alike(name: str, others: list[str]) -> bool:
    """Whether *name* shares a distinctive word with one of *others*, or is one misspelt."""
    return any(
        _words(name) & _words(other)
        or SequenceMatcher(None, _joined(name), _joined(other)).ratio() >= MISSPELT
        for other in others
    )


def strangers(
    tied: pl.DataFrame,
    rows: pl.DataFrame,
    filings: pl.DataFrame,
    securities: pl.DataFrame,
    issuers: pl.DataFrame | None,
) -> pl.Series:
    """The ``_row`` of ties to a security whose own issuer was reporting for itself.

    A registrant that took over another's reports (a new holding company, a
    SPAC's target) files after the old one stopped or before the new one
    started, so its counts stay. Only filings up to the count's own day decide.
    """
    known = securities.select(
        "security_id", pl.col("cik").alias("_issuer"), pl.col("name").alias("_name")
    ).unique("security_id")
    other = (
        tied.select("_row", "security_id")
        .join(rows.select("_row", "cik", "filed"), on="_row")
        .join(known, on="security_id")
        .filter(pl.col("_issuer").is_not_null() & (pl.col("_issuer") != pl.col("cik")))
    )
    if other.is_empty() or not {"form", "filed"} <= set(filings.columns):
        return pl.Series("_row", [], dtype=rows.schema["_row"])
    own = filings.filter(
        pl.col("form").is_in(list(PERIODIC)),
        pl.col("cik").is_in(other["_issuer"].unique().implode()),
    ).select(pl.col("cik").alias("_issuer"), pl.col("filed").alias("_reported"))
    reporting = (
        other.sort("filed")
        .join_asof(
            own.drop_nulls().sort("_reported"),
            left_on="filed",
            right_on="_reported",
            by="_issuer",
            strategy="backward",
            tolerance=REPORTING,
            check_sortedness=False,
        )
        .filter(pl.col("_reported").is_not_null())
    )
    names = _names(issuers)
    found = []
    for row, cik, issuer, name in reporting.select("_row", "cik", "_issuer", "_name").iter_rows():
        filer, holder = names.get(cik, []), names.get(issuer, [])
        # The reference list can carry another company's CIK (Yahoo's was an oil
        # producer's). That company's reports say nothing about this security.
        if holder and _words(name) and not _alike(name, holder):
            continue
        if not any(_same(own, filer) for own in [name, *holder] if _words(own)):
            found.append(row)
    return pl.Series("_row", found, dtype=rows.schema["_row"])


def unsupported(
    sole: pl.DataFrame,
    direct: pl.DataFrame,
    rows: pl.DataFrame,
    securities: pl.DataFrame,
    issuers: pl.DataFrame | None,
) -> pl.Series:
    """The ``_row`` of *sole* ties that only the reference list's CIK supports.

    It can be the company that later bought the issuer (Glacier Bancorp for
    Guaranty Bancshares). The filer's name shows that, unless a cover of its
    own ever named the security, as after a rename SEC does not list.
    """
    names = _names(issuers)
    shown = set(
        direct.select("_row", "security_id")
        .join(rows.select("_row", "cik"), on="_row")
        .select("cik", "security_id")
        .unique()
        .iter_rows()
    )
    named = sole.join(rows.select("_row", "cik"), on="_row").join(
        securities.select("security_id", "name").unique("security_id"), on="security_id"
    )
    found = []
    for row, cik, security_id, name in named.select(
        "_row", "cik", "security_id", "name"
    ).iter_rows():
        filer = names.get(cik, [])
        if _words(name) and filer and not _alike(name, filer):
            if (cik, security_id) not in shown:
                found.append(row)
    return pl.Series("_row", found, dtype=rows.schema["_row"])
