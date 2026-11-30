"""Regression tests for DM automation — the defects found in review:

- dm auto read DirectThread.items (doesn't exist) instead of .messages
- dm auto never formatted {user}/{name}
- dm watch --resend was a dead flag
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from igcli.cli import app

runner = CliRunner()


@pytest.fixture()
def dm_patches(client, dm_thread, tmp_path):
    thread, msg, sender = dm_thread
    client.direct_threads.return_value = [thread]
    log = tmp_path / "state.json"
    with patch("igcli.commands.dm.get_client", return_value=client), \
         patch("igcli.commands.dm.persist_session"), \
         patch("igcli.commands.dm.state_path", return_value=log):
        yield client, thread, msg, sender, log


def test_auto_first_run_saves_baseline_without_sending(dm_patches):
    """First run with no state file records baseline and does not spam old threads."""
    client, thread, msg, _s, log = dm_patches
    result = runner.invoke(app, ["dm", "auto", "-k", "price=It costs $5 {user}", "--log", str(log)])
    assert result.exit_code == 0, result.output
    client.direct_send.assert_not_called()
    assert json.loads(log.read_text()) == {str(thread.id): str(msg.id)}


def test_auto_detects_and_formats(dm_patches):
    """auto must read .messages and substitute {user} in the reply."""
    client, _t, _m, _s, log = dm_patches
    result = runner.invoke(
        app, ["dm", "auto", "-k", "price=It costs $5 {user}", "--include-existing", "--delay", "0", "--jitter", "0", "--log", str(log)]
    )
    assert result.exit_code == 0, result.output
    client.direct_send.assert_called_once_with("It costs $5 bob", thread_ids=[111])


def test_auto_dry_run_shows_match(dm_patches):
    client, _t, _m, _s, log = dm_patches
    result = runner.invoke(app, ["dm", "auto", "-k", "price=$5 {user}", "--dry-run", "--log", str(log)])
    assert result.exit_code == 0
    assert "@bob" in result.output
    client.direct_send.assert_not_called()


def test_auto_idempotent_second_pass(dm_patches):
    """Once replied, the same message is not processed again."""
    client, _t, _m, _s, log = dm_patches
    runner.invoke(app, ["dm", "auto", "-k", "price=$5", "--include-existing", "--delay", "0", "--jitter", "0", "--log", str(log)])
    assert client.direct_send.call_count == 1
    # state file written — second run sees it and skips
    runner.invoke(app, ["dm", "auto", "-k", "price=$5", "--delay", "0", "--jitter", "0", "--log", str(log)])
    assert client.direct_send.call_count == 1


def test_auto_skips_group_threads_by_default(client, tmp_path):
    """Group threads (2+ other users) are skipped unless --groups is passed."""
    u1 = SimpleNamespace(pk=456, username="bob", full_name="Bob")
    u2 = SimpleNamespace(pk=789, username="carol", full_name="Carol")
    msg = SimpleNamespace(id="m1", user_id=456, text="price?", item_type="text", timestamp="2026-01-01")
    group = SimpleNamespace(id="222", thread_title="grp", users=[u1, u2], messages=[msg], unread=True)
    client.direct_threads.return_value = [group]
    log = tmp_path / "state.json"
    log.write_text("{}")

    with patch("igcli.commands.dm.get_client", return_value=client), \
         patch("igcli.commands.dm.persist_session"), \
         patch("igcli.commands.dm.state_path", return_value=log):
        r1 = runner.invoke(app, ["dm", "auto", "-k", "price=$5", "--delay", "0", "--jitter", "0", "--log", str(log)])
        assert r1.exit_code == 0, r1.output
        client.direct_send.assert_not_called()
        r2 = runner.invoke(app, ["dm", "auto", "-k", "price=$5", "--groups", "--delay", "0", "--jitter", "0", "--log", str(log)])
        assert r2.exit_code == 0, r2.output
        client.direct_send.assert_called_once()


def test_watch_finds_earlier_trigger_comment_from_same_user(client, tmp_path):
    """Regression: a newer non-trigger comment must not mask an older trigger comment."""
    user = SimpleNamespace(pk=456, username="bob", full_name="Bob")
    c_newer = SimpleNamespace(user=user, text="thanks!", pk=6)
    c_older = SimpleNamespace(user=user, text="LINK please", pk=5)
    client.user_id = 1
    client.media_comments.return_value = [c_newer, c_older]
    client.media_pk_from_code.return_value = 999
    log = tmp_path / "watch.json"

    with patch("igcli.commands.dm.get_client", return_value=client), \
         patch("igcli.commands.dm.persist_session"), \
         patch("igcli.commands.dm.state_path", return_value=log):
        result = runner.invoke(app, ["dm", "watch", "ABC", "-k", "link", "-m", "hi {user}", "--log", str(log)])
    assert result.exit_code == 0, result.output
    client.direct_send.assert_called_once_with("hi bob", user_ids=[456])


@pytest.mark.parametrize("bad_tpl", ["Use code {SAVE10", "{user.__class__}", "hi {unknown}"])
def test_bad_template_rejected_upfront(bad_tpl, tmp_path):
    result = runner.invoke(app, ["dm", "blast", bad_tpl, "--to", "bob", "--log", str(tmp_path / "s.json")])
    assert result.exit_code == 1


def test_watch_resend_ignored_previously_sent(client, tmp_path):
    """--resend must clear the already-sent set (was a dead flag)."""
    user = type("U", (), {"pk": 456, "username": "bob", "full_name": "Bob"})()
    comment = type("C", (), {"user": user, "text": "link please", "pk": 5})()
    client.user_id = 1
    client.media_comments.return_value = [comment]
    client.media_pk_from_code.return_value = 999
    log = tmp_path / "watch.json"
    log.write_text(json.dumps({"999": ["456"]}))  # bob already sent

    with patch("igcli.commands.dm.get_client", return_value=client), \
         patch("igcli.commands.dm.persist_session"), \
         patch("igcli.commands.dm.state_path", return_value=log):
        # without --resend: skipped
        r1 = runner.invoke(app, ["dm", "watch", "ABC", "-k", "link", "-m", "hi {user}", "--log", str(log)])
        assert r1.exit_code == 0, r1.output
        client.direct_send.assert_not_called()
        # with --resend: sent again
        r2 = runner.invoke(app, ["dm", "watch", "ABC", "-k", "link", "-m", "hi {user}", "--resend", "--log", str(log)])
        assert r2.exit_code == 0, r2.output
        client.direct_send.assert_called_once()


def test_read_requires_target():
    result = runner.invoke(app, ["dm", "read"])
    assert result.exit_code != 0

def test_read_by_user(dm_patches):
    """dm read --user resolves the user and finds the 1:1 thread."""
    client, thread, _m, sender, _log = dm_patches
    client.user_id_from_username.return_value = sender.pk
    client.direct_messages.return_value = thread.messages
    result = runner.invoke(app, ["dm", "read", "--user", "bob", "-n", "5"])
    assert result.exit_code == 0, result.output
    client.direct_messages.assert_called_once_with(int(thread.id), amount=5)


def test_read_by_user_no_thread(dm_patches):
    """No existing 1:1 thread → clean error, not a crash."""
    client, _t, _m, sender, _log = dm_patches
    client.user_id_from_username.return_value = sender.pk
    client.direct_threads.return_value = []  # no threads at all
    result = runner.invoke(app, ["dm", "read", "--user", "bob"])
    assert result.exit_code == 1
    assert "No existing 1:1 thread" in result.output


def test_blast_uses_shared_templating(dm_patches, tmp_path):
    """blast renders {user}/{name} through the canonical template op."""
    client, _t, _m, _s, _log = dm_patches
    client.user_info_by_username.return_value = SimpleNamespace(
        pk=456, username="bob", full_name="Bob B"
    )
    sent_log = tmp_path / "sent.json"
    result = runner.invoke(app, [
        "dm", "blast", "hi {user} aka {name}", "--to", "bob",
        "--delay", "20", "--jitter", "0", "--log", str(sent_log),
    ])
    assert result.exit_code == 0, result.output
    client.direct_send.assert_called_once_with("hi bob aka Bob B", user_ids=[456])

