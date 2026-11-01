from decimal import Decimal

from usequity.finra_daily import HEADER, parse_daily_short_volume

AT = "2026-10-27T18:00:00Z"


EID = "a" * 64


DATASET = "daily_short_volume_source_observations"


BODY = (
    "|".join(HEADER)
    + "\n20261026|AAPL|3.000001|0.100001|8.000002|B,Q,N\n20261026|BRK/A|1|0|1|Q\n2\n"
).encode()


def test_short_volume_and_symbol():
    rows = parse_daily_short_volume(BODY, EID, AT)[DATASET]
    assert rows[0]["short_volume"] == Decimal("3.000001")
    assert rows[1]["source_symbol"] == "BRK/A"
