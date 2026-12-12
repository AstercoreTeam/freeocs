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
import re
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
from scripts.packaging_common import ASR_MODELS, find_iscc  # noqa: E402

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
    "zip": {
        "label": "便携 zip（默认快速：仅应用 + zip，不含模型/Chromium）",
        "models": False,
        "chromium": False,
        "zip": True,
        "installer": False,
        "ota": False,
    },
    "installer": {
        "label": "Windows 安装包 (.exe)（目录版 + Inno Setup 安装包，快速启动）",
        "models": False,
        "chromium": False,
        "zip": False,
        "installer": True,
        "ota": False,
    },
    "ota": {
        "label": "仅 OTA 更新包（重建内置包 + 扩展，再打 OTA）",
        "only_ota": True,
    },
    "clean_only": {
        "label": "仅清理打包残留（只清理 dist/ 和 build/，不打包）",
        "clean_only": True,
    },
    "full": {
        "label": "全量发布（Chromium + 全部模型 + 便携 zip + 安装包家族 + OTA）",
        "models": True,
        "chromium": True,
        "zip": True,
        "installer": True,
        "ota": True,
    },
    "custom": {"label": "自定义（逐项开关）"},
}
PRESET_ORDER = ("zip", "installer", "ota", "clean_only", "full", "custom")


def infer_setup_variant(model_ids: list[str]) -> str:
    """Pick the single matching Inno Setup variant for the selected model IDs."""
    selected = {str(item).strip().lower() for item in model_ids if str(item).strip()}
    if not selected:
        return "models-none"
    asr_set = {m.lower() for m in ASR_MODELS}
    has_asr = any(m in asr_set or "whisper" in m for m in selected)
    has_tts = any(m not in asr_set and "whisper" not in m for m in selected)
    if has_asr and not has_tts:
        return "models-asr"
    if has_tts and not has_asr:
        return "models-tts"
    return "models-asr-tts"

VERSION_MODES: tuple[tuple[str, str], ...] = (
    ("keep", "不更新"),
    ("patch", "修订号 +1 (patch)"),
    ("minor", "次版本 +1 (minor)"),
    ("custom", "手动输入版本号"),
)
_SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def read_current_version(root: Path = ROOT) -> str:
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        match = re.search(
            r'^version\s*=\s*"([^"]+)"',
            pyproject.read_text(encoding="utf-8"),
            flags=re.MULTILINE,
        )
        if match:
            return match.group(1).strip()
    init_py = root / "freeocs" / "__init__.py"
    if init_py.is_file():
        match = re.search(
            r'^__version__\s*=\s*"([^"]+)"',
            init_py.read_text(encoding="utf-8"),
            flags=re.MULTILINE,
        )
        if match:
            return match.group(1).strip()
    return "1.0.0"


def bump_semver(version: str, mode: str) -> str:
    match = _SEMVER_RE.match(version.strip())
    if not match:
        raise ValueError(f"当前版本号格式不支持自动递增：{version}")
    major, minor, patch = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
    if mode == "patch":
        return f"{major}.{minor}.{patch + 1}"
    if mode == "minor":
        return f"{major}.{minor + 1}.0"
    return version


def update_project_version(new_version: str, root: Path = ROOT) -> None:
    cleaned = new_version.strip()
    if not cleaned or any(ch in cleaned for ch in ('"', "\n", "\r")):
        raise ValueError(f"无效版本号：{new_version!r}")

    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        text = pyproject.read_text(encoding="utf-8")
        updated, count = re.subn(
            r'^(version\s*=\s*)"[^"]+"',
            rf'\1"{cleaned}"',
            text,
            count=1,
            flags=re.MULTILINE,
        )
        if count:
            pyproject.write_text(updated, encoding="utf-8")

    init_py = root / "freeocs" / "__init__.py"
    if init_py.is_file():
        text = init_py.read_text(encoding="utf-8")
        updated, count = re.subn(
            r'^(__version__\s*=\s*)"[^"]+"',
            rf'\1"{cleaned}"',
            text,
            count=1,
            flags=re.MULTILINE,
        )
        if count:
            init_py.write_text(updated, encoding="utf-8")


def clean_build_outputs(output_dir: Path, build_dir: Path | None = None) -> list[Path]:
    removed: list[Path] = []
    targets = [output_dir, build_dir or (ROOT / "build")]
    for target in targets:
        if target.exists():
            shutil.rmtree(target)
            removed.append(target)
    return removed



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
    clean_only: bool = False
    clean_old: bool = False
    version_action: str = "keep"
    current_version: str = field(default_factory=read_current_version)
    cursor: int = 0
    message: str = ""
    _custom_snapshot: dict[str, object] | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        complete = [item for item in self.models if item.get("complete")]
        # Default to fast single-output portable zip (no models/Chromium/installer/OTA).
        self.chromium = False
        self.models_enabled = False
        self.model_selected = {str(item["id"]): False for item in complete}
        self.preset = "zip"
        self.onefile = False
        self.make_zip = True
        self.installer = False
        self.ota = False
        self.only_ota = False
        self.only_packages = False
        self.clean_only = False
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
        if self.chromium_available:
            checks.append(self.chromium)
        if not self.onefile:
            checks.extend([self.make_zip, self.installer])
        if self.complete_models:
            checks.append(
                self.models_enabled
                and all(self.model_selected.get(str(item["id"])) for item in self.complete_models)
            )
        return bool(checks) and all(checks)

    @property
    def version_label(self) -> str:
        label = dict(VERSION_MODES).get(self.version_action, "不更新")
        if self.version_action in ("patch", "minor"):
            try:
                nxt = bump_semver(self.current_version, self.version_action)
                return f"版本号（当前 {self.current_version}）：{label} -> {nxt}"
            except ValueError:
                pass
        return f"版本号（当前 {self.current_version}）：{label}"

    def cycle_version(self, delta: int) -> None:
        keys = [item[0] for item in VERSION_MODES]
        idx = keys.index(self.version_action) if self.version_action in keys else 0
        self.version_action = keys[(idx + delta) % len(keys)]

    @property
    def format_label(self) -> str:
        if self.installer and self.make_zip:
            mode = "便携 zip + 安装包 (.exe)"
        elif self.installer:
            mode = "Windows 安装包 (.exe)"
        else:
            mode = "便携 zip 压缩包"
        return f"打包格式（←/→ 切换）：{mode}"

    def cycle_format(self, delta: int = 1) -> None:
        self._mark_custom()
        if self.installer and not self.make_zip:
            self.installer = False
            self.make_zip = True
        else:
            self.installer = True
            self.make_zip = False

    def cycle_choice(self, row: Row, delta: int) -> None:
        if row.key == "version_action":
            self.cycle_version(delta)
        elif row.key == "package_format":
            self.cycle_format(delta)
        else:
            self.cycle_preset(delta)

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
            self.clean_only = False
        else:
            if self.preset == "custom":
                self._custom_snapshot = self._snapshot()
            spec = PRESETS[name]
            self.preset = name
            self.only_ota = bool(spec.get("only_ota", False))
            self.only_packages = bool(spec.get("only_packages", False))
            self.clean_only = bool(spec.get("clean_only", False))
            self.onefile = bool(spec.get("onefile", False))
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
        editable = not (self.only_ota or self.only_packages or self.clean_only)
        rows = [
            Row("_presets", "打包预设（←/→ 切换）", kind="header"),
            Row("preset", self.preset_label, kind="choice"),
        ]
        if self.clean_only:
            rows.append(
                Row(
                    "_mode",
                    "仅清理：只删除 dist/ 与 build/ 中的旧打包残留，不执行打包",
                    kind="note",
                )
            )
        elif self.only_ota:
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
                "Chromium 浏览器（约 470 MB）",
                enabled=editable and self.chromium_available,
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
        rows.append(Row("_output", "输出（←/→ 切换格式）", kind="header"))
        rows.append(
            Row(
                "package_format",
                self.format_label,
                kind="choice",
                enabled=editable,
            )
        )
        rows.append(
            Row(
                "ota",
                "额外生成 OTA 更新包",
                enabled=editable,
                checked=self.ota,
            )
        )
        rows.append(Row("_prep", "打包前准备", kind="header"))
        rows.append(
            Row(
                "clean_old",
                "清理旧打包产物（dist/ 和 build/，保留 data/ 与 models/）",
                checked=self.clean_old,
            )
        )
        rows.append(Row("version_action", self.version_label, kind="choice"))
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
        if self.only_ota or self.only_packages or self.clean_only:
            return
        self.models_enabled = bool(value and self.complete_models)
        for item in self.complete_models:
            self.model_selected[str(item["id"])] = bool(value)
        self.chromium = bool(value and self.chromium_available)
        if value and not (self.make_zip or self.installer):
            self.make_zip = True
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
        if self.only_ota or self.only_packages or self.clean_only:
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
                        state.cycle_choice(row, -1 if key == "left" else 1)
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
                        state.cycle_choice(row, 1)
                    elif row.kind == "toggle":
                        state.toggle(row)
                elif key == "all":
                    state.set_all(True)
                elif key == "none":
                    state.set_all(False)
        finally:
            sys.stdout.write(SHOW_CURSOR + RESET + "\n")
            sys.stdout.flush()


def run_build(state: MenuState, *, assume_yes: bool = False) -> int:
    if not state.validate():
        print(state.message)
        return 2
    sys.stdout.write(CLEAR)

    if state.clean_only:
        print()
        print(f"{BOLD}仅清理打包残留{RESET}")
        print(f"  将清理：{state.output_dir} 与 {ROOT / 'build'}（保留 data/、models/ 与 .venv/）")
        print()
        if not assume_yes:
            confirm = input("确认清理以上目录？[Y/n] ").strip().lower()
            if confirm not in ("", "y", "yes"):
                print("已取消清理。")
                return 0
        removed = clean_build_outputs(state.output_dir, ROOT / "build")
        if removed:
            print(f"{GREEN}已清理：{', '.join(str(p) for p in removed)}{RESET}")
        else:
            print(f"{DIM}未发现需要清理的旧打包目录。{RESET}")
        return 0

    target_version = state.current_version
    if state.version_action in ("patch", "minor"):
        target_version = bump_semver(state.current_version, state.version_action)
    elif state.version_action == "custom":
        entered = input(f"请输入新版本号（当前 {state.current_version}，留空取消更新）：").strip()
        if entered:
            target_version = entered

    use_installer = state.installer and not state.only_ota and not state.only_packages
    use_zip = state.make_zip and not state.only_ota and not state.only_packages
    if use_installer and find_iscc() is None:
        print()
        print(f"{RED}未检测到 Inno Setup 编译器（ISCC.exe），无法生成 Windows 安装包 (.exe)。{RESET}")
        print("安装命令：winget install JRSoftware.InnoSetup")
        print("或前往官网下载：https://jrsoftware.org/isdl.php")
        if assume_yes:
            return 2
        fallback = input("是否改打「便携 zip 压缩包」？[Y/n] ").strip().lower()
        if fallback not in ("", "y", "yes"):
            print("已取消打包。")
            return 0
        use_installer = False
        use_zip = True

    is_full_family = state.preset == "full"
    setup_list = None if is_full_family or not use_installer else [infer_setup_variant(state.selected_model_ids)]
    no_packs = use_installer and not is_full_family

    version_changed = target_version != state.current_version
    command = build_release.release_command(
        chromium=state.chromium,
        model_ids=state.selected_model_ids,
        output_dir=str(state.output_dir),
        make_zip=use_zip,
        onefile=False,
        executable=sys.executable,
        installer=use_installer,
        setups=setup_list,
        no_packs=no_packs,
        ota=state.ota,
        only_ota=state.only_ota,
        only_packages=state.only_packages,
    )
    print()
    print(f"{BOLD}本次打包清单{RESET}")
    print(f"  预设：{state.preset_label}")
    print(
        f"  版本号：{state.current_version} -> {target_version}"
        if version_changed
        else f"  版本号：{state.current_version}（不更新）"
    )
    print(f"  清理旧打包：{'是（dist/ 与 build/）' if state.clean_old else '否'}")
    print(f"  Chromium：{'是' if state.chromium else '否'}")
    print(f"  模型：{', '.join(state.selected_model_ids) if state.selected_model_ids else '不打包'}")
    print(f"  生成 zip：{'是' if use_zip else '否'}")
    if use_installer:
        setup_desc = "完整安装包家族 + 离线包" if is_full_family else f"单安装包（{setup_list[0]}）"
    else:
        setup_desc = "否"
    print(f"  Windows 安装包 (.exe)：{setup_desc}")
    print(f"  OTA 更新包：{'是' if state.ota and not state.only_packages else '否'}")
    print(f"  输出目录：{state.output_dir}")
    print()

    if not assume_yes:
        confirm = input("确认开始打包？[Y/n] ").strip().lower()
        if confirm not in ("", "y", "yes"):
            print("已取消打包。")
            return 0

    if version_changed:
        update_project_version(target_version)
        print(f"{GREEN}已更新版本号至 {target_version}（pyproject.toml & freeocs/__init__.py）{RESET}")

    if state.clean_old:
        removed = clean_build_outputs(state.output_dir, ROOT / "build")
        if removed:
            print(f"{CYAN}已清理旧打包目录：{', '.join(str(p) for p in removed)}{RESET}")
        else:
            print(f"{DIM}未发现需要清理的旧打包目录。{RESET}")

    return subprocess.run(command, cwd=ROOT, check=False).returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="llmFWL 终端打包工具")
    parser.add_argument("--demo", action="store_true", help="只打印菜单，不进入交互")
    parser.add_argument("--yes", "-y", action="store_true", help="跳过打包前二次确认")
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
    return run_build(state, assume_yes=args.yes)


if __name__ == "__main__":
    raise SystemExit(main())
