# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Terminal UI for building a FreeOCS release.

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
    adb_available: bool
    models: list[dict[str, object]]
    chromium_path: Path | None = None
    output_dir: Path = ROOT / "dist"
    chromium: bool = field(init=False)
    adb: bool = field(init=False)
    models_enabled: bool = field(init=False)
    model_selected: dict[str, bool] = field(init=False)
    onefile: bool = False
    make_zip: bool = True
    cursor: int = 0
    message: str = ""

    def __post_init__(self) -> None:
        complete = [item for item in self.models if item.get("complete")]
        # Default delivery is source + exe (+ models); browser/adb are opt-in.
        self.chromium = False
        self.adb = False
        self.models_enabled = bool(complete)
        self.model_selected = {str(item["id"]): True for item in complete}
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
        checks = [] if self.onefile else [self.make_zip]
        if not self.onefile and self.chromium_available:
            checks.append(self.chromium)
        if not self.onefile and self.adb_available:
            checks.append(self.adb)
        if self.complete_models:
            checks.append(
                self.models_enabled
                and all(self.model_selected.get(str(item["id"])) for item in self.complete_models)
            )
        return bool(checks) and all(checks)

    def rows(self) -> list[Row]:
        rows = [Row("_components", "组件", kind="header")]
        rows.append(Row("all", "全部打包（当前模式可用组件 + 全部模型）", checked=self.all_selected))
        rows.append(
            Row(
                "chromium",
                "Chromium 浏览器（约 470 MB）"
                if not self.onefile
                else "Chromium 浏览器（单文件模式不打包）",
                enabled=self.chromium_available and not self.onefile,
                checked=self.chromium,
            )
        )
        rows.append(
            Row(
                "adb",
                "Android adb（约 8 MB）"
                if not self.onefile
                else "Android adb（单文件模式不打包）",
                enabled=self.adb_available and not self.onefile,
                checked=self.adb,
            )
        )
        rows.append(
            Row(
                "models",
                f"本地语音模型（{len(self.complete_models)} 个可用）"
                if self.complete_models
                else "本地语音模型（未找到）",
                enabled=bool(self.complete_models),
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
                        enabled=bool(self.models_enabled and complete),
                        checked=bool(self.model_selected.get(model_id)),
                    )
                )
        rows.append(Row("_output", "输出", kind="header"))
        rows.append(
            Row(
                "onefile",
                "单文件 exe（可选，源码 + 模型）",
                checked=self.onefile,
            )
        )
        rows.append(
            Row(
                "zip",
                "生成 FreeOCS.zip 发布压缩包" if not self.onefile else "zip（单文件模式不生成）",
                enabled=not self.onefile,
                checked=self.make_zip,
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
        self.models_enabled = bool(value and self.complete_models)
        for item in self.complete_models:
            self.model_selected[str(item["id"])] = bool(value)
        if not self.onefile:
            self.chromium = bool(value and self.chromium_available)
            self.adb = bool(value and self.adb_available)
            self.make_zip = bool(value)
        self.message = ""
        self._normalize_cursor()

    def set_models_enabled(self, value: bool) -> None:
        if not self.complete_models:
            return
        self.models_enabled = bool(value)
        if value and not any(self.model_selected.values()):
            for item in self.complete_models:
                self.model_selected[str(item["id"])] = True
        self.message = ""
        self._normalize_cursor()

    def set_row(self, row: Row, value: bool) -> None:
        if not row.enabled or row.kind != "toggle":
            return
        if row.key == "all":
            self.set_all(value)
        elif row.key == "chromium":
            self.chromium = value
        elif row.key == "adb":
            self.adb = value
        elif row.key == "models":
            self.set_models_enabled(value)
        elif row.key == "onefile":
            self.onefile = value
            if value:
                self.chromium = False
                self.adb = False
                self.make_zip = False
        elif row.key == "zip":
            self.make_zip = value
        elif row.key.startswith("model:"):
            model_id = row.key.split(":", 1)[1]
            if model_id in self.model_selected:
                self.model_selected[model_id] = value
        self.message = ""
        self._normalize_cursor()

    def toggle(self, row: Row) -> None:
        if row.checked is None:
            return
        self.set_row(row, not row.checked)

    def validate(self) -> bool:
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
        f"{BOLD}FreeOCS 打包工具{RESET}",
        f"{DIM}↑/↓ 移动   ←/→ 或空格 切换   Enter 确认   a 全选   n 全不选   q 退出{RESET}",
        "",
    ]
    for index, row in enumerate(rows):
        if row.kind == "header":
            lines.append(f"{BOLD}{row.label}{RESET}")
            continue
        selected = index == state.cursor
        prefix = f"{CYAN}>{RESET} " if selected else "  "
        if row.kind == "action":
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
                    state.set_row(row, key == "right" if key != "space" else not row.checked)
                elif key == "enter":
                    row = state.current_row()
                    if row.key == "start":
                        if state.validate():
                            return True
                    elif row.key == "quit":
                        return False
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
        adb=state.adb,
        output_dir=str(state.output_dir),
        make_zip=state.make_zip,
        onefile=state.onefile,
        executable=sys.executable,
    )
    print()
    print(f"{BOLD}开始打包{RESET}")
    print(f"  Chromium：{'是' if state.chromium else '否'}")
    print(f"  adb：{'是' if state.adb else '否'}")
    print(f"  模型：{', '.join(state.selected_model_ids) if state.selected_model_ids else '不打包'}")
    print(f"  生成 zip：{'是' if state.make_zip and not state.onefile else '否'}")
    print(f"  单文件 exe：{'是' if state.onefile else '否'}")
    print(f"  输出目录：{state.output_dir}")
    print()
    return subprocess.run(command, cwd=ROOT, check=False).returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="FreeOCS 终端打包工具")
    parser.add_argument("--demo", action="store_true", help="只打印菜单，不进入交互")
    parser.add_argument(
        "--output-dir", type=Path, default=None, help="输出目录（默认 dist/）"
    )
    args = parser.parse_args(argv)

    models = build_release.discover_models()
    state = MenuState(
        chromium_available=build_release.default_chromium() is not None,
        chromium_path=build_release.default_chromium(),
        adb_available=bool(build_release._platform_tools_default() or shutil.which("adb")),
        models=models,
        output_dir=(args.output_dir or ROOT / "dist").expanduser(),
    )
    if args.demo:
        print("\n".join(render_lines(state)))
        return 0
    if not _interactive(state):
        return 0
    return run_build(state)


if __name__ == "__main__":
    raise SystemExit(main())
