"""When a derived table is built again: its rule changed, or an input was written since.

Each table derived whole from others (``adj_factors``, ``security_events``,
``returns``, ``shares_outstanding``, ``filing_events``,
``earnings_announcements``, ``security_cusips``) declares a rule version and its inputs.
A build records the cell ``("computed", "v<version>")`` in the answer ledger
(the core's ``_attempts``) in the snapshot it commits. The table is due again
when no build of the present version is recorded, or when an input has a
revision in a later snapshot than that build. An input written in the same
commit as the build was read by it.

The version is what makes a code change rebuild the table, and only that
table (and the tables that read it, through their inputs). A test keeps a
fingerprint of each rule's modules (their syntax tree without docstrings), so
a rule that changes under the same version fails the suite until the version
is raised. The scheme is CNEquity's ``DERIVATION_VERSION`` and its golden
fingerprints, on whole tables rather than days: these tables are rebuilt in
one pass, so the revision of each input says all a digest would.
"""

from __future__ import annotations

from dataclasses import dataclass

import polars as pl
from equitylake_core import coverage as cov
from equitylake_core.lake import Lake

__all__ = ["DERIVATIONS", "Derivation", "built", "due"]

#: The period of the cell a build records; its entity names the rule version.
COMPUTED = "computed"


@dataclass(frozen=True)
class Derivation:
    """A table derived whole from others."""

    dataset: str
    #: Raise when the rule's output can change for the same inputs.
    version: int
    #: Tables whose revisions make the table due again.
    inputs: frozenset[str]
    #: Tables that must hold rows before there is anything to derive.
    needs: frozenset[str]
    #: Modules whose code is the rule, fingerprinted by the tests.
    rules: tuple[str, ...]

    @property
    def cell(self) -> tuple[str, str]:
        return (COMPUTED, f"v{self.version}")


def _derivation(dataset, version, inputs, needs, rules) -> Derivation:
    return Derivation(dataset, version, frozenset(inputs), frozenset(needs), tuple(rules))


DERIVATIONS: dict[str, Derivation] = {
    d.dataset: d
    for d in (
        _derivation(
            "adj_factors",
            2,
            {
                "corporate_actions",
                "daily_bars",
                "official_closes",
                "security_attributes",
                "securities",
                "filings",
            },
            {"corporate_actions"},
            (
                "usequity.datasets.adj_factors.derive",
                "usequity.datasets.adj_factors.infer",
                "usequity.datasets.official_closes.prices",
            ),
        ),
        _derivation(
            "security_events",
            1,
            {"securities", "security_attributes", "filings", "issuers", "daily_bars"},
            {"securities", "security_attributes"},
            ("usequity.datasets.security_events.derive", "usequity.steps.events"),
        ),
        _derivation(
            "returns",
            2,
            {
                "securities",
                "daily_bars",
                "adj_factors",
                "corporate_actions",
                "security_attributes",
                "security_events",
                "filings",
            },
            {"daily_bars", "security_attributes"},
            ("usequity.datasets.returns.derive", "usequity.steps.returns"),
        ),
        _derivation(
            "shares_outstanding",
            1,
            {
                "cover_pages",
                "financial_facts",
                "filings",
                "securities",
                "security_attributes",
                "daily_bars",
            },
            {"security_attributes"},
            ("usequity.datasets.shares_outstanding.derive", "usequity.steps.shares"),
        ),
        _derivation(
            "filing_events",
            1,
            {"filings"},
            {"filings"},
            ("usequity.datasets.filing_events.derive", "usequity.datasets.filing_events.items"),
        ),
        _derivation(
            "earnings_announcements",
            1,
            {"filing_events", "trading_calendar"},
            {"filing_events", "trading_calendar"},
            ("usequity.datasets.earnings_announcements.derive",),
        ),
        _derivation(
            "security_cusips",
            1,
            {"fails_to_deliver", "security_attributes"},
            {"fails_to_deliver", "security_attributes"},
            ("usequity.datasets.security_cusips.derive",),
        ),
    )
}


def due(lake: Lake, dataset: str) -> bool:
    """Whether *dataset* should be derived again from what the lake holds now."""
    derivation = DERIVATIONS[dataset]
    latest = {row["dataset"]: row["snapshot"] for row in lake.revisions()}
    if not derivation.needs <= latest.keys():
        return False
    built_in = _built_in(lake, derivation)
    if built_in is None:
        return True
    return any(latest[name] > built_in for name in derivation.inputs & latest.keys())


def built(write, dataset: str) -> None:
    """Record, in *write*'s commit, that *dataset* was derived by the present rule."""
    write.complete(dataset, [DERIVATIONS[dataset].cell])


def _built_in(lake: Lake, derivation: Derivation) -> int | None:
    """The snapshot of the latest build by the present rule, if any."""
    period, entity = derivation.cell
    with lake.catalog() as catalog:
        if not catalog.has_table(cov.ATTEMPTS):
            return None
        rows = catalog.records(cov.ATTEMPTS, "*, snapshot_id")
    found = rows.filter(
        (pl.col("dataset") == derivation.dataset)
        & (pl.col("period") == period)
        & (pl.col("entity") == entity)
        & (pl.col("outcome") == "complete")
    )
    return None if found.is_empty() else int(found["snapshot_id"].max())
