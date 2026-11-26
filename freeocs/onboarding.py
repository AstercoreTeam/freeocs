# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""First-run initialization marker.

The desktop UI shows a short setup wizard on the first launch.  This module
only stores whether that wizard has been completed (or intentionally skipped),
so it is not shown again on later starts.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

ONBOARDING_VERSION = 1


class OnboardingStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    @property
    def completed(self) -> bool:
        return self.load().get("completed") is True

    def begin(self) -> dict[str, Any]:
        """Create an incomplete marker so the wizard survives restarts."""
        data: dict[str, Any] = {
            "version": ONBOARDING_VERSION,
            "completed": False,
            "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "platform": sys.platform,
            "choices": {},
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        temporary.replace(self.path)
        return data

    def complete(self, choices: dict[str, Any] | None = None) -> dict[str, Any]:
        values = choices if isinstance(choices, dict) else {}
        data: dict[str, Any] = {
            "version": ONBOARDING_VERSION,
            "completed": True,
            "completed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "platform": sys.platform,
            "choices": {
                "chromium": bool(values.get("chromium")),
                "asr": bool(values.get("asr")),
                "tts": bool(values.get("tts")),
                "llm": str(values.get("llm") or ""),
                "skipped": bool(values.get("skipped")),
            },
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        temporary.replace(self.path)
        return data

    def reset(self) -> None:
        self.begin()
