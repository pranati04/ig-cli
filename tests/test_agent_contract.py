"""What scripts, agents and terminals rely on: JSON on every path, stable error
codes, read-only mode, safe terminal output, and a fast start."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

import pytest
from instagrapi.exceptions import ClientThrottledError
from typer.testing import CliRunner

import igcli.mcp_server as mcp_server
from igcli import client as session
from igcli import render
from igcli.cli import AGENT_GUIDE, app
from igcli.output import slim_thread
from igcli.util import download_media

runner = CliRunner()


def cli(*args, home, **env):
    """The real program in a real process."""
    env = {**os.environ, "IGCLI_HOME": str(home), **env}
    env.pop("IGCLI_CONSOLE_STDERR", None)  # set by importing the MCP server above
    return subprocess.run(
        [sys.executable, "-m", "igcli", *args], capture_output=True, text=True, stdin=subprocess.DEVNULL, env=env
    )


# ---- JSON everywhere ----


def test_usage_error_is_json(tmp_path):
    result = cli("--json", "media", "like", home=tmp_path)
    assert result.returncode == 2
    assert json.loads(result.stderr)["code"] == "usage"


def test_missing_confirmation_is_json(tmp_path):
    result = cli("--json", "media", "delete", "ABC", home=tmp_path)
    assert result.returncode == 1
    assert json.loads(result.stderr.splitlines()[-1])["code"] == "aborted"


def test_not_logged_in_has_a_code(tmp_path):
    result = cli("--json", "feed", "timeline", home=tmp_path)
    assert json.loads(result.stderr)["code"] == "auth_required"


def test_rate_limit_is_marked_retryable(client):
    client.user_info.side_effect = ClientThrottledError("429")
    with patch("igcli.commands.user.get_client", return_value=client):
        result = runner.invoke(app, ["--json", "user", "info", "1"])
    doc = json.loads(result.stderr)
    assert (doc["code"], doc["retryable"]) == ("rate_limited", True)


def test_queue_list_is_json(tmp_path, monkeypatch):
    monkeypatch.setattr("igcli.client.CONFIG_DIR", tmp_path)
    (tmp_path / "post_queue.json").write_text('[{"type": "photo", "path": "/x", "at": "2020-01-01T00:00:00"}]')
    rows = json.loads(runner.invoke(app, ["--json", "post", "queue"]).stdout)
    assert (rows[0]["index"], rows[0]["state"]) == (0, "due")


def test_download_keeps_stdout_json(client, fake_media, tmp_path):
    client.user_medias.return_value = [fake_media]
    client.photo_download_by_url.return_value = tmp_path / "a.jpg"
    with patch("igcli.commands.feed.get_client", return_value=client), patch("igcli.commands.feed.persist_session"):
        result = runner.invoke(app, ["--json", "feed", "user", "1", "--download", "-o", str(tmp_path)])
    assert [json.loads(line) for line in result.stdout.splitlines()]


def test_full_alone_gives_json_and_fields_filter(client, fake_media):
    client.media_info.return_value = fake_media
    with patch("igcli.commands.media.get_client", return_value=client), patch("igcli.commands.media.persist_session"):
        json.loads(runner.invoke(app, ["--full", "media", "url", "1"]).stdout)
        result = runner.invoke(app, ["--fields", "code,user.username", "media", "info", "1"])
    assert json.loads(result.stdout) == {"code": "ABC", "user.username": "alice"}


def test_post_result_has_url_and_pk(client, fake_media, tmp_path):
    img = tmp_path / "a.png"
    img.write_bytes(b"x")
    client.photo_upload.return_value = fake_media
    with patch("igcli.commands.post.get_client", return_value=client), patch("igcli.commands.post.persist_session"):
        doc = json.loads(runner.invoke(app, ["--json", "post", "photo", str(img)]).stdout)
    assert (doc["url"], doc["pk"]) == ("https://instagram.com/p/ABC/", "999")


@pytest.mark.parametrize("sender,seen,unread", [(456, False, True), (456, True, False), (123, False, False)])
def test_unread_comes_from_read_receipts(sender, seen, unread):
    thread = NS(id=1, thread_title="", users=[], messages=[NS(user_id=sender)], is_seen=lambda _me: seen)
    assert slim_thread(thread, me="123")["unread"] is unread


# ---- read-only mode ----


@pytest.mark.parametrize("command", [
    ["post", "photo", __file__, "-c", "--help"],  # slipped past the 0.1.1 filter
    ["dm", "send", "--to", "bob", "--", "--help"],  # same
    ["post", "queue", "--clear-done"],
    ["user", "unfollowers", "--file", "/tmp/x"],
    ["feed", "user", "bob", "--download"],
    ["activity", "list", "--mark-seen"],
    ["auth", "logout"],
])
def test_read_only_refuses_every_write(command, client):
    with patch(f"igcli.commands.{command[0]}.get_client", return_value=client, create=True) as get_client:
        result = runner.invoke(app, ["--json", "--read-only", *command])
    assert result.exit_code == 1
    assert json.loads(result.stderr)["code"] == "read_only"
    get_client.assert_not_called()


def test_read_only_story_view_does_not_mark_seen(client):
    client.user_stories.return_value = [NS(pk=1)]
    with patch("igcli.commands.story.get_client", return_value=client), patch("igcli.commands.story.persist_session"):
        assert runner.invoke(app, ["--json", "--read-only", "story", "view", "1"]).exit_code == 0
    client.story_seen.assert_not_called()


def test_mcp_ig_tool_cannot_be_tricked_into_writing(tmp_path, monkeypatch):
    monkeypatch.setenv("IGCLI_HOME", str(tmp_path))
    result = mcp_server.ig("dm send --to bob -- --help")
    assert result["code"] == "read_only"


def test_mcp_ig_tool_reads_in_a_real_child(tmp_path, monkeypatch):
    monkeypatch.setenv("IGCLI_HOME", str(tmp_path))
    assert mcp_server.ig("post queue") == {"ok": True, "results": []}

def _served_tools(**env):
    code = (
        "import asyncio, json, igcli.mcp_server as m;"
        "print(json.dumps([[t.name for t in asyncio.run(m.server.list_tools())], m.server.instructions]))"
    )
    child = subprocess.run([sys.executable, "-c", code], env={**os.environ, **env}, capture_output=True, text=True)
    return json.loads(child.stdout)


WRITE_TOOLS = {
    "dm_send", "media_like", "media_unlike", "media_comment", "media_share", "media_download",
    "story_like", "story_share", "user_follow", "user_unfollow",
}


@pytest.mark.parametrize("env", [{}, {"IGCLI_MCP_ALLOW_WRITES": "1", "IGCLI_READ_ONLY": "1"}])
def test_mcp_write_tools_are_off_unless_allowed(env):
    tools, instructions = _served_tools(**env)
    assert not WRITE_TOOLS & set(tools)
    assert {"feed_user", "dm_read", "ig"} <= set(tools)
    assert "IGCLI_MCP_ALLOW_WRITES=1" in instructions


def test_mcp_write_tools_can_be_allowed():
    tools, instructions = _served_tools(IGCLI_MCP_ALLOW_WRITES="1")
    assert set(tools) >= WRITE_TOOLS
    assert "IGCLI_MCP_ALLOW_WRITES" not in instructions


def test_mcp_tools_say_whether_they_write():
    fresh = MagicMock()
    with patch.object(mcp_server, "server", fresh), patch.object(mcp_server, "_writes_allowed", return_value=True):
        mcp_server.reads(len)
        mcp_server.writes(len)
    read, write = (c.kwargs["annotations"] for c in fresh.tool.call_args_list)
    assert read.read_only_hint is True
    assert write.destructive_hint is True


def test_mcp_batch_stops_when_the_account_is_limited():
    action = MagicMock(side_effect=ClientThrottledError("429"))
    result = mcp_server._batch(["a", "b", "c"], action, "liked")
    assert action.call_count == 1
    assert [f["target"] for f in result["failed"]] == ["a", "b", "c"]


# ---- sessions ----


def test_proxy_survives_the_login(tmp_path, monkeypatch):
    from igcli.igclient import IgClient

    monkeypatch.setattr("igcli.client.CONFIG_DIR", tmp_path)
    cl = IgClient()
    cl.set_proxy("http://u:p@host:1")
    cl.authorization_data = {"sessionid": "1%3Ax"}
    session.save_session(cl)
    assert session.load_client().private.proxies["https"] == "http://u:p@host:1"


@pytest.mark.parametrize("name", ["../../evil", "a/b", ".hidden"])
def test_profile_name_cannot_leave_the_config_dir(name):
    assert runner.invoke(app, ["--profile", name, "auth", "logout"]).exit_code == 2


def test_auth_list(tmp_path):
    (tmp_path / "session.json").write_text("{}")
    (tmp_path / "session_work.json").write_text("{}")
    (tmp_path / "meta_work.json").write_text('{"username": "acme"}')
    rows = json.loads(cli("--json", "--profile", "work", "auth", "list", home=tmp_path).stdout)
    assert {"profile": "work", "username": "acme", "active": True} in rows
    assert {"profile": "default", "username": "", "active": False} in rows


def test_doctor_reports_problems(tmp_path):
    (tmp_path / "dm_sent.json").write_text("{broken")
    result = cli("--json", "doctor", home=tmp_path)
    checks = {c["check"]: c["status"] for c in json.loads(result.stdout)}
    assert result.returncode == 1
    assert (checks["session"], checks["state files"]) == ("fail", "fail")


# ---- terminal ----


def test_escape_codes_from_strangers_are_removed(client, fake_user):
    client.media_comments.return_value = [NS(pk=1, user=fake_user, text="hi\x1b]52;c;ZXZpbA==\x07", like_count=0)]
    client.media_likers.return_value = [NS(pk=1, username="x", full_name="a\x1b[2J")]
    with patch("igcli.commands.media.get_client", return_value=client), patch("igcli.commands.media.persist_session"):
        assert "\x1b" not in runner.invoke(app, ["media", "comments", "1"]).stdout
        assert "\x1b[2J" not in runner.invoke(app, ["media", "likers", "1"]).stdout


def test_ansi_image_is_not_wrapped(capsys, tmp_path, monkeypatch):
    from PIL import Image

    for name in ("KITTY_WINDOW_ID", "WEZTERM_PANE", "TERM_PROGRAM"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TERM", "xterm")
    path = tmp_path / "i.png"
    Image.new("RGB", (40, 40), "red").save(path)
    render.show(path, width=40)
    assert len(capsys.readouterr().out.splitlines()) == 20


# ---- performance and docs ----


def test_download_uses_the_urls_it_already_has(tmp_path, fake_media, client):
    part = NS(pk=1, media_type=1, thumbnail_url="https://x/1.jpg", video_url=None)
    fake_media.media_type, fake_media.resources = 8, [part, part]
    assert len(download_media(client, fake_media, tmp_path)) == 2
    client.album_download.assert_not_called()


def test_start_does_not_load_instagrapi():
    code = "import sys, igcli.cli; print([m for m in ('instagrapi', 'requests', 'PIL') if m in sys.modules])"
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip() == "[]"


def test_agent_guide_names_every_command():
    commands = json.loads(runner.invoke(app, ["schema"]).stdout)
    assert len(commands) > 100
    words = AGENT_GUIDE.replace("|", " ").split()
    missing = [
        c["command"] for c in commands
        if c["command"] != "agent-guide" and c["command"].split()[-1] not in words and "-" + c["command"].split("-")[-1] not in words
    ]
    assert not missing
