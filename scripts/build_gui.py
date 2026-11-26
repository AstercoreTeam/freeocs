# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Semi-graphical release builder for FreeOCS.

Run with ``pythonw scripts/build_gui.py`` (or double-click ``build_gui.bat``).
The window asks which optional assets to bundle, then which local models to
include, and finally streams the output of ``scripts/build_release.py``.
"""

from __future__ import annotations

import os
import queue
import shutil
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, scrolledtext, ttk
except ImportError as exc:  # pragma: no cover - Windows standard library has Tk
    raise SystemExit(f"当前 Python 没有 tkinter，无法打开图形打包工具：{exc}") from exc

from scripts import build_release  # noqa: E402


def build_command(
    *,
    chromium: bool,
    model_ids: list[str],
    adb: bool,
    output_dir: str = "",
    make_zip: bool = True,
) -> list[str]:
    """Build the argument list for build_release.py (kept pure for tests)."""
    return build_release.release_command(
        chromium=chromium,
        model_ids=model_ids,
        adb=adb,
        output_dir=output_dir,
        make_zip=make_zip,
        executable=sys.executable,
    )


def _adb_available() -> bool:
    return bool(build_release._platform_tools_default() or shutil.which("adb"))


def _set_disabled(checkbutton: ttk.Checkbutton, disabled: bool) -> None:
    checkbutton.state(["disabled"] if disabled else ["!disabled"])


class BuildLogWindow(tk.Toplevel):
    def __init__(self, master: tk.Misc, command: list[str], output_dir: Path) -> None:
        super().__init__(master)
        self.title("FreeOCS 打包中…")
        self.geometry("860x560")
        self.minsize(640, 400)
        self.transient(master)
        self.output_dir = output_dir
        self.command = command
        self.process: subprocess.Popen[str] | None = None
        self.queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.finished = False
        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(100, self._poll)
        self._start()

    def _build_ui(self) -> None:
        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        header = ttk.Frame(frame)
        header.pack(fill="x")
        self.status_var = tk.StringVar(value="正在启动构建…")
        ttk.Label(header, textvariable=self.status_var, style="Heading.TLabel").pack(
            side="left"
        )
        self.progress = ttk.Progressbar(header, mode="indeterminate", length=180)
        self.progress.pack(side="right")
        self.progress.start(12)

        self.text = scrolledtext.ScrolledText(
            frame, wrap="word", state="disabled", font=("Consolas", 9)
        )
        self.text.pack(fill="both", expand=True, pady=(10, 10))

        footer = ttk.Frame(frame)
        footer.pack(fill="x")
        self.open_button = ttk.Button(
            footer, text="打开输出目录", command=self._open_output, state="disabled"
        )
        self.open_button.pack(side="left")
        self.close_button = ttk.Button(footer, text="关闭", command=self._on_close, state="disabled")
        self.close_button.pack(side="right")

    def _start(self) -> None:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        flags = 0
        if sys.platform == "win32":
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self.process = subprocess.Popen(
                self.command,
                cwd=str(ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=env,
                creationflags=flags,
            )
        except OSError as exc:
            self._append(f"无法启动构建进程：{exc}\n")
            self._finish(1)
            return
        thread = threading.Thread(target=self._read_output, daemon=True)
        thread.start()

    def _read_output(self) -> None:
        process = self.process
        if process is None or process.stdout is None:
            self.queue.put(("done", 1))
            return
        try:
            for line in process.stdout:
                self.queue.put(("line", line.rstrip("\n")))
            self.queue.put(("done", process.wait()))
        except Exception as exc:  # noqa: BLE001 - show the build failure in the log
            self.queue.put(("line", f"读取构建输出失败：{exc}"))
            self.queue.put(("done", process.wait() if process.poll() is None else 1))

    def _append(self, line: str) -> None:
        self.text.configure(state="normal")
        self.text.insert("end", line + "\n")
        self.text.see("end")
        self.text.configure(state="disabled")

    def _poll(self) -> None:
        while True:
            try:
                kind, value = self.queue.get_nowait()
            except queue.Empty:
                break
            if kind == "line":
                self._append(str(value))
            elif kind == "done":
                self._finish(int(value))
                return
        self.after(100, self._poll)

    def _finish(self, returncode: int) -> None:
        if self.finished:
            return
        self.finished = True
        self.progress.stop()
        self.progress.configure(mode="determinate", maximum=1, value=1)
        self.close_button.configure(state="normal")
        if returncode == 0:
            self.title("FreeOCS 打包完成")
            self.status_var.set("打包完成")
            self.open_button.configure(state="normal")
            self.after(300, lambda: messagebox.showinfo("打包完成", "FreeOCS 发布包已生成。", parent=self))
        else:
            self.title("FreeOCS 打包失败")
            self.status_var.set(f"打包失败（退出码 {returncode}）")
            self.after(
                300,
                lambda: messagebox.showerror(
                    "打包失败",
                    "构建没有完成，请查看日志中的最后几行。",
                    parent=self,
                ),
            )

    def _open_output(self) -> None:
        target = self.output_dir
        try:
            if sys.platform == "win32":
                os.startfile(str(target))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(target)])
            else:
                subprocess.Popen(["xdg-open", str(target)])
        except OSError as exc:
            messagebox.showerror("无法打开", str(exc), parent=self)

    def _on_close(self) -> None:
        if not self.finished:
            messagebox.showwarning("正在打包", "打包仍在进行，请等待完成。", parent=self)
            return
        self.destroy()


class BuildTool(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("FreeOCS 打包工具")
        # Leave room for the title bar and taskbar on 125%/150% scaled
        # displays; the form itself scrolls when the window is shorter.
        height = min(680, max(540, self.winfo_screenheight() - 140))
        self.geometry(f"760x{height}")
        self.minsize(680, 540)
        self._configure_style()
        self._detect_assets()
        self._build_ui()

    def _configure_style(self) -> None:
        style = ttk.Style(self)
        for theme in ("vista", "clam", "default"):
            if theme in style.theme_names():
                style.theme_use(theme)
                break
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 18, "bold"))
        style.configure("Heading.TLabel", font=("Microsoft YaHei UI", 10, "bold"))
        style.configure("Hint.TLabel", foreground="#666666")

    def _detect_assets(self) -> None:
        self.chromium_path = build_release.default_chromium()
        self.adb_available = _adb_available()
        self.models = build_release.discover_models()
        self.complete_models = [item for item in self.models if item.get("complete")]

    def _build_ui(self) -> None:
        outer = ttk.Frame(self, padding=18)
        outer.pack(fill="both", expand=True)

        # Reserve the action bar at the bottom first: on smaller/scaled
        # displays the form scrolls instead of clipping the start button.
        actions = ttk.Frame(outer)
        actions.pack(side="bottom", fill="x", pady=(12, 0))
        self.status_var = tk.StringVar(value="")
        ttk.Label(actions, textvariable=self.status_var, style="Hint.TLabel").pack(side="left")
        self.start_button = ttk.Button(actions, text="开始打包", command=self._start)
        self.start_button.pack(side="right")
        ttk.Button(actions, text="退出", command=self.destroy).pack(side="right", padx=(0, 8))

        canvas = tk.Canvas(
            outer,
            highlightthickness=0,
            bd=0,
            background=ttk.Style(self).lookup("TFrame", "background") or "#f0f0f0",
        )
        scrollbar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        content = ttk.Frame(canvas)
        content_id = canvas.create_window((0, 0), window=content, anchor="nw")
        content.bind(
            "<Configure>",
            lambda _event: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.bind(
            "<Configure>",
            lambda event: canvas.itemconfigure(content_id, width=event.width),
        )

        def scroll(event: tk.Event) -> str:
            if getattr(event, "delta", 0):
                canvas.yview_scroll(int(-event.delta / 120), "units")
            return "break"

        self.bind("<MouseWheel>", scroll)
        self.bind("<Button-4>", lambda _event: canvas.yview_scroll(-1, "units"))
        self.bind("<Button-5>", lambda _event: canvas.yview_scroll(1, "units"))

        ttk.Label(content, text="FreeOCS 打包工具", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            content,
            text="选择要打进发布包的可选组件；不需要的可以直接取消。",
            style="Hint.TLabel",
        ).pack(anchor="w", pady=(2, 14))

        components = ttk.LabelFrame(content, text=" 可选组件 ", padding=12)
        components.pack(fill="x")

        self.chromium_var = tk.BooleanVar(value=bool(self.chromium_path))
        self.chromium_check = ttk.Checkbutton(
            components,
            text="打包 Chromium 浏览器（约 470 MB）",
            variable=self.chromium_var,
        )
        self.chromium_check.pack(anchor="w")
        chromium_hint = (
            f"已找到：{self.chromium_path}"
            if self.chromium_path
            else "未找到 data/chromium；可先运行 python main.py --download-chromium，或取消此项。"
        )
        ttk.Label(components, text=chromium_hint, style="Hint.TLabel").pack(
            anchor="w", padx=(24, 0)
        )
        if not self.chromium_path:
            self.chromium_check.state(["disabled"])

        self.adb_var = tk.BooleanVar(value=self.adb_available)
        self.adb_check = ttk.Checkbutton(
            components,
            text="打包 Android adb（约 8 MB）",
            variable=self.adb_var,
        )
        self.adb_check.pack(anchor="w", pady=(8, 0))
        adb_hint = (
            "已找到 platform-tools"
            if self.adb_available
            else "未找到 adb；不影响桌面端和浏览器功能。"
        )
        ttk.Label(components, text=adb_hint, style="Hint.TLabel").pack(
            anchor="w", padx=(24, 0)
        )
        if not self.adb_available:
            self.adb_check.state(["disabled"])

        self.models_var = tk.BooleanVar(value=bool(self.complete_models))
        self.models_check = ttk.Checkbutton(
            components,
            text="打包本地语音模型",
            variable=self.models_var,
            command=self._update_model_state,
        )
        self.models_check.pack(anchor="w", pady=(8, 0))
        models_hint = (
            f"已发现 {len(self.complete_models)} 个可用模型；英语课程需要语音转写/合成模型。"
            if self.complete_models
            else "未发现完整模型；可在“模型下载”页面下载后再打包。"
        )
        ttk.Label(components, text=models_hint, style="Hint.TLabel").pack(
            anchor="w", padx=(24, 0)
        )
        if not self.complete_models:
            self.models_check.state(["disabled"])

        model_box = ttk.LabelFrame(content, text=" 要打包哪些模型 ", padding=12)
        model_box.pack(fill="x", pady=(12, 0))
        toolbar = ttk.Frame(model_box)
        toolbar.pack(fill="x")
        ttk.Button(toolbar, text="全选", command=lambda: self._select_all(True)).pack(side="left")
        ttk.Button(toolbar, text="全不选", command=lambda: self._select_all(False)).pack(
            side="left", padx=(6, 0)
        )
        self.model_rows: list[tuple[ttk.Checkbutton, tk.BooleanVar, dict[str, object]]] = []
        if not self.models:
            ttk.Label(model_box, text="没有可打包的本地模型。", style="Hint.TLabel").pack(
                anchor="w", pady=(8, 0)
            )
        for entry in self.models:
            row = ttk.Frame(model_box)
            row.pack(fill="x", pady=(8, 0) if entry is self.models[0] else (2, 0))
            var = tk.BooleanVar(value=bool(entry.get("complete")))
            label = f"{entry['name']}  ·  {build_release.format_size(int(entry['size_bytes']))}"
            if not entry.get("complete"):
                label += f"  （不完整 {entry['files_present']}/{entry['file_count']}）"
            check = ttk.Checkbutton(row, text=label, variable=var)
            check.pack(anchor="w")
            self.model_rows.append((check, var, entry))
            ttk.Label(row, text=str(entry.get("description", "")), style="Hint.TLabel").pack(
                anchor="w", padx=(24, 0)
            )
            if not entry.get("complete"):
                check.state(["disabled"])
        self._update_model_state()

        options = ttk.LabelFrame(content, text=" 输出 ", padding=12)
        options.pack(fill="x", pady=(12, 0))
        output_row = ttk.Frame(options)
        output_row.pack(fill="x")
        ttk.Label(output_row, text="输出目录").pack(side="left")
        self.output_var = tk.StringVar(value=str(ROOT / "dist"))
        ttk.Entry(output_row, textvariable=self.output_var).pack(
            side="left", fill="x", expand=True, padx=(10, 6)
        )
        ttk.Button(output_row, text="浏览…", command=self._browse_output).pack(side="left")
        self.zip_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(options, text="生成 FreeOCS.zip 发布压缩包", variable=self.zip_var).pack(
            anchor="w", pady=(10, 0)
        )

    def _update_model_state(self) -> None:
        enabled = bool(self.models_var.get())
        for check, _var, entry in self.model_rows:
            _set_disabled(check, not (enabled and bool(entry.get("complete"))))

    def _select_all(self, value: bool) -> None:
        if not self.models_var.get():
            return
        for _check, var, entry in self.model_rows:
            if not entry.get("complete"):
                continue
            var.set(value)

    def _browse_output(self) -> None:
        selected = filedialog.askdirectory(
            parent=self, initialdir=self.output_var.get() or str(ROOT)
        )
        if selected:
            self.output_var.set(selected)

    def _start(self) -> None:
        if self.models_var.get() and not any(
            var.get() for _check, var, entry in self.model_rows if entry.get("complete")
        ):
            messagebox.showwarning("未选择模型", "请至少勾选一个模型，或取消“打包本地语音模型”。", parent=self)
            return
        model_ids = [
            str(entry["id"])
            for _check, var, entry in self.model_rows
            if var.get() and entry.get("complete")
        ]
        output_dir = Path(self.output_var.get().strip() or (ROOT / "dist")).expanduser()
        command = build_command(
            chromium=bool(self.chromium_var.get() and self.chromium_path),
            model_ids=model_ids if self.models_var.get() else [],
            adb=bool(self.adb_var.get() and self.adb_available),
            output_dir=str(output_dir),
            make_zip=bool(self.zip_var.get()),
        )
        self.start_button.state(["disabled"])
        self.status_var.set("正在打包，请查看日志窗口…")
        window = BuildLogWindow(self, command, output_dir)
        window.bind(
            "<Destroy>",
            lambda _event: self._build_finished(),
        )

    def _build_finished(self) -> None:
        self.start_button.state(["!disabled"])
        self.status_var.set("打包结束，可再次打包或修改选项。")


def main() -> int:
    app = BuildTool()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
