import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[2]
ORDER = """
import pytest


def test_first():
    from usequity import cli  # the first import, in a test without the mark


@pytest.mark.failing_step
def test_second():
    from usequity import cli
    from usequity.steps import run

    assert cli.update is run.update
"""


def test_the_check_of_one_test_never_reaches_the_next(tmp_path):
    """A module first imported in a test would keep that test's wrapper of ``update``."""
    path = tmp_path / "test_order.py"
    path.write_text(ORDER)
    env = {key: value for key, value in os.environ.items() if key != "TEST_SHARD"}
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "conftest", "-p", "no:cacheprovider"]
        + ["-c", str(ROOT / "pyproject.toml"), "--basetemp", str(tmp_path / "base"), str(path)],
        cwd=tmp_path,
        env=env | {"PYTHONPATH": str(ROOT / "tests")},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "2 passed" in done.stdout
