"""`ig user` — profiles, follows, blocks, requests."""

from __future__ import annotations

from pathlib import Path

import typer
from instagrapi.exceptions import ClientNotFoundError, FeedbackRequired, LoginRequired, RateLimitError

from ..client import friendly_errors, get_client, persist_session
from ..output import (
    console,
    dump_json,
    err,
    esc,
    media_table,
    ok,
    print_or_json,
    slim_media,
    slim_user,
    user_table,
    want_json,
    warn,
)
from ..state import load_json, save_json, state_path
from ..util import resolve_user_id, self_user_id

app = typer.Typer(help="Users: info, followers, follow/unfollow, requests.", no_args_is_help=True)

JsonOpt = typer.Option(False, "--json", help="Raw JSON output")


def _uid_or_me(cl, username: str) -> int:
    return resolve_user_id(cl, username) if username else self_user_id(cl)


@app.command()
@friendly_errors
def info(username: str = typer.Argument("", help="Username (default: you)"), as_json: bool = JsonOpt):
    """Show a user's profile."""
    cl = get_client()
    u = cl.user_info(_uid_or_me(cl, username))
    persist_session(cl)
    if want_json(as_json):
        dump_json(u, slim=slim_user)
        return
    console.print(f"[bold]@{esc(u.username)}[/bold] — {esc(u.full_name)} {'✔' if u.is_verified else ''}")
    console.print(f"  pk         : {u.pk}", markup=False)
    console.print(f"  posts      : {u.media_count}", markup=False)
    console.print(f"  followers  : {u.follower_count}", markup=False)
    console.print(f"  following  : {u.following_count}", markup=False)
    console.print(f"  private    : {u.is_private}", markup=False)
    console.print(f"  bio        : {u.biography}", markup=False)
    if u.external_url:
        console.print(f"  url        : {u.external_url}", markup=False)


@app.command()
@friendly_errors
def followers(
    username: str = typer.Argument(""),
    count: int = typer.Option(50, "--count", "-n"),
    as_json: bool = JsonOpt,
):
    """List followers."""
    cl = get_client()
    users = cl.user_followers_v1(_uid_or_me(cl, username), amount=count)
    persist_session(cl)
    print_or_json(as_json, users, user_table, slim=slim_user)


@app.command()
@friendly_errors
def following(
    username: str = typer.Argument(""),
    count: int = typer.Option(50, "--count", "-n"),
    as_json: bool = JsonOpt,
):
    """List who a user follows."""
    cl = get_client()
    users = cl.user_following_v1(_uid_or_me(cl, username), amount=count)
    persist_session(cl)
    print_or_json(as_json, users, user_table, slim=slim_user)


@app.command()
@friendly_errors
def follow(usernames: list[str] = typer.Argument(...)):
    """Follow one or more users."""
    cl = get_client()
    for name in usernames:
        cl.user_follow(resolve_user_id(cl, name))
        ok(f"Followed {name}")
    persist_session(cl)


@app.command()
@friendly_errors
def unfollow(usernames: list[str] = typer.Argument(...)):
    """Unfollow one or more users."""
    cl = get_client()
    for name in usernames:
        cl.user_unfollow(resolve_user_id(cl, name))
        ok(f"Unfollowed {name}")
    persist_session(cl)


def _restrict(cl, uid: str, undo: bool = False):
    verb = "unrestrict" if undo else "restrict"
    return cl.private_request(
        f"friendships/{verb}/{uid}/",
        {"user_id": uid, "container_module": "profile"},
    )


@app.command()
@friendly_errors
def block(usernames: list[str] = typer.Argument(...)):
    """Block one or more users (falls back to restrict — soft block — if the
    hard-block endpoint 404s, which is currently broken upstream)."""
    cl = get_client()
    for name in usernames:
        uid = resolve_user_id(cl, name)
        try:
            cl.user_block(uid)
            ok(f"Blocked {name}")
        except (FeedbackRequired, RateLimitError, LoginRequired):
            raise
        except ClientNotFoundError:
            _restrict(cl, uid)
            warn(f"Hard-block endpoint is broken upstream — restricted @{name} instead "
                 "(hides their comments, moves DMs to requests). `ig user unblock` clears it.")
            ok(f"Restricted {name}")
        except Exception as e:
            if "404" in str(e):
                _restrict(cl, uid)
                warn(f"Hard-block endpoint is broken upstream — restricted @{name} instead "
                     "(hides their comments, moves DMs to requests). `ig user unblock` clears it.")
                ok(f"Restricted {name}")
            else:
                raise
    persist_session(cl)


@app.command()
@friendly_errors
def unblock(usernames: list[str] = typer.Argument(...)):
    """Unblock/unrestrict one or more users."""
    cl = get_client()
    for name in usernames:
        uid = resolve_user_id(cl, name)
        done = False
        try:
            cl.user_unblock(uid)
            done = True
        except Exception:
            pass
        try:
            _restrict(cl, uid, undo=True)
            done = True
        except Exception:
            pass
        if done:
            ok(f"Unblocked {name}")
        else:
            err(f"Could not unblock {name}")
    persist_session(cl)


@app.command()
@friendly_errors
def restrict(usernames: list[str] = typer.Argument(...)):
    """Restrict users (soft block — hidden comments, DMs to requests)."""
    cl = get_client()
    for name in usernames:
        _restrict(cl, resolve_user_id(cl, name))
        ok(f"Restricted {name}")
    persist_session(cl)


@app.command()
@friendly_errors
def unrestrict(usernames: list[str] = typer.Argument(...)):
    """Remove restrict on users."""
    cl = get_client()
    for name in usernames:
        _restrict(cl, resolve_user_id(cl, name), undo=True)
        ok(f"Unrestricted {name}")
    persist_session(cl)


@app.command(name="remove-follower")
@friendly_errors
def remove_follower(username: str = typer.Argument(...)):
    """Remove a follower from your account."""
    cl = get_client()
    cl.user_remove_follower(resolve_user_id(cl, username))
    persist_session(cl)
    ok(f"Removed follower {username}.")


@app.command()
@friendly_errors
def requests(as_json: bool = JsonOpt):
    """List pending follow requests (private accounts)."""
    cl = get_client()
    users = cl.user_follow_requests()
    persist_session(cl)
    print_or_json(as_json, users, user_table, slim=slim_user)


@app.command()
@friendly_errors
def approve(usernames: list[str] = typer.Argument(...)):
    """Approve follow requests."""
    cl = get_client()
    for name in usernames:
        cl.user_follow_request_approve(resolve_user_id(cl, name))
        ok(f"Approved {name}")
    persist_session(cl)


@app.command()
@friendly_errors
def decline(usernames: list[str] = typer.Argument(...)):
    """Decline follow requests."""
    cl = get_client()
    for name in usernames:
        cl.user_follow_request_decline(resolve_user_id(cl, name))
        ok(f"Declined {name}")
    persist_session(cl)


@app.command()
@friendly_errors
def highlights(
    username: str = typer.Argument(...),
    as_json: bool = JsonOpt,
):
    """List a user's story highlights."""
    cl = get_client()
    hl = cl.user_highlights(resolve_user_id(cl, username))
    persist_session(cl)
    if want_json(as_json):
        dump_json(hl)
        return
    for h in hl:
        console.print(f"{h.pk}  {h.title}  ({h.media_count} items)", markup=False)


@app.command()
@friendly_errors
def friendship(username: str = typer.Argument(...), as_json: bool = JsonOpt):
    """Your relationship with a user (following, blocked, etc.)."""
    cl = get_client()
    rel = cl.user_friendship_v1(resolve_user_id(cl, username))
    persist_session(cl)
    if want_json(as_json):
        dump_json(rel)
        return
    console.print(rel)


@app.command()
@friendly_errors
def mute(
    usernames: list[str] = typer.Argument(...),
    posts: bool = typer.Option(True, "--posts/--no-posts", help="Mute their posts"),
    stories: bool = typer.Option(True, "--stories/--no-stories", help="Mute their stories"),
):
    """Mute users you follow (they can't tell)."""
    cl = get_client()
    for name in usernames:
        uid = resolve_user_id(cl, name)
        if posts:
            cl.mute_posts_from_follow(uid)
        if stories:
            cl.mute_stories_from_follow(uid)
        ok(f"Muted {name} ({'posts' if posts else ''}{'+' if posts and stories else ''}{'stories' if stories else ''})")
    persist_session(cl)


@app.command()
@friendly_errors
def unmute(
    usernames: list[str] = typer.Argument(...),
    posts: bool = typer.Option(True, "--posts/--no-posts"),
    stories: bool = typer.Option(True, "--stories/--no-stories"),
):
    """Unmute users."""
    cl = get_client()
    for name in usernames:
        uid = resolve_user_id(cl, name)
        if posts:
            cl.unmute_posts_from_follow(uid)
        if stories:
            cl.unmute_stories_from_follow(uid)
        ok(f"Unmuted {name}")
    persist_session(cl)


@app.command()
@friendly_errors
def pinned(username: str = typer.Argument("me"), as_json: bool = JsonOpt):
    """Show a user's pinned posts (up to 3 on their grid)."""
    cl = get_client()
    medias = cl.user_pinned_medias(resolve_user_id(cl, username))
    persist_session(cl)
    print_or_json(as_json, medias, media_table, slim=slim_media)


@app.command()
@friendly_errors
def unfollowers(
    username: str = typer.Argument("me", help="Account to diff (default: you)"),
    rescan: bool = typer.Option(False, "--rescan", help="Rebuild the baseline snapshot"),
    snapshot_file: Path = typer.Option(
        None, "--file", help="Snapshot file (default: profile-scoped followers_<user>.json in the config dir)"
    ),
    as_json: bool = JsonOpt,
):
    """Who unfollowed (or newly followed) since the last snapshot.

    First run just saves the baseline; later runs diff against it.
    """
    want_json(as_json)
    cl = get_client()
    uid = resolve_user_id(cl, username)
    followers = cl.user_followers(uid)
    pks = {str(p) for p in followers}
    sf = snapshot_file or state_path(f"followers_{username.replace('@','')}")
    old = {} if rescan else load_json(sf)
    old_pks = set(old.get("pks", []))
    save_json(sf, {"user": username, "count": len(pks), "pks": sorted(pks)})
    persist_session(cl)
    if not old_pks:
        ok(f"Baseline saved — {len(pks)} followers. Run again later to see who unfollowed.")
        return
    lost = sorted(old_pks - pks)
    gained = sorted(pks - old_pks)
    if want_json(as_json):
        dump_json({"followers": len(pks), "lost": lost, "gained": gained})
        return
    ok(f"{len(pks)} followers — {len(lost)} lost, {len(gained)} gained since last snapshot")
    for pk in lost[:50]:
        try:
            u = cl.user_info(pk)
            console.print(f"  [red]- @{esc(u.username)}[/red]")
        except Exception:
            console.print(f"  [red]- pk {esc(pk)}[/red]")
    for pk in gained[:50]:
        try:
            u = cl.user_info(pk)
            console.print(f"  [green]+ @{esc(u.username)}[/green]")
        except Exception:
            console.print(f"  [green]+ pk {esc(pk)}[/green]")
