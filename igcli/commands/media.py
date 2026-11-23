"""`ig media` — act on posts: like, comment, save, download, edit, delete."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

import typer

from ..client import friendly_errors, get_client, persist_session
from ..output import (
    want_json,
    console,
    dump_json,
    err,
    ok,
    print_or_json,
    slim_comment,
    slim_media,
    slim_user,
    user_table,
)
from ..util import (
    download_media,
    media_urls,
    resolve_media_id,
    resolve_media_pk,
    resolve_user_id,
)

app = typer.Typer(
    help="Media actions. Refs accept a post URL, shortcode, or pk.",
    no_args_is_help=True,
)

JsonOpt = typer.Option(False, "--json", help="Raw JSON output")


@app.command()
@friendly_errors
def info(ref: str = typer.Argument(..., help="Post URL, shortcode or pk"), as_json: bool = JsonOpt):
    """Show details of a post."""
    cl = get_client()
    m = cl.media_info(resolve_media_pk(cl, ref))
    persist_session(cl)
    if want_json(as_json):
        dump_json(m, slim=slim_media)
        return
    console.print(f"[bold]@{m.user.username}[/bold] — https://instagram.com/p/{m.code}/")
    console.print(f"  pk/id     : {m.pk} / {m.id}")
    console.print(f"  type      : {m.media_type} ({m.product_type or 'feed'})")
    console.print(f"  taken_at  : {m.taken_at}")
    console.print(f"  likes     : {m.like_count}   comments: {m.comment_count}   views: {m.view_count}")
    console.print(f"  caption   : {m.caption_text}")


@app.command()
@friendly_errors
def like(refs: List[str] = typer.Argument(...)):
    """Like one or more posts."""
    cl = get_client()
    for r in refs:
        cl.media_like(resolve_media_id(cl, r))
        ok(f"Liked {r}")
    persist_session(cl)


@app.command()
@friendly_errors
def unlike(refs: List[str] = typer.Argument(...)):
    """Unlike one or more posts."""
    cl = get_client()
    for r in refs:
        cl.media_unlike(resolve_media_id(cl, r))
        ok(f"Unliked {r}")
    persist_session(cl)


@app.command()
@friendly_errors
def comment(
    ref: str = typer.Argument(...),
    text: str = typer.Argument(...),
    reply_to: Optional[int] = typer.Option(None, "--reply-to", help="Comment id to reply to"),
):
    """Comment on a post."""
    cl = get_client()
    c = cl.media_comment(resolve_media_id(cl, ref), text, replied_to_comment_id=reply_to)
    persist_session(cl)
    ok(f"Comment posted (id {c.pk}).")


@app.command(name="comments")
@friendly_errors
def list_comments(
    ref: str = typer.Argument(...),
    count: int = typer.Option(20, "--count", "-n"),
    as_json: bool = JsonOpt,
):
    """List comments on a post."""
    cl = get_client()
    comments = cl.media_comments(resolve_media_id(cl, ref), amount=count)
    persist_session(cl)
    if want_json(as_json):
        dump_json(comments, slim=slim_comment)
        return
    for c in comments:
        console.print(f"{c.pk}  @{c.user.username}: {c.text}  (❤ {c.like_count})")


@app.command(name="comment-pin")
@friendly_errors
def comment_pin(ref: str = typer.Argument(...), comment_pk: int = typer.Argument(...)):
    """Pin a comment on one of your posts (find pks via `media comments`)."""
    cl = get_client()
    cl.comment_pin(resolve_media_id(cl, ref), comment_pk)
    persist_session(cl)
    ok(f"Pinned comment {comment_pk}")


@app.command(name="comment-unpin")
@friendly_errors
def comment_unpin(ref: str = typer.Argument(...), comment_pk: int = typer.Argument(...)):
    """Unpin a comment."""
    cl = get_client()
    cl.comment_unpin(resolve_media_id(cl, ref), comment_pk)
    persist_session(cl)
    ok(f"Unpinned comment {comment_pk}")


@app.command(name="comment-delete")
@friendly_errors
def comment_delete(
    ref: str = typer.Argument(...),
    comment_pks: List[int] = typer.Argument(..., help="Comment pk(s) to delete"),
):
    """Delete comments from one of your posts."""
    cl = get_client()
    cl.comment_bulk_delete(resolve_media_id(cl, ref), comment_pks)
    persist_session(cl)
    ok(f"Deleted {len(comment_pks)} comment(s)")


@app.command(name="comment-like")
@friendly_errors
def comment_like(comment_pk: int = typer.Argument(...)):
    """Like a comment (get pks via `media comments`)."""
    cl = get_client()
    cl.comment_like(comment_pk)
    persist_session(cl)
    ok(f"Liked comment {comment_pk}")


@app.command()
@friendly_errors
def likers(ref: str = typer.Argument(...), as_json: bool = JsonOpt):
    """Who liked a post."""
    cl = get_client()
    users = cl.media_likers(resolve_media_id(cl, ref))
    persist_session(cl)
    print_or_json(as_json, users, user_table, slim=slim_user)


@app.command()
@friendly_errors
def save(refs: List[str] = typer.Argument(...), collection: Optional[int] = typer.Option(None, "--collection")):
    """Save posts (optionally to a collection pk)."""
    cl = get_client()
    for r in refs:
        cl.media_save(resolve_media_id(cl, r), collection_pk=collection)
        ok(f"Saved {r}")
    persist_session(cl)


@app.command()
@friendly_errors
def unsave(refs: List[str] = typer.Argument(...)):
    """Remove posts from saved."""
    cl = get_client()
    for r in refs:
        cl.media_unsave(resolve_media_id(cl, r))
        ok(f"Unsaved {r}")
    persist_session(cl)


@app.command()
@friendly_errors
def archive(refs: List[str] = typer.Argument(...)):
    """Archive your posts."""
    cl = get_client()
    for r in refs:
        cl.media_archive(resolve_media_id(cl, r))
        ok(f"Archived {r}")
    persist_session(cl)


@app.command()
@friendly_errors
def unarchive(refs: List[str] = typer.Argument(...)):
    """Unarchive your posts."""
    cl = get_client()
    for r in refs:
        cl.media_unarchive(resolve_media_id(cl, r))
        ok(f"Unarchived {r}")
    persist_session(cl)


@app.command()
@friendly_errors
def edit(
    ref: str = typer.Argument(...),
    caption: Optional[str] = typer.Option(None, "--caption", "-c"),
):
    """Edit your post's caption."""
    if caption is None:
        from ..output import err

        err("Nothing to update — pass --caption.")
        raise typer.Exit(1)
    cl = get_client()
    cl.media_edit(resolve_media_id(cl, ref), caption)
    persist_session(cl)
    ok("Caption updated.")


@app.command()
@friendly_errors
def pin(ref: str = typer.Argument(...)):
    """Pin a post to your profile."""
    cl = get_client()
    cl.media_pin(resolve_media_pk(cl, ref))
    persist_session(cl)
    ok("Pinned.")


@app.command()
@friendly_errors
def unpin(ref: str = typer.Argument(...)):
    """Unpin a post from your profile."""
    cl = get_client()
    cl.media_unpin(resolve_media_pk(cl, ref))
    persist_session(cl)
    ok("Unpinned.")


@app.command()
@friendly_errors
def delete(ref: str = typer.Argument(...), yes: bool = typer.Option(False, "--yes", "-y")):
    """Delete your post."""
    if not yes and not typer.confirm(f"Delete {ref}? This cannot be undone."):
        raise typer.Abort()
    cl = get_client()
    cl.media_delete(resolve_media_id(cl, ref))
    persist_session(cl)
    ok("Deleted.")


@app.command()
@friendly_errors
def download(
    ref: str = typer.Argument(..., help="Post/reel URL, shortcode or pk"),
    out: Path = typer.Option(Path("."), "--out", "-o"),
):
    """Download a post (photo, video, reel or album)."""
    cl = get_client()
    pk = resolve_media_pk(cl, ref)
    m = cl.media_info(pk)
    for p in download_media(cl, m, out):
        ok(f"Saved {p}")
    persist_session(cl)


@app.command()
@friendly_errors
def share(
    ref: str = typer.Argument(..., help="Post/reel URL, shortcode or pk"),
    to: List[str] = typer.Option(..., "--to", "-t", help="Username(s) to share with"),
):
    """Share a post via DM to one or more users."""
    cl = get_client()
    m = cl.media_info(resolve_media_pk(cl, ref))
    uids = [resolve_user_id(cl, u) for u in to]
    mtype = "video" if getattr(m, "media_type", 1) == 2 else "photo"
    cl.direct_media_share(str(m.pk), user_ids=uids, media_type=mtype)
    persist_session(cl)
    ok(f"Shared {ref} with {', '.join(to)}")


@app.command()
@friendly_errors
def view(
    ref: str = typer.Argument(..., help="Post/reel URL, shortcode or pk"),
    width: int = typer.Option(60, "--width", "-w", help="Render width in columns"),
):
    """View a post's image(s) directly in the terminal.

    Renders ANSI truecolor art. For videos/reels the thumbnail frame is
    shown (piping to a player like `ig media url REF | mpv -` plays video).
    """
    cl = get_client()
    m = cl.media_info(resolve_media_pk(cl, ref))
    persist_session(cl)
    urls = media_urls(m)
    if not urls:
        err("No viewable media on this post.")
        raise typer.Exit(1)
    from ..render import show

    for i, u in enumerate(urls):
        if len(urls) > 1:
            console.print(f"[dim]— {i + 1}/{len(urls)} —[/dim]")
        try:
            show(u, width=width)
        except Exception as e:
            err(f"Could not render item {i + 1}: {e}")


@app.command()
@friendly_errors
def url(
    ref: str = typer.Argument(..., help="Post/reel URL, shortcode or pk"),
    open_browser: bool = typer.Option(False, "--open", "-o", help="Open in browser"),
    as_json: bool = JsonOpt,
):
    """Print direct media URLs (one per item for albums)."""
    cl = get_client()
    m = cl.media_info(resolve_media_pk(cl, ref))
    persist_session(cl)
    urls = media_urls(m)
    if want_json(as_json):
        dump_json(urls)
        return
    if open_browser:
        import webbrowser

        for u in urls:
            webbrowser.open(u)
        ok(f"Opened {len(urls)} URL(s) in browser.")
    else:
        for u in urls:
            console.print(u)
