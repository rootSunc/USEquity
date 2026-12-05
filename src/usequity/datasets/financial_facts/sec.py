"""SEC companyfacts: every undimensioned XBRL fact, once per filing that reported it."""

from __future__ import annotations

import json

import polars as pl
from equitylake_core.source import Request

from usequity.sources.sec import DATA, NAME, cik10


def companyfacts_request(cik: str) -> Request:
    return Request(
        NAME, f"companyfacts/{cik}", f"{DATA}/api/xbrl/companyfacts/CIK{cik}.json", archive=False
    )


FACT_SCHEMA = {
    "cik": pl.String,
    "accession": pl.String,
    "taxonomy": pl.String,
    "concept": pl.String,
    "unit": pl.String,
    "period_start": pl.Date,
    "period_end": pl.Date,
    "days": pl.Int32,
    "value": pl.Float64,
    "fiscal_year": pl.Int32,
    "fiscal_period": pl.String,
    "form": pl.String,
    "filed": pl.Date,
    "frame": pl.String,
}


class CompanyFacts:
    """Company facts for each CIK. A 404 is an issuer with no XBRL, not a failed build."""

    def __init__(self, ciks: list[str]):
        self.ciks = list(ciks)

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        del gaps
        return [companyfacts_request(cik) for cik in self.ciks]

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        return parse_companyfacts(body)


def parse_companyfacts(body: bytes) -> pl.DataFrame:
    """One row per fact per filing that reported it.

    ``fy``, ``fp`` and ``form`` describe the filing, not the fact's period: a
    10-K's prior-year comparatives carry the 10-K's ``fy``. ``frame`` is set
    on the one fact SEC picked for a calendar period across all filings.
    """
    document = json.loads(body)
    if not document.get("cik"):
        return pl.DataFrame(schema=FACT_SCHEMA)
    cik = cik10(document["cik"])
    columns: dict[str, list] = {
        name: []
        for name in (
            "taxonomy",
            "concept",
            "unit",
            "start",
            "end",
            "val",
            "accn",
            "fy",
            "fp",
            "form",
            "filed",
            "frame",
        )
    }
    for taxonomy, concepts in (document.get("facts") or {}).items():
        for concept, described in concepts.items():
            for unit, facts in (described.get("units") or {}).items():
                for fact in facts:
                    columns["taxonomy"].append(taxonomy)
                    columns["concept"].append(concept)
                    columns["unit"].append(unit)
                    for name in (
                        "start",
                        "end",
                        "val",
                        "accn",
                        "fy",
                        "fp",
                        "form",
                        "filed",
                        "frame",
                    ):
                        columns[name].append(fact.get(name))
    frame = pl.DataFrame(
        {
            **{
                name: pl.Series(columns[name], dtype=pl.String)
                for name in columns
                if name not in ("val", "fy")
            },
            "val": pl.Series(columns["val"], dtype=pl.Float64, strict=False),
            "fy": pl.Series(columns["fy"], dtype=pl.Int32, strict=False),
        }
    )
    start, end = pl.col("start").str.to_date(), pl.col("end").str.to_date()
    return frame.select(
        pl.lit(cik).alias("cik"),
        pl.col("accn").alias("accession"),
        "taxonomy",
        "concept",
        "unit",
        start.alias("period_start"),
        end.alias("period_end"),
        pl.when(start.is_null())
        .then(0)
        .otherwise((end - start).dt.total_days() + 1)
        .cast(pl.Int32)
        .alias("days"),
        pl.col("val").alias("value"),
        pl.col("fy").alias("fiscal_year"),
        pl.col("fp").alias("fiscal_period"),
        "form",
        pl.col("filed").str.to_date(),
        "frame",
    ).cast(FACT_SCHEMA)
