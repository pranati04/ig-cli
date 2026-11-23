"""`ig user` — profiles, follows, blocks, requests."""

from __future__ import annotations

from typing import Optional

import typer

from ..client import friendly_errors, get_client, persist_session
from ..output import console, dump_json, ok, print_or_json, slim_user, user_table, want_json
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
    console.print(f"[bold]@{u.username}[/bold] — {u.full_name} {'✔' if u.is_verified else ''}")
    console.print(f"  pk         : {u.pk}")
    console.print(f"  posts      : {u.media_count}")
    console.print(f"  followers  : {u.follower_count}")
    console.print(f"  following  : {u.following_count}")
    console.print(f"  private    : {u.is_private}")
    console.print(f"  bio        : {u.biography}")
    if u.external_url:
        console.print(f"  url        : {u.external_url}")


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


@app.command()
@friendly_errors
def block(usernames: list[str] = typer.Argument(...)):
    """Block one or more users."""
    cl = get_client()
    for name in usernames:
        cl.user_block(resolve_user_id(cl, name))
        ok(f"Blocked {name}")
    persist_session(cl)


@app.command()
@friendly_errors
def unblock(usernames: list[str] = typer.Argument(...)):
    """Unblock one or more users."""
    cl = get_client()
    for name in usernames:
        cl.user_unblock(resolve_user_id(cl, name))
        ok(f"Unblocked {name}")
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
        console.print(f"{h.pk}  {h.title}  ({h.media_count} items)")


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
