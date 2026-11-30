"""Regression tests for DM automation — the defects found in review:

- dm auto read DirectThread.items (doesn't exist) instead of .messages
- dm auto never formatted {user}/{name}
- dm watch --resend was a dead flag
"""

from __future__ import annotations

import json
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


def test_auto_detects_and_formats(dm_patches):
    """auto must read .messages and substitute {user} in the reply."""
    client, _t, _m, _s, log = dm_patches
    result = runner.invoke(app, ["dm", "auto", "-k", "price=It costs $5 {user}", "--log", str(log)])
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
    runner.invoke(app, ["dm", "auto", "-k", "price=$5", "--log", str(log)])
    assert client.direct_send.call_count == 1
    # state file written — second run sees it and skips
    runner.invoke(app, ["dm", "auto", "-k", "price=$5", "--log", str(log)])
    assert client.direct_send.call_count == 1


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
