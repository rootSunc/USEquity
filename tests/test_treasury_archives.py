import csv
import io

from usequity.treasury_archives import (
    PRODUCTS,
    parse_nominal_archive,
    parse_real_archive,
)

NOMINAL = "treasury-nominal-archive-1990-2023"


REAL = "treasury-real-archive-2003-2023"


AT = "2026-10-27T12:30:00Z"


EID = "b" * 64


def source(product=REAL):
    if product == REAL:
        return [
            ["date", "5 yr", "7 yr", "10 yr", "20 yr", "30 yr"],
            ["01/02/2003", "1.75", "2.24", "2.43", "", ""],
            ["01/03/2003", "-0.50", "0", "1.2", "1.5", ""],
        ]
    return [
        ["date", *PRODUCTS[NOMINAL]["tenors"]],
        [
            "01/02/1990",
            "",
            "",
            "7.83",
            "",
            "7.89",
            "7.81",
            "7.87",
            "7.90",
            "7.87",
            "7.98",
            "7.94",
            "",
            "8.0",
        ],
    ]


def body(rows):
    s = io.StringIO(newline="")
    csv.writer(s, lineterminator="\n").writerows(rows)
    return s.getvalue().encode()


def test_two_archive_types():
    assert parse_real_archive(body(source()), EID, AT)["yield_curve_observations"]
    assert parse_nominal_archive(body(source(NOMINAL)), EID, AT)["yield_curve_observations"]
