# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

import json

import pytest

from freeocs.agent_state import AgentStateError, AgentStateStore


def _store(tmp_path):
    return AgentStateStore(tmp_path / "agent-state.json", label="测试")


def test_roundtrip_and_defaults(tmp_path) -> None:
    store = _store(tmp_path)
    assert store.load() == {}

    store.save({"panelPosition": {"left": 12, "top": 34}, "runState": {"completed": 3}})

    loaded = _store(tmp_path).load()
    assert loaded == {"panelPosition": {"left": 12, "top": 34}, "runState": {"completed": 3}}


def test_merge_deletes_with_none(tmp_path) -> None:
    store = _store(tmp_path)
    store.save({"a": 1, "b": 2})

    merged = store.merge({"a": None, "c": 3})

    assert merged == {"b": 2, "c": 3}
    assert store.load() == {"b": 2, "c": 3}


def test_corrupted_file_is_reported_not_overwritten(tmp_path) -> None:
    path = tmp_path / "agent-state.json"
    path.write_text("{", encoding="utf-8")

    with pytest.raises(AgentStateError, match="页面状态"):
        _store(tmp_path).load()

    assert path.read_text(encoding="utf-8") == "{"


def test_unknown_format_is_rejected(tmp_path) -> None:
    path = tmp_path / "agent-state.json"
    path.write_text(json.dumps({"format": "other", "version": 1, "data": {}}), encoding="utf-8")

    with pytest.raises(AgentStateError, match="格式未知"):
        _store(tmp_path).load()


def test_rejects_too_many_keys(tmp_path) -> None:
    store = _store(tmp_path)
    with pytest.raises(AgentStateError, match="字段过多"):
        store.save({f"k{index}": 1 for index in range(101)})


def test_save_is_atomic_on_failure(tmp_path, monkeypatch) -> None:
    store = _store(tmp_path)
    store.save({"a": 1})

    def boom(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("os.replace", boom)
    with pytest.raises(AgentStateError, match="写入"):
        store.save({"a": 2})

    assert store.load() == {"a": 1}
