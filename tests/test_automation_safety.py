"""Automation must never message or post twice, lose queued work, or keep
sending after Instagram said stop. Each test failed on igcli 0.1.1."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest
from instagrapi.exceptions import (
    ClientConnectionError,
    ClientError,
    FeedbackRequired,
    LoginRequired,
    MediaNotFound,
    PleaseWaitFewMinutes,
)
from typer.testing import CliRunner

from igcli import automation, post_queue
from igcli.cli import app

runner = CliRunner()


@pytest.fixture()
def config_dir(monkeypatch, tmp_path):
    monkeypatch.setattr("igcli.client.CONFIG_DIR", tmp_path)
    return tmp_path


@pytest.fixture()
def ig(client, config_dir):
    """Run a command against the mocked client."""
    client.user_info_by_username.side_effect = lambda n: NS(pk=sum(map(ord, n)), username=n, full_name=n)

    def run(*args):
        group = args[1] if args[0] == "--json" else args[0]
        with patch(f"igcli.commands.{group}.get_client", return_value=client), \
             patch(f"igcli.commands.{group}.persist_session"):
            return runner.invoke(app, list(args))

    return run


def _comment(pk, name, text="link"):
    return NS(user=NS(pk=pk, username=name, full_name=name), text=text, pk=pk * 10)


# ---- blast ----


@pytest.mark.parametrize("error", [PleaseWaitFewMinutes("wait"), FeedbackRequired("spam"), LoginRequired("out")])
def test_blast_stops_when_the_account_is_limited(ig, client, error):
    client.direct_send.side_effect = error
    result = ig("dm", "blast", "hi", "--to", "a", "--to", "b", "--to", "c")
    assert result.exit_code == 1
    assert client.direct_send.call_count == 1


def test_blast_skips_one_bad_user_and_reports_it(ig, client):
    client.direct_send.side_effect = [ClientError("no such user"), NS(id=1)]
    result = ig("--json", "dm", "blast", "hi", "--to", "a", "--to", "b")
    assert result.exit_code == 1
    summary = json.loads(result.stdout.splitlines()[-1])
    assert (summary["sent"], summary["failed"], summary["pending"]) == (1, 1, 1)


def test_blast_dedupes_ignoring_case_and_spaces(ig, client):
    ig("dm", "blast", "hi", "--to", "Bob", "--to", " @bob")
    assert client.direct_send.call_count == 1


def test_blast_rerun_with_nothing_left_is_success(ig, client, config_dir):
    (config_dir / "dm_sent.json").write_text('{"bob": {}}')
    assert ig("dm", "blast", "hi", "--to", "bob").exit_code == 0
    client.direct_send.assert_not_called()


def test_daily_limit_is_shared_and_rolls_over(ig, client, config_dir):
    now = time.time()
    (config_dir / "dm_daily.json").write_text(json.dumps([now - 90000, now - 100]))  # one expired, one recent
    result = ig("--json", "dm", "blast", "hi", "--to", "a", "--to", "b", "--daily-limit", "2")
    assert client.direct_send.call_count == 1
    assert json.loads(result.stdout.splitlines()[-1])["pending"] == 1
    assert "Daily limit" in result.stderr


def test_second_run_on_the_same_log_is_refused(ig, client, config_dir):
    with automation.single_run(config_dir / "dm_sent.json"):
        result = ig("dm", "blast", "hi", "--to", "a")
    assert result.exit_code == 1
    client.direct_send.assert_not_called()


# ---- watch ----


def test_watch_resend_keeps_the_old_history(ig, client, config_dir):
    log = config_dir / "dm_watch_sent.json"
    log.write_text('{"999": ["1", "2"]}')
    client.media_comments.return_value = [_comment(1, "a")]
    ig("dm", "watch", "999", "-k", "link", "-m", "hi", "--resend")
    assert set(json.loads(log.read_text())["999"]) == {"1", "2"}


def test_two_watchers_keep_each_others_history(ig, client, config_dir):
    log = config_dir / "dm_watch_sent.json"
    client.media_comments.return_value = [_comment(1, "a")]
    client.direct_send.side_effect = lambda *a, **k: log.write_text('{"555": ["7"]}')  # the other watcher saves
    ig("dm", "watch", "999", "-k", "link", "-m", "hi")
    assert json.loads(log.read_text()) == {"555": ["7"], "999": ["1"]}


@pytest.mark.parametrize("blip", [ClientConnectionError("blip"), PleaseWaitFewMinutes("wait")])
def test_watch_keeps_polling_after_a_temporary_problem(ig, client, blip):
    client.media_comments.side_effect = [blip, KeyboardInterrupt]
    ig("dm", "watch", "999", "-k", "link", "-m", "hi", "--poll", "1")
    assert client.media_comments.call_count == 2


@pytest.mark.parametrize("command", [
    ("dm", "watch", "999", "-k", "link", "-m", "hi", "--poll", "1"),
    ("dm", "auto", "-m", "hi", "--poll", "1"),
])
def test_polling_ends_when_logged_out(ig, client, command):
    client.media_comments.side_effect = client.direct_threads.side_effect = [LoginRequired("out"), KeyboardInterrupt]
    assert ig(*command).exit_code == 1
    assert client.media_comments.call_count + client.direct_threads.call_count == 1


# ---- queue ----


def _queue(config_dir, tmp_path, n=1, **extra):
    img = tmp_path / "p.png"
    img.write_bytes(b"x")
    items = [{"type": "photo", "path": str(img), "at": "2020-01-01T00:00:00", **extra} for _ in range(n)]
    (config_dir / "post_queue.json").write_text(json.dumps(items))
    return img


def test_post_added_during_a_run_is_not_lost(ig, client, config_dir, tmp_path):
    img = _queue(config_dir, tmp_path)

    def upload(*_a, **_k):
        added = runner.invoke(app, ["post", "queue-add", "-t", "photo", "-p", str(img), "--at", "2030-01-01 10:00"])
        assert added.exit_code == 0
        return NS(code="C", pk=1)

    client.photo_upload.side_effect = upload
    ig("post", "queue-run")
    assert [i.get("done") for i in post_queue.load()] == [True, False]


def test_queue_stops_when_blocked_and_keeps_the_attempts(ig, client, config_dir, tmp_path):
    _queue(config_dir, tmp_path, n=3)
    client.photo_upload.side_effect = FeedbackRequired("spam")
    assert ig("post", "queue-run").exit_code == 1
    assert client.photo_upload.call_count == 1
    assert post_queue.load()[0]["attempts"] == 0


def test_interrupted_post_is_reported_not_reposted(ig, client, config_dir, tmp_path):
    _queue(config_dir, tmp_path, status="in_progress")
    result = ig("post", "queue-run")
    assert "may already be live" in result.stderr
    client.photo_upload.assert_not_called()

    assert ig("post", "queue-retry", "0").exit_code == 0
    client.photo_upload.return_value = NS(code="C", pk=1)
    ig("post", "queue-run")
    client.photo_upload.assert_called_once()


def test_queue_rm_all_or_nothing(ig, config_dir, tmp_path):
    _queue(config_dir, tmp_path, n=2)
    assert ig("post", "queue-rm", "0", "9").exit_code == 1
    assert len(post_queue.load()) == 2


def test_batch_reports_failures_in_the_exit_code(ig, client, tmp_path):
    (tmp_path / "a.jpg").write_bytes(b"x")
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps([{"type": "photo", "path": "a.jpg"}] * 2))
    client.photo_upload.side_effect = [ClientError("bad"), NS(code="C", pk=1)]
    result = ig("--json", "post", "batch", str(manifest))
    assert result.exit_code == 1
    assert client.photo_upload.call_count == 2
    assert json.loads(result.stdout.splitlines()[-1])["failed"] == 1


# ---- bulk actions and snapshots ----


def test_bulk_like_continues_past_a_deleted_post(ig, client):
    client.media_like.side_effect = [MediaNotFound("gone"), True]
    assert ig("media", "like", "1", "2").exit_code == 1
    assert client.media_like.call_count == 2


def test_bulk_follow_stops_and_lists_the_rest(ig, client):
    client.user_follow.side_effect = [True, FeedbackRequired("spam")]
    result = ig("--json", "user", "follow", "1", "2", "3")
    assert client.user_follow.call_count == 2
    assert json.loads(result.stderr)["pending"] == ["2", "3"]


def test_incomplete_follower_list_keeps_the_snapshot(ig, client, config_dir):
    snapshot = config_dir / "followers_me.json"
    snapshot.write_text(json.dumps({"pks": [str(i) for i in range(500)]}))
    client.user_followers.return_value = {}
    assert ig("user", "unfollowers").exit_code == 1
    assert len(json.loads(snapshot.read_text())["pks"]) == 500


def test_unfollowers_names_come_from_the_snapshot(ig, client):
    everyone = {str(i): NS(pk=str(i), username=f"u{i}") for i in range(20)}
    client.user_followers.return_value = everyone
    ig("user", "unfollowers")
    client.user_followers.return_value = {k: v for k, v in everyone.items() if k != "3"}
    result = ig("user", "unfollowers")
    assert "- @u3" in result.output
    client.user_info.assert_not_called()
