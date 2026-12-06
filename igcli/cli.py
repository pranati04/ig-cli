"""ig — a command-line interface for Instagram."""

from __future__ import annotations

import typer

from . import __version__
from .commands import account, activity, auth, dm, feed, media, post, search, story, user
from .output import set_json_mode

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

AGENT_GUIDE = """\
ig — Instagram CLI (agent reference)

GLOBAL
  ig --json <cmd>        compact JSON output (env: IGCLI_JSON=1)
  ig --json --full <cmd> raw instagrapi models (env: IGCLI_FULL=1)
  ig --profile NAME      separate session per account (env: IGCLI_PROFILE)
  errors                 {"ok": false, "error": "..."} on stderr, exit 1

REFS
  media ref  = post URL | shortcode | numeric pk
  user ref   = @name | name | user id | profile URL | me

AUTH       ig auth login [--web|--sessionid X|--totp-seed B|--2fa-method M]
                | logout | status        # prompt accepts app/SMS/backup codes,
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
           ig post queue | queue-rm IDX...|--all | queue-run [--all]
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
  - Pacing: keep blast --limit ≤50/day, --delay ≥60s. FeedbackRequired = stop.
"""


@app.command(name="agent-guide")
def agent_guide():
    """Print a compact command reference (paste into an agent's system prompt)."""
    typer.echo(AGENT_GUIDE)


@app.callback(invoke_without_command=True)
def main(
    version: bool = typer.Option(False, "--version", "-V", is_eager=True),
    json_mode: bool = typer.Option(
        False, "--json", envvar="IGCLI_JSON", help="Compact JSON output (agent mode)"
    ),
    full_mode: bool = typer.Option(
        False, "--full", envvar="IGCLI_FULL", help="Full instagrapi model dumps"
    ),
    profile: str = typer.Option(
        "", "--profile", "-P", envvar="IGCLI_PROFILE",
        help="Account profile name — separate session per profile (multi-account)",
    ),
):
    if version:
        typer.echo(__version__)
        raise typer.Exit()
    if profile:
        import os

        os.environ["IGCLI_PROFILE"] = profile
    if json_mode or full_mode:
        set_json_mode(json_mode, full_mode)


if __name__ == "__main__":
    app()
