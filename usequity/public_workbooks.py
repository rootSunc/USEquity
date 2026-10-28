import io
import posixpath
import re
import zipfile
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from xml.etree import ElementTree as ET

from .errors import LakeError

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def fail(message):
    raise LakeError("SOURCE_SCHEMA_ERROR", message)


@dataclass(frozen=True)
class Cell:
    kind: str = "blank"
    raw: str = ""
    style: str = ""


@dataclass
class Sheet:
    cells: dict
    rows: int
    columns: int
    formats: dict | None = None

    def cell(self, row, column):
        return self.cells.get((row, column), Cell())

    def number_format(self, cell):
        return (self.formats or {}).get(cell.style, "General")


def read_sheets(body, selected, *, max_rows=20000):
    if not isinstance(body, bytes) or len(body) > 8_000_000:
        raise LakeError("RESPONSE_TOO_LARGE", "Workbook exceeds 8 MB input bound")
    if not selected or len(set(selected)) != len(selected) or len(selected) > 16:
        fail("Distinct explicit source worksheets required")
    if type(max_rows) is not int or not 1 <= max_rows <= 50000:
        fail("Explicit bounded workbook row limit required")
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            entries = archive.infolist()
            names = [e.filename for e in entries]
            if (
                len(names) > 512
                or len(set(names)) != len(names)
                or sum(e.file_size for e in entries) > 128_000_000
            ):
                fail("Workbook expansion exceeds bounds")
            roots = {}
            for entry in entries:
                name = entry.filename
                if (
                    entry.flag_bits & 1
                    or name.startswith("/")
                    or ".." in name.split("/")
                    or "\\" in name
                ):
                    fail("Unsupported workbook member")
                data = archive.read(name)  # Verify every CRC, including unselected sheets.
                if name.endswith((".xml", ".rels")):
                    if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
                        fail("XML entities and declarations unsupported")
                    roots[name] = ET.fromstring(data)
            workbook = roots["xl/workbook.xml"]
            properties = workbook.find(f"{{{NS}}}workbookPr")
            if properties is not None and properties.get("date1904", "0") not in ("0", "false"):
                fail("1904 workbook date system unsupported")
            declared = workbook.findall(f"{{{NS}}}sheets/{{{NS}}}sheet")
            mapping = {s.get("name"): s for s in declared}
            if (
                len(mapping) != len(declared)
                or not set(selected) <= set(mapping)
                or len(declared) > 256
            ):
                fail("Missing, duplicate or excessive source worksheet names")
            rels = {r.get("Id"): r for r in roots["xl/_rels/workbook.xml.rels"]}
            strings = [
                "".join(s.itertext()) for s in roots.get("xl/sharedStrings.xml", ET.Element("sst"))
            ]
            styles = roots.get("xl/styles.xml", ET.Element("styleSheet"))
            definitions = {"0": "General", "9": "0%", "10": "0.00%"}
            definitions.update(
                {
                    n.get("numFmtId"): n.get("formatCode", "")
                    for n in styles.findall(f"{{{NS}}}numFmts/{{{NS}}}numFmt")
                }
            )
            formats = {
                str(i): definitions.get(x.get("numFmtId", "0"), "builtin:" + x.get("numFmtId", "0"))
                for i, x in enumerate(styles.findall(f"{{{NS}}}cellXfs/{{{NS}}}xf"))
            }
            result = {}
            count = 0
            for name in selected:
                reference = rels[mapping[name].get(f"{{{REL}}}id")]
                if (
                    reference.get("TargetMode") == "External"
                    or reference.get("Type") != REL + "/worksheet"
                ):
                    fail("External or non-worksheet source relationship")
                target = reference.get("Target", "")
                target = posixpath.normpath(
                    target.lstrip("/") if target.startswith("/") else "xl/" + target
                )
                if not target.startswith("xl/worksheets/"):
                    fail("Unexpected source worksheet path")
                cells, lastrow, lastcol = {}, 0, 0
                for row in roots[target].findall(f"{{{NS}}}sheetData/{{{NS}}}row"):
                    for element in row:
                        address = element.get("r", "")
                        match = re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]{0,4})", address)
                        if element.tag != f"{{{NS}}}c" or not match:
                            fail("Malformed source cell address")
                        column = 0
                        for letter in match[1]:
                            column = column * 26 + ord(letter) - 64
                        rownum = int(match[2])
                        if (
                            row.get("r") != str(rownum)
                            or rownum > max_rows
                            or column > 512
                            or (rownum, column) in cells
                        ):
                            fail("Duplicate or out-of-bound source cell")
                        if element.find(f"{{{NS}}}f") is not None:
                            fail("Selected source sheet contains formula caches")
                        kind = element.get("t", "n")
                        raw = element.findtext(f"{{{NS}}}v", "")
                        if kind == "s":
                            if raw == "":
                                kind = "blank"
                            elif not raw.isdigit() or int(raw) >= len(strings):
                                fail("Invalid shared string index")
                            else:
                                raw = strings[int(raw)]
                        elif kind == "inlineStr":
                            raw = "".join(element.find(f"{{{NS}}}is").itertext())
                        elif kind not in ("n", "e", "b", "d"):
                            fail("Unsupported source cell type")
                        cells[rownum, column] = Cell(kind, raw, element.get("s", ""))
                        lastrow, lastcol = max(lastrow, rownum), max(lastcol, column)
                        count += 1
                        if count > 2_000_000:
                            fail("Selected workbook cell cap exceeded")
                result[name] = Sheet(cells, lastrow, lastcol, formats)
            return result
    except LakeError:
        raise
    except (zipfile.BadZipFile, ET.ParseError, KeyError, ValueError, TypeError, AttributeError):
        fail("Malformed or unsupported source workbook")


def numeric(cell):
    if cell.raw == "" or cell.kind == "e" and cell.raw == "#N/A":
        return None, False
    if cell.kind != "n":
        fail("Expected a numeric source cell")
    try:
        value = Decimal(cell.raw)
        if not value.is_finite() or abs(value) >= Decimal("1e18"):
            raise ValueError
        rounded = value.quantize(Decimal("0.0000000001"))
    except (InvalidOperation, ValueError):
        fail("Invalid or excessive source number")
    return rounded, rounded != value
