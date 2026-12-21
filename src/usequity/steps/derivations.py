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

from equitylake_core import derived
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
