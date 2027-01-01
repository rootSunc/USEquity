"""Public change notes, the Git comparison and the tagged build's release text."""

from __future__ import annotations

import runpy
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/check_changelog.py"
NOTES = runpy.run_path(str(SCRIPT))
DRAFT = "# Changelog\n\n## [Unreleased]\n\n"
BULLET = "- Show the session date in the console.\n"
HISTORY = "\n## 1.0.0\n\n- First stable release.\n"
HEADING = "## [1.1.0] — 2026-01-02 · The console shows the session date\n\n"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "1.1.0"\n', encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text(DRAFT + BULLET + HISTORY, encoding="utf-8")
    return tmp_path


def test_workspace_changelog_matches_the_package():
    NOTES["check"](ROOT)


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        (HISTORY, "first section"),
        (DRAFT + BULLET + "\n## [Unreleased]\n", "duplicate"),
        (DRAFT + "### Added\n", "bullet"),
        (DRAFT + "- TODO\n", "English"),
        (DRAFT + "- `useq sync`\n", "English"),
        (DRAFT + "- `useq` 更新数据。\n", "English"),
        (DRAFT + BULLET + "  仅在本地可用。\n", "English"),
        (DRAFT + "- Read [details](../private/results.md).\n", "not public"),
        (DRAFT + '- See <a href="evidence/snapshot.html">results</a>.\n', "not public"),
        (DRAFT + HEADING, "bullet"),
        (DRAFT + HEADING.replace("01-02", "02-30") + BULLET, "invalid date"),
        (DRAFT + "## [1.1.0] — 2026-01-02\n" + BULLET, "summary"),
        (DRAFT + HEADING.split(" · ")[0] + " · 更新数据\n" + BULLET, "English"),
        (DRAFT + HEADING + BULLET + HEADING + BULLET, "duplicate"),
        (DRAFT + HISTORY + HEADING + BULLET, "newest first"),
    ],
)
def test_invalid_changelog_is_rejected(text, reason):
    with pytest.raises(ValueError, match=reason):
        NOTES["parse"](text)


def test_empty_draft_only_allowed_after_preparing_the_current_version(project):
    path = project / "CHANGELOG.md"
    path.write_text(DRAFT + HISTORY, encoding="utf-8")
    with pytest.raises(ValueError, match="no entries"):
        NOTES["check"](project)
    path.write_text(DRAFT + HEADING + BULLET + HISTORY, encoding="utf-8")
    assert NOTES["check"](project).body == ""
    path.write_text(DRAFT + HEADING.replace("1.1.0", "1.2.0") + BULLET, encoding="utf-8")
    with pytest.raises(ValueError, match="ahead"):
        NOTES["check"](project)


def test_tag_cannot_publish_a_draft_or_another_version(project):
    with pytest.raises(ValueError, match="dated"):
        NOTES["check"](project, tag="v1.1.0")
    path = project / "CHANGELOG.md"
    path.write_text(DRAFT + BULLET + HEADING + BULLET + HISTORY, encoding="utf-8")
    with pytest.raises(ValueError, match="empty"):
        NOTES["check"](project, tag="v1.1.0")
    path.write_text(DRAFT + HEADING + BULLET + HISTORY, encoding="utf-8")
    with pytest.raises(ValueError, match="v1.2.0"):
        NOTES["check"](project, tag="v1.2.0")


def test_tagged_notes_use_only_the_version_and_pin_links(project):
    body = (
        BULLET
        + "- See [guide](docs/guide.md#start), [site](https://example.org) and [top](#top).\n"
    )
    body += (
        "- See [contract](https://github.com/rootSunc/USEquity/blob/main/contracts/v1.1.0.json).\n"
    )
    (project / "CHANGELOG.md").write_text(DRAFT + HEADING + body + HISTORY, encoding="utf-8")
    script = project / "scripts" / SCRIPT.name
    script.parent.mkdir()
    script.write_bytes(SCRIPT.read_bytes())
    subprocess.run(
        [sys.executable, str(script), "--tag", "v1.1.0", "--out-dir", str(project)], check=True
    )
    title = (project / "TITLE.txt").read_text(encoding="utf-8")
    assert title == "USEquity v1.1.0 · The console shows the session date\n"
    notes = (project / "NOTES.md").read_text(encoding="utf-8")
    assert notes.startswith("**The console shows the session date**\n\n" + BULLET)
    assert "First stable" not in notes and "Unreleased" not in notes
    assert "blob/v1.1.0/docs/guide.md#start" in notes
    assert "blob/v1.1.0/contracts/v1.1.0.json" in notes
    assert "(https://example.org)" in notes and "(#top)" in notes


def test_release_notes_unwrap_paragraphs_and_list_items():
    body = (
        "Read the\n[guide](docs/guide.md)\nbefore upgrading.\n\n"
        "### Added\n"
        "- Run `useq repair --filing-facts\n  2026-01-01`\n  to update reports.\n"
        "  - Then run\n    `useq sync`.\n"
        "- Check the result.\n\n"
        "Keep the original\nfiles."
    )
    section = NOTES["parse"](DRAFT + HEADING + body)["1.1.0"]
    assert NOTES["release_notes"](section, "1.1.0") == (
        "**The console shows the session date**\n\n"
        "Read the [guide](https://github.com/rootSunc/USEquity/blob/v1.1.0/docs/guide.md) "
        "before upgrading.\n\n"
        "### Added\n"
        "- Run `useq repair --filing-facts 2026-01-01` to update reports.\n"
        "  - Then run `useq sync`.\n"
        "- Check the result.\n\n"
        "Keep the original files.\n"
    )
    assert section.body == body


def test_release_notes_keep_explicit_breaks_and_markdown_blocks():
    body = (
        "- First line.  \n  Second line.\\\n  Third line.\n\n"
        "> Keep this\n> quotation.\n\n"
        "Status | Count\n--- | ---\nReady | 2\n\n"
        "```sh\nuseq sync\nuseq status\n```"
    )
    section = NOTES["parse"](DRAFT + HEADING + body)["1.1.0"]
    assert NOTES["release_notes"](section, "1.1.0") == f"**{section.headline}**\n\n{body}\n"


@pytest.fixture
def baseline(project):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=project, text=True).strip()

    git("init", "--quiet")
    # Git may store CRLF even when read_text() presents the working file with LF.
    log = project / "CHANGELOG.md"
    log.write_bytes(log.read_text(encoding="utf-8").replace("\n", "\r\n").encode())
    (project / "src/usequity").mkdir(parents=True)
    (project / "src/usequity/cli.py").write_text("before\n")
    git("add", "CHANGELOG.md", "pyproject.toml", "src")
    return git("write-tree")


@pytest.mark.parametrize(
    "path",
    [
        "src/usequity/cli.py",
        "src/usequity/console/assets/ops.js",
        "plugins/yahoo/src/usequity_yahoo/chart.py",
        "contracts/v1.1.0.json",
        "contracts/migrations/1.1.0/returns.md",
        "pyproject.toml",
    ],
)
def test_user_changes_need_a_new_or_edited_bullet(project, baseline, path):
    changed = project / path
    changed.parent.mkdir(parents=True, exist_ok=True)
    with changed.open("a") as out:
        out.write('dependencies = ["click>=8"]\n')
    log = project / "CHANGELOG.md"
    # Moving words to a continuation line or editing history adds no new information.
    log.write_text(DRAFT + BULLET.replace(" in ", "\n  in ") + HISTORY.replace("First", "Initial"))
    with pytest.raises(ValueError, match="Add or update"):
        NOTES["check"](project, base=baseline)
    log.write_text(DRAFT + BULLET.replace("console", "dashboard") + HISTORY)
    NOTES["check"](project, base=baseline)


def test_tests_docs_and_tooling_need_no_entry(project, baseline):
    (project / "README.md").write_text("New documentation.")
    (project / "tests").mkdir()
    (project / "tests/test_cli.py").write_text("# Test only")
    with (project / "pyproject.toml").open("a") as out:
        out.write("[tool.ruff]\nline-length = 100\n")
    NOTES["check"](project, base=baseline)


def test_release_preparation_can_move_the_draft_with_a_version_bump(project, baseline):
    (project / "src/usequity/__init__.py").write_text('__version__ = "1.1.0"\n')
    (project / "CHANGELOG.md").write_text(DRAFT + HEADING + BULLET + HISTORY, encoding="utf-8")
    NOTES["check"](project, base=baseline, tag="v1.1.0")
