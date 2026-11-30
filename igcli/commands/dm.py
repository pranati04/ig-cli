"""`ig dm` — direct messages."""

from __future__ import annotations

import random
import time
from pathlib import Path
from typing import Optional

import requests
import typer
from instagrapi.exceptions import ClientError, FeedbackRequired, RateLimitError

from ..client import friendly_errors, get_client, persist_session
from ..ops import dm_sender, render_template, validate_template
from ..output import (
    console,
    dump_json,
    err,
    esc,
    info,
    ok,
    print_or_json,
    slim_message,
    slim_thread,
    slim_user,
    user_table,
    want_json,
    warn,
)
from ..state import load_json, save_json, state_path
from ..util import find_direct_thread, resolve_media_pk, resolve_user_id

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
        console.print(f"{t.id}  {users}  {title}  | {last}", markup=False)


@app.command()
@friendly_errors
def read(
    thread_id: Optional[int] = typer.Argument(None, help="Thread id (or use --user)"),
    user: Optional[str] = typer.Option(None, "--user", "-u", help="Read the 1:1 thread with this user"),
    count: int = typer.Option(20, "--count", "-n"),
    as_json: bool = JsonOpt,
):
    """Read messages in a thread (newest first) — by thread id or --user."""
    cl = get_client()
    if user:
        uid = resolve_user_id(cl, user)
        thread_id = find_direct_thread(cl, uid)
        if thread_id is None:
            err(f"No existing 1:1 thread with {user} — send them a message first.")
            raise typer.Exit(1)
    if thread_id is None:
        err("Pass a thread id or --user USERNAME.")
        raise typer.Exit(1)
    msgs = cl.direct_messages(thread_id, amount=count)
    persist_session(cl)
    if want_json(as_json):
        dump_json(msgs, slim=slim_message)
        return
    me = str(cl.user_id) if cl.user_id is not None else ""
    for m in reversed(msgs):  # oldest first for reading order
        who = "you" if me and str(m.user_id or "") == me else f"@{m.user_id}"
        kind = m.item_type or "text"
        console.print(f"[{m.timestamp}] {who}: {m.text or f'<{kind}>'}  (id {m.id})", markup=False)


@app.command()
@friendly_errors
def send(
    text: str = typer.Argument(..., help="Message text"),
    to: list[str] = ToOpt,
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
    to: list[str] = ToOpt,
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
    to: list[str] = ToOpt,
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
        console.print(f"{t.id}  {users}", markup=False)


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
    to: list[str] = typer.Option([], "--to", "-u", help="Recipient username (repeatable)"),
    file: Optional[Path] = typer.Option(
        None, "--file", "-f", exists=True, help="File with one username per line"
    ),
    delay: int = typer.Option(60, "--delay", help="Base seconds between sends"),
    jitter: int = typer.Option(30, "--jitter", help="Random extra seconds (0..jitter)"),
    limit: int = typer.Option(10, "--limit", help="Max recipients per run"),
    resend: bool = typer.Option(False, "--resend", help="Ignore the sent log and message again"),
    log: Optional[Path] = typer.Option(
        None,
        "--log",
        help="Sent-log file (default: profile-scoped dm_sent.json in the config dir)",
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
    log = log or state_path("dm_sent")
    sent_log = load_json(log)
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
        validate_template(text)
    except ValueError as e:
        err(str(e))
        raise typer.Exit(1)
    if delay + jitter < 20:
        warn("Very low pacing — Instagram will likely action-block this account.")

    if dry_run:
        ok(f"{len(targets)} recipient(s):")
        for t in targets:
            console.print(f"  @{t}", markup=False)
        sample = render_template(text, targets[0], targets[0])
        console.print(f"\nMessage preview:\n  {sample}", markup=False)
        return

    cl = get_client()
    sent, failed = 0, 0
    for i, uname in enumerate(targets):
        try:
            u = cl.user_info_by_username(uname)
            rendered = render_template(text, u.username, u.full_name or u.username)
            msg = cl.direct_send(rendered, user_ids=[int(u.pk)])
            sent += 1
            sent_log[uname.lower()] = {"user_id": str(u.pk), "message_id": str(msg.id)}
            save_json(log, sent_log)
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


@app.command()
@friendly_errors
def watch(
    ref: str = typer.Argument(..., help="Your post: URL, shortcode or pk"),
    trigger: list[str] = typer.Option(
        ..., "--trigger", "-k", help="Trigger word(s) — repeatable, matches ANY"
    ),
    text: str = typer.Option(
        ..., "--message", "-m", help="DM to send. {user} and {name} are substituted."
    ),
    exact: bool = typer.Option(False, "--exact", help="Trigger must equal the whole comment"),
    scan: int = typer.Option(200, "--scan", help="How many recent comments to scan"),
    limit: int = typer.Option(10, "--limit", help="Max DMs per run"),
    delay: int = typer.Option(60, "--delay", help="Base seconds between sends"),
    jitter: int = typer.Option(30, "--jitter", help="Random extra seconds"),
    poll: int = typer.Option(0, "--poll", help="Re-scan every N seconds (0 = run once)"),
    resend: bool = typer.Option(False, "--resend", help="Ignore the sent log"),
    reply: list[str] = typer.Option(
        [],
        "--reply",
        "-r",
        help="Reply to their comment (repeatable = random variant). {user}/{name} work",
    ),
    log: Optional[Path] = typer.Option(
        None, "--log", help="Per-post sent log (default: profile-scoped dm_watch_sent.json)"
    ),
    dry_run: bool = typer.Option(False, "--dry-run", help="Show matched commenters, send nothing"),
):
    """Auto-DM commenters — ManyChat-style 'comment X, get a DM'.

    Scans comments on one of YOUR posts; when a comment contains --trigger,
    sends --message to that commenter (once per user per post; reruns skip
    people already DMed). Use --poll to keep watching for new comments.
    """
    log = log or state_path("dm_watch_sent")
    sent_log = load_json(log)
    for t in [text, *reply]:
        try:
            validate_template(t)
        except ValueError as e:
            err(str(e))
            raise typer.Exit(1)

    cl = get_client()
    media_pk = resolve_media_pk(cl, ref)
    log_key = str(media_pk)
    already = set() if resend else set(sent_log.get(log_key, []))
    me = str(cl.user_id)
    trigs = [t.casefold() for t in trigger]

    def matches(body: str) -> bool:
        b = body.strip().casefold()
        return b in trigs if exact else any(t in b for t in trigs)

    def once() -> list:
        comments = cl.media_comments(str(media_pk), amount=scan)
        hits = []
        seen = set()
        for c in comments:
            u = getattr(c, "user", None)
            if not u or str(u.pk) == me or str(u.pk) in seen:
                continue
            if matches(c.text or ""):
                seen.add(str(u.pk))
                hits.append((u, c))
        return hits

    round_n = 0
    backoff = 0
    while True:
        round_n += 1
        try:
            all_hits = once()
            backoff = 0
        except (requests.RequestException, OSError) as e:
            if not poll:
                raise
            backoff = min(max(backoff * 2, poll, 10), 300)
            warn(f"[pass {round_n}] transient network error ({e}) — retrying in {backoff}s")
            time.sleep(backoff)
            continue
        hits = [(u, c) for (u, c) in all_hits if str(u.pk) not in already][:limit]
        if dry_run:
            ok(f"{len(all_hits)} matched commenter(s) for {trigger}:")
            for u, c in all_hits:
                tag = " [dim](already sent)[/dim]" if str(u.pk) in already else ""
                console.print(f"  @{esc(u.username)}{tag} — {esc((c.text or '')[:60])}")
            return
        if not hits:
            info(f"[pass {round_n}] no new commenters matching {trigger}.")
        else:
            sent = 0
            for i, (u, c) in enumerate(hits):
                try:
                    rendered = render_template(text, u.username, u.full_name or u.username)
                    cl.direct_send(rendered, user_ids=[int(u.pk)])
                    sent += 1
                    already.add(str(u.pk))
                    sent_log[log_key] = sorted(already)
                    save_json(log, sent_log)
                    ok(f"[{i + 1}/{len(hits)}] DM sent to @{u.username}")
                    if reply:
                        try:
                            rtext = render_template(
                                random.choice(reply), u.username, u.full_name or u.username
                            )
                            cl.media_comment(str(media_pk), rtext, replied_to_comment_id=int(c.pk))
                            ok(f"  ↳ replied to @{u.username}'s comment")
                        except ClientError as e:
                            warn(f"  ↳ comment reply failed: {e}")
                except (FeedbackRequired, RateLimitError):
                    err("Action-blocked mid-run — stopping. Wait before resuming.")
                    persist_session(cl)
                    raise typer.Exit(1)
                except ClientError as e:
                    warn(f"@{u.username} failed: {e}")
                if i < len(hits) - 1:
                    wait = delay + (random.uniform(0, jitter) if jitter else 0)
                    info(f"  waiting {wait:.0f}s…")
                    time.sleep(wait)
            persist_session(cl)
            info(f"pass {round_n}: {sent} DM(s) sent.")
        if not poll:
            return
        time.sleep(poll)


@app.command()
@friendly_errors
def auto(
    on: list[str] = typer.Option(
        [], "--on", "-k", help="Rule 'trigger=reply' (repeatable; first match wins)"
    ),
    fallback: Optional[str] = typer.Option(
        None, "--fallback", "-m", help="Reply when no --on trigger matches ({user}/{name} work)"
    ),
    threads: int = typer.Option(20, "--threads", help="How many recent threads to check"),
    delay: int = typer.Option(30, "--delay", help="Min seconds between replies"),
    jitter: int = typer.Option(15, "--jitter", help="Random extra seconds (0..jitter)"),
    poll: int = typer.Option(0, "--poll", help="Re-check every N seconds (0 = run once)"),
    include_existing: bool = typer.Option(
        False,
        "--include-existing",
        help="Reply to existing unanswered messages on the first run (default: record baseline only)",
    ),
    groups: bool = typer.Option(False, "--groups", help="Also auto-reply in group threads (default: 1:1 only)"),
    log: Optional[Path] = typer.Option(
        None, "--log", help="Per-thread last-replied state (default: profile-scoped dm_auto_state.json)"
    ),
    dry_run: bool = typer.Option(False, "--dry-run", help="Show what would be sent"),
):
    """Auto-reply to incoming DMs (ManyChat-style keyword autoresponder).

    On the first run (no state file yet), records current thread message IDs
    as a baseline without replying to old messages unless --include-existing
    is passed. Skips group threads unless --groups is passed. Use --poll to
    keep running. {user}/{name} are substituted in replies.
    """
    rules = []
    for r in on:
        if "=" not in r:
            err(f"Bad --on rule '{r}' — use 'trigger=reply text'")
            raise typer.Exit(1)
        k, v = r.split("=", 1)
        rules.append((k.casefold(), v))
    if not rules and not fallback:
        err("Nothing to reply with — pass --on 'trigger=reply' and/or --fallback 'msg'")
        raise typer.Exit(1)
    for t in [fallback or "", *(v for _, v in rules)]:
        try:
            validate_template(t)
        except ValueError as e:
            err(str(e))
            raise typer.Exit(1)

    log = log or state_path("dm_auto_state")
    first_run = not log.exists()
    state = load_json(log)

    cl = get_client()
    me = str(cl.user_id)

    def pick_reply(body: str):
        b = body.casefold()
        for k, v in rules:
            if k in b:
                return v
        return fallback

    passes = 0
    backoff = 0
    while True:
        passes += 1
        try:
            thrs = cl.direct_threads(amount=threads)
            backoff = 0
        except (requests.RequestException, OSError) as e:
            if not poll:
                raise
            backoff = min(max(backoff * 2, poll, 10), 300)
            warn(f"[pass {passes}] transient network error ({e}) — retrying in {backoff}s")
            time.sleep(backoff)
            continue
        except ClientError as e:
            if poll:
                backoff = min(max(backoff * 2, poll, 10), 300)
                warn(f"[pass {passes}] could not fetch threads ({e}) — retrying in {backoff}s")
                time.sleep(backoff)
                continue
            err(f"Could not fetch threads: {e}")
            raise typer.Exit(1)

        if first_run and not include_existing and not dry_run:
            for t in thrs:
                messages = getattr(t, "messages", None) or []
                if messages:
                    state[str(t.id)] = str(messages[0].id)
            save_json(log, state)
            persist_session(cl)
            first_run = False
            ok(
                f"Baseline saved for {len(state)} thread(s) — future runs will reply only to new messages "
                "(pass --include-existing to reply to existing threads)."
            )
            if not poll:
                return
            time.sleep(poll)
            continue

        new_msgs = []
        for t in thrs:
            if not groups and len(getattr(t, "users", [])) > 1:
                continue
            messages = getattr(t, "messages", None) or []
            if not messages:
                continue
            last = messages[0]
            if str(getattr(last, "user_id", "")) == me:
                continue
            tid = str(t.id)
            if state.get(tid) == str(last.id):
                continue
            new_msgs.append((t, last))
        if not new_msgs:
            info(f"[pass {passes}] no new inbound messages.")
        sent_count = 0
        for t, last in new_msgs:
            body = getattr(last, "text", "") or ""
            reply = pick_reply(body)
            tid = str(t.id)
            uname, fname = dm_sender(t, last)
            rendered = render_template(reply, uname, fname) if reply else None
            if dry_run:
                console.print(
                    f"  @{uname}: '{body[:50]}' → '{(rendered or '<no match — skipped>')[:50]}'",
                    markup=False,
                )
                continue
            if rendered:
                if sent_count > 0 and (delay or jitter):
                    wait = delay + (random.uniform(0, jitter) if jitter else 0)
                    info(f"  waiting {wait:.0f}s…")
                    time.sleep(wait)
                try:
                    cl.direct_send(rendered, thread_ids=[int(t.id)])
                    sent_count += 1
                    ok(f"replied to @{uname} in thread {tid}")
                except (FeedbackRequired, RateLimitError):
                    err("Action-blocked — stopping.")
                    persist_session(cl)
                    raise typer.Exit(1)
                except ClientError as e:
                    warn(f"thread {tid} reply failed: {e}")
                    continue
            state[tid] = str(last.id)
            save_json(log, state)
        persist_session(cl)
        if dry_run or not poll:
            return
        time.sleep(poll)
