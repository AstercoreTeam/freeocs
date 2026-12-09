# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Terminal UI for building a llmFWL release.

Arrow keys move, Left/Right or Space toggles, Enter confirms.  The first item
can select every available component at once, including all local models.
"""

from __future__ import annotations

import argparse
import os
import select
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import build_release  # noqa: E402

BOLD = "\x1b[1m"
DIM = "\x1b[2m"
CYAN = "\x1b[36m"
GREEN = "\x1b[32m"
RED = "\x1b[31m"
RESET = "\x1b[0m"
CLEAR = "\x1b[2J\x1b[H"
HIDE_CURSOR = "\x1b[?25l"
SHOW_CURSOR = "\x1b[?25h"

# One-click presets shown at the top of the menu.  ``custom`` is the default
# and keeps the historical per-toggle behaviour.
PRESETS: dict[str, dict[str, object]] = {
    "full": {
        "label": "全量发布（模型 + Chromium + 便携 zip + 安装包 + 离线包 + OTA）",
        "models": True,
        "chromium": True,
        "zip": True,
        "installer": True,
        "ota": True,
    },
    "ota": {
        "label": "仅 OTA 更新包（重建内置包 + 扩展，再打 OTA）",
        "only_ota": True,
    },
    "app": {
        "label": "仅桌面应用（模型 + 便携 zip，不含安装包/OTA）",
        "models": True,
        "chromium": False,
        "zip": True,
        "installer": False,
        "ota": False,
    },
    "slim": {
        "label": "精简应用（无模型 / 无 Chromium，含便携 zip）",
        "models": False,
        "chromium": False,
        "zip": True,
        "installer": False,
        "ota": False,
    },
    "packages": {
        "label": "仅内置包（packages/dist/*.focpkg）",
        "only_packages": True,
    },
    "custom": {"label": "自定义（逐项开关）"},
}
PRESET_ORDER = ("full", "ota", "app", "slim", "packages", "custom")



@dataclass
class Row:
    key: str
    label: str
    kind: str = "toggle"
    enabled: bool = True
    checked: bool | None = None


@dataclass
class MenuState:
    chromium_available: bool
    models: list[dict[str, object]]
    chromium_path: Path | None = None
    output_dir: Path = ROOT / "dist"
    chromium: bool = field(init=False)
    models_enabled: bool = field(init=False)
    model_selected: dict[str, bool] = field(init=False)
    onefile: bool = False
    make_zip: bool = True
    installer: bool = True
    ota: bool = True
    preset: str = "custom"
    only_ota: bool = False
    only_packages: bool = False
    cursor: int = 0
    message: str = ""
    _custom_snapshot: dict[str, object] | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        complete = [item for item in self.models if item.get("complete")]
        # Default delivery is source + exe (+ models); browser is opt-in.
        self.chromium = False
        self.models_enabled = bool(complete)
        self.model_selected = {str(item["id"]): True for item in complete}
        self.preset = "custom"
        self.installer = True
        self.ota = True
        self.only_ota = False
        self.only_packages = False
        self.cursor = self._first_enabled()

    @property
    def complete_models(self) -> list[dict[str, object]]:
        return [item for item in self.models if item.get("complete")]

    @property
    def selected_model_ids(self) -> list[str]:
        if not self.models_enabled:
            return []
        return [
            str(item["id"])
            for item in self.complete_models
            if self.model_selected.get(str(item["id"]))
        ]

    @property
    def all_selected(self) -> bool:
        if self.only_ota or self.only_packages:
            return False
        checks: list[bool] = [self.ota]
        if not self.onefile:
            checks.extend([self.make_zip, self.installer])
            if self.chromium_available:
                checks.append(self.chromium)
        if self.complete_models:
            checks.append(
                self.models_enabled
                and all(self.model_selected.get(str(item["id"])) for item in self.complete_models)
            )
        return bool(checks) and all(checks)

    @property
    def preset_label(self) -> str:
        return str(PRESETS.get(self.preset, PRESETS["custom"])["label"])

    def _snapshot(self) -> dict[str, object]:
        return {
            "models_enabled": self.models_enabled,
            "model_selected": dict(self.model_selected),
            "chromium": self.chromium,
            "onefile": self.onefile,
            "make_zip": self.make_zip,
            "installer": self.installer,
            "ota": self.ota,
        }

    def _restore_custom(self) -> None:
        snapshot = self._custom_snapshot
        if not snapshot:
            return
        self.models_enabled = bool(snapshot["models_enabled"])
        self.model_selected = dict(snapshot["model_selected"])  # type: ignore[arg-type]
        self.chromium = bool(snapshot["chromium"])
        self.onefile = bool(snapshot["onefile"])
        self.make_zip = bool(snapshot["make_zip"])
        self.installer = bool(snapshot["installer"])
        self.ota = bool(snapshot["ota"])

    def _mark_custom(self) -> None:
        self.preset = "custom"
        self.only_ota = False
        self.only_packages = False
        self._custom_snapshot = self._snapshot()

    def set_preset(self, name: str) -> None:
        """Apply a named preset; ``custom`` restores the last manual state."""
        if name not in PRESETS:
            raise ValueError(f"未知预设：{name}")
        if name == "custom":
            self._restore_custom()
            self.preset = "custom"
            self.only_ota = False
            self.only_packages = False
        else:
            if self.preset == "custom":
                self._custom_snapshot = self._snapshot()
            spec = PRESETS[name]
            self.preset = name
            self.only_ota = bool(spec.get("only_ota", False))
            self.only_packages = bool(spec.get("only_packages", False))
            self.onefile = False
            self.models_enabled = bool(spec.get("models", False)) and bool(self.complete_models)
            for item in self.complete_models:
                self.model_selected[str(item["id"])] = self.models_enabled
            self.chromium = bool(spec.get("chromium", False)) and self.chromium_available
            self.make_zip = bool(spec.get("zip", False))
            self.installer = bool(spec.get("installer", False))
            self.ota = bool(spec.get("ota", False)) or name == "ota"
        self.message = ""
        self._normalize_cursor()

    def cycle_preset(self, delta: int = 1) -> None:
        index = PRESET_ORDER.index(self.preset) if self.preset in PRESET_ORDER else 0
        self.set_preset(PRESET_ORDER[(index + delta) % len(PRESET_ORDER)])

    def rows(self) -> list[Row]:
        editable = not (self.only_ota or self.only_packages)
        rows = [
            Row("_presets", "打包预设（←/→ 切换）", kind="header"),
            Row("preset", self.preset_label, kind="choice"),
        ]
        if self.only_ota:
            rows.append(
                Row(
                    "_mode",
                    "仅 OTA：重建内置包 + 扩展，生成 OTA 压缩包；不构建应用/安装包",
                    kind="note",
                )
            )
        elif self.only_packages:
            rows.append(
                Row("_mode", "仅内置包：只生成 packages/dist/*.focpkg", kind="note")
            )
        rows.append(Row("_components", "组件", kind="header"))
        rows.append(
            Row("all", "全部打包（当前模式可用组件 + 全部模型）", enabled=editable, checked=self.all_selected)
        )
        rows.append(
            Row(
                "chromium",
                "Chromium 浏览器（约 470 MB）"
                if not self.onefile
                else "Chromium 浏览器（单文件模式不打包）",
                enabled=editable and self.chromium_available and not self.onefile,
                checked=self.chromium,
            )
        )
        rows.append(
            Row(
                "models",
                f"本地语音模型（{len(self.complete_models)} 个可用）"
                if self.complete_models
                else "本地语音模型（未找到）",
                enabled=editable and bool(self.complete_models),
                checked=self.models_enabled,
            )
        )
        if self.models:
            rows.append(Row("_models", "要打包哪些模型", kind="header"))
            for item in self.models:
                model_id = str(item["id"])
                complete = bool(item.get("complete"))
                label = f"{item['name']}（{build_release.format_size(int(item['size_bytes']))}）"
                if not complete:
                    label += "（不完整）"
                rows.append(
                    Row(
                        f"model:{model_id}",
                        label,
                        enabled=editable and self.models_enabled and complete,
                        checked=bool(self.model_selected.get(model_id)),
                    )
                )
        rows.append(Row("_output", "输出", kind="header"))
        rows.append(
            Row(
                "onefile",
                "单文件 exe（可选，源码 + 模型）",
                enabled=editable,
                checked=self.onefile,
            )
        )
        rows.append(
            Row(
                "zip",
                "生成 llmFWL.zip 发布压缩包" if not self.onefile else "zip（单文件模式不生成）",
                enabled=editable and not self.onefile,
                checked=self.make_zip,
            )
        )
        rows.append(
            Row(
                "installer",
                "生成安装包与离线包（需要 Inno Setup / 7-Zip）",
                enabled=editable,
                checked=self.installer,
            )
        )
        rows.append(
            Row(
                "ota",
                "生成 OTA 更新包",
                enabled=editable,
                checked=self.ota,
            )
        )
        rows.append(Row("_actions", "操作", kind="header"))
        rows.append(Row("start", "[ 开始打包 ]", kind="action"))
        rows.append(Row("quit", "[ 退出 ]", kind="action"))
        return rows

    def _first_enabled(self) -> int:
        for index, row in enumerate(self.rows()):
            if row.enabled and row.kind != "header":
                return index
        return 0

    def _normalize_cursor(self) -> None:
        rows = self.rows()
        if 0 <= self.cursor < len(rows):
            row = rows[self.cursor]
            if row.enabled and row.kind != "header":
                return
        self.cursor = self._first_enabled()

    def current_row(self) -> Row:
        rows = self.rows()
        if not 0 <= self.cursor < len(rows):
            self.cursor = self._first_enabled()
        return rows[self.cursor]

    def move(self, delta: int) -> None:
        rows = self.rows()
        if not rows:
            return
        index = self.cursor
        for _ in range(len(rows)):
            index = (index + delta) % len(rows)
            row = rows[index]
            if row.enabled and row.kind != "header":
                self.cursor = index
                return

    def set_all(self, value: bool) -> None:
        if self.only_ota or self.only_packages:
            return
        self.models_enabled = bool(value and self.complete_models)
        for item in self.complete_models:
            self.model_selected[str(item["id"])] = bool(value)
        if not self.onefile:
            self.chromium = bool(value and self.chromium_available)
            self.make_zip = bool(value)
            self.installer = bool(value)
            self.ota = bool(value)
        self._mark_custom()
        self.message = ""
        self._normalize_cursor()

    def set_models_enabled(self, value: bool) -> None:
        if self.only_ota or self.only_packages or not self.complete_models:
            return
        self.models_enabled = bool(value)
        if value and not any(self.model_selected.values()):
            for item in self.complete_models:
                self.model_selected[str(item["id"])] = True
        self._mark_custom()
        self.message = ""
        self._normalize_cursor()

    def set_row(self, row: Row, value: bool) -> None:
        if not row.enabled or row.kind != "toggle":
            return
        if row.key == "all":
            self.set_all(value)
            return
        if row.key == "chromium":
            self.chromium = value
        elif row.key == "models":
            self.set_models_enabled(value)
            return
        elif row.key == "onefile":
            self.onefile = value
            if value:
                self.chromium = False
                self.make_zip = False
                self.installer = False
        elif row.key == "zip":
            self.make_zip = value
        elif row.key == "installer":
            self.installer = value
        elif row.key == "ota":
            self.ota = value
        elif row.key.startswith("model:"):
            model_id = row.key.split(":", 1)[1]
            if model_id in self.model_selected:
                self.model_selected[model_id] = value
        self._mark_custom()
        self.message = ""
        self._normalize_cursor()

    def toggle(self, row: Row) -> None:
        if row.checked is None:
            return
        self.set_row(row, not row.checked)

    def validate(self) -> bool:
        if self.only_ota or self.only_packages:
            self.message = ""
            return True
        if self.models_enabled and not self.selected_model_ids:
            self.message = "请至少选择一个模型，或取消“本地语音模型”。"
            return False
        self.message = ""
        return True


def _enable_ansi() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    except Exception:  # noqa: BLE001 - old terminals simply ignore colours
        pass


def _clip(text: str, width: int) -> str:
    if width <= 0:
        return ""
    return text if len(text) <= width else text[: max(0, width - 1)] + "…"


def render_lines(state: MenuState, width: int = 88) -> list[str]:
    rows = state.rows()
    lines = [
        f"{BOLD}llmFWL 打包工具{RESET}",
        f"{DIM}↑/↓ 移动   ←/→ 或空格 切换   Enter 确认   a 全选   n 全不选   q 退出{RESET}",
        "",
    ]
    for index, row in enumerate(rows):
        if row.kind == "header":
            lines.append(f"{BOLD}{row.label}{RESET}")
            continue
        if row.kind == "note":
            lines.append(f"{DIM}  {row.label}{RESET}")
            continue
        selected = index == state.cursor
        prefix = f"{CYAN}>{RESET} " if selected else "  "
        if row.kind == "choice":
            text = row.label
        elif row.kind == "action":
            text = row.label
        else:
            box = "[x]" if row.checked else "[ ]"
            text = f"{box} {row.label}"
            if not row.enabled:
                text += f" {DIM}(不可用){RESET}"
        if selected:
            text = f"{BOLD}{text}{RESET}"
        lines.append(prefix + _clip(text, width - 2))
    lines.append("")
    if state.message:
        lines.append(f"{RED}{state.message}{RESET}")
    lines.append(
        f"{DIM}输出：{state.output_dir}   模型：{len(state.selected_model_ids)} 个{RESET}"
    )
    return lines


def draw(state: MenuState) -> None:
    size = shutil.get_terminal_size((80, 24))
    lines = render_lines(state, size.columns)
    height = max(10, size.lines - 1)
    if len(lines) > height:
        focus = 3 + state.cursor
        start = max(0, min(focus - height // 2, len(lines) - height))
        lines = lines[start : start + height]
    sys.stdout.write(CLEAR)
    for line in lines:
        sys.stdout.write(line + "\x1b[K\n")
    sys.stdout.flush()


class KeyReader:
    """Read one key at a time without waiting for Enter."""

    def __enter__(self) -> KeyReader:
        self._fd = -1
        self._old = None
        if os.name == "nt":
            import msvcrt

            self._msvcrt = msvcrt
        else:
            import termios
            import tty

            self._fd = sys.stdin.fileno()
            self._old = termios.tcgetattr(self._fd)
            tty.setraw(self._fd)
        return self

    def __exit__(self, *_exc: object) -> None:
        if self._old is not None:
            import termios

            termios.tcsetattr(self._fd, termios.TCSADRAIN, self._old)

    def read(self) -> str:
        if os.name == "nt":
            ch = self._msvcrt.getwch()
            if ch in ("\x00", "\xe0"):
                code = self._msvcrt.getwch()
                return {
                    "H": "up",
                    "P": "down",
                    "K": "left",
                    "M": "right",
                }.get(code, "")
            return {
                "\r": "enter",
                "\n": "enter",
                " ": "space",
                "q": "quit",
                "Q": "quit",
                "a": "all",
                "A": "all",
                "n": "none",
                "N": "none",
            }.get(ch, ch)
        ch = os.read(self._fd, 1)
        if ch == b"\x1b":
            sequence = ch
            while select.select([self._fd], [], [], 0.01)[0]:
                sequence += os.read(self._fd, 1)
            return {
                b"\x1b[A": "up",
                b"\x1b[B": "down",
                b"\x1b[C": "right",
                b"\x1b[D": "left",
            }.get(sequence, "")
        if ch in (b"\r", b"\n"):
            return "enter"
        if ch == b"\x03":
            return "quit"
        text = ch.decode("utf-8", "ignore").lower()
        return {
            " ": "space",
            "q": "quit",
            "a": "all",
            "n": "none",
        }.get(text, text)


def _interactive(state: MenuState) -> bool:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("请在交互式终端中运行：python scripts/build_tui.py")
        return False
    _enable_ansi()
    with KeyReader() as reader:
        sys.stdout.write(HIDE_CURSOR)
        try:
            while True:
                draw(state)
                key = reader.read()
                if key == "quit":
                    return False
                if key in {"up", "down"}:
                    state.move(-1 if key == "up" else 1)
                elif key in {"left", "right", "space"}:
                    row = state.current_row()
                    if row.kind == "action":
                        if key == "space":
                            if row.key == "start":
                                if state.validate():
                                    return True
                            elif row.key == "quit":
                                return False
                        continue
                    if row.kind == "choice":
                        state.cycle_preset(-1 if key == "left" else 1)
                        continue
                    state.set_row(row, key == "right" if key != "space" else not row.checked)
                elif key == "enter":
                    row = state.current_row()
                    if row.key == "start":
                        if state.validate():
                            return True
                    elif row.key == "quit":
                        return False
                    elif row.kind == "choice":
                        state.cycle_preset(1)
                    elif row.kind == "toggle":
                        state.toggle(row)
                elif key == "all":
                    state.set_all(True)
                elif key == "none":
                    state.set_all(False)
        finally:
            sys.stdout.write(SHOW_CURSOR + RESET + "\n")
            sys.stdout.flush()


def run_build(state: MenuState) -> int:
    if not state.validate():
        print(state.message)
        return 2
    sys.stdout.write(CLEAR)
    command = build_release.release_command(
        chromium=state.chromium,
        model_ids=state.selected_model_ids,
        output_dir=str(state.output_dir),
        make_zip=state.make_zip,
        onefile=state.onefile,
        executable=sys.executable,
        installer=state.installer,
        ota=state.ota,
        only_ota=state.only_ota,
        only_packages=state.only_packages,
    )
    print()
    print(f"{BOLD}开始打包{RESET}")
    print(f"  预设：{state.preset_label}")
    print(f"  Chromium：{'是' if state.chromium else '否'}")
    print(f"  模型：{', '.join(state.selected_model_ids) if state.selected_model_ids else '不打包'}")
    print(f"  生成 zip：{'是' if state.make_zip and not state.onefile else '否'}")
    print(f"  安装包/离线包：{'是' if state.installer and not state.only_ota and not state.only_packages else '否'}")
    print(f"  OTA 更新包：{'是' if state.ota and not state.only_packages else '否'}")
    print(f"  单文件 exe：{'是' if state.onefile else '否'}")
    print(f"  输出目录：{state.output_dir}")
    print()
    return subprocess.run(command, cwd=ROOT, check=False).returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="llmFWL 终端打包工具")
    parser.add_argument("--demo", action="store_true", help="只打印菜单，不进入交互")
    parser.add_argument(
        "--preset",
        choices=list(PRESET_ORDER),
        default=None,
        help="启动时选择打包预设（默认 custom，保持逐项开关）",
    )
    parser.add_argument(
        "--output-dir", type=Path, default=None, help="输出目录（默认 dist/）"
    )
    args = parser.parse_args(argv)

    models = build_release.discover_models()
    state = MenuState(
        chromium_available=build_release.default_chromium() is not None,
        chromium_path=build_release.default_chromium(),
        models=models,
        output_dir=(args.output_dir or ROOT / "dist").expanduser(),
    )
    if args.preset:
        state.set_preset(args.preset)
    if args.demo:
        print("\n".join(render_lines(state)))
        return 0
    if not _interactive(state):
        return 0
    return run_build(state)


if __name__ == "__main__":
    raise SystemExit(main())
