# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""OneClass module.

The site renders every 精讲 exercise as a server-side page with a global
``info`` object (``type`` selects the recorder) and submits through
``submit()`` on the same URL.  This module keeps the cross-page state machine
(which exercise is next, which run owns the tab, answering through the model)
while ``web/page-agent.js`` owns DOM extraction and filling.

Safety rule: the agent never clicks “完成” unless the user explicitly turns on
``auto_submit``; the default flow fills answers and stops before submission.
"""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from freeocs.sdk import Module, ModuleContext, ModuleError

LEASE_TIMEOUT = 6.0
# A reload/navigation replaces the page agent in the same tab; let the new
# client take over quickly instead of waiting for the full lease timeout.
LEASE_TAKEOVER_AFTER = 2.0
STOP_ACK_TIMEOUT = 12.0
MAX_MATERIAL = 30_000
MAX_QUESTIONS = 80
KINDS = {"choice", "listening", "matching", "cloze", "translation", "writing"}
CHOICE_KINDS = {"choice", "listening", "matching"}


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _is_oneclass_host(host: str) -> bool:
    host = (host or "").lower()
    return host == "oneclass.cn" or host.endswith(".oneclass.cn")


def _allowed_page_url(value: Any) -> str:
    url = str(value or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ModuleError("请求必须来自 OneClass 网页")
    if not _is_oneclass_host(parsed.hostname):
        raise ModuleError("请求必须来自 OneClass 网页")
    return url[:2048]


def _count(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _number(value: Any, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if number == number else default


def _parse_json_payload(reply: str) -> dict[str, Any]:
    text = str(reply or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE)
    decoder = json.JSONDecoder()
    candidates = [text]
    for opener in ("{", "["):
        index = text.find(opener)
        if index > 0:
            candidates.append(text[index:])
    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except json.JSONDecodeError:
            try:
                value, _end = decoder.raw_decode(candidate)
            except json.JSONDecodeError:
                continue
        if isinstance(value, dict):
            return value
        if isinstance(value, list):
            return {"answers": value}
    raise ModuleError("模型没有返回可解析的 JSON")


def _clean_text(value: Any, limit: int) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text[:limit]


def _normalize_questions(task: dict[str, Any]) -> list[dict[str, Any]]:
    raw = task.get("questions") or []
    if not isinstance(raw, list) or not raw:
        raise ModuleError("任务缺少 questions")
    if len(raw) > MAX_QUESTIONS:
        raise ModuleError("题目数量超出限制")
    questions: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            raise ModuleError("questions 必须是对象数组")
        stem = _clean_text(item.get("stem"), 4000)
        options: list[dict[str, str]] = []
        raw_options = item.get("options") or []
        if not isinstance(raw_options, list) or not raw_options:
            raise ModuleError("每道选择题都需要 options")
        if len(raw_options) > 8:
            raise ModuleError("选项数量超出限制")
        for option in raw_options:
            if not isinstance(option, dict):
                raise ModuleError("选项必须是对象")
            key = _clean_text(option.get("key"), 8)
            text = _clean_text(option.get("text"), 2000)
            if not key or not text:
                continue
            options.append({"key": key, "text": text})
        if len(options) < 2:
            raise ModuleError("每道选择题至少需要两个选项")
        questions.append({"stem": stem, "options": options})
    return questions


def _normalize_task(payload: dict[str, Any]) -> dict[str, Any]:
    task = payload.get("task")
    if not isinstance(task, dict):
        raise ModuleError("请求必须包含 task 对象")
    kind = str(task.get("kind") or "").strip()
    if kind not in KINDS:
        raise ModuleError(f"不支持的题型：{kind or 'unknown'}")
    normalized: dict[str, Any] = {
        "kind": kind,
        "title": _clean_text(task.get("title"), 300),
        "material": str(task.get("material") or "")[:MAX_MATERIAL],
    }
    if kind in {"choice", "listening"}:
        normalized["questions"] = _normalize_questions(task)
    if kind == "matching":
        raw_statements = task.get("questions") or []
        if not isinstance(raw_statements, list) or not raw_statements:
            raise ModuleError("段落匹配缺少句子")
        statements: list[dict[str, str]] = []
        for item in raw_statements[:MAX_QUESTIONS]:
            if isinstance(item, dict):
                stem = _clean_text(item.get("stem"), 4000)
            else:
                stem = _clean_text(item, 4000)
            if stem:
                statements.append({"stem": stem})
        if not statements:
            raise ModuleError("段落匹配句子为空")
        normalized["questions"] = statements
        raw_choices = task.get("choices") or []
        if not isinstance(raw_choices, list) or not raw_choices:
            raise ModuleError("段落匹配缺少 choices")
        choices: list[dict[str, str]] = []
        for item in raw_choices[:40]:
            if not isinstance(item, dict):
                continue
            key = _clean_text(item.get("key"), 8)
            text = _clean_text(item.get("text"), 4000)
            if key:
                choices.append({"key": key, "text": text})
        if len(choices) < 2:
            raise ModuleError("段落匹配至少需要两个段落")
        normalized["choices"] = choices
    if kind == "cloze":
        words = task.get("words") or []
        if not isinstance(words, list) or not words:
            raise ModuleError("选词填空缺少词库")
        cleaned = []
        for word in words[:120]:
            value = _clean_text(word, 60)
            if value and value not in cleaned:
                cleaned.append(value)
        if not cleaned:
            raise ModuleError("词库为空")
        normalized["words"] = cleaned
        normalized["blanks"] = max(1, _count(task.get("blanks")))
        if normalized["blanks"] > 60:
            raise ModuleError("空格数量超出限制")
    if kind in {"translation", "writing"}:
        normalized["min_words"] = max(0, _count(task.get("min_words")))
        normalized["max_words"] = max(0, _count(task.get("max_words")))
    return normalized


def _build_messages(task: dict[str, Any]) -> list[dict[str, str]]:
    kind = task["kind"]
    title = task.get("title") or "OneClass 精讲练习"
    material = task.get("material") or ""
    lines = [
        f"你在帮学生完成 OneClass 大学英语精讲练习：{title}。",
        "只输出合法 JSON，不要 Markdown 代码块，不要解释，不要输出 JSON 以外的任何文字。",
    ]
    if kind in {"choice", "listening"}:
        lines += ["", "材料：", material or "（无）"]
        if kind == "listening":
            lines += [
                "说明：以上是听力原文；原文末尾按顺序朗读了各小题的问题。"
                "请结合原文为每题选出正确选项。",
            ]
        lines += ["", "题目："]
        for index, question in enumerate(task["questions"], start=1):
            stem = question["stem"] or "（题干见听力原文末尾）"
            lines.append(f"{index}. {stem}")
            for option in question["options"]:
                lines.append(f"   {option['key']}. {option['text']}")
        lines += [
            "",
            f"要求：共 {len(task['questions'])} 题，每题只能选一个选项。",
            '输出格式：{"answers":["A","B",...]}，数组长度必须与题数一致。',
        ]
    elif kind == "matching":
        lines += ["", "段落："]
        for choice in task["choices"]:
            lines.append(f"[{choice['key']}] {choice['text']}")
        lines += ["", "句子："]
        for index, question in enumerate(task["questions"], start=1):
            lines.append(f"{index}. {question['stem']}")
        keys = "、".join(choice["key"] for choice in task["choices"])
        lines += [
            "",
            f"要求：为每个句子匹配一个段落字母（{keys}），段落可以重复使用。",
            '输出格式：{"answers":["C","A",...]}，数组长度必须与句子数一致。',
        ]
    elif kind == "cloze":
        lines += [
            "",
            "阅读下面的短文，从词库中为每个空选择最合适的单词。",
            "短文（__1__ 表示第 1 个空）：",
            material or "（无）",
            "",
            "词库：" + " / ".join(task["words"]),
            "",
            f"要求：共 {task['blanks']} 个空，每个空只能填词库里的一个单词，"
            "同一个词不能重复使用；按空格顺序返回原形单词。",
            '输出格式：{"answers":["word1","word2",...]}，数组长度必须等于空数。',
        ]
    elif kind == "translation":
        lines += [
            "",
            "把下面的中文段落翻译成英文。",
            "中文：",
            material or "（无）",
            "",
            "要求：译文准确、完整、通顺，符合大学英语四级翻译的表达习惯；"
            "不要照抄拼音，不要附加解释。",
            '输出格式：{"text":"English translation"}。',
        ]
    else:  # writing
        minimum = task.get("min_words") or 0
        maximum = task.get("max_words") or 0
        limit = ""
        if minimum and maximum:
            limit = f"词数必须在 {minimum} 到 {maximum} 词之间。"
        elif minimum:
            limit = f"词数不少于 {minimum} 词。"
        elif maximum:
            limit = f"词数不超过 {maximum} 词。"
        lines += [
            "",
            "题目：",
            material or "（无）",
            "",
            "要求：写一篇结构完整、观点清楚的英语短文。" + limit,
            '输出格式：{"text":"essay"}。',
        ]
    return [
        {
            "role": "system",
            "content": "你是严谨的英语学习助手，按题目要求作答，优先使用题目给出的材料，不编造信息。",
        },
        {"role": "user", "content": "\n".join(lines)},
    ]


def _answer_values(data: dict[str, Any]) -> list[str]:
    raw = data.get("answers")
    if raw is None:
        raw = data.get("answer")
    if isinstance(raw, dict):
        raw = list(raw.values())
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list) or not raw:
        raise ModuleError("模型响应缺少 answers 数组")
    values: list[str] = []
    for item in raw:
        if isinstance(item, bool) or not isinstance(item, (str, int, float)):
            raise ModuleError("answers 必须只包含文本")
        value = str(item).strip()
        if not value:
            raise ModuleError("answers 不能包含空值")
        values.append(value)
    return values


def _validate_answers(task: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    kind = task["kind"]
    if kind in CHOICE_KINDS:
        answers = _answer_values(data)
        questions = task["questions"]
        if len(answers) != len(questions):
            raise ModuleError(
                f"答案数量不符：需要 {len(questions)} 个，实际 {len(answers)} 个"
            )
        allowed = (
            {choice["key"].upper() for choice in task["choices"]}
            if kind == "matching"
            else None
        )
        normalized: list[str] = []
        for index, (answer, question) in enumerate(zip(answers, questions, strict=True)):
            value = answer.strip().upper()
            keys = (
                allowed
                if allowed is not None
                else {option["key"].upper() for option in question["options"]}
            )
            if value not in keys:
                raise ModuleError(f"第 {index + 1} 题答案 {value!r} 不在选项内")
            normalized.append(value)
        return {"answers": normalized}
    if kind == "cloze":
        answers = _answer_values(data)
        if len(answers) != task["blanks"]:
            raise ModuleError(
                f"空格答案数量不符：需要 {task['blanks']} 个，实际 {len(answers)} 个"
            )
        bank = {word.lower(): word for word in task["words"]}
        normalized = []
        used: set[str] = set()
        for index, answer in enumerate(answers):
            key = answer.strip().lower()
            if key not in bank:
                raise ModuleError(f"第 {index + 1} 个空 {answer!r} 不在词库内")
            if key in used:
                raise ModuleError(f"单词 {answer!r} 被重复使用")
            used.add(key)
            normalized.append(bank[key])
        return {"answers": normalized}
    text = data.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ModuleError("模型没有返回 text")
    result = re.sub(r"[ \t]+", " ", text).strip()
    if kind == "writing":
        minimum = task.get("min_words") or 0
        maximum = task.get("max_words") or 0
        words = len(re.findall(r"[A-Za-z0-9'-]+", result))
        if minimum and words < minimum:
            raise ModuleError(f"作文只有 {words} 词，少于要求的 {minimum} 词")
        if maximum and words > maximum:
            raise ModuleError(f"作文有 {words} 词，超过要求的 {maximum} 词")
    return {"text": result}


class OneClassModule(Module):
    id = "oneclass"
    name = "OneClass"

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
        self._exercise_title = ""
        self._question_type = ""
        self._last_answer = ""
        self._message = "等待 OneClass 页面"
        self._state = "idle"
        self._updated_at = _now()
        self._filled = 0
        self._submitted = 0
        self._exercises = 0
        self._errors = 0
        self._agent_last_seen = 0.0
        self._stopped_at = 0.0
        self._next_requested = False
        self._transcripts: dict[str, dict[str, Any]] = {}

    # -- lifecycle ---------------------------------------------------------
    def start(self, *, target_tab_id: str | None = None) -> None:
        if target_tab_id:
            chosen_tab_id = str(target_tab_id).strip()
            web = self.ctx.web
            if chosen_tab_id and web is not None and getattr(web, "connected", False):
                try:
                    web.set_target(chosen_tab_id)
                except Exception as exc:  # noqa: BLE001
                    self.ctx.log("warn", f"绑定 OneClass 标签页失败：{exc}")
        else:
            chosen_tab_id = self._choose_target_tab()
        with self._lock:
            self._active = True
            self._running = True
            self._revision += 1
            self._target_tab_id = chosen_tab_id
            self._lease_client = ""
            self._lease_tab_id = ""
            self._lease_frame = ""
            self._lease_seen = 0.0
            self._filled = 0
            self._submitted = 0
            self._exercises = 0
            self._errors = 0
            self._last_answer = ""
            self._message = (
                "等待当前 OneClass 标签页连接" if chosen_tab_id else "等待 OneClass 页面连接"
            )
            self._state = "running"
            self._touch()
        self.ctx.log(
            "info",
            f"已请求开始 OneClass 自动练习（目标标签页 {chosen_tab_id or '自动'}）",
        )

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
            self._next_requested = False
            self._stopped_at = time.time()
            self._state = "stopping" if was_active else "idle"
            self._message = "正在停止…" if was_active else "已停止"
            self._touch()
        self.ctx.log("info", "OneClass 自动练习已停止")

    def status(self) -> dict[str, Any]:
        with self._lock:
            if self._state == "stopping" and time.time() - self._stopped_at > STOP_ACK_TIMEOUT:
                self._state = "idle"
                self._message = "已停止"
            connected = time.time() - self._agent_last_seen < 10
            settings = self.ctx.settings.all()
            return {
                "running": self._running,
                "state": self._state,
                "message": self._message,
                "progress": {
                    "current": self._exercises,
                    "total": 0,
                    "label": "已完成练习" if self._exercises else "",
                },
                "stats": {
                    "exercises": self._exercises,
                    "filled": self._filled,
                    "submitted": self._submitted,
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
                    "exercise_title": self._exercise_title,
                    "question_type": self._question_type,
                    "last_answer": self._last_answer,
                    "target_tab_id": self._target_tab_id,
                    "auto_submit": bool(settings.get("auto_submit", False)),
                    "auto_advance": bool(settings.get("auto_advance", True)),
                    "auto_next_week": bool(settings.get("auto_next_week", True)),
                    "week_policy": str(settings.get("week_policy", "current")),
                },
            }

    def actions(self) -> list[dict[str, Any]]:
        return [
            {"id": "next", "label": "下一个练习", "style": "default"},
            {"id": "read", "label": "刷新页面状态", "style": "default"},
        ]

    def invoke(self, action: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        if action == "set-auto-submit":
            value = bool(payload.get("value"))
            try:
                self.ctx.settings.set("auto_submit", value)
            except Exception as exc:  # noqa: BLE001
                raise ModuleError(f"无法保存自动提交设置：{exc}") from exc
            with self._lock:
                self._message = "自动提交已开启" if value else "自动提交已关闭"
                self._touch()
            return {"ok": True, "auto_submit": value}
        if action == "set-auto-advance":
            value = bool(payload.get("value"))
            try:
                self.ctx.settings.set("auto_advance", value)
            except Exception as exc:  # noqa: BLE001
                raise ModuleError(f"无法保存自动继续设置：{exc}") from exc
            with self._lock:
                self._message = "提交后自动进入下一题" if value else "提交后不再自动进入下一题"
                self._touch()
            return {"ok": True, "auto_advance": value}
        if action == "next":
            with self._lock:
                if not self._active:
                    return {"ok": False, "message": "请先开始，并确保 OneClass 网页已连接"}
                self._next_requested = True
                self._message = "已请求跳到下一个练习"
                self._touch()
            return {"ok": True, "message": "页面 Agent 将在下次心跳时切换"}
        if action == "read":
            with self._lock:
                if not self._active:
                    return {"ok": False, "message": "请先开始，并确保 OneClass 网页已连接"}
                self._message = "已请求刷新页面状态"
                self._touch()
            return {"ok": True, "message": "页面 Agent 将在下次心跳时更新页面状态"}
        raise ModuleError(f"未知动作：{action}")

    def on_settings_changed(self, values: dict[str, Any]) -> None:
        with self._lock:
            if self._active:
                self._message = "OneClass 设置已更新"
                self._touch()

    # -- page agent --------------------------------------------------------
    def handle_agent_request(self, method: str, payload: dict[str, Any]) -> Any:
        handlers = {
            "poll": self._poll,
            "event": self._event,
            "answer": self._answer,
            "transcribe": self._transcribe,
            "start": self._start_from_agent,
            "stop": lambda _payload: (self.stop(), self.status())[1],
            "next": lambda _payload: self.invoke("next", {}),
            "state": lambda _payload: self.status(),
        }
        handler = handlers.get(method)
        if handler is None:
            raise ModuleError(f"未知 OneClass 页面接口：{method}")
        return handler(payload or {})

    def _start_from_agent(self, payload: dict[str, Any]) -> dict[str, Any]:
        tab_id = str(payload.get("__tab_id", "") or "").strip()
        self.start(target_tab_id=tab_id or None)
        return self.status()

    def _choose_target_tab(self) -> str:
        web = self.ctx.web
        if web is None or not getattr(web, "connected", False):
            return ""
        try:
            tabs = web.list_tabs()
        except Exception as exc:  # noqa: BLE001
            self.ctx.log("warn", f"读取浏览器标签页失败：{exc}")
            return ""
        candidates = [tab for tab in tabs if self._is_oneclass_url(str(tab.get("url", "")))]
        if not candidates:
            return ""
        active = [tab for tab in candidates if tab.get("active")]
        chosen = active[0] if active else candidates[0]
        tab_id = str(chosen.get("id", "") or "")
        if tab_id:
            try:
                web.set_target(tab_id)
            except Exception as exc:  # noqa: BLE001
                self.ctx.log("warn", f"绑定 OneClass 标签页失败：{exc}")
        return tab_id

    @staticmethod
    def _is_oneclass_url(url: str) -> bool:
        try:
            host = urlparse(url).hostname or ""
        except ValueError:
            return False
        return _is_oneclass_host(host)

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
            target_tab = bool(self._target_tab_id and tab_id == self._target_tab_id)
            lease_expired = now - self._lease_seen > LEASE_TIMEOUT
            # A reloaded page in the same tab replaced the old agent; let the
            # fresh client take over after a short grace period.
            takeover = bool(
                has_content
                and same_tab
                and self._lease_client
                and self._lease_client != client_id
                and now - self._lease_seen > LEASE_TAKEOVER_AFTER
            )
            if self._active and (
                self._lease_client == client_id
                or not self._lease_client
                or lease_expired
                or takeover
            ):
                if (
                    has_content
                    or same_tab
                    or self._lease_client == client_id
                    or (not self._lease_client and target_tab)
                ):
                    self._lease_client = client_id
                    self._lease_tab_id = tab_id
                    self._lease_frame = frame
                    self._lease_seen = now
            lease = bool(self._active and self._lease_client == client_id)
            if lease or not self._active or not self._lease_client:
                self._agent_last_seen = now
                self._page_url = page_url
                self._page_title = str(payload.get("title", "") or "")[:500]
                self._page_mode = str(payload.get("mode", "") or "")[:40]
            if (
                lease
                and self._state == "running"
                and (not self._message or self._message.startswith("等待"))
            ):
                self._message = f"已连接 OneClass 页面（{self._page_mode or '页面'}）"
                self._touch()
            response = self._poll_response(lease=lease)
            if lease and self._next_requested:
                self._next_requested = False
                response["command"] = {"action": "next"}
            return response

    def _poll_response(self, *, lease: bool) -> dict[str, Any]:
        settings = self.ctx.settings.all()
        return {
            "active": self._active,
            "desired_running": self._active and lease,
            "stopping": self._state == "stopping",
            "revision": self._revision,
            "lease": lease,
            "status": self._message,
            "auto_enter": bool(settings.get("auto_enter", True)),
            "auto_advance": bool(settings.get("auto_advance", True)),
            "auto_next_week": bool(settings.get("auto_next_week", True)),
            "auto_submit": bool(settings.get("auto_submit", False)),
            "skip_finished": bool(settings.get("skip_finished", True)),
            "week_policy": str(settings.get("week_policy", "current")),
            "prefer_transcript": bool(settings.get("prefer_transcript", True)),
            "asr_fallback": bool(settings.get("asr_fallback", True)),
            "log_questions": bool(settings.get("log_questions", False)),
            "answer_timeout": int(settings.get("answer_timeout", 180) or 180),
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
                raise ModuleError("当前页面没有 OneClass 自动化控制权")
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
                if status.get("exercise_title"):
                    self._exercise_title = str(status["exercise_title"])[:300]
                message = str(status.get("status", "") or "").strip()
                if message:
                    self._message = message[:500]
                if any(word in self._message for word in ("核对", "已填好")):
                    self._state = "waiting"
                elif self._running:
                    self._state = "running"
                elif any(word in self._message for word in ("核对", "完成", "等待")):
                    self._state = "waiting"
                self._touch()
            elif event_type == "filled":
                exercise_id = str(payload.get("exercise_id", "") or "")[:40]
                title = str(payload.get("title", "") or "").strip()[:300]
                kind = str(payload.get("kind", "") or "")[:40]
                count = _count(payload.get("count"))
                self._filled += max(1, count)
                self._exercises += 1
                self._exercise_title = title or self._exercise_title
                self._question_type = kind
                self._last_answer = str(payload.get("answers", "") or "")[:1500]
                self._message = (
                    f"已填好《{title or exercise_id}》，请核对后点击“完成”"
                    if title
                    else "已填好答案，请核对后点击“完成”"
                )
                self._state = "waiting"
                self._touch()
                self.ctx.emit(
                    "filled",
                    {"id": exercise_id, "title": title, "kind": kind, "count": count},
                    message=self._message,
                )
            elif event_type == "submitted":
                self._submitted += 1
                self._state = "running"
                self._message = "已提交，准备进入下一个练习"
                self._touch()
            elif event_type == "week_switch":
                from_week = _count(payload.get("from_week"))
                to_week = _count(payload.get("to_week"))
                self._message = f"第 {from_week + 1} 周已完成，继续第 {to_week + 1} 周"
                self._state = "running"
                self._touch()
                self.ctx.emit(
                    "week_switch",
                    {"from_week": from_week, "to_week": to_week},
                    message=self._message,
                )
            elif event_type == "error":
                self._errors += 1
                self._message = str(payload.get("message", "") or "页面出错")[:500]
                self._state = "waiting"
                self._touch()
            elif event_type in {"finished", "stopped"}:
                message = str(payload.get("message", "") or "")[:500]
                if not self._active:
                    if self._state == "stopping":
                        self._state = "idle"
                        self._message = "已停止"
                        self._touch()
                    return {"ok": True, "ignored": True}
                self._active = False
                self._running = False
                self._state = "waiting" if event_type == "finished" else "idle"
                self._message = message or (
                    "OneClass 练习已完成" if event_type == "finished" else "已停止"
                )
                self._revision += 1
                self._touch()
            else:
                raise ModuleError(f"不支持的 Agent 事件：{event_type}")
        return {"ok": True}

    def _answer(self, payload: dict[str, Any]) -> dict[str, Any]:
        page_url = _allowed_page_url(payload.get("url") or self._page_url)
        agent_id = str(payload.get("agent_id", "") or "")
        tab_id = str(payload.get("__tab_id", "") or "")
        task = _normalize_task(payload)
        with self._lock:
            if (
                not self._active
                or not agent_id
                or agent_id != self._lease_client
                or tab_id != self._lease_tab_id
                or time.time() - self._lease_seen > LEASE_TIMEOUT
            ):
                raise ModuleError("当前页面没有 OneClass 自动化控制权")
            if self._target_tab_id and tab_id != self._target_tab_id:
                raise ModuleError("当前标签页不是目标 OneClass 页面")
            if self._state == "stopping":
                raise ModuleError("模块已停止")
            self._lease_seen = time.time()
        llm = self.ctx.require("llm.chat")
        timeout = float(self.ctx.settings.get("answer_timeout", 180) or 180)
        temperature = _number(self.ctx.settings.get("answer_temperature", 0.2), 0.2)
        messages = _build_messages(task)
        if bool(self.ctx.settings.get("log_questions", False)):
            self.ctx.log("info", f"作答材料：{task.get('title') or ''}（{task['kind']}）")
        last_error: ModuleError | None = None
        for attempt in range(2):
            retry = messages if attempt == 0 else [
                messages[0],
                {
                    "role": "user",
                    "content": messages[1]["content"]
                    + "\n\n上一次输出不符合要求："
                    + str(last_error)
                    + "。请严格按要求的 JSON 格式重新输出。",
                },
            ]
            started = time.perf_counter()
            result = llm.chat(
                retry,
                temperature=temperature,
                timeout=timeout,
            )
            elapsed = time.perf_counter() - started
            raw = str((result.message or {}).get("content") or "")
            if not raw.strip():
                last_error = ModuleError("模型服务没有返回文本答案")
                continue
            try:
                data = _parse_json_payload(raw)
                answer = _validate_answers(task, data)
            except ModuleError as exc:
                last_error = exc
                continue
            with self._lock:
                self._page_url = page_url
                self._question_type = task["kind"]
                self._exercise_title = task.get("title") or self._exercise_title
                summary = (
                    ", ".join(answer.get("answers", []))[:1500]
                    if "answers" in answer
                    else str(answer.get("text", ""))[:300]
                )
                self._last_answer = summary
                self._message = f"已生成答案（{elapsed:.1f}s）"
                self._touch()
            self.ctx.emit(
                "answer",
                {
                    "kind": task["kind"],
                    "title": task.get("title", "")[:200],
                    "answers": answer.get("answers", [])[:50],
                    "text": str(answer.get("text", ""))[:400],
                    "elapsed": round(elapsed, 2),
                },
                message=f"模型已作答：{task.get('title') or task['kind']}",
            )
            return answer
        raise last_error or ModuleError("模型作答失败")

    def _transcribe(self, payload: dict[str, Any]) -> dict[str, Any]:
        page_url = _allowed_page_url(payload.get("url") or self._page_url)
        audio_url = str(payload.get("audio_url", "") or "").strip()
        parsed = urlparse(audio_url)
        if parsed.scheme not in {"https", "http"} or not parsed.hostname:
            raise ModuleError("音频地址无效")
        if not _is_oneclass_host(parsed.hostname):
            raise ModuleError("音频必须来自 OneClass 存储")
        with self._lock:
            cached = self._transcripts.get(audio_url)
            if cached is not None:
                return cached
        asr = self.ctx.optional("media.asr")
        if asr is None:
            raise ModuleError("没有可用的语音转写插件")
        audio = self.ctx.download(
            audio_url,
            headers={"Referer": page_url, "User-Agent": "Mozilla/5.0"},
            timeout=180.0,
            max_bytes=80_000_000,
        )
        suffix = parsed.path.rsplit(".", 1)[-1].lower() or "wav"
        if suffix not in {"wav", "mp3", "m4a", "aac", "ogg", "flac", "webm"}:
            suffix = "wav"
        transcript = asr.transcribe(
            audio,
            filename=f"oneclass.{suffix}",
            language=str(payload.get("language") or "") or None,
        )
        result = {
            "text": str(getattr(transcript, "text", "") or "").strip(),
            "language": str(getattr(transcript, "language", "") or ""),
            "duration": float(getattr(transcript, "duration", 0.0) or 0.0),
        }
        if not result["text"]:
            raise ModuleError("语音转写没有返回文本")
        with self._lock:
            if len(self._transcripts) > 20:
                self._transcripts.clear()
            self._transcripts[audio_url] = result
        return result

    # -- helpers -----------------------------------------------------------
    def _touch(self) -> None:
        self._updated_at = _now()
