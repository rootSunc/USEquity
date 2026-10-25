import re
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser

from .core import canonical, identity
from .errors import LakeError


def fail(message):
    raise LakeError("SOURCE_SCHEMA_ERROR", message)


def amount(value):
    try:
        value = Decimal(str(value).replace("$", "").replace(",", "").strip())
        if not value.is_finite() or value <= 0 or value.as_tuple().exponent < -10:
            raise ValueError
        return value
    except (InvalidOperation, ValueError):
        fail("Invalid positive cash amount or unsupported precision")


def named_date(value):
    value = re.sub(r"\s*,\s*", ", ", value.replace("*", "").strip())
    value = re.sub(r"\bSept\b", "Sep", value)
    for pattern in ("%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(value, pattern).replace(tzinfo=UTC).date()
        except ValueError:
            pass
    fail("Unrecognized issuer date")


class Tables(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables, self.row, self.cell, self.table = [], None, None, None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            if self.table is not None:
                fail("Nested issuer tables are not supported")
            self.table = []
        elif self.table is not None and tag == "tr":
            self.row = []
        elif self.row is not None and tag in {"td", "th"}:
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in {"td", "th"} and self.cell is not None:
            self.row.append(" ".join(" ".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.table.append(self.row)
            self.row = None
        elif tag == "table" and self.table is not None:
            self.tables.append(self.table)
            self.table = None


def observation(source, symbol, declared, ex_day, record, payable, cash, response, basis, raw):
    if declared > record or record > payable or ex_day and ex_day > payable:
        fail("Issuer cash dates are inconsistent")
    return {
        "source_id": source,
        "source_event_id": identity([symbol, payable, "regular_cash"]),
        "source_symbol": symbol,
        "declaration_date": declared,
        "ex_date": ex_day,
        "record_date": record,
        "pay_date": payable,
        "cash_amount": cash,
        "currency": None,
        "cash_basis": basis,
        "distribution_type": "regular_cash",
        "evidence_ids": [response["evidence_id"]],
        "first_observed_at": response["observed_at"],
        "quality_flags": [
            "source_identity_unreviewed",
            "publication_time_unverified",
            "currency_symbol_only",
        ],
        "metadata_json": canonical(
            {"raw_row": raw, "currency_symbol": "$", "ex_date_inferred": False}
        ).decode(),
    }


def checked(rows, params):
    selected = [
        r
        for r in rows
        if date.fromisoformat(params["start"]) <= r["pay_date"] <= date.fromisoformat(params["end"])
    ]
    if len({r["source_event_id"] for r in selected}) != len(selected):
        fail("Duplicate issuer dividend event")
    if not selected:
        raise LakeError("NO_DATA", "No issuer cash payments in the selected window")
    return {"dividend_source_observations": selected}


def parse_apple(response, params):
    text = response["body"].decode("utf-8-sig")
    if not re.search(r"Dividend amounts\s+not\s+split adjusted", text, re.IGNORECASE):
        fail("Apple unadjusted amount convention is absent")
    parser = Tables()
    parser.feed(text)
    tables = [
        t
        for t in parser.tables
        if t and t[0] == ["Declared", "Record", "Payable", "Amount", "Type"]
    ]
    if len(tables) != 1:
        fail("Expected exactly one Apple dividend history table")
    rows = []
    for raw in tables[0][1:]:
        if len(raw) != 5:
            fail("Unexpected Apple history row")
        if "Stock Split" in raw[4] and raw[3] == "N/A":
            continue
        if raw[4] != "Regular Cash":
            fail("Unrecognized Apple distribution type")
        declared, record, payable = map(named_date, raw[:3])
        rows.append(
            observation(
                "apple_ir",
                "AAPL",
                declared,
                None,
                record,
                payable,
                amount(raw[3]),
                response,
                "issuer_unadjusted_per_share",
                raw,
            )
        )
    return checked(rows, params)
