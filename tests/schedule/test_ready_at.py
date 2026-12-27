"""Covered datasets declare the current 06:30 New York ask time; the schedule stays there."""

from __future__ import annotations

from dataclasses import replace
from datetime import time

from usequity.market import REGISTRY
from usequity.schedule import DEFAULT_AT

READY_AT = time(6, 30)


def test_every_covered_dataset_declares_the_current_ask_time():
    missing = [
        spec.name for spec in REGISTRY if spec.coverage is not None and spec.ready_at != READY_AT
    ]
    assert missing == []


def test_datasets_the_planner_leaves_alone_do_not_declare_ready_at():
    declared = [
        spec.name for spec in REGISTRY if spec.coverage is None and spec.ready_at is not None
    ]
    assert declared == []


def test_the_daily_schedule_still_runs_at_the_declared_ask_time():
    assert DEFAULT_AT == READY_AT


def test_ready_at_is_not_part_of_the_contract_fingerprint():
    bars = REGISTRY["daily_bars"]
    assert replace(bars, ready_at=None).contract_fingerprint == bars.contract_fingerprint
