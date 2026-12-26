"""Opt-in retrieval of public case exhibits. Never part of the daily price sync."""

from __future__ import annotations

import hashlib
import re
from html.parser import HTMLParser
from importlib.metadata import version
from urllib.parse import urlsplit

import polars as pl
from equitylake_core.source import Fetcher, Policy, Request, gather

# No user credentials, paid docket searches or arbitrary URLs. A public
# PacerMonitor link embeds a temporary PDF location in the viewer.
_PATHS = {
    "casedocs.omniagentsolutions.com": r"/cmsvol\d+/pub_\d+/[a-fA-F0-9_-]+\.pdf",
    "www.govinfo.gov": r"/content/pkg/FR-\d{4}-\d{2}-\d{2}/pdf/\d{4}-\d{4,6}\.pdf",
    "www.otcmarkets.com": r"/file/company/financial-report/[1-9]\d*/content",
    "infomemo.theocc.com": r"/infomemos",
    "gwgholdingstrust.com": r"/wp-content/uploads/\d{4}/\d{2}/[\w.-]+\.pdf",
    "silvergate.com": r"/wp-content/uploads/\d{4}/\d{2}/[\w.-]+\.pdf",
    "unitcorp.com": r"/wp-content/uploads/\d{4}/\d{2}/[\w.-]+\.pdf",
    "phihelico.com": r"/wp-content/uploads/\d{4}/\d{2}/[\w.-]+\.pdf",
    "s25.q4cdn.com": r"/\d+/files/doc_downloads/irw/irs-form-8937-[\w-]+\.pdf",
    "www.dbs.com.tw": r"/iwov-resources/pdf/foreign-stocks/\d{8}EQ_[A-Z0-9]+\.pdf",
    "www.pacermonitor.com": r"/view/[A-Za-z0-9]+/[\w.-]+\.pdf",
    "www.pwc.com": r"/ca/en/car/[\w-]+/assets/[\w.-]+\.pdf",
    "www.morganstanley.com": r"/content/dam/msdotcom/en/assets/pdfs/[\w.-]+\.pdf",
    "cases.stretto.com": r"/public/[\w-]+/\d+/PLEADINGS/\d+\.pdf",
    "document.epiq11.com": r"/document/getdocumentbycode/?",
}


class _Viewer(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "object" and values.get("type") == "application/pdf":
            self.links.append((values.get("data") or "").split("#")[0])


class _Exhibit:
    def __init__(self, url: str) -> None:
        parts = urlsplit(url)
        path = _PATHS.get(parts.netloc)
        if (
            parts.scheme != "https"
            or not path
            or not re.fullmatch(path, parts.path)
            or parts.fragment
            or ".." in parts.path
        ):
            raise ValueError("Unsupported public exhibit link")
        if parts.netloc == "infomemo.theocc.com":
            if not re.fullmatch(r"number=[1-9]\d{3,5}", parts.query):
                raise ValueError("Invalid OCC memo number")
        elif parts.netloc == "document.epiq11.com":
            if not re.fullmatch(r"docId=\d+&projectCode=\w+(&source=DM)?", parts.query):
                raise ValueError("Invalid Epiq document ID")
        elif parts.netloc == "www.pacermonitor.com" and parts.query:
            if not re.fullmatch(r"mcid=[A-Za-z0-9]+", parts.query):
                raise ValueError("Use the permanent public link")
        elif parts.query:
            raise ValueError("Use the permanent public link")
        key = "exhibits/" + hashlib.sha256(url.encode()).hexdigest()
        self.request = Request(parts.netloc, key, url, archive=False)

    def plan(self, gaps):
        return [self.request]

    def following(self, request, body, earlier):
        if body.startswith(b"%PDF-") and b"%%EOF" in body[-1024:]:
            return None
        if earlier or request.source != "www.pacermonitor.com":
            raise ValueError("Expected complete exhibit PDF")
        viewer = _Viewer()
        viewer.feed(body.decode("utf-8"))
        if len(viewer.links) != 1:
            raise ValueError("Missing or ambiguous public PDF")
        link = viewer.links[0]
        parts = urlsplit(link)
        if (
            parts.scheme != "https"
            or parts.netloc != "assets2.pacermonitor.com"
            or not re.fullmatch(r"/filings/[\w.-]+/[\w.-]+\.pdf", parts.path)
            or ".." in parts.path
            or parts.path.split("/")[-1] != urlsplit(request.url).path.split("/")[-1]
        ):
            raise ValueError("Unexpected exhibit target")
        return Request(request.source, request.key + "/pdf", link, archive=False)

    def parse(self, request, body):
        return pl.DataFrame({"pdf": [body]}) if body.startswith(b"%PDF-") else pl.DataFrame()


def exhibit_fetcher() -> Fetcher:
    """Isolate public attachment requests from vendor keys and the shared archive."""
    release = version("usequity")
    headers = {"User-Agent": f"USEquity/{release} (public corporate action research)"}
    return Fetcher(
        {
            host: Policy(
                host,
                min_interval=1,
                attempts=2,
                headers={
                    **headers,
                    "Accept": "text/html, application/pdf"
                    if host == "www.pacermonitor.com"
                    else "application/pdf",
                },
            )
            for host in _PATHS
        }
    )


def public_pdf(fetcher: Fetcher, url: str) -> bytes:
    """Download a public PDF for human review. Keep the original with its permanent URL."""
    batch = gather(fetcher, _Exhibit(url), pl.DataFrame())
    if batch.failed:
        raise batch.failed[0]
    return batch.rows.item()
