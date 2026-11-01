from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from xml.etree import ElementTree as ET

from .core import canonical
from .errors import LakeError
from .xbrl import _xml


def _amount(value):
    text = (value or "").strip()
    if text in {"", "-", "N/A"}:
        return None
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1]
    if not re.fullmatch(r"[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", text):
        raise LakeError("SOURCE_SCHEMA_ERROR", "Unrecognized source numeric representation")
    try:
        value = Decimal(text.replace(",", ""))
        if not value.is_finite():
            raise InvalidOperation
        return value
    except InvalidOperation:
        raise LakeError("SOURCE_SCHEMA_ERROR", "Invalid holding amount") from None


def parse_13f(
    body, evidence, observed, *, manager_cik, accession, report_date, value_unit, amendment_type
):
    if (
        not str(manager_cik).isdigit()
        or len(str(manager_cik)) > 10
        or not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession)
    ):
        raise LakeError("INVALID_REQUEST", "Explicit manager CIK and accession required")
    if value_unit not in {"USD", "USD_thousands"}:
        raise LakeError(
            "INVALID_REQUEST", "13F value unit must be selected from the applicable source form"
        )
    if amendment_type not in {"original", "restatement", "new_holdings", "unverified"}:
        raise LakeError("INVALID_REQUEST", "Explicit amendment semantics required")
    day = date.fromisoformat(report_date)
    manager = str(manager_cik).zfill(10)
    root, _ = _xml(body)
    namespace = "http://www.sec.gov/edgar/document/thirteenf/informationtable"
    if root.tag != f"{{{namespace}}}informationTable":
        raise LakeError("SOURCE_SCHEMA_ERROR", "Expected SEC 13F information-table XML")
    rows = []
    for ordinal, item in enumerate(root.findall(f"{{{namespace}}}infoTable")):

        def text(path, required=True, *, element=item):
            value = element.findtext("/".join(f"{{{namespace}}}{part}" for part in path.split("/")))
            if required and (value is None or not value.strip()):
                raise LakeError("SOURCE_SCHEMA_ERROR", "Missing 13F field: " + path)
            return value.strip() if value else None

        quantity_type = text("shrsOrPrnAmt/sshPrnamtType")
        put_call = text("putCall", False)
        if quantity_type not in {"SH", "PRN"} or put_call not in {None, "Put", "Call"}:
            raise LakeError("SOURCE_SCHEMA_ERROR", "Unsupported 13F quantity or option type")
        value, quantity = _amount(text("value")), _amount(text("shrsOrPrnAmt/sshPrnamt"))
        if value is None or quantity is None or min(value, quantity) < 0:
            raise LakeError("QUALITY_ERROR", "13F amount or quantity missing/negative")
        voting = {
            name: _amount(text("votingAuthority/" + name, required=put_call != "Call"))
            for name in ("Sole", "Shared", "None")
        }
        if any(v is not None and (v < 0 or v % 1) for v in voting.values()):
            raise LakeError("QUALITY_ERROR", "Invalid 13F voting counts")
        rows.append(
            {
                "source_id": "sec",
                "evidence_ids": [evidence],
                "first_observed_at": observed,
                "manager_cik": manager,
                "accession": accession,
                "report_date": day,
                "row_number": ordinal,
                "issuer_name": text("nameOfIssuer"),
                "class_title": text("titleOfClass"),
                "cusip": text("cusip"),
                "quantity": quantity,
                "quantity_type": quantity_type,
                "put_call": put_call,
                "reported_value": value,
                "reported_value_unit": value_unit,
                "reported_value_usd": value * (1000 if value_unit == "USD_thousands" else 1),
                "investment_discretion": text("investmentDiscretion"),
                "amendment_type": amendment_type,
                "quality_flags": [
                    "cusip_identity_unverified",
                    "publication_time_unverified",
                    "amendment_composition_not_applied",
                ],
                "metadata_json": canonical(
                    {
                        "voting_authority": voting,
                        "other_manager": text("otherManager", False),
                        "value_unit_origin": "explicit_import_parameter",
                        "value_basis": "underlying_for_options_else_reported_holding",
                        "row_xml": ET.tostring(item, encoding="unicode"),
                    }
                ).decode(),
            }
        )
    if not rows:
        raise LakeError("NO_DATA", "Empty 13F information table")
    return {"institutional_holding_observations": rows}


def validate_13f_cover(body, rows, parameters):
    """Cross-check a public 13F cover against its explicit information-table import."""
    from datetime import datetime
    from decimal import localcontext

    root, _ = _xml(body)
    ns = "http://www.sec.gov/edgar/thirteenffiler"
    if root.tag != f"{{{ns}}}edgarSubmission":
        raise LakeError("SOURCE_SCHEMA_ERROR", "Expected public 13F cover XML")

    def text(path, optional=False):
        found = root.findall("/".join(f"{{{ns}}}{part}" for part in path.split("/")))
        if not found and optional:
            return None
        if len(found) != 1 or len(found[0]) or not (found[0].text or "").strip():
            raise LakeError("SOURCE_SCHEMA_ERROR", "Missing or ambiguous 13F cover field: " + path)
        return found[0].text.strip()

    header = "headerData/filerInfo/"
    cover = "formData/coverPage/"
    summary = "formData/summaryPage/"
    # Only public, masked filing documents belong in raw evidence storage.
    ccc = text(header + "filer/credentials/ccc", True)
    if ccc is not None and not re.fullmatch(r"[Xx*]+", ccc):
        raise LakeError(
            "INVALID_REQUEST", "Only public covers with masked submission codes accepted"
        )
    submission = text("headerData/submissionType")
    if submission not in {"13F-HR", "13F-HR/A"} or text(header + "liveTestFlag") != "LIVE":
        raise LakeError("SOURCE_SCHEMA_ERROR", "Expected LIVE 13F holdings report")
    cik = text(header + "filer/credentials/cik")
    if not re.fullmatch(r"\d{1,10}", cik) or cik.zfill(10) != str(parameters["manager_cik"]).zfill(
        10
    ):
        raise LakeError("QUALITY_ERROR", "13F cover manager differs from import")
    for path in (header + "periodOfReport", cover + "reportCalendarOrQuarter"):
        try:
            day = datetime.strptime(text(path), "%m-%d-%Y").date().isoformat()
        except ValueError:
            raise LakeError("SOURCE_SCHEMA_ERROR", "Invalid 13F cover reporting date") from None
        if day != parameters["report_date"]:
            raise LakeError("QUALITY_ERROR", "13F cover period differs from import")
    amended = text(cover + "isAmendment", True)
    kind = text(cover + "amendmentInfo/amendmentType", True)
    if submission == "13F-HR":
        if amended not in {None, "false", "0"} or kind is not None:
            raise LakeError("SOURCE_SCHEMA_ERROR", "Inconsistent original 13F cover")
        expected = "original"
    else:
        expected = {"RESTATEMENT": "restatement", "NEW HOLDINGS": "new_holdings"}.get(kind)
        if amended not in {"true", "1"} or expected is None:
            raise LakeError("SOURCE_SCHEMA_ERROR", "Unsupported 13F amendment cover")
    if parameters["amendment_type"] != expected:
        raise LakeError("QUALITY_ERROR", "13F cover amendment differs from import")
    count, value = text(summary + "tableEntryTotal"), text(summary + "tableValueTotal")
    if not count.isdigit() or not value.isdigit():
        raise LakeError("SOURCE_SCHEMA_ERROR", "13F cover totals must be nonnegative integers")
    with localcontext() as context:
        context.prec = 80
        total = sum((row["reported_value"] for row in rows), Decimal(0))
    if int(count) != len(rows) or Decimal(value) != total:
        raise LakeError("QUALITY_ERROR", "13F cover totals differ from information table")
    omitted = text(summary + "isConfidentialOmitted", True)
    if omitted not in {None, "true", "false", "1", "0"}:
        raise LakeError("SOURCE_SCHEMA_ERROR", "Invalid confidentiality flag")
    return {
        "manager_cik": cik.zfill(10),
        "report_date": parameters["report_date"],
        "amendment_type": expected,
        "table_entry_total": int(count),
        "table_value_total": value,
        "value_unit": parameters["value_unit"],
        "confidential_omitted": None if omitted is None else omitted in {"true", "1"},
        "accession_binding": "explicit_import_parameter_not_verified_by_cover",
        "publication_time_verified": False,
    }
