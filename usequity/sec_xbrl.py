import re
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from .errors import LakeError

FILENAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,180}\.(?:htm|html|xml)")


def fail(message, code="SOURCE_SCHEMA_ERROR"):
    raise LakeError(code, message)


class Index(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.rows, self.row = [], [], None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = {"text": [], "links": []}
        if tag == "a" and self.row is not None:
            self.row["links"].append(dict(attrs).get("href", ""))

    def handle_endtag(self, tag):
        if tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None
        self.parts.append(" ")
        if self.row is not None:
            self.row["text"].append(" ")

    def handle_data(self, data):
        self.parts.append(data)
        if self.row is not None:
            self.row["text"].append(data)


def archive_path(cik, accession, filename):
    return f"/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{filename}"


def _filename(href, prefix):
    parsed = urlsplit(href)
    if parsed.scheme or parsed.netloc or parsed.fragment:
        fail("SEC index links must remain inside the same archive directory")
    if parsed.path in ("/ix", "/ixviewer/doc/action"):
        query = parse_qs(parsed.query, strict_parsing=True)
        if set(query) != {"doc"} or len(query["doc"]) != 1:
            fail("Unsupported SEC inline viewer link")
        parsed = urlsplit(query["doc"][0])
    if parsed.query or parsed.scheme or parsed.netloc or parsed.fragment:
        fail("Unexpected query or host in archive document link")
    name = parsed.path.removeprefix(prefix)
    if not FILENAME.fullmatch(name):
        fail("Archive document link escapes the requested accession")
    return name


def _index(body, *, cik, accession, form):
    """Parse a filing index and verify its identity and New York accepted time."""
    if len(body) > 2_000_000:
        fail("Oversized SEC filing index")
    parser = Index()
    parser.feed(body.decode("utf-8", errors="strict"))
    text = re.sub(r"\s+", " ", " ".join(parser.parts))
    if (
        not re.search(r"SEC Accession No\.\s*" + re.escape(accession) + r"\b", text)
        or not re.search(r"\bCIK\s*:\s*" + re.escape(str(cik).zfill(10)) + r"\b", text)
        or not re.search(r"\bForm\s+" + re.escape(form) + r"\s+-", text)
    ):
        fail("Filing index identity does not match the pinned filing")
    accepted = re.findall(r"\bAccepted\s+(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", text)
    if len(accepted) != 1:
        fail("One explicit SEC accepted timestamp required")
    naive = datetime.fromisoformat(accepted[0])
    local = naive.replace(tzinfo=ZoneInfo("America/New_York"))
    if (
        local.utcoffset() != local.replace(fold=1).utcoffset()
        or local.astimezone(UTC).astimezone(local.tzinfo).replace(tzinfo=None) != naive
    ):
        fail("Ambiguous filing-index timestamp")
    return parser, local.astimezone(UTC)


def select_documents(body, *, cik, accession, primary_document, form):
    parser, accepted_at = _index(body, cik=cik, accession=accession, form=form)
    prefix = archive_path(cik, accession, "")
    primary, instances = [], []
    for row in parser.rows:
        words = re.sub(r"\s+", " ", " ".join(row["text"])).strip()
        # Only inspect the selected primary row and explicitly labelled instances.
        if primary_document not in words and "EXTRACTED XBRL INSTANCE DOCUMENT" not in words:
            continue
        names = [_filename(href, prefix) for href in row["links"]]
        if primary_document in names:
            if len(names) != 1 or not re.search(r"\b" + re.escape(form) + r"\b", words):
                fail("Ambiguous primary document row")
            primary.append(primary_document)
        if "EXTRACTED XBRL INSTANCE DOCUMENT" in words:
            if len(names) != 1 or not names[0].endswith(".xml"):
                fail("Ambiguous extracted instance row")
            instances.append(names[0])
    if primary != [primary_document] or len(instances) != 1:
        fail("Exactly one primary document and extracted instance required")
    return {"instance_document": instances[0], "acceptance_at": accepted_at}


def select_exhibit(body, *, cik, accession, form, exhibit_type="EX-99.1"):
    """Exactly one index row whose document type is the requested exhibit."""
    parser, accepted_at = _index(body, cik=cik, accession=accession, form=form)
    prefix = archive_path(cik, accession, "")
    found = []
    for row in parser.rows:
        cells = re.sub(r"\s+", " ", " ".join(row["text"])).strip()
        if not re.search(r"(?<![\w.-])" + re.escape(exhibit_type) + r"(?![\w.-])", cells):
            continue
        names = [_filename(href, prefix) for href in row["links"]]
        if len(names) != 1 or not names[0].endswith((".htm", ".html")):
            fail("Ambiguous exhibit row")
        found.append(names[0])
    if len(found) != 1:
        fail(f"Exactly one {exhibit_type} document required; found {len(found)}")
    return {"exhibit_document": found[0], "acceptance_at": accepted_at}
