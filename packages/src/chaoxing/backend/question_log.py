# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Structured question log for the 学习通 module.

One JSON object per line (JSONL), grouped by day:

    <data>/package-data/chaoxing/question-log/2026-12-05.jsonl

Each record is written when OCR reads a question and when the model answers it,
so a failed run can be replayed later without digging through the event stream
(which lives in memory and disappears on restart).  Logging is off by default;
the module only calls :meth:`QuestionLog.append` when the user enabled it.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

# A single question record is small; anything larger is a bug or a huge OCR dump.
MAX_RECORD_BYTES = 64 * 1024


class QuestionLog:
    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)
        self._lock = threading.Lock()
        self.last_path = ""

    def _path_for(self, stamp: datetime) -> Path:
        return self.folder / f"{stamp:%Y-%m-%d}.jsonl"

    def append(self, record: dict[str, Any]) -> str:
        """Append one record; returns the file path ("" when it was dropped)."""
        if not isinstance(record, dict) or not record:
            return ""
        payload = dict(record)
        payload.setdefault("ts", datetime.now().astimezone().isoformat(timespec="seconds"))
        try:
            line = json.dumps(payload, ensure_ascii=False)
        except (TypeError, ValueError):
            return ""
        if len(line.encode("utf-8")) > MAX_RECORD_BYTES:
            return ""
        stamp = datetime.now()
        target = self._path_for(stamp)
        with self._lock:
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
            except OSError:
                return ""
            self.last_path = str(target)
        return self.last_path

    def tail(self, limit: int = 20) -> list[dict[str, Any]]:
        """Return the newest records (used by diagnostics and tests)."""
        if not self.folder.is_dir():
            return []
        files = sorted(self.folder.glob("*.jsonl"), key=lambda item: item.stat().st_mtime)
        if not files:
            return []
        try:
            lines = files[-1].read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        records: list[dict[str, Any]] = []
        for line in lines[-max(1, int(limit)) :]:
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(item, dict):
                records.append(item)
        return records

    @staticmethod
    def now() -> float:
        return time.time()
