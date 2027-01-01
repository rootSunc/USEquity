"""`useq serve`: the core's read-only console, with what this market adds.

The datasets are grouped as the update builds them; coverage is the same plan
`useq status` reports; the check report is the last whole-lake
`useq check`; runs come from the lake's run table.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from html import escape
from importlib.resources import files
from pathlib import Path
from urllib.parse import quote

from equitylake_core.app import serve as core
from equitylake_core.app.serve import Check, Console, Report

from usequity import health, open_lake
from usequity.console import explore, operations
from usequity.diagnostics import verify

ASSETS = Path(__file__).with_name("assets")
_CONSOLE_HEAD = (
    '<link rel="icon" type="image/png" href="/ops-assets/logo.png">'
    '<link rel="apple-touch-icon" href="/ops-assets/logo.png">'
    '<link rel="stylesheet" href="/ops-assets/ops.css">'
)

GROUPS = {
    "calendar and identity": (
        "trading_calendar",
        "securities",
        "security_attributes",
        "security_aliases",
        "security_events",
    ),
    "prices and actions": (
        "daily_bars",
        "official_closes",
        "otc_settlements",
        "corporate_actions",
        "adj_factors",
        "returns",
        "market_breadth",
        "valuation_metrics",
    ),
    "rates": ("treasury_rates", "macro_indicators"),
    "short selling": ("short_volume", "short_interest", "fails_to_deliver"),
    "SEC": (
        "issuers",
        "industry_classification",
        "filings",
        "filing_events",
        "earnings_announcements",
        "financial_facts",
        "fundamentals",
        "cover_pages",
        "shares_outstanding",
        "insider_transactions",
        "insider_owners",
        "insider_footnotes",
        "institutional_holdings",
        "institutional_reports",
        "security_cusips",
    ),
}
#: Where coverage starts, so where the heatmap starts.
SINCE = date(2016, 1, 1)


def report(root: Path, *, lake=None) -> Report | None:
    """The last whole-lake `useq check`, as the console shows it."""
    body = verify.saved(root)
    losses = health.loss_notes(lake) if lake is not None else []
    if body is None and not losses:
        return None
    if body is None:
        body = {"findings": []}
    at = datetime.fromisoformat(body["at"]) if body.get("at") else None
    status = []
    if lake is not None:
        current = lake.snapshot()
        checked = body.get("snapshot")
        gap = verify.freshness(checked, current)["snapshot_gap"]
        if gap is None or at is None:
            status.append(
                Check("last check", "warn", f"no dated snapshot report; current {current}")
            )
        else:
            state = "stale" if gap else "current"
            status.append(
                Check(
                    "last check",
                    "warn" if gap else "ok",
                    f"{state}: {at.isoformat()}, checked snapshot {checked}, current {current}, gap {gap}",
                )
            )
    return Report(
        checks=status
        + [
            Check(item.name, item.state, item.detail)
            for item in (verify.as_check(finding) for finding in body["findings"])
            if lake is None or item.name != "lost cells"
        ]
        + [Check("lost cells", "info", note) for note in losses],
        at=at,
        snapshot=body.get("snapshot"),
        command="useq check",
    )


def build(root: str | Path | None = None) -> Console:
    lake = open_lake(root)
    where = Path(lake.root)
    return Console(
        lake=lake,
        title="USEquity",
        market="US equities",
        groups=GROUPS,
        coverage=lambda: health.coverage(lake),
        report=lambda: report(where, lake=lake),
        journal=operations.ConsoleJournal(where / health.RUNS, lock_root=where),
        example="AAPL, META",
        since=SINCE,
    )


def _shell() -> str:
    """Share the console header and leave the Core application bundle intact."""
    shell = files(core).joinpath("static/index.html").read_text(encoding="utf-8")
    explore_link = (
        '<a href="/explore" data-tab="explore" data-zh="研究探索" data-en="Explore">Explore</a>'
    )
    ops_link = '<a href="/ops" data-tab="ops" data-zh="运维" data-en="Operations">Operations</a>'
    return (
        shell.replace('<nav id="tabs">', '<nav id="tabs">' + explore_link)
        .replace("</nav>", ops_link + "</nav>")
        .replace("</head>", _CONSOLE_HEAD + "</head>")
    )


def _guide() -> str:
    """Offline fallback when the optional MkDocs build is not mounted."""
    guides = json.loads((ASSETS / "guides.json").read_text(encoding="utf-8"))
    title = "Troubleshooting"
    sections = []
    links = []
    for topic, guide in guides.items():
        name, instructions = guide["title"], guide["action"]
        links.append(f'<a href="#{escape(topic)}">{escape(name)}</a>')
        sections.append(
            f'<section id="{escape(topic)}"><h2>{escape(name)}</h2>'
            f'<p>{escape(instructions)}</p><pre class="card">{escape(guide["command"])}</pre></section>'
        )
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>{title} · USEquity</title><link rel="stylesheet" href="/static/styles.css">'
        f'{_CONSOLE_HEAD}</head><body><div class="viz-root">'
        '<header class="bar"><a class="brand" href="/">USEquity</a>'
        '<a href="/ops">← Back to Operations</a></header>'
        f'<main class="guide"><h1>{title}</h1>'
        f'<nav aria-label="Troubleshooting topics">{"".join(links)}</nav>'
        f"{''.join(sections)}</main></div></body></html>"
    )


def create_app(console: Console, *, allow_remote: bool = False, docs_dir: Path | None = None):
    """Add local GET routes inside Core's host and read-only middleware."""
    from fastapi import HTTPException
    from fastapi.responses import HTMLResponse, RedirectResponse
    from fastapi.routing import APIRoute
    from fastapi.staticfiles import StaticFiles

    app = core.create_app(console, allow_remote=allow_remote)
    shell = _shell()
    home = shell.replace("</body>", '<script src="/ops-assets/enhance.js" defer></script></body>')
    ops = shell.replace('href="#/', 'href="/#/').replace("/static/app.js", "/ops-assets/ops.js")
    studio = shell.replace('href="#/', 'href="/#/').replace(
        "/static/app.js", "/ops-assets/explore.js"
    )

    async def index():
        return HTMLResponse(home)

    # Only the landing page needs a different shell.
    landing = next(i for i, route in enumerate(app.routes) if route.path == "/")
    app.routes[landing] = APIRoute("/", index, methods=["GET"], include_in_schema=False)
    app.mount("/ops-assets", StaticFiles(directory=ASSETS), name="ops-assets")

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return RedirectResponse("/ops-assets/logo.png")

    @app.get("/explore", response_class=HTMLResponse)
    def research_studio():
        return studio

    @app.get("/api/explore/bootstrap")
    def explore_bootstrap():
        return explore.bootstrap(console)

    @app.get("/api/explore/search")
    def explore_search(q: str = "", status: str = "all", limit: int = 24):
        return explore.search(console, q, status=status, limit=limit)

    @app.get("/api/explore/security")
    def explore_security(
        symbol: str | None = None,
        security_id: str | None = None,
        adjust: str = "total_return",
        range: str = "MAX",
        as_of: str | None = None,
    ):
        try:
            return explore.security_detail(
                console,
                symbol=symbol,
                security_id=security_id,
                adjust=adjust,
                range_key=range,
                as_of=as_of,
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None

    @app.get("/api/explore/sql")
    def explore_sql(q: str = "", limit: int = explore.SQL_DEFAULT_LIMIT):
        try:
            return explore.run_sql(console, q, limit=limit)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None

    @app.get("/ops", response_class=HTMLResponse)
    def dashboard():
        return ops

    @app.get("/api/ops/status")
    def status():
        return operations.status(console.lake, console.journal)

    @app.get("/api/ops/cross-source")
    def cross_source():
        return operations.monitor_details(console.lake.root)

    @app.get("/docs/zh/{path:path}")
    def legacy_docs(path: str):
        """Keep old documentation bookmarks working after the switch to English."""
        return RedirectResponse("/docs/" + quote(path), status_code=308)

    if docs_dir is not None:
        if not (docs_dir / "operations/troubleshooting/index.html").is_file():
            raise ValueError("expected a documentation site built by scripts/check_docs.py")
        ops = ops.replace(
            '<span class="meta" id="meta"></span>',
            '<a class="meta" id="docs" href="/docs/" data-zh="文档" data-en="Docs">Docs</a>',
        )
        studio = studio.replace(
            '<span class="meta" id="meta"></span>',
            '<a class="meta" id="docs" href="/docs/" data-zh="文档" data-en="Docs">Docs</a>',
        )
        app.mount("/docs", StaticFiles(directory=docs_dir, html=True), name="docs")
    else:
        ops = ops.replace(
            '<span class="meta" id="meta"></span>',
            '<a class="meta" href="/docs/operations/troubleshooting/" '
            'data-zh="排障" data-en="Help">Help</a>',
        )

        @app.get("/docs/operations/troubleshooting/", response_class=HTMLResponse)
        def troubleshooting():
            return _guide()

    return app


def serve(
    root: str | Path | None = None,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = False,
    docs_dir: Path | None = None,
) -> None:
    import uvicorn

    console = build(root)
    app = create_app(console, allow_remote=host not in core.LOOPBACK_HOSTS, docs_dir=docs_dir)
    shown = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    url = f"http://{f'[{shown}]' if ':' in shown else shown}:{port}/"
    if open_browser:
        import threading
        import webbrowser

        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    print(f"console for {console.lake.root} at {url} (Ctrl+C to stop)", flush=True)
    uvicorn.run(app, host=host, port=port, log_level="warning")
