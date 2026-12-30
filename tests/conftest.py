from __future__ import annotations

import os
from datetime import UTC, datetime, time, timedelta

import pytest

# Test jobs run against scratch lakes: they must not queue behind this user's real ones.
os.environ["EQUITYLAKE_BATCH_SLOT"] = "0"

from usequity import config
from usequity.config import CREDENTIALS_ENV


def pytest_collection_modifyitems(config, items):
    """``TEST_SHARD=2/4`` runs the second of four equal parts, so CI can split the suite."""
    shard = os.environ.get("TEST_SHARD")
    if not shard:
        return
    part, parts = (int(number) for number in shard.split("/"))
    if not 1 <= part <= parts:
        raise pytest.UsageError(f"TEST_SHARD={shard} is not a part of {parts}")
    others = [item for n, item in enumerate(items) if n % parts != part - 1]
    items[:] = items[part - 1 :: parts]
    config.hook.pytest_deselected(items=others)


def pytest_sessionfinish(session, exitstatus):
    """In CI a skipped test fails the run: nothing here may be quietly left out."""
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    if os.environ.get("CI") and exitstatus == 0 and reporter and reporter.stats.get("skipped"):
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


@pytest.fixture
def exclude_period():
    """Exclude a real planner cell during a scripted source read, then reopen it."""
    from contextlib import contextmanager

    from usequity.services.lost import mark_lost

    @contextmanager
    def exclude(lake, name, day):
        lag = 1 if lake.registry[name].coverage.grain == "session" else 150

        def change(withdraw):
            return mark_lost(
                lake,
                name,
                day,
                day,
                apply=True,
                reason="gone",
                withdraw=withdraw,
                now=datetime.combine(
                    day + timedelta(days=lag),
                    time.min,
                    tzinfo=UTC,
                ),
            )

        assert change(False).applied
        yield
        assert change(True).applied

    return exclude


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """A test that reaches for the network fails instead of asking a real source."""

    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to reach the network")

    monkeypatch.setattr("urllib.request.urlopen", refuse)


@pytest.fixture(autouse=True)
def commands_run_directly(monkeypatch):
    """Commands run in the test's process, outside the lake's job queue.

    The queue's own tests (`tests/schedule/test_jobs.py`) take this away.
    """
    from usequity.jobs import DIRECT_ENV, JOB_ENV

    monkeypatch.setenv(DIRECT_ENV, "1")
    monkeypatch.delenv(JOB_ENV, raising=False)


@pytest.fixture(autouse=True)
def no_configured_sources(monkeypatch, tmp_path):
    """No test reads the developer's credentials or reaches a real source."""
    monkeypatch.setenv(CREDENTIALS_ENV, str(tmp_path / "no-credentials.toml"))
    monkeypatch.setattr(config, "LEGACY_SOURCES", tmp_path / "no-legacy-sources.toml")
    for variable in (
        "APCA_API_KEY_ID",
        "APCA_API_SECRET_KEY",
        "MASSIVE_API_KEY",
        "SEC_USER_AGENT",
        "OPENFIGI_API_KEY",
    ):
        monkeypatch.delenv(variable, raising=False)


@pytest.fixture(autouse=True)
def treasury_offline(monkeypatch):
    """The Treasury needs no key, so every sync asks it; a test sync reads no curve.

    ``tests/datasets/test_treasury_rates.py`` tests the refresh itself.
    """
    import usequity.steps.run as module

    monkeypatch.setattr(module, "_refresh_rates", lambda *args, **kwargs: None)


@pytest.fixture(autouse=True)
def fred_offline(monkeypatch):
    """FRED needs no key either; a test sync reads no macro CSVs.

    ``tests/datasets/test_macro_indicators.py`` tests the refresh itself.
    """
    import usequity.steps.run as module

    monkeypatch.setattr(module, "_refresh_macro", lambda *args, **kwargs: None)


@pytest.fixture(autouse=True)
def finra_offline(monkeypatch):
    """FINRA needs no key either; a test sync reads no short volume or interest.

    ``tests/datasets/test_short_selling.py`` tests the refreshes themselves.
    """
    import usequity.steps.run as module

    monkeypatch.setattr(module, "_refresh_short_volume", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "_refresh_short_interest", lambda *args, **kwargs: None)


@pytest.fixture(autouse=True)
def no_failed_steps(monkeypatch, request):
    """An update in a test never hides a failed step behind the numbers it asserts.

    A test that means to fail a step says so with ``@pytest.mark.failing_step``.
    """
    import sys

    import usequity.cli  # noqa: F401 - first loaded in a test, it would keep that test's check
    import usequity.steps.run as module

    real = module.update
    allowed = request.node.get_closest_marker("failing_step") is not None

    def checked(*args, **kwargs):
        report = real(*args, **kwargs)
        assert allowed or report.failures == [], "\n".join(report.failures)
        return report

    for loaded in list(sys.modules.values()):
        if getattr(loaded, "update", None) is real:
            monkeypatch.setattr(loaded, "update", checked)
