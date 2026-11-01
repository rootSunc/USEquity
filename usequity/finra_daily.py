import csv
import io
import re
from datetime import date
from decimal import Decimal

from .core import utc

PRODUCT = "finra-cnms-daily-20261026"


SOURCE_PATH = "/equity/regsho/daily/CNMSshvol20261026.txt"


SOURCE_DATE = date(2026, 10, 26)


HOST = "cdn.finra.org"


HEADER = ("Date", "Symbol", "ShortVolume", "ShortExemptVolume", "TotalVolume", "Market")


NUMBERS = ("ShortVolume", "ShortExemptVolume", "TotalVolume")


def parse_daily_short_volume(body, evidence, observed):
    from .public_datasets import common, fail, metadata, value

    lines = body.decode("utf-8-sig").splitlines()
    if not 2 <= len(lines) <= 50_002 or lines[0] != "|".join(HEADER):
        fail("Exact CNMS six-field header and bounded source file required")
    if not re.fullmatch(r"(?:0|[1-9][0-9]{0,4})", lines[-1]) or int(lines[-1]) != len(lines) - 2:
        fail("CNMS final trailer must equal the complete source data-row count")
    if SOURCE_DATE > utc(observed).date():
        fail("CNMS selected trade date follows source observation date")
    rows, symbols = [], set()
    for line_number, line in enumerate(lines[1:-1], 2):
        cells = next(csv.reader(io.StringIO(line), delimiter="|", strict=True))
        if len(cells) != 6 or cells[0] != SOURCE_DATE.strftime("%Y%m%d"):
            fail("CNMS records must have six fields and the exact selected trade date")
        raw = dict(zip(HEADER, cells, strict=True))
        symbol = raw["Symbol"]
        if not re.fullmatch(r"[!-~]{1,14}", symbol) or "|" in symbol or symbol in symbols:
            fail("CNMS requires unique bounded nonempty source symbols")
        symbols.add(symbol)
        markets = raw["Market"].split(",")
        if any(m not in {"B", "Q", "N", "D"} for m in markets) or len(set(markets)) != len(markets):
            fail("CNMS Market must retain distinct TRF/ADF reporting codes")
        quantities, places = {}, {}
        for field in NUMBERS:
            text = raw[field]
            if not re.fullmatch(r"(?:0|[1-9][0-9]{0,17})(?:\.[0-9]{1,6})?", text):
                fail("CNMS volumes require nonnegative exact shares with at most six decimals")
            number, rounded = value(text)
            if rounded:
                fail("CNMS source shares must fit without precision rounding")
            quantities[field], places[field] = number, len(text.split(".")[1]) if "." in text else 0
        short, exempt, total = (quantities[k] for k in NUMBERS)
        if not Decimal(0) <= exempt <= short <= total:
            fail("CNMS exempt volume is a subset of short volume, bounded by total volume")
        fractional = any(number % 1 for number in quantities.values())
        c = common("finra", evidence, observed)
        rows.append(
            {
                **c,
                "market_file": "CNMS",
                "source_symbol": symbol,
                "session_date": SOURCE_DATE,
                "venue_scope": raw["Market"],
                "unit": "shares",
                "session_scope": "regular",
                "short_volume": short,
                "short_exempt_volume": exempt,
                "total_volume": total,
                "quality_flags": c["quality_flags"]
                + ["source_symbol_only", "off_exchange_reported_volume_only"]
                + (["source_fractional_shares_present"] if fractional else [])
                + (
                    ["source_decimal_precision_differs_from_2021_layout"]
                    if any(places.values())
                    else []
                ),
                "metadata_json": metadata(
                    source_line=line_number,
                    source_record=raw,
                    source_line_text=line,
                    declared_file_rows=int(lines[-1]),
                    source_decimal_places=places,
                    market_file="CNMS",
                    market_codes=markets,
                    short_volume_includes_exempt=True,
                    session_definition="normal_market_hours_publicly_disseminated_TRF_ADF_reports",
                    measure="reported_short_sale_volume_not_short_interest",
                    total_volume_scope="same_CNMS_file_not_consolidated_exchange_tape",
                    source_symbol_not_canonical_security_identity=True,
                    current_retrieval_not_historical_vintage=True,
                ),
            }
        )
    return {"daily_short_volume_source_observations": rows}
