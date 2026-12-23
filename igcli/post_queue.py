"""The local post queue. Every change goes through a locked read-modify-write,
so adding a post while `queue-run` is uploading never loses either change."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import datetime
from pathlib import Path
from typing import Any

from .state import load_json, state_path, update_json
from .storage import file_lock


def _path() -> Path:
    return state_path("post_queue")


def load() -> list[dict]:
    return load_json(_path(), [])


def update(change: Callable[[list[dict]], Any]) -> list[dict]:
    def with_ids(items: list[dict]) -> Any:
        for item in items:
            item.setdefault("id", uuid.uuid4().hex[:8])
        return change(items)

    return update_json(_path(), with_ids, [])


def patch(item_id: str, **fields: Any) -> None:
    """Change one item. Items are found by id, because indexes shift when
    another process adds or removes items."""

    def change(items: list[dict]) -> None:
        for item in items:
            if item["id"] == item_id:
                item.update(fields)

    update(change)


def run_lock() -> AbstractContextManager[bool]:
    """Held for a whole queue-run, so overlapping cron runs never double-post."""
    return file_lock(_path().with_suffix(".lock"), blocking=False)


def is_due(item: dict, max_attempts: int = 3) -> bool:
    if item.get("done") or item.get("status") in {"in_progress", "interrupted"}:
        return False
    if max_attempts > 0 and item.get("attempts", 0) >= max_attempts:
        return False
    try:
        return datetime.fromisoformat(item["at"]).replace(tzinfo=None) <= datetime.now()
    except (KeyError, ValueError):
        return False


def status(item: dict, run_active: bool) -> str:
    """done | running | interrupted | failed | due | waiting"""
    if item.get("done"):
        return "done"
    if item.get("status") == "in_progress":
        return "running" if run_active else "interrupted"
    if item.get("status") in {"failed", "interrupted"}:
        return item["status"]
    return "due" if is_due(item) else "waiting"
