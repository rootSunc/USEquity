"""Network deferral and retry of daily updates, with no external requests."""

import json
import socket
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, time, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from usequity import health, schedule
from usequity.schedule import daily_network as net

NOW = datetime(2026, 12, 23, 11, 30, tzinfo=UTC)
AT = time(6, 30)


@pytest.fixture()
def root(tmp_path, monkeypatch):
    (tmp_path / "catalog.sqlite").touch()
    monkeypatch.setattr(net, "_asleep", lambda: False)
    monkeypatch.setattr(
        net.access,
        "assignments",
        lambda path: [SimpleNamespace(source="sec"), SimpleNamespace(source=None)],
    )
    monkeypatch.setattr(net.socket, "getaddrinfo", lambda *a, **kw: [1])
    return tmp_path


def state(root):
    return json.loads((root / schedule.CLAIMS).read_bytes())


def tick(root, n):
    return schedule.claim(root, AT, NOW + timedelta(minutes=n))


def test_lid_and_total_dns_loss_defer_without_consuming_the_day(root, monkeypatch):
    probe = Mock(side_effect=socket.gaierror(-2, "lookup failed"))
    monkeypatch.setattr(net.socket, "getaddrinfo", probe)
    monkeypatch.setattr(net, "_asleep", lambda: True)
    assert tick(root, 0) is None and state(root)["waiting"]["lid"]
    probe.assert_not_called()
    monkeypatch.setattr(net, "_asleep", lambda: False)
    assert tick(root, 6) is None and "update" not in state(root)
    assert set(state(root)["waiting"]["unresolved"]) == set(net.HOSTS["sec"])
    probe.side_effect = None
    probe.return_value = [1]
    assert tick(root, 7) == NOW.date()
    assert state(root) == {"update": "2026-12-23", "attempt": 1}
    probe.reset_mock()
    assert tick(root, 8) is None
    probe.assert_not_called()


def test_grace_does_not_starve_healthy_sources(root, monkeypatch):
    monkeypatch.setattr(net, "_unresolved", lambda hosts: {"data.sec.gov"})
    assert tick(root, 0) is None
    assert tick(root, 4) is None
    assert tick(root, 5) == NOW.date()


def test_retry_retains_claim_and_is_bounded_even_for_concurrent_ticks(root, monkeypatch):
    monkeypatch.setattr(net.sys, "platform", "linux")
    assert tick(root, 0) == NOW.date()
    failure = health.Report(
        failures=["sec: URLError: [Errno 8] nodename nor servname provided, or not known"]
    )
    for minute, delay in [(0, 10), (10, 30), (40, None)]:
        with net.worker(NOW.date()):
            net.retry(root / schedule.CLAIMS, 3, failure, now=NOW + timedelta(minutes=minute))
        assert state(root)["update"] == "2026-12-23"
        if delay:
            assert tick(root, minute + delay - 1) is None
            with ThreadPoolExecutor(4) as pool:
                results = list(pool.map(lambda _, n=minute + delay: tick(root, n), range(4)))
            assert results.count(NOW.date()) == 1
    assert "retry_at" not in state(root)
    assert tick(root, 100) is None
    assert tick(root, 24 * 60) == (NOW + timedelta(days=1)).date()
    assert state(root)["attempt"] == 1


def test_manual_success_http_error_and_stale_worker_do_not_retry(root, monkeypatch):
    monkeypatch.setattr(net.sys, "platform", "linux")
    assert tick(root, 0)
    path = root / schedule.CLAIMS
    err = health.Report(notes=["bars: Temporary failure in name resolution"])
    net.retry(path, 2, err, now=NOW)
    with net.worker(NOW.date()):
        net.retry(path, 0, err, now=NOW)
        net.retry(path, 3, health.Report(failures=["HTTP 403"]), now=NOW)
    assert tick(root, 60) is None
    assert tick(root, 24 * 60)
    with net.worker(NOW.date()):
        net.retry(path, 2, err, now=NOW)
    assert "retry_at" not in state(root)


def test_daily_worker_releases_idle_assertion_on_error(monkeypatch):
    monkeypatch.setattr(net.sys, "platform", "darwin")
    child = Mock()
    start = Mock(return_value=child)
    monkeypatch.setattr(net.subprocess, "Popen", start)
    with net.worker(None):
        start.assert_not_called()
    with pytest.raises(ValueError), net.worker(NOW.date()):
        raise ValueError("interrupted")
    assert start.call_args.args[0][1:3] == ["-i", "-w"]
    child.terminate.assert_called_once()
    child.wait.assert_called_once()


def test_docked_laptop_and_unavailable_power_query(monkeypatch):
    monkeypatch.setattr(net.sys, "platform", "darwin")
    result = SimpleNamespace(
        stdout=b'"AppleClamshellState" = Yes\n"AppleClamshellCausesSleep" = No'
    )
    probe = Mock(return_value=result)
    monkeypatch.setattr(net.subprocess, "run", probe)
    assert not net._asleep()
    result.stdout = result.stdout.replace(b"No", b"Yes")
    assert net._asleep()
    probe.side_effect = OSError()
    assert not net._asleep()


def test_lookup_timeout_does_not_claim(root, monkeypatch):
    import threading

    gate = threading.Event()
    monkeypatch.setattr(net.socket, "getaddrinfo", lambda *a, **kw: gate.wait(timeout=2))
    monkeypatch.setattr(net, "PROBE_SECONDS", 0.01)
    try:
        assert tick(root, 0) is None
    finally:
        gate.set()
    assert "update" not in state(root)
