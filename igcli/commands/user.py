"""`ig user` — profiles, follows, blocks, requests."""

from __future__ import annotations

from pathlib import Path

import typer

from ..bulk import DelayOpt, for_each
from ..client import friendly_errors, get_client, persist_session, read_only
from ..errors import CliError, describe, is_account_stop
from ..output import (
    console,
    dump_json,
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
@read_only()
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
@read_only()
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
@read_only()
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
def follow(usernames: list[str] = typer.Argument(...), delay: float = DelayOpt):
    """Follow one or more users."""
    cl = get_client()
    for_each(usernames, lambda name: cl.user_follow(resolve_user_id(cl, name)), "Followed", delay)
    persist_session(cl)


@app.command()
@friendly_errors
def unfollow(usernames: list[str] = typer.Argument(...), delay: float = DelayOpt):
    """Unfollow one or more users."""
    cl = get_client()
    for_each(usernames, lambda name: cl.user_unfollow(resolve_user_id(cl, name)), "Unfollowed", delay)
    persist_session(cl)


def _restrict(cl, uid: int, undo: bool = False):
    verb = "unrestrict" if undo else "restrict"
    return cl.private_request(
        f"friendships/{verb}/{uid}/",
        {"user_id": uid, "container_module": "profile"},
    )


@app.command()
@friendly_errors
def block(usernames: list[str] = typer.Argument(...), delay: float = DelayOpt):
    """Block one or more users (falls back to restrict — soft block — if the
    hard-block endpoint 404s, which is currently broken upstream)."""
    cl = get_client()

    def block_or_restrict(name: str) -> str:
        uid = resolve_user_id(cl, name)
        try:
            cl.user_block(uid)
        except Exception as e:
            if is_account_stop(e) or not (describe(e).code == "not_found" or "404" in str(e)):
                raise
            _restrict(cl, uid)
            warn(f"Hard-block endpoint is broken upstream — restricted @{name} instead "
                 "(hides their comments, moves DMs to requests). `ig user unblock` clears it.")
            return "Restricted"
        return "Blocked"

    for_each(usernames, block_or_restrict, "Blocked", delay)
    persist_session(cl)


@app.command()
@friendly_errors
def unblock(usernames: list[str] = typer.Argument(...), delay: float = DelayOpt):
    """Unblock/unrestrict one or more users."""
    cl = get_client()

    def lift_both(name: str) -> None:
        uid = resolve_user_id(cl, name)
        errors = []
        for lift in (lambda: cl.user_unblock(uid), lambda: _restrict(cl, uid, undo=True)):
            try:
                lift()
            except Exception as e:
                if is_account_stop(e):
                    raise
                errors.append(e)
        if len(errors) == 2:
            raise CliError(f"could not unblock: {errors[0]}", "instagram_error")

    for_each(usernames, lift_both, "Unblocked", delay)
    persist_session(cl)


@app.command()
@friendly_errors
def restrict(usernames: list[str] = typer.Argument(...), delay: float = DelayOpt):
    """Restrict users (soft block — hidden comments, DMs to requests)."""
    cl = get_client()
    for_each(usernames, lambda name: _restrict(cl, resolve_user_id(cl, name)), "Restricted", delay)
    persist_session(cl)


@app.command()
@friendly_errors
def unrestrict(usernames: list[str] = typer.Argument(...), delay: float = DelayOpt):
    """Remove restrict on users."""
    cl = get_client()
    for_each(usernames, lambda name: _restrict(cl, resolve_user_id(cl, name), undo=True), "Unrestricted", delay)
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
@read_only()
def requests(as_json: bool = JsonOpt):
    """List pending follow requests (private accounts)."""
    cl = get_client()
    users = cl.user_follow_requests()
    persist_session(cl)
    print_or_json(as_json, users, user_table, slim=slim_user)


@app.command()
@friendly_errors
def approve(usernames: list[str] = typer.Argument(...), delay: float = DelayOpt):
    """Approve follow requests."""
    cl = get_client()
    for_each(usernames, lambda name: cl.user_follow_request_approve(resolve_user_id(cl, name)), "Approved", delay)
    persist_session(cl)


@app.command()
@friendly_errors
def decline(usernames: list[str] = typer.Argument(...), delay: float = DelayOpt):
    """Decline follow requests."""
    cl = get_client()
    for_each(usernames, lambda name: cl.user_follow_request_decline(resolve_user_id(cl, name)), "Declined", delay)
    persist_session(cl)


@app.command()
@friendly_errors
@read_only()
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
@read_only()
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
    delay: float = DelayOpt,
):
    """Mute users you follow (they can't tell)."""
    cl = get_client()

    def apply(name: str) -> None:
        uid = resolve_user_id(cl, name)
        if posts:
            cl.mute_posts_from_follow(uid)
        if stories:
            cl.mute_stories_from_follow(uid)

    for_each(usernames, apply, "Muted", delay)
    persist_session(cl)


@app.command()
@friendly_errors
def unmute(
    usernames: list[str] = typer.Argument(...),
    posts: bool = typer.Option(True, "--posts/--no-posts"),
    stories: bool = typer.Option(True, "--stories/--no-stories"),
    delay: float = DelayOpt,
):
    """Unmute users."""
    cl = get_client()

    def apply(name: str) -> None:
        uid = resolve_user_id(cl, name)
        if posts:
            cl.unmute_posts_from_follow(uid)
        if stories:
            cl.unmute_stories_from_follow(uid)

    for_each(usernames, apply, "Unmuted", delay)
    persist_session(cl)


@app.command()
@friendly_errors
@read_only()
def pinned(username: str = typer.Argument("me"), as_json: bool = JsonOpt):
    """Show a user's pinned posts (up to 3 on their grid)."""
    cl = get_client()
    medias = cl.user_pinned_medias(resolve_user_id(cl, username))
    persist_session(cl)
    print_or_json(as_json, medias, media_table, slim=slim_media)


@app.command()
@friendly_errors
@read_only(deny=("snapshot_file", "rescan"))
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
    cl = get_client()
    uid = resolve_user_id(cl, username)
    names = {str(pk): getattr(u, "username", "") or "" for pk, u in cl.user_followers(uid).items()}
    persist_session(cl)
    # the last path part, so that a profile URL also gives a valid file name
    key = username.replace("@", "").rstrip("/").rsplit("/", 1)[-1]
    sf = snapshot_file or state_path(f"followers_{key}")
    old = {} if rescan else load_json(sf)
    old_pks = set(old.get("pks", []))
    if len(names) * 2 < len(old_pks):
        raise CliError(
            f"Instagram returned only {len(names)} of about {len(old_pks)} followers, so this list is probably "
            "incomplete. The snapshot was not changed. Retry later, or pass --rescan if the drop is real.",
            "incomplete_data",
        )
    save_json(sf, {"user": username, "count": len(names), "pks": sorted(names), "names": names})
    if not old_pks:
        ok(
            f"Baseline saved — {len(names)} followers. Run again later to see who unfollowed.",
            followers=len(names), baseline=True,
        )
        return
    lost, gained = sorted(old_pks - names.keys()), sorted(names.keys() - old_pks)
    known = {**old.get("names", {}), **names}
    if not old.get("names"):
        # snapshots from igcli 0.1 hold only pks: look up a few usernames once
        for pk in lost[:20]:
            try:
                known[pk] = cl.user_info(pk).username
            except Exception as e:
                if is_account_stop(e):
                    break
    if want_json(as_json):
        dump_json({
            "followers": len(names), "lost": lost, "gained": gained,
            "usernames": {pk: known.get(pk, "") for pk in [*lost, *gained]},
        })
        return
    ok(f"{len(names)} followers — {len(lost)} lost, {len(gained)} gained since last snapshot")
    for sign, color, pks in (("-", "red", lost), ("+", "green", gained)):
        for pk in pks:
            label = f"@{known[pk]}" if known.get(pk) else f"pk {pk}"
            console.print(f"  [{color}]{sign} {esc(label)}[/{color}]")
