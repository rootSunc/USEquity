import html
import json
from decimal import Decimal

from usequity.fund_distributions import COLUMNS, parse_distributions

PARAMS = {"start": "2026-01-01", "end": "2026-10-23"}


def response(body):
    return {"body": body, "evidence_id": "synthetic", "observed_at": "2026-10-25T12:00:00Z"}


def fund_html(*, missing=False, duplicate=False, misaligned=False, ticker="TLT"):
    values = {
        "recordDate": 20260901,
        "exDate": 20260901,
        "payableDate": 20260908,
        "totalDistribution": "0.300000",
        "incomeAmount": None if missing else "0.300000",
        "shortTermCapitalGain": "0.000000",
        "longTermCapitalGain": "0.000000",
        "returnOnCapital": "0.000000",
    }
    count = 2 if duplicate else 1
    columns = [
        {"name": k, "value": [values[k]] * count, "prefix": ["$"] * count} for k in sorted(COLUMNS)
    ]
    if misaligned:
        columns[0]["value"].append(values[columns[0]["name"]])
    encoded = html.escape(json.dumps({"distributionTableData": columns}), quote=True)
    return f'<title>Fund | {ticker}</title><walrus-render-on-client componentprops="{encoded}"></walrus-render-on-client>'.encode()


def test_cash_distribution():
    row = parse_distributions(response(fund_html(missing=True)), {**PARAMS, "fund": "TLT"})[
        "dividend_source_observations"
    ][0]
    assert row["cash_amount"] == Decimal("0.3")
    assert row.get("currency") is None
