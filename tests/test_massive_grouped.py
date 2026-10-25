import copy
import json

import pytest

from usequity import LakeError
from usequity.massive import grouped_parameters, parse_grouped

PARAMS = {"date": "2026-10-23", "adjusted": False, "include_otc": False, "max_symbols": 10}


BAR = {"T": "TEST", "o": 10, "h": 12, "l": 9, "c": 11, "v": 123.125, "n": 5, "t": 1792728000000}


def response(bars=None, **changes):
    records = [copy.deepcopy(BAR)] if bars is None else bars
    return {
        "status": "OK",
        "adjusted": False,
        "resultsCount": len(records),
        "results": records,
        **changes,
    }


def parse(data):
    return parse_grouped(
        {
            "body": json.dumps(data).encode(),
            "evidence_id": "e",
            "observed_at": "2026-10-25T06:00:00Z",
        },
        PARAMS,
    )


def test_grouped():
    assert len(parse(response())["price_observations"]) == 1
    with pytest.raises(LakeError):
        grouped_parameters({**PARAMS, "extra": "ignored"})
