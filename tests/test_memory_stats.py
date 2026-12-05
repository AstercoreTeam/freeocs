# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

from freeocs import memory_stats


def test_collect_memory_stats_reports_python_process() -> None:
    stats = memory_stats.collect_memory_stats()
    assert stats["python_bytes"] > 0
    assert stats["chromium_bytes"] >= 0
    assert stats["models_bytes"] >= 0
    assert stats["total_bytes"] == (
        stats["python_bytes"] + stats["chromium_bytes"] + stats["models_bytes"]
    )


def test_memory_monitor_caches_until_forced(monkeypatch) -> None:
    calls = 0

    def fake_collect():
        nonlocal calls
        calls += 1
        return {
            "python_bytes": 100 * calls,
            "chromium_bytes": 50,
            "chromium_processes": 1,
            "models_bytes": 25,
            "model_names": ["qwen2.5vl:7b"],
            "total_bytes": 100 * calls + 75,
        }

    monkeypatch.setattr(memory_stats, "collect_memory_stats", fake_collect)
    monitor = memory_stats.MemoryMonitor(ttl_seconds=60.0)

    first = monitor.snapshot()
    second = monitor.snapshot()
    third = monitor.snapshot(force=True)

    assert calls == 2
    assert first["python_bytes"] == 100
    assert second["python_bytes"] == 100
    assert third["python_bytes"] == 200
