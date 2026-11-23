"""`ig feed` — browse timelines and collections."""

from __future__ import annotations

from pathlib import Path

import typer
from instagrapi.extractors import extract_media_v1

from ..client import friendly_errors, get_client, persist_session
from ..output import console, dump_json, media_table, ok, print_or_json, slim_media, warn, want_json
from ..util import download_media, resolve_user_id, self_user_id

app = typer.Typer(help="Browse feeds: timeline, user posts, reels, saved, liked.", no_args_is_help=True)

JsonOpt = typer.Option(False, "--json", help="Raw JSON output")


def _bulk_download(cl, medias, out: Path) -> None:
    import json

    console.print(f"Downloading {len(medias)} item(s) to {out} …")
    failed = 0
    manifest = []
    for m in medias:
        try:
            saved = download_media(cl, m, out)
            for p in saved:
                ok(f"Saved {p}")
            manifest.append(
                {
                    "pk": str(m.pk),
                    "code": m.code,
                    "url": f"https://instagram.com/p/{m.code}/",
                    "files": [str(p) for p in saved],
                }
            )
        except Exception as e:
            warn(f"pk {m.pk} failed: {e}")
            failed += 1
    if manifest:
        (out / "_manifest.json").write_text(json.dumps(manifest, indent=2))
    if failed:
        warn(f"{failed} item(s) failed.")


@app.command()
@friendly_errors
def timeline(count: int = typer.Option(20, "--count", "-n"), as_json: bool = JsonOpt):
    """Your home feed."""
    cl = get_client()
    data = cl.get_timeline_feed()
    persist_session(cl)
    medias = [
        extract_media_v1(i["media_or_ad"])
        for i in data.get("feed_items", [])
        if "media_or_ad" in i
    ][:count]
    print_or_json(as_json, medias, media_table, slim=slim_media)


@app.command()
@friendly_errors
def user(
    username: str = typer.Argument("", help="Username (default: you)"),
    count: int = typer.Option(12, "--count", "-n"),
    download: bool = typer.Option(False, "--download", "-d", help="Download all listed media"),
    out: Path = typer.Option(Path("."), "--out", "-o", help="Download directory"),
    as_json: bool = JsonOpt,
):
    """A user's posts. --download saves every fetched item."""
    cl = get_client()
    uid = resolve_user_id(cl, username) if username else self_user_id(cl)
    medias = cl.user_medias(uid, amount=count)
    if download:
        _bulk_download(cl, medias, out)
    persist_session(cl)
    print_or_json(as_json, medias, media_table, slim=slim_media)


@app.command()
@friendly_errors
def reels(
    username: str = typer.Argument("", help="Username (default: you)"),
    count: int = typer.Option(12, "--count", "-n"),
    download: bool = typer.Option(False, "--download", "-d", help="Download all listed reels"),
    out: Path = typer.Option(Path("."), "--out", "-o", help="Download directory"),
    as_json: bool = JsonOpt,
):
    """A user's reels/clips. --download saves every fetched item."""
    cl = get_client()
    uid = resolve_user_id(cl, username) if username else self_user_id(cl)
    medias = cl.user_clips(uid, amount=count)
    if download:
        _bulk_download(cl, medias, out)
    persist_session(cl)
    print_or_json(as_json, medias, media_table, slim=slim_media)


@app.command()
@friendly_errors
def liked(count: int = typer.Option(21, "--count", "-n"), as_json: bool = JsonOpt):
    """Posts you've liked."""
    cl = get_client()
    medias = cl.liked_medias(amount=count)
    persist_session(cl)
    print_or_json(as_json, medias, media_table, slim=slim_media)


@app.command()
@friendly_errors
def saved(
    collection: str = typer.Option("All posts", "--collection", "-c"),
    count: int = typer.Option(21, "--count", "-n"),
    as_json: bool = JsonOpt,
):
    """Saved posts (optionally from a named collection)."""
    cl = get_client()
    medias = cl.collection_medias_by_name(collection, amount=count)
    persist_session(cl)
    print_or_json(as_json, medias, media_table, slim=slim_media)


def _extract_medias(obj, out=None, depth=0):
    """Pull Media objects out of nested explore/search responses."""
    if out is None:
        out = []
    if depth > 10:
        return out
    if isinstance(obj, dict):
        if ("media_or_ad" in obj or ("pk" in obj and "image_versions2" in obj)) and out is not None:
            try:
                out.append(extract_media_v1(obj.get("media_or_ad") or obj))
                return out
            except Exception:
                pass
        for v in obj.values():
            _extract_medias(v, out, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            _extract_medias(v, out, depth + 1)
    return out


@app.command()
@friendly_errors
def explore(count: int = typer.Option(12, "--count", "-n"), as_json: bool = JsonOpt):
    """Your explore page (recommended posts)."""
    cl = get_client()
    data = cl.explore_page()
    persist_session(cl)
    medias = _extract_medias(data)[:count]
    print_or_json(as_json, medias, media_table, slim=slim_media)


@app.command(name="reels-explore")
@friendly_errors
def reels_explore(count: int = typer.Option(10, "--count", "-n"), as_json: bool = JsonOpt):
    """Recommended reels (the reels tab feed)."""
    cl = get_client()
    medias = cl.explore_reels(amount=count)
    persist_session(cl)
    print_or_json(as_json, medias, media_table, slim=slim_media)


@app.command()
@friendly_errors
def collections(as_json: bool = JsonOpt):
    """List your saved-post collections."""
    cl = get_client()
    cols = cl.collections()
    persist_session(cl)
    if want_json(as_json):
        dump_json(cols, slim=lambda c: {"id": str(c.id), "name": c.name, "media_count": c.media_count})
        return
    for c in cols:
        console.print(f"- {c.name} (id {c.id}, {c.media_count} items)")
