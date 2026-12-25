"""Documentation contracts run without bringing MkDocs into the package environment."""

from __future__ import annotations

import json
import runpy
from pathlib import Path

import pytest

from usequity import __version__, console, contracts

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("language", ["en", "zh"])
def test_reference_and_guides_match_the_installed_package(language):
    hooks = runpy.run_path(str(ROOT / "docs/site.py"))
    pages = hooks["reference"](__version__, language == "zh")
    schema = pages["datasets/schema.md"]
    catalog = pages["datasets/catalog.md"]
    for name, spec in contracts.committed()["datasets"].items():
        assert f"(schema.md#{name})" in catalog
        assert f"(datasets/schema.md#{name})" in pages["methodology.md"]
        header = f"### `{name}` {{#{name}}}"
        section = schema.split(header)[1].split("\n##")[0]
        for field, kind in spec["columns"].items():
            position = spec["key"].index(field) + 1 if field in spec["key"] else ""
            assert f"| `{field}` | `{kind}` | {position} | " in section

    online = hooks["troubleshooting"](language)
    offline = console._guide(language)
    for topic, guide in json.loads((console.ASSETS / "guides.json").read_bytes()).items():
        title = guide[language][0]
        assert f"## {title} {{#{topic}}}" in online
        assert f'id="{topic}"><h2>{title}</h2>' in offline


def test_link_check_resolves_translations_assets_and_fragments(tmp_path):
    check = runpy.run_path(str(ROOT / "scripts/check_docs.py"))["check_links"]
    (tmp_path / "zh").mkdir()
    (tmp_path / "index.html").write_text('<a href="zh/#%E6%97%A5%E7%BA%BF">ZH</a>')
    (tmp_path / "zh/index.html").write_text(
        '<h1 id="日线"></h1><a href="../#missing">EN</a><script src="broken.js"></script>',
        encoding="utf-8",
    )
    assert check(tmp_path, "http://localhost/") == [
        "zh/index.html: ../#missing",
        "zh/index.html: broken.js",
    ]
