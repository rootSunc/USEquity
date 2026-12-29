"""When a derived table is built again: its rule changed, or an input was written since.

Each table derived whole from others (``adj_factors``, ``security_events``,
``returns``, ``shares_outstanding``, ``filing_events``,
``earnings_announcements``, ``security_cusips``) declares a rule version and its inputs.
A build records the rule version and a digest of the input revisions it
read in the core's ``_derived_inputs``, in the snapshot it commits. The
table is due again when that record is missing, names another version, or
names other input revisions than the lake holds now.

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

from duckdb import CatalogException
from equitylake_core import derived
from equitylake_core.catalog import ALIAS
from equitylake_core.lake import Lake

__all__ = ["DERIVATIONS", "Derivation", "built", "due", "pending"]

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
            11,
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
                "usequity.datasets.corporate_actions.notices",
                "usequity.datasets.corporate_actions.settlements",
                "usequity.datasets.corporate_actions.disclosures",
                "usequity.datasets.corporate_actions.spinoffs",
                "usequity.datasets.adj_factors.derive",
                "usequity.datasets.adj_factors.infer",
                "usequity.datasets.official_closes.prices",
            ),
        ),
        _derivation(
            "security_events",
            3,
            {"securities", "security_attributes", "filings", "issuers", "daily_bars"},
            {"securities", "security_attributes"},
            ("usequity.datasets.security_events.derive", "usequity.steps.events"),
        ),
        _derivation(
            "returns",
            15,
            {
                "otc_settlements",
                "securities",
                "daily_bars",
                "adj_factors",
                "corporate_actions",
                "security_attributes",
                "security_events",
            },
            {"daily_bars", "security_attributes"},
            (
                "usequity.datasets.returns.derive",
                "usequity.datasets.returns.batches",
                "usequity.datasets.corporate_actions.settlements",
                "usequity.datasets.corporate_actions.disclosures",
                "usequity.steps.returns",
            ),
        ),
        _derivation(
            "shares_outstanding",
            6,
            {
                "issuers",
                "cover_pages",
                "financial_facts",
                "filings",
                "securities",
                "security_attributes",
                "daily_bars",
            },
            {"security_attributes"},
            (
                "usequity.datasets.shares_outstanding.derive",
                "usequity.datasets.shares_outstanding.depositary",
                "usequity.datasets.shares_outstanding.owners",
                "usequity.datasets.shares_outstanding.units",
                "usequity.steps.shares",
            ),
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
        _derivation(
            "market_breadth",
            1,
            {"daily_bars", "returns", "securities", "security_attributes"},
            {"daily_bars", "securities", "security_attributes"},
            ("usequity.datasets.market_breadth.derive", "usequity.steps.breadth"),
        ),
        _derivation(
            "valuation_metrics",
            4,
            {
                "trading_calendar",
                "daily_bars",
                "adj_factors",
                "securities",
                "security_attributes",
                "shares_outstanding",
                "fundamentals",
                "filings",
            },
            {"daily_bars", "securities", "security_attributes"},
            (
                "usequity.datasets.valuation_metrics.derive",
                "usequity.datasets.shares_outstanding.usable",
                "usequity.steps.valuation",
            ),
        ),
    )
}


def due(lake: Lake, dataset: str) -> bool:
    """Whether *dataset* should be derived again from what the lake holds now."""
    derivation = DERIVATIONS[dataset]
    held = {r["dataset"] for r in lake.revisions()}
    if dataset == "shares_outstanding" and not _has_share_source(held):
        return False
    if dataset == "valuation_metrics" and not _has_valuation_source(held):
        return False
    return derived.due(
        lake,
        dataset,
        derivation.version,
        derivation.inputs,
        derivation.needs,
    )


def built(write, dataset: str) -> None:
    """Record, in *write*'s commit, that *dataset* was derived by the present rule."""
    derivation = DERIVATIONS[dataset]
    write.complete(dataset, [derivation.cell])
    derived.record(write, dataset, derivation.version, derivation.inputs)


def _has_share_source(held: set[str]) -> bool:
    return bool({"cover_pages", "financial_facts"} & held)


def _has_valuation_source(held: set[str]) -> bool:
    return bool({"shares_outstanding", "fundamentals"} & held)


def pending(lake: Lake, snapshot: int | None = None) -> list[str]:
    """Stale or unbuilt tables at one snapshot, including downstream consumers."""
    with lake.catalog() as catalog, catalog.pin_snapshot(snapshot) as at:
        builds = {}
        if catalog.has_table(derived.TABLE):
            try:
                rows = catalog.con.execute(
                    f"SELECT dataset, version, inputs FROM {ALIAS}.{derived.TABLE} "
                    f"AT (VERSION => {int(at)}) WHERE period = 'whole' ORDER BY recorded_at"
                ).fetchall()
            except CatalogException as exc:
                if f"Table with name {derived.TABLE} does not exist at version {at}" not in str(
                    exc
                ):
                    raise
                rows = []
            builds = {name: (version, digest) for name, version, digest in rows}
        revisions = [
            r for r in lake.revisions() if r["snapshot"] is not None and r["snapshot"] <= at
        ]
    held = {r["dataset"] for r in revisions}
    stale = set()
    for name, rule in DERIVATIONS.items():
        if not rule.needs <= held:
            continue
        if name == "shares_outstanding" and not _has_share_source(held):
            continue
        if name == "valuation_metrics" and not _has_valuation_source(held):
            continue
        if builds.get(name) != (rule.version, derived.digest(revisions, rule.inputs)):
            stale.add(name)
    # A downstream digest can still match while one of its inputs awaits a rebuild.
    while True:
        consumers = {n for n, d in DERIVATIONS.items() if n in held and d.inputs & stale}
        if consumers <= stale:
            return sorted(stale)
        stale |= consumers
