"""Build both languages and check links across the two rendered sites."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tomllib
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"


class _Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids: set[str] = set()
        self.urls: set[str] = set()

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if fragment := attributes.get("id"):
            self.ids.add(fragment)
        if tag in {"a", "img", "link", "script"}:
            if url := attributes.get("href") or attributes.get("src"):
                self.urls.add(url)


def check_links(site: Path, site_url: str) -> list[str]:
    base = urlsplit(site_url)
    pages = {}
    for path in sorted(site.rglob("*.html")):
        page = _Page()
        page.feed(path.read_text(encoding="utf-8"))
        pages[path] = page

    broken = []
    for source, page in pages.items():
        relative = source.relative_to(site).as_posix()
        page_url = urljoin(site_url, relative.removesuffix("index.html"))
        for url in sorted(page.urls):
            target = urlsplit(urljoin(page_url, url))
            if target.netloc != base.netloc or not target.path.startswith(base.path):
                continue
            path = site / unquote(target.path.removeprefix(base.path))
            if path.is_dir():
                path /= "index.html"
            fragment = unquote(target.fragment)
            if not path.is_file() or (
                fragment and path in pages and fragment not in pages[path].ids
            ):
                broken.append(f"{relative}: {url}")
    return broken


def check_readmes(root: Path) -> list[str]:
    """Links from the two READMEs to files in this repository, relative or on GitHub."""
    ours = "https://github.com/rootSunc/USEquity/blob/main/"
    broken = []
    for name in ("README.md", "README.zh-CN.md"):
        text = (root / name).read_text(encoding="utf-8")
        for url in re.findall(r"\]\(([^)\s]+)\)", text):
            path = url.removeprefix(ours).partition("#")[0]
            if path and "://" not in path and not (root / unquote(path)).exists():
                broken.append(f"{name}: {url}")
    return broken


def check_search(site: Path) -> None:
    """Keep both search indexes usable for direct dataset and troubleshooting lookups."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    version = project["project"]["version"]
    contract = json.loads((ROOT / f"contracts/v{version}.json").read_bytes())
    guides = json.loads((ROOT / "src/usequity/console_assets/guides.json").read_bytes())
    expected = {f"datasets/schema/#{name}" for name in contract["datasets"]}
    expected.update(f"operations/troubleshooting/#{topic}" for topic in guides)
    for prefix in ("", "zh"):
        index = json.loads((site / prefix / "search/search_index.json").read_bytes())
        locations = {item["location"] for item in index["docs"] if item["title"]}
        if missing := expected - locations:
            raise SystemExit(f"Missing from {prefix or 'English'} search index: {sorted(missing)}")


if __name__ == "__main__":
    if broken := check_readmes(ROOT):
        raise SystemExit("Broken README links\n" + "\n".join(broken))
    for config in ("mkdocs.yml", "mkdocs.zh.yml"):
        subprocess.run(
            [sys.executable, "-m", "mkdocs", "build", "--strict", "-f", config],
            cwd=ROOT,
            check=True,
        )
    check_search(SITE)
    if broken := check_links(SITE, "http://localhost/"):
        raise SystemExit("Broken documentation links\n" + "\n".join(broken))
