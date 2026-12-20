"""What usequity promises its users: every `usequity` command and option, and the package's names.

Removing or renaming any of it breaks someone's scripts, so it is a deliberate
change: regenerate the snapshot and say so in the release notes.

    python tests/arch/test_public_surface.py > tests/arch/public_surface.txt
"""

from __future__ import annotations

from pathlib import Path

from equitylake_core.app.cli import public_surface

SNAPSHOT = Path(__file__).with_name("public_surface.txt")
MODULES = ("usequity",)


def current() -> list[str]:
    from usequity.cli import cli

    return public_surface(cli, "usequity", MODULES)


def test_the_public_surface_matches_its_snapshot():
    pinned = SNAPSHOT.read_text(encoding="utf-8").splitlines()
    now = current()
    added, removed = sorted(set(now) - set(pinned)), sorted(set(pinned) - set(now))
    assert not added and not removed, (
        f"usequity's public surface changed (added {added}, removed {removed}); if that is "
        "meant, regenerate public_surface.txt (see this module's docstring)"
    )


if __name__ == "__main__":
    print("\n".join(current()))
