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

import json
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from .client import load_client, persist_session
from .errors import describe, is_account_stop
from .igclient import IgClient
from .ops import explore_medias, share_media_via_dm, story_pks_for, timeline_medias
from .ops import search_users as search_users_op
from .output import slim_comment, slim_media, slim_message, slim_story, slim_thread, slim_user
from .util import download_media, resolve_media_id, resolve_media_pk, resolve_user_id

_TRUE = {"1", "true", "yes"}


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").lower() in _TRUE


def _writes_allowed() -> bool:
    """Off unless the owner opts in: text an agent reads on Instagram can try to make it act."""
    return _env_flag("IGCLI_MCP_ALLOW_WRITES") and not _env_flag("IGCLI_READ_ONLY")


_WRITES_OFF = (
    " Tools that send, like, follow, comment or download are off. The owner can turn "
    "them on with IGCLI_MCP_ALLOW_WRITES=1 in this server's environment."
)

server = MCPServer("igcli", instructions=(
    "Instagram via igcli. Refs: posts accept URL/shortcode/pk; users accept "
    "username or 'me'. Every tool returns compact JSON. Use `ig` tool for "
    "commands not wrapped here. Watch Instagram rate limits on bulk writes."
    + ("" if _writes_allowed() else _WRITES_OFF)
))


def reads(fn):
    """Register a tool that only reads."""
    return server.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True))(fn)


def writes(fn):
    """Register a tool that acts as the user, so clients can ask before running it.
    Without IGCLI_MCP_ALLOW_WRITES=1 these tools are not offered at all."""
    if not _writes_allowed():
        return fn
    return server.tool(
        annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=True)
    )(fn)


def _cl() -> IgClient:
    return load_client()


def _err(fn):
    try:
        return {"ok": True, "data": fn()}
    except Exception as e:
        info = describe(e)
        return {"ok": False, "error": info.message[:300], "code": info.code, "retryable": info.retryable}


# ---- auth ----

@reads
def auth_status() -> dict:
    """Check the saved Instagram session (logged-in user or error)."""
    def go():
        cl = _cl()
        u = cl.account_info()
        return {"user": slim_user(u)}
    return _err(go)


# ---- feed / discovery ----

@reads
def feed_timeline(count: int = 10) -> dict:
    """Your home feed."""
    def go():
        cl = _cl()
        ms = timeline_medias(cl, count)
        persist_session(cl)
        return {"media": [slim_media(m) for m in ms]}
    return _err(go)


@reads
def feed_user(username: str = "me", count: int = 20) -> dict:
    """A user's grid posts."""
    def go():
        cl = _cl()
        ms = cl.user_medias(resolve_user_id(cl, username), amount=count)
        persist_session(cl)
        return {"media": [slim_media(m) for m in ms]}
    return _err(go)


@reads
def feed_reels(username: str = "me", count: int = 20) -> dict:
    """A user's reels."""
    def go():
        cl = _cl()
        ms = cl.user_clips(resolve_user_id(cl, username), amount=count)
        persist_session(cl)
        return {"media": [slim_media(m) for m in ms]}
    return _err(go)


@reads
def feed_reels_explore(count: int = 10) -> dict:
    """Recommended reels (reels-tab feed)."""
    def go():
        cl = _cl()
        ms = cl.explore_reels(amount=count)
        persist_session(cl)
        return {"media": [slim_media(m) for m in ms]}
    return _err(go)


@reads
def feed_explore(count: int = 12) -> dict:
    """Explore page posts."""
    def go():
        cl = _cl()
        ms = explore_medias(cl, count)
        persist_session(cl)
        return {"media": [slim_media(m) for m in ms]}
    return _err(go)


# ---- media ----

@reads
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
    for i, item in enumerate(items):
        try:
            done.append(fn(item))
        except Exception as e:
            failed.append({"target": item, "error": describe(e).message})
            if is_account_stop(e):  # more requests would only make the block longer
                failed += [{"target": t, "error": "not attempted"} for t in items[i + 1:]]
                break
    out: dict = {key: done}
    if failed:
        out["failed"] = failed
    return out


@writes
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


@writes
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


@writes
def media_comment(ref: str, text: str, reply_to: Optional[int] = None) -> dict:
    """Comment on a post (optionally as a reply to comment pk)."""
    def go():
        cl = _cl()
        c = cl.media_comment(resolve_media_id(cl, ref), text, replied_to_comment_id=reply_to)
        persist_session(cl)
        return {"comment_id": str(c.pk)}
    return _err(go)


@reads
def media_comments(ref: str, count: int = 20) -> dict:
    """List comments on a post."""
    def go():
        cl = _cl()
        cs = cl.media_comments(resolve_media_id(cl, ref), amount=count)
        persist_session(cl)
        return {"comments": [slim_comment(c) for c in cs]}
    return _err(go)


@writes
def media_download(ref: str, out_dir: str = "./ig-dl") -> dict:
    """Download photo/video/reel/album to a folder."""
    def go():
        cl = _cl()
        m = cl.media_info(resolve_media_pk(cl, ref))
        paths = download_media(cl, m, Path(out_dir))
        persist_session(cl)
        return {"files": [str(p) for p in paths]}
    return _err(go)


@writes
def media_share(ref: str, to: list[str]) -> dict:
    """Share a post via DM to users."""
    def go():
        cl = _cl()
        sent = share_media_via_dm(cl, ref, to)
        persist_session(cl)
        return {"shared_with": sent}
    return _err(go)


# ---- story ----

@reads
def story_list(username: str) -> dict:
    """A user's active stories."""
    def go():
        cl = _cl()
        ss = cl.user_stories(resolve_user_id(cl, username))
        persist_session(cl)
        return {"stories": [slim_story(s) for s in ss]}
    return _err(go)


@writes
def story_like(username: str) -> dict:
    """Like ALL of a user's active stories."""
    def go():
        cl = _cl()
        pks = story_pks_for(cl, username)
        n = sum(1 for p in pks if cl.story_like(p))
        persist_session(cl)
        return {"liked": n}
    return _err(go)


@writes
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
            except Exception as e:
                if is_account_stop(e):
                    raise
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

@reads
def user_info(username: str = "me") -> dict:
    """Profile info + follower counts."""
    def go():
        cl = _cl()
        u = cl.user_info(resolve_user_id(cl, username))
        persist_session(cl)
        return {"user": slim_user(u)}
    return _err(go)


@writes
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


@writes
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

@reads
def dm_threads(count: int = 10) -> dict:
    """Inbox threads."""
    def go():
        cl = _cl()
        ts = cl.direct_threads(amount=count)
        persist_session(cl)
        return {"threads": [slim_thread(t, me=cl.user_id) for t in ts]}
    return _err(go)


@writes
def dm_send(text: str, to: list[str]) -> dict:
    """Send a DM. Multiple 'to' users = one GROUP thread."""
    def go():
        cl = _cl()
        uids = [resolve_user_id(cl, u) for u in to]
        msg = cl.direct_send(text, user_ids=uids)
        persist_session(cl)
        return {"message_id": str(msg.id), "to": to}
    return _err(go)


@reads
def dm_read(thread_id: str, count: int = 10) -> dict:
    """Read messages from a thread."""
    def go():
        cl = _cl()
        t = cl.direct_thread(int(thread_id), amount=count)
        persist_session(cl)
        return {"items": [slim_message(m) for m in (t.messages or [])]}
    return _err(go)


# ---- search ----

@reads
def search_users(query: str) -> dict:
    """Search users (falls back to web endpoint)."""
    def go():
        cl = _cl()
        r = search_users_op(cl, query)
        persist_session(cl)
        return {"users": [slim_user(u) for u in r]}
    return _err(go)


# ---- generic escape hatch ----

def _parse_json_stream(blob: str) -> Any:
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


@reads
def ig(command: str) -> dict:
    """Run an igcli command, e.g. 'feed explore -n 5' or 'user unfollowers'.
    'schema' lists every command. Runs with --json; returns parsed JSON (single
    doc or NDJSON stream). Only read-only commands run by default; the owner can
    set IGCLI_MCP_ALLOW_WRITES=1 to allow the rest."""
    try:
        parts = shlex.split(command)
    except ValueError as e:
        return {"ok": False, "error": f"could not parse command: {e}"}
    if not parts:
        return {"ok": False, "error": "empty command"}
    # The child enforces read-only mode itself, on the parsed command. Judging
    # the raw words here could be tricked, e.g. by a caption that says --help.
    env = {**os.environ, "IGCLI_READ_ONLY": "0" if _writes_allowed() else "1"}
    env.pop("IGCLI_CONSOLE_STDERR", None)  # the child's stdout is a pipe, not the protocol channel
    args = [sys.executable, "-m", "igcli", "--json", *parts]
    try:
        r = subprocess.run(
            args, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300, env=env
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "The command did not finish within 300 seconds.", "code": "timeout"}
    out = r.stdout.strip()
    err = r.stderr.strip()
    # a failed run explains itself on stderr, even if it printed some results first
    parsed = _parse_json_stream(out) if out else None
    problem = _parse_json_stream(err) if err and r.returncode != 0 else None
    if isinstance(problem, dict) and problem.get("code") == "read_only":
        problem["error"] += " Set IGCLI_MCP_ALLOW_WRITES=1 for the MCP server to allow it."
    if parsed is not None and problem is not None:
        return {"ok": False, "results": parsed, "errors": problem}
    if parsed == []:  # MCP would send an empty list as no content at all
        return {"ok": True, "results": []}
    for doc in (parsed, problem):
        if doc is not None:
            return doc
    if r.returncode != 0:
        return {"ok": False, "error": (err or out)[:500]}
    return {"ok": True, "data": out}


def main() -> None:
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
