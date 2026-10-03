from decimal import Decimal

from usequity.treasury import parse_treasury_curve


def feed(fields="", day="2024-01-02T00:00:00"):
    return f"""<feed xmlns="http://www.w3.org/2005/Atom"
    xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices"
    xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata">
    <title>DailyTreasuryYieldCurveRateData</title><updated>2026-09-28T15:00:00Z</updated>
    <entry><updated>2026-09-28T15:00:00Z</updated><content><m:properties>
    <d:Id>1</d:Id><d:NEW_DATE>{day}</d:NEW_DATE>{fields}
    </m:properties></content></entry></feed>""".encode()


def parse(body, **kwargs):
    return parse_treasury_curve(body, "synthetic", "2026-09-28T16:00:00Z", **kwargs)


def test_negative_yield_is_valid_and_absent_tenor_not_backfilled():
    rows = parse(feed("<d:BC_1MONTH>-0.01</d:BC_1MONTH>"))["yield_curve_observations"]
    assert len(rows) == 1 and rows[0]["yield_percent"] == Decimal("-0.01")
