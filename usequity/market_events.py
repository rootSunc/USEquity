from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import date
from decimal import Decimal

from .core import canonical
from .errors import LakeError


def _ftd_files(body):
    if len(body) > 32_000_000:
        raise LakeError("RESPONSE_TOO_LARGE", "FTD input exceeds bounded archive size")
    if not body.startswith(b"PK"):
        return [("local_text", body)]
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            members = [member for member in archive.infolist() if not member.is_dir()]
            if (
                not 1 <= len(members) <= 12
                or sum(m.file_size for m in members) > 32_000_000
                or len({m.filename for m in members}) != len(members)
                or any(
                    not m.filename.lower().endswith(".txt")
                    or m.flag_bits & 1
                    or m.filename.startswith(("/", "\\"))
                    or ".." in m.filename.replace("\\", "/").split("/")
                    for m in members
                )
            ):
                raise LakeError("SOURCE_SCHEMA_ERROR", "Unexpected FTD ZIP members or size")
            return [(m.filename, archive.read(m)) for m in members]
    except (zipfile.BadZipFile, RuntimeError, OSError):
        raise LakeError("SOURCE_SCHEMA_ERROR", "Invalid FTD ZIP archive") from None


def parse_sec_ftd(body, evidence, observed):
    header = ["SETTLEMENT DATE", "CUSIP", "SYMBOL", "QUANTITY (FAILS)", "DESCRIPTION", "PRICE"]
    records, keys = [], set()
    for name, content in _ftd_files(body):
        reader = csv.reader(io.StringIO(content.decode("utf-8-sig")), delimiter="|")
        if next(reader, None) != header:
            raise LakeError("SOURCE_SCHEMA_ERROR", "Unexpected SEC FTD header")
        member_count, member_quantity = 0, 0
        trailer_count = trailer_quantity = None
        for row_number, row in enumerate(reader):
            if not row or all(not value.strip() for value in row):
                continue
            if len(row) == 1:
                count_match = re.fullmatch(r"Trailer record count (\d+)", row[0])
                quantity_match = re.fullmatch(r"Trailer total quantity of shares (\d+)", row[0])
                if count_match and trailer_count is None and trailer_quantity is None:
                    trailer_count = int(count_match[1])
                    continue
                if quantity_match and trailer_count is not None and trailer_quantity is None:
                    trailer_quantity = int(quantity_match[1])
                    continue
            if trailer_count is not None or len(row) != len(header):
                raise LakeError("SOURCE_SCHEMA_ERROR", "Invalid FTD row or trailer ordering")
            raw = dict(zip(header, (value.strip() for value in row), strict=True))
            if not re.fullmatch(r"\d{8}", raw["SETTLEMENT DATE"]) or not re.fullmatch(
                r"[A-Z0-9*@#]{9}", raw["CUSIP"]
            ):
                raise LakeError("SOURCE_SCHEMA_ERROR", "Invalid FTD date or CUSIP")
            day = date.fromisoformat(raw["SETTLEMENT DATE"])
            if not raw["QUANTITY (FAILS)"].isdigit():
                raise LakeError("SOURCE_SCHEMA_ERROR", "FTD balance must be a nonnegative integer")
            member_count += 1
            member_quantity += int(raw["QUANTITY (FAILS)"])
            price = raw["PRICE"]
            if price != "." and not re.fullmatch(r"\d+(?:\.\d+)?", price):
                raise LakeError(
                    "SOURCE_SCHEMA_ERROR",
                    "FTD reference price must be numeric or the source missing marker",
                )
            key = (raw["CUSIP"], day)
            if key in keys:
                raise LakeError(
                    "FACT_CONFLICT", "Duplicate CUSIP and settlement date in FTD archive"
                )
            keys.add(key)
            records.append(
                {
                    "source_id": "sec",
                    "evidence_ids": [evidence],
                    "first_observed_at": observed,
                    "cusip": raw["CUSIP"],
                    "source_symbol": raw["SYMBOL"] or None,
                    "name": raw["DESCRIPTION"],
                    "settlement_date": day,
                    "balance_shares": int(raw["QUANTITY (FAILS)"]),
                    "unit": "shares_outstanding_failure_balance",
                    "previous_close_reference": None if price == "." else Decimal(price),
                    "quality_flags": ["source_identity_unverified", "publication_time_unverified"]
                    + (["source_missing_price"] if price == "." else []),
                    "metadata_json": canonical(
                        {
                            "raw_row": raw,
                            "archive_member": name,
                            "row_number": row_number,
                            "coverage_system": "NSCC_CNS",
                            "balance_not_daily_new_fails": True,
                            "absence_not_imputed_zero": True,
                            "price_basis": "source_previous_day_reference",
                        }
                    ).decode(),
                }
            )
        if trailer_count is not None and (
            trailer_count != member_count or trailer_quantity != member_quantity
        ):
            raise LakeError("SOURCE_SCHEMA_ERROR", "FTD trailer totals differ from member rows")
    return {"ftd_source_observations": records}
