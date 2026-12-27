"""A prebuilt copy of the SEC datasets, so a new lake skips SEC's 3 GB first fill.

:func:`export` writes ``issuers``, ``filings``, ``financial_facts``,
``fundamentals`` and ``cover_pages`` of a lake as Parquet, one file per
partition, plus ``manifest.json``. The manifest names each file with its
SHA-256 and row count, the last day whose filings are all in, and the cover
page packages read. All of it is SEC's public data or derived from it alone:
``shares_outstanding`` ties counts to securities, so it is left out and a lake
derives it from its own identity.

:func:`import_copy` writes such a copy, from a folder or a URL, into a lake that has
no SEC data yet, and records what it covers, so the next ``useq sync``
goes on a day at a time from where the copy ends. A copy more than
``steps.sec.CATCH_UP`` old is refused: the update would read the bulk files
anyway.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

import polars as pl
from equitylake_core.catalog import quote_identifier, quote_literal
from equitylake_core.lake import Commit, Lake
from equitylake_core.lock import lake_lock

from usequity import config
from usequity.market import REGISTRY
from usequity.query import sql
from usequity.steps import cover
from usequity.steps import sec as sec_lake
from usequity.versions import installed

FORMAT = 1
MANIFEST = "manifest.json"
#: The datasets in a copy, in the order they are written.
DATASETS = ("issuers", "filings", "financial_facts", "fundamentals", "cover_pages")
TERMS = (
    "Data from SEC EDGAR (public), parsed by usequity; fundamentals are derived "
    "from the XBRL facts. No vendor data."
)


class SnapshotError(ValueError):
    """A copy that cannot be made or loaded, with what to do about it."""


@dataclass(frozen=True)
class Loaded:
    indexed: date
    rows: dict[str, int]
    commits: list[Commit]


def export(
    lake: Lake, target: Path, *, progress: Callable[[str], None] = lambda _line: None
) -> dict:
    """Write the SEC datasets of *lake* into the empty folder *target*; the manifest."""
    if target.exists() and any(target.iterdir()):
        raise SnapshotError(f"{target} is not empty")
    if config.sec_scope(lake.root) != "all":
        raise SnapshotError('a copy is made from a lake whose [sec] scope is "all"')
    target.mkdir(parents=True, exist_ok=True)
    # No update may write between reading what is covered and copying the rows.
    with lake_lock(lake.root):
        indexed = sec_lake.last_indexed(lake, include_facts=True)
        if indexed is None:
            raise SnapshotError("the lake's SEC datasets are not filled: run `useq sync`")
        packages = sorted(cover.done(lake))
        datasets: dict[str, dict] = {}
        with sql.views(lake) as found:
            for name in DATASETS:
                datasets[name] = _export_dataset(found, lake, name, target, progress)
            snapshot = found.snapshot
    manifest = {
        "format": FORMAT,
        "usequity": installed("usequity"),
        "built": datetime.now(UTC).isoformat(timespec="seconds"),
        "snapshot": snapshot,
        "indexed_through": indexed.isoformat(),
        "cover_packages": packages,
        "terms": TERMS,
        "datasets": datasets,
    }
    (target / MANIFEST).write_text(json.dumps(manifest, indent=1) + "\n")
    (target / "README.md").write_text(_card(lake, manifest))
    return manifest


def _card(lake: Lake, manifest: dict) -> str:
    """A dataset card for a Hugging Face dataset repository: one viewer config per table."""
    configs = "".join(
        f'- config_name: {name}\n  data_files: "{name}/*.parquet"\n' for name in DATASETS
    )
    tables = "".join(
        f"| `{name}` | {manifest['datasets'][name]['rows']:,} | "
        f"{lake.registry[name].description.split('. ')[0].rstrip('.')}. |\n"
        for name in DATASETS
    )
    return (
        f"---\nlicense: cc-by-4.0\npretty_name: USEquity SEC datasets\nconfigs:\n{configs}---\n\n"
        "# USEquity SEC datasets\n\n"
        f"Every SEC registrant's filings and XBRL facts, with filings through "
        f"{manifest['indexed_through']}, built by usequity {manifest['usequity']}. "
        "A new USEquity lake loads it with `useq sec import <url of this folder>` instead "
        "of reading SEC's 3 GB bulk files, then keeps it current a day at a time.\n\n"
        "| Table | Rows | What it holds |\n|---|---:|---|\n"
        f"{tables}\n{TERMS} `manifest.json` lists every file with its SHA-256.\n"
    )


def _export_dataset(found: sql.Views, lake: Lake, name: str, target: Path, progress) -> dict:
    spec = lake.registry[name]
    view = quote_identifier(name)
    order = ", ".join(quote_identifier(column) for column in spec.key)
    folder = target / name
    folder.mkdir()
    if "source" in spec.columns and found.value(
        f"SELECT EXISTS(SELECT 1 FROM {view} WHERE source IS DISTINCT FROM 'sec')"
    ):
        raise SnapshotError(f"{name}: refusing to export rows from another source")
    if spec.partition == "none" or spec.time is None:
        parts = [("all", "TRUE")]
    else:
        time = quote_identifier(spec.time)
        years = found.frame(f"SELECT DISTINCT year({time}) AS y FROM {view} ORDER BY 1")["y"]
        if years.null_count():
            raise SnapshotError(f"{name} has rows without {spec.time}")
        parts = [(str(year), f"year({time}) = {int(year)}") for year in years]
    files = []
    for label, where in parts:
        path = folder / f"{label}.parquet"
        found.con.execute(
            f"COPY (SELECT * FROM {view} WHERE {where} ORDER BY {order}) "
            f"TO {quote_literal(str(path))} (FORMAT parquet, COMPRESSION zstd)"
        )
        rows = pl.scan_parquet(path).select(pl.len()).collect().item()
        files.append(
            {
                "path": f"{name}/{path.name}",
                "rows": rows,
                "bytes": path.stat().st_size,
                "sha256": _sha256(path),
            }
        )
        progress(f"{name} {label}: {rows:,} rows")
    return {"rows": sum(item["rows"] for item in files), "files": files}


def _manifest(source: str, today: date | None) -> tuple[dict, date]:
    """Validate the entire inventory before opening a destination for writes."""
    today = today or datetime.now(UTC).date()
    try:
        manifest = json.loads(_read(source, MANIFEST))
        if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
            raise SnapshotError(f"unsupported SEC copy format, expected {FORMAT}")
        indexed = date.fromisoformat(manifest["indexed_through"])
        if indexed > today:
            raise SnapshotError(f"the copy ends {indexed}, in the future")
        if today - indexed > sec_lake.CATCH_UP:
            raise SnapshotError(
                f"the copy ends {indexed}, more than {sec_lake.CATCH_UP.days} days ago; "
                "`useq sync` would fill from SEC's bulk files anyway"
            )
        datasets = manifest["datasets"]
        if not isinstance(datasets, dict) or set(datasets) != set(DATASETS):
            raise SnapshotError("a copy must contain exactly the five SEC datasets")
        packages = manifest["cover_packages"]
        if not isinstance(packages, list) or not all(isinstance(p, str) and p for p in packages):
            raise SnapshotError("invalid cover_packages in the SEC manifest")
        for name, entry in datasets.items():
            seen = set()
            total = 0
            if not isinstance(entry["files"], list):
                raise SnapshotError(f"{name}: expected a list of files")
            for item in entry["files"]:
                path = item["path"]
                if not re.fullmatch(rf"{name}/(?:all|[0-9]{{4}})\.parquet", path) or path in seen:
                    raise SnapshotError(f"{name}: invalid or duplicate partition path")
                seen.add(path)
                if (
                    type(item["rows"]) is not int
                    or item["rows"] < 0
                    or type(item["bytes"]) is not int
                    or item["bytes"] <= 0
                    or not re.fullmatch("[a-f0-9]{64}", item["sha256"])
                ):
                    raise SnapshotError(f"{path}: invalid file metadata")
                total += item["rows"]
            if type(entry["rows"]) is not int or total != entry["rows"]:
                raise SnapshotError(f"{name}: partition counts disagree with the table total")
        return manifest, indexed
    except SnapshotError:
        raise
    except (KeyError, ValueError, TypeError) as exc:
        raise SnapshotError("invalid SEC copy manifest") from exc


def verify_copy(source: str, *, today: date | None = None) -> dict:
    """Check all five tables one file at a time without making or changing a lake."""
    manifest, _ = _manifest(source, today)
    with TemporaryDirectory(prefix="sec-verify-") as temp:
        for entry in manifest["datasets"].values():
            for item in entry["files"]:
                path = _fetch(source, item, Path(temp))
                path.unlink()
    return manifest


def import_copy(
    lake: Lake,
    source: str,
    *,
    today: date | None = None,
    progress: Callable[[str], None] = lambda _line: None,
) -> Loaded:
    """Write the copy at *source* (a folder, or the URL of one) into *lake*."""
    manifest, indexed = _manifest(source, today)
    if config.sec_scope(lake.root) != "all":
        raise SnapshotError(
            'a copy holds every issuer: load it into a lake whose [sec] scope is "all"'
        )
    commits: list[Commit] = []
    rows: dict[str, int] = {}
    parent = lake.root / "staging"
    parent.mkdir(exist_ok=True)
    with lake_lock(lake.root), TemporaryDirectory(prefix="sec-copy-", dir=parent) as temp:
        _check_unfilled(lake)
        with lake.write("sec-copy-start") as write:
            write.partial("filings", [sec_lake.BULK_FILL])
            _append(commits, write.commit(message="sec copy: loading"))
        for name in DATASETS:
            entry = manifest["datasets"][name]
            for item in entry["files"]:
                path = _fetch(source, item, Path(temp))
                frame = pl.read_parquet(path)
                path.unlink()
                put = sec_lake.write_rows(
                    lake, f"sec-copy-{name}", {name: frame}, f"{name} (sec copy)"
                )
                _append(commits, put)
                progress(f"{item['path']}: {frame.height:,} rows")
            stored = _rows(lake, name)
            if stored != entry["rows"]:
                raise SnapshotError(
                    f"{name}: {stored:,} rows stored, the copy has {entry['rows']:,}"
                )
            rows[name] = stored
        with lake.write("sec-copy-indexed") as write:
            sec_lake.mark_indexed(write, indexed, True)
            write.complete("filings", [sec_lake.BULK_FILL])
            if manifest["cover_packages"]:
                write.complete("cover_pages", manifest["cover_packages"])
            _append(commits, write.commit(message=f"sec copy: filings through {indexed}"))
    return Loaded(indexed, rows, commits)


def _check_unfilled(lake: Lake) -> None:
    """Refuse a lake that holds SEC data, unless an earlier load of a copy stopped part way."""
    if sec_lake.last_indexed(lake, include_facts=True) is not None:
        raise SnapshotError("the lake already holds SEC data: `useq sync` keeps it current")
    filled = [name for name in DATASETS if _rows(lake, name)]
    if filled and not _stopped_part_way(lake):
        raise SnapshotError(f"the lake already holds {', '.join(filled)}")


def _rows(lake: Lake, name: str) -> int:
    """The rows *name* stores, as stored (``Lake.load`` reads some datasets collapsed)."""
    with sql.views(lake) as found:
        return found.value(f"SELECT count(*) FROM {quote_identifier(name)}")


def _stopped_part_way(lake: Lake) -> bool:
    from equitylake_core.coverage import attempted

    with lake.catalog() as catalog:
        attempts = attempted(catalog, "filings")
    return bool(
        attempts.filter(
            (pl.col("period") == sec_lake.BULK_FILL) & (pl.col("outcome") == "partial")
        ).height
    )


def _append(commits: list[Commit], commit: Commit | None) -> None:
    if commit is not None:
        commits.append(commit)


def _is_url(source: str) -> bool:
    return source.startswith(("https://", "http://"))


def _read(source: str, name: str) -> bytes:
    if _is_url(source):
        with urllib.request.urlopen(_request(source, name), timeout=60) as reply:
            return reply.read()
    path = Path(source) / name
    if not path.exists():
        raise SnapshotError(f"{source} is not a copy: it has no {name}")
    return path.read_bytes()


def _fetch(source: str, item: dict, folder: Path) -> Path:
    """The file *item* names, checked against its SHA-256."""
    target = folder / item["path"].replace("/", "-")
    if _is_url(source):
        partial = target.with_suffix(".part")
        with urllib.request.urlopen(_request(source, item["path"]), timeout=600) as reply:
            with open(partial, "wb") as out:
                shutil.copyfileobj(reply, out, length=1 << 20)
        partial.replace(target)
    else:
        shutil.copyfile(Path(source) / item["path"], target)
    if _sha256(target) != item["sha256"]:
        raise SnapshotError(f"{item['path']} does not match its SHA-256 in the manifest")
    name = item["path"].split("/")[0]
    if target.stat().st_size != item["bytes"]:
        raise SnapshotError(f"{item['path']}: file size differs from manifest")
    try:
        scan = pl.scan_parquet(target)
        columns = list(REGISTRY[name].columns)
        if scan.collect_schema().names() != columns:
            raise SnapshotError(f"{item['path']}: unexpected columns")
        if scan.select(pl.len()).collect().item() != item["rows"]:
            raise SnapshotError(f"{item['path']}: row count differs from manifest")
        if (
            "source" in columns
            and scan.filter(pl.col("source").ne_missing("sec")).limit(1).collect().height
        ):
            raise SnapshotError(f"{item['path']}: expected SEC rows only")
    except pl.exceptions.PolarsError as exc:
        raise SnapshotError(f"{item['path']}: invalid Parquet file") from exc
    return target


def _request(source: str, name: str) -> urllib.request.Request:
    url = source.rstrip("/") + "/" + name
    return urllib.request.Request(url, headers={"User-Agent": f"usequity/{version('usequity')}"})


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()
