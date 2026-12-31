"""Read-only Research Studio endpoints: search, security detail, and sandboxed SQL."""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from usequity import console, sample
from usequity.console import explore


@pytest.fixture
def studio_console(tmp_path):
    lake = sample.build(tmp_path / "sample-lake")
    return console.build(lake.root)


@pytest.fixture
def anyio_backend():
    return "asyncio"


def test_display_root_masks_home_directory():
    home = Path.home().resolve()
    assert explore.display_root(home) == "~"
    assert explore.display_root(home / "usequity") == "~/usequity"
    assert explore.display_root(Path("/tmp/custom-lake")) == "custom-lake"


def test_max_drawdown_reaches_minus_one_on_worthless_delisting():
    assert explore._max_drawdown([1.0, 2.5, 1.2, 0.0]) == -1.0
    assert explore._max_drawdown([1.0, 1.5, 2.0]) == 0.0


@pytest.mark.anyio
async def test_explore_endpoints_on_sample_lake_are_read_only(studio_console):
    before = studio_console.lake.snapshot()
    transport = ASGITransport(app=console.create_app(studio_console))
    async with AsyncClient(transport=transport, base_url="http://localhost") as client:
        home = (await client.get("/")).text
        assert 'href="/explore"' in home
        assert 'src="/static/app.js"' in home
        assert 'src="/ops-assets/enhance.js"' in home

        page = (await client.get("/explore")).text
        assert 'src="/ops-assets/explore.js"' in page
        assert 'href="/ops-assets/ops.css"' in page
        assert (await client.get("/ops-assets/explore.js")).is_success
        assert (await client.get("/ops-assets/enhance.js")).is_success

        boot = (await client.get("/api/explore/bootstrap")).json()
        assert boot["mode"] == "sample"
        assert boot["securities_total"] == 4
        assert boot["securities_delisted"] == 2
        assert {item["symbol"] for item in boot["featured"]} >= {"DEAD", "WIN"}

        found = (await client.get("/api/explore/search", params={"q": "DEAD"})).json()
        assert [r["symbol"] for r in found["results"]] == ["DEAD"]

        delisted = (await client.get("/api/explore/search", params={"status": "delisted"})).json()
        assert {r["symbol"] for r in delisted["results"]} == {"DEAD", "LATE"}

        detail = (await client.get("/api/explore/security", params={"symbol": "DEAD"})).json()
        assert detail["security"]["symbol"] == "DEAD"
        assert detail["adjust"] == "none"
        assert detail["metrics"]["sessions"] == 9
        assert detail["delisting"]["delisting_return"] == -0.5
        assert detail["delisting"]["delisting_basis"] == "cash_merger"
        assert len(detail["series"]) == 9

        win = (await client.get("/api/explore/security", params={"symbol": "WIN"})).json()
        assert len(win["earnings"]) == 1
        assert win["earnings"][0]["reaction_date"] == "2024-01-18"

        missing = await client.get("/api/explore/security", params={"symbol": "NO_SUCH_TICKER"})
        assert missing.status_code == 404

        sql_res = (
            await client.get(
                "/api/explore/sql",
                params={
                    "q": "SELECT symbol, delisting_return FROM returns WHERE delisting_return IS NOT NULL ORDER BY symbol"
                },
            )
        ).json()
        assert sql_res["total"] == 2
        assert sql_res["truncated"] is False
        assert sql_res["rows"] == [["DEAD", -0.5], ["LATE", 0.0]]
        assert sql_res["elapsed_ms"] >= 0

        # Guardrails: read-only GET, Host validation, single-SELECT sandbox
        for bad_sql in (
            "",
            "DROP TABLE returns",
            "SELECT 1; SELECT 2",
            "SELECT * FROM read_text('lake.toml')",
        ):
            bad = await client.get("/api/explore/sql", params={"q": bad_sql})
            assert bad.status_code == 400

        for path in (
            "/explore",
            "/api/explore/bootstrap",
            "/api/explore/search",
            "/api/explore/security",
            "/api/explore/sql",
        ):
            assert (await client.post(path)).status_code == 405
            assert (await client.get(path, headers={"Host": "invalid.example"})).status_code == 403

    assert studio_console.lake.snapshot() == before
