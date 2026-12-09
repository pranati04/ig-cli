"""MCP server regression tests — the interface-drift defects."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import igcli.mcp_server as m


@pytest.fixture(autouse=True)
def allow_writes(monkeypatch):
    """Most existing tests exercise write tools, so opt in by default."""
    monkeypatch.setenv("IGCLI_MCP_ALLOW_WRITES", "1")


@pytest.fixture()
def cl(client, fake_user, fake_media, dm_thread):
    thread, _msg, _sender = dm_thread
    client.account_info.return_value = fake_user
    client.media_info.return_value = fake_media
    client.direct_thread.return_value = thread
    client.user_info.return_value = fake_user
    return client


def run(tool, *a, **kw):
    return tool(*a, **kw)


def test_dm_read_uses_messages(cl):
    """Regression: DirectThread has .messages, not .items — always empty before."""
    with patch.object(m, "_cl", return_value=cl), patch.object(m, "persist_session"):
        result = m.dm_read("111")
    assert result["ok"]
    items = result["data"]["items"]
    assert len(items) == 1
    assert items[0]["text"] == "what's the price?"


def test_media_download_resolves_media(cl, tmp_path):
    """Regression: download_media needs a Media object, not the raw ref string."""
    with patch.object(m, "_cl", return_value=cl), \
         patch.object(m, "persist_session"), \
         patch.object(m, "download_media", return_value=[]) as dl:
        result = m.media_download("ABC", str(tmp_path))
    assert result["ok"]
    cl.media_info.assert_called_once()
    assert dl.call_args[0][1] is cl.media_info.return_value


def test_me_not_looked_up_literally(cl):
    with patch.object(m, "_cl", return_value=cl), patch.object(m, "persist_session"):
        result = m.user_info("me")
    assert result["ok"]
    cl.user_id_from_username.assert_not_called()


def test_story_share_per_recipient(cl, fake_media):
    story = SimpleNamespace(pk=888)
    cl.user_stories.return_value = [story]
    cl.user_id_from_username.return_value = 777
    with patch.object(m, "_cl", return_value=cl), patch.object(m, "persist_session"):
        result = m.story_share("alice", ["bob", "carol"])
    assert result["ok"]
    # one call per recipient, never a multi-user batch (broken upstream)
    assert cl.direct_story_share.call_count == 2
    for c in cl.direct_story_share.call_args_list:
        assert len(c.kwargs["user_ids"]) == 1


def test_ig_tool_blocks_writes_by_default(monkeypatch):
    """Write commands are blocked by default to guard against prompt injection."""
    monkeypatch.delenv("IGCLI_MCP_ALLOW_WRITES", raising=False)
    result = m.ig('dm send "hello" --to bob')
    assert result["ok"] is False
    assert "IGCLI_MCP_ALLOW_WRITES" in result["error"]


def test_ig_tool_read_only_allowed_with_devnull_stdin(monkeypatch):
    """Read-only commands run with stdin=DEVNULL so they never touch MCP stdio."""
    monkeypatch.delenv("IGCLI_MCP_ALLOW_WRITES", raising=False)
    captured = {}

    def fake_run(args, **kw):
        captured["args"] = args
        captured["stdin"] = kw.get("stdin")
        return subprocess.CompletedProcess(args, 0, stdout='{"ok": true}', stderr="")

    with patch.object(m.subprocess, "run", side_effect=fake_run):
        result = m.ig("feed explore -n 5")
    assert result == {"ok": True}
    assert captured["stdin"] is subprocess.DEVNULL


def test_ig_tool_shlex_quoting(monkeypatch):
    """Quoted args with spaces must survive when writes are opted in."""
    monkeypatch.setenv("IGCLI_MCP_ALLOW_WRITES", "1")
    captured = {}

    def fake_run(args, **kw):
        captured["args"] = args
        captured["stdin"] = kw.get("stdin")
        return subprocess.CompletedProcess(args, 0, stdout='{"ok": true}', stderr="")

    with patch.object(m.subprocess, "run", side_effect=fake_run):
        result = m.ig('dm send "hello there friend" --to bob')
    assert result == {"ok": True}
    assert captured["stdin"] is subprocess.DEVNULL
    assert '"hello' not in captured["args"]  # quotes consumed by shlex
    assert "hello there friend" in captured["args"]


def test_media_like_partial_success_reported(cl):
    """Partial failure in multi-target MCP writes must report both liked and failed."""
    def like_fn(mid):
        if mid == "222":
            raise RuntimeError("not found")

    cl.media_like.side_effect = like_fn
    with patch.object(m, "_cl", return_value=cl), \
         patch.object(m, "persist_session"), \
         patch.object(m, "resolve_media_id", side_effect=lambda _c, r: r):
        result = m.media_like(["111", "222"])
    assert result["ok"] is True
    assert result["data"]["liked"] == ["111"]
    assert len(result["data"]["failed"]) == 1
    assert result["data"]["failed"][0]["target"] == "222"


def test_parse_json_stream_single():
    assert m._parse_json_stream('{"ok": true}') == {"ok": True}


def test_parse_json_stream_ndjson():
    blob = '{"ok": true, "message": "a"}\n{"ok": true, "message": "b"}'
    parsed = m._parse_json_stream(blob)
    assert parsed["ok"] is True
    assert len(parsed["results"]) == 2


def test_parse_json_stream_garbage():
    assert m._parse_json_stream("not json at all") is None

def test_story_share_partial_failure_reported(cl):
    """Partial failure must not claim all recipients succeeded."""
    story = SimpleNamespace(pk=888)
    cl.user_stories.return_value = [story]

    def resolve(cl_, u):
        return 777 if u == "carol" else 999

    def share(pk, user_ids=None, **kw):
        if user_ids == [777]:
            raise Exception("DMs not accepted")

    cl.direct_story_share.side_effect = share
    with patch.object(m, "_cl", return_value=cl),          patch.object(m, "persist_session"),          patch.object(m, "resolve_user_id", side_effect=lambda c, u: resolve(c, u)):
        result = m.story_share("alice", ["bob", "carol"])
    assert result["ok"]
    assert result["data"]["shared_with"] == ["bob"]
    assert result["data"]["failed"] == ["carol"]


def test_story_share_all_fail_raises(cl):
    story = SimpleNamespace(pk=888)
    cl.user_stories.return_value = [story]
    cl.direct_story_share.side_effect = Exception("nope")
    with patch.object(m, "_cl", return_value=cl),          patch.object(m, "persist_session"),          patch.object(m, "resolve_user_id", return_value=999):
        result = m.story_share("alice", ["bob"])
    assert not result["ok"]



WRITE_TOOL_CALLS = [
    ("dm_send", (("hi", ["bob"])), {}),
    ("media_like", (["111"],), {}),
    ("media_unlike", (["111"],), {}),
    ("media_comment", ("111", "nice"), {}),
    ("media_share", ("111", ["bob"]), {}),
    ("media_download", ("111",), {}),
    ("story_like", ("alice",), {}),
    ("story_share", ("alice", ["bob"]), {}),
    ("user_follow", (["bob"],), {}),
    ("user_unfollow", (["bob"],), {}),
]


@pytest.mark.parametrize("name,args,kwargs", WRITE_TOOL_CALLS)
def test_write_tools_blocked_without_flag(monkeypatch, cl, name, args, kwargs):
    """Every typed write tool must refuse to run without IGCLI_MCP_ALLOW_WRITES."""
    monkeypatch.delenv("IGCLI_MCP_ALLOW_WRITES", raising=False)
    tool = getattr(m, name)
    with patch.object(m, "_cl", return_value=cl), patch.object(m, "persist_session"):
        result = tool(*args, **kwargs)
    assert result["ok"] is False
    assert "IGCLI_MCP_ALLOW_WRITES" in result["error"]
    cl.direct_send.assert_not_called()
    cl.media_like.assert_not_called()
    cl.media_unlike.assert_not_called()
    cl.media_comment.assert_not_called()
    cl.story_like.assert_not_called()
    cl.direct_story_share.assert_not_called()
    cl.user_follow.assert_not_called()
    cl.user_unfollow.assert_not_called()


@pytest.mark.parametrize("name,args,kwargs", WRITE_TOOL_CALLS)
def test_write_tools_allowed_with_flag(cl, tmp_path, name, args, kwargs):
    """With IGCLI_MCP_ALLOW_WRITES set the tools must reach the client layer."""
    tool = getattr(m, name)
    if name == "media_download":
        kwargs = {"out_dir": str(tmp_path)}
    if name == "story_share":
        cl.user_stories.return_value = [SimpleNamespace(pk=888)]
    if name == "story_like":
        cl.user_stories.return_value = []
    with patch.object(m, "_cl", return_value=cl), \
         patch.object(m, "persist_session"), \
         patch.object(m, "resolve_media_id", side_effect=lambda _c, r: r), \
         patch.object(m, "resolve_media_pk", side_effect=lambda _c, r: r), \
         patch.object(m, "resolve_user_id", return_value=999), \
         patch.object(m, "download_media", return_value=[]), \
         patch.object(m, "share_media_via_dm", return_value=["bob"]), \
         patch.object(m, "story_pks_for", return_value=[888]):
        result = tool(*args, **kwargs)
    assert result["ok"] is True, result
