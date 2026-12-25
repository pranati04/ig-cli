"""`ig media` — act on posts: like, comment, save, download, edit, delete."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer

from ..bulk import DelayOpt, for_each
from ..client import friendly_errors, get_client, persist_session, read_only
from ..errors import CliError
from ..ops import share_media_via_dm
from ..output import (
    console,
    dump_json,
    err,
    esc,
    ok,
    print_or_json,
    slim_comment,
    slim_media,
    slim_user,
    user_table,
    want_json,
)
from ..util import (
    download_media,
    media_urls,
    resolve_media_id,
    resolve_media_pk,
)

app = typer.Typer(
    help="Media actions. Refs accept a post URL, shortcode, or pk.",
    no_args_is_help=True,
)

JsonOpt = typer.Option(False, "--json", help="Raw JSON output")


@app.command()
@friendly_errors
@read_only()
def info(ref: str = typer.Argument(..., help="Post URL, shortcode or pk"), as_json: bool = JsonOpt):
    """Show details of a post."""
    cl = get_client()
    m = cl.media_info(resolve_media_pk(cl, ref))
    persist_session(cl)
    if want_json(as_json):
        dump_json(m, slim=slim_media)
        return
    console.print(f"[bold]@{esc(m.user.username)}[/bold] — https://instagram.com/p/{esc(m.code)}/")
    console.print(f"  pk/id     : {m.pk} / {m.id}", markup=False)
    console.print(f"  type      : {m.media_type} ({m.product_type or 'feed'})", markup=False)
    console.print(f"  taken_at  : {m.taken_at}", markup=False)
    console.print(f"  likes     : {m.like_count}   comments: {m.comment_count}   views: {m.view_count}", markup=False)
    console.print(f"  caption   : {m.caption_text}", markup=False)


@app.command()
@friendly_errors
def like(refs: list[str] = typer.Argument(...), delay: float = DelayOpt):
    """Like one or more posts."""
    cl = get_client()
    for_each(refs, lambda r: cl.media_like(resolve_media_id(cl, r)), "Liked", delay)
    persist_session(cl)


@app.command()
@friendly_errors
def unlike(refs: list[str] = typer.Argument(...), delay: float = DelayOpt):
    """Unlike one or more posts."""
    cl = get_client()
    for_each(refs, lambda r: cl.media_unlike(resolve_media_id(cl, r)), "Unliked", delay)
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
    ok(f"Comment posted (id {c.pk}).", comment_id=str(c.pk))


@app.command(name="comments")
@friendly_errors
@read_only()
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
        console.print(f"{c.pk}  @{c.user.username}: {c.text}  (❤ {c.like_count})", markup=False)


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
    comment_pks: list[int] = typer.Argument(..., help="Comment pk(s) to delete"),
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
@read_only()
def likers(ref: str = typer.Argument(...), as_json: bool = JsonOpt):
    """Who liked a post."""
    cl = get_client()
    users = cl.media_likers(resolve_media_id(cl, ref))
    persist_session(cl)
    print_or_json(as_json, users, user_table, slim=slim_user)


@app.command()
@friendly_errors
def save(
    refs: list[str] = typer.Argument(...),
    collection: Optional[int] = typer.Option(None, "--collection"),
    delay: float = DelayOpt,
):
    """Save posts (optionally to a collection pk)."""
    cl = get_client()
    for_each(refs, lambda r: cl.media_save(resolve_media_id(cl, r), collection_pk=collection), "Saved", delay)
    persist_session(cl)


@app.command()
@friendly_errors
def unsave(refs: list[str] = typer.Argument(...), delay: float = DelayOpt):
    """Remove posts from saved."""
    cl = get_client()
    for_each(refs, lambda r: cl.media_unsave(resolve_media_id(cl, r)), "Unsaved", delay)
    persist_session(cl)


@app.command()
@friendly_errors
def archive(refs: list[str] = typer.Argument(...), delay: float = DelayOpt):
    """Archive your posts."""
    cl = get_client()
    for_each(refs, lambda r: cl.media_archive(resolve_media_id(cl, r)), "Archived", delay)
    persist_session(cl)


@app.command()
@friendly_errors
def unarchive(refs: list[str] = typer.Argument(...), delay: float = DelayOpt):
    """Unarchive your posts."""
    cl = get_client()
    for_each(refs, lambda r: cl.media_unarchive(resolve_media_id(cl, r)), "Unarchived", delay)
    persist_session(cl)


@app.command()
@friendly_errors
def edit(
    ref: str = typer.Argument(...),
    caption: Optional[str] = typer.Option(None, "--caption", "-c"),
):
    """Edit your post's caption."""
    if caption is None:
        raise CliError("Nothing to update — pass --caption.", "usage")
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
        ok(f"Saved {p}", file=str(p))
    persist_session(cl)


@app.command()
@friendly_errors
def share(
    ref: str = typer.Argument(..., help="Post/reel URL, shortcode or pk"),
    to: list[str] = typer.Option(..., "--to", "-t", help="Username(s) to share with"),
):
    """Share a post via DM to one or more users."""
    cl = get_client()
    share_media_via_dm(cl, ref, to)
    persist_session(cl)
    ok(f"Shared {ref} with {', '.join(to)}")


@app.command()
@friendly_errors
@read_only()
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
        raise CliError("No viewable media on this post.", "not_found")
    if want_json(False):
        dump_json({"pk": str(m.pk), "urls": urls})
        return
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
@read_only(deny=("open_browser",))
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
