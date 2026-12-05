# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

import json

import pytest

from freeocs.ui_state import UiStateError, UiStateStore


def test_defaults_when_missing(tmp_path) -> None:
    state = UiStateStore(tmp_path / "ui-state.json").load()
    assert state == {"navCollapsed": False, "headerHidden": False, "lastSite": ""}


def test_update_persists_and_merges(tmp_path) -> None:
    store = UiStateStore(tmp_path / "ui-state.json")

    store.update({"navCollapsed": True})
    store.update({"lastSite": "ucampus"})

    assert store.load() == {"navCollapsed": True, "headerHidden": False, "lastSite": "ucampus"}


def test_rejects_invalid_site(tmp_path) -> None:
    store = UiStateStore(tmp_path / "ui-state.json")
    with pytest.raises(UiStateError, match="站点标识无效"):
        store.update({"lastSite": "https://evil.example.com"})


def test_corrupted_file_falls_back_to_defaults(tmp_path) -> None:
    path = tmp_path / "ui-state.json"
    path.write_text("{not json", encoding="utf-8")

    assert UiStateStore(path).load()["navCollapsed"] is False


def test_unknown_fields_are_dropped(tmp_path) -> None:
    path = tmp_path / "ui-state.json"
    path.write_text(json.dumps({"navCollapsed": True, "evil": 1}), encoding="utf-8")

    assert UiStateStore(path).load() == {
        "navCollapsed": True,
        "headerHidden": False,
        "lastSite": "",
    }
