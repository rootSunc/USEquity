from __future__ import annotations

from equitylake_core.spec import DatasetSpec, Rule

#: When in the market's day an announcement came, against the session of its New York date.
TIMINGS = ("before_open", "during_session", "after_close", "non_session")

SPEC = DatasetSpec(
    name="earnings_announcements",
    description=(
        "Every earnings release an issuer furnished on Form 8-K (item 2.02, or item 12 "
        "before 2004-08-23), one row per filing, amendments left out. `announced_at` is "
        "when EDGAR accepted it, the moment the market could know it. `timing` places it "
        "against the session of its New York date (before_open, during_session, "
        "after_close, or non_session on a day without one), and `reaction_date` is the "
        "first session whose close came after it: the day an event study measures. The 8-K "
        "often follows the newswire release by minutes or hours, so a release put out "
        "before the open can be filed during the session; the reaction date is the same "
        "session either way. Both are empty where `trading_calendar` does not reach. A "
        "release a company only put out on a newswire, without an 8-K, is not here."
    ),
    columns={
        "cik": "VARCHAR",
        "accession": "VARCHAR",
        "announced_at": "TIMESTAMPTZ",
        "filed": "DATE",
        # The 8-K's date of the earliest event it reports: usually the release's day.
        "event_date": "DATE",
        "timing": "VARCHAR",
        "reaction_date": "DATE",
    },
    key=("cik", "accession"),
    time="filed",
    partition="year",
    sort=("cik", "filed", "accession"),
    rules=(
        Rule("cik_is_ten_digits", "length(cik) = 10"),
        Rule(
            "timing_declared",
            "timing IS NULL OR timing IN (" + ", ".join(f"'{t}'" for t in TIMINGS) + ")",
        ),
        Rule("reaction_not_before", "reaction_date IS NULL OR reaction_date >= event_date - 7"),
    ),
    available="announced_at",
)
