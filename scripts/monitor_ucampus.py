# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Summarize U校园 page-coverage events written by the page agent.

The page agent appends one JSON object per line to
``<data>/package-data/ucampus/coverage/YYYY-MM-DD.jsonl``.  This script turns
those raw events into a page-by-page report so skipped, unsupported and
unfinished pages are visible instead of only existing in the panel log.

Examples:

    python scripts/monitor_ucampus.py
    python scripts/monitor_ucampus.py --follow
    python scripts/monitor_ucampus.py --report coverage-report.md
    python scripts/monitor_ucampus.py --json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

STATUS_LABELS = {
    "answered": "已作答",
    "skipped": "已跳过",
    "unsupported": "未识别/停止",
    "error": "出错",
    "stopped": "中止",
    "incomplete": "进入后未完成",
    "observed": "仅观察到",
    "content": "内容页",
    "video": "视频页",
    "other": "其他",
}
ATTENTION_STATUSES = {"skipped", "unsupported", "error", "stopped", "incomplete"}
ANSWER_CLASSIFICATIONS = {"answerable", "question_unrecognized"}


def _console_utf8() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:
        pass


def candidate_coverage_dirs(explicit: str | None = None) -> list[Path]:
    if explicit:
        return [Path(explicit).expanduser().resolve()]
    roots = [Path.cwd() / "data" / "package-data" / "ucampus" / "coverage"]
    for env_name in ("LOCALAPPDATA", "APPDATA"):
        base = os.environ.get(env_name)
        if base:
            roots.append(Path(base) / "llmFWL" / "package-data" / "ucampus" / "coverage")
    return roots


def resolve_coverage_dir(explicit: str | None = None) -> Path:
    for root in candidate_coverage_dirs(explicit):
        if root.is_dir() and any(root.glob("*.jsonl")):
            return root
    for root in candidate_coverage_dirs(explicit):
        if root.is_dir():
            return root
    return candidate_coverage_dirs(explicit)[0]


def candidate_log_paths() -> list[Path]:
    paths = [Path.cwd() / "data" / "logs" / "llmFWL.log"]
    for env_name in ("LOCALAPPDATA", "APPDATA"):
        base = os.environ.get(env_name)
        if base:
            paths.append(Path(base) / "llmFWL" / "logs" / "llmFWL.log")
    return paths


def read_log_events(paths: Iterable[Path]) -> list[dict[str, Any]]:
    """Read FOC_COVERAGE fallback lines from the normal application log."""
    events: list[dict[str, Any]] = []
    for path in paths:
        if not path.is_file():
            continue
        try:
            with path.open("r", encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    marker = "FOC_COVERAGE "
                    index = line.find(marker)
                    if index < 0:
                        continue
                    try:
                        value = json.loads(line[index + len(marker):].strip())
                    except json.JSONDecodeError:
                        continue
                    if isinstance(value, dict):
                        events.append(value)
        except OSError:
            continue
    return events


def read_events(
    root: Path,
    log_paths: Iterable[Path] | None = None,
) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for path in sorted(root.glob("*.jsonl")):
        try:
            with path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        value = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(value, dict):
                        events.append(value)
        except OSError:
            continue
    if log_paths:
        events.extend(read_log_events(log_paths))
    # JSONL and the log fallback may both contain the same event.
    unique: dict[tuple[Any, ...], dict[str, Any]] = {}
    for event in events:
        key = (
            event.get("phase"),
            event.get("seq"),
            event.get("step_key") or event.get("url"),
            event.get("ts"),
        )
        unique[key] = event
    return list(unique.values())


def _event_key(event: dict[str, Any]) -> str:
    # U校园每个 Practice 都有独立 hash URL；用 URL 归并同一页的
    # observed/enter/leave，避免题干文本变化造成重复页面。
    url = str(event.get("url") or "")
    if url:
        return url
    return str(
        event.get("step_key")
        or f"seq-{event.get('seq', '?')}"
    )


def _merge_page(page: dict[str, Any], event: dict[str, Any]) -> None:
    for field in ("url", "title", "task", "practice", "question", "question_type",
                  "classification", "reason", "status"):
        value = event.get(field)
        if value not in (None, ""):
            page[field] = value
    if event.get("phase") == "observed" and not event.get("reason"):
        page["reason"] = ""
    for field in ("audio_count", "has_video", "has_submit", "has_quiz_shell",
                  "completed", "visit", "total_items", "answered_items"):
        if field in event and event[field] is not None:
            page[field] = event[field]
    page["last_at"] = event.get("ts") or page.get("last_at")


def _derive_status(page: dict[str, Any]) -> str:
    leave = page.get("leave")
    if leave:
        status = str(leave.get("status") or "")
        if status:
            return status
        result = str(leave.get("result_type") or "")
        if result == "question":
            return "answered"
        if result == "unsupported":
            return "unsupported"
        if result == "video":
            return "video"
        if result == "error":
            return "error"
        if result == "content":
            if page.get("classification") in ANSWER_CLASSIFICATIONS:
                return "skipped"
            return "content"
        return "stopped"
    if page.get("enter"):
        return "incomplete"
    return "observed"


def summarize(events: Iterable[dict[str, Any]]) -> dict[str, Any]:
    pages: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    phases: Counter[str] = Counter()
    for event in events:
        key = _event_key(event)
        phase = str(event.get("phase") or "observed")
        phases[phase] += 1
        page = pages.get(key)
        if page is None:
            page = {
                "key": key,
                "first_at": event.get("ts") or "",
                "last_at": event.get("ts") or "",
                "enter": None,
                "leave": None,
                "observed": None,
                "classification": "",
                "question_type": "",
                "question": "",
                "task": "",
                "practice": "",
                "url": "",
                "title": "",
                "reason": "",
                "status": "",
            }
            pages[key] = page
            order.append(key)
        _merge_page(page, event)
        if phase == "enter":
            page["enter"] = event
        elif phase == "leave":
            page["leave"] = event
        else:
            page["observed"] = event

    rows: list[dict[str, Any]] = []
    for key in order:
        page = pages[key]
        status = _derive_status(page)
        page["status"] = status
        page["needs_attention"] = (
            status in ATTENTION_STATUSES
            or (status == "observed" and page.get("classification") in ANSWER_CLASSIFICATIONS)
        )
        page["answered"] = status == "answered"
        rows.append(page)

    counts = Counter(row["status"] for row in rows)
    attention = [row for row in rows if row["needs_attention"]]
    return {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "pages": rows,
        "counts": dict(counts),
        "phases": dict(phases),
        "total": len(rows),
        "attention": attention,
    }


def print_summary(summary: dict[str, Any], root: Path) -> None:
    print(f"监控目录：{root}")
    print(
        "页面：{total}  已答：{answered}  跳过：{skipped}  "
        "未识别：{unsupported}  出错/中止：{failed}  未完成：{incomplete}".format(
            total=summary["total"],
            answered=summary["counts"].get("answered", 0),
            skipped=summary["counts"].get("skipped", 0),
            unsupported=summary["counts"].get("unsupported", 0),
            failed=summary["counts"].get("error", 0) + summary["counts"].get("stopped", 0),
            incomplete=summary["counts"].get("incomplete", 0),
        )
    )
    if not summary["attention"]:
        print("没有发现跳过/未完成页面。")
        return
    print("\n需要关注的页面：")
    for row in summary["attention"]:
        label = row.get("task") or row.get("practice") or row.get("title") or "(无标题)"
        print(f"\n[{STATUS_LABELS.get(row['status'], row['status'])}] {label}")
        if row.get("question"):
            print(f"  题目：{str(row['question'])[:220].replace(chr(10), ' ')}")
        print(f"  题型：{row.get('question_type') or '-'}  分类：{row.get('classification') or '-'}")
        if row.get("total_items"):
            print(f"  完成：{row.get('answered_items', 0)}/{row.get('total_items')}")
        if row.get("url"):
            print(f"  页面：{row['url']}")
        if row.get("reason"):
            print(f"  原因：{str(row['reason'])[:300].replace(chr(10), ' ')}")


def write_report(summary: dict[str, Any], path: Path) -> None:
    lines = [
        "# U校园页面监控报告",
        "",
        f"- 生成时间：{summary['generated_at']}",
        f"- 页面总数：{summary['total']}",
        f"- 已作答：{summary['counts'].get('answered', 0)}",
        f"- 跳过：{summary['counts'].get('skipped', 0)}",
        f"- 未识别/停止：{summary['counts'].get('unsupported', 0)}",
        f"- 出错/中止：{summary['counts'].get('error', 0) + summary['counts'].get('stopped', 0)}",
        f"- 进入后未完成：{summary['counts'].get('incomplete', 0)}",
        "",
        "| 状态 | 完成 | 任务/页面 | 题型 | 题目 | 原因 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for row in summary["pages"]:
        status = STATUS_LABELS.get(row["status"], row["status"])
        label = row.get("task") or row.get("practice") or row.get("title") or "(无标题)"
        done = (
            f"{row.get('answered_items', 0)}/{row.get('total_items')}"
            if row.get("total_items") else "-"
        )
        question = str(row.get("question") or "").replace("|", "\\|").replace("\n", " ")[:160]
        reason = str(row.get("reason") or "").replace("|", "\\|").replace("\n", " ")[:160]
        lines.append(f"| {status} | {done} | {label} | {row.get('question_type') or '-'} | {question} | {reason} |")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def follow(root: Path, interval: float, log_paths: Iterable[Path]) -> None:
    seen_signature: tuple[tuple[str, int], ...] = ()
    while True:
        signature = tuple(
            (path.name, path.stat().st_size)
            for path in sorted(root.glob("*.jsonl"))
            if path.is_file()
        ) + tuple(
            (f"log:{path}", path.stat().st_size)
            for path in log_paths
            if path.is_file()
        )
        if signature != seen_signature:
            summary = summarize(read_events(root, log_paths))
            print("\033[2J\033[H", end="")
            print_summary(summary, root)
            seen_signature = signature
        time.sleep(max(0.5, interval))


def main(argv: list[str] | None = None) -> int:
    _console_utf8()
    parser = argparse.ArgumentParser(description="监控 U校园 页面跳过与未完成情况")
    parser.add_argument("--data-dir", help="覆盖默认的 coverage 目录")
    parser.add_argument("--json", action="store_true", help="输出 JSON 汇总")
    parser.add_argument("--report", help="把 Markdown 报告写到指定文件")
    parser.add_argument("--follow", action="store_true", help="持续监控并刷新汇总")
    parser.add_argument("--interval", type=float, default=2.0, help="follow 刷新间隔（秒）")
    parser.add_argument("--no-log", action="store_true", help="不读取 llmFWL.log 的 FOC_COVERAGE 回退记录")
    args = parser.parse_args(argv)

    root = resolve_coverage_dir(args.data_dir)
    log_paths = [] if args.no_log else candidate_log_paths()
    has_logs = any(path.is_file() for path in log_paths)
    if not root.is_dir() and not has_logs:
        print(f"监控目录不存在：{root}", file=sys.stderr)
        print("请先启动 U校园 自动学习，页面 Agent 会写入 coverage/*.jsonl。", file=sys.stderr)
        return 2
    if not root.is_dir():
        print(f"coverage 目录尚未创建，改用日志回退：{root}", file=sys.stderr)

    if args.follow:
        try:
            follow(root, args.interval, log_paths)
        except KeyboardInterrupt:
            return 0
        return 0

    summary = summarize(read_events(root, log_paths))
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print_summary(summary, root)
    if args.report:
        write_report(summary, Path(args.report).expanduser().resolve())
        print(f"\n报告已写入：{Path(args.report).expanduser().resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
