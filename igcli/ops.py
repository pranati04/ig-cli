"""Shared multi-step operations — the single implementation used by BOTH the
CLI commands and the MCP tools, so the two interfaces can never drift apart.

Each op takes a client + plain arguments and returns plain data or model
objects; rendering and error translation are left to the interface layer.
"""

from __future__ import annotations

import string

from instagrapi.extractors import extract_media_v1

from .client import IgClient
from .util import extract_medias, resolve_media_pk, resolve_user_id


def timeline_medias(cl: IgClient, count: int) -> list:
    """Home-feed posts as Media objects."""
    data = cl.get_timeline_feed()
    return [
        extract_media_v1(i["media_or_ad"])
        for i in data.get("feed_items", [])
        if "media_or_ad" in i
    ][:count]


def search_users(cl: IgClient, query: str) -> list:
    """User search with the web-endpoint fallback (app endpoint is degraded)."""
    try:
        return cl.search_users(query)
    except Exception:
        return cl.web_search_users(query)


def share_media_via_dm(cl: IgClient, ref: str, usernames: list[str]) -> list[str]:
    """Share a post/reel to users via DM. Returns the usernames it was sent to."""
    m = cl.media_info(resolve_media_pk(cl, ref))
    uids = [resolve_user_id(cl, u) for u in usernames]
    mtype = "video" if getattr(m, "media_type", 1) == 2 else "photo"
    cl.direct_media_share(str(m.pk), user_ids=uids, media_type=mtype)
    return list(usernames)


def story_pks_for(cl: IgClient, target: str, all_stories: bool = True) -> list[str]:
    """Resolve a username or numeric story pk to a list of story pks.

    A numeric target is treated as a single story pk; a username resolves to
    their active stories (latest first).
    """
    if target.isdigit():
        return [target]
    stories = cl.user_stories(resolve_user_id(cl, target))
    return [str(s.pk) for s in (stories if all_stories else stories[:1])]


def explore_medias(cl: IgClient, count: int) -> list:
    """Explore-page posts as Media objects."""
    return extract_medias(cl.explore_page())[:count]


def dm_sender(thread, last) -> tuple:
    """(username, full_name) of a message's sender within its thread — for templating."""
    sender = next(
        (u for u in getattr(thread, "users", []) if str(getattr(u, "pk", "")) == str(getattr(last, "user_id", ""))),
        None,
    )
    if sender is None:
        users = getattr(thread, "users", [])
        sender = users[0] if users else None
    uname = getattr(sender, "username", "?") if sender else "?"
    fname = (getattr(sender, "full_name", "") or uname) if sender else uname
    return uname, fname


_ALLOWED_TEMPLATE_FIELDS = frozenset({"user", "name"})


def validate_template(template: str) -> None:
    """Validate a DM template string. Raises ValueError if syntax is invalid
    or if any placeholder other than plain {user} / {name} is used."""
    for _, field_name, format_spec, conversion in string.Formatter().parse(template):
        if field_name is None:
            continue
        if field_name not in _ALLOWED_TEMPLATE_FIELDS or format_spec or conversion:
            raise ValueError(
                f"Bad template placeholder '{{{field_name}}}' — only {{user}} and {{name}} are supported."
            )


def render_template(template: str, username: str, full_name: str) -> str:
    """The one canonical {user}/{name} substitution used by all DM automation."""
    validate_template(template)
    return template.format(user=username, name=full_name)
