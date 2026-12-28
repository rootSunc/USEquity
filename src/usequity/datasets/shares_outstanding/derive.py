"""From cover pages and companyfacts to ``shares_outstanding``. Pure frames, no lake.

Each count is tied to a security by the first of these that applies:

1. ``cover_symbol``: the cover tags a trading symbol under the count's class (or,
   for a count without a class, without one); the symbol is resolved through
   ``security_attributes`` on the filing date.
2. ``common_class``: a count without a class, whose cover tags symbols under
   exactly one common-stock class (``ClassOfStock=CommonStock``,
   ``CapitalUnitsByClass=CommonStockWithoutParValue``) beside its preferred
   stocks and notes.
3. ``title``: a class count whose filing tags one symbol without a class and one
   12(b) title naming that class letter ("Class A Common Stock" for
   ``CommonClassA``), or naming no letter for a class without one: one class
   listed, the others not.
4. ``class_map``: the latest earlier filing of the same issuer that tied the
   same class to a security.
5. ``sole_listed``: a count without a class, from an issuer with exactly one
   common stock (by type, and not named as a note or preferred) trading within :data:`LISTED_SLACK` of the filing.

A symbol on a cover is typed by the filer, and small filers type tickers of
companies that have nothing to do with them (FutureFuel's 2024 10-Q says ``F``).
So a count of another registrant than the security's issuer is left untied while
that issuer files its own periodic reports, unless both carry the same name; and
``sole_listed``, which rests on the reference list's CIK alone, needs that CIK to
carry the security's name or to have named the security on a cover (:mod:`.owners`).

A count without a class in a filing that also counts by share class is the
issuer's total and is left untied; dimensions that are not share classes
(consolidated entities, segments, exchanges) do not make it one. Filers name the
class axis many ways (``ClassOfStock``, ``ClassesOfShareCapital``,
``CapitalUnitsByClass``, ...), so any other single dimension counts as a class.
When one filing ties two counts to one security, only the most direct tie stays,
and neither when both have the same basis. Symbols are tried as written, with ``-``, ``/`` or a space
before a class letter read as ``.`` (``BRK-B`` → ``BRK.B``), and with a last
class letter split off (``BFB`` → ``BF.B``). A rewritten symbol, or one that
names a security other than a common stock, counts only when that security is
the filing issuer's or has no known issuer.

A tied count then gets ``shares_per_security``, from the ADS title on the same
cover when the security is a depositary share (:mod:`.depositary`), and any count
in the wrong unit is flagged (:mod:`.units`).
"""

from __future__ import annotations

from datetime import timedelta

import polars as pl

from usequity.datasets.shares_outstanding import depositary, owners, units
from usequity.intervals import attach

#: How far outside its first and last bar a security still counts as listed.
LISTED_SLACK = timedelta(days=30)
COMMON = ("CS",)
DEPOSITARY = ("ADRC",)
SCHEMA = {
    "cik": pl.String,
    "accession": pl.String,
    "form": pl.String,
    "filed": pl.Date,
    "accepted_at": pl.Datetime("us", "UTC"),
    "share_class": pl.String,
    "as_of_date": pl.Date,
    "shares": pl.Float64,
    "security_id": pl.String,
    "shares_per_security": pl.Float64,
    "symbol": pl.String,
    "basis": pl.String,
    "source": pl.String,
    "flags": pl.List(pl.String),
}
_LETTER = r"Class\s*([A-Z])\b"
#: Dimensions a cover count or symbol can carry that are not share classes.
_NOT_CLASS_AXES = (
    "ConsolidatedEntities",
    "BusinessSegments",
    "DocumentInformationDocument",
    "EntityListingsExchange",
    "DebtInstrument",
    "LegalEntity",
)
#: Basis order: when one filing ties two counts to one security, the more direct one stays.
_RANK = ("cover_symbol", "common_class", "title", "class_map", "sole_listed")


def class_like(share_class: pl.Expr) -> pl.Expr:
    """Whether a dimension is a single share class (any of the axes filers use for one)."""
    axis = share_class.str.extract(r"^([^=;]+)=")
    return (
        (share_class != "")
        & ~share_class.str.contains(";")
        & ~axis.is_in(_NOT_CLASS_AXES).fill_null(True)
    )


#: Names the security master gives preferred stocks, notes and units it typed as common.
_NOT_COMMON = (
    r"(?i)\bnotes?\b|debentures?\b|preferred|\bpfd\b|\bsenior\b|subordinated|\bdue\s+\d{4}"
    r"|perpetual|cumulative|warrants?\b|\brights?\b|\bunits?\b|depositary"
)
_COMMON_NAME = r"(?i)common (stock|shares?|units?)|ordinary shares?"


def not_common(name: pl.Expr) -> pl.Expr:
    """Whether a security typed common stock is named as something else."""
    return name.str.contains(_NOT_COMMON).fill_null(False) & ~name.str.contains(
        _COMMON_NAME
    ).fill_null(False)


def counts(cover: pl.DataFrame, facts: pl.DataFrame, filings: pl.DataFrame) -> pl.DataFrame:
    """Every count: cover rows, then companyfacts for filings the cover rows lack.

    *facts* are companyfacts' ``EntityCommonStockSharesOutstanding`` rows (cik,
    accession, form, filed, period_end, value); *filings* give ``accepted_at``.
    """
    from_cover = cover.filter(pl.col("shares").is_not_null()).select(
        "cik",
        "accession",
        "form",
        "filed",
        "accepted_at",
        "share_class",
        pl.col("as_of_date"),
        "shares",
        "symbols",
        pl.lit("sec_notes").alias("source"),
    )
    latest = (
        facts.filter(~pl.col("accession").is_in(cover["accession"].unique().implode()))
        .sort("period_end")
        .group_by("cik", "accession")
        .agg(
            pl.col("form").last(),
            pl.col("filed").last(),
            pl.col("period_end").last().alias("as_of_date"),
            pl.col("value").last().alias("shares"),
        )
        .join(
            filings.select("cik", "accession", "accepted_at"), on=["cik", "accession"], how="left"
        )
        .select(
            "cik",
            "accession",
            "form",
            "filed",
            "accepted_at",
            pl.lit("").alias("share_class"),
            "as_of_date",
            "shares",
            pl.lit([], dtype=pl.List(pl.String)).alias("symbols"),
            pl.lit("companyfacts").alias("source"),
        )
    )
    return pl.concat([from_cover, latest.cast(from_cover.schema)])


def variants(symbol: pl.Expr) -> pl.Expr:
    """A cover symbol as written and in the lake's ``BRK.B`` form, upper-cased."""
    written = symbol.str.strip_chars().str.to_uppercase()
    dotted = written.str.replace(r"^([A-Z]+)[\s/\-]([A-Z])$", "$1.$2")
    split = written.str.replace(r"^([A-Z]{2,})([A-Z])$", "$1.$2")
    return pl.concat_list(written, dotted, split).list.unique(maintain_order=True)


def derive(
    cover: pl.DataFrame,
    facts: pl.DataFrame,
    filings: pl.DataFrame,
    history: pl.DataFrame,
    securities: pl.DataFrame,
    spans: pl.DataFrame,
    issuers: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """``shares_outstanding``.

    *history* is ``security_attributes``; *securities* has ``security_id``,
    ``cik``, ``asset_type`` and ``name``; *spans* has ``security_id``, ``first_bar``,
    ``last_bar``; *issuers* has ``cik``, ``name`` and ``former_names``. *filings*
    with ``form`` and ``filed`` say when an issuer reports for itself.
    """
    rows = (
        counts(cover, facts, filings).with_row_index("_row").with_columns(_known=units.known_at())
    )
    common = securities.filter(pl.col("asset_type").is_in(COMMON))
    classed = rows.group_by("accession").agg(
        class_like(pl.col("share_class")).any().alias("_classed"),
        (class_like(pl.col("share_class")) & pl.col("share_class").str.extract(_LETTER).is_null())
        .sum()
        .alias("_letterless"),
    )
    plain = cover.filter(pl.col("share_class") == "").select(
        "accession", pl.col("symbols").alias("_plain_symbols"), pl.col("titles").alias("_titles")
    )
    common_symbols = (
        cover.filter(
            class_like(pl.col("share_class")),
            pl.col("share_class").str.contains(r"(?i)=.*(common|ordinary)"),
            pl.col("symbols").list.len() > 0,
        )
        .group_by("accession")
        .agg(pl.col("symbols").first().alias("_common_symbols"), pl.len().alias("_commons"))
        .filter(pl.col("_commons") == 1)
        .drop("_commons")
    )
    rows = (
        rows.join(classed, on="accession", how="left")
        .join(plain, on="accession", how="left")
        .join(common_symbols, on="accession", how="left")
    )

    named = _titles(cover)
    foreign = named.filter(
        pl.Series([depositary.american(title) for title in named["_title"]], dtype=pl.Boolean)
    )["accession"].unique()

    def resolve(frame: pl.DataFrame, basis: str) -> pl.DataFrame:
        return _resolved(frame, history, securities, foreign).with_columns(
            pl.lit(basis).alias("basis")
        )

    def untied(frame: pl.DataFrame, tied: pl.DataFrame) -> pl.DataFrame:
        return frame.filter(~pl.col("_row").is_in(tied["_row"].implode()))

    tied = resolve(
        rows.filter(pl.col("symbols").list.len() > 0).select(
            "_row", "cik", "accession", "filed", "symbols"
        ),
        "cover_symbol",
    )
    tied = pl.concat(
        [
            tied,
            resolve(
                untied(rows, tied)
                .filter(pl.col("share_class") == "", ~pl.col("_classed"))
                .drop_nulls("_common_symbols")
                .select(
                    "_row", "cik", "accession", "filed", pl.col("_common_symbols").alias("symbols")
                ),
                "common_class",
            ),
        ]
    )
    title_letter = (
        pl.col("_titles").list.first().str.extract(r"(?i)class\s*([A-Z])\b").str.to_uppercase()
    )
    tied = pl.concat(
        [
            tied,
            resolve(
                untied(rows, tied)
                .filter(
                    pl.col("share_class") != "",
                    pl.col("_plain_symbols").list.len() == 1,
                    pl.col("_titles").list.len() == 1,
                    pl.col("share_class").str.extract(_LETTER).eq_missing(title_letter),
                    # A title without a letter fits a letterless class only when it is the only one.
                    title_letter.is_not_null() | (pl.col("_letterless") == 1),
                )
                .select(
                    "_row", "cik", "accession", "filed", pl.col("_plain_symbols").alias("symbols")
                ),
                "title",
            ),
        ]
    )

    stranger = owners.strangers(tied, rows, filings, securities, issuers)
    tied = tied.filter(~pl.col("_row").is_in(stranger.implode()))
    direct = tied
    tied = _one_count_per_security(direct, rows)
    learned = (
        rows.join(tied.select("_row", "security_id"), on="_row")
        .filter(pl.col("share_class") != "", pl.col("accepted_at").is_not_null())
        .select("cik", "share_class", "_known", "accession", "security_id")
        .sort("_known", "accession")
    )
    mapped = (
        untied(rows, tied)
        .filter(pl.col("share_class") != "", pl.col("accepted_at").is_not_null())
        .sort("_known")
        .join_asof(
            learned,
            on="_known",
            by=["cik", "share_class"],
            strategy="backward",
            allow_exact_matches=False,
            check_sortedness=False,
        )
        .filter(pl.col("security_id").is_not_null())
        .select("_row", "security_id", pl.lit(None, dtype=pl.String).alias("symbol"))
        .with_columns(pl.lit("class_map").alias("basis"))
    )
    tied = pl.concat([tied, mapped])

    listed = (
        untied(rows, tied)
        .filter(pl.col("share_class") == "", ~pl.col("_classed"))
        .select("_row", "cik", "filed")
        .join(common.filter(~not_common(pl.col("name"))).select("security_id", "cik"), on="cik")
        .join(spans, on="security_id")
        .filter(
            pl.col("filed").is_between(
                pl.col("first_bar") - LISTED_SLACK, pl.col("last_bar") + LISTED_SLACK
            )
        )
        .group_by("_row")
        .agg(pl.col("security_id").unique())
    )
    sole = listed.filter(pl.col("security_id").list.len() == 1).select(
        "_row",
        pl.col("security_id").list.first(),
        pl.lit(None, dtype=pl.String).alias("symbol"),
        pl.lit("sole_listed").alias("basis"),
    )
    doubtful = owners.unsupported(sole, direct, rows, securities, issuers)
    sole = sole.filter(~pl.col("_row").is_in(doubtful.implode()))
    stranger = pl.concat([stranger, doubtful])
    several = listed.filter(pl.col("security_id").list.len() > 1)["_row"]
    candidates = pl.concat([tied, sole])
    tied = _one_count_per_security(candidates, rows)
    ambiguous = pl.concat([direct["_row"], candidates["_row"]]).filter(
        ~pl.concat([direct["_row"], candidates["_row"]]).is_in(tied["_row"].implode())
    )

    out = rows.join(tied, on="_row", how="left").with_columns(
        pl.when(pl.col("security_id").is_not_null())
        .then(pl.lit([], dtype=pl.List(pl.String)))
        .when(pl.col("_row").is_in(stranger.implode()))
        .then(pl.lit([owners.OTHER_ISSUER]))
        .when(pl.col("_row").is_in(ambiguous.implode()))
        .then(pl.lit(["tie_ambiguous"]))
        .when(pl.col("share_class") != "")
        .then(pl.lit(["class_not_mapped"]))
        .when(pl.col("_classed"))
        .then(pl.lit(["total_of_classes"]))
        .when(pl.col("_row").is_in(several.implode()))
        .then(pl.lit(["classes_not_split"]))
        .otherwise(pl.lit(["no_listed_security"]))
        .alias("flags")
    )
    out = _per_security(out, cover, history, securities)
    wrong = pl.col("_row").is_in(units.errors(out).implode())
    out = out.with_columns(
        pl.when(pl.col("security_id").is_not_null() & pl.col("shares_per_security").is_null())
        .then(pl.col("flags").list.concat(pl.lit(["ads_ratio_unknown"])))
        .otherwise(pl.col("flags"))
        .alias("flags")
    ).with_columns(
        pl.when(wrong)
        .then(pl.col("flags").list.concat(pl.lit(["unit_error"])))
        .otherwise(pl.col("flags"))
        .alias("flags")
    )
    return out.select(list(SCHEMA)).cast(SCHEMA).sort("cik", "filed", "accession", "share_class")


def _titles(cover: pl.DataFrame) -> pl.DataFrame:
    """Each 12(b) title a cover lists, with the ``symbols`` of its row."""
    return (
        cover.select("accession", "symbols", pl.col("titles").alias("_title"))
        .explode("_title")
        .drop_nulls("_title")
    )


def _per_security(
    rows: pl.DataFrame, cover: pl.DataFrame, history: pl.DataFrame, securities: pl.DataFrame
) -> pl.DataFrame:
    """Add ``shares_per_security``: what one tied security represents, null when not stated.

    The title that counts is the one beside the security's own ticker: a cover can
    list a sister company's depositary shares, or two classes with their own
    ratios. All titles are read only when none is beside a ticker it ever had. A
    security typed as common stock can still trade as depositary shares.
    """
    tied = (
        rows.drop_nulls("security_id")
        .select("_row", "accession", "security_id")
        .join(
            securities.select("security_id", pl.col("asset_type").alias("_type")).unique(
                "security_id"
            ),
            on="security_id",
            how="left",
        )
    )
    titles = _titles(cover)
    held = history.drop_nulls("security_id").select("security_id", pl.col("symbol")).unique()
    own = (
        titles.explode("symbols")
        .drop_nulls("symbols")
        .with_columns(variants(pl.col("symbols")).alias("symbol"))
        .explode("symbol")
        .join(held, on="symbol")
        .group_by("accession", "security_id")
        .agg(pl.col("_title").unique().alias("_own"))
    )
    every = titles.group_by("accession").agg(pl.col("_title").unique().alias("_every"))
    tied = tied.join(own, on=["accession", "security_id"], how="left").join(
        every, on="accession", how="left"
    )
    ratios = [
        depositary.per_security(own, every, typed=kind in DEPOSITARY)
        for own, every, kind in tied.select("_own", "_every", "_type").iter_rows()
    ]
    return rows.join(
        tied.select("_row", pl.Series("shares_per_security", ratios, dtype=pl.Float64)),
        on="_row",
        how="left",
    )


def _one_count_per_security(tied: pl.DataFrame, rows: pl.DataFrame) -> pl.DataFrame:
    """Ties without a filing's second count for the same security.

    The most direct basis keeps its tie; when two counts tie by the same basis,
    neither is kept.
    """
    ranked = tied.join(rows.select("_row", "accession"), on="_row").with_columns(
        pl.col("basis").replace_strict(_RANK, list(range(len(_RANK)))).alias("_rank")
    )
    best = ranked.with_columns(
        pl.col("_rank").min().over("accession", "security_id").alias("_best")
    ).filter(pl.col("_rank") == pl.col("_best"))
    alone = best.filter(pl.len().over("accession", "security_id") == 1)
    return alone.select(tied.columns)


def _resolved(
    rows: pl.DataFrame, history: pl.DataFrame, securities: pl.DataFrame, foreign: pl.Series
) -> pl.DataFrame:
    """Per row, the first of its symbols (as written, then rewritten) a security held on its filing date.

    A symbol as written may name another issuer's common stock (a company that
    reincorporated files under a new CIK); a rewritten symbol, or any other kind
    of security, must be the filing issuer's or have no known issuer. So must any
    symbol in a filing that lists depositary shares (*foreign* accessions): beside
    them the ordinary shares carry their home ticker, which can be another
    company's here (National Grid's ``NG``). A common
    stock is preferred over any other security the symbol named.
    """
    tried = (
        rows.explode("symbols")
        .with_columns(
            pl.col("symbols").alias("_named"), variants(pl.col("symbols")).alias("symbol")
        )
        .with_columns(pl.int_ranges(pl.col("symbol").list.len()).alias("_variant"))
        .explode("symbol", "_variant")
        .with_row_index("_try")
    )
    found = (
        attach(tried, history, "filed")
        .filter(pl.col("security_id").is_not_null())
        .join(
            securities.select("security_id", pl.col("cik").alias("_issuer"), "asset_type"),
            on="security_id",
            how="left",
        )
        .filter(
            pl.col("_issuer").is_null()
            | (pl.col("_issuer") == pl.col("cik"))
            # An issuer that reincorporated files under a new CIK for the same stock.
            | (
                (pl.col("_variant") == 0)
                & pl.col("asset_type").is_in(COMMON)
                & ~pl.col("accession").is_in(foreign.implode())
            )
        )
    )
    return (
        found.with_columns(pl.col("asset_type").is_in(COMMON).fill_null(False).alias("_common"))
        .sort("_row", "_common", "_try", descending=[False, True, False])
        .group_by("_row", maintain_order=True)
        .first()
        .select("_row", "security_id", pl.col("_named").alias("symbol"))
    )
