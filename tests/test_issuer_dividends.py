from decimal import Decimal

from usequity.issuer_dividends import parse_apple

PARAMS = {"start": "2024-01-01", "end": "2024-12-31"}


APPLE = b"""<html>Dividend amounts not split adjusted.<table><tr><th>Declared</th><th>Record</th><th>Payable</th><th>Amount</th><th>Type</th></tr><tr><td>February 1 ,2024</td><td>February 12, 2024</td><td>February 15, 2024</td><td>$.24</td><td>Regular Cash</td></tr><tr><td>Apr 23, 2014</td><td>Jun 2, 2014</td><td>Jun 9, 2014*</td><td>N/A</td><td>7-for-1 Stock Split</td></tr></table></html>"""


def response(body):
    return {"body": body, "evidence_id": "e", "observed_at": "2026-10-25T12:00:00Z"}


def test_declared_cash():
    row = parse_apple(response(APPLE), PARAMS)["dividend_source_observations"][0]
    assert row["cash_amount"] == Decimal("0.24")
    assert row.get("ex_date") is None
