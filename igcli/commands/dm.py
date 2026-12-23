"""`ig dm` — direct messages."""

from __future__ import annotations

import contextlib
import itertools
import random
import time
from collections.abc import Iterable
from functools import partial
from pathlib import Path
from typing import Optional

import typer

from ..automation import DailyLimitReached, DmSender, fetch, single_run
from ..client import friendly_errors, get_client, persist_session, read_only
from ..errors import CliError, is_account_stop, is_instagram_error
from ..ops import dm_sender, render_template, validate_template
from ..output import (
    console,
    dump_json,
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
from ..state import load_json, save_json, state_path, update_json
from ..util import find_direct_thread, resolve_media_pk, resolve_user_id

app = typer.Typer(help="Direct messages: threads, read, send, pending.", no_args_is_help=True)

JsonOpt = typer.Option(False, "--json", help="Raw JSON output")

ToOpt = typer.Option([], "--to", "-u", help="Recipient username(s) — creates/finds thread")
ThreadOpt = typer.Option(None, "--thread", "-t", help="Thread id")


@app.command()
@friendly_errors
@read_only()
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
        dump_json(threads, slim=lambda t: slim_thread(t, me=cl.user_id))
        return
    for t in threads:
        users = ",".join(f"@{u.username}" for u in t.users)
        last = (t.messages[0].text if t.messages and t.messages[0].text else "…")
        title = t.thread_title or ""
        console.print(f"{t.id}  {users}  {title}  | {last}", markup=False)


@app.command()
@friendly_errors
@read_only()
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
            raise CliError(f"No existing 1:1 thread with {user} — send them a message first.", "not_found")
    if thread_id is None:
        raise CliError("Pass a thread id or --user USERNAME.", "usage")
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
        raise CliError("Pass --to USERNAME or --thread ID.", "usage")
    persist_session(cl)
    ok(f"Sent (message id {msg.id}).", message_id=str(msg.id))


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
        raise CliError("Pass --to USERNAME or --thread ID.", "usage")
    persist_session(cl)
    ok(f"Sent (message id {msg.id}).", message_id=str(msg.id))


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
        raise CliError("Pass --to USERNAME or --thread ID.", "usage")
    persist_session(cl)
    ok(f"Sent (message id {msg.id}).", message_id=str(msg.id))


@app.command()
@friendly_errors
@read_only()
def pending(as_json: bool = JsonOpt):
    """List pending DM requests."""
    cl = get_client()
    threads = cl.direct_pending_inbox()
    persist_session(cl)
    if want_json(as_json):
        dump_json(threads, slim=lambda t: slim_thread(t, me=cl.user_id))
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
@read_only()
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


DailyLimitOpt = typer.Option(
    50, "--daily-limit", help="Max automated DMs per 24 hours for this profile, across commands (0 = off)"
)


def _check_templates(*templates: str) -> None:
    for t in templates:
        try:
            validate_template(t)
        except ValueError as e:
            raise CliError(str(e), "usage") from e


def _clean_usernames(names: Iterable[str]) -> list[str]:
    """Strip spaces and @, drop blanks and # comments, and dedupe ignoring case."""
    unique: dict[str, str] = {}
    for raw in names:
        name = raw.strip()
        if not name or name.startswith("#"):
            continue
        name = name.lstrip("@").strip()
        unique.setdefault(name.lower(), name)
    return list(unique.values())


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
    daily_limit: int = DailyLimitOpt,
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
    _check_templates(text)
    everyone = _clean_usernames([*to, *(file.read_text().splitlines() if file else [])])
    if not everyone:
        raise CliError("No recipients — pass --to and/or --file.", "usage")
    log = log or state_path("dm_sent")
    if delay + jitter < 20:
        warn("Very low pacing — Instagram will likely action-block this account.")

    with contextlib.nullcontext() if dry_run else single_run(log):
        sent_log = {} if resend else load_json(log)
        waiting = [t for t in everyone if t.lower() not in sent_log]
        skipped = len(everyone) - len(waiting)
        if skipped:
            info(f"Skipping {skipped} already-messaged user(s) per {log} (--resend to override)")
        targets = waiting[:limit]
        if not targets:
            ok("Nothing to send — everyone on the list was already messaged.", sent=0, failed=0, skipped=skipped)
            return
        if dry_run:
            sample = render_template(text, targets[0], targets[0])
            ok(f"{len(targets)} recipient(s):", recipients=targets, preview=sample)
            if not want_json(False):
                for t in targets:
                    console.print(f"  @{t}", markup=False)
                console.print(f"\nMessage preview:\n  {sample}", markup=False)
            return
        _run_blast(text, targets, log, delay, jitter, daily_limit, skipped, len(waiting))


def _with_entry(key: str, entry: dict, log: dict) -> dict:
    return {**log, key: entry}


def _run_blast(text, targets, log, delay, jitter, daily_limit, skipped, waiting) -> None:
    cl = get_client()
    sender = DmSender(cl, delay, jitter, daily_limit)
    failed = 0
    try:
        for i, uname in enumerate(targets):
            tag = f"[{i + 1}/{len(targets)}] @{uname}"

            entry: dict[str, str] = {}

            def prepare(uname=uname, entry=entry):
                u = cl.user_info_by_username(uname)
                entry["user_id"] = str(u.pk)
                return render_template(text, u.username, u.full_name or u.username), {"user_ids": [int(u.pk)]}

            try:
                msg = sender.send(prepare)
            except DailyLimitReached as e:
                warn(str(e))
                break
            except Exception as e:
                if not is_instagram_error(e):
                    raise
                failed += 1
                warn(f"{tag} failed: {e}")
                continue
            entry["message_id"] = str(msg.id)
            update_json(log, partial(_with_entry, uname.lower(), entry))
            ok(f"{tag} (msg {msg.id})", user=uname, message_id=str(msg.id))
    finally:
        persist_session(cl)
    ok(
        f"Done — {sender.sent} sent, {failed} failed.",
        sent=sender.sent, failed=failed, skipped=skipped, pending=waiting - sender.sent,
    )
    if failed:
        raise typer.Exit(1)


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
    limit: int = typer.Option(10, "--limit", help="Max DMs per pass"),
    daily_limit: int = DailyLimitOpt,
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
    _check_templates(text, *reply)
    log = log or state_path("dm_watch_sent")
    cl = get_client()
    media_pk = str(resolve_media_pk(cl, ref))
    already = set() if resend else set(load_json(log).get(media_pk, []))
    me = str(cl.user_id)
    trigs = [t.casefold() for t in trigger]

    def matches(body: str) -> bool:
        b = body.strip().casefold()
        return b in trigs if exact else any(t in b for t in trigs)

    def matching_commenters() -> list:
        hits: dict[str, tuple] = {}
        for c in cl.media_comments(media_pk, amount=scan):
            u = getattr(c, "user", None)
            if u and str(u.pk) != me and matches(c.text or ""):
                hits.setdefault(str(u.pk), (u, c))
        return list(hits.values())

    if dry_run:
        found = matching_commenters()
        ok(
            f"{len(found)} matched commenter(s) for {trigger}:",
            matches=[
                {"user": u.username, "comment": c.text or "", "already_sent": str(u.pk) in already} for u, c in found
            ],
        )
        if not want_json(False):
            for u, c in found:
                tag = " [dim](already sent)[/dim]" if str(u.pk) in already else ""
                console.print(f"  @{esc(u.username)}{tag} — {esc((c.text or '')[:60])}")
        return

    def remember(user_pk: str) -> None:
        already.add(user_pk)
        # merge into the file: other posts, other watchers and earlier runs stay
        update_json(log, lambda sent: {**sent, media_pk: sorted({*sent.get(media_pk, []), user_pk})})

    sender = DmSender(cl, delay, jitter, daily_limit)
    with single_run(log, media_pk):
        for round_n in itertools.count(1):
            hits = [(u, c) for u, c in fetch(matching_commenters, poll) if str(u.pk) not in already][:limit]
            before = sender.sent
            try:
                for i, (u, c) in enumerate(hits):
                    _message_commenter(cl, sender, text, reply, media_pk, u, c, remember, f"[{i + 1}/{len(hits)}]")
            except DailyLimitReached as e:
                warn(str(e))
            finally:
                persist_session(cl)
            if hits:
                info(f"pass {round_n}: {sender.sent - before} DM(s) sent.")
            else:
                info(f"[pass {round_n}] no new commenters matching {trigger}.")
            if not poll:
                return
            time.sleep(poll)


def _message_commenter(cl, sender, text, replies, media_pk, u, c, remember, tag) -> None:
    name = u.full_name or u.username

    def prepare() -> tuple[str, dict]:
        return render_template(text, u.username, name), {"user_ids": [int(u.pk)]}

    try:
        sender.send(prepare)
    except Exception as e:
        if not is_instagram_error(e):
            raise
        warn(f"@{u.username} failed: {e}")
        return
    remember(str(u.pk))
    ok(f"{tag} DM sent to @{u.username}", user=u.username)
    if not replies:
        return
    try:
        cl.media_comment(
            media_pk, render_template(random.choice(replies), u.username, name), replied_to_comment_id=int(c.pk)
        )
        ok(f"  ↳ replied to @{u.username}'s comment", user=u.username, comment=str(c.pk))
    except Exception as e:
        if is_account_stop(e) or not is_instagram_error(e):
            raise
        warn(f"  ↳ comment reply failed: {e}")


def _parse_rules(on: list[str]) -> list[tuple[str, str]]:
    rules = []
    for r in on:
        trigger, sep, reply = r.partition("=")
        if not sep:
            raise CliError(f"Bad --on rule '{r}' — use 'trigger=reply text'", "usage")
        rules.append((trigger.casefold(), reply))
    return rules


def _new_inbound(threads: list, state: dict, me: str, groups: bool) -> list[tuple]:
    """(thread, message) for each thread whose latest message is new and not ours."""
    found = []
    for t in threads:
        messages = getattr(t, "messages", None) or []
        if not messages or (not groups and len(getattr(t, "users", [])) > 1):
            continue
        last = messages[0]
        if str(getattr(last, "user_id", "")) != me and state.get(str(t.id)) != str(last.id):
            found.append((t, last))
    return found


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
    daily_limit: int = typer.Option(
        0, "--daily-limit", help="Stop replying after this many automated DMs in 24 hours (0 = off)"
    ),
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
    rules = _parse_rules(on)
    if not rules and not fallback:
        raise CliError("Nothing to reply with — pass --on 'trigger=reply' and/or --fallback 'msg'", "usage")
    _check_templates(fallback or "", *(reply for _, reply in rules))
    log = log or state_path("dm_auto_state")
    cl = get_client()
    me = str(cl.user_id)

    def reply_for(thread, message) -> tuple[str, str, Optional[str]]:
        body = getattr(message, "text", "") or ""
        template = next((r for k, r in rules if k in body.casefold()), fallback)
        uname, fname = dm_sender(thread, message)
        return uname, body, render_template(template, uname, fname) if template else None

    def read_threads() -> list:
        return cl.direct_threads(amount=threads)

    if dry_run:
        plan = [reply_for(t, last) for t, last in _new_inbound(read_threads(), load_json(log), me, groups)]
        if want_json(False):
            ok(f"{len(plan)} new message(s)", replies=[{"user": u, "text": b, "reply": r} for u, b, r in plan])
            return
        for uname, body, reply in plan:
            console.print(f"  @{uname}: '{body[:50]}' → '{(reply or '<no match — skipped>')[:50]}'", markup=False)
        if not plan:
            info("No new inbound messages.")
        return

    sender = DmSender(cl, delay, jitter, daily_limit)
    with single_run(log):
        state = load_json(log)
        baseline = not log.exists() and not include_existing
        for pass_n in itertools.count(1):
            found = fetch(read_threads, poll)
            if baseline:
                state.update({str(t.id): str(t.messages[0].id) for t in found if getattr(t, "messages", None)})
                save_json(log, state)
                ok(
                    f"Baseline saved for {len(state)} thread(s) — future runs will reply only to new messages "
                    "(pass --include-existing to reply to existing threads)."
                )
                baseline = False
            else:
                _reply_all(sender, _new_inbound(found, state, me, groups), reply_for, state, log, pass_n)
            persist_session(cl)
            if not poll:
                return
            time.sleep(poll)


def _to_thread(text: str, thread_id: str) -> tuple[str, dict]:
    return text, {"thread_ids": [int(thread_id)]}


def _reply_all(sender, new, reply_for, state, log, pass_n) -> None:
    if not new:
        info(f"[pass {pass_n}] no new inbound messages.")
    for t, last in new:
        tid = str(t.id)
        uname, _, reply = reply_for(t, last)
        if reply:
            try:
                sender.send(partial(_to_thread, reply, tid))
            except DailyLimitReached as e:
                warn(str(e))
                return  # these threads stay unanswered in the log, so a later pass replies
            except Exception as e:
                if not is_instagram_error(e):
                    raise
                warn(f"thread {tid} reply failed: {e}")
                continue
            ok(f"replied to @{uname} in thread {tid}", user=uname, thread=tid)
        state[tid] = str(last.id)
        save_json(log, state)
