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
