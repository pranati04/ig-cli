"""Run every command body once, in both output modes, against a mocked client.
Catches typos and broken imports that `--help` never reaches."""

from __future__ import annotations

import json
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from igcli.cli import app
from igcli.weblogin import WebLoginError

runner = CliRunner()

COMMANDS = """
account info | account edit --bio x | account picture {file} | account set-private | account set-public
account security | activity list | auth status
dm threads | dm read 111 | dm send hi --to 456 | dm send-photo {file} --to 456 | dm send-video {file} --thread 111
dm pending | dm approve 111 | dm search bob | dm seen 111 1
dm blast hi --to bob --dry-run | dm watch 1 -k cap -m hi --dry-run | dm auto -m hi --dry-run
feed timeline | feed user | feed user 1 --download -o {dir} | feed reels 1 | feed liked | feed saved
feed explore | feed reels-explore | feed collections
media info 1 | media like 1 2 | media unlike 1 | media comment 1 hi | media comments 1 | media comment-pin 1 2
media comment-unpin 1 2 | media comment-delete 1 2 3 | media comment-like 2 | media likers 1 | media save 1
media unsave 1 | media archive 1 | media unarchive 1 | media edit 1 -c x | media pin 1 | media unpin 1
media delete 1 --yes | media download 1 -o {dir} | media share 1 --to 456 | media url 1
post photo {file} | post photo {file} --music x --tag 456 | post video {file} | post reel {file}
post reel {file} --music x | post album {file} {file} | post album {file} {file} --music x
post story {file} -m 456 --link https://x --poll Q|A|B | post story {file} --music x | post reshare 1
post note hi | post note hi --music x | post note-delete --yes | post queue | post queue-run
search users x | search hashtags x | search top x | search places x | search hashtag x | search reels x | search tag x
story tray | story list 1 | story view 1 | story download 1 -o {dir} | story download 55 -o {dir} | story viewers 5
story like 1 | story unlike 5 --pk | story share 1 --to 456 | story delete 5 --yes
user info | user followers | user following 1 | user follow 1 | user unfollow 1 | user block 1 | user unblock 1
user restrict 1 | user unrestrict 1 | user remove-follower 1 | user requests | user approve 1 | user decline 1
user highlights 1 | user friendship 1 | user mute 1 | user unmute 1 | user pinned | user unfollowers
"""
CASES = [c.strip() for c in COMMANDS.replace("Q|A|B", "Q/A/B").replace("\n", "|").split("|") if c.strip()]


@pytest.fixture()
def instagram(client, fake_user, fake_media, dm_thread):
    thread, message, _sender = dm_thread
    comment = NS(pk=5, user=NS(pk=456, username="bob", full_name="Bob"), text="cap", like_count=0)
    story = NS(pk=55, media_type=1, user=fake_user, taken_at="", thumbnail_url="https://x/s.jpg", video_url=None)
    place = NS(pk=1, name="Paris", city="", lat=0, lng=0)
    fake_user.external_url = "https://x"
    client.user_info.return_value = client.user_info_by_username.return_value = fake_user
    client.account_info.return_value = NS(**vars(fake_user), email="", phone_number="")
    client.account_security_info.return_value = {"login_activity": [{}]}
    client.news_inbox_v1.return_value = {"stories": [{"args": {"text": "x"}}]}
    for name in ("user_medias", "user_clips", "liked_medias", "collection_medias_by_name", "explore_reels",
                 "hashtag_medias_top", "user_pinned_medias"):
        getattr(client, name).return_value = [fake_media]
    for name in ("user_followers_v1", "user_following_v1", "media_likers", "story_viewers", "user_follow_requests",
                 "direct_search", "search_users"):
        getattr(client, name).return_value = [fake_user]
    client.user_followers.return_value = {"1": fake_user}
    client.media_info.return_value = fake_media
    client.media_comments.return_value = [comment]
    client.media_pin.return_value = True
    client.user_stories.return_value = [story]
    client.direct_threads.return_value = client.direct_pending_inbox.return_value = [thread]
    client.direct_messages.return_value = [message]
    client.fbsearch_places.return_value = [place]
    client.search_hashtags.return_value = [NS(name="x", media_count=1)]
    client.search_music.return_value = [NS(title="S", display_artist="A")]
    client.get_timeline_feed.return_value = client.explore_page.return_value = {}
    client.get_reels_tray_feed.return_value = {"tray": [{"user": {"username": "bob"}}]}
    client.collections.return_value = [NS(id=1, name="c", media_count=1)]
    client.user_highlights.return_value = [NS(pk=1, title="h", media_count=1)]
    client.get_notes.return_value = [NS(id=1, text="hi", user=NS(pk=123))]
    client.fbsearch_reels_v2.return_value = {}
    client.fbsearch_topsearch_v2.return_value = {"users": []}
    return client


@pytest.mark.parametrize("mode", ["human", "json"])
@pytest.mark.parametrize("case", CASES)
def test_command_runs(case, mode, instagram, tmp_path):
    file = tmp_path / "a.png"
    file.write_bytes(b"x")
    words = [w.format(file=file, dir=tmp_path).replace("Q/A/B", "Q|A|B") for w in case.split()]
    with patch(f"igcli.commands.{words[0]}.get_client", return_value=instagram), \
         patch(f"igcli.commands.{words[0]}.persist_session"), patch("igcli.ops.geocode_place", return_value=(0, 0)):
        result = runner.invoke(app, (["--json"] if mode == "json" else []) + words)
    assert result.exit_code == 0, result.output
    if mode == "json":
        assert [json.loads(line) for line in result.stdout.splitlines()]


# ---- login ----


@pytest.fixture()
def login_client(client, monkeypatch):
    client.username, client.proxy = "alice", None
    client.get_settings.return_value = {"authorization_data": {}}
    client.user_info.return_value = NS(username="alice", full_name="Alice")
    monkeypatch.setattr("igcli.igclient.IgClient", lambda: client)
    return client


def test_login_with_password(login_client):
    result = runner.invoke(app, ["auth", "login", "-u", "alice", "-p", "pw"])
    assert result.exit_code == 0, result.output
    login_client.login.assert_called_once_with("alice", "pw")


def test_login_with_piped_sessionid(login_client):
    result = runner.invoke(app, ["auth", "login", "--sessionid", "-"], input="s" * 40 + "\n")
    assert result.exit_code == 0, result.output
    login_client.login_by_sessionid.assert_called_once_with("s" * 40)


def test_login_falls_back_to_the_web(login_client):
    login_client.login.side_effect = Exception("version out of date")
    with patch("igcli.weblogin.web_login", return_value="sid"):
        assert runner.invoke(app, ["auth", "login", "-u", "a", "-p", "b"]).exit_code == 0
    login_client.login_by_sessionid.assert_called_once_with("sid")


def test_login_failure_is_a_clean_error(login_client):
    with patch("igcli.weblogin.web_login", side_effect=WebLoginError("nope")):
        result = runner.invoke(app, ["--json", "auth", "login", "--web", "-u", "a", "-p", "b"])
    assert result.exit_code == 1
    assert json.loads(result.stderr)["code"] == "auth_required"
