"""Shared multi-step operations — the single implementation used by BOTH the
CLI commands and the MCP tools, so the two interfaces can never drift apart.

Each op takes a client + plain arguments and returns plain data or model
objects; rendering and error translation are left to the interface layer.
"""

from __future__ import annotations

import string
from typing import TYPE_CHECKING, NoReturn

from .errors import is_account_stop, is_auth_error
from .util import extract_medias, geocode_place, resolve_media_pk, resolve_user_id

if TYPE_CHECKING:
    from instagrapi.types import Location

    from .igclient import IgClient


def _raise_endpoint_failure(message: str, error: Exception | None) -> NoReturn:
    from instagrapi.exceptions import ClientError

    if error is None:
        raise ClientError(message)
    if isinstance(error, ClientError):
        raise error
    raise ClientError(f"{message}: {type(error).__name__}: {error}") from error


def timeline_medias(cl: IgClient, count: int) -> list:
    """Home-feed posts as Media objects."""
    from instagrapi.extractors import extract_media_v1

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
    except Exception as e:
        if is_account_stop(e):
            raise
        return cl.web_search_users(query)


def _web_topsearch_graphql(cl: IgClient, query: str) -> dict:
    """Blended web top-search through Instagram's persisted GraphQL queries.

    Reverse-engineered from the Instagram web bundle: PolarisSearchBoxRefetchableQuery
    (doc_id 27706427925724183) is the query the search box sends; PolarisAPITopsearch
    (doc_id 40560838120170065) is the smaller API variant. Both return the same
    xdt_api__v1__fbsearch__topsearch_connection object.
    """
    from instagrapi.exceptions import ClientGraphqlError

    variables = {
        "data": {
            "context": "blended",
            "include_reel": "true",
            "query": query,
            "rank_token": "",
            "search_session_id": cl.generate_uuid(),
            "search_surface": "web_top_search",
        },
        "hasQuery": True,
    }
    last_error = None
    for doc_id, extra_variables, friendly_name in (
        ("27706427925724183", variables, "PolarisSearchBoxRefetchableQuery"),
        ("40560838120170065", {"data": variables["data"]}, "PolarisAPITopsearch"),
    ):
        try:
            data = cl.public_doc_id_graphql_request(
                doc_id,
                extra_variables,
                referer="https://www.instagram.com/explore/",
                headers={"X-FB-Friendly-Name": friendly_name},
                url=cl.GRAPHQL_PUBLIC_WEB_API_URL,
                include_lsd=True,
                include_fb_dtsg=True,
            )
            connection = (
                data.get("xdt_api__v1__fbsearch__topsearch_connection")
                if isinstance(data, dict)
                else None
            )
            if isinstance(connection, dict):
                return connection
            raise ClientGraphqlError("missing xdt_api__v1__fbsearch__topsearch_connection")
        except Exception as exc:
            last_error = exc
    _raise_endpoint_failure("Web top-search GraphQL failed", last_error)


def top_search(cl: IgClient, query: str) -> dict | list:
    """Blended top search without the removed ``www/web/search/topsearch`` route.

    Preference order: the mobile app's current Top SERP endpoint, its older flat
    mobile endpoint, then the browser's persisted GraphQL query. The legacy public
    endpoint now returns 404 and is deliberately not called.
    """
    attempts = []
    for name in ("fbsearch_topsearch_v2", "fbsearch_topsearch_flat"):
        method = getattr(cl, name, None)
        if method is not None:
            attempts.append(method)
    attempts.append(lambda q: _web_topsearch_graphql(cl, q))

    last_error = None
    for method in attempts:
        try:
            return method(query)
        except Exception as exc:
            if is_auth_error(exc):
                raise
            last_error = exc
    _raise_endpoint_failure("Top search failed on all replacement endpoints", last_error)


def _web_locations_graphql(cl: IgClient, query: str, lat: float, lng: float) -> list[Location]:
    """Location search through PolarisAPILocationSearchQuery (doc_id 39936483222632937)."""
    from instagrapi.exceptions import ClientGraphqlError
    from instagrapi.types import Location

    data = cl.public_doc_id_graphql_request(
        "39936483222632937",
        {"request": {"latitude": lat, "longitude": lng, "search_query": query}},
        referer="https://www.instagram.com/",
        headers={"X-FB-Friendly-Name": "PolarisAPILocationSearchQuery"},
        url=cl.GRAPHQL_PUBLIC_WEB_API_URL,
        include_lsd=True,
        include_fb_dtsg=True,
    )
    rows = (data.get("ig_place_search") or {}).get("meta_places") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ClientGraphqlError("missing ig_place_search.meta_places")
    locations = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("name"):
            continue
        place_id = str(row.get("id") or "")
        page_id = str(row.get("best_page_fbid") or "")
        external_id, source = None, None
        if page_id.isdecimal() and int(page_id) > 0:
            external_id, source = int(page_id), "facebook_places"
        elif place_id.isdecimal() and int(place_id) > 0:
            external_id, source = int(place_id), "meta_places"
        locations.append(Location(
            pk=int(place_id) if place_id.isdecimal() else None,
            name=row["name"],
            city=row.get("subtitle") or "",
            lat=row.get("latitude"),
            lng=row.get("longitude"),
            external_id=external_id,
            external_id_source=source,
        ))
    return locations


def search_places(cl: IgClient, query: str) -> list[Location]:
    """Place-name search without the removed legacy topsearch endpoint.

    The mobile endpoint needs a lat/lng bias, so geocode the name once with OSM.
    If that mobile route fails, use the web location GraphQL query and finally the
    mobile lat/lng venue endpoint.
    """
    try:
        geo = geocode_place(query)
    except Exception:
        geo = None
    lat, lng = geo if geo else (40.74, -73.94)
    attempts = []
    method = getattr(cl, "fbsearch_places", None)
    if method is not None:
        attempts.append(lambda: method(query, lat, lng))
    attempts.append(lambda: _web_locations_graphql(cl, query, lat, lng))
    attempts.append(lambda: cl.location_search(lat, lng))

    last_error = None
    for attempt in attempts:
        try:
            found = attempt()
            if found:
                return found
            last_error = None
        except Exception as exc:
            if is_auth_error(exc):
                raise
            last_error = exc
    if last_error is not None:
        _raise_endpoint_failure("Place search failed on all replacement endpoints", last_error)
    return []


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
