"""Offline release-gate checks for USEquity and its workspace plugins.

Verifies version alignment, PyPI metadata, distribution boundaries, isolated
wheel imports, and writes SHA256SUMS.txt without touching any remote service.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import tarfile
import tomllib
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = (
    ("usequity", ROOT / "pyproject.toml"),
    ("usequity-yahoo", ROOT / "plugins/yahoo/pyproject.toml"),
    ("openbb-usequity", ROOT / "plugins/openbb/pyproject.toml"),
)

FORBIDDEN_PARTS = {
    "private",
    "sample-lake",
    "__pycache__",
    ".ds_store",
    "credentials.toml",
    "sources.local.toml",
    ".env",
}
FORBIDDEN_SUFFIXES = (".sqlite", ".sqlite-wal", ".sqlite-shm", ".db")
HOME_PATH_RE = re.compile(r"(?:/Users/[A-Za-z0-9._-]+/|/home/[A-Za-z0-9._-]+/|C:\\Users\\)")
TEXT_SCAN_SUFFIXES = (".py", ".toml", ".json", ".md", ".yml", ".yaml", ".sh", ".txt")


def _load_toml(path: Path) -> dict:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def check_metadata(root: Path = ROOT, expect_tag: str | None = None) -> dict[str, str]:
    """Validate version consistency and PyPI metadata across all workspace packages."""
    errors: list[str] = []
    versions: dict[str, str] = {}

    root_doc = _load_toml(root / "pyproject.toml")
    main_version = root_doc["project"]["version"]
    versions["usequity"] = main_version

    if expect_tag:
        tag_version = expect_tag.removeprefix("v")
        if tag_version != main_version:
            errors.append(
                f"tag {expect_tag!r} does not match pyproject.toml version {main_version!r}"
            )

    contract_path = root / f"contracts/v{main_version}.json"
    if not contract_path.is_file():
        errors.append(f"missing contract file {contract_path.relative_to(root)}")
    else:
        contract = json.loads(contract_path.read_text(encoding="utf-8"))
        if contract.get("package_version") != main_version:
            errors.append(
                f"{contract_path.name} package_version {contract.get('package_version')!r} "
                f"!= {main_version!r}"
            )

    core_pin = next(
        (dep for dep in root_doc["project"]["dependencies"] if dep.startswith("equitylake-core")),
        None,
    )
    if not core_pin or "==" not in core_pin:
        errors.append("root pyproject.toml must pin equitylake-core==<version>")
    core_version = core_pin.split("==", 1)[1] if core_pin and "==" in core_pin else ""

    for name, rel in (
        ("usequity", "pyproject.toml"),
        ("usequity-yahoo", "plugins/yahoo/pyproject.toml"),
        ("openbb-usequity", "plugins/openbb/pyproject.toml"),
    ):
        doc = _load_toml(root / rel)
        project = doc["project"]
        versions[name] = project["version"]
        if project.get("name") != name:
            errors.append(f"{rel}: expected project.name {name!r}, got {project.get('name')!r}")
        for required in ("description", "license", "readme", "classifiers"):
            if not project.get(required):
                errors.append(f"{rel}: missing project.{required}")
        urls = project.get("urls") or {}
        if not urls.get("Repository"):
            errors.append(f"{rel}: missing project.urls.Repository")

        uv_sources = (doc.get("tool") or {}).get("uv", {}).get("sources") or {}
        for dep_name, source_spec in uv_sources.items():
            if isinstance(source_spec, dict) and "path" in source_spec:
                errors.append(f"{rel}: local path source for {dep_name!r} is not releasable")

        if name != "usequity":
            expected_dep = f"usequity=={main_version}"
            if expected_dep not in project.get("dependencies", []):
                errors.append(f"{rel}: dependencies must pin {expected_dep!r}")
            for dep in project.get("dependencies", []):
                if dep.startswith("equitylake-core") and dep != f"equitylake-core=={core_version}":
                    errors.append(
                        f"{rel}: {dep!r} does not match root equitylake-core=={core_version}"
                    )

    if errors:
        raise ValueError("release metadata check failed:\n  " + "\n  ".join(errors))
    return versions


def release_notes(root: Path, version: str) -> str:
    """The changelog's section for *version*, which a release publishes as its notes."""
    text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    found = re.search(rf"^## {re.escape(version)}\b[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    if not found or not found[1].strip():
        raise ValueError(f"CHANGELOG.md has no section for {version}")
    return found[1].strip() + "\n"


def _archive_members(archive: Path) -> list[tuple[str, bytes | None]]:
    """Return (member_path, content_bytes_if_text_else_None) for a wheel or sdist."""
    members: list[tuple[str, bytes | None]] = []
    if archive.suffix == ".whl":
        with zipfile.ZipFile(archive) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                data = zf.read(info) if info.filename.endswith(TEXT_SCAN_SUFFIXES) else None
                members.append((info.filename, data))
    elif archive.name.endswith(".tar.gz"):
        with tarfile.open(archive, "r:gz") as tf:
            for info in tf.getmembers():
                if not info.isfile():
                    continue
                handle = tf.extractfile(info) if info.name.endswith(TEXT_SCAN_SUFFIXES) else None
                data = handle.read() if handle is not None else None
                members.append((info.name, data))
    else:
        raise ValueError(f"unsupported archive format: {archive.name}")
    return members


def inspect_archives(dist_dir: Path, versions: dict[str, str]) -> list[Path]:
    """Check every built sdist and wheel for required files and boundary leaks."""
    expected_names = set()
    for pkg, ver in versions.items():
        norm = pkg.replace("-", "_")
        expected_names.add(f"{norm}-{ver}.tar.gz")
        expected_names.add(f"{norm}-{ver}-py3-none-any.whl")

    archives = sorted(
        p
        for p in dist_dir.iterdir()
        if p.is_file() and p.name not in {"SHA256SUMS.txt", ".gitignore"}
    )
    actual_names = {p.name for p in archives}
    if actual_names != expected_names:
        missing = sorted(expected_names - actual_names)
        extra = sorted(actual_names - expected_names)
        raise ValueError(f"unexpected dist files (missing={missing}, extra={extra})")

    errors: list[str] = []
    main_ver = versions["usequity"]
    for archive in archives:
        members = _archive_members(archive)
        names = [member for member, _ in members]
        for member, data in members:
            parts = {part.casefold() for part in Path(member).parts}
            bad_parts = parts & FORBIDDEN_PARTS
            if bad_parts:
                errors.append(
                    f"{archive.name}: forbidden path component {sorted(bad_parts)} in {member}"
                )
            if member.endswith(FORBIDDEN_SUFFIXES):
                errors.append(f"{archive.name}: forbidden database file {member}")
            if data is not None and "tests/fixtures/" not in member:
                text = data.decode("utf-8", errors="ignore")
                if HOME_PATH_RE.search(text):
                    errors.append(f"{archive.name}: local user home path in {member}")

        if archive.name == f"usequity-{main_ver}-py3-none-any.whl":
            required = (
                f"usequity/_contracts/v{main_ver}.json",
                "usequity/console_assets/ops.js",
                "usequity/console_assets/ops.css",
                "usequity/console_assets/guides.json",
            )
            for req in required:
                if req not in names:
                    errors.append(f"{archive.name}: missing required package resource {req}")
            if not any(name.endswith("/licenses/LICENSE") for name in names):
                errors.append(f"{archive.name}: missing LICENSE in dist-info")

    if errors:
        raise ValueError("archive inspection failed:\n  " + "\n  ".join(errors))
    return archives


def verify_isolated_wheels(dist_dir: Path) -> None:
    """Install the built wheels into an isolated target and verify imports outside the repo."""
    wheels = sorted(dist_dir.glob("*.whl"))
    with TemporaryDirectory(prefix="usequity-release-check-") as temp:
        target = Path(temp) / "site"
        subprocess.run(
            [
                "uv",
                "pip",
                "install",
                "--offline",
                "--no-deps",
                "--target",
                str(target),
                *[str(wheel) for wheel in wheels],
            ],
            cwd=ROOT,
            check=True,
        )
        script = """
import os
import sys
from importlib.metadata import distributions
from pathlib import Path

site = Path(sys.argv[1]).resolve()
os.chdir(site.parent)
sys.path.insert(0, str(site))

import usequity
import usequity_yahoo
from usequity import console, contracts

dist, = distributions(path=[str(site)], name="usequity")
scripts = {entry.name: entry for entry in dist.entry_points if entry.group == "console_scripts"}
assert scripts["useq"].load() is scripts["usequity"].load()
assert contracts.path_for().resolve().is_relative_to(site)
assert contracts.committed() == contracts.build()
assert console.ASSETS.resolve().is_relative_to(site)
assert all((console.ASSETS / name).is_file() for name in ("ops.js", "ops.css", "guides.json"))
assert usequity_yahoo.PLUGIN.vendor.name == "yahoo"

openbb_dist, = distributions(path=[str(site)], name="openbb-usequity")
groups = {entry.group for entry in openbb_dist.entry_points}
assert {"openbb_provider_extension", "openbb_core_extension"} <= groups
"""
        subprocess.run(
            ["uv", "run", "--no-sync", "python", "-I", "-c", script, str(target)],
            cwd=ROOT,
            check=True,
        )


def write_checksums(dist_dir: Path, archives: list[Path]) -> Path:
    """Write deterministic SHA256SUMS.txt for the verified archives."""
    lines = []
    for archive in sorted(archives, key=lambda p: p.name):
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        lines.append(f"{digest}  {archive.name}")
    checksum_file = dist_dir / "SHA256SUMS.txt"
    checksum_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return checksum_file


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Directory to write built distributions and SHA256SUMS.txt (default: temp dir).",
    )
    parser.add_argument(
        "--expect-tag",
        default=None,
        help="Optional Git release tag (e.g. v0.2.0) that must match pyproject.toml.",
    )
    args = parser.parse_args(argv)

    versions = check_metadata(ROOT, expect_tag=args.expect_tag)

    def _run(dist_dir: Path) -> None:
        if dist_dir.exists():
            shutil.rmtree(dist_dir)
        dist_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["uv", "build", "--offline", "--all-packages", "--out-dir", str(dist_dir)],
            cwd=ROOT,
            check=True,
        )
        archives = inspect_archives(dist_dir, versions)
        verify_isolated_wheels(dist_dir)
        checksums = write_checksums(dist_dir, archives)
        if args.expect_tag:
            notes = release_notes(ROOT, versions["usequity"])
            (dist_dir / "NOTES.md").write_text(notes, encoding="utf-8")
        print(checksums.read_text(encoding="utf-8"), end="")

    if args.out_dir is None:
        with TemporaryDirectory(prefix="usequity-dist-") as temp:
            _run(Path(temp))
    else:
        _run(args.out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
