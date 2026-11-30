"""State store: profile isolation, corrupt-file tolerance, round trips."""

from __future__ import annotations

import json
import os
import stat

import pytest

from igcli.state import StateCorruptError, load_json, load_state, save_json, save_state, state_path


def test_profile_isolation(monkeypatch, tmp_path):
    monkeypatch.setenv("IGCLI_PROFILE", "work")
    p_work = state_path("dm_sent")
    monkeypatch.delenv("IGCLI_PROFILE")
    p_default = state_path("dm_sent")
    assert p_work.name == "dm_sent_work.json"
    assert p_default.name == "dm_sent.json"
    assert p_work != p_default


def test_corrupt_file_raises_loudly(tmp_path):
    f = tmp_path / "bad.json"
    f.write_text("{not json")
    with pytest.raises(StateCorruptError):
        load_json(f, {})


def test_missing_file_yields_default(tmp_path):
    assert load_json(tmp_path / "nope.json", {"a": 1}) == {"a": 1}


def test_round_trip_and_permissions(tmp_path):
    f = tmp_path / "state.json"
    save_json(f, {"x": [1, 2]})
    assert load_json(f) == {"x": [1, 2]}
    if os.name == "posix":
        mode = stat.S_IMODE(f.stat().st_mode)
        assert mode == 0o600


def test_state_round_trip_by_name(tmp_path, monkeypatch):
    monkeypatch.setattr("igcli.client.CONFIG_DIR", tmp_path)
    monkeypatch.delenv("IGCLI_PROFILE", raising=False)
    save_state("post_queue", [{"type": "photo"}])
    assert load_state("post_queue") == [{"type": "photo"}]
    assert json.loads((tmp_path / "post_queue.json").read_text()) == [{"type": "photo"}]
