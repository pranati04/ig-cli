"""`ig search` — find users, hashtags, places, media."""

from __future__ import annotations

import typer

from ..client import friendly_errors, get_client, persist_session, read_only
from ..errors import CliError, is_account_stop
from ..ops import search_places as search_places_op
from ..ops import search_users as search_users_op
from ..ops import top_search as top_search_op
from ..output import (
    console,
    dump_json,
    media_table,
    print_or_json,
    slim_media,
    slim_user,
    user_table,
    want_json,
    warn,
)
from ..util import extract_medias

app = typer.Typer(help="Search users, hashtags, places and posts.", no_args_is_help=True)

JsonOpt = typer.Option(False, "--json", help="Raw JSON output")


@app.command()
@friendly_errors
@read_only()
def users(query: str = typer.Argument(...), as_json: bool = JsonOpt):
    """Search users (falls back to the web endpoint if the app search fails)."""
    cl = get_client()
    try:
        result = search_users_op(cl, query)
    except Exception as e:
        if is_account_stop(e):
            raise
        raise CliError(f"Both app and web search failed: {e}", "instagram_error") from e
    persist_session(cl)
    print_or_json(as_json, result, user_table, slim=slim_user)


@app.command()
@friendly_errors
@read_only()
def hashtags(query: str = typer.Argument(...), as_json: bool = JsonOpt):
    """Search hashtags."""
    cl = get_client()
    result = cl.search_hashtags(query)
    persist_session(cl)
    if want_json(as_json):
        dump_json(result)
        return
    for h in result:
        console.print(f"#{h.name}  ({h.media_count} posts)", markup=False)


@app.command()
@friendly_errors
@read_only()
def top(query: str = typer.Argument(...), as_json: bool = JsonOpt):
    """Blended top search results (mobile SERP; legacy web endpoint was removed)."""
    cl = get_client()
    result = top_search_op(cl, query)
    persist_session(cl)
    if want_json(as_json):
        dump_json(result)
        return
    console.print(result)


@app.command()
@friendly_errors
@read_only()
def places(
    query: str = typer.Argument(..., help="Place name"),
    as_json: bool = JsonOpt,
):
    """Search locations."""
    cl = get_client()
    result = search_places_op(cl, query)
    persist_session(cl)
    if want_json(as_json):
        dump_json(result)
        return
    for loc in result:
        console.print(f"{loc.pk}  {loc.name}  {loc.city or ''}  ({loc.lat},{loc.lng})", markup=False)


@app.command()
@friendly_errors
@read_only()
def hashtag(
    name: str = typer.Argument(..., help="Hashtag without #"),
    recent: bool = typer.Option(False, "--recent", help="Recent instead of top posts"),
    count: int = typer.Option(18, "--count", "-n"),
    as_json: bool = JsonOpt,
):
    """Browse posts under a hashtag."""
    cl = get_client()
    name = name.lstrip("#")
    medias = cl.hashtag_medias_recent(name, amount=count) if recent else cl.hashtag_medias_top(name, amount=count)
    persist_session(cl)
    print_or_json(as_json, medias, media_table, slim=slim_media)


@app.command()
@friendly_errors
@read_only()
def reels(
    query: str = typer.Argument(...),
    count: int = typer.Option(12, "--count", "-n"),
    as_json: bool = JsonOpt,
):
    """Search reels by keyword. Falls back to recommended reels — IG's
    reel-search endpoint is currently degraded upstream."""
    cl = get_client()
    data = cl.fbsearch_reels_v2(query)
    medias = extract_medias(data)
    if not medias:
        warn("Reel keyword search returned nothing (endpoint degraded) — showing recommended reels instead.")
        medias = cl.explore_reels(amount=count)
    persist_session(cl)
    print_or_json(as_json, medias[:count], media_table, slim=slim_media)


@app.command()
@friendly_errors
@read_only()
def tag(
    name: str = typer.Argument(..., help="Hashtag without #"),
    as_json: bool = JsonOpt,
):
    """Hashtag stats."""
    cl = get_client()
    h = cl.hashtag_info_v1(name.lstrip("#"))
    persist_session(cl)
    if want_json(as_json):
        dump_json(h)
        return
    console.print(f"#{h.name} — {h.media_count} posts", markup=False)
