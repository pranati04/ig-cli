"""igcli as an MCP server — Instagram tools for AI agents.

Typed tools wrap the common operations. Both the CLI and these tools call
the same implementations in `igcli.ops` / `igcli.util` — there is no
duplicated business logic here. A generic `ig` tool escapes to any CLI
command for everything else.

Run:
    ig-mcp                    # stdio transport (MCP clients)

Session: uses the same ~/.config/igcli/session.json as the CLI —
`ig auth login` first. IGCLI_HOME / IGCLI_PROFILE honored.
"""

from __future__ import annotations

# stdout is the MCP protocol channel — all console output must go to stderr.
# This env var must be set BEFORE any igcli module is imported (output.py
# reads it at import time).
import os

os.environ.setdefault("IGCLI_CONSOLE_STDERR", "1")

import contextlib
import io
import json
import shlex
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from typing import Optional

from mcp.server.mcpserver import MCPServer

from .client import IgClient, NotLoggedInError, load_client, persist_session
from .ops import explore_medias, share_media_via_dm, story_pks_for, timeline_medias
from .ops import search_users as search_users_op
from .output import slim_comment, slim_media, slim_message, slim_story, slim_thread, slim_user
from .util import download_media, resolve_media_id, resolve_media_pk, resolve_user_id

server = MCPServer("igcli", instructions=(
    "Instagram via igcli. Refs: posts accept URL/shortcode/pk; users accept "
    "username or 'me'. Every tool returns compact JSON. Use `ig` tool for "
    "commands not wrapped here. Watch Instagram rate limits on bulk writes."
))


def _cl() -> IgClient:
    try:
        return load_client()
    except NotLoggedInError as e:
        raise RuntimeError(str(e))


def _err(fn):
    try:
        return {"ok": True, "data": fn()}
    except Exception as e:
        return {"ok": False, "error": str(e)[:300]}


# ---- auth ----

@server.tool()
def auth_status() -> dict:
    """Check the saved Instagram session (logged-in user or error)."""
    def go():
        cl = _cl()
        u = cl.account_info()
        return {"user": slim_user(u)}
    return _err(go)


# ---- feed / discovery ----

@server.tool()
def feed_timeline(count: int = 10) -> dict:
    """Your home feed."""
    def go():
        cl = _cl()
        ms = timeline_medias(cl, count)
        persist_session(cl)
        return {"media": [slim_media(m) for m in ms]}
    return _err(go)


@server.tool()
def feed_user(username: str = "me", count: int = 20) -> dict:
    """A user's grid posts."""
    def go():
        cl = _cl()
        ms = cl.user_medias(resolve_user_id(cl, username), amount=count)
        persist_session(cl)
        return {"media": [slim_media(m) for m in ms]}
    return _err(go)


@server.tool()
def feed_reels(username: str = "me", count: int = 20) -> dict:
    """A user's reels."""
    def go():
        cl = _cl()
        ms = cl.user_clips(resolve_user_id(cl, username), amount=count)
        persist_session(cl)
        return {"media": [slim_media(m) for m in ms]}
    return _err(go)


@server.tool()
def feed_reels_explore(count: int = 10) -> dict:
    """Recommended reels (reels-tab feed)."""
    def go():
        cl = _cl()
        ms = cl.explore_reels(amount=count)
        persist_session(cl)
        return {"media": [slim_media(m) for m in ms]}
    return _err(go)


@server.tool()
def feed_explore(count: int = 12) -> dict:
    """Explore page posts."""
    def go():
        cl = _cl()
        ms = explore_medias(cl, count)
        persist_session(cl)
        return {"media": [slim_media(m) for m in ms]}
    return _err(go)


# ---- media ----

@server.tool()
def media_info(ref: str) -> dict:
    """Post details (likes, comments, caption, URLs). ref = URL/shortcode/pk."""
    def go():
        cl = _cl()
        m = cl.media_info(resolve_media_pk(cl, ref))
        persist_session(cl)
        return {"media": slim_media(m)}
    return _err(go)


def _batch(items: list[str], fn, key: str) -> dict:
    """Run a per-target write op and preserve partial-success info on failure."""
    done, failed = [], []
    for item in items:
        try:
            done.append(fn(item))
        except Exception as e:
            failed.append({"target": item, "error": str(e)})
    out: dict = {key: done}
    if failed:
        out["failed"] = failed
    return out


@server.tool()
def media_like(refs: list[str]) -> dict:
    """Like post(s). Reports partial success under 'liked' / 'failed'."""
    def go():
        cl = _cl()
        res = _batch(refs, lambda r: (mid := str(resolve_media_id(cl, r)), cl.media_like(mid))[0], "liked")
        persist_session(cl)
        if not res["liked"] and res.get("failed"):
            raise RuntimeError(res["failed"][0]["error"])
        return res
    return _err(go)


@server.tool()
def media_unlike(refs: list[str]) -> dict:
    """Unlike post(s). Reports partial success under 'unliked' / 'failed'."""
    def go():
        cl = _cl()
        res = _batch(refs, lambda r: (mid := str(resolve_media_id(cl, r)), cl.media_unlike(mid))[0], "unliked")
        persist_session(cl)
        if not res["unliked"] and res.get("failed"):
            raise RuntimeError(res["failed"][0]["error"])
        return res
    return _err(go)


@server.tool()
def media_comment(ref: str, text: str, reply_to: Optional[int] = None) -> dict:
    """Comment on a post (optionally as a reply to comment pk)."""
    def go():
        cl = _cl()
        c = cl.media_comment(resolve_media_id(cl, ref), text, replied_to_comment_id=reply_to)
        persist_session(cl)
        return {"comment_id": str(c.pk)}
    return _err(go)


@server.tool()
def media_comments(ref: str, count: int = 20) -> dict:
    """List comments on a post."""
    def go():
        cl = _cl()
        cs = cl.media_comments(resolve_media_id(cl, ref), amount=count)
        persist_session(cl)
        return {"comments": [slim_comment(c) for c in cs]}
    return _err(go)


@server.tool()
def media_download(ref: str, out_dir: str = "./ig-dl") -> dict:
    """Download photo/video/reel/album to a folder."""
    def go():
        cl = _cl()
        m = cl.media_info(resolve_media_pk(cl, ref))
        paths = download_media(cl, m, Path(out_dir))
        persist_session(cl)
        return {"files": [str(p) for p in paths]}
    return _err(go)


@server.tool()
def media_share(ref: str, to: list[str]) -> dict:
    """Share a post via DM to users."""
    def go():
        cl = _cl()
        sent = share_media_via_dm(cl, ref, to)
        persist_session(cl)
        return {"shared_with": sent}
    return _err(go)


# ---- story ----

@server.tool()
def story_list(username: str) -> dict:
    """A user's active stories."""
    def go():
        cl = _cl()
        ss = cl.user_stories(resolve_user_id(cl, username))
        persist_session(cl)
        return {"stories": [slim_story(s) for s in ss]}
    return _err(go)


@server.tool()
def story_like(username: str) -> dict:
    """Like ALL of a user's active stories."""
    def go():
        cl = _cl()
        pks = story_pks_for(cl, username)
        n = sum(1 for p in pks if cl.story_like(p))
        persist_session(cl)
        return {"liked": n}
    return _err(go)


@server.tool()
def story_share(username: str, to: list[str]) -> dict:
    """Share a user's latest story via DM."""
    def go():
        cl = _cl()
        pks = story_pks_for(cl, username, all_stories=False)
        if not pks:
            raise RuntimeError(f"No active stories for {username}")
        # batch multi-user story share is broken upstream (403) — per-recipient
        shared_with, failed = [], []
        for u in to:
            try:
                cl.direct_story_share(pks[0], user_ids=[resolve_user_id(cl, u)])
                shared_with.append(u)
            except Exception:
                failed.append(u)
        persist_session(cl)
        if not shared_with:
            raise RuntimeError("All shares failed — story may not be reshareable")
        out = {"shared_with": shared_with}
        if failed:
            out["failed"] = failed
        return out
    return _err(go)


# ---- user ----

@server.tool()
def user_info(username: str = "me") -> dict:
    """Profile info + follower counts."""
    def go():
        cl = _cl()
        u = cl.user_info(resolve_user_id(cl, username))
        persist_session(cl)
        return {"user": slim_user(u)}
    return _err(go)


@server.tool()
def user_follow(usernames: list[str]) -> dict:
    """Follow user(s). Reports partial success under 'followed' / 'failed'."""
    def go():
        cl = _cl()
        res = _batch(usernames, lambda n: (cl.user_follow(resolve_user_id(cl, n)), n)[1], "followed")
        persist_session(cl)
        if not res["followed"] and res.get("failed"):
            raise RuntimeError(res["failed"][0]["error"])
        return res
    return _err(go)


@server.tool()
def user_unfollow(usernames: list[str]) -> dict:
    """Unfollow user(s). Reports partial success under 'unfollowed' / 'failed'."""
    def go():
        cl = _cl()
        res = _batch(usernames, lambda n: (cl.user_unfollow(resolve_user_id(cl, n)), n)[1], "unfollowed")
        persist_session(cl)
        if not res["unfollowed"] and res.get("failed"):
            raise RuntimeError(res["failed"][0]["error"])
        return res
    return _err(go)


# ---- dm ----

@server.tool()
def dm_threads(count: int = 10) -> dict:
    """Inbox threads."""
    def go():
        cl = _cl()
        ts = cl.direct_threads(amount=count)
        persist_session(cl)
        return {"threads": [slim_thread(t) for t in ts]}
    return _err(go)


@server.tool()
def dm_send(text: str, to: list[str]) -> dict:
    """Send a DM. Multiple 'to' users = one GROUP thread."""
    def go():
        cl = _cl()
        uids = [resolve_user_id(cl, u) for u in to]
        msg = cl.direct_send(text, user_ids=uids)
        persist_session(cl)
        return {"message_id": str(msg.id), "to": to}
    return _err(go)


@server.tool()
def dm_read(thread_id: str, count: int = 10) -> dict:
    """Read messages from a thread."""
    def go():
        cl = _cl()
        t = cl.direct_thread(int(thread_id), amount=count)
        persist_session(cl)
        return {"items": [slim_message(m) for m in (t.messages or [])]}
    return _err(go)


# ---- search ----

@server.tool()
def search_users(query: str) -> dict:
    """Search users (falls back to web endpoint)."""
    def go():
        cl = _cl()
        r = search_users_op(cl, query)
        persist_session(cl)
        return {"users": [slim_user(u) for u in r]}
    return _err(go)


# ---- generic escape hatch ----

def _parse_json_stream(blob: str):
    """Parse stdout/stderr that is either one JSON doc or newline-delimited JSON."""
    try:
        return json.loads(blob)
    except ValueError:
        pass
    lines = [ln for ln in blob.splitlines() if ln.strip()]
    if lines:
        try:
            items = [json.loads(ln) for ln in lines]
        except ValueError:
            return None
        if len(items) == 1:
            return items[0]
        return {"ok": all(i.get("ok", True) for i in items if isinstance(i, dict)), "results": items}
    return None


_READ_ONLY_TOP = {"agent-guide", "--help", "-h", "--version"}
_READ_ONLY_COMMANDS: dict[str, set[str]] = {
    "auth": {"status"},
    "account": {"info", "security"},
    "feed": {"timeline", "user", "reels", "liked", "saved", "collections", "explore", "reels-explore"},
    "story": {"tray", "list", "view", "viewers"},
    "dm": {"threads", "read", "pending", "search"},
    "user": {"info", "followers", "following", "requests", "highlights", "friendship", "pinned", "unfollowers"},
    "media": {"info", "view", "comments", "likers"},
    "search": {"users", "hashtags", "top", "places", "hashtag", "reels", "tag"},
    "activity": {"list"},
    "post": {"queue"},
}


@lru_cache(maxsize=1)
def _cli_command():
    """Build the Click command tree without running any CLI callback."""
    from typer.main import get_command

    from .cli import app

    return get_command(app)


def _resolve_cli_command(parts: list[str]) -> tuple[list[str], bool] | None:
    """Resolve args with Click's parser, returning (command path, exited safely).

    This mirrors Click/Typer parsing closely enough for the gate to distinguish
    a real eager ``--help`` from a token consumed as an option value or placed
    after ``--``. Command callbacks are never invoked. Parse errors fail closed.
    """
    args = list(parts)
    path: list[str] = []
    try:
        command = _cli_command()
        ctx = command.make_context("ig", args)
        while hasattr(command, "commands"):
            protected = getattr(ctx, "_protected_args", [])
            if not protected:
                return path, False
            group_args = [*protected, *ctx.args]
            cmd_name, subcommand, subargs = command.resolve_command(ctx, group_args)
            if subcommand is None or cmd_name is None:
                return None
            path.append(cmd_name)
            command = subcommand
            args = list(subargs)
            ctx = command.make_context(cmd_name, args, parent=ctx)
        return path, False
    except Exception as exc:
        # Click's help uses an Exit(0) exception during parsing. Treat only
        # that parser-driven clean exit as safe; every other parse outcome fails closed.
        if type(exc).__name__ == "Exit" and getattr(exc, "exit_code", None) == 0:
            return path, True
        return None


def _is_read_only_command(parts: list[str]) -> bool:
    """Return True if parsed CLI args represent a read-only / help command."""
    # Click renders help/parse output while parsing; keep it out of the MCP
    # stdio protocol stream. Resolution only needs the exception/result.
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        resolved = _resolve_cli_command(parts)
    if resolved is None:
        return False
    path, exited_safely = resolved
    if exited_safely or not path:
        return True
    if len(path) == 1:
        return path[0] in _READ_ONLY_TOP
    return len(path) >= 2 and path[1] in _READ_ONLY_COMMANDS.get(path[0], set())


@server.tool()
def ig(command: str) -> dict:
    """Run an igcli command, e.g. 'feed explore -n 5' or 'user unfollowers'.
    Runs with --json; returns parsed JSON (single doc or NDJSON stream).
    Read-only commands are allowed by default; set IGCLI_MCP_ALLOW_WRITES=1
    to allow write/mutating commands."""
    try:
        parts = shlex.split(command)
    except ValueError as e:
        return {"ok": False, "error": f"could not parse command: {e}"}
    if not parts:
        return {"ok": False, "error": "empty command"}
    allow_writes = os.environ.get("IGCLI_MCP_ALLOW_WRITES", "").lower() in {"1", "true", "yes"}
    if not allow_writes and not _is_read_only_command(parts):
        return {
            "ok": False,
            "error": (
                "Write commands are disabled in the MCP ig() tool by default to guard against "
                "prompt injection. Set IGCLI_MCP_ALLOW_WRITES=1 to enable."
            ),
        }
    args = [sys.executable, "-m", "igcli", "--json", *parts]
    r = subprocess.run(
        args,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=300,
    )
    out = r.stdout.strip()
    err = r.stderr.strip()
    for blob in (out, err):
        if blob:
            parsed = _parse_json_stream(blob)
            if parsed is not None:
                return parsed
    if r.returncode != 0:
        return {"ok": False, "error": (err or out)[:500]}
    return {"ok": True, "data": out}


def main() -> None:
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
