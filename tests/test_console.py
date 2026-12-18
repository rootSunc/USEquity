"""`usequity serve`'s parts: the saved whole-lake check and the dataset groups."""

from __future__ import annotations

from datetime import UTC, datetime

from usequity import console, verify
from usequity.market import REGISTRY


def test_a_saved_verify_is_the_console_report(tmp_path):
    assert console.report(tmp_path) is None
    found = verify.Verification(
        snapshot=7,
        tables=[],
        checks=[verify.Check("keys", "ok", "none twice"), verify.Check("ids", "fail", "1")],
        at=datetime(2026, 12, 14, 12, tzinfo=UTC),
    )
    verify.save(found, tmp_path)
    report = console.report(tmp_path)
    assert (report.snapshot, report.at, report.command) == (7, found.at, "usequity verify")
    assert [(c.name, c.state) for c in report.checks] == [("keys", "ok"), ("ids", "fail")]
    (tmp_path / verify.REPORT).write_text("not json", encoding="utf-8")
    assert console.report(tmp_path) is None


def test_every_dataset_is_in_exactly_one_group():
    grouped = [name for names in console.GROUPS.values() for name in names]
    assert sorted(grouped) == sorted(REGISTRY.names())
