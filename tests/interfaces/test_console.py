"""`useq serve`'s parts: the saved whole-lake check and the dataset groups."""

from __future__ import annotations

from datetime import UTC, datetime

from usequity import console
from usequity.diagnostics import verify
from usequity.market import REGISTRY


def test_a_saved_verify_is_the_console_report(tmp_path):
    assert console.report(tmp_path) is None
    found = verify.Verification(
        snapshot=7,
        tables=[],
        findings=[
            verify.as_finding(verify.Check("keys", "ok", "none twice")),
            verify.as_finding(verify.Check("ids", "fail", "1")),
        ],
        at=datetime(2026, 12, 14, 12, tzinfo=UTC),
    )
    verify.save(found, tmp_path)
    report = console.report(tmp_path)
    assert (report.snapshot, report.at, report.command) == (7, found.at, "useq check")
    assert [(c.name, c.state) for c in report.checks] == [("keys", "ok"), ("ids", "fail")]
    saved = verify.saved(tmp_path)
    assert saved["format"] == 2
    assert [item["severity"] for item in saved["findings"]] == ["info", "error"]
    (tmp_path / verify.REPORT).write_text("not json", encoding="utf-8")
    assert console.report(tmp_path) is None


def test_every_dataset_is_in_exactly_one_group():
    grouped = [name for names in console.GROUPS.values() for name in names]
    assert sorted(grouped) == sorted(REGISTRY.names())
