"""User/media reference resolution — incl. the canonical 'me'."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

from igcli.util import find_direct_thread, resolve_user_id


def make_cl():
    cl = MagicMock()
    cl.user_id = 777
    return cl


def test_me_resolves_to_self():
    cl = make_cl()
    assert resolve_user_id(cl, "me") == 777
    cl.user_id_from_username.assert_not_called()


def test_me_case_insensitive():
    cl = make_cl()
    assert resolve_user_id(cl, "ME") == 777
    assert resolve_user_id(cl, "Me") == 777


def test_empty_resolves_to_self():
    cl = make_cl()
    assert resolve_user_id(cl, "") == 777


def test_at_stripped():
    cl = make_cl()
    cl.user_id_from_username.return_value = 42
    assert resolve_user_id(cl, "@bob") == 42
    cl.user_id_from_username.assert_called_once_with("bob")


def test_numeric_passthrough():
    cl = make_cl()
    assert resolve_user_id(cl, "12345") == 12345
    cl.user_id_from_username.assert_not_called()


def test_profile_url():
    cl = make_cl()
    cl.user_id_from_username.return_value = 42
    assert resolve_user_id(cl, "https://instagram.com/nasa/") == 42
    cl.user_id_from_username.assert_called_once_with("nasa")


def test_find_direct_thread_matches_single_user():
    cl = make_cl()
    u1 = SimpleNamespace(pk=456)
    u2 = SimpleNamespace(pk=789)
    cl.direct_threads.return_value = [
        SimpleNamespace(id="10", users=[u1, u2]),  # group — skip
        SimpleNamespace(id="11", users=[u1]),      # 1:1 — match
    ]
    assert find_direct_thread(cl, 456) == 11


def test_find_direct_thread_none_when_absent():
    cl = make_cl()
    cl.direct_threads.return_value = []
    assert find_direct_thread(cl, 456) is None
