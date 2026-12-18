# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Browser-agent module for the Chaoxing / 学习通 course workflow."""

from __future__ import annotations

import base64
import json
import re
import threading
import time
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from freeocs.agent_state import AgentStateError, AgentStateStore
from freeocs.sdk import Module, ModuleContext, ModuleError

from .question_log import QuestionLog

STORAGE_FORMAT = "freeocs.chaoxing.agent-state"
STORAGE_VERSION = 1
STORAGE_LIMIT = 1024 * 1024
LEASE_TIMEOUT = 10.0
# How long "正在停止…" is shown while waiting for the page agent's ack.
STOP_ACK_TIMEOUT = 12.0
QUESTION_TYPES = {"single", "multiple", "judge", "fill", "short"}
SITE_SUFFIXES = ("chaoxing.com", "xuexitong.com")
OCR_OPTION_RE = re.compile(r"^\s*([A-H])\s*[、.．)）:：]\s*(.*)$")
# OCR 有时把“A、对”识别成“A对”，没有分隔符；只在字母后紧跟非 ASCII 字符时兜底。
OCR_OPTION_LOOSE_RE = re.compile(r"^\s*([A-H])\s*([^\x00-\x7f].*)$")
# “A 黄河”这种字母与选项文本之间只有空格的格式。
OCR_OPTION_SPACE_RE = re.compile(r"^\s*([A-H])\s+([^\x00-\x7f].+)$")
OCR_OPTION_MARK_RE = re.compile(r"(?<![A-Za-z0-9])([A-H])\s*[、.．)）:：]")
OCR_TYPE_RE = re.compile(
    r"【\s*(单选题|多选题|多项选择题|不定项选择题|判断题|填空题|简答题|论述题|主观题)\s*】"
)
OCR_TYPE_MAP = {
    "单选题": "single",
    "多选题": "multiple",
    "多项选择题": "multiple",
    "不定项选择题": "multiple",
    "判断题": "judge",
    "填空题": "fill",
    "简答题": "short",
    "论述题": "short",
    "主观题": "short",
}


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _host_allowed(host: str) -> bool:
    host = (host or "").lower().strip(".")
    return any(host == suffix or host.endswith("." + suffix) for suffix in SITE_SUFFIXES)


def _allowed_page_url(value: Any) -> str:
    url = str(value or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ModuleError("请求必须来自学习通网页")
    if not _host_allowed(parsed.hostname):
        raise ModuleError("请求必须来自学习通网页")
    return url[:2048]


def _parse_answers(reply: str, question_type: str, blanks: int) -> list[str]:
    text = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", reply, flags=re.IGNORECASE)
    decoder = json.JSONDecoder()
    parsed: Any = None
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        for index, character in enumerate(text):
            if character not in "{[":
                continue
            try:
                parsed, _ = decoder.raw_decode(text[index:])
                break
            except json.JSONDecodeError:
                continue

    answers: Any
    if isinstance(parsed, dict):
        answers = parsed.get("answers", parsed.get("answer"))
        if answers is None:
            # 也接受 {"A": "内容"} 这类按空编号返回的对象
            values = list(parsed.values())
            answers = values if values and all(isinstance(v, (str, int, float)) for v in values) else None
    elif isinstance(parsed, list):
        answers = parsed
    else:
        answers = None

    if answers is None:
        if question_type in {"fill", "short"}:
            answers = [line.strip() for line in text.splitlines() if line.strip()]
        elif question_type == "multiple":
            compact = re.sub(r"[\s,，、;；/|]+", "", text).upper()
            if re.fullmatch(r"[A-H]{1,8}", compact):
                answers = list(compact)
            else:
                letters = re.findall(r"(?<![A-Za-z])([A-Ha-h])(?![A-Za-z])", text)
                answers = sorted({letter.upper() for letter in letters}) or None
        else:
            match = re.search(r"(?<![A-Za-z])([A-Ha-h])(?![A-Za-z])", text)
            answers = [match.group(1).upper()] if match else None

    if isinstance(answers, dict):
        answers = list(answers.values())
    if isinstance(answers, (str, int, float)):
        answers = [answers]
    if not isinstance(answers, list) or not answers:
        raise ModuleError("模型响应缺少非空 answers 数组")
    if any(isinstance(answer, (dict, list, bool)) for answer in answers):
        raise ModuleError("模型 answers 必须只包含文本答案")
    normalized = [str(answer).strip() for answer in answers]
    normalized = [answer for answer in normalized if answer]
    if not normalized:
        raise ModuleError("模型返回了空答案")
    if question_type in {"single", "judge"} and len(normalized) > 1:
        normalized = normalized[:1]
    if question_type == "multiple":
        joined = "".join(normalized)
        letters = re.findall(r"(?<![A-Za-z])([A-Ha-h])(?![A-Za-z])", joined)
        if letters:
            normalized = sorted({letter.upper() for letter in letters})
    if question_type == "fill" and blanks > 0 and len(normalized) < blanks:
        # 模型偶尔用一行 “a；b；c” 表示多个空
        parts = [part.strip() for part in re.split(r"[;；|]", "\n".join(normalized)) if part.strip()]
        if len(parts) >= blanks:
            normalized = parts
    return normalized


def _batch_prompt(questions: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for position, question in enumerate(questions, 1):
        index = question.get("index", position)
        parts.append(f"### 题目 {index}\n{_question_prompt(question)}")
    header = (
        f"下面有 {len(questions)} 道题，请逐题作答。只输出 JSON："
        '{"answers":[{"index":1,"answers":["答案"]}]}；'
        "index 用题目编号；选择题 answers 填选项字母（多选拆成多项），"
        "填空题按空顺序给出，主观题给一段完整文字。不要输出解释。"
    )
    return header + "\n\n" + "\n\n".join(parts)


def _batch_json(reply: str) -> Any:
    text = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", str(reply or ""), flags=re.IGNORECASE)
    decoder = json.JSONDecoder()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        for index, character in enumerate(text):
            if character not in "{[":
                continue
            try:
                parsed, _ = decoder.raw_decode(text[index:])
                return parsed
            except json.JSONDecodeError:
                continue
    return None


def _parse_batch_answers(reply: str, questions: list[dict[str, Any]]) -> dict[str, list[str]]:
    parsed = _batch_json(reply)
    items: list[Any] = []
    if isinstance(parsed, dict):
        raw_items = parsed.get("answers", parsed.get("answer"))
        if isinstance(raw_items, list):
            items = raw_items
        elif isinstance(raw_items, dict):
            items = [{"index": key, "answers": value} for key, value in raw_items.items()]
    elif isinstance(parsed, list):
        items = parsed
    by_index = {
        str(question.get("index", position)): question
        for position, question in enumerate(questions, 1)
    }
    result: dict[str, list[str]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        key = str(item.get("index", "")).strip()
        question = by_index.get(key)
        if question is None:
            continue
        values = item.get("answers", item.get("answer"))
        if isinstance(values, (str, int, float)):
            values = [values]
        if not isinstance(values, list) or not values:
            continue
        try:
            answers = _parse_answers(
                json.dumps(values, ensure_ascii=False),
                str(question.get("type", "single")),
                int(question.get("blanks", 0) or 0),
            )
        except ModuleError:
            continue
        if answers:
            result[key] = answers
    return result


def _ocr_type(text: str) -> str:
    match = OCR_TYPE_RE.search(text)
    return OCR_TYPE_MAP.get(match.group(1), "") if match else ""


def _split_ocr_line(line: str) -> list[str]:
    """Split OCR lines that merged several options, e.g. ``A、华约 B、北约 C、...``."""
    markers = list(OCR_OPTION_MARK_RE.finditer(line))
    if len(markers) < 2 or markers[0].start() > 2:
        # “A对 B错”这种没有分隔符的判断题选项
        pieces = [piece for piece in re.split(r"(?=(?<![A-Za-z0-9])[A-H][^\x00-\x7f])", line) if piece.strip()]
        if len(pieces) >= 2 and re.match(r"^\s*[A-H][^\x00-\x7f]", pieces[0]):
            return [piece.strip() for piece in pieces]
        return [line]
    pieces: list[str] = []
    for index, marker in enumerate(markers):
        end = markers[index + 1].start() if index + 1 < len(markers) else len(line)
        piece = line[marker.start() : end].strip()
        if piece:
            pieces.append(piece)
    return pieces or [line]


_OCR_STOP_LINES = ("我的答案", "正确答案", "答案解析", "解析", "得分", "答案", "提交", "查看")
_OCR_FOOTER_RE = re.compile(
    r"^\s*(?:我的答案|正确答案|参考答案|答案解析|本题得分|教师评语|批语|AI\s*讲解|解析\s*[：:]|得分\s*[：:])"
)


def _split_tail_options(lines: list[str], expected: int) -> tuple[list[str], list[str]]:
    """Pull option texts off the tail when OCR dropped the option letters.

    学习通 draws the option letters in small light circles; RapidOCR often
    returns ``上海\nA\n武汉\nB`` (letter after its text) or skips a letter
    entirely, so the letter-based patterns below never match and the whole
    question ends up as one long stem.
    """
    limit = max(2, min(8, expected or 8))
    tail: list[str] = []
    index = len(lines) - 1
    while index >= 0 and len(tail) < limit:
        line = lines[index]
        # 题干通常带“()”空位或很长；选项短。OCR 的字母行不稳定（可能漏、可能
        # 排到文本前后），所以用“像不像题干”来截断，而不是数 OCR 的字母。
        if (
            len(line) > 60
            or re.search(r"\(\s*\)|（\s*）", line)
            or any(word in line for word in _OCR_STOP_LINES)
        ):
            break
        tail.insert(0, line)
        index -= 1
    if len(tail) < 2:
        return [], lines
    return tail, lines[: index + 1]


def parse_ocr_question(
    text: str,
    *,
    type_hint: str = "",
    blanks: int = 0,
    letters: list[str] | None = None,
) -> dict[str, Any]:
    """Turn OCR text of a 学习通 question into stem/options/type.

    The page renders ``font-cxsecret`` glyphs as real characters, so OCR gives
    clean text while the DOM only contains obfuscated code points.
    """
    raw = str(text or "").replace("\u3000", " ").replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.strip() for line in raw.split("\n") if line.strip()]
    expanded: list[str] = []
    for line in lines:
        expanded.extend(_split_ocr_line(line))

    header_type = _ocr_type(raw)
    # 学习通把选项字母画在小圆圈里：OCR 会把字母单独识别成一行，而且可能排在
    # 文本前面（A\n上海）或后面（上海\nA），有时干脆漏掉。先把孤立字母摘出来，
    # 再按“末尾 N 行即选项”回填，避免整道题被当成一长串题干。
    lone_letters = [line for line in expanded if re.fullmatch(r"[A-H]", line)]
    body = [line for line in expanded if not re.fullmatch(r"[A-H]", line)]

    stem_lines: list[str] = []
    options: list[dict[str, str]] = []
    in_footer = False
    index = 0
    while index < len(body):
        line = body[index]
        if in_footer:
            index += 1
            continue
        option_match = (
            OCR_OPTION_RE.match(line)
            or OCR_OPTION_LOOSE_RE.match(line)
            or OCR_OPTION_SPACE_RE.match(line)
        )
        if option_match and len(options) < 12:
            options.append({
                "key": option_match.group(1).upper(),
                "text": option_match.group(2).strip()[:1000],
            })
            index += 1
            continue
        if options:
            # 选项之后遇到“我的答案/正确答案/解析/得分/AI讲解”进入页脚并忽略后续行；
            # 否则视为上一个长选项被 OCR 折行后的续行，拼接回上一个选项文本。
            if _OCR_FOOTER_RE.match(line) or line in {"AI讲解", "提交", "查看", "答案"}:
                in_footer = True
            else:
                prev = options[-1]["text"]
                joiner = (
                    " "
                    if prev and prev[-1].isascii() and prev[-1].isalnum() and line[0].isascii() and line[0].isalnum()
                    else ""
                )
                options[-1]["text"] = f"{prev}{joiner}{line}".strip()[:1000]
            index += 1
            continue
        if (
            re.match(r"^\s*\d+\.\d+", line)
            or re.match(r"^\s*题量\s*[：:]", line)
            or re.match(r"^\s*[一二三四五六七八九十]{1,3}\s*[.、．]", line)
        ):
            # 章节标题 / 题量行 / “一.多选题”小标题
            index += 1
            continue
        line = re.sub(r"^\s*\d{1,3}\s*(?=[【\[])", "", line)
        line = re.sub(r"^\s*\d{1,3}\s*[.、．)）]\s*", "", line)
        line = re.sub(r"^\s*\d{1,3}\s+", "", line)
        line = OCR_TYPE_RE.sub("", line).strip()
        if line:
            stem_lines.append(line)
        index += 1

    keys = [str(key).upper() for key in (letters or []) if str(key).strip()]
    if not options:
        expected_options = len(keys) or len(lone_letters)
        tail, rest = _split_tail_options(stem_lines, expected_options)
        if tail:
            options = [{"key": "", "text": text} for text in tail]
            stem_lines = rest

    # 章节标题 / “题量: 2 满分: 100” / “一.多选题” 都不是题干。
    stem_lines = [
        line for line in stem_lines
        if not re.match(r"^\s*\d+\.\d+", line)
        and not re.match(r"^\s*题量\s*[：:]", line)
        and not re.match(r"^\s*[一二三四五六七八九十]{1,3}\s*[.、．]", line)
    ]
    stem = "\n".join(stem_lines).strip()
    # 去掉剩余单独的题号行；“1中华民族…”这种紧跟中文的只剥离开头 1-2 位。
    stem = re.sub(r"^\s*\d{1,3}\s*\n", "", stem).strip()
    if header_type:
        stem = re.sub(r"^\s*\d{1,2}(?=[\u4e00-\u9fff])", "", stem).strip()

    if options and not any(option["key"] for option in options):
        if len(lone_letters) == len(options):
            for option, letter in zip(options, lone_letters, strict=False):
                option["key"] = letter
        elif keys and len(keys) == len(options):
            for option, key in zip(options, keys, strict=False):
                option["key"] = key
        else:
            for position, option in enumerate(options):
                option["key"] = chr(ord("A") + position)
    elif options and keys and len(options) == len(keys):
        for option, key in zip(options, keys, strict=False):
            option["key"] = key

    question_type = header_type or str(type_hint or "")
    if options and len(options) == 2 and all(
        option["text"] in {"对", "错", "正确", "错误", "是", "否", "True", "False"}
        for option in options
    ):
        question_type = "judge"
    if not question_type:
        question_type = "single" if len(options) >= 2 else "fill"

    # 选项前的单选圈/图标可能被 OCR 成“广”“○”“口”，统一去掉。
    for option in options:
        cleaned = re.sub(r"^[○◯〇●◎◉\s]+", "", option["text"])
        cleaned = re.sub(r"^[^\w\u4e00-\u9fff]+", "", cleaned).strip()
        if cleaned:
            option["text"] = cleaned
    if question_type == "judge":
        for option in options:
            text = option["text"]
            if text.endswith("对") or text.endswith("正确"):
                option["text"] = "对"
            elif text.endswith("错") or text.endswith("错误"):
                option["text"] = "错"

    blank_count = int(blanks or 0)
    if question_type == "fill":
        blank_count = max(blank_count, len(re.findall(r"_{2,}|（\s*）|\(\s*\)", stem)), 1)

    return {
        "text": raw[:8000],
        "stem": stem[:4000],
        "options": options[:12],
        "type": question_type,
        "blanks": blank_count,
    }


def _upscale_for_ocr(image: bytes, *, target_width: int = 1600) -> bytes:
    """Enlarge small screenshots before OCR.

    学习通 renders the brackets ``()`` and the option circles in a small font;
    at 1:1 RapidOCR drops one of the two ``()`` and often misses the letters,
    which then breaks option parsing.  A 2x LANCZOS resize fixed both in tests.
    """
    try:
        import io

        from PIL import Image
    except ImportError:  # pragma: no cover - PIL ships with the OCR plugin
        return image
    try:
        with Image.open(io.BytesIO(image)) as source:
            width, height = source.size
            if width >= target_width or width <= 0:
                return image
            scale = min(3.0, target_width / width)
            if scale <= 1.05:
                return image
            resized = source.convert("RGB").resize(
                (int(width * scale), int(height * scale)), Image.LANCZOS
            )
        buffer = io.BytesIO()
        resized.save(buffer, format="PNG")
        return buffer.getvalue()
    except Exception:  # noqa: BLE001 - OCR still runs on the original bytes
        return image


def _decode_image(value: Any) -> bytes:
    text = str(value or "").strip()
    if not text:
        raise ModuleError("截图不能为空")
    if text.startswith("data:"):
        _, _, text = text.partition(",")
    try:
        data = base64.b64decode(text, validate=False)
    except (ValueError, TypeError) as exc:
        raise ModuleError(f"截图不是有效的 base64：{exc}") from exc
    if not data:
        raise ModuleError("截图为空")
    if len(data) > 12 * 1024 * 1024:
        raise ModuleError("截图超过 12 MB")
    return data


def _question_prompt(question: dict[str, Any]) -> str:
    stem = question.get("stem")
    question_type = question.get("type")
    options = question.get("options", [])
    blanks = question.get("blanks", 0)
    context = question.get("context", "")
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
        text = str(option.get("text", "")).strip()[:1000]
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
        answer_rule = f"按空的顺序返回答案数组（共 {blanks or '若干'} 个空）；每个空只写填入的单词或短语。"
    else:
        answer_rule = "返回简洁、准确的作答内容，放在 answers 数组中。"

    prompt = [f"题型：{type_names[question_type]}", f"题目：{stem.strip()[:12000]}"]
    if context.strip():
        prompt.append(f"材料/上下文：\n{context.strip()[:6000]}")
    if option_lines:
        prompt.extend(["选项：", *option_lines])
    prompt.extend(
        [
            answer_rule,
            '只输出合法 JSON，不要使用 Markdown 或解释，格式为 {"answers":["..."]}。',
        ]
    )
    return "\n".join(prompt)


class ChaoxingModule(Module):
    id = "chaoxing"
    name = "学习通"

    def __init__(self, ctx: ModuleContext) -> None:
        super().__init__(ctx)
        self._lock = threading.RLock()
        self._active = False
        self._running = False
        self._revision = 0
        self._lease_client = ""
        self._lease_tab_id = ""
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
        self._message = "等待学习通页面"
        self._state = "idle"
        self._updated_at = _now()
        self._completed_sets = 0
        self._answered = 0
        self._errors = 0
        self._agent_last_seen = 0.0
        self._stopped_at = 0.0
        self._agent_state = AgentStateStore(
            ctx.data_dir / "agent-state.json",
            label="学习通",
            format_id=STORAGE_FORMAT,
            version=STORAGE_VERSION,
            limit=STORAGE_LIMIT,
        )
        self._storage_path = self._agent_state.path
        self._question_log = QuestionLog(ctx.data_dir / "question-log")

    # -- Module API --------------------------------------------------------
    def start(self) -> None:
        self._activate(self._choose_target_tab())

    def _activate(self, target_tab_id: str, *, client_id: str = "") -> None:
        now = time.time()
        with self._lock:
            self._active = True
            self._running = True
            self._revision += 1
            self._target_tab_id = target_tab_id
            if client_id:
                self._lease_client = client_id[:100]
                self._lease_tab_id = target_tab_id
                self._lease_seen = now
                self._agent_last_seen = now
            else:
                self._lease_client = ""
                self._lease_tab_id = ""
                self._lease_seen = 0.0
            self._completed_sets = 0
            self._answered = 0
            self._errors = 0
            self._last_answer = ""
            self._state = "running"
            self._message = "等待当前学习通标签页连接" if target_tab_id else "等待学习通页面连接"
            self._touch()
        self.ctx.log("info", f"已请求开始学习通自动化（目标标签页 {target_tab_id or '自动'}）")

    def stop(self) -> None:
        with self._lock:
            was_active = self._active
            self._active = False
            self._running = False
            self._revision += 1
            self._lease_client = ""
            self._lease_tab_id = ""
            self._lease_seen = 0.0
            self._stopped_at = time.time()
            self._state = "stopping" if was_active else "idle"
            self._message = "正在停止…" if was_active else "已停止"
            self._touch()
        self.ctx.log("info", "学习通自动化已停止")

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
                    "current": self._answered,
                    "total": 0,
                    "label": "已答题" if self._answered else "",
                },
                "stats": {
                    "completed_sets": self._completed_sets,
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
                },
            }

    # -- question log ------------------------------------------------------
    def _log_question(self, record: dict[str, Any]) -> None:
        """Append a structured record when the user enabled the question log."""
        if not bool(self.ctx.settings.get("question_log", False)):
            return
        payload = dict(record)
        payload.setdefault("url", self._page_url)
        payload.setdefault("page", self._page_title)
        self._question_log.append(payload)

    def actions(self) -> list[dict[str, Any]]:
        return [{"id": "read", "label": "读取当前页", "style": "default"}]

    def invoke(self, action: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        if action == "read":
            with self._lock:
                if not self._active:
                    return {"ok": False, "message": "请先开始，并确保学习通网页已连接"}
                self._message = "已请求读取当前页面"
                self._touch()
            return {"ok": True, "message": "页面 Agent 将在下次心跳时更新页面状态"}
        raise ModuleError(f"未知动作：{action}")

    def on_settings_changed(self, values: dict[str, Any]) -> None:
        with self._lock:
            if self._active:
                self._message = "学习通设置已更新"
                self._touch()

    def handle_agent_request(self, method: str, payload: dict[str, Any]) -> Any:
        handlers = {
            "poll": self._poll,
            "event": self._event,
            "answer": self._answer,
            "answer-batch": self._answer_batch,
            "start": self._start_from_page,
            "stop": self._stop_from_page,
            "screenshot": self._screenshot,
            "read-question": self._read_question,
            "storage-load": self._storage_load,
            "storage-save": self._storage_save,
            "state": lambda _payload: self.status(),
        }
        handler = handlers.get(method)
        if handler is None:
            raise ModuleError(f"未知学习通页面接口：{method}")
        return handler(payload or {})

    # -- lease / page agent protocol --------------------------------------
    def _choose_target_tab(self) -> str:
        web = self.ctx.web
        if web is None or not getattr(web, "connected", False):
            return ""
        try:
            tabs = web.list_tabs()
        except Exception as exc:  # noqa: BLE001
            self.ctx.log("warn", f"读取浏览器标签页失败：{exc}")
            return ""
        candidates = [tab for tab in tabs if self._is_chaoxing_url(str(tab.get("url", "")))]
        if not candidates:
            return ""
        active = [tab for tab in candidates if tab.get("active")]
        chosen = active[0] if active else candidates[0]
        tab_id = str(chosen.get("id", "") or "")
        if tab_id:
            try:
                web.set_target(tab_id)
            except Exception as exc:  # noqa: BLE001
                self.ctx.log("warn", f"绑定学习通标签页失败：{exc}")
        return tab_id

    @staticmethod
    def _is_chaoxing_url(url: str) -> bool:
        try:
            host = urlparse(url).hostname or ""
        except ValueError:
            return False
        return _host_allowed(host)

    def _start_from_page(self, payload: dict[str, Any]) -> dict[str, Any]:
        tab_id = str(payload.get("__tab_id", "") or "").strip()
        client_id = str(payload.get("client_id", "") or "").strip()
        self._activate(tab_id, client_id=client_id)
        web = self.ctx.optional("web.bridge") or self.ctx.web
        if tab_id and web is not None and getattr(web, "connected", False):
            try:
                web.set_target(tab_id)
            except Exception as exc:  # noqa: BLE001
                self.ctx.log("warn", f"绑定学习通标签页失败：{exc}")
        return {**self.status(), "revision": self._revision}

    def _stop_from_page(self, _payload: dict[str, Any]) -> dict[str, Any]:
        self.stop()
        return self.status()

    def _poll(self, payload: dict[str, Any]) -> dict[str, Any]:
        page_url = _allowed_page_url(payload.get("url"))
        client_id = str(payload.get("client_id", "") or "")
        tab_id = str(payload.get("__tab_id", "") or "")
        if not client_id or len(client_id) > 100:
            raise ModuleError("页面 Agent client_id 无效")
        now = time.time()
        with self._lock:
            if self._active and self._target_tab_id and tab_id != self._target_tab_id:
                # 新版课程页可能在新标签页打开章节内容；内容页优先接管。
                content_mode = str(payload.get("mode", "") or "") in {"chapter", "quiz", "video"}
                if content_mode and self._page_mode == "course":
                    self._target_tab_id = tab_id
                    self._lease_client = ""
                    self._lease_tab_id = ""
                    self._lease_seen = 0.0
                else:
                    return self._poll_response(lease=False)
            same_tab = bool(tab_id and tab_id == self._lease_tab_id)
            target_tab = bool(self._target_tab_id and tab_id == self._target_tab_id)
            lease_expired = now - self._lease_seen > LEASE_TIMEOUT
            if self._active and (
                self._lease_client == client_id
                or same_tab
                or not self._lease_client
                or lease_expired
            ):
                if (
                    payload.get("has_content")
                    or same_tab
                    or self._lease_client == client_id
                    or (not self._lease_client and target_tab)
                ):
                    self._lease_client = client_id
                    self._lease_tab_id = tab_id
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
                self._message = f"已连接学习通页面（{self._page_mode or '页面'}）"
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
            "click": {
                "interval_ms": int(settings.get("click_interval_ms", 1200)),
                "jitter_ms": int(settings.get("click_jitter_ms", 400)),
            },
            "auto_submit": bool(settings.get("auto_submit", False)),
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
                raise ModuleError("当前页面没有学习通自动化控制权")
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
                metrics = status.get("metrics") or {}
                if isinstance(metrics, dict):
                    self._answered = max(self._answered, _count(metrics.get("questionsAnswered")))
                    self._completed_sets = max(
                        self._completed_sets,
                        _count(metrics.get("completedSets")),
                    )
                    self._errors = max(self._errors, _count(metrics.get("errors")))
                if not self._active:
                    # Do not let a late status revive a stopped module.
                    self._touch()
                    return {"ok": True, "ignored": True}
                if "running" in status:
                    self._running = bool(status.get("running"))
                self._message = str(status.get("status", "") or self._message)[:500]
                self._state = "running" if self._running else self._state
                self._touch()
            elif event_type == "click":
                label = str(payload.get("label", "") or "").strip()
                if not label:
                    raise ModuleError("click label 不能为空")
                self._last_click = {
                    "label": label[:200],
                    "target": str(payload.get("target", "") or "")[:300],
                    "interval_ms": _count(payload.get("interval_ms")),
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
                waiting = any(word in message for word in ("提交", "等待手动", "人工"))
                self._state = "waiting" if waiting else "idle"
                self._message = message or (
                    "学习通任务已完成" if event_type == "finished" else "学习通任务已停止"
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
                raise ModuleError("当前页面没有学习通自动化控制权")
            if self._target_tab_id and tab_id != self._target_tab_id:
                raise ModuleError("当前标签页不是目标学习通页面")
            self._lease_seen = time.time()
        prompt = _question_prompt(question)
        llm = self.ctx.require("llm.chat")
        timeout = float(self.ctx.settings.get("answer_timeout", 180) or 180)
        started = time.perf_counter()
        system = (
            "你是严谨的课程学习助手。按题目要求作答，优先使用题目材料和选项，"
            "不要编造题目中没有的信息。"
        )
        result = llm.chat(
            [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            temperature=float(self.ctx.settings.get("answer_temperature", 0.2)),
            timeout=timeout,
        )
        raw = str((result.message or {}).get("content") or "")
        qtype = str(question.get("type", "single"))
        blanks = int(question.get("blanks", 0) or 0)
        try:
            if not raw.strip():
                raise ModuleError("模型返回了空响应")
            answers = _parse_answers(raw, qtype, blanks)
        except ModuleError as first_error:
            retry_prompt = (
                prompt
                + '\n上一次返回为空或格式无效。请重新作答，只输出 {"answers":["答案"]} 这一种 JSON 格式。'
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
            if not raw.strip():
                raise ModuleError("模型连续两次未返回文本答案（空响应）") from first_error
            answers = _parse_answers(raw, qtype, blanks)
        with self._lock:
            now_done = time.time()
            self._lease_seen = now_done
            self._agent_last_seen = now_done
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
            message="已生成学习通答案",
        )
        self._log_question(
            {
                "kind": "answer",
                "index": question.get("id") or question.get("index"),
                "type": qtype,
                "stem": str(question.get("stem", ""))[:8000],
                "options": question.get("options") or [],
                "answers": answers,
                "latency_ms": round((time.perf_counter() - started) * 1000),
            }
        )
        return {
            "answers": answers,
            "latency_ms": round((time.perf_counter() - started) * 1000),
        }

    def _answer_batch(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Answer several questions with one model call (page agent batches them)."""
        page_url = _allowed_page_url(payload.get("url") or self._page_url)
        agent_id = str(payload.get("agent_id", "") or "")
        tab_id = str(payload.get("__tab_id", "") or "")
        raw_questions = payload.get("questions")
        if not isinstance(raw_questions, list) or not raw_questions:
            raise ModuleError("请求必须包含非空 questions 数组")
        with self._lock:
            if (
                not self._active
                or not agent_id
                or agent_id != self._lease_client
                or tab_id != self._lease_tab_id
                or time.time() - self._lease_seen > LEASE_TIMEOUT
            ):
                raise ModuleError("当前页面没有学习通自动化控制权")
            if self._target_tab_id and tab_id != self._target_tab_id:
                raise ModuleError("当前标签页不是目标学习通页面")
            self._lease_seen = time.time()
        limit = 6
        try:
            limit = int(self.ctx.settings.get("max_questions_per_batch", 6) or 6)
        except (TypeError, ValueError):
            limit = 6
        limit = max(1, min(12, limit))
        questions = [item for item in raw_questions if isinstance(item, dict)][:limit]
        if not questions:
            raise ModuleError("questions 里没有有效题目")

        prompt = _batch_prompt(questions)
        llm = self.ctx.require("llm.chat")
        timeout = float(self.ctx.settings.get("answer_timeout", 180) or 180)
        temperature = float(self.ctx.settings.get("answer_temperature", 0.2))
        started = time.perf_counter()
        system = (
            "你是严谨的课程学习助手。按题目要求逐题作答，优先使用题目材料和选项，"
            "不要编造题目中没有的信息。"
        )
        result = llm.chat(
            [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            temperature=temperature,
            timeout=timeout,
        )
        raw = str((result.message or {}).get("content") or "")
        answers = _parse_batch_answers(raw, questions) if raw.strip() else {}
        missing = [q for q in questions if str(q.get("index")) not in answers]
        if missing:
            # 首次已有部分答案时，只重问漏掉的题并合并结果，避免丢弃首次已生成的答案。
            retry_targets = missing if answers else questions
            retry_base = _batch_prompt(retry_targets) if answers else prompt
            retry_prompt = (
                retry_base
                + '\n上一次返回为空、缺少题目或格式无效。请重新作答，只输出 '
                '{"answers":[{"index":1,"answers":["答案"]}]} 这一种 JSON 格式，'
                f"必须覆盖全部 {len(retry_targets)} 道题的编号。"
            )
            result = llm.chat(
                [
                    {"role": "system", "content": system},
                    {"role": "user", "content": retry_prompt},
                ],
                temperature=temperature,
                timeout=timeout,
            )
            raw = str((result.message or {}).get("content") or "")
            if raw.strip():
                answers.update(_parse_batch_answers(raw, retry_targets))
            elif not answers:
                raise ModuleError("模型连续两次未返回文本答案（空响应）")
        if not answers:
            raise ModuleError("模型没有返回可用答案（空响应或答案格式无效）")
        with self._lock:
            now_done = time.time()
            self._lease_seen = now_done
            self._agent_last_seen = now_done
            self._page_url = page_url
            first = questions[0]
            self._question_type = str(first.get("type", ""))[:40]
            self._question = str(first.get("stem", ""))[:12000]
            self._options = [
                str(item.get("key", "")) + ". " + str(item.get("text", ""))
                for item in first.get("options", [])
                if isinstance(item, dict)
            ][:30]
            self._last_answer = "; ".join(
                f"{index}: {', '.join(value)}" for index, value in list(answers.items())[:6]
            )[:2000]
            self._answered += len(answers)
            self._message = f"已生成 {len(answers)} 道答案（共 {len(questions)} 题）"
            self._touch()
        self.ctx.emit(
            "answer",
            {
                "question_type": self._question_type,
                "question": self._question[:1000],
                "answers": answers,
                "batch": len(questions),
                "latency_ms": round((time.perf_counter() - started) * 1000),
            },
            message=f"已批量生成 {len(answers)} 道学习通答案",
        )
        latency = round((time.perf_counter() - started) * 1000)
        for question in questions:
            key = str(question.get("index"))
            self._log_question(
                {
                    "kind": "answer",
                    "index": question.get("index"),
                    "type": question.get("type"),
                    "stem": str(question.get("stem", ""))[:8000],
                    "options": question.get("options") or [],
                    "answers": answers.get(key, []),
                    "batch": len(questions),
                    "latency_ms": latency,
                }
            )
        return {
            "answers": answers,
            "batch": len(questions),
            "latency_ms": latency,
        }

    # -- screenshot + OCR --------------------------------------------------
    def _screenshot(self, payload: dict[str, Any]) -> dict[str, Any]:
        # 生产环境里 PackageManager 不会注入 ctx.web，浏览器中继要通过
        # “web.bridge” 能力获取。
        web = self.ctx.optional("web.bridge") or self.ctx.web
        if web is None or not hasattr(web, "screenshot"):
            raise ModuleError("浏览器中继不支持截图")
        tab_id = str(payload.get("__tab_id", "") or self._target_tab_id or "").strip()
        if tab_id and hasattr(web, "set_target"):
            try:
                web.set_target(tab_id)
            except Exception:  # noqa: BLE001 - best-effort tab alignment before capture
                pass
        try:
            result = web.screenshot()
        except Exception as exc:  # noqa: BLE001
            raise ModuleError(f"截图失败：{exc}") from exc
        data_url = str((result or {}).get("data_url", "") or "")
        if not data_url.startswith("data:image/"):
            raise ModuleError("浏览器没有返回截图")
        return {"data_url": data_url}

    def _read_question(self, payload: dict[str, Any]) -> dict[str, Any]:
        image = _upscale_for_ocr(_decode_image(payload.get("image")))
        provider = self.ctx.optional("media.ocr")
        if provider is None:
            raise ModuleError("未安装 OCR 组件（ocr_rapid），无法识别截图")
        try:
            result = provider.extract(image)
        except Exception as exc:  # noqa: BLE001
            raise ModuleError(f"OCR 识别失败：{exc}") from exc
        letters = payload.get("letters")
        if not isinstance(letters, list):
            letters = []
        try:
            blanks = int(payload.get("blanks", 0) or 0)
        except (TypeError, ValueError):
            blanks = 0
        parsed = parse_ocr_question(
            getattr(result, "text", "") or "",
            type_hint=str(payload.get("type", "") or ""),
            blanks=blanks,
            letters=[str(item) for item in letters][:12],
        )
        preview = (parsed["stem"] or parsed["text"]).replace("\n", " ")[:60]
        self.ctx.log("info", f"截图 OCR：{preview or '未识别到文本'}")
        page_url = ""
        try:
            page_url = _allowed_page_url(payload.get("url") or self._page_url)
        except ModuleError:
            page_url = self._page_url
        self._log_question(
            {
                "kind": "ocr",
                "url": page_url,
                "index": payload.get("index"),
                "type": parsed["type"],
                "stem": parsed["stem"],
                "options": parsed["options"],
                "blanks": parsed["blanks"],
                "ocr_text": str(getattr(result, "text", "") or "")[:20000],
            }
        )
        with self._lock:
            self._message = f"OCR 识别：{preview or '无文本'}"
            self._touch()
        return parsed

    # -- cross-subdomain storage ------------------------------------------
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

    def _touch(self) -> None:
        self._updated_at = _now()


def _count(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def setup(api: ModuleContext) -> None:
    api.register_module(ChaoxingModule(api))
