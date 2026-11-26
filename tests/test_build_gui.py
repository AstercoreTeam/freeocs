# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

import pytest

pytest.importorskip("tkinter")

from scripts import build_gui  # noqa: E402


def test_build_command_uses_selected_assets() -> None:
    command = build_gui.build_command(
        chromium=True,
        model_ids=["faster-whisper-base", "kanade"],
        adb=True,
        output_dir=r"E:\release",
        make_zip=False,
    )

    assert "--no-chromium" not in command
    assert "--no-platform-tools" not in command
    assert command.count("--model-id") == 2
    assert command[command.index("--model-id") + 1] == "faster-whisper-base"
    assert command[-3:] == ["--output-dir", r"E:\release", "--no-zip"]


def test_build_command_can_skip_optional_assets() -> None:
    command = build_gui.build_command(
        chromium=False,
        model_ids=[],
        adb=False,
        output_dir="",
        make_zip=True,
    )

    assert "--no-chromium" in command
    assert "--no-models" in command
    assert "--no-platform-tools" in command
    assert "--no-zip" not in command
    assert "--output-dir" not in command
