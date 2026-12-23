"""`ig story` — view, download and manage stories."""

from __future__ import annotations

from pathlib import Path

import typer

from ..client import friendly_errors, get_client, persist_session, read_only
from ..errors import CliError, is_account_stop
from ..ops import story_pks_for
from ..output import (
    console,
    err,
    esc,
    info,
    ok,
    print_or_json,
    slim_story,
    slim_user,
    story_table,
    user_table,
    want_json,
)
from ..util import resolve_user_id

app = typer.Typer(help="Stories: tray, view, download, viewers, delete.", no_args_is_help=True)

JsonOpt = typer.Option(False, "--json", help="Raw JSON output")


@app.command()
@friendly_errors
@read_only()
def tray(as_json: bool = JsonOpt):
    """Who currently has stories (your stories tray)."""
    cl = get_client()
    data = cl.get_reels_tray_feed()
    persist_session(cl)
    tray_items = data.get("tray", [])
    if want_json(as_json):
        print_or_json(True, tray_items, None)
        return
    for item in tray_items:
        u = item.get("user", {})
        count = len(item.get("items", []))
        console.print(f"@{u.get('username')} — {count} item(s)", markup=False)


@app.command(name="list")
@friendly_errors
@read_only()
def list_stories(
    username: str = typer.Argument(..., help="Username"),
    as_json: bool = JsonOpt,
):
    """List a user's active stories."""
    cl = get_client()
    stories = cl.user_stories(resolve_user_id(cl, username))
    persist_session(cl)
    print_or_json(as_json, stories, story_table, slim=slim_story)


@app.command()
@friendly_errors
@read_only(force={"mark_seen": False})
def view(
    username: str = typer.Argument(..., help="Username"),
    mark_seen: bool = typer.Option(True, "--seen/--no-seen", help="Mark stories as viewed"),
    inline: bool = typer.Option(False, "--inline", "-i", help="Render story images in the terminal"),
    width: int = typer.Option(50, "--width", "-w", help="Render width in columns"),
    as_json: bool = JsonOpt,
):
    """View a user's stories (URLs printed; marks them seen unless --no-seen)."""
    cl = get_client()
    stories = cl.user_stories(resolve_user_id(cl, username))
    if mark_seen and stories:
        cl.story_seen([int(s.pk) for s in stories])
    persist_session(cl)
    if inline and not want_json(as_json):
        from ..render import show

        for s in stories:
            url = getattr(s, "thumbnail_url", None) or getattr(s, "video_url", None)
            if url:
                try:
                    show(str(url), width=width)
                except Exception as e:
                    console.print(f"[dim]story {s.pk}: could not render ({esc(e)})[/dim]")
        return
    print_or_json(as_json, stories, story_table, slim=slim_story)


@app.command()
@friendly_errors
def download(
    target: str = typer.Argument(..., help="Username, story URL, or story pk"),
    out: Path = typer.Option(Path("."), "--out", "-o", help="Output directory"),
):
    """Download stories. A username downloads all their active stories."""
    cl = get_client()
    out.mkdir(parents=True, exist_ok=True)
    if "instagram.com" in target or "/stories/" in target:
        p = cl.story_download_by_url(target, folder=out)
        ok(f"Saved {p}", file=str(p))
    elif target.isdigit():
        p = cl.story_download(target, folder=out)
        ok(f"Saved {p}", file=str(p))
    else:
        stories = cl.user_stories(resolve_user_id(cl, target))
        if not stories:
            ok("No active stories.")
            return
        for s in stories:
            p = cl.story_download(str(s.pk), folder=out)
            ok(f"Saved {p}", file=str(p))
    persist_session(cl)


@app.command()
@friendly_errors
@read_only()
def viewers(story_pk: int = typer.Argument(...), as_json: bool = JsonOpt):
    """Who viewed one of your stories."""
    cl = get_client()
    viewers = cl.story_viewers(story_pk)
    persist_session(cl)
    print_or_json(as_json, viewers, user_table, slim=slim_user)


@app.command()
@friendly_errors
def like(
    target: str = typer.Argument(..., help="Username (likes all their stories) or story pk with --pk"),
    pk: bool = typer.Option(False, "--pk", help="Treat target as a story pk"),
):
    """Like stories — `ig story like <username>` likes all active stories."""
    cl = get_client()
    pks = story_pks_for(cl, target) if not pk else [target]
    if not pks:
        raise CliError(f"No active stories for {target}", "not_found")
    n = sum(1 for p in pks if cl.story_like(str(p)))
    persist_session(cl)
    ok(f"Liked {n} story(ies)")


@app.command()
@friendly_errors
def unlike(
    target: str = typer.Argument(..., help="Username or story pk with --pk"),
    pk: bool = typer.Option(False, "--pk", help="Treat target as a story pk"),
):
    """Unlike stories — `ig story unlike <username>` unlikes all active stories."""
    cl = get_client()
    pks = story_pks_for(cl, target) if not pk else [target]
    n = sum(1 for p in pks if cl.story_unlike(str(p)))
    persist_session(cl)
    ok(f"Unliked {n} story(ies)")


@app.command()
@friendly_errors
def share(
    target: str = typer.Argument(..., help="Username whose story to share (or story pk with --pk)"),
    to: list[str] = typer.Option(..., "--to", "-t", help="Username(s) to share with via DM"),
    pk: bool = typer.Option(False, "--pk", help="Treat target as a story pk"),
    all_stories: bool = typer.Option(False, "--all", help="Share all their active stories (default: latest)"),
):
    """Share a story via DM — `ig story share <user> --to friend`."""
    cl = get_client()
    pks = [target] if pk else story_pks_for(cl, target, all_stories=all_stories)
    if not pks:
        raise CliError(f"No active stories for {target}", "not_found")
    uids = [(u, resolve_user_id(cl, u)) for u in to]
    sent, failed = 0, 0
    for name, uid in uids:
        for p in pks:
            try:
                cl.direct_story_share(str(p), user_ids=[uid])
                sent += 1
            except Exception as e:
                if is_account_stop(e):
                    raise
                failed += 1
                err(f"@{name}: {str(e)[:120]}")
    persist_session(cl)
    if sent:
        ok(f"Shared {len(pks)} story(ies) — {sent} sent, {failed} failed.", sent=sent, failed=failed)
        if failed:
            info("If a share failed: the story may not be reshareable, or that account may not accept DMs from you.")
    else:
        err("All shares failed — story may not be reshareable, or recipients may not accept DMs from you.")
        raise typer.Exit(1)


@app.command()
@friendly_errors
def delete(story_pk: int = typer.Argument(...), yes: bool = typer.Option(False, "--yes", "-y")):
    """Delete one of your stories."""
    if not yes and not typer.confirm(f"Delete story {story_pk}?"):
        raise typer.Abort()
    cl = get_client()
    cl.story_delete(str(story_pk))
    persist_session(cl)
    ok("Story deleted.")
