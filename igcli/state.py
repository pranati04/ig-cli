"""Local JSON state files — the single owner of ~/.config/igcli/*.json state.

All automation state (post queue, DM sent-logs, follower snapshots) is
profile-aware: with `--profile work` / IGCLI_PROFILE=work, files gain a
`_work` suffix exactly like the session file, so accounts never share
automation state. The default profile keeps the original unsuffixed names
(backwards compatible).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import client
from .storage import file_lock, write_json


class StateCorruptError(RuntimeError):
    """Raised when an existing state file cannot be parsed as JSON."""


def state_path(name: str) -> Path:
    """Config-dir path for a named state file, isolated per profile.

    Reads client.CONFIG_DIR dynamically (rather than binding it at import
    time) so tests/launchers can redirect the config home after import.

    `name` is the stem without extension, e.g. "post_queue" or
    f"followers_{user}".
    """
    return client.CONFIG_DIR / f"{name}{client.profile_suffix()}.json"


def load_json(path: Path, default: Any = None) -> Any:
    """Read a JSON state file. Missing files return `default`; corrupt JSON raises
    StateCorruptError so automation never silently resets its sent-log."""
    if default is None:
        default = {}
    p = Path(path)
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text())
    except ValueError as e:
        raise StateCorruptError(
            f"Corrupt state file {p} ({e}). Fix or remove it before retrying."
        ) from e


def save_json(path: Path, data: Any) -> None:
    write_json(path, data)


def update_json(path: Path, change: Callable[[Any], Any], default: Any = None) -> Any:
    """Read, change and write a state file under a lock; returns the new value.

    Every writer goes through here, so two igcli processes never overwrite
    each other's changes. `change` may mutate its argument or return a new value.
    """
    p = Path(path)
    with file_lock(p.with_suffix(".mutex")):
        data = load_json(p, default)
        result = change(data)
        data = data if result is None else result
        write_json(p, data)
        return data


def load_state(name: str, default: Any = None) -> Any:
    return load_json(state_path(name), default)


def save_state(name: str, data: Any) -> None:
    save_json(state_path(name), data)
