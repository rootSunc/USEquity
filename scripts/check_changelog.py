"""Check English changelog entries and render notes for a prepared release."""

from __future__ import annotations

import argparse
import re
import subprocess
import tomllib
import unicodedata
from datetime import date
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
DRAFT = "[Unreleased]"
HEADING = re.compile(r"\[(\d+\.\d+\.\d+)\] — (\d{4}-\d{2}-\d{2}) · (.+)")
REPO = "https://github.com/rootSunc/USEquity/blob/"
LINK = re.compile(r"\]\(([^)\s]+)\)")
LOCAL_LINK = re.compile(
    r"""(?:\]\(\s*|href=["']|^\[[^\]]+\]:\s*)<?(?:[^\s)]*/)?(?:private|evidence)/""", re.I | re.M
)


class Section(NamedTuple):
    headline: str
    body: str


def _english(text: str, where: str) -> None:
    # Ignore code and link targets so an API name or URL alone cannot count as prose.
    prose = re.sub(r"`[^`]*`|https?://\S+|\]\([^)]+\)", " ", text)
    if (
        not re.search(r"[a-zA-Z]{2,}", prose)
        or any(c.isalpha() and "LATIN" not in unicodedata.name(c, "") for c in prose)
        or prose.strip(" .*").upper() in {"TODO", "TBD", "FIXME"}
    ):
        raise ValueError(f"{where} needs English text")


def _entries(body: str) -> set[str]:
    """Compare whole bullets, including wrapped lines, independent of wrapping or order."""
    return {" ".join(entry.split()) for entry in re.findall(r"^- (.*(?:\n[ \t]+.*)*)", body, re.M)}


def parse(text: str) -> dict[str, Section]:
    if LOCAL_LINK.search(text):
        raise ValueError("links to private notes or evidence are not public")
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    parts = re.split(r"^## (.+)$", text, flags=re.M)
    if parts[1:2] != [DRAFT]:
        raise ValueError(f"the first section must be ## {DRAFT}")
    sections = {}
    previous = None
    for heading, body in zip(parts[1::2], parts[2::2], strict=True):
        headline = ""
        if heading == DRAFT:
            version = DRAFT
        elif heading == "1.0.0":  # Preserve the first published heading.
            version = heading
        else:
            found = HEADING.fullmatch(heading)
            if not found:
                raise ValueError(
                    f"expected ## [X.Y.Z] — YYYY-MM-DD · English summary, got {heading!r}"
                )
            version, day, headline = found.groups()
            try:
                date.fromisoformat(day)
            except ValueError as exc:
                raise ValueError(f"invalid date {day} for {version}") from exc
            _english(headline, f"{version} headline")
        if version in sections:
            raise ValueError(f"duplicate section {version}")
        if version != DRAFT:
            number = tuple(map(int, version.split(".")))
            if previous is not None and number >= previous:
                raise ValueError("list releases newest first")
            previous = number
        entries = _entries(body)
        if not entries and (version != DRAFT or body.strip()):
            raise ValueError(f"{version} needs at least one English bullet starting with '- '")
        for entry in entries:
            _english(entry, f"{version} bullet {entry[:48]!r}")
        if body.strip():
            _english(body, f"{version} section")
        sections[version] = Section(headline, body.strip())
    return sections


def _git(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=root, encoding="utf-8")


def _public_change(root: Path, base: str) -> str | None:
    changed = _git(root, "diff", "--name-only", "--no-renames", "-z", base, "--")
    added = _git(root, "ls-files", "--others", "--exclude-standard", "-z")
    for path in (changed + added).split("\0"):
        if re.match(
            r"(?:src/usequity/|plugins/[^/]+/src/|contracts/(?:v.*\.json$|migrations/\d))", path
        ):
            return path
        if re.fullmatch(r"(?:plugins/[^/]+/)?pyproject\.toml", path):
            # Changes to lint, test and build configuration alone need no user entry.
            if not (root / path).is_file() or not _git(root, "ls-tree", base, "--", path):
                return path
            before = tomllib.loads(_git(root, "show", f"{base}:{path}"))["project"]
            after = tomllib.loads((root / path).read_text(encoding="utf-8"))["project"]
            keys = (
                "dependencies",
                "optional-dependencies",
                "requires-python",
                "scripts",
                "entry-points",
            )
            if any(before.get(key) != after.get(key) for key in keys):
                return path
    return None


def check_changes(root: Path, base: str, sections: dict[str, Section], version: str) -> None:
    """Compare against the PR base, the previous main tip, or a local Git revision."""
    base = _git(root, "rev-parse", "--verify", "--end-of-options", base + "^{tree}").strip()
    path = _public_change(root, base)
    if not path:
        return
    old = _git(root, "show", f"{base}:CHANGELOG.md")
    prior = _entries(re.sub(r"<!--.*?-->", "", old, flags=re.S))
    current = _entries(sections[DRAFT].body)
    # A PR may prepare a new release. Edits to published sections do not count.
    if version in sections and sections[version].headline and f"## [{version}] " not in old:
        # A version bump may promote the entire existing draft without changing its text.
        draft = old.partition("## [Unreleased]\n")[2].split("\n## ", 1)[0].strip()
        if not current and draft == sections[version].body:
            return
        current.update(_entries(sections[version].body))
    if not current - prior:
        raise ValueError(f"{path} changed. Add or update an English bullet under ## {DRAFT}")


def _unwrap_paragraphs(body: str) -> str:
    """GitHub Releases renders source line wraps as visible breaks."""
    from markdown_it import MarkdownIt

    # Use paragraph boundaries (including list items) without reserializing the Markdown.
    lines = body.splitlines(keepends=True)
    for token in MarkdownIt().enable("table").parse(body):
        if token.type != "paragraph_open" or token.map is None:
            continue
        start, end = token.map
        for i in range(start + 1, end):
            previous = lines[i - 1].rstrip("\r\n")
            if previous.endswith(("  ", "\\")) or lines[i].lstrip().startswith(">"):
                continue
            lines[i - 1] = previous.rstrip() + " "
            lines[i] = lines[i].lstrip()
    return "".join(lines)


def release_notes(section: Section, version: str) -> str:
    """Unwrap prose for GitHub and pin repository links to the released source tree."""

    def pin(match: re.Match[str]) -> str:
        url = match[1].removeprefix(REPO + "main/")
        if url.startswith(("#", "/")) or re.match(r"\w+:", url):
            return match[0]
        return f"]({REPO}v{version}/{url.removeprefix('./')})"

    body = _unwrap_paragraphs(section.body)
    return f"**{section.headline}**\n\n{LINK.sub(pin, body)}\n"


def check(root: Path, *, base: str = "", tag: str | None = None) -> Section:
    with (root / "pyproject.toml").open("rb") as project:
        version = tomllib.load(project)["project"]["version"]
    sections = parse((root / "CHANGELOG.md").read_text(encoding="utf-8"))
    latest = next((name for name in sections if name != DRAFT), None)
    if latest and tuple(map(int, latest.split("."))) > tuple(map(int, version.split("."))):
        raise ValueError(f"latest release {latest} is ahead of package version {version}")
    draft = sections[DRAFT]
    if latest != version and not draft.body:
        raise ValueError(f"no entries for {version} under ## {DRAFT}")
    if base and base != "0" * 40:
        check_changes(root, base, sections, version)
    if tag:
        if (
            tag != f"v{version}"
            or latest != version
            or draft.body
            or not sections[version].headline
        ):
            raise ValueError(
                f"{tag} needs a dated [{version}] release with an English headline and an empty ## {DRAFT}"
            )
        return sections[version]
    return draft


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base", default="", help="Require a new or edited entry relative to this Git revision."
    )
    parser.add_argument("--tag", help="Require a prepared release for this tag.")
    parser.add_argument("--out-dir", type=Path, help="Write the release title and notes here.")
    args = parser.parse_args()
    if args.out_dir and not args.tag:
        parser.error("--out-dir requires --tag")
    try:
        section = check(ROOT, base=args.base, tag=args.tag)
    except ValueError as exc:
        parser.error(f"CHANGELOG.md: {exc}")
    if args.out_dir:
        title = f"USEquity {args.tag} · {section.headline}\n"
        (args.out_dir / "TITLE.txt").write_text(title, encoding="utf-8")
        (args.out_dir / "NOTES.md").write_text(
            release_notes(section, args.tag[1:]), encoding="utf-8"
        )


if __name__ == "__main__":
    main()
