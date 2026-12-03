# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

import importlib.util
import json
import time
from pathlib import Path

from .helpers import ROOT

SCRIPT = ROOT / "scripts" / "monitor_ucampus.py"
SPEC = importlib.util.spec_from_file_location("monitor_ucampus", SCRIPT)
assert SPEC and SPEC.loader
monitor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(monitor)

LIVE_SCRIPT = ROOT / "scripts" / "monitor_ucampus_live.py"
LIVE_SPEC = importlib.util.spec_from_file_location("monitor_ucampus_live", LIVE_SCRIPT)
assert LIVE_SPEC and LIVE_SPEC.loader
live_monitor = importlib.util.module_from_spec(LIVE_SPEC)
LIVE_SPEC.loader.exec_module(live_monitor)


def _event(key: str, phase: str, **values):
    return {"step_key": key, "phase": phase, "ts": "2026-11-30T20:00:00+08:00", **values}


def test_summarize_marks_skipped_and_incomplete() -> None:
    events = [
        _event("a", "enter", classification="answerable", question_type="dropdown"),
        _event("a", "leave", classification="answerable", question_type="dropdown", status="answered"),
        _event("b", "enter", classification="answerable", question_type="choice"),
        _event("c", "leave", classification="answerable", question_type="dropdown", status="skipped"),
        _event("d", "leave", classification="content", question_type="unsupported", status="content"),
        _event("e", "observed", classification="answerable", question_type="dubbing"),
    ]
    summary = monitor.summarize(events)
    assert summary["total"] == 5
    assert summary["counts"]["answered"] == 1
    assert summary["counts"]["skipped"] == 1
    assert summary["counts"]["incomplete"] == 1
    assert summary["counts"]["content"] == 1
    assert summary["counts"]["observed"] == 1
    attention = {row["key"] for row in summary["attention"]}
    assert attention == {"b", "c", "e"}


def test_monitor_main_reads_jsonl_and_writes_report(tmp_path: Path, capsys) -> None:
    folder = tmp_path / "coverage"
    folder.mkdir()
    (folder / "2026-11-30.jsonl").write_text(
        "\n".join(
            [
                json.dumps(_event("a", "leave", status="answered", question="Q1")),
                json.dumps(_event("b", "leave", status="skipped", question="Q2")),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    report = tmp_path / "report.md"
    code = monitor.main(["--data-dir", str(folder), "--report", str(report), "--no-log"])
    assert code == 0
    output = capsys.readouterr().out
    assert "已答：1" in output
    assert "跳过：1" in output
    assert "Q2" in report.read_text(encoding="utf-8")


def test_live_monitor_infers_page_outcome() -> None:
    assert live_monitor.infer_status("第 2 句录制完成", "") == "answered"
    assert live_monitor.infer_status("已跳过当前题目", "") == "skipped"
    assert live_monitor.infer_status("未识别题型，无法继续", "") == "error"
    assert live_monitor.infer_status("", "自动学习结束") == "incomplete"
    question_type, classification = live_monitor.classify({"dubbing": 10}, 10)
    assert question_type == "dubbing"
    assert classification == "answerable"
    question_type, classification = live_monitor.classify({}, 1)
    assert question_type == "unsupported"
    assert classification == "question_unrecognized"
    snapshot = {
        "key": "k",
        "url": "u",
        "title": "t",
        "question": "q",
        "question_type": "dubbing",
        "classification": "answerable",
        "total_items": 10,
        "answered_items": 6,
        "audio_count": 10,
        "has_video": False,
        "has_submit": False,
        "has_quiz_shell": True,
        "panel_status": "",
        "log_text": "已手动停止自动学习",
        "ts": "2026-11-30T20:00:00+08:00",
    }
    leave = live_monitor._leave(snapshot, 1, 1, time.time())
    assert leave["status"] == "incomplete"
    assert leave["answered_items"] == 6
