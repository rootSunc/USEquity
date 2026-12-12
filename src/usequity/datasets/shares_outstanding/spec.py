from __future__ import annotations

from equitylake_core.spec import DatasetSpec, Rule

from usequity.datasets import flags

FLAGS = {
    "total_of_classes": "a count without a class in a filing that also counts by class: the issuer's total",
    "classes_not_split": "one count for an issuer with more than one listed common stock",
    "class_not_mapped": "a class no listed security could be tied to (often an unlisted class)",
    "no_listed_security": "the issuer had no listed common stock around the filing",
    "tie_ambiguous": "another count of the same filing was tied to the same security as directly",
}
#: How a count was tied to its security, most direct first.
BASES = ("cover_symbol", "common_class", "title", "class_map", "sole_listed")

SPEC = DatasetSpec(
    name="shares_outstanding",
    description=(
        "Common shares outstanding from filing cover pages, tied to the security they count. "
        "One row per filing and share class: the count from `cover_pages` (SEC Notes data "
        "sets, by class), or for a filing not in them the one count SEC's companyfacts "
        "holds. `as_of_date` is the date the cover states the count for; `accepted_at` is "
        "when it could first be known. `basis` says how the security was found: "
        "`cover_symbol` the class's trading symbol on the same cover; `common_class` the "
        "symbol of the one common-stock class on a cover that counts without a class; "
        "`title` the cover's "
        "only symbol, whose 12(b) title names the class; `class_map` the security another "
        "filing of the issuer tied the class to; `sole_listed` the issuer's only listed "
        "common stock. A row with no security is kept and flagged: an issuer total, an "
        "unlisted class, or a count that cannot be split. Counts are as reported; a split "
        "after `as_of_date` is not applied."
    ),
    columns={
        "cik": "VARCHAR",
        "accession": "VARCHAR",
        "form": "VARCHAR",
        "filed": "DATE",
        "accepted_at": "TIMESTAMPTZ",
        "share_class": "VARCHAR",
        "as_of_date": "DATE",
        "shares": "DOUBLE",
        "security_id": "VARCHAR",
        # The trading symbol the cover named for the class, when it named one.
        "symbol": "VARCHAR",
        "basis": "VARCHAR",
        # sec_notes or companyfacts
        "source": "VARCHAR",
        "flags": "VARCHAR[]",
    },
    key=("cik", "accession", "share_class"),
    time="filed",
    partition="year",
    sort=("cik", "filed", "accession", "share_class"),
    rules=(
        Rule("basis_known", f"basis IS NULL OR basis IN {BASES}"),
        Rule("security_has_a_basis", "(security_id IS NULL) = (basis IS NULL)"),
        Rule("unassigned_is_flagged", "security_id IS NOT NULL OR len(flags) > 0"),
        flags.declared(FLAGS),
    ),
    available="accepted_at",
)
