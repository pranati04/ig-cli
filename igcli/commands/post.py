"""`ig post` — publishing and automation."""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

import typer

from .. import output, post_queue
from ..client import friendly_errors, get_client, persist_session, read_only
from ..errors import CliError, describe, is_account_stop
from ..output import console, dump_json, err, info, ok, warn
from ..util import (
    is_video,
    parse_datetime,
    parse_usertags,
    read_caption,
    resolve_location,
    resolve_media_pk,
    resolve_user_id,
)

app = typer.Typer(help="Publish photos, videos, reels, albums and stories.", no_args_is_help=True)

POST_TYPES = {"photo", "video", "reel", "album", "story"}

CaptionOpt = typer.Option("", "--caption", "-c", help="Caption text ('-' reads stdin)")
CaptionFileOpt = typer.Option(None, "--caption-file", exists=True, help="Read caption from a file")
TagOpt = typer.Option([], "--tag", help="Tag a user: `--tag name` or `--tag name:x,y` (repeatable)")
LocationOpt = typer.Option(None, "--location", "-l", help="Place name or 'lat,lng'")
AtOpt = typer.Option(None, "--at", help="Schedule: 'YYYY-MM-DD HH:MM' or unix timestamp")


def _common(cl, caption, caption_file, tags, location, at):
    kwargs = {"caption": read_caption(caption, caption_file)}
    if tags:
        kwargs["usertags"] = parse_usertags(cl, tags)
    if location:
        kwargs["location"] = resolve_location(cl, location)
    if at:
        kwargs["schedule_at"] = parse_datetime(at)
    return kwargs


def _story_extras(cl, mentions, link, hashtag, location=None, poll=None):
    from instagrapi.types import (
        StoryHashtag,
        StoryLink,
        StoryLocation,
        StoryMention,
        StoryPoll,
        UserShort,
    )

    kwargs = {}
    if mentions:
        kwargs["mentions"] = [
            StoryMention(
                user=UserShort(pk=resolve_user_id(cl, m)),
                x=0.5, y=0.5, width=0.6, height=0.12,
            )
            for m in mentions
        ]
    if link:
        kwargs["links"] = [
            StoryLink(webUri=link, x=0.5, y=0.5, width=0.8, height=0.15)
        ]
    if hashtag:
        kwargs["hashtags"] = [
            StoryHashtag(
                hashtag=cl.hashtag_info_v1(hashtag.lstrip("#")),
                x=0.5, y=0.5, width=0.5, height=0.22,
            )
        ]
    if location:
        kwargs["locations"] = [
            StoryLocation(
                location=resolve_location(cl, location),
                x=0.5, y=0.5, width=0.6, height=0.15,
            )
        ]
    if poll:
        parts = [p.strip() for p in poll.split("|")]
        if len(parts) < 3:
            raise CliError("Poll needs format: --poll 'Question|Option A|Option B'", "usage")
        kwargs["polls"] = [
            StoryPoll(
                question=parts[0],
                options=[{"text": t, "count": 0} for t in parts[1:]],
                x=0.5, y=0.5, width=0.7, height=0.3,
            )
        ]
    return kwargs


def _posted(kind: str, media, path: str = "p") -> None:
    url = f"https://instagram.com/{path}/{media.code}/"
    ok(f"{kind} posted: {url} (pk {media.pk})", url=url, pk=str(media.pk))


def _keep_going(yes: bool) -> bool:
    """Ask a person at a terminal; scripts, agents and cron always go on."""
    if yes or output.JSON_MODE or not sys.stdin.isatty():
        return True
    return typer.confirm("Continue with remaining items?", default=True)


def _music_track(cl, query: str):
    tracks = cl.search_music(query)
    if not tracks:
        raise CliError(f"No music found for '{query}'", "not_found")
    tr = tracks[0]
    info(f"music: {getattr(tr, 'title', '?')} — {getattr(tr, 'display_artist', '?')}")
    return tr


@app.command()
@friendly_errors
def photo(
    path: Path = typer.Argument(..., exists=True, help="Image file"),
    caption: str = CaptionOpt,
    caption_file: Optional[Path] = CaptionFileOpt,
    tag: list[str] = TagOpt,
    location: Optional[str] = LocationOpt,
    at: Optional[str] = AtOpt,
    music: Optional[str] = typer.Option(None, "--music", help="Attach a song (music photo post)"),
):
    """Post a photo to your feed. --music makes it a music-photo post."""
    cl = get_client()
    kw = _common(cl, caption, caption_file, tag, location, at)
    if music:
        tr = _music_track(cl, music)
        media = cl.photo_upload_with_music(
            path, kw["caption"], track=tr,
            usertags=kw.get("usertags", []), location=kw.get("location"),
            schedule_at=kw.get("schedule_at"),
        )
    else:
        media = cl.photo_upload(path, **kw)
    persist_session(cl)
    _posted("Photo", media, "p")


@app.command()
@friendly_errors
def video(
    path: Path = typer.Argument(..., exists=True, help="Video file"),
    caption: str = CaptionOpt,
    caption_file: Optional[Path] = CaptionFileOpt,
    thumbnail: Optional[Path] = typer.Option(None, "--thumbnail", exists=True),
    tag: list[str] = TagOpt,
    location: Optional[str] = LocationOpt,
    at: Optional[str] = AtOpt,
):
    """Post a video to your feed."""
    cl = get_client()
    kw = _common(cl, caption, caption_file, tag, location, at)
    if thumbnail:
        kw["thumbnail"] = thumbnail
    media = cl.video_upload(path, **kw)
    persist_session(cl)
    _posted("Video", media, "p")


@app.command()
@friendly_errors
def reel(
    path: Path = typer.Argument(..., exists=True, help="Video file (9:16 works best)"),
    caption: str = CaptionOpt,
    caption_file: Optional[Path] = CaptionFileOpt,
    thumbnail: Optional[Path] = typer.Option(None, "--thumbnail", exists=True),
    tag: list[str] = TagOpt,
    location: Optional[str] = LocationOpt,
    music: Optional[str] = typer.Option(None, "--music", help="Song to attach, e.g. 'billie eilish birds'"),
):
    """Post a reel. --music searches Instagram's catalog and attaches the first match."""
    cl = get_client()
    kw = _common(cl, caption, caption_file, tag, location, None)
    if thumbnail:
        kw["thumbnail"] = thumbnail
    if music:
        tr = _music_track(cl, music)
        media = cl.clip_upload_with_music(
            path, kw["caption"], track=tr,
            thumbnail=thumbnail,
            usertags=kw.get("usertags", []), location=kw.get("location"),
            product="music_in_feed",
        )
    else:
        media = cl.clip_upload(path, **kw)
    persist_session(cl)
    _posted("Reel", media, "reel")


@app.command()
@friendly_errors
def album(
    paths: list[Path] = typer.Argument(..., exists=True, help="2+ image/video files"),
    caption: str = CaptionOpt,
    caption_file: Optional[Path] = CaptionFileOpt,
    tag: list[str] = TagOpt,
    location: Optional[str] = LocationOpt,
    at: Optional[str] = AtOpt,
    music: Optional[str] = typer.Option(None, "--music", help="Attach a song (music carousel)"),
):
    """Post a carousel album. --music attaches a song to the album."""
    cl = get_client()
    kw = _common(cl, caption, caption_file, tag, location, at)
    if music:
        tr = _music_track(cl, music)
        media = cl.album_upload_with_music(
            paths, kw["caption"], track=tr,
            usertags=kw.get("usertags", []),
            location=kw.get("location"), schedule_at=kw.get("schedule_at"),
        )
    else:
        media = cl.album_upload(paths, **kw)
    persist_session(cl)
    _posted("Album", media, "p")


@app.command()
@friendly_errors
def story(
    path: Path = typer.Argument(..., exists=True, help="Image or video file"),
    caption: str = CaptionOpt,
    mention: list[str] = typer.Option([], "--mention", "-m", help="Mention a user (repeatable)"),
    link: Optional[str] = typer.Option(None, "--link", help="Add a link sticker URL"),
    hashtag: Optional[str] = typer.Option(None, "--hashtag", help="Add a hashtag sticker"),
    location: Optional[str] = typer.Option(None, "--location", "-l", help="Place name or 'lat,lng' sticker"),
    poll: Optional[str] = typer.Option(None, "--poll", help="Poll sticker: 'Question|Opt A|Opt B'"),
    music: Optional[str] = typer.Option(None, "--music", help="Song to play over the story"),
    duration: float = typer.Option(15.0, "--duration", help="Photo-story seconds (only with --music)"),
):
    """Post a story (auto-detects photo vs video).

    Stickers: --mention @user, --link URL, --hashtag tag, --location place,
    --poll 'Q|A|B', --music 'song name'. Stack them as needed.
    """
    cl = get_client()
    kw = {
        "caption": read_caption(caption, None),
        **_story_extras(cl, mention, link, hashtag, location, poll),
    }
    if music:
        tr = _music_track(cl, music)
        if is_video(path):
            s = cl.video_upload_to_story_with_music(path, track=tr, **kw)
        else:
            s = cl.photo_upload_to_story_with_music(path, track=tr, duration=duration, **kw)
    elif is_video(path):
        s = cl.video_upload_to_story(path, **kw)
    else:
        s = cl.photo_upload_to_story(path, **kw)
    persist_session(cl)
    ok(f"Story posted (pk {s.pk})", pk=str(s.pk))


@app.command()
@friendly_errors
def reshare(
    ref: str = typer.Argument(..., help="Post/reel to share to YOUR story (URL, shortcode or pk)"),
    background: Optional[Path] = typer.Option(None, "--background", "-b", help="Custom background image"),
    caption: str = CaptionOpt,
):
    """Share someone's post to your story (the 'add post to story' feature)."""
    cl = get_client()
    pk = resolve_media_pk(cl, ref)
    s = cl.media_share_to_story(
        str(pk), background=background, caption=read_caption(caption, None)
    )
    persist_session(cl)
    ok(f"Shared {ref} to your story (story pk {s.pk})", pk=str(s.pk))


@app.command()
@friendly_errors
def batch(
    manifest: Path = typer.Argument(..., exists=True, help="JSON manifest file"),
    delay: int = typer.Option(5, "--delay", help="Seconds to wait between items"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Validate manifest only"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Continue on failure without prompting"),
    stop_on_error: bool = typer.Option(False, "--stop-on-error", help="Abort immediately on the first failure"),
):
    """Post many items from a JSON manifest.

    Manifest = a list of items like:
      {"type": "photo", "path": "a.jpg", "caption": "hi", "at": "2026-12-01 09:00"}
      {"type": "album", "paths": ["a.jpg", "b.mp4"], "caption": "..."}
      {"type": "story", "path": "s.mp4", "mention": ["friend"]}
    Types: photo, video, reel, album, story.
    """
    items = json.loads(manifest.read_text())
    if not isinstance(items, list):
        raise CliError("Manifest must be a JSON list.", "usage")
    base = manifest.parent
    for i, item in enumerate(items):
        _check_manifest_item(i, item, base)

    if dry_run:
        ok(f"Manifest OK — {len(items)} item(s).", items=len(items))
        if not output.JSON_MODE:
            for i, item in enumerate(items):
                console.print(f"  {i}: {item['type']} {item.get('path') or item.get('paths')}", markup=False)
        return

    cl = get_client()
    failed = 0
    for i, item in enumerate(items):
        info(f"[{i + 1}/{len(items)}] posting {item['type']} …")
        try:
            _report_item(_post_manifest_item(cl, base, item), item=i)
        except Exception as e:
            problem = describe(e)
            err(f"  item {i} failed: {problem.message}", problem.code, problem.retryable, item=i)
            failed += 1
            if is_account_stop(e) or stop_on_error or not _keep_going(yes):
                persist_session(cl)
                raise typer.Exit(1) from e
        persist_session(cl)
        if i < len(items) - 1 and delay:
            time.sleep(delay)
    ok(f"Batch complete — {len(items) - failed} posted, {failed} failed.", posted=len(items) - failed, failed=failed)
    if failed:
        raise typer.Exit(1)


def _check_manifest_item(i: int, item, base: Path) -> None:
    kind = item.get("type") if isinstance(item, dict) else None
    if kind not in POST_TYPES:
        raise CliError(f"Item {i}: unknown type {kind!r} (expected one of {sorted(POST_TYPES)})", "usage")
    paths = item.get("paths") or [item.get("path")]
    if not all(paths):
        raise CliError(f"Item {i}: missing 'path'/'paths'.", "usage")
    if kind == "album" and len(paths) < 2:
        raise CliError(f"Item {i}: an album needs 2+ files in 'paths'.", "usage")
    if kind != "album" and not item.get("path"):
        raise CliError(f"Item {i}: a {kind} needs one file in 'path'.", "usage")
    for p in paths:
        if not (base / p).exists():
            raise CliError(f"Item {i}: file not found: {base / p}", "usage")
    if item.get("at"):
        parse_datetime(str(item["at"]))


def _report_item(posted: dict, **extra) -> None:
    ok(f"  {posted.get('url') or 'story pk ' + posted['pk']}", **posted, **extra)


def _post_manifest_item(cl, base: Path, item: dict, native_schedule: bool = True) -> dict:
    """Post one manifest item. Returns {"pk"} for a story, {"pk", "url"} for the rest."""
    if item["type"] == "story":
        return {"pk": str(_post_story_item(cl, base, item).pk)}
    media = _post_feed_item(cl, base, item, native_schedule)
    return {"pk": str(media.pk), "url": f"https://instagram.com/p/{media.code}/"}


def _post_feed_item(cl, base: Path, item: dict, native_schedule: bool):
    t = item["type"]
    cap = item.get("caption", "")
    tags = parse_usertags(cl, item.get("tags", []))
    loc = resolve_location(cl, item["location"]) if item.get("location") else None
    at = parse_datetime(item["at"]) if (native_schedule and item.get("at")) else None
    tr = _music_track(cl, item["music"]) if item.get("music") else None
    if t == "photo":
        if tr:
            return cl.photo_upload_with_music(
                base / item["path"], cap, track=tr, usertags=tags, location=loc, schedule_at=at,
            )
        return cl.photo_upload(base / item["path"], cap, usertags=tags, location=loc, schedule_at=at)
    if t == "video":
        if tr:
            raise CliError("Music is not supported on feed videos — post as a reel instead.", "usage")
        return cl.video_upload(base / item["path"], cap, usertags=tags, location=loc, schedule_at=at)
    if t == "reel":
        if tr:
            return cl.clip_upload_with_music(
                base / item["path"], cap, track=tr, usertags=tags, location=loc, product="music_in_feed",
            )
        return cl.clip_upload(base / item["path"], cap, usertags=tags, location=loc)
    paths = [base / p for p in item["paths"]]
    if tr:
        return cl.album_upload_with_music(paths, cap, track=tr, usertags=tags, location=loc, schedule_at=at)
    return cl.album_upload(paths, cap, usertags=tags, location=loc, schedule_at=at)


def _post_story_item(cl, base: Path, item: dict):
    cap = item.get("caption", "")
    tr = _music_track(cl, item["music"]) if item.get("music") else None
    # for stories the location is a sticker, not a geo tag
    extras = _story_extras(
        cl, item.get("mention", []), item.get("link"), item.get("hashtag"), item.get("location"), item.get("poll"),
    )
    path = base / item["path"]
    if tr:
        if is_video(path):
            return cl.video_upload_to_story_with_music(path, cap, track=tr, **extras)
        return cl.photo_upload_to_story_with_music(
            path, cap, track=tr, duration=float(item.get("duration", 15.0)), **extras
        )
    if is_video(path):
        return cl.video_upload_to_story(path, cap, **extras)
    return cl.photo_upload_to_story(path, cap, **extras)


@app.command(name="queue-add")
@friendly_errors
def queue_add(
    type_: str = typer.Option(..., "--type", "-t", help="photo|video|reel|album|story"),
    paths: list[Path] = typer.Option(..., "--path", "-p", exists=True, help="Media file (repeat for album)"),
    at: str = typer.Option(..., "--at", help="Post at: 'YYYY-MM-DD HH:MM'"),
    caption: str = CaptionOpt,
    location: Optional[str] = LocationOpt,
    tag: list[str] = TagOpt,
    mention: list[str] = typer.Option([], "--mention", "-m", help="Story mention"),
    link: Optional[str] = typer.Option(None, "--link", help="Story link sticker"),
    hashtag: Optional[str] = typer.Option(None, "--hashtag", help="Story hashtag sticker"),
    poll: Optional[str] = typer.Option(None, "--poll", help="Story poll sticker: 'Question|Opt A|Opt B'"),
    music: Optional[str] = typer.Option(None, "--music", help="Attach a song (not available for video posts)"),
):
    """Queue a post for later — local scheduling (works on any account).

    Instagram's native --at scheduling requires a professional account;
    this keeps the post in a local queue until `post queue-run` fires it.
    Run queue-run from cron/launchd/an agent for hands-off scheduling.
    """
    if type_ not in POST_TYPES:
        raise CliError(f"Unknown type '{type_}' — photo|video|reel|album|story", "usage")
    if type_ == "album" and len(paths) < 2:
        raise CliError("Album posts need 2+ files — repeat --path.", "usage")
    if type_ != "album" and len(paths) != 1:
        raise CliError(f"A {type_} post takes exactly one --path file.", "usage")
    if music and type_ == "video":
        raise CliError("Music is not supported on feed videos — use --type reel instead.", "usage")
    if poll and type_ != "story":
        raise CliError("--poll is a story sticker — it only applies to --type story.", "usage")
    if poll:
        parts = [p.strip() for p in poll.split("|")]
        if len(parts) != 3 or not all(parts):
            raise CliError("--poll must be 'Question|Opt A|Opt B' (exactly two options).", "usage")
    at_dt = parse_datetime(at)
    item = {
        "type": type_,
        "caption": read_caption(caption, None),
        "at": at_dt.isoformat(),
        "base": str(Path.cwd()),
        "created": datetime.now().isoformat(timespec="seconds"),
        "done": False,
    }
    if type_ == "album":
        item["paths"] = [str(p.resolve()) for p in paths]
    else:
        item["path"] = str(paths[0].resolve())
    if location:
        item["location"] = location
    if tag:
        item["tags"] = tag
    if mention:
        item["mention"] = mention
    if link:
        item["link"] = link
    if hashtag:
        item["hashtag"] = hashtag
    if poll:
        item["poll"] = poll
    if music:
        item["music"] = music
    q = post_queue.update(lambda items: [*items, item])
    ok(
        f"Queued {type_} for {at_dt} — {len(q)} item(s) in queue. Run `ig post queue-run` when due.",
        index=len(q) - 1, at=item["at"],
    )


@app.command(name="queue")
@friendly_errors
@read_only(deny=("clear_done",))
def queue_list(clear_done: bool = typer.Option(False, "--clear-done", help="Drop completed items")):
    """List the local post queue."""
    if clear_done:
        post_queue.update(lambda items: [i for i in items if not i.get("done")])
        info("Cleared completed items.")
    q = post_queue.load()
    with post_queue.run_lock() as idle:
        rows = [{"index": i, "state": post_queue.status(item, run_active=not idle), **item} for i, item in enumerate(q)]
    if output.JSON_MODE:
        dump_json(rows)
        return
    if not rows:
        console.print("Queue is empty.")
        return
    labels = {"done": "✓ done", "due": "DUE"}
    for row in rows:
        state = f"fail({row.get('attempts', 1)})" if row["state"] == "failed" else labels.get(row["state"], row["state"])
        files = ",".join(Path(p).name for p in row.get("paths") or [row.get("path") or "?"])
        console.print(
            f"  [{row['index']}] {state:11} {row.get('at')}  {row['type']:6} {files}  {(row.get('caption') or '')[:30]}",
            markup=False,
        )
    if any(row["state"] == "interrupted" for row in rows):
        warn(INTERRUPTED_HELP)


INTERRUPTED_HELP = (
    "An interrupted post may already be live. Check your profile, then use "
    "`ig post queue-retry N` to post it again or `ig post queue-rm N` to drop it."
)


def _check_indexes(indexes: list[int], items: list[dict]) -> None:
    bad = [i for i in indexes if i < 0 or i >= len(items)]
    if bad:
        raise CliError(f"No queue item(s) at index {bad} — see `ig post queue`.", "not_found")


@app.command(name="queue-rm")
@friendly_errors
def queue_remove(
    indexes: list[int] = typer.Argument(None, help="Queue index(es) from `post queue`"),
    all_items: bool = typer.Option(False, "--all", help="Clear the entire queue"),
):
    """Remove item(s) from the queue — `ig post queue-rm 0 2` or `--all`."""
    if not indexes and not all_items:
        raise CliError("Pass index(es) to remove, or --all. See `ig post queue`.", "usage")
    removed: list[tuple[int, dict]] = []

    def remove(items: list[dict]) -> list[dict]:
        _check_indexes(indexes or [], items)
        drop = set(range(len(items))) if all_items else set(indexes)
        removed.extend((i, items[i]) for i in sorted(drop))
        return [item for i, item in enumerate(items) if i not in drop]

    post_queue.update(remove)
    if all_items:
        ok(f"Cleared {len(removed)} item(s).", removed=len(removed))
        return
    for i, item in removed:
        ok(f"Removed [{i}] {item['type']} @ {item.get('at')}", index=i)


@app.command(name="queue-retry")
@friendly_errors
def queue_retry(indexes: list[int] = typer.Argument(..., help="Queue index(es) from `post queue`")):
    """Put failed or interrupted item(s) back in the queue.

    An interrupted item may already be live, so check your profile first.
    """
    reset: list[int] = []

    def requeue(items: list[dict]) -> None:
        _check_indexes(indexes, items)
        for i in sorted(set(indexes)):
            if items[i].get("done"):
                raise CliError(f"Item [{i}] is already posted.", "usage")
            items[i].pop("status", None)
            items[i]["attempts"] = 0
            reset.append(i)

    with post_queue.run_lock() as idle:
        if not idle:
            raise CliError("A queue-run is active — retry when it has finished.", "busy")
        post_queue.update(requeue)
    for i in reset:
        ok(f"Item [{i}] is back in the queue.", index=i)


@app.command(name="queue-run")
@friendly_errors
def queue_run(
    all_items: bool = typer.Option(False, "--all", help="Post everything, ignore schedule"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip per-item confirmation on failure"),
    max_attempts: int = typer.Option(
        3, "--max-attempts", help="Skip items that have failed this many times (0 = unlimited)"
    ),
):
    """Post every queued item whose time has come (idempotent — done items skip).

    Designed for cron/launchd/agents: `*/15 * * * * ig post queue-run`.
    Takes an exclusive file lock so overlapping cron runs never double-post,
    marks items in_progress before uploading, and caps retries via --max-attempts.
    Stops at once when Instagram blocks or rate-limits the account.
    """
    with post_queue.run_lock() as locked:
        if not locked:
            info("Another queue-run is already active — skipping.")
            return
        # we hold the run lock, so an item still in_progress belongs to a run that died mid-upload
        items = post_queue.update(_mark_interrupted)
        if any(i.get("status") == "interrupted" for i in items):
            warn(INTERRUPTED_HELP)
        if all_items:
            due = [i for i in items if not i.get("done") and i.get("status") != "interrupted"]
        else:
            due = [i for i in items if post_queue.is_due(i, max_attempts=max_attempts)]
        if not due:
            ok("Nothing due.", posted=0, failed=0)
            return
        failed = _run_queue(get_client(), due, yes)
        ok(f"Queue run complete — {len(due) - failed} posted, {failed} failed.", posted=len(due) - failed, failed=failed)


def _mark_interrupted(items: list[dict]) -> None:
    for item in items:
        if item.get("status") == "in_progress":
            item["status"] = "interrupted"


def _run_queue(cl, due: list[dict], yes: bool) -> int:
    failed = 0
    for item in due:
        info(f"posting queued {item['type']} (was scheduled {item.get('at')}) …")
        tries = int(item.get("attempts", 0))
        post_queue.patch(item["id"], status="in_progress", attempts=tries + 1)
        try:
            posted = _post_manifest_item(cl, Path(item.get("base") or "."), item, native_schedule=False)
        except Exception as e:
            problem = describe(e)
            stop = is_account_stop(e)
            post_queue.patch(
                item["id"],
                status="failed",
                # a blocked account is not this post's fault, so it keeps its attempts
                attempts=tries if stop else tries + 1,
                errors=[*item.get("errors", []), problem.message[:200]],
            )
            err(f"  failed: {problem.message}", problem.code, problem.retryable, id=item["id"])
            failed += 1
            if stop or not _keep_going(yes):
                persist_session(cl)
                raise typer.Exit(1) from e
        else:
            post_queue.patch(
                item["id"],
                status="done", done=True, result=posted.get("url") or f"story {posted['pk']}",
                posted_at=datetime.now().isoformat(timespec="seconds"),
            )
            _report_item(posted, id=item["id"])
        persist_session(cl)
    return failed


@app.command()
@friendly_errors
def note(
    text: str = typer.Argument(..., help="Note text (shows above DM inbox)"),
    close_friends: bool = typer.Option(
        False, "--close-friends", "-c", help="Audience: close friends (default: mutual followers)"
    ),
    music: Optional[str] = typer.Option(None, "--music", help="Attach a song, e.g. 'tame impala patience'"),
):
    """Post an Instagram Note (the thought bubble over the DM inbox).
    --music attaches a song (first catalog match)."""
    from instagrapi.mixins.note import NoteAudience

    cl = get_client()
    aud = NoteAudience.CLOSE_FRIENDS if close_friends else NoteAudience.MUTUAL_FOLLOWERS
    if music:
        tr = _music_track(cl, music)
        n = cl.create_music_note(tr, text, audience=aud)
    else:
        n = cl.create_note(text, audience=aud)
    persist_session(cl)
    ok(f"Note posted: \"{getattr(n, 'text', text)}\" (audience: {'close friends' if close_friends else 'mutual followers'})")


@app.command(name="note-delete")
@friendly_errors
def note_delete(yes: bool = typer.Option(False, "--yes", "-y")):
    """Delete your active Instagram Note."""
    cl = get_client()
    notes = cl.get_notes()
    mine = [n for n in notes if str(getattr(getattr(n, "user", None), "pk", "")) == str(cl.user_id)]
    if not mine:
        ok("No active note to delete.")
        return
    for n in mine:
        text = getattr(n, "text", "")
        if not yes and not typer.confirm(f"Delete note \"{text[:40]}\"?"):
            continue
        cl.delete_note(n.id)
        ok(f"Deleted note ({n.id})")
    persist_session(cl)
