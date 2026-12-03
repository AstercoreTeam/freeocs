# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""External U校园 page monitor using the running llmFWL browser bridge.

Unlike the in-page coverage writer, this script needs no module reload: it
polls the existing ``/call`` bridge, records every page transition and writes
the same ``coverage/*.jsonl`` format consumed by ``monitor_ucampus.py``.

Examples:

    python scripts/monitor_ucampus_live.py
    python scripts/monitor_ucampus_live.py --interval 1.5
    python scripts/monitor_ucampus_live.py --once
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

BRIDGE = "http://127.0.0.1:8765"
TYPE_SELECTORS = (
    ("dubbing", ".button-record"),
    ("dropdown", ".scoop-select-wrapper"),
    ("choice", ".question-common-abs-choice"),
    ("scoop", ".question-common-abs-scoop"),
    ("oral", ".oral-study-sentence"),
    ("essay", "textarea"),
    ("blank", "input.question-inputbox-input"),
)
SHELL_SELECTORS = (
    ".question-common-abs-reply",
    ".question-common-abs-choice",
    ".question-common-abs-scoop",
    ".fe-scoop",
    ".scoop-select-wrapper",
)


def _console_utf8() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:
        pass


def bridge_call(method: str, *args: Any, timeout: float = 10.0) -> Any:
    payload = json.dumps({"method": method, "args": list(args)}).encode("utf-8")
    request = urllib.request.Request(
        f"{BRIDGE}/call",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = json.loads(response.read().decode("utf-8"))
    return data.get("result")


def query_count(selector: str) -> int:
    try:
        value = bridge_call("queryAll", selector)
        return len(value) if isinstance(value, list) else 0
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return 0


def query_text(selector: str) -> str:
    try:
        value = bridge_call("getText", selector)
        return str(value or "").strip()
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return ""


def infer_status(log_text: str, panel_status: str) -> str:
    text = f"{log_text}\n{panel_status}"
    if re.search(r"未识别题型|无法继续|无法识别|失败|异常", text):
        return "error"
    if re.search(r"已跳过|跳过当前题目|无题目|未识别|无法处理|已停止自动学习|已手动停止|停止", text):
        return "skipped"
    if re.search(r"已完成|已填入|已回填|已点击|答题完成|录制完成|保存成功", text):
        return "answered"
    return "incomplete"


def classify(counts: dict[str, int], shell: int) -> tuple[str, str]:
    for name, _selector in TYPE_SELECTORS:
        if counts.get(name):
            return name, "answerable"
    if shell:
        return "unsupported", "question_unrecognized"
    return "unsupported", "content"


def capture() -> dict[str, Any]:
    info = bridge_call("getPageInfo") or {}
    counts = {name: query_count(selector) for name, selector in TYPE_SELECTORS}
    shell = sum(query_count(selector) for selector in SHELL_SELECTORS)
    question_type, classification = classify(counts, shell)
    first_question = query_text(".question-common-abs-reply") or query_text(".item")
    panel_status = query_text("#freeocs-ucampus-panel .foc-status")
    logs = bridge_call("queryAll", "#freeocs-ucampus-panel .foc-log-message") or []
    log_text = " | ".join(
        str(item.get("text", "")).strip() for item in logs[-6:] if isinstance(item, dict)
    )
    url = str(info.get("url", "") or "")
    title = str(info.get("title", "") or "")
    question = " ".join(first_question.split())[:1200]
    total_items = max(counts.values()) if counts else 0
    answered_items = 0
    if question_type == "dubbing":
        answered_items = query_count(".sentence-result-score-detail")
    elif question_type == "dropdown":
        answered_items = query_count(".scoop-select-wrapper .user-answer:not(.empty)")
    if total_items and answered_items:
        answered_items = min(answered_items, total_items)
    key = hashlib.sha1(
        f"{url}|{question_type}|{question[:1200]}|{counts}".encode("utf-8", "replace")
    ).hexdigest()
    return {
        "key": key,
        "url": url,
        "title": title,
        "question": question,
        "question_type": question_type,
        "classification": classification,
        "counts": counts,
        "total_items": total_items,
        "answered_items": answered_items,
        "shell": shell,
        "panel_status": panel_status,
        "log_text": log_text,
        "audio_count": query_count("audio"),
        "has_video": bool(query_count("video")),
        "has_submit": bool(query_count(".submit-btn, [class*='submit-btn']")),
        "has_quiz_shell": bool(shell),
        "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


def _coverage_dir(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    return Path.cwd() / "data" / "package-data" / "ucampus" / "coverage"


def _append(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")


def _enter(snapshot: dict[str, Any], seq: int, visit: int) -> dict[str, Any]:
    return {
        "phase": "enter",
        "seq": seq,
        "visit": visit,
        "step_key": snapshot["key"],
        "url": snapshot["url"],
        "title": snapshot["title"],
        "question": snapshot["question"],
        "question_type": snapshot["question_type"],
        "classification": snapshot["classification"],
        "total_items": snapshot["total_items"],
        "answered_items": snapshot["answered_items"],
        "audio_count": snapshot["audio_count"],
        "has_video": snapshot["has_video"],
        "has_submit": snapshot["has_submit"],
        "has_quiz_shell": snapshot["has_quiz_shell"],
        "status": "observed",
        "reason": snapshot["panel_status"] or snapshot["log_text"][-500:],
        "ts": snapshot["ts"],
    }


def _leave(snapshot: dict[str, Any], seq: int, visit: int, started: float) -> dict[str, Any]:
    status = infer_status(snapshot["log_text"], snapshot["panel_status"])
    total = int(snapshot.get("total_items") or 0)
    done = int(snapshot.get("answered_items") or 0)
    if status in {"skipped", "error"} and total and 0 < done < total:
        status = "incomplete"
    elif total and done >= total:
        status = "answered"
    return {
        "phase": "leave",
        "seq": seq,
        "visit": visit,
        "step_key": snapshot["key"],
        "url": snapshot["url"],
        "title": snapshot["title"],
        "question": snapshot["question"],
        "question_type": snapshot["question_type"],
        "classification": snapshot["classification"],
        "total_items": total,
        "answered_items": done,
        "answered": status == "answered",
        "status": status,
        "result_type": "question" if status == "answered" else status,
        "duration_ms": int((time.time() - started) * 1000),
        "reason": (snapshot["panel_status"] or snapshot["log_text"])[-1000:],
        "audio_count": snapshot["audio_count"],
        "has_video": snapshot["has_video"],
        "has_submit": snapshot["has_submit"],
        "has_quiz_shell": snapshot["has_quiz_shell"],
        "ts": snapshot["ts"],
    }


def run(
    coverage_dir: Path,
    interval: float,
    once: bool,
    iterations: int = 0,
) -> int:
    path = coverage_dir / f"live-{datetime.now():%Y-%m-%d}.jsonl"
    current: dict[str, Any] | None = None
    started = 0.0
    seq = 0
    visits: dict[str, int] = {}
    seen = 0
    try:
        while True:
            try:
                snapshot = capture()
            except Exception as exc:  # noqa: BLE001 - monitor must survive page reloads
                print(f"[wait] 桥接暂不可用：{exc}")
                time.sleep(max(1.0, interval))
                continue
            if current is None or snapshot["key"] != current["key"]:
                if current is not None:
                    _append(path, _leave(current, seq, visits.get(current["key"], 1), started))
                    print(
                        f"[leave] {current['question_type']} "
                        f"{infer_status(current['log_text'], current['panel_status'])} "
                        f"{current['question'][:80]}"
                    )
                seq += 1
                visits[snapshot["key"]] = visits.get(snapshot["key"], 0) + 1
                current = snapshot
                started = time.time()
                _append(path, _enter(snapshot, seq, visits[snapshot["key"]]))
                print(
                    f"[enter] {snapshot['question_type']} "
                    f"{snapshot['classification']} {snapshot['question'][:80]}"
                )
            else:
                current = snapshot
            seen += 1
            if once or (iterations and seen >= iterations):
                break
            time.sleep(max(0.5, interval))
    except KeyboardInterrupt:
        pass
    finally:
        if current is not None:
            _append(path, _leave(current, seq, visits.get(current["key"], 1), started))
            print(
                f"[leave] {current['question_type']} "
                f"{infer_status(current['log_text'], current['panel_status'])} "
                f"{current['question'][:80]}"
            )
    print(f"监控记录：{path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    _console_utf8()
    parser = argparse.ArgumentParser(description="通过运行中的 llmFWL 桥监控 U校园 页面")
    parser.add_argument("--data-dir", help="coverage 输出目录")
    parser.add_argument("--interval", type=float, default=1.5, help="轮询间隔（秒）")
    parser.add_argument("--once", action="store_true", help="只采样一次后退出")
    parser.add_argument("--iterations", type=int, default=0, help="采样指定次数后退出（测试用）")
    args = parser.parse_args(argv)
    return run(
        _coverage_dir(args.data_dir),
        args.interval,
        args.once,
        args.iterations,
    )


if __name__ == "__main__":
    raise SystemExit(main())
