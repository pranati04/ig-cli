"""Local JSON state files — the single owner of ~/.config/igcli/*.json state.

All automation state (post queue, DM sent-logs, follower snapshots) is
profile-aware: with `--profile work` / IGCLI_PROFILE=work, files gain a
`_work` suffix exactly like the session file, so accounts never share
automation state. The default profile keeps the original unsuffixed names
(backwards compatible).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import client


def state_path(name: str) -> Path:
    """Config-dir path for a named state file, isolated per profile.

    Reads client.CONFIG_DIR dynamically (rather than binding it at import
    time) so tests/launchers can redirect the config home after import.

    `name` is the stem without extension, e.g. "post_queue" or
    f"followers_{user}".
    """
    return client.CONFIG_DIR / f"{name}{client.profile_suffix()}.json"


def load_json(path: Path, default: Any = None) -> Any:
    """Tolerant JSON read — missing/corrupt files yield `default`."""
    if default is None:
        default = {}
    try:
        return json.loads(Path(path).read_text())
    except (ValueError, OSError):
        return default


def save_json(path: Path, data: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2))


def load_state(name: str, default: Any = None) -> Any:
    return load_json(state_path(name), default)


def save_state(name: str, data: Any) -> None:
    save_json(state_path(name), data)
