"""Build the catalog, field dictionary and troubleshooting guide from project data."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

DOCS = Path(__file__).resolve().parent
PROJECT = DOCS.parent
GUIDES = PROJECT / "src/usequity/console/assets/guides.json"
# Search engines show these titles and summaries.
SEARCH = {
    "index.md": (
        "US stock market data without survivorship bias",
        "Open-source US stock market database for backtesting. Keep delisted stocks, "
        "historical tickers and point-in-time SEC fundamentals in local Parquet files.",
    ),
    "getting-started/quickstart.md": (
        "Quickstart: build a local US stock database in Python",
        "Try delisting returns without an API key, then build a local US stock database "
        "with historical prices and SEC filings.",
    ),
    "getting-started/configuration.md": (
        "US stock data sources and API keys",
        "Set up SEC EDGAR, FINRA, FRED, Alpaca, Massive and Yahoo Finance as sources of "
        "US stock data. See which ones need an API key.",
    ),
    "datasets/catalog.md": (
        "US stock datasets: prices, SEC filings, 13F and short interest",
        "Browse datasets for daily prices, delisting returns, SEC fundamentals, insider "
        "trades, 13F holdings, short interest and macro rates.",
    ),
    "methodology.md": (
        "Methodology: delisting returns and point-in-time fundamentals",
        "How USEquity calculates delisting returns, follows ticker changes and dates SEC "
        "fundamentals, with the coverage limits of each dataset.",
    ),
    "query/guide.md": (
        "Query US stock data with Python and DuckDB SQL",
        "Load adjusted prices, historical stock universes and point-in-time fundamentals "
        "with Python, Polars or DuckDB SQL.",
    ),
    "query/integrations.md": (
        "US stock data for AI agents (MCP), live quotes and OpenBB",
        "Connect Claude, Cursor and other MCP clients to a local US stock database. Get "
        "live quotes or read the data in OpenBB.",
    ),
}


def on_config(config):
    version = tomllib.loads((PROJECT / "pyproject.toml").read_text(encoding="utf-8"))
    config.extra["doc_version"] = version["project"]["version"]
    config.site_name = f"{config.site_name} v{config.extra['doc_version']}"
    return config


def on_page_markdown(markdown, page, config, files):
    if found := SEARCH.get(page.file.src_uri):
        page.meta["title"], page.meta["description"] = found
    return markdown


def reference(version):
    """Use stable dataset IDs and link to the original research notes."""
    contract = PROJECT / f"contracts/v{version}.json"
    document = json.loads(contract.read_text(encoding="utf-8"))
    if document["package_version"] != version:
        raise ValueError(f"{contract.name} has the wrong package version")
    datasets = document["datasets"]
    fields = {}
    for line in (DOCS / "fields.txt").read_text(encoding="utf-8").splitlines():
        key, meaning = line.split("|")
        if key in fields or not meaning:
            raise ValueError(f"Check the field description for {key}")
        fields[key] = meaning

    catalog = ["# Dataset catalog"]
    total = sum(len(d["columns"]) for d in datasets.values())
    schema = [
        "# Field dictionary",
        f"Version {version} · {len(datasets)} datasets · {total} fields. PK gives key order.",
    ]
    method = DOCS / "methodology.md"
    notes = []
    seen = set()
    for line in method.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            catalog.append(line)
            schema.append(line)
        if line.startswith("### "):
            names = [name for name in re.findall(r"`(\w+)`", line) if name in datasets]
            if names:
                anchor = f"notes-{names[0]}"
                line += " {#" + anchor + "}"
                links = ", ".join(f"[`{n}`](datasets/schema.md#{n})" for n in names)
                notes.extend([line, "", "Fields · " + links])
                catalog.append(
                    ", ".join(f"[`{n}`](schema.md#{n})" for n in names)
                    + f" · [Research notes](../methodology.md#{anchor})"
                )
                for name in names:
                    if name in seen:
                        raise ValueError(f"Duplicate dataset in {method.name}: {name}")
                    seen.add(name)
                    schema.extend(dataset(name, datasets[name], fields, anchor))
                continue
        notes.append(line)
    if missing := datasets.keys() - seen:
        raise ValueError(f"Missing research notes in {method.name}: {sorted(missing)}")
    return {
        "datasets/catalog.md": "\n\n".join(catalog),
        "datasets/schema.md": "\n\n".join(schema),
        "methodology.md": "\n".join(notes),
    }


def dataset(name, spec, fields, anchor):
    yield f"### `{name}` {{#{name}}}"
    parts = [f"[Research notes](../methodology.md#{anchor})", f"schema v{spec['schema_version']}"]
    if spec["time"]:
        parts.append(f"Time `{spec['time']}`")
    available = spec["available"]
    if isinstance(available, dict):
        available = f"{available['dataset']}.{available['column']} ({', '.join(available['on'])})"
    if available:
        parts.append(f"as_of → `{available}`")
    yield " · ".join(parts)
    rows = [
        "| Field | Type | PK | Meaning |",
        "| --- | --- | --- | --- |",
    ]
    keys = spec["key"]
    for column, kind in spec["columns"].items():
        pk = keys.index(column) + 1 if column in keys else ""
        meaning = fields.get(f"{name}.{column}") or fields[column]
        rows.append(f"| `{column}` | `{kind}` | {pk} | {meaning} |")
    yield "\n".join(rows)


def troubleshooting():
    """The wheel carries the same instructions and topic IDs as the documentation."""
    guides = json.loads(GUIDES.read_text(encoding="utf-8"))
    parts = ["# Troubleshooting"]
    for topic, guide in guides.items():
        title, action = guide["title"], guide["action"]
        parts += [f"## {title} {{#{topic}}}", action, f"```sh\n{guide['command']}\n```"]
    return "\n\n".join(parts)


def _nav_paths(items):
    if isinstance(items, str):
        yield items
    else:
        for item in items.values() if isinstance(items, dict) else items:
            yield from _nav_paths(item)


def on_files(files, config):
    from mkdocs.structure.files import File

    # MkDocs copies unlisted source files into the site by default.
    published = set(_nav_paths(config.nav))
    for file in list(files):
        if file.src_dir == config.docs_dir and file.src_uri not in published:
            files.remove(file)

    pages = reference(config.extra["doc_version"])
    pages["operations/troubleshooting.md"] = troubleshooting()
    pages["assets/site.css"] = (DOCS / "assets/site.css").read_text(encoding="utf-8")
    for path, content in pages.items():
        files.append(File.generated(config, path, content=content))
    return files
