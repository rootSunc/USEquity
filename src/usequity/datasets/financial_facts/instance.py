"""The facts of one filing, read from the XBRL file the filing itself carries.

``companyfacts`` leaves some filings out for good: about one 10-Q in twelve in
2026, Citigroup's and NextEra's among them. Their facts are in the instance
SEC extracts from the inline report, ``<report>_htm.xml``. This reads it into
the rows companyfacts would have given: the facts without dimensions, of the
standard taxonomies, numbers only.
"""

from __future__ import annotations

import io
from datetime import date, timedelta
from xml.etree import ElementTree

import polars as pl
from equitylake_core.source import FetchError, Request

from usequity.datasets.financial_facts.sec import FACT_SCHEMA
from usequity.sources.sec import ARCHIVES, NAME, cik10

__all__ = ["FilingFacts", "UNREADABLE", "parse_instance"]

#: The status of an answer that arrived but is not a readable instance.
UNREADABLE = 422

_XBRLI = "{http://www.xbrl.org/2003/instance}"
_NIL = "{http://www.w3.org/2001/XMLSchema-instance}nil"
#: Standard taxonomies, by the part of the namespace that names them. A filer's own
#: namespace is not one: its concepts mean what that filer says they mean.
_TAXONOMIES = {
    "http://fasb.org/us-gaap/": "us-gaap",
    "http://fasb.org/srt/": "srt",
    "http://xbrl.sec.gov/dei/": "dei",
    "https://xbrl.ifrs.org/taxonomy/": "ifrs-full",
    "http://xbrl.ifrs.org/taxonomy/": "ifrs-full",
}


class FilingFacts:
    """The facts of each filing in *filings*, which names its cik, accession, form, filed
    and primary_document.

    A joint filing is asked for once. Each number goes to the issuer its context
    names, and only if *filings* lists that issuer for the filing.
    """

    def __init__(self, filings: pl.DataFrame):
        self._rows: dict[str, dict] = {}
        for row in filings.sort("accession", "cik").iter_rows(named=True):
            key = f"filing-facts/{row['accession']}"
            self._rows.setdefault(key, {**row, "ciks": set()})["ciks"].add(row["cik"])

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        del gaps
        return [
            Request(NAME, key, _instance_url(row), archive=False) for key, row in self._rows.items()
        ]

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        row = self._rows[request.key]
        try:
            facts = parse_instance(
                body, accession=row["accession"], form=row["form"], filed=row["filed"]
            )
        except (ElementTree.ParseError, LookupError, AttributeError, ValueError) as exc:
            # Not a failed request: the same file would read the same way next time.
            raise FetchError(request, f"unreadable XBRL instance: {exc}", UNREADABLE) from exc
        return facts.filter(pl.col("cik").is_in(list(row["ciks"])))


def _instance_url(row: dict) -> str:
    name = row["primary_document"].rsplit("/", 1)[-1]
    stem = name.rsplit(".", 1)[0]
    folder = f"{ARCHIVES}/data/{int(row['cik'])}/{row['accession'].replace('-', '')}"
    return f"{folder}/{stem}_htm.xml"


def _taxonomy(tag: str) -> tuple[str | None, str]:
    namespace, _, concept = tag[1:].partition("}")
    for prefix, name in _TAXONOMIES.items():
        if namespace.startswith(prefix):
            return name, concept
    return None, concept


def _day(text: str) -> date:
    return date.fromisoformat(text.strip()[:10])


def _context(context: ElementTree.Element) -> tuple[str, date | None, date] | None:
    """The issuer and period of a context, or None when it has a dimension."""
    dimensions = (
        context.find(f"{_XBRLI}entity/{_XBRLI}segment"),
        context.find(f"{_XBRLI}scenario"),
    )
    if any(part is not None and len(part) for part in dimensions):
        return None
    cik = cik10((context.findtext(f"{_XBRLI}entity/{_XBRLI}identifier") or "").strip())
    period = context.find(f"{_XBRLI}period")
    instant = period.findtext(f"{_XBRLI}instant")
    if instant:
        return cik, None, _day(instant)
    start, end = period.findtext(f"{_XBRLI}startDate"), period.findtext(f"{_XBRLI}endDate")
    if not start or not end:
        return None
    # companyfacts gives a period of a single day as a moment.
    return cik, None if _day(start) == _day(end) else _day(start), _day(end)


def _unit(unit: ElementTree.Element) -> str:
    """``USD``, ``shares``, ``USD/shares``: as companyfacts writes it."""

    def names(parent) -> str:
        return "-".join(
            (measure.text or "").strip().rpartition(":")[2]
            for measure in parent.findall(f"{_XBRLI}measure")
        )

    divide = unit.find(f"{_XBRLI}divide")
    if divide is None:
        return names(unit)
    top, bottom = (
        names(divide.find(f"{_XBRLI}{part}")) for part in ("unitNumerator", "unitDenominator")
    )
    return f"{top}/{bottom}"


def _precision(decimals: str | None) -> float:
    return float("inf") if decimals in (None, "INF") else float(decimals)


def parse_instance(body: bytes, *, accession: str, form: str, filed: date) -> pl.DataFrame:
    """One row per undimensioned number of a standard taxonomy, in ``FACT_SCHEMA``.

    A number stated more than once for a period is kept at its most exact.
    ``frame`` is SEC's own choice across filings, so it stays null.
    """
    contexts: dict[str, tuple[str, date | None, date] | None] = {}
    units: dict[str, str] = {}
    stated: list[tuple[str, str, str, str, str, str | None]] = []
    focus: dict[str, str] = {}
    depth = 0
    for event, node in ElementTree.iterparse(io.BytesIO(body), events=("start", "end")):
        depth += 1 if event == "start" else -1
        if event == "start" or depth != 1:
            continue
        if node.tag == f"{_XBRLI}context":
            contexts[node.attrib["id"]] = _context(node)
        elif node.tag == f"{_XBRLI}unit":
            units[node.attrib["id"]] = _unit(node)
        elif "contextRef" in node.attrib and node.get(_NIL) not in ("true", "1"):
            taxonomy, concept = _taxonomy(node.tag)
            text = (node.text or "").strip()
            if taxonomy and "unitRef" in node.attrib and text:
                stated.append(
                    (
                        taxonomy,
                        concept,
                        node.attrib["unitRef"],
                        node.attrib["contextRef"],
                        text,
                        node.get("decimals"),
                    )
                )
            elif taxonomy == "dei" and concept.startswith("DocumentFiscal"):
                focus.setdefault(concept, text)
        node.clear()
    best: dict[tuple, tuple[float, dict]] = {}
    for taxonomy, concept, unit, context, text, decimals in stated:
        described = contexts[context]
        if described is None:
            continue
        cik, start, end = described
        row = {
            "cik": cik,
            "taxonomy": taxonomy,
            "concept": concept,
            "unit": units[unit],
            "period_start": start,
            "period_end": end,
            "days": 0 if start is None else (end - start + timedelta(days=1)).days,
            "value": float(text),
        }
        key = (cik, taxonomy, concept, row["unit"], end, row["days"])
        exact = _precision(decimals)
        if key not in best or exact > best[key][0]:
            best[key] = (exact, row)
    year = focus.get("DocumentFiscalYearFocus", "")
    return (
        pl.DataFrame([row for _, row in best.values()], schema_overrides=FACT_SCHEMA)
        .with_columns(
            accession=pl.lit(accession),
            fiscal_year=pl.lit(int(year) if year.isdigit() else None, dtype=pl.Int32),
            fiscal_period=pl.lit(focus.get("DocumentFiscalPeriodFocus") or None, dtype=pl.String),
            form=pl.lit(form),
            filed=pl.lit(filed),
            frame=pl.lit(None, dtype=pl.String),
        )
        .select(list(FACT_SCHEMA))
        .cast(FACT_SCHEMA)
        if best
        else pl.DataFrame(schema=FACT_SCHEMA)
    )
