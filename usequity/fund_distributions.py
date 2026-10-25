import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser

from .core import canonical, identity
from .errors import LakeError

FUNDS = {
    "IVV": "/us/products/239726/ishares-core-sp-500-etf",
    "IWM": "/us/products/239710/ishares-russell-2000-etf",
    "TLT": "/us/products/239454/ishares-20-year-treasury-bond-etf",
}


COLUMNS = {
    "recordDate",
    "exDate",
    "payableDate",
    "totalDistribution",
    "incomeAmount",
    "shortTermCapitalGain",
    "longTermCapitalGain",
    "returnOnCapital",
}


def fail(message):
    raise LakeError("SOURCE_SCHEMA_ERROR", message)


class EmbeddedHistory(HTMLParser):
    def __init__(self):
        super().__init__()
        self.histories, self.title, self.in_title = [], [], False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.in_title = True
        attrs = dict(attrs)
        if tag == "walrus-render-on-client" and attrs.get("componentprops"):
            try:
                data = json.loads(attrs["componentprops"])
            except ValueError:
                fail("Invalid issuer component JSON")
            if isinstance(data, dict) and "distributionTableData" in data:
                self.histories.append(data["distributionTableData"])

    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False


def source_day(value):
    if type(value) is not int or not re.fullmatch(r"\d{8}", str(value)):
        fail("Expected issuer YYYYMMDD date")
    text = str(value)
    try:
        return date.fromisoformat(text[:4] + "-" + text[4:6] + "-" + text[6:])
    except ValueError:
        fail("Invalid issuer calendar date")


def source_amount(value):
    try:
        if isinstance(value, bool):
            raise TypeError
        parsed = Decimal(str(value))
        if not parsed.is_finite() or parsed < 0 or parsed.as_tuple().exponent < -10:
            raise ValueError
        return parsed
    except (InvalidOperation, ValueError, TypeError):
        fail("Invalid nonnegative issuer distribution")


def parse_distributions(response, params):
    fund = params["fund"]
    parser = EmbeddedHistory()
    parser.feed(response["body"].decode("utf-8-sig"))
    if fund not in FUNDS or fund not in [s.strip() for s in "".join(parser.title).split("|")]:
        fail("Fund page identity differs from the requested fund")
    if len(parser.histories) != 1 or not isinstance(parser.histories[0], list):
        fail("Expected one complete embedded distribution table")
    columns = parser.histories[0]
    if len(columns) != len(COLUMNS) or {c.get("name") for c in columns} != COLUMNS:
        fail("Issuer distribution columns changed")
    by_name = {c["name"]: c for c in columns}
    if any(not isinstance(c.get("value"), list) for c in columns):
        fail("Issuer column values must be arrays")
    sizes = {len(c["value"]) for c in columns}
    if len(sizes) != 1 or not next(iter(sizes)):
        fail("Issuer distribution columns are incomplete or misaligned")
    total = by_name["totalDistribution"]
    if total.get("prefix") != ["$"] * len(total["value"]):
        fail("Issuer distribution monetary symbol changed")
    begin, end = date.fromisoformat(params["start"]), date.fromisoformat(params["end"])
    rows, seen = [], set()
    for index in range(len(total["value"])):
        raw = {name: c["value"][index] for name, c in by_name.items()}
        ex_day, record, payable = (
            source_day(raw[k]) for k in ("exDate", "recordDate", "payableDate")
        )
        if ex_day > record or record > payable:
            fail("Issuer distribution dates are inconsistent")
        key = (ex_day, payable)
        if key in seen:
            fail("Duplicate issuer distribution date pair")
        seen.add(key)
        if not begin <= ex_day <= end:
            continue
        cash = source_amount(raw["totalDistribution"])
        if cash == 0:
            fail("A zero distribution row needs a separate cancellation review")
        components = {
            k: None if raw[k] is None else source_amount(raw[k])
            for k in COLUMNS - {"recordDate", "exDate", "payableDate", "totalDistribution"}
        }
        flags = [
            "source_identity_unreviewed",
            "publication_time_unverified",
            "currency_symbol_only",
            "tax_character_as_of_retrieval",
        ]
        if any(v is None for v in components.values()):
            flags.append("tax_component_missing")
        elif sum(components.values()) != cash:
            flags.append("tax_components_do_not_sum_to_total")
        rows.append(
            {
                "source_id": "ishares",
                "source_event_id": identity([fund, ex_day, payable]),
                "source_symbol": fund,
                "declaration_date": None,
                "ex_date": ex_day,
                "record_date": record,
                "pay_date": payable,
                "cash_amount": cash,
                "currency": None,
                "cash_basis": "fund_reported_per_share",
                "distribution_type": "fund_total_distribution",
                "evidence_ids": [response["evidence_id"]],
                "first_observed_at": response["observed_at"],
                "quality_flags": flags,
                "metadata_json": canonical(
                    {
                        "raw_row": raw,
                        "currency_symbol": "$",
                        "source_total_rows": len(total["value"]),
                        "filter_basis": "ex_date",
                        "component_tax_finality_verified": False,
                    }
                ).decode(),
            }
        )
    if not rows:
        raise LakeError("NO_DATA", "No fund distributions in the selected ex-date window")
    return {"dividend_source_observations": rows}
