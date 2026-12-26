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
FORBIDDEN_SUFFIXES = (".sqlite", ".sqlite-wal", ".sqlite-shm", ".db", ".parquet", ".duckdb")
HOME_PATH_RE = re.compile(r"(?:/Users/[A-Za-z0-9._-]+/|/home/[A-Za-z0-9._-]+/|C:\\Users\\)")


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

    core_spec = next(
        (dep for dep in root_doc["project"]["dependencies"] if dep.startswith("equitylake-core")),
        None,
    )
    core_range = ""
    if not core_spec:
        errors.append("root pyproject.toml must declare an equitylake-core dependency")
    else:
        stripped = re.sub(r"^equitylake-core(\[[^\]]+\])?", "", core_spec).strip()
        has_exact = "==" in stripped
        has_bounded_range = ">=" in stripped and "<" in stripped
        if not (has_exact or has_bounded_range):
            errors.append(
                "root pyproject.toml must constrain equitylake-core with ==<ver> or >=<floor>,<<next>"
            )
        else:
            core_range = stripped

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
                if dep.startswith("equitylake-core") and dep != f"equitylake-core{core_range}":
                    errors.append(f"{rel}: {dep!r} does not match root equitylake-core{core_range}")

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


def _inputs(project: Path, target: str, tracked: set[Path] | None) -> set[Path]:
    """Only Python source can use patterns. List every data file in the package configuration."""
    build = _load_toml(project)["tool"]["hatch"]["build"]
    paths = set()
    for entry in build["targets"][target]["include"]:
        pattern = entry.removeprefix("/")
        if ".." in Path(pattern).parts or Path(pattern).is_absolute():
            raise ValueError(f"invalid package path: {entry}")
        if any(c in pattern for c in "*?["):
            if not pattern.endswith(".py"):
                raise ValueError(f"list each package resource explicitly: {entry}")
            paths.update(p for p in project.parent.glob(pattern) if tracked is None or p in tracked)
        else:
            paths.add(project.parent / pattern)
    if target == "sdist":
        paths.update(project.parent / name for name in ("pyproject.toml", "README.md", "LICENSE"))
    for path in paths:
        if (
            not path.is_file()
            or path.resolve() != path
            or (tracked is not None and path not in tracked)
        ):
            raise ValueError(f"missing, linked or untracked package input: {path.name}")
    return paths


def archive_plan(versions: dict[str, str]) -> dict[str, dict[str, Path | None]]:
    """Map each expected archive member to its source, or None for generated metadata."""
    tracked = None
    if (ROOT / ".git").exists():
        files = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
        tracked = {ROOT / n.decode() for n in files.split(b"\0") if n}

    plan = {}
    for package, project in PACKAGES:
        base = f"{package.replace('-', '_')}-{versions[package]}"
        # Hatchling also includes the workspace ignore file in each plugin sdist.
        source = {f"{base}/PKG-INFO": None, f"{base}/.gitignore": ROOT / ".gitignore"}
        for path in _inputs(project, "sdist", tracked):
            source[f"{base}/{path.relative_to(project.parent).as_posix()}"] = path
        plan[f"{base}.tar.gz"] = source

        info = f"{base}.dist-info"
        wheel = {
            f"{info}/{name}": None for name in ("METADATA", "WHEEL", "entry_points.txt", "RECORD")
        }
        wheel[f"{info}/licenses/LICENSE"] = project.parent / "LICENSE"
        for path in _inputs(project, "wheel", tracked):
            name = path.relative_to(project.parent).as_posix()
            if name.startswith("contracts/"):
                name = "usequity/_contracts/" + name.removeprefix("contracts/")
            else:
                name = name.removeprefix("src/")
            wheel[name] = path
        plan[f"{base}-py3-none-any.whl"] = wheel
    return plan


def _archive_members(archive: Path) -> list[tuple[str, bytes]]:
    if archive.suffix == ".whl":
        with zipfile.ZipFile(archive) as zf:
            return [(info.filename, zf.read(info)) for info in zf.infolist() if not info.is_dir()]
    members = []
    with tarfile.open(archive, "r:gz") as tf:
        for info in tf:
            if info.isdir():
                continue
            if not info.isfile():
                raise ValueError(f"unexpected archive entry: {info.name}")
            members.append((info.name, tf.extractfile(info).read()))
    return members


def inspect_archives(dist_dir: Path, versions: dict[str, str]) -> list[Path]:
    """Require the planned file set and compare packaged bytes with the input files."""
    plan = archive_plan(versions)
    archives = sorted(
        p
        for p in dist_dir.iterdir()
        if p.is_file() and p.name not in {"SHA256SUMS.txt", ".gitignore"}
    )
    actual = {p.name for p in archives}
    if actual != set(plan):
        raise ValueError(f"unexpected dist files: {sorted(actual ^ set(plan))}")

    errors = []
    for archive in archives:
        expected = plan[archive.name]
        seen = set()
        for member, data in _archive_members(archive):
            if member in seen:
                errors.append(f"{archive.name}: duplicate member {member}")
            seen.add(member)
            parts = {part.casefold() for part in Path(member).parts}
            if bad_parts := parts & FORBIDDEN_PARTS:
                errors.append(
                    f"{archive.name}: forbidden path component {sorted(bad_parts)} in {member}"
                )
            if member.casefold().endswith(FORBIDDEN_SUFFIXES):
                errors.append(f"{archive.name}: forbidden database file {member}")
            if member not in expected:
                errors.append(f"{archive.name}: unexpected member {member}")
            elif (source := expected[member]) is not None and source.read_bytes() != data:
                errors.append(f"{archive.name}: contents differ from source for {member}")
            if HOME_PATH_RE.search(data.decode("utf-8", errors="ignore")):
                errors.append(f"{archive.name}: local user home path in {member}")
        if missing := expected.keys() - seen:
            errors.append(f"{archive.name}: missing files {sorted(missing)}")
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
        help="Empty directory for verified distributions and checksums (default: temp dir).",
    )
    parser.add_argument(
        "--expect-tag",
        default=None,
        help="Optional Git release tag (e.g. v1.0.0) that must match pyproject.toml.",
    )
    args = parser.parse_args(argv)

    versions = check_metadata(ROOT, expect_tag=args.expect_tag)

    # Build in a fresh directory, so untracked source and local exports cannot reach a builder.
    with TemporaryDirectory(prefix="usequity-release-") as temp:
        workspace, dist_dir = Path(temp) / "workspace", Path(temp) / "dist"
        source = archive_plan(versions)[f"usequity-{versions['usequity']}.tar.gz"]
        for path in source.values():
            if path is not None:
                dest = workspace / path.relative_to(ROOT)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, dest)
        subprocess.run(
            ["uv", "build", "--offline", "--all-packages", "--out-dir", str(dist_dir)],
            cwd=workspace,
            check=True,
        )
        archives = inspect_archives(dist_dir, versions)
        verify_isolated_wheels(dist_dir)
        checksums = write_checksums(dist_dir, archives)
        if args.expect_tag:
            notes = release_notes(ROOT, versions["usequity"])
            (dist_dir / "NOTES.md").write_text(notes, encoding="utf-8")
        if args.out_dir is not None:
            args.out_dir.mkdir(parents=True, exist_ok=True)
            if any(p.name != ".gitignore" for p in args.out_dir.iterdir()):
                raise ValueError("choose an empty output directory for the verified release")
            for path in dist_dir.iterdir():
                if path.name != ".gitignore":
                    shutil.copy2(path, args.out_dir / path.name)
        print(checksums.read_text(encoding="utf-8"), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
