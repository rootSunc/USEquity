"""Offline tests for release metadata and distribution boundary checks."""

from __future__ import annotations

import io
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
    (tmp_path / "CHANGELOG.md").write_text("## 1.1.0\n\n- new\n\n## 1.0.0\n\n- old\n")
    assert RELEASE["release_notes"](tmp_path, "1.1.0") == "- new\n"
    assert RELEASE["release_notes"](tmp_path, "1.0.0") == "- old\n"
    with pytest.raises(ValueError, match="no section for 1.2.0"):
        RELEASE["release_notes"](tmp_path, "1.2.0")


def _make_valid_dist(
    dist: Path, versions: dict[str, str], *, extra: dict[str, bytes] | None = None
) -> None:
    for name, members in RELEASE["archive_plan"](versions).items():
        if name.endswith(".whl"):
            with zipfile.ZipFile(dist / name, "w") as zf:
                for member, path in members.items():
                    zf.writestr(member, path.read_bytes() if path else b"")
        else:
            prefix = name.removesuffix(".tar.gz")
            with tarfile.open(dist / name, "w:gz") as tf:
                for member, path in members.items():
                    if path is None:
                        tf.addfile(tarfile.TarInfo(member))
                    else:
                        tf.add(path, arcname=member)
                if name.startswith("usequity-"):
                    for member, data in (extra or {}).items():
                        info = tarfile.TarInfo(f"{prefix}/{member}")
                        info.size = len(data)
                        tf.addfile(info, io.BytesIO(data))


def test_release_plan_names_data_and_assets_individually():
    versions = RELEASE["check_metadata"](ROOT)
    plan = RELEASE["archive_plan"](versions)
    names = {
        path.relative_to(ROOT).as_posix()
        for entries in plan.values()
        for path in entries.values()
        if path
    }
    assert {
        "docs/assets/console-returns.png",
        "tests/fixtures/alpaca/actions_page.json",
        "tests/fixtures/broker/corporate-actions.html",
        "tests/fixtures/finra/otc-archive.psv",
        "tests/fixtures/finra/otc-daily-list.json",
        "plugins/yahoo/tests/fixtures/chart.json",
    } <= names
    for name in (
        "docs/assets/unpublished.png",
        "docs/assets/debug.svg",
        "tests/fixtures/vendor-export.json",
        "tests/fixtures/alpaca/unpublished.json",
        "tests/fixtures/sec/local.csv",
        "plugins/yahoo/tests/fixtures/vendor.json",
        "contracts/v1-internal.json",
    ):
        assert name not in names


def test_resource_globs_are_rejected_even_when_the_directory_is_empty(tmp_path):
    project = tmp_path / "pyproject.toml"
    project.write_text(
        '[tool.hatch.build.targets.sdist]\ninclude = ["/tests/fixtures/**/*.json"]\n'
    )
    with pytest.raises(ValueError, match="list each package resource"):
        RELEASE["_inputs"](project, "sdist", None)


def test_archive_inspector_rejects_unexpected_data_and_paths_in_fixtures(tmp_path):
    versions = RELEASE["check_metadata"](ROOT)
    extra = {
        "docs/assets/unpublished.png": b"demo",
        "tests/fixtures/alpaca/unpublished.json": b"{}",
        "tests/fixtures/vendor-export.json": b'{"path":"/' + b'Users/example/data"}',
    }
    _make_valid_dist(tmp_path, versions, extra=extra)
    with pytest.raises(ValueError, match="local user home path") as error:
        RELEASE["inspect_archives"](tmp_path, versions)
    for name in extra:
        assert name in str(error.value)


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


def test_only_tracked_python_files_are_selected_from_source_patterns(tmp_path):
    project = tmp_path / "pyproject.toml"
    project.write_text('[tool.hatch.build.targets.wheel]\ninclude = ["/src/**/*.py"]\n')
    module = tmp_path / "src" / "module.py"
    module.parent.mkdir()
    module.write_text("answer = 42\n")
    (module.parent / "scratch.py").write_text("answer = 41\n")
    assert RELEASE["_inputs"](project, "wheel", {module}) == {module}


def test_archive_inspector_rejects_modified_file_bytes(tmp_path):
    versions = RELEASE["check_metadata"](ROOT)
    _make_valid_dist(tmp_path, versions)
    wheel = tmp_path / f"usequity-{versions['usequity']}-py3-none-any.whl"
    with zipfile.ZipFile(wheel) as zf:
        files = {name: zf.read(name) for name in zf.namelist()}
    files["usequity/console_assets/guides.json"] = b"{}"
    with zipfile.ZipFile(wheel, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    with pytest.raises(ValueError, match="contents differ from source.*guides.json"):
        RELEASE["inspect_archives"](tmp_path, versions)
