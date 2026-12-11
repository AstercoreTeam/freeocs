# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""U校园 module: session state, page-agent endpoints and LLM/ASR/TTS glue."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
import shutil
import subprocess
import threading
import time
import uuid
import zipfile
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from freeocs.agent_state import AgentStateError, AgentStateStore
from freeocs.sdk import (
    Module,
    ModuleContext,
    ModuleError,
    ProviderError,
    parse_json_object,
)

from .prompts import build_prompt, parse_answer, parse_error

# Types whose answer is one value per blank, one per line.
_BLANK_ANSWER_TYPES = {"blanks", "banked", "paragraph", "matching-letters"}

# How long the module keeps reporting "正在停止…" while waiting for the page
# agent to confirm the stop.  A closed/navigated tab may never answer, so the
# UI must not be stuck on "stopping" forever.
STOP_ACK_TIMEOUT = 12.0


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class UcampusModule(Module):
    id = "ucampus"
    name = "U校园"

    def __init__(self, ctx: ModuleContext) -> None:
        super().__init__(ctx)
        self._lock = threading.RLock()
        self._active = False
        self._running = False
        self._run_id = ""
        self._lease_client = ""
        self._lease_seen = 0.0
        self._commands: deque[dict[str, Any]] = deque(maxlen=20)
        self._logs: deque[dict[str, Any]] = deque(maxlen=200)
        self._page_url = ""
        self._page_title = ""
        self._question_type = ""
        self._question = ""
        self._options: list[str] = []
        self._last_answer = ""
        self._completed = 0
        self._answered = 0
        self._skipped = 0
        self._errors = 0
        self._state = "idle"
        self._message = "等待开始"
        self._updated_at = _now()
        self._transcript_cache: dict[str, dict[str, Any]] = {}
        self._auto_started_url = ""
        self._target_tab_id = ""
        # Per-frame clients that polled recently.  The ipublish content lives
        # in a cross-origin iframe, so its agent is a separate client.
        self._clients: dict[str, dict[str, Any]] = {}
        self._activated_at = 0.0
        # True between "stop requested" and the page agent's acknowledgement.
        self._stop_pending = False
        self._stopped_at = 0.0
        # Page-agent state (panel position, run counters, submit handoff) lives
        # in package-data so it survives browser-profile changes.
        self._agent_state = AgentStateStore(ctx.data_dir / "agent-state.json", label="U校园")

    # -- Module API --------------------------------------------------------
    def start(self) -> None:
        self._activate(self._choose_target_tab())

    def _choose_target_tab(self) -> str:
        """Prefer an active U校园 tab, searching tabs in every browser window."""
        web = self.ctx.web
        if web is None or not getattr(web, "connected", False):
            return ""
        try:
            tabs = web.list_tabs(timeout=3)
        except Exception as exc:  # noqa: BLE001
            self.ctx.log("warn", f"读取浏览器标签页失败：{exc}")
            return ""
        candidates = [tab for tab in tabs if "unipus.cn" in str(tab.get("url", ""))]
        if not candidates:
            return ""
        # 门户页（ucloud）也匹配 *.unipus.cn，但页面 Agent 在门户里直接退出，
        # 把运行捆到门户上等于“点了开始什么也不发生”。优先绑真正有课程内容的页。
        def is_content(tab: dict[str, Any]) -> bool:
            url = str(tab.get("url", ""))
            if "ucloud.unipus.cn" in url:
                return False
            return any(
                marker in url
                for marker in ("ucontent.unipus.cn", "ipub.unipus.cn", "publish", "unipus.cn/course")
            )

        content = [tab for tab in candidates if is_content(tab)]
        active_content = [tab for tab in content if tab.get("active")]
        active = [tab for tab in candidates if tab.get("active")]
        chosen = (
            active_content[0] if active_content
            else content[0] if content
            else active[0] if active
            else candidates[0]
        )
        tab_id = str(chosen.get("id", "") or "")
        if tab_id:
            try:
                web.set_target(tab_id, timeout=3)
            except Exception as exc:  # noqa: BLE001
                self.ctx.log("warn", f"绑定目标标签页失败：{exc}")
        return tab_id

    def _activate(self, target_tab_id: str = "") -> None:
        with self._lock:
            self._active = True
            self._running = True
            self._run_id = uuid.uuid4().hex
            self._target_tab_id = str(target_tab_id or "")
            self._lease_client = ""
            self._lease_seen = 0.0
            self._activated_at = time.time()
            self._stop_pending = False
            self._stopped_at = 0.0
            self._commands.clear()
            # run_id 让页面区分“新的一次开始”和“上一次停止后残留的指令”，
            # 否则手动停止后的 5 分钟内，主界面点开始会被当成自动启动忽略。
            self._commands.append({"action": "start", "run_id": self._run_id})
            self._state = "running"
            self._message = (
                f"正在连接 U校园标签页（{self._target_tab_id}）…"
                if self._target_tab_id
                else "正在连接 U校园页面…"
            )
            self._completed = 0
            self._answered = 0
            self._skipped = 0
            self._errors = 0
            self._last_answer = ""
            if self._page_url:
                self._auto_started_url = self._page_url
            self._touch()
        self.ctx.log(
            "info",
            f"已请求开始；目标标签页 {self._target_tab_id or '自动选择'}",
        )

    def stop(self) -> None:
        with self._lock:
            was_active = self._active
            self._active = False
            self._running = False
            # Drop the lease *and* the bound tab: a page that reloads (new
            # client id) must still be able to receive the stop below.
            self._lease_client = ""
            self._lease_seen = 0.0
            self._target_tab_id = ""
            self._commands.clear()
            self._stop_pending = was_active
            self._stopped_at = time.time()
            self._state = "stopping" if was_active else "idle"
            self._message = "正在停止…" if was_active else "已停止"
            self._touch()
        self.ctx.log("info", "已请求停止")

    def status(self) -> dict[str, Any]:
        with self._lock:
            if self._state == "stopping" and time.time() - self._stopped_at > STOP_ACK_TIMEOUT:
                # The page never confirmed (closed tab, killed browser, ...).
                self._stop_pending = False
                self._state = "idle"
                self._message = "已停止"
            return {
                "running": self._running,
                "state": self._state,
                "message": self._message,
                "progress": {
                    "current": self._completed,
                    "total": 0,
                    "label": "已答题" if self._completed else "",
                },
                "stats": {
                    "answered": self._answered,
                    "skipped": self._skipped,
                    "errors": self._errors,
                },
                "updated_at": self._updated_at,
                "extra": {
                    "active": self._active,
                    "stopping": self._state == "stopping",
                    "run_id": self._run_id,
                    "page_url": self._page_url,
                    "page_title": self._page_title,
                    "question_type": self._question_type,
                    "question": self._question[:500],
                    "options": list(self._options[:10]),
                    "last_answer": self._last_answer,
                    "completed": self._completed,
                    "lease_client": self._lease_client,
                    "target_tab_id": self._target_tab_id,
                },
            }

    def actions(self) -> list[dict[str, Any]]:
        return [
            {"id": "read", "label": "读取当前页", "style": "default"},
            {"id": "clear_logs", "label": "清空日志", "style": "default"},
        ]

    def invoke(self, action: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        if action == "read":
            with self._lock:
                if not self._active:
                    return {"ok": False, "message": "请先开始，并确保 U校园 页面已连接"}
                self._commands.append({"action": "read"})
            return {"ok": True, "message": "已请求读取当前页面"}
        if action == "clear_logs":
            with self._lock:
                self._logs.clear()
            return {"ok": True, "message": "日志已清空"}
        raise ModuleError(f"未知动作：{action}")

    # -- page-agent state --------------------------------------------------
    def _storage_load(self, _payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return {"data": self._agent_state.load()}
        except AgentStateError as exc:
            raise ModuleError(str(exc)) from exc

    def _storage_save(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = payload.get("data")
        if not isinstance(data, dict):
            raise ModuleError("页面状态 data 必须是对象")
        try:
            self._agent_state.save(data)
        except AgentStateError as exc:
            raise ModuleError(str(exc)) from exc
        return {"saved": True}

    def _set_option(self, payload: dict[str, Any]) -> dict[str, Any]:
        key = str(payload.get("key", "") or "")
        if key not in {"auto_submit", "direct_answer"}:
            raise ModuleError(f"不支持的设置项：{key}")
        value = bool(payload.get("value"))
        try:
            self.ctx.settings.set(key, value)
        except Exception as exc:  # noqa: BLE001
            raise ModuleError(f"无法保存设置：{exc}") from exc
        with self._lock:
            if key == "auto_submit":
                self._message = "自动提交已开启" if value else "自动提交已关闭"
            else:
                self._message = "直接生成已开启" if value else "直接生成已关闭"
            self._touch()
        return self.status()

    def on_settings_changed(self, values: dict[str, Any]) -> None:
        return None

    def handle_agent_request(self, method: str, payload: dict[str, Any]) -> Any:
        handlers = {
            "poll": self._poll,
            "start": self._start_from_agent,
            "stop": self._stop_from_agent,
            "stopped": self._stopped_report,
            "report": self._report,
            "log": self._log,
            "answer": self._answer,
            "save-page": self._save_page_endpoint,
            "answer-page": self._answer_page,
            "transcribe": self._transcribe,
            "transcribe-url": self._transcribe_url,
            "listen": self._listen,
            "tts": self._tts,
            "unrecognized": self._unrecognized,
            "coverage": self._coverage,
            "finish": self._finish,
            "state": lambda _payload: self.status(),
            "release": self._release,
            "storage-load": self._storage_load,
            "storage-save": self._storage_save,
            "set-option": self._set_option,
        }
        handler = handlers.get(method)
        if handler is None:
            raise ModuleError(f"未知页面 Agent 接口：{method}")
        try:
            return handler(payload or {})
        except ProviderError as exc:
            raise ModuleError(str(exc)) from exc
        except (ValueError, binascii.Error, UnicodeDecodeError) as exc:
            raise ModuleError(f"参数无效：{exc}") from exc

    # -- page agent protocol ----------------------------------------------
    def _preferred_publish_client(self, now: float) -> str:
        """Return the live ipublish content-frame client, if there is one."""
        for client_id, info in self._clients.items():
            if now - float(info.get("seen", 0) or 0) > 3.0:
                continue
            if "ipub.unipus.cn" in str(info.get("url", "")):
                return client_id
        return ""

    def _poll(self, payload: dict[str, Any]) -> dict[str, Any]:
        now = time.time()
        client_id = str(payload.get("client_id", "") or "")
        has_content = bool(payload.get("has_content"))
        with self._lock:
            self._page_url = str(payload.get("url", "") or self._page_url)[:2048]
            self._page_title = str(payload.get("title", "") or self._page_title)[:500]
            if payload.get("question_type"):
                self._question_type = str(payload.get("question_type"))[:40]
            if payload.get("question"):
                self._question = str(payload.get("question"))[:12000]
            if isinstance(payload.get("options"), list):
                self._options = [str(item)[:500] for item in payload["options"][:30]]
            if isinstance(payload.get("completed"), int):
                self._completed = max(self._completed, int(payload["completed"]))
                self._answered = self._completed

            page_url = str(payload.get("url", "") or "")
            tab_id = str(payload.get("__tab_id", "") or "")
            if client_id:
                self._clients[client_id] = {
                    "url": page_url or self._page_url,
                    "frame": str(payload.get("frame", "") or ""),
                    "seen": now,
                }
                if len(self._clients) > 50:
                    for stale in [
                        cid for cid, info in self._clients.items()
                        if now - float(info.get("seen", 0) or 0) > 120
                    ]:
                        self._clients.pop(stale, None)
            if self._stop_pending:
                # Delivered to *every* polling page (including a freshly
                # reloaded one), not only to the old lease holder: the tab that
                # was running the automation may have just navigated.
                return {
                    "active": False,
                    "desired_running": False,
                    "stopping": True,
                    "lease": False,
                    "auto_start": False,
                    "run_id": self._run_id,
                    "command": {"action": "stop"},
                    "status": self._message,
                    "completed": self._completed,
                    "settings": self.ctx.settings.all(),
                }
            if self._active and self._target_tab_id and tab_id != self._target_tab_id:
                return {
                    "active": True,
                    "desired_running": False,
                    "stopping": False,
                    "lease": False,
                    "auto_start": False,
                    "run_id": self._run_id,
                    "command": None,
                    "status": "本标签页不是当前控制页",
                    "completed": self._completed,
                }
            is_course_detail = bool(payload.get("is_course_detail"))
            auto_start = bool(self.ctx.settings.get("auto_start_on_course", False))
            if (
                not self._active
                and not self._stop_pending
                and auto_start
                and is_course_detail
                and has_content
                and page_url
                and page_url != self._auto_started_url
            ):
                self._auto_started_url = page_url
                self._active = True
                self._running = True
                self._run_id = uuid.uuid4().hex
                self._target_tab_id = tab_id
                self._lease_client = ""
                self._lease_seen = 0.0
                self._activated_at = now
                self._commands.clear()
                self._commands.append({"action": "start", "run_id": self._run_id})
                self._state = "running"
                self._message = f"检测到课程页，自动开始（标签页 {tab_id or '未知'}）"
                self._completed = 0
                self._answered = 0
                self._skipped = 0
                self._errors = 0
                self._touch()
                self.ctx.log("info", "检测到课程页，按设置自动开始")

            if self._active:
                if self._lease_client == client_id:
                    self._lease_seen = now
                elif not self._lease_client:
                    preferred = self._preferred_publish_client(now)
                    publish_shell = "publishpc_default" in page_url
                    # Give the ipublish content frame a moment to claim the
                    # lease before the shell page takes it and stops safely.
                    if publish_shell and not preferred and now - self._activated_at < 3.0:
                        self._message = "检测到发布页，等待内容帧接管…"
                    else:
                        self._lease_client = preferred or client_id
                        self._lease_seen = now
                elif now - self._lease_seen > 10:
                    if has_content or self._commands:
                        self._lease_client = client_id
                        self._lease_seen = now
            lease = bool(client_id and self._lease_client == client_id)
            command = None
            if lease and self._commands:
                command = self._commands.popleft()
            response = {
                "active": self._active,
                "desired_running": bool(self._active and lease),
                "stopping": False,
                "lease": lease,
                "auto_start": bool(self._active and lease),
                "run_id": self._run_id,
                "command": command,
                "status": self._message,
                "completed": self._completed,
                "settings": self.ctx.settings.all(),
            }
        return response

    def _start_from_agent(self, payload: dict[str, Any]) -> dict[str, Any]:
        tab_id = str(payload.get("__tab_id", "") or "")
        self._activate(tab_id)
        return self.status()

    def _stop_from_agent(self, _payload: dict[str, Any]) -> dict[str, Any]:
        self.stop()
        return self.status()

    def _stopped_report(self, payload: dict[str, Any]) -> dict[str, Any]:
        """The page agent confirms it has really stopped running."""
        run_id = str(payload.get("run_id", "") or "")
        with self._lock:
            if not self._stop_pending:
                return {"ok": True, "already": True}
            if run_id and self._run_id and run_id != self._run_id:
                return {"ok": True, "stale": True}
            self._stop_pending = False
            self._state = "idle"
            self._message = "已停止"
            self._touch()
        self.ctx.log("info", "页面已确认停止")
        return {"ok": True}

    def _report(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if payload.get("url"):
                self._page_url = str(payload["url"])[:2048]
            if payload.get("title"):
                self._page_title = str(payload["title"])[:500]
            if payload.get("question_type"):
                self._question_type = str(payload["question_type"])[:40]
            if payload.get("question") is not None:
                self._question = str(payload.get("question", ""))[:12000]
            if isinstance(payload.get("options"), list):
                self._options = [str(item)[:500] for item in payload["options"][:30]]
            if isinstance(payload.get("completed"), int):
                self._completed = max(self._completed, int(payload["completed"]))
                self._answered = self._completed
            status = str(payload.get("status", "") or "")
            if "skipped" in payload:
                self._skipped = max(self._skipped, int(payload.get("skipped") or 0))
            if "errors" in payload:
                self._errors = max(self._errors, int(payload.get("errors") or 0))
            if not self._active:
                # Late callbacks from a stopped run must not revive it.
                self._touch()
                return {"ok": True, "ignored": True}
            if status:
                self._message = status[:500]
            if "running" in payload:
                self._running = bool(payload.get("running"))
            if "等待手动" in status or "等待手动" in self._message:
                self._state = "waiting"
                self._running = False
            elif self._running:
                self._state = "running"
            self._touch()
        return {"ok": True}

    def _log(self, payload: dict[str, Any]) -> dict[str, Any]:
        message = str(payload.get("message", "") or "")[:2000]
        level = str(payload.get("level", "info") or "info")
        if level not in {"debug", "info", "success", "warn", "error"}:
            level = "info"
        if not message:
            return {"ok": True}
        entry = {
            "ts": _now(),
            "level": level,
            "message": message,
            "url": str(payload.get("page_url", "") or self._page_url)[:2048],
            "title": str(payload.get("page_title", "") or self._page_title)[:500],
        }
        with self._lock:
            self._logs.append(entry)
            if self._active and self._state not in {"waiting", "error"}:
                self._message = message[:500]
            self._touch()
        self.ctx.log(level, message, page_url=entry["url"])
        return {"ok": True}

    _COVERAGE_FIELDS = (
        "phase", "seq", "at", "url", "title", "task", "practice", "question",
        "question_type", "classification", "status", "result_type", "answered",
        "duration_ms", "reason", "error", "audio_count", "has_video",
        "has_submit", "has_quiz_shell", "completed", "client_id", "frame",
        "visit", "step_key",
    )

    def _coverage(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Append one page-coverage observation as JSONL for offline analysis."""
        record: dict[str, Any] = {}
        for key in self._COVERAGE_FIELDS:
            if key not in payload:
                continue
            value = payload.get(key)
            if key in {"question", "reason", "error", "status"}:
                value = str(value or "")[:2000]
            elif key == "step_key":
                value = str(value or "")[:4000]
            elif key in {"url", "title"}:
                value = str(value or "")[:2048]
            elif isinstance(value, list):
                value = [str(item)[:500] for item in value[:50]]
            elif isinstance(value, dict):
                value = {
                    str(key)[:80]: str(item)[:500]
                    for key, item in list(value.items())[:50]
                }
            record[key] = value
        if not record.get("phase"):
            record["phase"] = "observed"
        record["ts"] = _now()
        folder = self.ctx.data_dir / "coverage"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{datetime.now():%Y-%m-%d}.jsonl"
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
        with self._lock:
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line)
        return {"ok": True, "path": str(path)}

    def _answer(self, payload: dict[str, Any]) -> dict[str, Any]:
        question = str(payload.get("question", "") or "").strip()
        if not question:
            raise ModuleError("题目为空，无法作答")
        if not self._active:
            raise ModuleError("模块已停止，未生成答案")
        options = payload.get("options") or []
        if not isinstance(options, list):
            options = []
        question_type = str(payload.get("question_type", "choice") or "choice")
        blank_count = int(payload.get("blank_count", 0) or 0)
        context = str(payload.get("context", "") or "")
        # "直接生成"：面板上勾选后，允许模型跳过缺失的视频/材料上下文直接作答，
        # 而不是返回 {"error": "..."} 让整页停下。
        direct = bool(payload.get("direct"))
        if direct:
            context = (
                f"{context}\n\n[直接生成] 用户已确认可以跳过缺失的视频/材料上下文。"
                "请基于题目文字和常识直接给出最可能的答案；"
                "不要输出 error，不要以“缺少上下文/无法确定”为由拒绝，也不要要求补充材料。"
            ).strip()
        prompt = build_prompt(
            {
                "question": question,
                "options": options,
                "question_type": question_type,
                "blank_count": blank_count,
                "context": context,
            }
        )
        llm = self.ctx.require("llm.chat")
        timeout = float(self.ctx.settings.get("answer_timeout", 300) or 300)

        def ask(user_prompt: str, *, force: bool = False) -> tuple[str, str, str]:
            # Reasoning models can spend the whole default 2048-token budget on
            # reasoning for a 20-blank classification task, leaving content
            # empty.  Give fill-in requests enough room for reasoning + answer.
            kwargs: dict[str, Any] = {"temperature": 0.2, "timeout": timeout}
            if question_type in _BLANK_ANSWER_TYPES and blank_count > 0:
                kwargs["max_tokens"] = max(8192, blank_count * 256)
            reply = llm.chat(
                [
                    {
                        "role": "system",
                        "content": "你是英语学习助手。认真阅读题目和材料，给出准确、简洁的答案。",
                    },
                    {"role": "user", "content": user_prompt},
                ],
                **kwargs,
            )
            text = str((reply.message or {}).get("content") or "")
            ai_error = parse_error(text)
            if ai_error and force:
                # 直接生成模式下给模型第二次机会：明确禁止返回 error。
                reply = llm.chat(
                    [
                        {
                            "role": "system",
                            "content": (
                                "你是英语学习助手。用户已授权跳过缺失的上下文，"
                                "直接给出最可能的答案。"
                            ),
                        },
                        {
                            "role": "user",
                            "content": (
                                f"{user_prompt}\n\n再次强调：不要返回 error，"
                                "不要要求补充材料或视频内容；"
                                "请直接给出你认为最可能的答案，并严格按题目要求的格式输出。"
                            ),
                        },
                    ],
                    **kwargs,
                )
                text = str((reply.message or {}).get("content") or "")
                ai_error = parse_error(text)
            if ai_error:
                raise ModuleError(f"AI 缺少上下文，拒绝猜测：{ai_error}")
            parsed, note = parse_answer(text, question_type, blank_count)
            return parsed, note, text

        answer, explanation, raw = ask(prompt, force=direct)
        if self._needs_answer_retry(answer, question_type, blank_count):
            strict_note = (
                f"上一次输出不符合要求。页面恰好有 {blank_count} 个空，"
                f"请只输出 {blank_count} 行答案，每行一个空；不要编号，不要 JSON，不要解释。"
                if question_type in _BLANK_ANSWER_TYPES
                else "上一次输出无法解析。请只返回要求的 JSON 对象。"
            )
            retry_prompt = build_prompt(
                {
                    "question": question,
                    "options": options,
                    "question_type": question_type,
                    "blank_count": blank_count,
                    "context": f"{context}\n\n{strict_note}".strip(),
                }
            )
            answer, explanation, raw = ask(retry_prompt, force=direct)
            if self._needs_answer_retry(answer, question_type, blank_count):
                if question_type in _BLANK_ANSWER_TYPES and blank_count > 0:
                    got = len([line for line in answer.splitlines() if line.strip()])
                    raise ModuleError(
                        f"模型返回 {got} 个填空答案，页面有 {blank_count} 个空，已停止并保留页面。"
                    )
                raise ModuleError("模型未返回可用答案")
        with self._lock:
            if not self._active:
                # The user pressed stop while the model was still thinking.
                raise ModuleError("模块已停止，答案已丢弃")
            self._last_answer = answer[:2000]
            self._question_type = question_type[:40]
            self._question = question[:12000]
            self._touch()
        return {
            "answer": answer,
            "explanation": explanation,
            "raw": raw,
            "question_type": question_type,
        }

    @staticmethod
    def _needs_answer_retry(answer: str, question_type: str, blank_count: int) -> bool:
        if not answer.strip():
            return True
        if question_type in _BLANK_ANSWER_TYPES and blank_count > 0:
            return len([line for line in answer.splitlines() if line.strip()]) != blank_count
        return False

    def _answer_page(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Save an unsupported page and ask the model for a small action plan."""
        url = str(payload.get("url", "") or "")[:2048]
        title = str(payload.get("title", "") or "")[:500]
        reason = str(payload.get("reason", "") or "")[:1000]
        question = str(payload.get("question", "") or "")[:12000]
        text = str(payload.get("text", "") or "")[:12000]
        report_only = bool(payload.get("report_only"))
        force_action = bool(payload.get("force_action")) and not report_only
        elements = payload.get("elements")
        if not isinstance(elements, list):
            elements = []
        elements = [item for item in elements[:100] if isinstance(item, dict)]

        page_path = str(payload.get("page_path", "") or "") or self._save_page(payload)

        if not bool(self.ctx.settings.get("web_fallback", True)):
            return {
                "actions": [],
                "answer": "",
                "explanation": "",
                "page_path": page_path,
                "error": "网页 AI 兜底已关闭",
            }

        lines = [
            "你是给 llmFWL 开发者写页面分析报告的助手。请分析这个 U校园 页面，告诉开发者它是什么页面、DOM 如何组织、为什么自动识别失败、应该怎样适配。",
            f"页面：{title} {url}",
            f"失败原因：{reason}",
            f"当前题目文本：{question or '(未提取到题目文本)'}",
            f"页面文本：\n{text}",
            "可操作元素（只能使用这些 index）：",
            json.dumps(elements, ensure_ascii=False)[:12000],
            "报告要求：用中文 Markdown，写给开发者，不要写给普通用户；必须说明页面类型/交互模型、关键 DOM 结构与 class/selector、控制项（选项/输入/下拉/音频/按钮）、识别失败原因、建议的 Agent 修改点、风险与安全边界。",
            ("这是兼容性报告模式：只分析页面并生成报告，绝对不要执行任何页面操作，actions 必须为空。重点说明页面为什么无法被当前 Agent 识别、DOM 结构、建议新增的适配点。")
            if report_only else
            ("这是用户主动点击的 AI直接作答。页面可能是任意交互页面，"
             "只要存在可点击控件、选项、tab、播放/录音控件或输入控件，"
             "actions 必须至少包含一个最可能正确的安全操作（click/set_value/select），"
             "不能只返回 report 或 actions=[]；不确定时也必须给出最佳猜测。"
             "仍然绝对禁止点击提交、交卷、发布、评分提交等按钮。")
            if force_action else
            "如果无法确定，actions 可以为空，并在 report 中说明。",
            ("同时给出安全操作计划；规则：最多 6 个动作；click 用于按钮/选项/标签；set_value 用于输入框；select 用于下拉框；绝对不能点击提交、交卷、发布、确定提交、评分提交等不可逆按钮；无法确定时 actions 为空。")
            if not report_only else
            "兼容性报告模式不要输出任何 action。",
            "只返回 JSON：",
            '{"report":"给开发者的 Markdown 报告",'
            '"actions":[{"type":"click","index":0,"reason":"..."}],'
            '"answer":"可选答案"}',
        ]
        prompt = "\n\n".join(lines)
        try:
            llm = self.ctx.require("llm.chat")
            result = llm.chat(
                [
                    {"role": "system", "content": "你是网页操作助手，只输出 JSON 操作计划。"},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.1,
                max_tokens=8192,
                timeout=float(self.ctx.settings.get("answer_timeout", 300) or 300),
            )
            raw = str((result.message or {}).get("content") or "")
            if not raw.strip():
                raise ModuleError(
                    "模型只返回推理内容，未返回正文操作计划；请增大模型最大输出或改用 deepseek-chat"
                )
            plan = parse_json_object(raw)
            actions = [] if report_only else self._validate_page_actions(plan.get("actions"), elements)
            answer = str(plan.get("answer", "") or "")[:5000]
            explanation = str(plan.get("explanation", "") or "")[:2000]
            ai_report = str(plan.get("report", "") or "")[:20000]
            if force_action and not actions:
                # Last-resort deterministic action: never leave a forced AI
                # answer as report-only when safe option/input targets exist.
                answer_letter = ""
                match = re.search(r"(?<![A-Za-z])([A-Da-d])(?![A-Za-z])", answer)
                if match:
                    answer_letter = match.group(1).upper()
                candidates = [
                    item for item in elements
                    if item.get("kind") == "clickable"
                    and not re.search(r"提交|交卷|发布|评分", str(item.get("text", "")))
                ]
                option = next(
                    (item for item in candidates
                     if answer_letter and str(item.get("text", "")).strip().upper().startswith(answer_letter)),
                    candidates[0] if candidates else None,
                )
                if option is not None:
                    actions = [{
                        "type": "click",
                        "index": option["index"],
                        "reason": "AI 直接作答：模型未给出动作，选择首个安全选项",
                    }]
            response = {
                "actions": actions,
                "answer": answer,
                "explanation": explanation,
                "ai_report": ai_report,
                "report_only": report_only,
                "page_path": page_path,
                "raw": raw[:4000],
                "model": str((result.message or {}).get("model", "") or ""),
            }
            response["report"] = self._ai_report_text(payload, response)
            response["report_zip"] = self._write_report_zip(payload, response)
            return response
        except Exception as exc:  # noqa: BLE001
            self.ctx.log("warn", f"网页 AI 兜底失败：{exc}")
            response = {
                "actions": [],
                "answer": "",
                "explanation": "",
                "ai_report": "",
                "page_path": page_path,
                "error": str(exc),
            }
            response["report"] = self._ai_report_text(payload, response)
            response["report_zip"] = self._write_report_zip(payload, response)
            return response

    @staticmethod
    def _ai_report_text(payload: dict[str, Any], result: dict[str, Any]) -> str:
        actions = result.get("actions") or []
        lines = [
            "# llmFWL U校园页面分析报告（供开发者）",
            "",
            f"- 页面：{payload.get('title', '')}",
            f"- URL：{payload.get('url', '')}",
            f"- 失败原因：{payload.get('reason', '')}",
            f"- 当前题目：{payload.get('question', '')}",
            "",
            "## 开发者报告",
            "",
            str(result.get("ai_report", "") or result.get("explanation", "") or result.get("error", "") or "（AI 未生成报告）"),
            "",
            "## 可执行操作",
            "",
        ]
        if actions:
            for action in actions:
                lines.append(
                    f"- {action.get('type')} #{action.get('index')}："
                    f"{action.get('value', '') or action.get('reason', '')}"
                )
        else:
            lines.append("（AI 未给出可执行动作）")
        if result.get("answer"):
            lines += ["", "## AI 建议答案", "", str(result["answer"])]
        if result.get("error"):
            lines += ["", "## 错误", "", str(result["error"])]
        return "\n".join(lines).strip() + "\n"

    def _write_report_zip(self, payload: dict[str, Any], result: dict[str, Any]) -> str:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        url = str(payload.get("url", "") or "")
        digest = hashlib.sha1((url + str(payload.get("html", ""))[:2000]).encode("utf-8", "replace")).hexdigest()[:10]
        folder = self.ctx.data_dir / "reports"
        folder.mkdir(parents=True, exist_ok=True)
        title = str(payload.get("title", "") or "未识别页面")
        title = re.sub(r"[\\/:*?\"<>|\s]+", "_", title).strip("_")[:32] or "未识别页面"
        reason = str(payload.get("reason", "") or "")
        reason = re.sub(r"[\\/:*?\"<>|\s]+", "_", reason).strip("_")[:16]
        suffix = f"_{reason}" if reason else ""
        target = folder / f"llmFWL_AI报告_{stamp}_{title}{suffix}_{digest[:6]}.zip"
        meta = {
            "saved_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "url": url,
            "title": str(payload.get("title", "") or ""),
            "reason": str(payload.get("reason", "") or ""),
            "question": str(payload.get("question", "") or ""),
            "question_type": str(payload.get("question_type", "") or "unsupported"),
            "text": str(payload.get("text", "") or ""),
            "elements": payload.get("elements") if isinstance(payload.get("elements"), list) else [],
        }
        try:
            with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("page.html", str(payload.get("html", "") or "")[:2_000_000])
                archive.writestr("meta.json", json.dumps(meta, ensure_ascii=False, indent=2))
                archive.writestr("ai.json", json.dumps(result, ensure_ascii=False, indent=2))
                archive.writestr("report.md", self._ai_report_text(payload, result))
            self.ctx.log("info", f"已生成 AI 报告 zip：{target}")
            return str(target)
        except OSError as exc:
            self.ctx.log("warn", f"生成 AI 报告 zip 失败：{exc}")
            return ""

    @staticmethod
    def _validate_page_actions(
        raw_actions: Any, elements: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        if not isinstance(raw_actions, list):
            return []
        by_index = {
            int(item.get("index")): item
            for item in elements
            if str(item.get("index", "")).isdigit()
        }
        submit_words = ("提交", "交卷", "发布", "评分提交", "确定提交", "保存并提交")
        actions: list[dict[str, Any]] = []
        for item in raw_actions[:6]:
            if not isinstance(item, dict):
                continue
            kind = str(item.get("type", "") or "")
            try:
                index = int(item.get("index"))
            except (TypeError, ValueError):
                continue
            target = by_index.get(index)
            if target is None:
                continue
            label = " ".join(
                str(target.get(key, "") or "") for key in ("text", "aria", "placeholder", "value")
            )
            if kind == "click" and any(word in label for word in submit_words):
                continue
            if kind not in {"click", "set_value", "select"}:
                continue
            action: dict[str, Any] = {
                "type": kind,
                "index": index,
                "reason": str(item.get("reason", "") or "")[:300],
            }
            if kind in {"set_value", "select"}:
                action["value"] = str(item.get("value", "") or "")[:5000]
            actions.append(action)
        return actions

    def _save_page_endpoint(self, payload: dict[str, Any]) -> dict[str, Any]:
        page_path = self._save_page(payload)
        if not page_path:
            raise ModuleError("保存页面失败")
        return {"page_path": page_path}

    def _save_page(self, payload: dict[str, Any]) -> str:
        url = str(payload.get("url", "") or "")[:2048]
        title = str(payload.get("title", "") or "")[:500]
        reason = str(payload.get("reason", "") or "")[:1000]
        question = str(payload.get("question", "") or "")[:12000]
        question_type = str(payload.get("question_type", "") or "unsupported")[:40]
        html = str(payload.get("html", "") or "")
        text = str(payload.get("text", "") or "")[:12000]
        elements = payload.get("elements")
        if not isinstance(elements, list):
            elements = []
        elements = [item for item in elements[:100] if isinstance(item, dict)]
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        digest = hashlib.sha1((url + text[:2000]).encode("utf-8", "replace")).hexdigest()[:10]
        folder = self.ctx.data_dir / "unsupported_pages"
        folder.mkdir(parents=True, exist_ok=True)
        base = folder / f"{stamp}-{digest}"
        html_path = base.with_suffix(".html")
        meta_path = base.with_suffix(".json")
        try:
            html_path.write_text(html[:2_000_000], encoding="utf-8")
            meta_path.write_text(
                json.dumps(
                    {
                        "saved_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                        "url": url,
                        "title": title,
                        "reason": reason,
                        "question_type": question_type,
                        "question": question,
                        "text": text,
                        "elements": elements,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            path = str(html_path)
            self.ctx.log("warn", f"已保存不支持的页面：{path}")
            return path
        except OSError as exc:
            self.ctx.log("warn", f"保存不支持页面失败：{exc}")
            return ""

    def _transcribe(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not self._active:
            raise ModuleError("模块已停止，未转写音频")
        encoded = str(payload.get("audio_base64", "") or "")
        if not encoded:
            raise ModuleError("缺少 audio_base64")
        if len(encoded) > 40_000_000:
            raise ModuleError("音频过大")
        audio = base64.b64decode(encoded, validate=True)
        filename = str(payload.get("filename", "audio.wav") or "audio.wav")
        language = (
            str(payload.get("language", "") or self.ctx.settings.get("asr_language", "") or "")
            or None
        )
        asr = self.ctx.require("media.asr")
        transcript = asr.transcribe(audio, filename=filename, language=language)
        return {
            "text": transcript.text,
            "language": transcript.language,
            "duration": transcript.duration,
        }

    def _transcribe_url(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not self._active:
            raise ModuleError("模块已停止，未转写音频")
        url = str(payload.get("url", "") or "").strip()
        if not url.startswith(("http://", "https://")):
            raise ModuleError("只支持 http(s) 音频 URL")
        with self._lock:
            cached = self._transcript_cache.get(url)
        if cached is not None:
            return {**cached, "cached": True}
        referer = str(payload.get("referer", "") or "") or None
        headers = {"Referer": referer} if referer else {}
        timeout = float(self.ctx.settings.get("transcribe_timeout", 600) or 600)
        data = self.ctx.download(url, headers=headers, timeout=timeout)
        suffix = Path(unquote(urlparse(url).path)).suffix.lower()
        if suffix not in {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".webm", ".mp4"}:
            suffix = ".mp3"
        language = str(self.ctx.settings.get("asr_language", "") or "") or None
        asr = self.ctx.require("media.asr")
        transcript = asr.transcribe(data, filename=f"audio{suffix}", language=language)
        result = {
            "text": transcript.text,
            "language": transcript.language,
            "duration": transcript.duration,
        }
        with self._lock:
            if len(self._transcript_cache) > 50:
                self._transcript_cache.pop(next(iter(self._transcript_cache)))
            self._transcript_cache[url] = result
        return {**result, "cached": False}

    def _listen(self, _payload: dict[str, Any]) -> dict[str, Any]:
        raise ModuleError("系统录音未启用；请让页面提供音频 URL，或手动完成听力题")

    @staticmethod
    def _to_mp3(data: bytes) -> bytes:
        """Convert TTS WAV/other audio to MP3 for U校园 upload controls."""
        executable = shutil.which("ffmpeg") or ""
        if not executable:
            try:
                import imageio_ffmpeg
                executable = imageio_ffmpeg.get_ffmpeg_exe()
            except Exception:
                executable = ""
        if not executable:
            raise ModuleError("需要 ffmpeg 或 imageio-ffmpeg 把音频转换为 MP3")
        try:
            completed = subprocess.run(
                [
                    executable,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    "pipe:0",
                    "-f",
                    "mp3",
                    "-codec:a",
                    "libmp3lame",
                    "-b:a",
                    "128k",
                    "pipe:1",
                ],
                input=data,
                capture_output=True,
                check=False,
                timeout=60,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ModuleError(f"音频转 MP3 失败：{exc}") from exc
        if completed.returncode != 0 or not completed.stdout:
            detail = (completed.stderr or b"").decode("utf-8", "replace")[-500:]
            raise ModuleError(f"音频转 MP3 失败：{detail or 'ffmpeg 无输出'}")
        return completed.stdout

    def _tts(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not self._active:
            raise ModuleError("模块已停止，未合成语音")
        text = str(payload.get("text", "") or "").strip()
        if not text:
            raise ModuleError("TTS 文本为空")
        voice = (
            str(payload.get("voice", "") or self.ctx.settings.get("tts_voice", "") or "") or None
        )
        language = str(payload.get("language", "") or "") or None
        output_format = str(
            payload.get("output_format", "") or self.ctx.settings.get("tts_format", "mp3") or "mp3"
        )
        tts = self.ctx.require("media.tts")
        result = tts.synthesize(text, voice=voice, language=language, output_format=output_format)
        data = result.data
        mime = result.mime
        ext = result.ext
        if output_format.lower() == "mp3" and ext.lower() != "mp3":
            data = self._to_mp3(data)
            mime = "audio/mpeg"
            ext = "mp3"
        if len(data) > 20_000_000:
            raise ModuleError("生成的音频过大")
        return {
            "audio_base64": base64.b64encode(data).decode("ascii"),
            "mime": mime,
            "ext": ext,
            "duration": result.duration,
        }

    def _unrecognized(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if not self._active:
                return {"ok": True, "ignored": True}
        entry = {
            "ts": _now(),
            "url": str(payload.get("url", "") or self._page_url)[:2048],
            "title": str(payload.get("title", "") or self._page_title)[:500],
            "question": str(payload.get("question", "") or "")[:12000],
            "reason": str(payload.get("reason", "") or "")[:1000],
            "type": str(payload.get("question_type", "") or "")[:40],
        }
        path = self.ctx.data_dir / "unrecognized.log"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass
        with self._lock:
            self._errors += 1
            self._active = False
            self._running = False
            self._state = "error"
            self._message = f"无法继续：{entry['reason'] or '无法识别题目'}"
            self._touch()
        self.ctx.log("error", self._message, page_url=entry["url"])
        return {"ok": True}

    def _finish(self, payload: dict[str, Any]) -> dict[str, Any]:
        reason = str(payload.get("reason", "") or "").strip()
        with self._lock:
            if not self._active:
                # finish() arrives from the page's finally block; after a stop
                # it must not overwrite the "已停止" state.
                return {"ok": True, "ignored": True}
            self._active = False
            self._running = False
            waiting = any(word in reason for word in ("等待手动", "提交", "发布"))
            if waiting:
                self._state = "waiting"
            elif "失败" in reason or "无法" in reason:
                self._state = "error"
            else:
                self._state = "idle"
            self._message = reason[:500] or "自动学习已结束"
            self._touch()
        self.ctx.log("info", self._message)
        return {"ok": True}

    def _release(self, payload: dict[str, Any]) -> dict[str, Any]:
        client_id = str(payload.get("client_id", "") or "")
        with self._lock:
            if not client_id or client_id == self._lease_client:
                self._lease_client = ""
                self._lease_seen = 0.0
        return {"ok": True}

    # -- helpers -----------------------------------------------------------
    def _touch(self) -> None:
        self._updated_at = _now()

    def _set_error(self, message: str) -> None:
        with self._lock:
            self._running = False
            self._state = "error"
            self._message = message
            self._errors += 1
            self._touch()


def setup(api: ModuleContext) -> None:
    api.register_module(UcampusModule(api))
