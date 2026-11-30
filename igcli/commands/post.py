"""`ig post` — publishing and automation."""

from __future__ import annotations

import contextlib
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None  # type: ignore[assignment]

import typer
from instagrapi.types import (
    StoryHashtag,
    StoryLink,
    StoryLocation,
    StoryMention,
    StoryPoll,
    UserShort,
)

from .. import output
from ..client import friendly_errors, get_client, persist_session
from ..output import console, err, info, ok
from ..state import load_state, save_state, state_path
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
            err("Poll needs format: --poll 'Question|Option A|Option B'")
            raise typer.Exit(1)
        kwargs["polls"] = [
            StoryPoll(
                question=parts[0],
                options=[{"text": t, "count": 0} for t in parts[1:]],
                x=0.5, y=0.5, width=0.7, height=0.3,
            )
        ]
    return kwargs


def _music_track(cl, query: str):
    tracks = cl.search_music(query)
    if not tracks:
        err(f"No music found for '{query}'")
        raise typer.Exit(1)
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
    ok(f"Photo posted: https://instagram.com/p/{media.code}/ (pk {media.pk})")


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
    ok(f"Video posted: https://instagram.com/p/{media.code}/ (pk {media.pk})")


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
    ok(f"Reel posted: https://instagram.com/reel/{media.code}/ (pk {media.pk})")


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
    ok(f"Album posted: https://instagram.com/p/{media.code}/ (pk {media.pk})")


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
    ok(f"Story posted (pk {s.pk})")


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
    ok(f"Shared {ref} to your story (story pk {s.pk})")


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
        err("Manifest must be a JSON list.")
        raise typer.Exit(1)

    base = manifest.parent
    valid_types = {"photo", "video", "reel", "album", "story"}
    for i, item in enumerate(items):
        t = item.get("type")
        if t not in valid_types:
            err(f"Item {i}: unknown type {t!r} (expected one of {sorted(valid_types)})")
            raise typer.Exit(1)
        paths = item.get("paths") or [item.get("path")]
        if not all(paths):
            err(f"Item {i}: missing 'path'/'paths'.")
            raise typer.Exit(1)
        for p in paths:
            if not (base / p).exists():
                err(f"Item {i}: file not found: {base / p}")
                raise typer.Exit(1)

    if dry_run:
        ok(f"Manifest OK — {len(items)} item(s).")
        for i, item in enumerate(items):
            console.print(f"  {i}: {item['type']} {item.get('path') or item.get('paths')}", markup=False)
        return

    cl = get_client()
    for i, item in enumerate(items):
        info(f"[{i + 1}/{len(items)}] posting {item['type']} …")
        try:
            m = _post_manifest_item(cl, base, item)
            if m is not None:
                ok(f"  https://instagram.com/p/{m.code}/ (pk {m.pk})")
        except typer.Exit as e:
            if stop_on_error:
                raise
            if not yes and not output.JSON_MODE and sys.stdin.isatty() and not typer.confirm("Continue with remaining items?", default=True):
                raise typer.Exit(e.exit_code or 1)
        except Exception as e:
            err(f"  item {i} failed: {e}")
            if stop_on_error:
                raise typer.Exit(1)
            if not yes and not output.JSON_MODE and sys.stdin.isatty() and not typer.confirm("Continue with remaining items?", default=True):
                raise typer.Exit(1)
        persist_session(cl)
        if i < len(items) - 1 and delay:
            time.sleep(delay)
    ok("Batch complete.")


def _post_manifest_item(cl, base: Path, item: dict, native_schedule: bool = True):
    """Post one manifest item (photo/video/reel/album/story). Returns Media or None."""
    t = item["type"]
    cap = item.get("caption", "")
    tags = parse_usertags(cl, item.get("tags", []))
    # for stories the location is a sticker (handled in _story_extras), not a geo tag
    loc = resolve_location(cl, item["location"]) if item.get("location") and t != "story" else None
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
            err("Music is not supported on feed videos — post as a reel instead.")
            raise typer.Exit(1)
        return cl.video_upload(base / item["path"], cap, usertags=tags, location=loc, schedule_at=at)
    if t == "reel":
        if tr:
            return cl.clip_upload_with_music(
                base / item["path"], cap, track=tr, usertags=tags, location=loc, product="music_in_feed",
            )
        return cl.clip_upload(base / item["path"], cap, usertags=tags, location=loc)
    if t == "album":
        paths = [base / p for p in item["paths"]]
        if tr:
            return cl.album_upload_with_music(paths, cap, track=tr, usertags=tags, location=loc, schedule_at=at)
        return cl.album_upload(paths, cap, usertags=tags, location=loc, schedule_at=at)
    extras = _story_extras(
        cl, item.get("mention", []), item.get("link"), item.get("hashtag"),
        item.get("location") if t == "story" else None, item.get("poll"),
    )
    path = base / item["path"]
    if tr:
        if is_video(path):
            s = cl.video_upload_to_story_with_music(path, cap, track=tr, **extras)
        else:
            s = cl.photo_upload_to_story_with_music(
                path, cap, track=tr, duration=float(item.get("duration", 15.0)), **extras
            )
    elif is_video(path):
        s = cl.video_upload_to_story(path, cap, **extras)
    else:
        s = cl.photo_upload_to_story(path, cap, **extras)
    ok(f"  story pk {s.pk}")
    return None


def _load_queue() -> list:
    return load_state("post_queue", [])


def _save_queue(items: list) -> None:
    save_state("post_queue", items)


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
    if type_ not in {"photo", "video", "reel", "album", "story"}:
        err(f"Unknown type '{type_}' — photo|video|reel|album|story")
        raise typer.Exit(1)
    if type_ == "album" and len(paths) < 2:
        err("Album posts need 2+ files — repeat --path.")
        raise typer.Exit(1)
    if type_ != "album" and len(paths) != 1:
        err(f"A {type_} post takes exactly one --path file.")
        raise typer.Exit(1)
    if music and type_ == "video":
        err("Music is not supported on feed videos — use --type reel instead.")
        raise typer.Exit(1)
    if poll and type_ != "story":
        err("--poll is a story sticker — it only applies to --type story.")
        raise typer.Exit(1)
    if poll:
        parts = [p.strip() for p in poll.split("|")]
        if len(parts) != 3 or not all(parts):
            err("--poll must be 'Question|Opt A|Opt B' (exactly two options).")
            raise typer.Exit(1)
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
    q = _load_queue()
    q.append(item)
    _save_queue(q)
    ok(f"Queued {type_} for {at_dt} — {len(q)} item(s) in queue. Run `ig post queue-run` when due.")


@app.command(name="queue")
@friendly_errors
def queue_list(clear_done: bool = typer.Option(False, "--clear-done", help="Drop completed items")):
    """List the local post queue."""
    q = _load_queue()
    if clear_done:
        q = [i for i in q if not i.get("done")]
        _save_queue(q)
        ok("Cleared completed items.")
    if not q:
        console.print("Queue is empty.")
        return
    for i, item in enumerate(q):
        if item.get("done"):
            status = "✓ done"
        elif item.get("status") == "in_progress":
            status = "running"
        elif item.get("status") == "failed":
            status = f"fail({item.get('attempts', 1)})"
        elif _queue_due(item):
            status = "DUE"
        else:
            status = "waiting"
        f = item.get("path") or ",".join(Path(p).name for p in item.get("paths", []))
        console.print(
            f"  [{i}] {status:8} {item['at']}  {item['type']:6} {Path(f).name}  {(item.get('caption') or '')[:30]}",
            markup=False,
        )


@app.command(name="queue-rm")
@friendly_errors
def queue_remove(
    indexes: list[int] = typer.Argument(None, help="Queue index(es) from `post queue`"),
    all_items: bool = typer.Option(False, "--all", help="Clear the entire queue"),
):
    """Remove item(s) from the queue — `ig post queue-rm 0 2` or `--all`."""
    q = _load_queue()
    if all_items:
        _save_queue([])
        ok(f"Cleared {len(q)} item(s).")
        return
    indexes = indexes or []
    if not indexes:
        err("Pass index(es) to remove, or --all. See `ig post queue`.")
        raise typer.Exit(1)
    bad = [i for i in indexes if i < 0 or i >= len(q)]
    if bad:
        err(f"No queue item(s) at index {bad} — see `ig post queue`.")
        raise typer.Exit(1)
    for i in sorted(set(indexes), reverse=True):
        removed = q.pop(i)
        ok(f"Removed [{i}] {removed['type']} @ {removed.get('at')}")
    _save_queue(q)


def _queue_due(item: dict, max_attempts: int = 3) -> bool:
    if item.get("done") or item.get("status") == "in_progress":
        return False
    if max_attempts > 0 and item.get("attempts", 0) >= max_attempts:
        return False
    try:
        return datetime.fromisoformat(item["at"]).replace(tzinfo=None) <= datetime.now()
    except (KeyError, ValueError):
        return False


@contextlib.contextmanager
def _queue_lock():
    """Exclusive non-blocking lock so overlapping cron runs never double-post."""
    lock_path = state_path("post_queue").with_suffix(".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fh = lock_path.open("a+")
    acquired = False
    try:
        if fcntl is not None:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
            except BlockingIOError:
                yield False
                return
        else:
            acquired = True
        yield True
    finally:
        if acquired and fcntl is not None:
            with contextlib.suppress(OSError):
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        fh.close()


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
    """
    with _queue_lock() as locked:
        if not locked:
            info("Another queue-run is already active — skipping.")
            return
        q = _load_queue()
        due = [
            (i, it)
            for i, it in enumerate(q)
            if (all_items and not it.get("done") and it.get("status") != "in_progress")
            or _queue_due(it, max_attempts=max_attempts)
        ]
        if not due:
            ok("Nothing due.")
            return
        cl = get_client()
        for _idx, item in due:
            info(f"posting queued {item['type']} (was scheduled {item.get('at')}) …")
            item["status"] = "in_progress"
            item["attempts"] = int(item.get("attempts", 0)) + 1
            _save_queue(q)
            try:
                m = _post_manifest_item(cl, Path(item.get("base") or "."), item, native_schedule=False)
                item["done"] = True
                item["status"] = "done"
                item["posted_at"] = datetime.now().isoformat(timespec="seconds")
                if m is not None:
                    item["result"] = f"https://instagram.com/p/{m.code}/"
                    ok(f"  {item['result']}")
            except typer.Exit as e:
                item["status"] = "failed"
                item.setdefault("errors", []).append(f"exit {e.exit_code}")
                _save_queue(q)
                if not yes and not output.JSON_MODE and sys.stdin.isatty() and not typer.confirm("Continue?", default=True):
                    raise typer.Exit(e.exit_code or 1)
            except Exception as e:
                item["status"] = "failed"
                item.setdefault("errors", []).append(str(e)[:200])
                _save_queue(q)
                err(f"  failed: {e}")
                if not yes and not output.JSON_MODE and sys.stdin.isatty() and not typer.confirm("Continue?", default=True):
                    raise typer.Exit(1)
            _save_queue(q)
            persist_session(cl)
        ok("Queue run complete.")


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
