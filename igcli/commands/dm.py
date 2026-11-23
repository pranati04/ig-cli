"""`ig dm` — direct messages."""

from __future__ import annotations

import random
import time
from pathlib import Path
from typing import List, Optional

import typer
from instagrapi.exceptions import ClientError, FeedbackRequired, RateLimitError

from ..client import CONFIG_DIR, friendly_errors, get_client, persist_session
from ..output import (
    want_json,
    console,
    dump_json,
    err,
    info,
    ok,
    print_or_json,
    slim_message,
    slim_thread,
    slim_user,
    warn,
)
from ..util import resolve_user_id

app = typer.Typer(help="Direct messages: threads, read, send, pending.", no_args_is_help=True)

JsonOpt = typer.Option(False, "--json", help="Raw JSON output")

ToOpt = typer.Option([], "--to", "-u", help="Recipient username(s) — creates/finds thread")
ThreadOpt = typer.Option(None, "--thread", "-t", help="Thread id")


@app.command()
@friendly_errors
def threads(
    count: int = typer.Option(20, "--count", "-n"),
    box: Optional[str] = typer.Option(None, "--box", help="primary|general"),
    unread: bool = typer.Option(False, "--unread"),
    as_json: bool = JsonOpt,
):
    """List DM threads."""
    cl = get_client()
    selected_filter = "unread" if unread else None
    threads = cl.direct_threads(amount=count, selected_filter=selected_filter, box=box)
    persist_session(cl)
    if want_json(as_json):
        dump_json(threads, slim=slim_thread)
        return
    for t in threads:
        users = ",".join(f"@{u.username}" for u in t.users)
        last = (t.messages[0].text if t.messages and t.messages[0].text else "…")
        title = t.thread_title or ""
        console.print(f"{t.id}  {users}  {title}  | {last}")


@app.command()
@friendly_errors
def read(
    thread_id: int = typer.Argument(...),
    count: int = typer.Option(20, "--count", "-n"),
    as_json: bool = JsonOpt,
):
    """Read messages in a thread (newest first)."""
    cl = get_client()
    msgs = cl.direct_messages(thread_id, amount=count)
    persist_session(cl)
    if want_json(as_json):
        dump_json(msgs, slim=slim_message)
        return
    me = cl.user_id
    for m in reversed(msgs):  # oldest first for reading order
        who = "you" if int(m.user_id or 0) == int(me) else f"@{m.user_id}"
        kind = m.item_type or "text"
        console.print(f"[{m.timestamp}] {who}: {m.text or f'<{kind}>'}  (id {m.id})")


@app.command()
@friendly_errors
def send(
    text: str = typer.Argument(..., help="Message text"),
    to: List[str] = ToOpt,
    thread: Optional[int] = ThreadOpt,
):
    """Send a text DM to a user or existing thread.

    Multiple --to recipients create a GROUP thread. For individual DMs to
    many users, use `ig dm blast`.
    """
    cl = get_client()
    if thread is not None:
        msg = cl.direct_send(text, thread_ids=[thread])
    elif to:
        user_ids = [resolve_user_id(cl, u) for u in to]
        msg = cl.direct_send(text, user_ids=user_ids)
    else:
        err("Pass --to USERNAME or --thread ID.")
        raise typer.Exit(1)
    persist_session(cl)
    ok(f"Sent (message id {msg.id}).")


@app.command(name="send-photo")
@friendly_errors
def send_photo(
    path: Path = typer.Argument(..., exists=True),
    to: List[str] = ToOpt,
    thread: Optional[int] = ThreadOpt,
):
    """Send a photo DM."""
    cl = get_client()
    if thread is not None:
        msg = cl.direct_send_photo(path, thread_ids=[thread])
    elif to:
        msg = cl.direct_send_photo(path, user_ids=[resolve_user_id(cl, u) for u in to])
    else:
        err("Pass --to USERNAME or --thread ID.")
        raise typer.Exit(1)
    persist_session(cl)
    ok(f"Sent (message id {msg.id}).")


@app.command(name="send-video")
@friendly_errors
def send_video(
    path: Path = typer.Argument(..., exists=True),
    to: List[str] = ToOpt,
    thread: Optional[int] = ThreadOpt,
):
    """Send a video DM."""
    cl = get_client()
    if thread is not None:
        msg = cl.direct_send_video(path, thread_ids=[thread])
    elif to:
        msg = cl.direct_send_video(path, user_ids=[resolve_user_id(cl, u) for u in to])
    else:
        err("Pass --to USERNAME or --thread ID.")
        raise typer.Exit(1)
    persist_session(cl)
    ok(f"Sent (message id {msg.id}).")


@app.command()
@friendly_errors
def pending(as_json: bool = JsonOpt):
    """List pending DM requests."""
    cl = get_client()
    threads = cl.direct_pending_inbox()
    persist_session(cl)
    if want_json(as_json):
        dump_json(threads, slim=slim_thread)
        return
    for t in threads:
        users = ",".join(f"@{u.username}" for u in t.users)
        console.print(f"{t.id}  {users}")


@app.command()
@friendly_errors
def approve(thread_id: int = typer.Argument(...)):
    """Approve a pending DM request."""
    cl = get_client()
    cl.direct_pending_approve(thread_id)
    persist_session(cl)
    ok(f"Thread {thread_id} approved.")


@app.command()
@friendly_errors
def search(query: str = typer.Argument(...), as_json: bool = JsonOpt):
    """Search users to DM."""
    cl = get_client()
    users = cl.direct_search(query)
    persist_session(cl)
    from ..output import user_table

    print_or_json(as_json, users, user_table, slim=slim_user)


@app.command()
@friendly_errors
def seen(thread_id: int = typer.Argument(...), message_id: int = typer.Argument(...)):
    """Mark a message as seen."""
    cl = get_client()
    cl.direct_message_seen(thread_id, message_id)
    persist_session(cl)
    ok("Marked seen.")


@app.command()
@friendly_errors
def blast(
    text: str = typer.Argument(
        ...,
        help="Message text. {user} and {name} are substituted per recipient.",
    ),
    to: List[str] = typer.Option([], "--to", "-u", help="Recipient username (repeatable)"),
    file: Optional[Path] = typer.Option(
        None, "--file", "-f", exists=True, help="File with one username per line"
    ),
    delay: int = typer.Option(60, "--delay", help="Base seconds between sends"),
    jitter: int = typer.Option(30, "--jitter", help="Random extra seconds (0..jitter)"),
    limit: int = typer.Option(10, "--limit", help="Max recipients per run"),
    resend: bool = typer.Option(False, "--resend", help="Ignore the sent log and message again"),
    log: Path = typer.Option(
        CONFIG_DIR / "dm_sent.json",
        "--log",
        help="Sent-log file; already-messaged users are skipped",
    ),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview recipients + rendered text only"),
):
    """Send individual DMs to many users, one thread each, with pacing.

    Each recipient gets a separate 1:1 thread (unlike `dm send --to` with
    multiple users, which creates a group chat). Use {user} / {name} in the
    message for per-recipient templating.

    Instagram aggressively limits DM volume — keep --limit small and
    --delay high, or the account will get action-blocked.
    """
    targets = list(dict.fromkeys(u.lstrip("@").strip() for u in to if u.strip()))
    if file:
        targets += [
            ln.strip().lstrip("@")
            for ln in file.read_text().splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ]
    targets = list(dict.fromkeys(targets))
    import json as _json

    sent_log = {}
    if log.exists():
        try:
            sent_log = _json.loads(log.read_text())
        except (ValueError, OSError):
            pass
    if not resend and sent_log:
        skipped = [t for t in targets if t.lower() in sent_log]
        if skipped:
            info(f"Skipping {len(skipped)} already-messaged user(s) per {log} (--resend to override)")
        targets = [t for t in targets if t.lower() not in sent_log]
    targets = targets[:limit]
    if not targets:
        err("No recipients — pass --to and/or --file.")
        raise typer.Exit(1)
    try:
        text.format(user="u", name="n")
    except (KeyError, IndexError) as e:
        err(f"Bad template placeholder {e} — only {{user}} and {{name}} are supported.")
        raise typer.Exit(1)
    if delay + jitter < 20:
        warn("Very low pacing — Instagram will likely action-block this account.")

    if dry_run:
        ok(f"{len(targets)} recipient(s):")
        for t in targets:
            console.print(f"  @{t}")
        sample = text.format(user=targets[0], name=targets[0])
        console.print(f"\nMessage preview:\n  {sample}")
        return

    cl = get_client()
    sent, failed = 0, 0
    for i, uname in enumerate(targets):
        try:
            u = cl.user_info_by_username(uname)
            rendered = text.format(user=u.username, name=u.full_name or u.username)
            msg = cl.direct_send(rendered, user_ids=[int(u.pk)])
            sent += 1
            sent_log[uname.lower()] = {"user_id": str(u.pk), "message_id": str(msg.id)}
            try:
                log.parent.mkdir(parents=True, exist_ok=True)
                log.write_text(_json.dumps(sent_log, indent=2))
            except OSError:
                pass
            ok(f"[{i + 1}/{len(targets)}] @{uname} (msg {msg.id})")
        except (FeedbackRequired, RateLimitError):
            err(f"Instagram action-blocked the account after {sent} send(s). Stopping — wait before resuming.")
            persist_session(cl)
            raise typer.Exit(1)
        except ClientError as e:
            failed += 1
            warn(f"[{i + 1}/{len(targets)}] @{uname} failed: {e}")
        if i < len(targets) - 1:
            wait = delay + (random.uniform(0, jitter) if jitter else 0)
            info(f"  waiting {wait:.0f}s…")
            time.sleep(wait)
        persist_session(cl)
    ok(f"Done — {sent} sent, {failed} failed.")
