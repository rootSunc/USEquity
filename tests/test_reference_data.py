import json

import pytest

from usequity import LakeError
from usequity.reference import normalize_symbol
from usequity.sources import parse_openfigi, parse_sec_tickers

TICKERS = {
    "fields": ["cik", "name", "ticker", "exchange"],
    "data": [
        [1652044, "Alphabet Inc.", "GOOGL", "Nasdaq"],
        [1652044, "Alphabet Inc.", "GOOG", "Nasdaq"],
        [1067983, "BERKSHIRE HATHAWAY INC", "BRK-B", "NYSE"],
    ],
}


def test_sec_ticker_snapshot_is_current_only():
    rows = parse_sec_tickers(json.dumps(TICKERS).encode(), "e", "2026-09-29T21:00:00Z")[
        "issuer_ticker_observations"
    ]
    assert [r["cik"] for r in rows] == ["0001652044", "0001652044", "0001067983"]
    assert all(r["quality_flags"] == ["current_snapshot_only"] for r in rows)
    with pytest.raises(LakeError):
        parse_sec_tickers(b'{"fields":["cik","ticker"],"data":[]}', "e", "2026-09-29T21:00:00Z")


def test_two_spellings_and_a_mapping():
    assert normalize_symbol("ABC-B") == normalize_symbol("ABC/B") == "ABC.B"
    rows = parse_openfigi(
        b'[{"data":[{"figi":"dummy"}]}]', "test", "2025-09-01T10:00:00Z", [{"idValue": "ABC"}]
    )
    assert rows["figi_observations"][0]["figi"] == "dummy"
