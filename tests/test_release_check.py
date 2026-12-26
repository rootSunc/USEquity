"""Offline tests for release metadata and distribution boundary checks."""

from __future__ import annotations

import runpy
import tarfile
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RELEASE = runpy.run_path(str(ROOT / "scripts/check_release.py"))


def test_release_metadata_matches_workspace_and_contract():
    versions = RELEASE["check_metadata"](ROOT)
    assert set(versions) == {"usequity", "usequity-yahoo", "openbb-usequity"}
    assert RELEASE["check_metadata"](ROOT, expect_tag=f"v{versions['usequity']}") == versions


def test_release_metadata_rejects_mismatched_tag():
    with pytest.raises(ValueError, match="does not match pyproject.toml version"):
        RELEASE["check_metadata"](ROOT, expect_tag="v9.9.9")


def test_release_notes_are_the_versions_own_section(tmp_path):
    (tmp_path / "CHANGELOG.md").write_text("## 0.3.0\n\n- new\n\n## 0.2.0\n\n- old\n")
    assert RELEASE["release_notes"](tmp_path, "0.3.0") == "- new\n"
    assert RELEASE["release_notes"](tmp_path, "0.2.0") == "- old\n"
    with pytest.raises(ValueError, match="no section for 0.4.0"):
        RELEASE["release_notes"](tmp_path, "0.4.0")


def _make_valid_dist(dist: Path, versions: dict[str, str]) -> None:
    main_ver = versions["usequity"]
    for pkg, ver in versions.items():
        norm = pkg.replace("-", "_")
        sdist = dist / f"{norm}-{ver}.tar.gz"
        with tarfile.open(sdist, "w:gz") as tf:
            payload = dist / "_tmp_readme.md"
            payload.write_text("# Clean\n", encoding="utf-8")
            tf.add(payload, arcname=f"{norm}-{ver}/README.md")
            payload.unlink()

        wheel = dist / f"{norm}-{ver}-py3-none-any.whl"
        with zipfile.ZipFile(wheel, "w") as zf:
            zf.writestr(f"{norm}-{ver}.dist-info/licenses/LICENSE", "Apache-2.0\n")
            if pkg == "usequity":
                zf.writestr(f"usequity/_contracts/v{main_ver}.json", "{}")
                zf.writestr("usequity/console_assets/ops.js", "")
                zf.writestr("usequity/console_assets/ops.css", "")
                zf.writestr("usequity/console_assets/guides.json", "{}")


def test_archive_inspector_accepts_clean_distributions(tmp_path):
    versions = RELEASE["check_metadata"](ROOT)
    _make_valid_dist(tmp_path, versions)
    archives = RELEASE["inspect_archives"](tmp_path, versions)
    assert len(archives) == 6
    checksums = RELEASE["write_checksums"](tmp_path, archives)
    lines = checksums.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 6


@pytest.mark.parametrize("directory", ["private", "Private", "PRIVATE"])
def test_archive_inspector_rejects_private_files(tmp_path, directory):
    versions = RELEASE["check_metadata"](ROOT)
    _make_valid_dist(tmp_path, versions)
    main_ver = versions["usequity"]
    wheel = tmp_path / f"usequity-{main_ver}-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "a") as zf:
        zf.writestr(f"usequity/{directory}/secret.txt", "nope")
    with pytest.raises(ValueError, match="forbidden path component.*private"):
        RELEASE["inspect_archives"](tmp_path, versions)


def test_archive_inspector_rejects_home_paths(tmp_path):
    versions = RELEASE["check_metadata"](ROOT)
    _make_valid_dist(tmp_path, versions)
    main_ver = versions["usequity"]
    wheel = tmp_path / f"usequity-{main_ver}-py3-none-any.whl"
    leaked = "/" + "Users" + "/alice/lake"
    with zipfile.ZipFile(wheel, "a") as zf:
        zf.writestr("usequity/leaked.py", f'PATH = "{leaked}"\n')
    with pytest.raises(ValueError, match="local user home path"):
        RELEASE["inspect_archives"](tmp_path, versions)
