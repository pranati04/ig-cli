"""Shared fixtures — everything runs offline against mocked clients."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import igcli.output as _output


@pytest.fixture(autouse=True)
def _reset_output_mode():
    """Prevent --json / --full module globals from leaking between tests."""
    _output.set_json_mode(False, False)
    yield
    _output.set_json_mode(False, False)


@pytest.fixture()
def fake_user():
    return SimpleNamespace(
        pk=123, username="alice", full_name="Alice A", follower_count=10,
        following_count=5, media_count=2, is_private=False, is_verified=False,
        biography="hi", external_url=None,
    )


@pytest.fixture()
def fake_media(fake_user):
    return SimpleNamespace(
        pk=999, id="999_123", code="ABC", media_type=1, product_type="feed",
        user=fake_user, caption_text="cap", like_count=1, comment_count=0,
        view_count=None, taken_at="2026-01-01", resources=[],
        video_url=None, thumbnail_url="https://x/t.jpg",
    )


@pytest.fixture()
def client():
    """A MagicMock instagrapi client with the common attributes preset."""
    cl = MagicMock()
    cl.user_id = 123
    return cl


@pytest.fixture()
def dm_thread(fake_user):
    """A thread with one inbound message from bob (pk 456)."""
    sender = SimpleNamespace(pk=456, username="bob", full_name="Bob B")
    msg = SimpleNamespace(
        id="m1", user_id=456, text="what's the price?",
        item_type="text", timestamp="2026-01-01",
    )
    return SimpleNamespace(
        id="111", thread_title="", users=[sender], messages=[msg], unread=True,
    ), msg, sender
