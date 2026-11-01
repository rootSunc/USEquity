import csv
import io
import re
from datetime import date
from decimal import Decimal

from .core import canonical, utc

BASE_PATH = "/resource-center/data-chart-center/interest-rates/daily-treasury-rate-archives/"


PRODUCTS = {
    "treasury-nominal-archive-1990-2023": {
        "path": BASE_PATH + "par-yield-curve-rates-1990-2023.csv",
        "curve_id": "UST_NOMINAL_PAR",
        "tenors": (
            "1 mo",
            "2 mo",
            "3 mo",
            "4 mo",
            "6 mo",
            "1 yr",
            "2 yr",
            "3 yr",
            "5 yr",
            "7 yr",
            "10 yr",
            "20 yr",
            "30 yr",
        ),
        "start": date(1990, 1, 2),
        "end": date(2023, 12, 31),
        "curve_type": "nominal_par_constant_maturity",
    },
    "treasury-real-archive-2003-2023": {
        "path": BASE_PATH + "par-real-yield-curve-rates-2003-2023.csv",
        "curve_id": "UST_REAL_PAR",
        "tenors": ("5 yr", "7 yr", "10 yr", "20 yr", "30 yr"),
        "start": date(2003, 1, 2),
        "end": date(2023, 12, 31),
        "curve_type": "real_tips_par_constant_maturity",
    },
}


def parse_archive(product, body, evidence, observed):
    from .public_datasets import common, fail

    spec = PRODUCTS[product]
    records = csv.reader(io.StringIO(body.decode("utf-8-sig")), strict=True)
    header = next(records, None)
    if header != ["date", *spec["tenors"]]:
        fail("Explicit Treasury archive header required; wrong products and HTML are rejected")
    rows, previous = [], None
    for ordinal, cells in enumerate(records):
        if ordinal >= 10_000 or len(cells) != len(header):
            fail("Treasury archive row bound or field count changed")
        raw = dict(zip(header, cells, strict=True))
        if not re.fullmatch(r"[0-9]{2}/[0-9]{2}/[0-9]{4}", cells[0]):
            fail("Explicit Treasury archive MM/DD/YYYY date required")
        month, day, year = map(int, cells[0].split("/"))
        day = date(year, month, day)
        if not spec["start"] <= day <= min(spec["end"], utc(observed).date()):
            fail("Treasury archive date outside its explicit filename period")
        if previous is not None and day <= previous:
            fail("Treasury archive dates must increase uniquely")
        previous = day
        for field in spec["tenors"]:
            value = raw[field]
            if value == "":
                number = None
            else:
                if not re.fullmatch(r"-?[0-9]+(?:\.[0-9]{1,10})?", value):
                    fail("Treasury archive decimal yield or explicit empty cell required")
                number = Decimal(value)
                if abs(number) >= Decimal(10) ** 28:
                    fail("Treasury yield exceeds exact decimal schema")
            c = common("treasury", evidence, observed)
            rows.append(
                {
                    **c,
                    "curve_id": spec["curve_id"],
                    "observation_date": day,
                    "tenor": field.replace(" mo", "M").replace(" yr", "Y"),
                    "source_field": field,
                    "currency": "USD",
                    "unit": "annual_percent",
                    "yield_percent": number,
                    "quality_flags": c["quality_flags"]
                    + (["source_missing_value", "source_empty_cell"] if number is None else []),
                    "metadata_json": canonical(
                        {
                            "product": product,
                            "source_row": ordinal,
                            "source_fields": raw,
                            "raw_value": value,
                            "curve_type": spec["curve_type"],
                            "archive_end_year": 2023,
                            "missing_dates_not_imputed": True,
                            "empty_cell_not_zero_or_forward_filled": True,
                            "methodology_change_date": "2021-12-06",
                            "not_zero_coupon_curve_or_daily_return": True,
                        }
                    ).decode(),
                }
            )
    if not rows:
        fail("Nonempty Treasury archive required")
    return {"yield_curve_observations": rows}


def parse_nominal_archive(body, evidence, observed):
    return parse_archive("treasury-nominal-archive-1990-2023", body, evidence, observed)


def parse_real_archive(body, evidence, observed):
    return parse_archive("treasury-real-archive-2003-2023", body, evidence, observed)
