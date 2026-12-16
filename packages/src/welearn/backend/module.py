# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""WE Learn module: page-agent session, safe automation state and LLM answers."""

from __future__ import annotations

import base64
import json
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from freeocs.agent_state import AgentStateError, AgentStateStore
from freeocs.sdk import Module, ModuleContext, ModuleError

STORAGE_FORMAT = "freeocs.welearn.agent-state"
STORAGE_VERSION = 1
STORAGE_LIMIT = 1024 * 1024
LEASE_TIMEOUT = 10.0
# How long "正在停止…" is shown while waiting for the page agent's ack.
STOP_ACK_TIMEOUT = 12.0
QUESTION_TYPES = {"single", "multiple", "judge", "fill", "short"}


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _is_sflep_host(host: str) -> bool:
    host = host.lower()
    return host == "sflep.com" or host.endswith(".sflep.com")


def _allowed_page_url(value: Any) -> str:
    url = str(value or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or not _is_sflep_host(
        parsed.hostname
    ):
        raise ModuleError("请求必须来自 WE Learn 网页")
    return url[:2048]


def _count(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _parse_answers(reply: str) -> list[str]:
    text = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", reply, flags=re.IGNORECASE)
    decoder = json.JSONDecoder()
    try:
        parsed: Any = json.loads(text)
    except json.JSONDecodeError:
        parsed = None
        for index, character in enumerate(text):
            if character == "{":
                try:
                    parsed, _ = decoder.raw_decode(text[index:])
                    break
                except json.JSONDecodeError:
                    continue
    if not isinstance(parsed, dict):
        raise ModuleError("模型未返回有效 JSON 答案")
    answers = parsed.get("answers", parsed.get("answer"))
    if isinstance(answers, dict):
        answers = list(answers.values())
    if isinstance(answers, str):
        answers = [answers]
    if not isinstance(answers, list) or not answers:
        raise ModuleError("模型响应缺少非空 answers 数组")
    if any(not isinstance(answer, (str, int, float)) for answer in answers):
        raise ModuleError("模型 answers 必须只包含文本答案")
    normalized = [str(answer).strip() for answer in answers]
    if any(not answer for answer in normalized):
        raise ModuleError("模型返回了空答案")
    return normalized


def _question_prompt(
    question: dict[str, Any],
    *,
    rewrite_subjective: bool = False,
    max_words: int = 120,
) -> str:
    stem = question.get("stem")
    question_type = question.get("type")
    options = question.get("options", [])
    blanks = question.get("blanks", 0)
    material = question.get("material", "")
    if not isinstance(stem, str) or not stem.strip():
        raise ModuleError("question.stem 不能为空")
    if question_type not in QUESTION_TYPES:
        raise ModuleError("不支持的题型")
    if not isinstance(options, list) or len(options) > 100:
        raise ModuleError("question.options 必须是最多 100 项的数组")
    if isinstance(blanks, bool) or not isinstance(blanks, int) or blanks < 0:
        raise ModuleError("question.blanks 必须是非负整数")

    option_lines = []
    for option in options:
        if not isinstance(option, dict):
            raise ModuleError("每个选项必须是 JSON 对象")
        key = str(option.get("key", "")).strip()[:20]
        text = str(option.get("text", "")).strip()[:1200]
        if key or text:
            option_lines.append(f"{key}. {text}".strip(". "))

    type_names = {
        "single": "单选题",
        "multiple": "多选题",
        "judge": "判断题",
        "fill": "填空题",
        "short": "主观题/简答题",
    }
    if question_type in {"single", "multiple", "judge"}:
        answer_rule = "答案必须使用选项 key；单选/判断返回一个 key，多选返回多个 key。"
    elif question_type == "fill":
        answer_rule = (
            f"按空的顺序返回 {blanks} 个答案组成的数组（页面有 {blanks} 个空）。"
            "每个空只填一个单词或短语，保持原句语法和词形；不要编号、引号或句末标点；"
            "若材料中给出词库，必须优先使用词库里的词（必要时按语法改变词形）；"
            "某个空确实无法确定时返回空字符串，不要猜测；数组长度必须与空数一致。"
        )
    else:
        answer_rule = "返回简洁、准确的作答内容，放在 answers 数组中。"

    prompt = [f"题型：{type_names[question_type]}", f"题目：{stem.strip()[:12000]}"]
    if isinstance(material, str) and material.strip():
        prompt.extend(["题目材料：", material.strip()[:12000]])
    if option_lines:
        prompt.extend(["选项：", *option_lines])
    prompt.extend(
        [
            answer_rule,
            '只输出合法 JSON，不要使用 Markdown 或解释，格式为 {"answers":["..."]}。',
        ]
    )
    if rewrite_subjective and question.get("subjective") is True:
        prompt.extend(
            [
                "表达要求：",
                "- 不要照抄原文、参考答案或课件原句；用学生自己的话改写。",
                f"- 答案偏长时主动压缩：只保留 2-4 个关键点，英文不超过 {max_words} 词，"
                f"中文不超过 {max(120, int(max_words * 1.5))} 字；宁可少写，不要堆砌。",
                "- 语气自然，像学生作答；允许少量不影响理解的小瑕疵"
                "（简单连接词、个别冠词/时态不完美），但不要故意写错，也不要改变原意。",
                "- 翻译题保留原意，可以调整语序和用词；写作题只写核心内容，不要模板化长文。",
            ]
        )
    return "\n".join(prompt)


class WelearnModule(Module):
    id = "welearn"
    name = "WE Learn"

    def __init__(self, ctx: ModuleContext) -> None:
        super().__init__(ctx)
        self._lock = threading.RLock()
        self._active = False
        self._running = False
        self._revision = 0
        self._lease_client = ""
        self._lease_tab_id = ""
        self._lease_frame = ""
        self._lease_seen = 0.0
        self._target_tab_id = ""
        self._page_url = ""
        self._page_title = ""
        self._page_mode = ""
        self._question_type = ""
        self._question = ""
        self._options: list[str] = []
        self._last_answer = ""
        self._last_click: dict[str, Any] = {}
        self._message = "等待 WE Learn 页面"
        self._state = "idle"
        self._updated_at = _now()
        self._answered = 0
        self._filled = 0
        self._errors = 0
        self._agent_last_seen = 0.0
        self._agent_state = AgentStateStore(
            ctx.data_dir / "agent-state.json",
            label="WE Learn",
            format_id=STORAGE_FORMAT,
            version=STORAGE_VERSION,
            limit=STORAGE_LIMIT,
        )
        self._storage_path = self._agent_state.path
        self._transcript_cache: dict[str, dict[str, Any]] = {}
        self._stopped_at = 0.0

    # -- lifecycle ---------------------------------------------------------
    def start(self) -> None:
        target_tab_id = self._choose_target_tab()
        with self._lock:
            self._active = True
            self._running = True
            self._revision += 1
            self._target_tab_id = target_tab_id
            self._lease_client = ""
            self._lease_tab_id = ""
            self._lease_frame = ""
            self._lease_seen = 0.0
            self._answered = 0
            self._filled = 0
            self._errors = 0
            self._last_answer = ""
            self._state = "running"
            self._message = (
                "等待当前 WE Learn 标签页连接" if target_tab_id else "等待 WE Learn 页面连接"
            )
            self._touch()
        self.ctx.log("info", f"已请求开始 WE Learn 自动化（目标标签页 {target_tab_id or '自动'}）")

    def stop(self) -> None:
        with self._lock:
            was_active = self._active
            self._active = False
            self._running = False
            self._revision += 1
            self._lease_client = ""
            self._lease_tab_id = ""
            self._lease_frame = ""
            self._lease_seen = 0.0
            self._stopped_at = time.time()
            self._state = "stopping" if was_active else "idle"
            self._message = "正在停止…" if was_active else "已停止"
            self._touch()
        self.ctx.log("info", "WE Learn 自动化已停止")

    def status(self) -> dict[str, Any]:
        with self._lock:
            if self._state == "stopping" and time.time() - self._stopped_at > STOP_ACK_TIMEOUT:
                self._state = "idle"
                self._message = "已停止"
            connected = time.time() - self._agent_last_seen < 10
            return {
                "running": self._running,
                "state": self._state,
                "message": self._message,
                "progress": {
                    "current": self._filled,
                    "total": 0,
                    "label": "已填写" if self._filled else "",
                },
                "stats": {
                    "filled": self._filled,
                    "answered": self._answered,
                    "errors": self._errors,
                },
                "updated_at": self._updated_at,
                "extra": {
                    "connected": connected,
                    "active": self._active,
                    "stopping": self._state == "stopping",
                    "page_url": self._page_url,
                    "page_title": self._page_title,
                    "page_mode": self._page_mode,
                    "question_type": self._question_type,
                    "question": self._question[:500],
                    "options": list(self._options[:10]),
                    "last_answer": self._last_answer,
                    "last_click": dict(self._last_click),
                    "target_tab_id": self._target_tab_id,
                    "auto_submit": bool(self.ctx.settings.get("auto_submit", False)),
                    "fill_direct": bool(self.ctx.settings.get("fill_direct", False)),
                    "prefer_official_key": bool(
                        self.ctx.settings.get("prefer_official_key", True)
                    ),
                },
            }

    def actions(self) -> list[dict[str, Any]]:
        return [{"id": "read", "label": "读取当前页", "style": "default"}]

    def invoke(self, action: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        if action == "set-auto-submit":
            value = bool((payload or {}).get("value"))
            try:
                self.ctx.settings.set("auto_submit", value)
            except Exception as exc:  # noqa: BLE001
                raise ModuleError(f"无法保存自动提交设置：{exc}") from exc
            with self._lock:
                self._message = "自动提交已开启" if value else "自动提交已关闭"
                self._touch()
            return {"ok": True, "auto_submit": value}
        if action == "set-fill-direct":
            value = bool((payload or {}).get("value"))
            try:
                self.ctx.settings.set("fill_direct", value)
            except Exception as exc:  # noqa: BLE001
                raise ModuleError(f"无法保存填空填写设置：{exc}") from exc
            with self._lock:
                self._message = "填空题直接填写已开启" if value else "填空题直接填写已关闭"
                self._touch()
            return {"ok": True, "fill_direct": value}
        if action == "read":
            with self._lock:
                if not self._active:
                    return {"ok": False, "message": "请先开始，并确保 WE Learn 网页已连接"}
                self._message = "已请求读取当前页面"
                self._touch()
            return {"ok": True, "message": "页面 Agent 将在下次心跳时更新页面状态"}
        raise ModuleError(f"未知动作：{action}")

    def on_settings_changed(self, values: dict[str, Any]) -> None:
        with self._lock:
            if self._active:
                self._message = "WE Learn 设置已更新"
                self._touch()

    # -- page agent --------------------------------------------------------
    def _set_option(self, payload: dict[str, Any]) -> dict[str, Any]:
        key = str(payload.get("key", "") or "")
        if key not in {"auto_submit", "fill_direct", "auto_advance", "auto_speak"}:
            raise ModuleError(f"不支持的设置项：{key}")
        value = bool(payload.get("value"))
        try:
            self.ctx.settings.set(key, value)
        except Exception as exc:  # noqa: BLE001
            raise ModuleError(f"无法保存设置：{exc}") from exc
        labels = {
            "auto_submit": "自动提交",
            "fill_direct": "填空直接填写",
            "auto_advance": "自动进入下一节",
            "auto_speak": "口语自动合成",
        }
        with self._lock:
            self._message = f"{labels.get(key, key)}{'已开启' if value else '已关闭'}"
            self._touch()
        return {"ok": True, "key": key, "value": value, "message": self._message}

    def handle_agent_request(self, method: str, payload: dict[str, Any]) -> Any:
        handlers = {
            "poll": self._poll,
            "event": self._event,
            "answer": self._answer,
            "transcribe": self._transcribe,
            "transcribe-url": self._transcribe_url,
            "tts": self._tts,
            "start": lambda _payload: (self.start(), self.status())[1],
            "stop": lambda _payload: (self.stop(), self.status())[1],
            "set-option": self._set_option,
            "storage-load": self._storage_load,
            "storage-save": self._storage_save,
            "navigate": self._navigate,
            "state": lambda _payload: self.status(),
        }
        handler = handlers.get(method)
        if handler is None:
            raise ModuleError(f"未知 WE Learn 页面接口：{method}")
        return handler(payload or {})

    def _choose_target_tab(self) -> str:
        web = self.ctx.web
        if web is None or not getattr(web, "connected", False):
            return ""
        try:
            tabs = web.list_tabs()
        except Exception as exc:  # noqa: BLE001
            self.ctx.log("warn", f"读取浏览器标签页失败：{exc}")
            return ""
        candidates = [tab for tab in tabs if self._is_welearn_url(str(tab.get("url", "")))]
        if not candidates:
            return ""
        active = [tab for tab in candidates if tab.get("active")]
        chosen = active[0] if active else candidates[0]
        tab_id = str(chosen.get("id", "") or "")
        if tab_id:
            try:
                web.set_target(tab_id)
            except Exception as exc:  # noqa: BLE001
                self.ctx.log("warn", f"绑定 WE Learn 标签页失败：{exc}")
        return tab_id

    @staticmethod
    def _is_welearn_url(url: str) -> bool:
        try:
            host = urlparse(url).hostname or ""
        except ValueError:
            return False
        return _is_sflep_host(host)

    def _poll(self, payload: dict[str, Any]) -> dict[str, Any]:
        page_url = _allowed_page_url(payload.get("url"))
        client_id = str(payload.get("client_id", "") or "")
        tab_id = str(payload.get("__tab_id", "") or "")
        if not client_id or len(client_id) > 100:
            raise ModuleError("页面 Agent client_id 无效")
        now = time.time()
        has_content = bool(payload.get("has_content"))
        frame = str(payload.get("frame", "") or "")
        with self._lock:
            if self._active and self._target_tab_id and tab_id != self._target_tab_id:
                return self._poll_response(lease=False)
            same_tab = bool(tab_id and tab_id == self._lease_tab_id)
            lease_expired = now - self._lease_seen > LEASE_TIMEOUT
            # A content frame (the courseware iframe) always wins over the
            # shell page, which matches sflep.com but has no questions.
            take_over = bool(
                has_content
                and frame == "child"
                and self._lease_frame == "top"
                and self._lease_client != client_id
            )
            if self._active and (
                self._lease_client == client_id
                or not self._lease_client
                or lease_expired
                or take_over
            ):
                if has_content or same_tab or self._lease_client == client_id:
                    self._lease_client = client_id
                    self._lease_tab_id = tab_id
                    self._lease_frame = frame
                    self._lease_seen = now
            lease = bool(self._active and self._lease_client == client_id)
            if lease or not self._active:
                self._agent_last_seen = now
                self._page_url = page_url
                self._page_title = str(payload.get("title", "") or "")[:500]
                self._page_mode = str(payload.get("mode", "") or "")[:40]
            if lease and self._state == "running":
                self._message = f"已连接 WE Learn 页面（{self._page_mode or '页面'}）"
                self._touch()
            return self._poll_response(lease=lease)

    def _poll_response(self, *, lease: bool) -> dict[str, Any]:
        settings = self.ctx.settings.all()
        return {
            "active": self._active,
            "desired_running": self._active and lease,
            "stopping": self._state == "stopping",
            "revision": self._revision,
            "lease": lease,
            "status": self._message,
            "fill_interval_ms": int(settings.get("fill_interval_ms", 600)),
            "fill_direct": bool(settings.get("fill_direct", False)),
            "auto_submit": bool(settings.get("auto_submit", False)),
            "auto_enter_task": bool(settings.get("auto_enter_task", True)),
            "auto_advance": bool(settings.get("auto_advance", True)),
            "prefer_official_key": bool(settings.get("prefer_official_key", True)),
            "generic_fallback": bool(settings.get("generic_fallback", True)),
            "max_questions": int(settings.get("max_questions", 120)),
            "log_questions": bool(settings.get("log_questions", False)),
            "settings": settings,
        }

    def _event(self, payload: dict[str, Any]) -> dict[str, Any]:
        event_type = str(payload.get("type", "") or "")
        agent_id = str(payload.get("agent_id", "") or "")
        if not agent_id or len(agent_id) > 100:
            raise ModuleError("页面 Agent ID 无效")
        tab_id = str(payload.get("__tab_id", "") or "")
        with self._lock:
            if (
                event_type != "log"
                and self._active
                and (
                    agent_id != self._lease_client
                    or tab_id != self._lease_tab_id
                    or time.time() - self._lease_seen > LEASE_TIMEOUT
                )
            ):
                raise ModuleError("当前页面没有 WE Learn 自动化控制权")
            self._agent_last_seen = time.time()
            if event_type == "log":
                message = str(payload.get("message", "") or "").strip()[:1000]
                if message:
                    self.ctx.log(
                        "error" if payload.get("is_error") else "info",
                        message,
                        page_url=self._page_url,
                    )
            elif event_type in {"status", "page"}:
                status = payload.get("status", {})
                if not isinstance(status, dict):
                    raise ModuleError("status 必须是对象")
                if status.get("url"):
                    self._page_url = _allowed_page_url(status.get("url"))
                if status.get("title"):
                    self._page_title = str(status["title"])[:500]
                if status.get("mode"):
                    self._page_mode = str(status["mode"])[:40]
                if "running" in status:
                    self._running = bool(status.get("running")) and self._active
                metrics = status.get("metrics") or {}
                if isinstance(metrics, dict):
                    self._answered = max(self._answered, _count(metrics.get("questionsAnswered")))
                    self._filled = max(self._filled, _count(metrics.get("filled")))
                    self._errors = max(self._errors, _count(metrics.get("errors")))
                self._message = str(status.get("status", "") or self._message)[:500]
                if self._running:
                    self._state = "running"
                elif any(word in self._message for word in ("核对", "提交", "等待")):
                    self._state = "waiting"
                self._touch()
            elif event_type == "click":
                label = str(payload.get("label", "") or "").strip()
                if not label:
                    raise ModuleError("click label 不能为空")
                self._last_click = {
                    "label": label[:200],
                    "target": str(payload.get("target", "") or "")[:300],
                    "time": _now(),
                }
                self._touch()
                self.ctx.emit("click", self._last_click, message=f"点击：{label}")
            elif event_type in {"finished", "stopped"}:
                message = str(payload.get("message", "") or "")[:500]
                if not self._active:
                    # Late ack from a run that was already stopped.
                    if self._state == "stopping":
                        self._state = "idle"
                        self._message = "已停止"
                        self._touch()
                    return {"ok": True, "ignored": True}
                self._active = False
                self._running = False
                waiting = any(word in message for word in ("提交", "等待手动", "人工", "核对"))
                self._state = "waiting" if waiting else "idle"
                self._message = message or "WE Learn 任务已完成"
                self._revision += 1
                self._touch()
            else:
                raise ModuleError(f"不支持的 Agent 事件：{event_type}")
        return {"ok": True}

    def _answer(self, payload: dict[str, Any]) -> dict[str, Any]:
        page_url = _allowed_page_url(payload.get("url") or self._page_url)
        agent_id = str(payload.get("agent_id", "") or "")
        tab_id = str(payload.get("__tab_id", "") or "")
        question = payload.get("question")
        if not isinstance(question, dict):
            raise ModuleError("请求必须包含 question 对象")
        with self._lock:
            if (
                not self._active
                or not agent_id
                or agent_id != self._lease_client
                or tab_id != self._lease_tab_id
                or time.time() - self._lease_seen > LEASE_TIMEOUT
            ):
                raise ModuleError("当前页面没有 WE Learn 自动化控制权")
            if self._target_tab_id and tab_id != self._target_tab_id:
                raise ModuleError("当前标签页不是目标 WE Learn 页面")
            self._lease_seen = time.time()
        rewrite_subjective = bool(self.ctx.settings.get("subjective_rewrite", True))
        max_words = int(self.ctx.settings.get("subjective_max_words", 120) or 120)
        prompt = _question_prompt(
            question,
            rewrite_subjective=rewrite_subjective,
            max_words=max_words,
        )
        llm = self.ctx.require("llm.chat")
        timeout = float(self.ctx.settings.get("answer_timeout", 180) or 180)
        started = time.perf_counter()
        system = "你是严谨的课程学习助手。按题目要求作答，优先使用题目材料，不编造信息。"
        result = llm.chat(
            [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            temperature=float(self.ctx.settings.get("answer_temperature", 0.2)),
            timeout=timeout,
        )
        raw = str((result.message or {}).get("content") or "")
        if not raw.strip():
            raise ModuleError("模型服务没有返回文本答案")
        try:
            answers = _parse_answers(raw)
        except ModuleError:
            retry_prompt = (
                prompt
                + '\n上一次输出格式无效。请重新作答，只输出 {"answers":["答案"]} 这一种 JSON 格式。'
            )
            result = llm.chat(
                [
                    {"role": "system", "content": system},
                    {"role": "user", "content": retry_prompt},
                ],
                temperature=float(self.ctx.settings.get("answer_temperature", 0.2)),
                timeout=timeout,
            )
            raw = str((result.message or {}).get("content") or "")
            answers = _parse_answers(raw)
        with self._lock:
            self._page_url = page_url
            self._question_type = str(question.get("type", ""))[:40]
            self._question = str(question.get("stem", ""))[:12000]
            self._options = [
                str(item.get("key", "")) + ". " + str(item.get("text", ""))
                for item in question.get("options", [])
                if isinstance(item, dict)
            ][:30]
            self._last_answer = ", ".join(answers)[:2000]
            self._answered += 1
            self._message = f"已生成答案：{self._question_type}"
            self._touch()
        self.ctx.emit(
            "answer",
            {
                "question_type": self._question_type,
                "question": self._question[:1000],
                "answers": answers,
                "latency_ms": round((time.perf_counter() - started) * 1000),
            },
            message="已生成 WE Learn 答案",
        )
        return {
            "answers": answers,
            "latency_ms": round((time.perf_counter() - started) * 1000),
        }

    # -- media -------------------------------------------------------------
    def _transcribe(self, payload: dict[str, Any]) -> dict[str, Any]:
        encoded = str(payload.get("audio_base64", "") or "")
        if not encoded:
            raise ModuleError("缺少 audio_base64")
        if len(encoded) > 40_000_000:
            raise ModuleError("音频过大")
        try:
            audio = base64.b64decode(encoded, validate=True)
        except (ValueError, TypeError) as exc:
            raise ModuleError("audio_base64 不是合法 base64") from exc
        asr = self.ctx.optional("media.asr")
        if asr is None:
            raise ModuleError("没有可用的语音转写能力，请先安装 ASR 插件")
        language = (
            str(payload.get("language", "") or self.ctx.settings.get("asr_language", "") or "")
            or None
        )
        filename = str(payload.get("filename", "audio.webm") or "audio.webm")
        result = asr.transcribe(audio, filename=filename, language=language)
        return {
            "text": result.text,
            "language": result.language,
            "duration": result.duration,
        }

    def _transcribe_url(self, payload: dict[str, Any]) -> dict[str, Any]:
        url = str(payload.get("url", "") or "").strip()
        if not url.startswith(("http://", "https://")):
            raise ModuleError("只支持 http(s) 音频/视频 URL")
        with self._lock:
            cached = self._transcript_cache.get(url)
        if cached is not None:
            return {**cached, "cached": True}
        asr = self.ctx.optional("media.asr")
        if asr is None:
            raise ModuleError("没有可用的语音转写能力，请先安装 ASR 插件")
        referer = str(payload.get("referer", "") or "") or None
        headers = {"Referer": referer} if referer else {}
        timeout = float(self.ctx.settings.get("transcribe_timeout", 600) or 600)
        try:
            data = self.ctx.download(url, headers=headers, timeout=timeout)
        except ModuleError:
            raise
        except Exception as exc:  # noqa: BLE001 - surface a readable reason
            response = getattr(exc, "response", None)
            status = getattr(response, "status_code", None)
            if status == 404:
                raise ModuleError(
                    "音频地址返回 404（可能需要登录、链接已过期，或该资源只能在页面内播放）"
                ) from exc
            raise ModuleError(f"音频下载失败：{exc}") from exc
        suffix = Path(unquote(urlparse(url).path)).suffix.lower()
        if suffix not in {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".webm", ".mp4"}:
            suffix = ".mp3"
        language = str(self.ctx.settings.get("asr_language", "") or "") or None
        result = asr.transcribe(data, filename=f"audio{suffix}", language=language)
        entry = {
            "text": result.text,
            "language": result.language,
            "duration": result.duration,
        }
        with self._lock:
            if len(self._transcript_cache) > 20:
                self._transcript_cache.pop(next(iter(self._transcript_cache)))
            self._transcript_cache[url] = entry
        return {**entry, "cached": False}

    @staticmethod
    def _to_mp3(data: bytes) -> bytes:
        executable = shutil.which("ffmpeg") or ""
        if not executable:
            try:
                import imageio_ffmpeg

                executable = imageio_ffmpeg.get_ffmpeg_exe()
            except Exception:
                executable = ""
        if not executable:
            raise ModuleError("需要 ffmpeg 或 imageio-ffmpeg 把语音转换为 MP3")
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
                timeout=120,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ModuleError(f"语音转 MP3 失败：{exc}") from exc
        if completed.returncode != 0 or not completed.stdout:
            detail = (completed.stderr or b"").decode("utf-8", "replace")[-300:]
            raise ModuleError(f"语音转 MP3 失败：{detail or 'ffmpeg 无输出'}")
        return completed.stdout

    def _tts(self, payload: dict[str, Any]) -> dict[str, Any]:
        text = str(payload.get("text", "") or "").strip()
        if not text:
            raise ModuleError("TTS 文本为空")
        if len(text) > 4000:
            text = text[:4000]
        tts = self.ctx.optional("media.tts")
        if tts is None:
            raise ModuleError("没有可用的语音合成能力，请先安装 TTS 插件")
        voice = (
            str(payload.get("voice", "") or self.ctx.settings.get("tts_voice", "") or "") or None
        )
        language = str(payload.get("language", "") or "") or None
        output_format = str(
            payload.get("output_format", "")
            or self.ctx.settings.get("tts_format", "mp3")
            or "mp3"
        )
        result = tts.synthesize(
            text, voice=voice, language=language, output_format=output_format
        )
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

    # -- cross-page storage ------------------------------------------------
    def _storage_load(self, _payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return {"data": self._agent_state.load()}
        except AgentStateError as exc:
            raise ModuleError(str(exc)) from exc

    def _storage_save(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = payload.get("data")
        if not isinstance(data, dict):
            raise ModuleError("页面状态 data 必须是对象")
        agent_id = str(payload.get("agent_id", "") or "")
        tab_id = str(payload.get("__tab_id", "") or "")
        with self._lock:
            if self._active and tab_id:
                # 外层页面和课件 iframe 同时存在时会来回切换租约，页面状态是
                # 两者共享的（已处理过哪些页面、悬浮窗位置等），不能因为保存
                # 稍晚到达、租约已经交给另一帧就丢弃。只按标签页归属校验。
                if self._target_tab_id and tab_id != self._target_tab_id:
                    raise ModuleError("当前标签页不是目标 WE Learn 页面")
            if len(agent_id) > 100:
                raise ModuleError("页面 Agent ID 无效")
        try:
            self._agent_state.save(data)
        except AgentStateError as exc:
            raise ModuleError(str(exc)) from exc
        return {"saved": True}

    def _navigate(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Navigate the bound tab (used to return to the course catalog from a child frame).

        The courseware runs in a cross-origin iframe, so it cannot navigate the
        outer StudyCourse page itself; asking the module to do it keeps the
        "skip a finished page → next unfinished task" loop alive.  With
        ``{"catalog": True}`` the module works out the course id from the
        browser's tab URL, because the courseware page itself never carries
        ``cid`` and the iframe cannot read the outer page's address.
        """
        web = self.ctx.web
        if web is None:
            raise ModuleError("浏览器未连接")
        if payload.get("catalog"):
            url = ""
            try:
                tabs = web.list_tabs() or []
            except Exception:  # noqa: BLE001
                tabs = []
            for tab in tabs:
                match = re.search(r"[?&]cid=(\d+)", str(tab.get("url", "") or ""))
                if match:
                    url = (
                        "https://welearn.sflep.com/student/course_Info.aspx?cid="
                        f"{match.group(1)}"
                    )
                    break
            if not url:
                raise ModuleError("找不到课程 cid")
        else:
            url = _allowed_page_url(payload.get("url"))
        if self._target_tab_id:
            try:
                web.set_target(self._target_tab_id)
            except Exception as exc:  # noqa: BLE001
                self.ctx.log("warn", f"绑定 WE Learn 标签页失败：{exc}")
        try:
            result = web.navigate(url)
        except Exception as exc:  # noqa: BLE001
            raise ModuleError(f"浏览器导航失败：{exc}") from exc
        self.ctx.log("info", f"导航到：{url}")
        return {"ok": True, "result": result}

    def _touch(self) -> None:
        self._updated_at = _now()


def setup(api: ModuleContext) -> None:
    api.register_module(WelearnModule(api))
