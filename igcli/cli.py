"""ig — a command-line interface for Instagram."""

from __future__ import annotations

import os
import sys
from typing import Optional

import typer
from typer.main import get_command

from . import __version__, client, output
from .client import friendly_errors, read_only
from .commands import account, activity, auth, dm, feed, media, post, search, story, user
from .commands.doctor import doctor
from .errors import CliError

app = typer.Typer(
    help="Instagram from the command line. Run `ig COMMAND --help` for details.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)

app.add_typer(auth.app, name="auth")
app.add_typer(account.app, name="account")
app.add_typer(post.app, name="post")
app.add_typer(feed.app, name="feed")
app.add_typer(story.app, name="story")
app.add_typer(dm.app, name="dm")
app.add_typer(user.app, name="user")
app.add_typer(media.app, name="media")
app.add_typer(search.app, name="search")
app.add_typer(activity.app, name="activity")
app.command()(doctor)

AGENT_GUIDE = """\
ig — Instagram CLI (agent reference)

GLOBAL
  ig --json <cmd>        compact JSON output (env: IGCLI_JSON=1)
  ig --full <cmd>        raw instagrapi models as JSON (env: IGCLI_FULL=1)
  ig --fields a,b.c <cmd> keep only these JSON fields (saves tokens)
  ig --read-only <cmd>   refuse anything that changes something (env: IGCLI_READ_ONLY=1)
  ig --profile NAME      separate session per account (env: IGCLI_PROFILE)
  errors                 {"ok": false, "error": "...", "code": "...", "retryable": bool}
                         on stderr, exit 1 (exit 2 = wrong usage). Codes: usage
                         auth_required challenge_required rate_limited action_blocked
                         not_found network busy incomplete_data daily_limit read_only
  ig schema [GROUP]      every command + option as JSON
  ig doctor [--online]   check session, state files, queue

REFS
  media ref  = post URL | shortcode | numeric pk
  user ref   = @name | name | user id | profile URL | me

AUTH       ig auth login [--web|--sessionid X|--totp-seed B|--2fa-method M]
                | logout | status | list  # prompt accepts app/SMS/backup codes,
                                         # or Enter after in-app approval
ACCOUNT    ig account info | edit | picture | set-private|set-public | security
POST       ig post photo|video|reel PATH -c CAP [--tag u:x,y]
                [--location NAME|lat,lng|pk] [--music "song"]
           ig post album PATHS... -c CAP [--location] [--music]
           ig post story PATH [-c TXT] [--mention u] [--link URL] [--hashtag t]
                [--location p] [--poll "Q|A|B"] [--music "song"] [--duration 15]
           ig post reshare REF [--background img] [-c txt]
           ig post note "text" [--close-friends] [--music "song"] | note-delete
           ig post batch manifest.json [--delay N] [--dry-run]
QUEUE      ig post queue-add -t TYPE -p FILE --at "YYYY-MM-DD HH:MM" [opts]
           ig post queue | queue-rm IDX...|--all | queue-retry IDX... | queue-run [--all]
                # local scheduling (native --at is pro-accounts only); cron-friendly
FEED       ig feed timeline|user [NAME]|reels [NAME]|liked|saved|collections|
                explore|reels-explore [-n N] [--download -o DIR]
STORY      ig story tray|list|view USER [--no-seen --inline]|download TGT -o DIR|
                viewers|like|unlike|share USER --to u|delete PK
DM         ig dm threads|read [tid|--user u]|send|send-photo|send-video|pending|approve|
                search|seen
           ig dm blast "text {user}" --to u [--file f] [--delay --jitter
                --limit --resend --dry-run]     # 1:1 threads, idempotent
           ig dm watch REF -k trigger... -m "msg" [-r "comment reply"]...
                [--poll SEC --resend --dry-run]  # comment→DM automation
           ig dm auto -k "trigger=reply" [-m "fallback"] [--poll --dry-run]
                                                     # inbox autoresponder
USER       ig user info|followers|following|follow|unfollow|block|unblock|
                restrict|unrestrict|remove-follower|requests|approve|decline|
                highlights|friendship|mute|unmute|pinned|unfollowers
MEDIA      ig media info|url [--open]|view [--width N]|like|unlike|comment|
                comments|comment-pin|-unpin|-delete|-like|likers|save|unsave|
                archive|unarchive|edit|pin|unpin|delete|download|share --to u
SEARCH     ig search users|hashtags|top|places|hashtag|tag|reels
ACTIVITY   ig activity list

NOTES
  - Session persists in ~/.config/igcli/ (env IGCLI_HOME). Login once.
  - dm send --to a --to b = GROUP thread; dm blast = separate 1:1 threads.
  - blast/watch/auto/queue-run keep state in ~/.config/igcli/*.json — reruns
    skip processed items (--resend overrides).
  - Broken upstream: hard block (→restrict), keyword media search (→explore),
    native --at (→local queue). Legacy topsearch 404s are rerouted to
    fbsearch/mobile + web GraphQL. Re-login fixes login_required/challenge errors.
  - Pacing: blast/watch stop at 50 DMs per 24h per profile (--daily-limit N).
    Bulk like/follow/... wait ~2s between targets (--delay). action_blocked,
    rate_limited and auth errors stop a bulk run at once; `pending` lists the rest.
"""


@app.command(name="agent-guide")
def agent_guide():
    """Print a compact command reference (paste into an agent's system prompt)."""
    typer.echo(AGENT_GUIDE)


@app.command()
@friendly_errors
@read_only()
def schema(group: Optional[str] = typer.Argument(None, help="Only this group, e.g. dm")):
    """Print every command with its options as JSON (for agents and tools)."""
    root = get_command(app)
    commands = []
    for name, node in root.commands.items():  # type: ignore[attr-defined]
        if group in (None, name):
            children = getattr(node, "commands", None)
            pairs = [(f"{name} {n}", c) for n, c in children.items()] if children else [(name, node)]
            commands += [_describe_command(path, c) for path, c in pairs]
    if not commands:
        raise CliError(f"No command group {group!r}.", "not_found")
    output.dump_json(commands)


def _describe_command(path: str, command) -> dict:
    callback = getattr(command.callback, "__wrapped__", command.callback)
    return {
        "command": path,
        "help": (command.help or "").strip().split("\n\n")[0].replace("\n", " "),
        "read_only": path == "agent-guide" or hasattr(callback, "igcli_read_only"),
        "params": [
            {
                "name": max(p.opts, key=len),
                "short": next((o for o in p.opts if len(o) == 2 and o[0] == "-"), None),
                "required": p.required,
                "repeatable": bool(p.multiple or p.nargs == -1),
                "default": p.default if isinstance(p.default, (str, int, float, bool)) else None,
                "help": getattr(p, "help", None) or "",
            }
            for p in command.params
            if p.name != "help"
        ],
    }


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    version: bool = typer.Option(False, "--version", "-V", is_eager=True, help="Print the version"),
    json_mode: bool = typer.Option(
        False, "--json", envvar="IGCLI_JSON", help="Compact JSON output (agent mode)"
    ),
    full_mode: bool = typer.Option(
        False, "--full", envvar="IGCLI_FULL", help="Full instagrapi model dumps as JSON"
    ),
    fields: str = typer.Option(
        "", "--fields", help="Keep only these JSON fields, e.g. url,likes,user.username (implies --json)"
    ),
    read_only_mode: bool = typer.Option(
        False, "--read-only", envvar="IGCLI_READ_ONLY", help="Refuse every command that changes something"
    ),
    profile: str = typer.Option(
        "", "--profile", "-P", envvar="IGCLI_PROFILE",
        help="Account profile name — separate session per profile (multi-account)",
    ),
):
    if version:
        typer.echo(__version__)
        raise typer.Exit()
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())
        raise typer.Exit()
    output.FIELDS = [f.strip() for f in fields.split(",") if f.strip()]
    client.READ_ONLY = read_only_mode
    if json_mode or full_mode or output.FIELDS:
        output.set_json_mode(True, full_mode)
    if profile:
        os.environ["IGCLI_PROFILE"] = profile
    try:
        client.profile_suffix()
    except CliError as e:
        output.err(str(e), e.code)
        raise typer.Exit(2) from e


def run() -> None:
    """Console entry point. In JSON mode, usage errors are JSON as well."""
    if not output.JSON_MODE and not {"--json", "--full", "--fields"} & set(sys.argv[1:]):
        app()
        return
    output.want_json(True)
    try:
        result = app(standalone_mode=False)
    except typer.Abort:
        output.err("Aborted — this command needs a confirmation. Pass --yes to skip it.", "aborted")
        sys.exit(1)
    except Exception as e:
        if not hasattr(e, "format_message"):
            raise
        output.err(e.format_message(), "usage")
        sys.exit(getattr(e, "exit_code", 2))
    sys.exit(result if isinstance(result, int) else 0)


if __name__ == "__main__":
    run()
