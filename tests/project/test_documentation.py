"""Documentation contracts run without bringing MkDocs into the package environment."""

from __future__ import annotations

import json
import runpy
from pathlib import Path

from usequity import __version__, console, contracts

ROOT = Path(__file__).resolve().parents[2]


def test_reference_and_guides_match_the_installed_package():
    hooks = runpy.run_path(str(ROOT / "docs/site.py"))
    pages = hooks["reference"](__version__)
    schema = pages["datasets/schema.md"]
    catalog = pages["datasets/catalog.md"]
    for name, spec in contracts.committed()["datasets"].items():
        assert f"(schema.md#{name}) <span>{len(spec['columns'])} fields</span>" in catalog
        assert f"(datasets/schema.md#{name})" in pages["methodology.md"]
        header = f"### `{name}` {{#{name}}}"
        section = schema.split(header)[1].split("\n##")[0]
        for field, kind in spec["columns"].items():
            position = spec["key"].index(field) + 1 if field in spec["key"] else ""
            assert f"| `{field}` | `{kind}` | {position} | " in section

    online = hooks["troubleshooting"]()
    offline = console._guide()
    for topic, guide in json.loads((console.ASSETS / "guides.json").read_bytes()).items():
        title = guide["title"]
        assert f"## {title} {{#{topic}}}" in online
        assert f'href="#{topic}">{title}</a>' in offline
        assert f'id="{topic}"><h2>{title}</h2>' in offline


def test_link_check_resolves_pages_assets_and_fragments(tmp_path):
    check = runpy.run_path(str(ROOT / "scripts/check_docs.py"))["check_links"]
    (tmp_path / "data").mkdir()
    (tmp_path / "index.html").write_text('<a href="data/#daily%2Dbars">Daily bars</a>')
    (tmp_path / "data/index.html").write_text(
        '<h1 id="daily-bars"></h1><a href="../#missing">Home</a><script src="broken.js"></script>',
        encoding="utf-8",
    )
    assert check(tmp_path, "http://localhost/") == [
        "data/index.html: ../#missing",
        "data/index.html: broken.js",
    ]


def test_readme_check_covers_translations_and_picture_sources(tmp_path):
    check = runpy.run_path(str(ROOT / "scripts/check_docs.py"))["check_readmes"]
    (tmp_path / "README.md").write_text(
        '<picture><source srcset="chart.svg">'
        '<img src="https://raw.githubusercontent.com/rootSunc/USEquity/main/plot.svg"></picture>'
    )
    (tmp_path / "README.fr.md").write_text("[Guide](missing.md)")
    assert check(tmp_path) == [
        "README.fr.md: missing.md",
        "README.md: chart.svg",
        "README.md: https://raw.githubusercontent.com/rootSunc/USEquity/main/plot.svg",
    ]
