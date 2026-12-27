"""Manage the optional local monitor independently of the data writer."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, date, datetime
from pathlib import Path

from usequity.monitor.service import DIRECTORY, EXIT, interpreter_error, owed, tick, timer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("command", choices=["install", "tick", "status", "remove"])
    parser.add_argument(
        "--since",
        type=date.fromisoformat,
        help="First trading date to check (required for install and tick)",
    )
    args = parser.parse_args()
    root = args.root.resolve()
    if not (root / "catalog.sqlite").is_file():
        parser.error("an existing lake is required")
    folder = root / DIRECTORY
    now = datetime.now(UTC)
    since = args.since
    if args.command in ("tick", "install") and since is None:
        parser.error("--since is required")
    if args.command == "tick":
        view = tick(root, since, now)
        if view:
            print(json.dumps(view))
            return EXIT[view["status"]]
        return 0
    task = timer(root, since or now.date())
    interpreter = task.argv[0]
    if args.command == "install":
        if error := interpreter_error(interpreter):
            parser.error(error)
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        task.install()
    elif installed := task.installed_argv():
        interpreter = installed[0]
        since = date.fromisoformat(installed[-1])
        task = timer(root, since)
    if args.command == "remove":
        task.remove()
        return 0
    state = task.observe()
    if state.get("installed") and (error := interpreter_error(interpreter)):
        state["interpreter_error"] = error
    latest = folder / "latest.json"
    view = json.loads(latest.read_bytes()) if latest.exists() else None
    missing = (
        [str(s.day) for s in owed(since, now) if not (folder / f"{s.day}.json").exists()]
        if since
        else []
    )
    print(
        json.dumps(dict(timer=state, latest=view, outstanding=missing, since=str(since)), indent=2)
    )
    if state.get("interpreter_error") or not all(
        state.get(key) for key in ("active", "owned", "matches")
    ):
        return 2
    if args.command == "install":
        return 0
    return 2 if missing or not view else EXIT[view["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
