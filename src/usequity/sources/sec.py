"""SEC EDGAR: the line.

Public information that may be copied and passed on; SEC asks to be cited as
the source. It takes no key, but every request must carry a User-Agent naming
the application and a contact address, and no client may send more than ten
requests a second. Issuers, filings and facts each build their own requests.
The two nightly bulk files are read here: they are a gigabyte each and never
go through the fetcher.
"""

from __future__ import annotations

import shutil
import urllib.request
from collections.abc import Iterator
from pathlib import Path

from equitylake_core.source import Policy

from usequity.sources import Info

NAME = "sec"
INFO = Info(
    name=NAME,
    title="SEC EDGAR",
    url="https://www.sec.gov/search-filings/edgar-application-programming-interfaces",
    official=True,
    redistributable=True,
    # Not a secret: SEC wants an application name and a contact address.
    credentials={"user_agent": "SEC_USER_AGENT"},
    # At most ten requests a second, from all of a client's machines together.
    min_interval=0.12,
    limits="10 requests a second; a User-Agent with a contact address",
    headers=lambda values: {"User-Agent": values["user_agent"]},
    # An answer takes about a third of a second, so one at a time reaches three
    # a second; eight in flight let the pace, not the round trip, set the rate.
    concurrency=8,
)

DATA = "https://data.sec.gov"
ARCHIVES = "https://www.sec.gov/Archives/edgar"
BULK_FACTS_URL = f"{ARCHIVES}/daily-index/xbrl/companyfacts.zip"
BULK_SUBMISSIONS_URL = f"{ARCHIVES}/daily-index/bulkdata/submissions.zip"


def cik10(cik: int | str) -> str:
    """The ten-digit, zero-padded form SEC files and the lake keys use."""
    return f"{int(cik):010d}"


def download(policy: Policy, url: str, target: Path) -> int:
    """Stream *url* to *target* under *policy*'s headers; returns the bytes written.

    Bulk files are a gigabyte and more, so they are not read into memory and
    not kept in the raw archive.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix + ".part")
    request = urllib.request.Request(url, headers=dict(policy.headers))
    with urllib.request.urlopen(request, timeout=600) as reply, open(partial, "wb") as out:
        shutil.copyfileobj(reply, out, length=1 << 20)
    partial.replace(target)
    return target.stat().st_size


def bulk_members(path: Path, ciks: set[str], *, pages: bool = False) -> Iterator[tuple[str, bytes]]:
    """``(cik, body)`` for every file of a bulk zip that belongs to one of *ciks*.

    With *pages*, the further files of older filings are included too.
    """
    import zipfile

    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            name = info.filename
            if not name.startswith("CIK") or not name.endswith(".json"):
                continue
            cik = name[3:13]
            if cik not in ciks or (not pages and "-submissions-" in name):
                continue
            yield cik, archive.read(info)
