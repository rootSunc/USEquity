from __future__ import annotations

from equitylake_core.spec import DatasetSpec, Rule

from usequity.datasets import flags

FLAGS = {
    "total_of_classes": "a count without a class in a filing that also counts by class: the issuer's total",
    "classes_not_split": "one count for an issuer with more than one listed common stock",
    "class_not_mapped": "a class no listed security could be tied to (often an unlisted class)",
    "no_listed_security": "the issuer had no listed common stock around the filing",
    "symbol_of_other_issuer": "the cover names a security whose own issuer reports for itself",
    "tie_ambiguous": "another count of the same filing was tied to the same security as directly",
    "unit_error": "a suspect change of scale relative to earlier share counts",
    "ads_ratio_unknown": "tied to depositary shares whose cover does not say what one represents",
}
#: Flags of a count that must not be multiplied by a price.
UNUSABLE = ("unit_error", "ads_ratio_unknown")
#: How a count was tied to its security, most direct first.
BASES = ("cover_symbol", "common_class", "title", "class_map", "sole_listed")

SPEC = DatasetSpec(
    name="shares_outstanding",
    schema_version=4,
    description=(
        "Common shares outstanding from filing cover pages, tied to the security they count. "
        "One row per filing and share class: the count from `cover_pages` (SEC Notes data "
        "sets, by class), or for a filing not in them the one count SEC's companyfacts "
        "holds. `as_of_date` is the date the cover states the count for; `accepted_at` is "
        "when it could first be known. `basis` says how the security was found: "
        "`cover_symbol` the class's trading symbol on the same cover; `common_class` the "
        "symbol of the one common-stock class on a cover that counts without a class; "
        "`title` the cover's "
        "only symbol, whose 12(b) title names the class; `class_map` the security an earlier "
        "filing of the issuer tied the class to; `sole_listed` the issuer's only listed "
        "common stock. A row with no security is kept and flagged: an issuer total, an "
        "unlisted class, or a count that cannot be split. Counts are as reported; a split "
        "after `as_of_date` is not applied. `shares_per_security` is how many counted shares "
        "one listed security represents: 1, or for depositary shares the number the same "
        "filing's cover states, as of `filed`. Divide by it to get listed securities, and when "
        "it is not 1 apply only splits after `filed`. Skip rows flagged "
        "`unit_error` or `ads_ratio_unknown` when valuing. A later report may confirm a new "
        "scale for its own count. It never changes an earlier count's unit flag."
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
        # Counted shares one listed security represents; null when untied or unknown.
        "shares_per_security": "DOUBLE",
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
        Rule("ratio_positive", "shares_per_security IS NULL OR shares_per_security > 0"),
        flags.declared(FLAGS),
    ),
    available="accepted_at",
)
