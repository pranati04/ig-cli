"""Machine-output contract: in --json mode stdout must be parseable JSON
(single doc or newline-delimited JSON), never human chatter."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from igcli.cli import app

runner = CliRunner()


def parse_json_stream(blob: str):
    """The contract: stdout is one JSON doc or NDJSON."""
    try:
        return json.loads(blob)
    except ValueError:
        pass
    lines = [ln for ln in blob.splitlines() if ln.strip()]
    assert lines, "empty stdout"
    return [json.loads(ln) for ln in lines]


@pytest.fixture()
def music_client(client, fake_media):
    client.search_music.return_value = [SimpleNamespace(title="Song", display_artist="Artist")]
    client.photo_upload_with_music.return_value = fake_media
    client.user_id_from_username.return_value = 456
    return client


def test_music_chatter_not_on_stdout(music_client, tmp_path):
    """post photo --music --json: stdout must parse as JSON (no 'music:' line)."""
    img = tmp_path / "pic.png"
    img.write_bytes(b"\x89PNG")  # content irrelevant — upload is mocked
    with patch("igcli.commands.post.get_client", return_value=music_client), \
         patch("igcli.commands.post.persist_session"):
        result = runner.invoke(app, [
            "--json", "post", "photo", str(img), "-c", "hi", "--music", "test",
        ])
    assert result.exit_code == 0, result.output
    parse_json_stream(result.stdout)  # raises if stdout is polluted


def test_photo_music_keeps_usertags(music_client, tmp_path):
    """Regression: --tag was silently dropped when combined with --music."""
    img = tmp_path / "pic.png"
    img.write_bytes(b"\x89PNG")
    with patch("igcli.commands.post.get_client", return_value=music_client), \
         patch("igcli.commands.post.persist_session"):
        result = runner.invoke(app, [
            "post", "photo", str(img), "-c", "hi",
            "--tag", "bob:0.3,0.4", "--music", "test",
        ])
    assert result.exit_code == 0
    usertags = music_client.photo_upload_with_music.call_args.kwargs["usertags"]
    assert len(usertags) == 1
    assert usertags[0].x == 0.3 and usertags[0].y == 0.4


def test_media_like_ndjson(client):
    """Multi-target writes emit newline-delimited JSON — each line parseable."""
    client.media_id = lambda x: x
    with patch("igcli.commands.media.get_client", return_value=client), \
         patch("igcli.commands.media.persist_session"):
        result = runner.invoke(app, ["--json", "media", "like", "111", "222"])
    assert result.exit_code == 0
    docs = parse_json_stream(result.stdout)
    assert isinstance(docs, list) and len(docs) == 2
    assert all(d.get("ok") for d in docs)


def test_human_mode_unaffected(music_client, tmp_path):
    """Without --json the music line still shows on stdout for humans."""
    img = tmp_path / "pic.png"
    img.write_bytes(b"\x89PNG")
    with patch("igcli.commands.post.get_client", return_value=music_client), \
         patch("igcli.commands.post.persist_session"):
        result = runner.invoke(app, ["post", "photo", str(img), "--music", "x"])
    assert "music:" in result.output


def test_json_long_caption_with_rich_brackets_preserved(client, fake_media):
    """Blocker 1 regression: Rich must never wrap or strip [markup] from JSON output."""
    caption = "Sale [bold]50%[/bold] off [link] " + ("x" * 160)
    fake_media.caption_text = caption
    client.media_info.return_value = fake_media
    client.media_pk_from_code.return_value = 999
    with patch("igcli.commands.media.get_client", return_value=client), \
         patch("igcli.commands.media.persist_session"):
        result = runner.invoke(app, ["--json", "media", "info", "ABC"])
    assert result.exit_code == 0, result.output
    parsed = json.loads(result.stdout)
    assert parsed["caption"] == caption


def test_human_mode_untrusted_markup_does_not_crash(client, fake_user):
    """High regression: untrusted [/red] in comments must not raise Rich MarkupError."""
    bad_comment = SimpleNamespace(pk=1, user=fake_user, text="lol [/red] [link=https://evil]x[/link]", like_count=0)
    client.media_comments.return_value = [bad_comment]
    client.media_id = lambda x: x
    with patch("igcli.commands.media.get_client", return_value=client), \
         patch("igcli.commands.media.persist_session"):
        result = runner.invoke(app, ["media", "comments", "111"])
    assert result.exit_code == 0, result.output
    assert "[/red]" in result.output


def test_friendly_errors_catches_non_instagrapi_network_error(client):
    """Blocker 3 regression: requests.ConnectionError must emit JSON error, not traceback."""
    import requests

    client.user_info.side_effect = requests.ConnectionError("dns failed")
    with patch("igcli.commands.user.get_client", return_value=client):
        result = runner.invoke(app, ["--json", "user", "info", "123"])
    assert result.exit_code == 1
    assert "Traceback" not in result.output
    err_doc = json.loads(result.stderr.strip())
    assert err_doc["ok"] is False
    assert "ConnectionError" in err_doc["error"]


def test_per_command_json_switches_ok_to_json(client, tmp_path, monkeypatch):
    """Low regression: `ig user unfollowers --json` on baseline save emits JSON."""
    monkeypatch.setattr("igcli.client.CONFIG_DIR", tmp_path)
    monkeypatch.delenv("IGCLI_PROFILE", raising=False)
    client.user_followers.return_value = {1: SimpleNamespace(pk=1)}
    with patch("igcli.commands.user.get_client", return_value=client), \
         patch("igcli.commands.user.persist_session"):
        result = runner.invoke(app, ["user", "unfollowers", "--json"])
    assert result.exit_code == 0, result.output
    doc = json.loads(result.stdout.strip())
    assert doc["ok"] is True
