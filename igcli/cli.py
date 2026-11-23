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
  errors                 {"ok": false, "error": "..."} on stderr, exit 1

REFS
  media ref  = post URL | shortcode | numeric pk
  user ref   = @name | name | user id | profile URL

AUTH       ig auth login | logout | status [--json]
ACCOUNT    ig account info | edit | picture | set-private|set-public | security
POST       ig post photo|video|reel PATH -c CAPTION [--tag u[:x,y]]
                [--location NAME|lat,lng] [--at "YYYY-MM-DD HH:MM"]
           ig post album PATHS... | story PATH [--mention u] [--link URL]
           ig post batch manifest.json [--delay N] [--dry-run]
FEED       ig feed timeline|user [NAME]|reels [NAME]|liked|saved|collections
                [-n COUNT] [--download -o DIR]
STORY      ig story tray|list|view USER|download TARGET -o DIR|
                viewers|like|unlike|delete PK
DM         ig dm threads|read|send|send-photo|send-video|pending|approve|
                search|seen
           ig dm blast "text {user}" --to u [--file users.txt]
                [--delay 60 --jitter 30 --limit 10] [--dry-run] [--resend]
USER       ig user info|followers|following|follow|unfollow|block|unblock|
                remove-follower|requests|approve|decline|highlights|friendship
MEDIA      ig media info|like|unlike|comment|comments|likers|save|unsave|
                archive|unarchive|edit|pin|unpin|delete|download|url [--open]
SEARCH     ig search users|hashtags|top|places|hashtag|tag
ACTIVITY   ig activity list

NOTES
  - Session persists in ~/.config/igcli/ (env IGCLI_HOME). Login once.
  - Batch ops accept repeated args: ig media like URL1 URL2 URL3
  - dm blast sends 1:1 threads (dm send --to a --to b makes a GROUP thread);
    it logs sent users in dm_sent.json and skips them on retry (--resend).
  - Pacing matters: IG action-blocks aggressive automation. Keep delays.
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
