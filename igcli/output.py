"""Rich output helpers: tables, panels, JSON dumps."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable, Iterable
from typing import Any, Optional

from rich.console import Console
from rich.markup import escape as _rich_escape
from rich.table import Table

# IGCLI_CONSOLE_STDERR=1 redirects ALL console output to stderr — used by the
# MCP server, where stdout is the protocol channel and must stay clean.
_ALL_STDERR = os.environ.get("IGCLI_CONSOLE_STDERR", "").lower() in {"1", "true", "yes"}

console = Console(stderr=_ALL_STDERR)
err_console = Console(stderr=True)

MEDIA_TYPES = {1: "photo", 2: "video", 8: "album"}

# Agent/machine mode: emit compact JSON instead of rich output.
JSON_MODE = os.environ.get("IGCLI_JSON", "").lower() in {"1", "true", "yes"}
# Full mode: dump complete instagrapi models instead of slim schemas.
FULL_MODE = os.environ.get("IGCLI_FULL", "").lower() in {"1", "true", "yes"}


def esc(text: Any) -> str:
    """Escape untrusted text before passing to Rich with markup enabled."""
    return _rich_escape("" if text is None else str(text))


def _write_json(payload: Any, *, stderr: bool = False) -> None:
    """Write a single compact JSON line directly — never through Rich (which
    wraps at terminal width and parses [tags] as markup)."""
    stream = sys.stderr if (stderr or _ALL_STDERR) else sys.stdout
    stream.write(json.dumps(payload, default=str, indent=None, ensure_ascii=False) + "\n")
    stream.flush()


def set_json_mode(json_mode: bool, full_mode: bool) -> None:
    global JSON_MODE, FULL_MODE
    JSON_MODE = json_mode
    FULL_MODE = full_mode


def ok(msg: str) -> None:
    if JSON_MODE:
        _write_json({"ok": True, "message": msg})
    else:
        console.print(f"[green]✓[/green] {esc(msg)}")


def info(msg: str) -> None:
    # progress chatter — must not corrupt stdout in machine/JSON mode
    (err_console if JSON_MODE else console).print(msg, markup=False)


def err(msg: str) -> None:
    if JSON_MODE:
        _write_json({"ok": False, "error": msg}, stderr=True)
    else:
        err_console.print(f"[red]✗[/red] {esc(msg)}")


def warn(msg: str) -> None:
    if JSON_MODE:
        _write_json({"warning": msg}, stderr=True)
    else:
        err_console.print(f"[yellow]![/yellow] {esc(msg)}")


def to_dict(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    if hasattr(obj, "dict"):
        return obj.dict()
    if isinstance(obj, (list, tuple)):
        return [to_dict(o) for o in obj]
    if isinstance(obj, dict):
        return {k: to_dict(v) for k, v in obj.items()}
    return obj


# ---- slim serializers (token-efficient schemas for agents) ----


def _u(user) -> Optional[dict]:
    if user is None:
        return None
    return {"pk": str(user.pk), "username": getattr(user, "username", "")}


def slim_media(m) -> dict:
    return {
        "pk": str(m.pk),
        "code": m.code,
        "url": f"https://instagram.com/p/{m.code}/",
        "type": MEDIA_TYPES.get(getattr(m, "media_type", None), "?"),
        "product_type": getattr(m, "product_type", None),
        "user": _u(getattr(m, "user", None)),
        "caption": getattr(m, "caption_text", "") or "",
        "likes": getattr(m, "like_count", None),
        "comments": getattr(m, "comment_count", None),
        "views": getattr(m, "view_count", None),
        "taken_at": str(getattr(m, "taken_at", "")),
    }


def slim_user(u) -> dict:
    return {
        "pk": str(u.pk),
        "username": getattr(u, "username", ""),
        "full_name": getattr(u, "full_name", "") or "",
        "followers": getattr(u, "follower_count", None),
        "following": getattr(u, "following_count", None),
        "posts": getattr(u, "media_count", None),
        "private": getattr(u, "is_private", None),
        "verified": getattr(u, "is_verified", None),
        "bio": getattr(u, "biography", "") or "",
    }


def slim_story(s) -> dict:
    return {
        "pk": str(s.pk),
        "type": "video" if getattr(s, "media_type", 1) == 2 else "photo",
        "user": _u(getattr(s, "user", None)),
        "taken_at": str(getattr(s, "taken_at", "")),
        "media_url": str(getattr(s, "video_url", None) or getattr(s, "thumbnail_url", "") or ""),
    }


def slim_comment(c) -> dict:
    return {
        "pk": str(c.pk),
        "user": _u(getattr(c, "user", None)),
        "text": getattr(c, "text", ""),
        "likes": getattr(c, "like_count", None),
        "created_at": str(getattr(c, "created_at_utc", "")),
    }


def slim_thread(t) -> dict:
    last = t.messages[0] if getattr(t, "messages", None) else None
    return {
        "id": str(t.id),
        "title": getattr(t, "thread_title", "") or "",
        "users": [_u(u) for u in getattr(t, "users", [])],
        "last_message": {
            "text": getattr(last, "text", None),
            "item_type": getattr(last, "item_type", None),
            "timestamp": str(getattr(last, "timestamp", "")),
        }
        if last
        else None,
        "unread": getattr(t, "unread", None),
    }


def slim_message(m) -> dict:
    return {
        "id": str(m.id),
        "user_id": str(getattr(m, "user_id", "") or ""),
        "text": getattr(m, "text", None),
        "item_type": getattr(m, "item_type", None),
        "timestamp": str(getattr(m, "timestamp", "")),
    }


def want_json(as_json: bool) -> bool:
    global JSON_MODE
    if as_json:
        JSON_MODE = True
    return as_json or JSON_MODE


def _apply_slim(obj: Any, slim: Optional[Callable]) -> Any:
    if slim is None or FULL_MODE:
        return to_dict(obj)
    if isinstance(obj, (list, tuple)):
        return [slim(o) for o in obj]
    return slim(obj)


def dump_json(obj: Any, slim: Optional[Callable] = None) -> None:
    _write_json(_apply_slim(obj, slim))


def print_or_json(
    as_json: bool, obj: Any, render, slim: Optional[Callable] = None
) -> None:
    if want_json(as_json):
        dump_json(obj, slim=slim)
    else:
        render(obj)


def _caption_snippet(caption: str | None, width: int = 40) -> str:
    text = (caption or "").replace("\n", " ").strip()
    return text if len(text) <= width else text[: width - 1] + "…"


def media_table(medias: Iterable[Any]) -> None:
    table = Table("pk", "type", "user", "❤", "💬", "date", "caption", title_justify="left")
    for m in medias:
        table.add_row(
            str(getattr(m, "pk", "")),
            esc(MEDIA_TYPES.get(getattr(m, "media_type", None), str(getattr(m, "product_type", "") or "?"))),
            f"@{esc(getattr(getattr(m, 'user', None), 'username', ''))}",
            str(getattr(m, "like_count", "")),
            str(getattr(m, "comment_count", "")),
            str(getattr(m, "taken_at", ""))[:10],
            esc(_caption_snippet(getattr(m, "caption_text", ""))),
        )
    console.print(table)


def user_table(users: Iterable[Any]) -> None:
    table = Table("pk", "username", "name", "private", "verified")
    for u in users:
        table.add_row(
            str(getattr(u, "pk", "")),
            esc(getattr(u, "username", "")),
            esc(getattr(u, "full_name", "")),
            "🔒" if getattr(u, "is_private", False) else "",
            "✔" if getattr(u, "is_verified", False) else "",
        )
    console.print(table)


def story_table(stories: Iterable[Any]) -> None:
    table = Table("pk", "type", "user", "taken_at", "link")
    for s in stories:
        url = str(getattr(s, "video_url", None) or getattr(s, "thumbnail_url", "") or "")
        table.add_row(
            str(getattr(s, "pk", "")),
            "video" if getattr(s, "media_type", 1) == 2 else "photo",
            f"@{esc(getattr(getattr(s, 'user', None), 'username', ''))}",
            str(getattr(s, "taken_at", ""))[:16],
            esc(url),
        )
    console.print(table)
