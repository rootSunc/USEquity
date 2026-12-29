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

A name alone does not tell a company from a registrant that went before it:
``RTN`` came with the Raytheon that stopped reporting in 1997, and the shares
listed until 2020 were another registrant's. :func:`reporting` looks at who
filed reports while the security traded, and replaces the CIK (``ok``, the first one in ``vendor_cik``).

``unknown`` is a CIK SEC's registrants the lake follows do not include, and
``none`` a security without a CIK.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date

import polars as pl

CHECKS = ("ok", "name_only", "mismatch", "sec_ticker", "unknown", "none")
#: Forms an issuer of listed securities, or a fund, files.
ISSUER_FORMS = (
    "10-K", "10-Q", "20-F", "40-F", "8-K", "6-K", "S-1", "F-1", "S-4", "10-K405", "424B2",
    "N-CSR", "N-CSRS", "485BPOS", "NPORT-P", "497K", "N-1A", "S-6", "N-2", "S-3",
)  # fmt: skip
#: Periodic reports, by the quarters each stands for.
REPORTS = {"10-Q": 1, "10-K": 1, "10-K405": 1, "10-KT": 1, "10-QT": 1, "20-F": 4, "40-F": 4}
#: What a registrant with listed securities files besides; its reports can be a parent's.
ALIVE = ("8-K", "6-K", "3", "4", "5", "DEF 14A")
#: Asset types whose issuers file :data:`REPORTS`; funds file others.
_COMPANIES = ("CS", "ADRC", "PFD", "SP", "WARRANT", "UNIT", "RIGHT", "BOND")
_NUMERALS = frozenset({"i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x"})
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


def _title(name: str | None) -> frozenset[str]:
    """A name's distinctive words without SEC's ``/NJ/`` and ``(PRED)``; ``II`` is one."""
    plain = re.sub(r"\(.*?\)|/[^/]*/?\s*$", " ", (name or "").lower())
    return frozenset(
        {"intl": "international"}.get(word, word)
        for word in re.findall(r"[a-z0-9]+", plain)
        if word not in _STOP and (len(word) > 2 or word in _NUMERALS)
    )


def reporting(
    securities: pl.DataFrame, issuers: pl.DataFrame, spans: pl.DataFrame, filed: pl.DataFrame
) -> pl.DataFrame:
    """*securities* with the CIK of the registrant that reported while each one traded.

    A listed ticker's CIK is SEC's own and stands: a successor registrant has
    reported for only part of the time. A company no longer listed gets
    another only where its registrant filed no periodic
    report, and next to nothing else a listed company files, from the
    security's first bar to its last, while exactly one other registrant of
    the same name, now or formerly, reported for at least half of that time.
    *spans* is ``security_id``, ``first``, ``last`` and *filed* ``cik``,
    ``form``, ``filed``.
    """
    named: dict[frozenset[str], set[str]] = defaultdict(set)
    known = set()
    for row in issuers.iter_rows(named=True):
        known.add(row["cik"])
        for name in (row["name"], *(row.get("former_names") or [])):
            if title := _title(name):
                named[title].add(row["cik"])
    traded = {key: (first, last) for key, first, last in spans.iter_rows()}
    asked = [
        (row["security_id"], row["cik"], named.get(_title(row["name"]), set()) - {row["cik"]})
        for row in securities.iter_rows(named=True)
        if not row["active"]
        and row["cik"] in known
        and row["security_id"] in traded
        and (row["asset_type"] is None or row["asset_type"] in _COMPANIES)
    ]
    asked = [item for item in asked if item[2]]
    wanted = {cik for _, cik, others in asked for cik in (cik, *others)}
    reports: dict[str, list[tuple[date, int]]] = defaultdict(list)
    alive: dict[str, list[date]] = defaultdict(list)
    for cik, form, day in (
        filed.filter(pl.col("cik").is_in(list(wanted))).select("cik", "form", "filed").iter_rows()
    ):
        if form in REPORTS:
            reports[cik].append((day, REPORTS[form]))
        elif form in ALIVE:
            alive[cik].append(day)
    found: dict[str, str] = {}
    for key, cik, others in asked:
        first, last = traded[key]
        quarters = max((last - first).days / 91, 1)

        def share(who: str, first=first, last=last, quarters=quarters) -> float:
            return sum(n for day, n in reports[who] if first <= day <= last) / quarters

        if share(cik) or sum(first <= day <= last for day in alive[cik]) > quarters:
            continue
        better = [other for other in others if share(other) >= 0.5]
        if len(better) == 1:
            found[key] = better[0]
    if not found:
        return securities
    new = pl.col("security_id").replace_strict(found, default=None, return_dtype=pl.String)
    return securities.with_columns(
        cik=pl.coalesce(new, "cik"),
        cik_check=pl.when(new.is_not_null()).then(pl.lit("ok")).otherwise("cik_check"),
        vendor_cik=pl.when(new.is_not_null())
        .then(pl.coalesce("vendor_cik", "cik"))
        .otherwise("vendor_cik"),
    )
