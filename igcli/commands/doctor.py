"""`ig doctor` — check the local setup and explain how to fix what is wrong."""

from __future__ import annotations

import json
import os
import platform
import stat
from importlib import metadata, util

import typer

from .. import client, output, post_queue
from ..client import friendly_errors, get_client, read_only
from ..errors import describe
from ..output import console, dump_json, esc


def _version(package: str) -> str:
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return "not installed"


def _check_session() -> tuple[str, str]:
    path = client.SESSION_FILE()
    if not path.exists():
        return "fail", "Not logged in. Run `ig auth login`."
    if os.name == "posix" and stat.S_IMODE(path.stat().st_mode) & 0o077:
        return "fail", f"Other users can read {path}. Run `chmod 600 {path}`."
    username = client.session_meta().get("username") or "unknown user"
    return "ok", f"@{username} ({path})"


def _check_state_files() -> tuple[str, str]:
    broken = []
    for path in sorted(client.CONFIG_DIR.glob("*.json")):
        try:
            json.loads(path.read_text())
        except (ValueError, OSError):
            broken.append(path.name)
    if broken:
        return "fail", f"Unreadable: {', '.join(broken)} in {client.CONFIG_DIR}. Fix or remove them."
    return "ok", str(client.CONFIG_DIR)


def _check_queue() -> tuple[str, str]:
    items = post_queue.load()
    with post_queue.run_lock() as idle:
        states = [post_queue.status(i, run_active=not idle) for i in items]
    stuck = [f"[{n}] {s}" for n, s in enumerate(states) if s in {"failed", "interrupted"}]
    if stuck:
        return "warn", f"Needs attention: {', '.join(stuck)}. See `ig post queue`."
    due = states.count("due")
    if due:
        return "warn", f"{due} post(s) are due. Is `ig post queue-run` in your crontab?"
    return "ok", f"{states.count('waiting')} waiting, {states.count('done')} done"


def _check_music() -> tuple[str, str]:
    if util.find_spec("moviepy"):
        return "ok", "moviepy is installed"
    return "warn", 'Optional: --music on stories needs `pip install "igcli[music]"` and moviepy (see README).'


def _check_online() -> tuple[str, str]:
    account = get_client().account_info()
    return "ok", f"Instagram accepts the session (@{account.username})"


@friendly_errors
@read_only()
def doctor(
    online: bool = typer.Option(False, "--online", help="Also ask Instagram whether the session still works"),
    as_json: bool = typer.Option(False, "--json", help="Raw JSON output"),
):
    """Check the setup: session, permissions, state files, queue, optional parts."""
    checks = {
        "session": _check_session,
        "state files": _check_state_files,
        "post queue": _check_queue,
        "music": _check_music,
    }
    if online:
        checks["instagram"] = _check_online
    results = [{
        "check": "versions", "status": "ok",
        "detail": f"igcli {_version('igcli')}, instagrapi {_version('instagrapi')}, Python {platform.python_version()}",
    }]
    for name, check in checks.items():
        try:
            status, detail = check()
        except Exception as e:
            status, detail = "fail", describe(e).message
        results.append({"check": name, "status": status, "detail": detail})
    if output.want_json(as_json):
        dump_json(results)
    else:
        marks = {"ok": "[green]✓[/green]", "warn": "[yellow]![/yellow]", "fail": "[red]✗[/red]"}
        for r in results:
            console.print(f"{marks[r['status']]} {r['check']:12} {esc(r['detail'])}")
    if any(r["status"] == "fail" for r in results):
        raise typer.Exit(1)
