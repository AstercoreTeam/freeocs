# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

import io
from pathlib import Path

from scripts import build_tui


def _models() -> list[dict[str, object]]:
    return [
        {
            "id": "faster-whisper-base",
            "name": "faster-whisper base",
            "complete": True,
            "size_bytes": 10,
        },
        {
            "id": "kanade",
            "name": "Kanade",
            "complete": True,
            "size_bytes": 20,
        },
        {
            "id": "broken",
            "name": "Broken",
            "complete": False,
            "size_bytes": 1,
        },
    ]


def _row(state: build_tui.MenuState, key: str) -> build_tui.Row:
    return next(row for row in state.rows() if row.key == key)


def test_all_option_selects_and_clears_everything(tmp_path: Path) -> None:
    state = build_tui.MenuState(
        chromium_available=True,
        models=_models(),
        output_dir=tmp_path,
    )

    assert state.all_selected is False
    assert state.selected_model_ids == ["faster-whisper-base", "kanade"]

    state.set_row(_row(state, "all"), False)
    assert state.all_selected is False
    assert state.chromium is False
    assert state.models_enabled is False
    assert state.make_zip is False

    state.set_row(_row(state, "all"), True)
    assert state.all_selected is True
    assert state.selected_model_ids == ["faster-whisper-base", "kanade"]


def test_model_master_switch_and_validation() -> None:
    state = build_tui.MenuState(
        chromium_available=False,
        models=_models(),
    )

    state.set_row(_row(state, "models"), False)
    assert state.models_enabled is False
    assert state.selected_model_ids == []
    assert state.validate() is True

    state.set_row(_row(state, "models"), True)
    for item in _models():
        if item["complete"]:
            state.model_selected[str(item["id"])] = False
    assert state.validate() is False

    state.model_selected["kanade"] = True
    assert state.validate() is True
    assert state.selected_model_ids == ["kanade"]


def test_navigation_skips_disabled_rows() -> None:
    state = build_tui.MenuState(
        chromium_available=False,
        models=[],
    )

    state.cursor = state._first_enabled()
    assert state.current_row().key == "preset"
    state.move(1)
    assert state.current_row().key == "all"


def test_release_command_onefile_skips_browser_and_zip() -> None:
    from scripts import build_release

    command = build_release.release_command(
        chromium=True,
        model_ids=["faster-whisper-base"],
        onefile=True,
    )

    assert "--onefile" in command
    assert "--no-chromium" in command
    assert "--no-zip" in command
    assert "--model-id" in command
    assert "--no-models" not in command


def test_render_includes_all_option_and_model_rows() -> None:
    state = build_tui.MenuState(
        chromium_available=True,
        models=_models(),
    )

    text = "\n".join(build_tui.render_lines(state))

    assert "全部打包" in text
    assert "faster-whisper base" in text
    assert "Broken" in text
    assert "不完整" in text


class _FakeTTY(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_enter_on_start_confirms_selection(monkeypatch) -> None:
    class FakeReader:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return None

        def read(self):
            return "enter"

    monkeypatch.setattr(build_tui, "KeyReader", FakeReader)
    monkeypatch.setattr(build_tui, "draw", lambda _state: None)
    monkeypatch.setattr(build_tui, "_enable_ansi", lambda: None)
    monkeypatch.setattr(build_tui.sys, "stdin", _FakeTTY())
    monkeypatch.setattr(build_tui.sys, "stdout", _FakeTTY())

    state = build_tui.MenuState(
        chromium_available=True,
        models=_models(),
    )
    state.cursor = next(
        index for index, row in enumerate(state.rows()) if row.key == "start"
    )

    assert build_tui._interactive(state) is True


def test_quit_returns_without_building(monkeypatch) -> None:
    class FakeReader:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return None

        def read(self):
            return "quit"

    monkeypatch.setattr(build_tui, "KeyReader", FakeReader)
    monkeypatch.setattr(build_tui, "draw", lambda _state: None)
    monkeypatch.setattr(build_tui, "_enable_ansi", lambda: None)
    monkeypatch.setattr(build_tui.sys, "stdin", _FakeTTY())
    monkeypatch.setattr(build_tui.sys, "stdout", _FakeTTY())

    state = build_tui.MenuState(
        chromium_available=True,
        models=_models(),
    )

    assert build_tui._interactive(state) is False


def test_full_preset_enables_everything() -> None:
    state = build_tui.MenuState(chromium_available=True, models=_models())

    state.set_preset("full")

    assert state.preset == "full"
    assert state.chromium is True
    assert state.models_enabled is True
    assert state.make_zip is True
    assert state.installer is True
    assert state.ota is True
    assert state.only_ota is False
    assert state.all_selected is True


def test_ota_preset_disables_app_components() -> None:
    state = build_tui.MenuState(chromium_available=True, models=_models())

    state.set_preset("ota")
    rows = {row.key: row for row in state.rows()}

    assert state.only_ota is True
    assert state.only_packages is False
    assert state.models_enabled is False
    assert state.make_zip is False
    assert state.installer is False
    assert state.ota is True
    assert rows["all"].enabled is False
    assert rows["chromium"].enabled is False
    assert rows["installer"].enabled is False
    assert state.validate() is True


def test_custom_preset_restores_manual_toggles() -> None:
    state = build_tui.MenuState(chromium_available=True, models=_models())
    state.set_row(_row(state, "zip"), False)
    assert state.preset == "custom"

    state.set_preset("full")
    assert state.make_zip is True

    state.set_preset("custom")
    assert state.make_zip is False
    assert state.models_enabled is True
    assert state.installer is True
    assert state.ota is True


def test_toggle_after_preset_switches_to_custom() -> None:
    state = build_tui.MenuState(chromium_available=True, models=_models())

    state.set_preset("full")
    state.set_row(_row(state, "chromium"), False)

    assert state.preset == "custom"
    assert state.chromium is False
    assert state.installer is True
    assert state.ota is True


def test_preset_cycles_in_both_directions() -> None:
    state = build_tui.MenuState(chromium_available=True, models=[])

    state.set_preset("custom")
    state.cycle_preset(1)
    assert state.preset == "full"
    state.cycle_preset(-1)
    assert state.preset == "custom"


def test_release_command_for_ota_and_packages() -> None:
    from scripts import build_release

    ota = build_release.release_command(
        chromium=False,
        model_ids=[],
        only_ota=True,
    )
    assert "--only-ota" in ota
    assert "--no-models" not in ota

    packages = build_release.release_command(
        chromium=False,
        model_ids=[],
        only_packages=True,
    )
    assert "--only-packages" in packages
    assert "--only-ota" not in packages

    narrow = build_release.release_command(
        chromium=False,
        model_ids=["kanade"],
        installer=False,
        ota=False,
    )
    assert "--no-installer" in narrow
    assert "--no-ota" in narrow

