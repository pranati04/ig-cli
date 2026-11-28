"""igcli as an MCP server — Instagram tools for AI agents.

Typed tools wrap the common operations (direct instagrapi calls + igcli's
slim serializers for low token cost). A generic `ig` tool escapes to any
CLI command for everything else.

Run:
    ig-mcp                    # stdio transport (MCP clients)

Session: uses the same ~/.config/igcli/session.json as the CLI —
`ig auth login` first. IGCLI_HOME / IGCLI_PROFILE honored.
"""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Optional

from mcp.server.mcpserver import MCPServer

from .client import IgClient, SESSION_FILE, persist_session
from .output import console

# anything Rich prints must go to stderr — stdout is the protocol channel
console.stderr = True
from .output import slim_comment, slim_media, slim_story, slim_thread, slim_user
from .util import download_media, resolve_media_id, resolve_media_pk, resolve_user_id

server = MCPServer("igcli", instructions=(
    "Instagram via igcli. Refs: posts accept URL/shortcode/pk; users accept "
    "username or 'me'. Every tool returns compact JSON. Use `ig` tool for "
    "commands not wrapped here. Watch Instagram rate limits on bulk writes."
))


def _cl() -> IgClient:
    sf = SESSION_FILE()
    if not sf.exists():
        raise RuntimeError("Not logged in — run `ig auth login` first.")
    cl = IgClient()
    cl.load_settings(sf)
    if not cl.authorization_data.get("sessionid"):
        raise RuntimeError("Saved session incomplete — run `ig auth login` again.")
    return cl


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
        from instagrapi.extractors import extract_media_v1
        cl = _cl()
        data = cl.get_timeline_feed()
        persist_session(cl)
        ms = [extract_media_v1(i["media_or_ad"]) for i in data.get("feed_items", []) if "media_or_ad" in i][:count]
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
        from .commands.feed import _extract_medias
        cl = _cl()
        ms = _extract_medias(cl.explore_page())[:count]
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


@server.tool()
def media_like(refs: list[str]) -> dict:
    """Like post(s)."""
    def go():
        cl = _cl()
        done = [str(resolve_media_id(cl, r)) for r in refs]
        for mid in done:
            cl.media_like(mid)
        persist_session(cl)
        return {"liked": done}
    return _err(go)


@server.tool()
def media_unlike(refs: list[str]) -> dict:
    """Unlike post(s)."""
    def go():
        cl = _cl()
        done = [str(resolve_media_id(cl, r)) for r in refs]
        for mid in done:
            cl.media_unlike(mid)
        persist_session(cl)
        return {"unliked": done}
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
        from pathlib import Path
        cl = _cl()
        paths = download_media(cl, ref, Path(out_dir))
        persist_session(cl)
        return {"files": [str(p) for p in paths]}
    return _err(go)


@server.tool()
def media_share(ref: str, to: list[str]) -> dict:
    """Share a post via DM to users."""
    def go():
        cl = _cl()
        m = cl.media_info(resolve_media_pk(cl, ref))
        uids = [resolve_user_id(cl, u) for u in to]
        cl.direct_media_share(str(m.pk), user_ids=uids,
                              media_type="video" if getattr(m, "media_type", 1) == 2 else "photo")
        persist_session(cl)
        return {"shared_with": to}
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
        pks = [str(s.pk) for s in cl.user_stories(resolve_user_id(cl, username))]
        n = sum(1 for p in pks if cl.story_like(p))
        persist_session(cl)
        return {"liked": n}
    return _err(go)


@server.tool()
def story_share(username: str, to: list[str]) -> dict:
    """Share a user's latest story via DM."""
    def go():
        cl = _cl()
        stories = cl.user_stories(resolve_user_id(cl, username))
        if not stories:
            raise RuntimeError(f"No active stories for {username}")
        uids = [resolve_user_id(cl, u) for u in to]
        cl.direct_story_share(str(stories[0].pk), user_ids=uids)
        persist_session(cl)
        return {"shared_with": to}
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
    """Follow user(s)."""
    def go():
        cl = _cl()
        for n in usernames:
            cl.user_follow(resolve_user_id(cl, n))
        persist_session(cl)
        return {"followed": usernames}
    return _err(go)


@server.tool()
def user_unfollow(usernames: list[str]) -> dict:
    """Unfollow user(s)."""
    def go():
        cl = _cl()
        for n in usernames:
            cl.user_unfollow(resolve_user_id(cl, n))
        persist_session(cl)
        return {"unfollowed": usernames}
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
        t = cl.direct_thread(thread_id, amount=count)
        persist_session(cl)
        return {"items": [{"id": str(i.id), "user_id": str(i.user_id), "text": getattr(i, "text", "")} for i in (t.items or [])]}
    return _err(go)


# ---- search ----

@server.tool()
def search_users(query: str) -> dict:
    """Search users (falls back to web endpoint)."""
    def go():
        cl = _cl()
        try:
            r = cl.search_users(query)
        except Exception:
            r = cl.web_search_users(query)
        persist_session(cl)
        return {"users": [slim_user(u) for u in r]}
    return _err(go)


# ---- generic escape hatch ----

@server.tool()
def ig(command: str) -> dict:
    """Run ANY igcli command, e.g. 'feed explore -n 5' or 'user unfollowers'.
    Runs with --json; returns parsed JSON or raw stdout."""
    args = [sys.executable, "-m", "igcli", "--json", *command.split()]
    r = subprocess.run(args, capture_output=True, text=True, timeout=300)
    out = r.stdout.strip()
    err = r.stderr.strip()
    for blob in (out, err):
        try:
            return json.loads(blob)
        except ValueError:
            pass
    if r.returncode != 0:
        return {"ok": False, "error": (err or out)[:500]}
    return {"ok": True, "data": out}


def main() -> None:
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
