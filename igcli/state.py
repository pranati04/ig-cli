"""Local JSON state files — the single owner of ~/.config/igcli/*.json state.

All automation state (post queue, DM sent-logs, follower snapshots) is
profile-aware: with `--profile work` / IGCLI_PROFILE=work, files gain a
`_work` suffix exactly like the session file, so accounts never share
automation state. The default profile keeps the original unsuffixed names
(backwards compatible).
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from . import client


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
    """Atomically write JSON with 0600 permissions (temp file + os.replace)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{p.name}.", suffix=".tmp", dir=p.parent)
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, p)
        if not hasattr(os, "fchmod"):
            os.chmod(p, 0o600)
    except Exception:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise


def load_state(name: str, default: Any = None) -> Any:
    return load_json(state_path(name), default)


def save_state(name: str, data: Any) -> None:
    save_json(state_path(name), data)
