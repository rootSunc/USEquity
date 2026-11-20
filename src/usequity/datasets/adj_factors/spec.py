from __future__ import annotations

from equitylake_core.spec import DatasetSpec, Rule

SPEC = DatasetSpec(
    name="adj_factors",
    description=(
        "One row per ex-date on which a split, a USD cash dividend or a spin-off changes the "
        "scale of earlier prices, under the ticker of that day. `split_factor` and "
        "`dividend_factor` are that day's own multipliers for every earlier price of the "
        "security; a spin-off moves only `dividend_factor`, by the parent's share of the "
        "combined value at the ex-date close. A price is restated by the product of the rows after it, through every "
        "ticker the security had. A row is absent when nothing changes."
    ),
    columns={
        "ex_date": "DATE",
        "symbol": "VARCHAR",
        "split_factor": "DOUBLE",
        "dividend_factor": "DOUBLE",
        "flags": "VARCHAR[]",
    },
    key=("ex_date", "symbol"),
    time="ex_date",
    rules=(
        Rule("split_factor_positive", "split_factor > 0"),
        Rule("dividend_factor_positive", "dividend_factor > 0"),
    ),
)
