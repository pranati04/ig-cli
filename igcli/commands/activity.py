"""`ig activity` — notifications."""

from __future__ import annotations

import typer

from ..client import friendly_errors, get_client, persist_session, read_only
from ..output import console, dump_json, want_json

app = typer.Typer(help="Notifications / activity feed.", no_args_is_help=True)


@app.command(name="list")
@friendly_errors
@read_only(deny=("mark_seen",))
def list_activity(
    mark_seen: bool = typer.Option(False, "--mark-seen"),
    as_json: bool = typer.Option(False, "--json"),
):
    """Show recent notifications."""
    cl = get_client()
    data = cl.news_inbox_v1(mark_as_seen=mark_seen)
    persist_session(cl)
    if want_json(as_json):
        dump_json(data)
        return
    for story in data.get("stories", []):
        args = story.get("args", {})
        ts = (args.get("timestamp") or {})
        text = args.get("text") or story.get("type", "?")
        links = " ".join(lnk.get("text", "") for lnk in args.get("links", []) if isinstance(lnk, dict))
        ts_s = ts.get("human_readable_timestamp") or ts.get("timestamp") or ""
        console.print(f"{ts_s}  {text} {links}".strip(), markup=False)
