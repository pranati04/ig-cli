"""Post commands: reshare regression + queue validation/passthrough."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from igcli.cli import app

runner = CliRunner()


@pytest.fixture()
def post_client(client):
    client.media_pk_from_code.return_value = 999
    client.media_share_to_story.return_value = SimpleNamespace(pk=555)
    return client


def test_reshare_no_nameerror(post_client):
    """Regression: reshare used resolve_media_pk without importing it."""
    with patch("igcli.commands.post.get_client", return_value=post_client), \
         patch("igcli.commands.post.persist_session"):
        result = runner.invoke(app, ["post", "reshare", "ABC123"])
    assert result.exit_code == 0, result.output
    post_client.media_share_to_story.assert_called_once()
    assert "NameError" not in result.output


@pytest.fixture()
def queue_dir(tmp_path, monkeypatch):
    monkeypatch.setattr("igcli.client.CONFIG_DIR", tmp_path)
    monkeypatch.delenv("IGCLI_PROFILE", raising=False)
    return tmp_path


def _add_args(media_file, **extra):
    args = ["post", "queue-add", "-t", extra.pop("type_", "photo"),
            "-p", str(media_file), "--at", "2027-01-01 10:00"]
    for k, v in extra.items():
        args += [f"--{k.replace('_', '-')}", str(v)]
    return args


def test_queue_add_round_trip(queue_dir, tmp_path):
    img = tmp_path / "pic.png"
    img.write_bytes(b"x")
    result = runner.invoke(app, _add_args(img, music="lofi beats"))
    assert result.exit_code == 0, result.output
    queue = json.loads((queue_dir / "post_queue.json").read_text())
    assert queue[0]["music"] == "lofi beats"
    assert queue[0]["type"] == "photo"


def test_queue_add_poll_passthrough(queue_dir, tmp_path):
    img = tmp_path / "pic.png"
    img.write_bytes(b"x")
    result = runner.invoke(app, _add_args(
        img, type_="story", poll="Coffee or tea?|Coffee|Tea",
    ))
    assert result.exit_code == 0, result.output
    queue = json.loads((queue_dir / "post_queue.json").read_text())
    assert queue[0]["poll"] == "Coffee or tea?|Coffee|Tea"


def test_queue_add_rejects_video_music(queue_dir, tmp_path):
    vid = tmp_path / "clip.mp4"
    vid.write_bytes(b"x")
    result = runner.invoke(app, _add_args(vid, type_="video", music="song"))
    assert result.exit_code == 1
    assert "not supported on feed videos" in result.output


def test_queue_add_rejects_single_file_album(queue_dir, tmp_path):
    img = tmp_path / "pic.png"
    img.write_bytes(b"x")
    result = runner.invoke(app, _add_args(img, type_="album"))
    assert result.exit_code == 1
    assert "2+ files" in result.output


def test_queue_add_rejects_bad_poll(queue_dir, tmp_path):
    img = tmp_path / "pic.png"
    img.write_bytes(b"x")
    result = runner.invoke(app, _add_args(img, type_="story", poll="just a question"))
    assert result.exit_code == 1
    assert "Question|Opt A|Opt B" in result.output


def test_queue_add_rejects_poll_on_photo(queue_dir, tmp_path):
    img = tmp_path / "pic.png"
    img.write_bytes(b"x")
    result = runner.invoke(app, _add_args(img, type_="photo", poll="Q|A|B"))
    assert result.exit_code == 1
    assert "story" in result.output
