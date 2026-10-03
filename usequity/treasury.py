from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from .core import canonical
from .errors import LakeError
from .xbrl import _xml

ATOM = "{http://www.w3.org/2005/Atom}"


DATA = "{http://schemas.microsoft.com/ado/2007/08/dataservices}"


META = "{http://schemas.microsoft.com/ado/2007/08/dataservices/metadata}"


TENORS = {
    "BC_1MONTH": "1M",
    "BC_1_5MONTH": "1.5M",
    "BC_2MONTH": "2M",
    "BC_3MONTH": "3M",
    "BC_4MONTH": "4M",
    "BC_6MONTH": "6M",
    **{f"BC_{year}YEAR": f"{year}Y" for year in (1, 2, 3, 5, 7, 10, 20, 30)},
}


def month_request(params):
    if not isinstance(params, dict) or set(params) != {"month"}:
        raise LakeError("INVALID_REQUEST", "Treasury requires only an explicit month YYYYMM")
    month = params["month"]
    if not isinstance(month, str) or not re.fullmatch(r"\d{6}", month):
        raise LakeError("INVALID_REQUEST", "Treasury month must be YYYYMM")
    try:
        date(int(month[:4]), int(month[4:]), 1)
    except ValueError:
        raise LakeError("INVALID_REQUEST", "Invalid Treasury calendar month") from None
    return month


def parse_treasury_curve(body, evidence, observed, *, expected_month=None):
    if expected_month is not None:
        month_request({"month": expected_month})
    root, _ = _xml(body)
    if (
        root.tag != ATOM + "feed"
        or root.findtext(ATOM + "title") != "DailyTreasuryYieldCurveRateData"
    ):
        raise LakeError("SOURCE_SCHEMA_ERROR", "Expected nominal Treasury par yield curve feed")
    if any(link.get("rel") == "next" for link in root.findall(ATOM + "link")):
        raise LakeError(
            "COVERAGE_GAP", "Paginated Treasury feed is not a complete monthly response"
        )
    rows, dates = [], set()
    entries = root.findall(ATOM + "entry")
    if not entries:
        raise LakeError("COVERAGE_GAP", "Treasury feed contains no observations")
    for entry in entries:
        properties = entry.findall(ATOM + "content/" + META + "properties")
        if len(properties) != 1:
            raise LakeError("SOURCE_SCHEMA_ERROR", "Expected one Treasury property block")
        raw, values = {}, {}
        for field in properties[0]:
            if not field.tag.startswith(DATA):
                raise LakeError("SOURCE_SCHEMA_ERROR", "Unexpected Treasury field namespace")
            name = field.tag.removeprefix(DATA)
            if name in raw or name not in {*TENORS, "Id", "NEW_DATE", "BC_30YEARDISPLAY"}:
                raise LakeError("SOURCE_SCHEMA_ERROR", "Duplicate or unsupported Treasury field")
            text = (field.text or "").strip()
            null = field.get(META + "null")
            if null not in (None, "true", "false") or (null == "true" and text):
                raise LakeError("SOURCE_SCHEMA_ERROR", "Conflicting Treasury null representation")
            raw[name] = None if null == "true" else text
            if name in TENORS or name == "BC_30YEARDISPLAY":
                if raw[name] is None:
                    values[name] = None
                elif not re.fullmatch(r"-?\d+(?:\.\d+)?", text):
                    raise LakeError("SOURCE_SCHEMA_ERROR", "Expected decimal annual percent yield")
                else:
                    values[name] = Decimal(text)
        day_text = raw.get("NEW_DATE") or ""
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T00:00:00", day_text):
            raise LakeError(
                "SOURCE_SCHEMA_ERROR", "Treasury observation requires a date-only midnight label"
            )
        try:
            day = date.fromisoformat(day_text[:10])
        except ValueError:
            raise LakeError("SOURCE_SCHEMA_ERROR", "Invalid Treasury observation date") from None
        if day in dates:
            raise LakeError("FACT_CONFLICT", "Duplicate Treasury curve date")
        dates.add(day)
        if expected_month is not None and day.strftime("%Y%m") != expected_month:
            raise LakeError("COVERAGE_GAP", "Treasury response is outside requested month")
        if not (set(values) & TENORS.keys()):
            raise LakeError("SOURCE_SCHEMA_ERROR", "Curve has no supported tenors")
        if "BC_30YEARDISPLAY" in values and (
            "BC_30YEAR" not in values or values["BC_30YEAR"] != values["BC_30YEARDISPLAY"]
        ):
            raise LakeError(
                "FACT_CONFLICT", "Treasury 30-year display differs from canonical tenor"
            )
        for field, tenor in TENORS.items():
            if field not in values:  # Tenors introduced later must not be backfilled.
                continue
            flags = ["publication_time_unverified", "retrieval_snapshot_not_historical_vintage"]
            if values[field] is None:
                flags.append("source_missing_value")
            rows.append(
                {
                    "curve_id": "UST_NOMINAL_PAR",
                    "observation_date": day,
                    "tenor": tenor,
                    "source_field": field,
                    "currency": "USD",
                    "unit": "annual_percent",
                    "yield_percent": values[field],
                    "source_id": "treasury",
                    "evidence_ids": [evidence],
                    "first_observed_at": observed,
                    "quality_flags": flags,
                    "metadata_json": canonical(
                        {
                            "source_fields": raw,
                            "feed_updated": root.findtext(ATOM + "updated"),
                            "entry_updated": entry.findtext(ATOM + "updated"),
                            "curve_type": "nominal_par_constant_maturity",
                            "missing_dates_not_imputed": True,
                        }
                    ).decode(),
                }
            )
    return {"yield_curve_observations": rows}
