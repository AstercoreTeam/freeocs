# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only
#
# Banked-cloze / paragraph-match / letter-matching prompt wording and answer
# formats are adapted from UnipusAI-Helper
# (https://github.com/YSJohnson/UnipusAI-Helper, AGPL-3.0-only).

"""Prompt construction and answer parsing for U校园."""

from __future__ import annotations

import json
import re
from typing import Any

TYPE_LABELS = {
    "choice": "选择题",
    "multi-choice": "多选题",
    "dropdown": "下拉选择题",
    "blank": "填空题",
    "blanks": "多空填空题",
    "essay": "问答题",
    "essays": "问答题",
    "matching": "匹配题",
    "oral": "口语题",
    "discussion": "讨论题",
    "drag": "拖动/排序题",
    "batch": "同页多道题",
    "banked": "选词填空题",
    "paragraph": "段落信息匹配题",
    "matching-letters": "人物/陈述匹配题",
    "vocabulary": "词汇题",
    "link-match": "连线匹配题",
}

# Question types whose answer is one value per blank, one per line.
_BLANK_ANSWER_TYPES = {"blanks", "banked", "paragraph", "matching-letters"}


def build_prompt(payload: dict[str, Any]) -> str:
    question_type = str(payload.get("question_type", "choice") or "choice")
    question = str(payload.get("question", "") or "")
    options = payload.get("options") or []
    context = str(payload.get("context", "") or "")
    blank_count = int(payload.get("blank_count", 0) or 0)
    parts = [f"题型：{TYPE_LABELS.get(question_type, question_type)}", f"题目：\n{question}"]
    if options:
        parts.append("选项：\n" + "\n".join(str(item) for item in options))
    if context.strip():
        parts.append(f"补充材料：\n{context}")
    if question_type == "multi-choice":
        parts.append(
            "这是多选题。answer 输出所有正确选项的字母，用逗号或空格分隔，"
            "例如 A, C。不要只给一个选项。"
        )
        parts.append('仅返回 JSON 对象，格式为 {"answer":"..."}，不要返回 explanation、解析或其它字段。')
    elif question_type == "matching":
        if re.search(r"arrange|order|sort|排序|顺序", question, re.IGNORECASE):
            parts.append(
                "这是排序题。请根据文章内容，按正确顺序输出 A-F 的字母，"
                "用空格分隔，例如 C A D F B E。不要 JSON，不要编号，不要解释。"
            )
        else:
            parts.append(
                "这是匹配题。只输出一行字母，按单词顺序给出每个单词对应含义的字母，"
                "用空格分隔，例如 D A B C。不要 JSON，不要编号，不要解释。"
            )
        parts.append("只输出这一行字母，不要输出任何其它文字。")
    elif question_type == "batch":
        parts.append(
            "这是同一页面的多道题。请严格按题号顺序作答，返回 JSON 对象："
            '{"answers":["第1题答案","第2题答案",...]}。'
            "每项只写该题答案，不要解释、不要额外字段。"
        )
    elif question_type == "drag":
        parts.append(
            "这是拖动/排序题。拖动项已经用 A、B、C 等字母标注。请根据题目和材料，"
            "按正确顺序只输出这些字母，用空格分隔，例如 C A F B D E。"
            "不要输出拖动项原文、编号、JSON 或解释。"
        )
        parts.append("只输出这一行字母，不要输出任何其它文字。")
    elif question_type == "discussion":
        parts.append(
            "这是讨论区题目。answer 用 1-2 句简短英文直接回答，控制在 30-60 词，"
            "观点明确、适合直接发布，不要分点，不要额外解释。"
        )
        parts.append('仅返回 JSON 对象，格式为 {"answer":"..."}，不要返回 explanation、解析或其它字段。')
    elif question_type == "oral":
        parts.append(
            "这是口语/朗读题。answer 用自然英文写成 60 秒以内、约 80-100 词的简短对话，"
            "适合直接朗读，不要解释。"
        )
        parts.append('仅返回 JSON 对象，格式为 {"answer":"..."}，不要返回 explanation、解析或其它字段。')
    elif question_type in {"essay", "essays"}:
        parts.append(
            "这是开放式问答题。answer 用 80-120 词英文完整回答，观点清楚，"
            "直接可填入答题框，不要分点，不要额外解释。"
        )
        parts.append('仅返回 JSON 对象，格式为 {"answer":"..."}，不要返回 explanation、解析或其它字段。')
    elif question_type == "banked":
        count = blank_count or 0
        parts.append(
            "这是选词填空题。上面列出的选项就是词库；每个词只能用一次（题目另有说明时除外），"
            "需要时按语法改变词形（-ing / -ed / 复数等）。"
        )
        if count > 0:
            parts.append(
                f"页面恰好有 {count} 个空。请按空格顺序只输出 {count} 行纯文本，"
                "每行只写一个空的答案，行数必须等于空数，不要编号，不要 JSON，不要解释。"
            )
        else:
            parts.append(
                "请按空格顺序每行输出一个空的答案，不要编号，不要 JSON，不要解释。"
            )
    elif question_type == "paragraph":
        count = blank_count or 0
        parts.append(
            "这是段落信息匹配题。给出的段落材料已用 A、B、C… 标注；"
            "请为每条陈述选出对应的段落字母，同一段落可以被多条陈述重复选用。"
        )
        if count > 0:
            parts.append(
                f"请按陈述顺序只输出 {count} 个字母，每行一个，例如 A。"
                "不要写段落内容，不要编号，不要 JSON，不要解释。"
            )
        else:
            parts.append("请按陈述顺序每行输出一个段落字母，不要编号，不要 JSON，不要解释。")
    elif question_type == "matching-letters":
        count = blank_count or 0
        parts.append(
            "这是人物/陈述匹配题。请为每条陈述选出对应的人物或选项字母，每个空只填一个字母。"
        )
        if count > 0:
            parts.append(
                f"请按陈述顺序只输出 {count} 个字母，每行一个，例如 C。"
                "不要写单词或句子，不要编号，不要 JSON，不要解释。"
            )
        else:
            parts.append("请按陈述顺序每行输出一个字母，不要编号，不要 JSON，不要解释。")
    elif question_type == "vocabulary":
        parts.append(
            "这是词汇题，可能是以下三种之一：英文单词选中文释义、中文释义选英文单词、"
            "英文句子语境选单词。请先判断属于哪种，再选出最准确的选项。"
        )
        parts.append(
            '仅返回 JSON 对象，格式为 {"answer":"..."}，answer 只写选项字母（如 "A"），'
            "不要返回 explanation、解析或其它字段。"
        )
    elif question_type == "link-match":
        parts.append(
            "这是连线匹配题。请把每个提示与正确的选项配对，同一选项不要重复使用（题目另有说明除外）。"
        )
        parts.append(
            '只返回“题号.字母”的形式，用空格分隔，例如 1.D 2.C 3.A；'
            "不要写提示或选项原文，不要 JSON，不要解释。"
        )
    elif question_type == "blanks":
        count = blank_count or 0
        if "听力原文" in question or "音频" in question:
            parts.append(
                "听力材料可能按“音频1/音频2…”分组，每组包含多个空的答案。"
                "请按音频顺序把每组拆成单词，再按空格顺序逐行输出，不要合并成一行。"
            )
        if count > 0:
            parts.append(
                f"页面恰好有 {count} 个空。请按空格顺序输出 {count} 行纯文本，"
                "每行只写一个空的答案，行数必须等于空数，不要编号，不要 JSON，不要解释。"
            )
        else:
            parts.append(
                "这是多空填空题。请按空格顺序每行输出一个空的答案，不要编号，不要 JSON，不要解释。"
            )
    else:
        parts.append(
            "请根据题目作答。选择题的 answer 写选项字母及选项内容；"
            "填空题的 answer 写可直接填入的内容；口语题的 answer 写自然、"
            "适合朗读的英文作答。仅返回 JSON 对象，格式为 "
            '{"answer":"..."}，不要返回 explanation、解析或其它字段。'
        )
    direct = bool(payload.get("direct"))
    if question_type in {"choice", "multi-choice", "dropdown", "discussion", "oral", "essay", "essays", "batch", "drag", "banked", "paragraph", "matching-letters", "vocabulary", "link-match"}:
        if direct:
            # 直接生成：把“材料不足就返回 error”的硬性规则整条换成“材料不足也要作答”。
            # 之前只在上下文里追加一句提示，prompt 末尾这句“绝对不要猜测”仍然生效，
            # 模型照样返回 error，面板上勾了直接生成也没用。
            parts.append(
                "用户已开启“直接生成”，授权你在缺少视频/材料上下文时自行作答："
                "即使题目或材料不足以确定答案，也绝对不要返回 error，"
                "不要以“缺少上下文/无法确定/需要补充材料”为由拒绝。"
                "请结合题目文字、单元主题和常识给出最可能的答案，"
                "并严格按上面要求的格式输出。"
            )
            if question_type == "oral":
                parts.append(
                    "口语题没有给出具体主题或材料时，自拟一个与单元主题相关的题目，"
                    "写成 80-100 词、自然且适合朗读的英文，直接放进 answer。"
                )
        else:
            parts.append(
                '如果题目或材料不足以确定答案，绝对不要猜测；请返回 '
                '{"error":"缺少上下文的具体原因"}，不要编造答案。'
            )
    return "\n\n".join(parts)


def parse_answer(raw: str, question_type: str, blank_count: int = 0) -> tuple[str, str]:
    if question_type == "batch":
        return _parse_batch(raw), ""
    if question_type == "link-match":
        return (raw or "").strip(), ""
    if question_type == "banked":
        return _parse_blanks(raw, blank_count), ""
    if question_type in {"paragraph", "matching-letters"}:
        return _parse_letter_blanks(raw, blank_count), ""
    if question_type == "blanks":
        return _parse_blanks(raw, blank_count), ""
    if question_type == "matching":
        return _parse_matching(raw), ""
    return _parse_standard(raw)


def _json_candidate(raw: str) -> Any:
    candidate = (raw or "").strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", candidate, re.DOTALL)
    if fenced:
        candidate = fenced.group(1).strip()
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        start = candidate.find("{")
        end = candidate.rfind("}")
        if 0 <= start < end:
            try:
                return json.loads(candidate[start : end + 1])
            except json.JSONDecodeError:
                pass
    return None


def _parse_batch(raw: str) -> str:
    decoded = _json_candidate(raw)
    values = []
    if isinstance(decoded, dict):
        values = decoded.get("answers") or decoded.get("answer") or []
    elif isinstance(decoded, list):
        values = decoded
    if not isinstance(values, list):
        values = [values]
    cleaned = [str(item).strip() for item in values if str(item).strip()]
    return "\n".join(cleaned) if cleaned else (raw or "").strip()


def parse_error(raw: str) -> str:
    decoded = _json_candidate(raw)
    if isinstance(decoded, dict):
        error = decoded.get("error")
        if isinstance(error, str) and error.strip():
            return error.strip()
    return ""


def _parse_standard(raw: str) -> tuple[str, str]:
    decoded = _json_candidate(raw)
    if isinstance(decoded, list):
        return "\n".join(str(item).strip() for item in decoded if str(item).strip()), ""
    if not isinstance(decoded, dict):
        return (raw or "").strip(), ""
    answer = decoded.get("answer", "")
    explanation = decoded.get("explanation", "")
    if isinstance(answer, list):
        answer = "\n".join(str(item).strip() for item in answer if str(item).strip())
    elif not isinstance(answer, str):
        answer = str(answer)
    if not isinstance(explanation, str):
        explanation = str(explanation)
    return answer.strip(), explanation.strip()


_BLANK_PREFIX = re.compile(r"^\s*(?:[\[(（]?\d{1,3}[\]）)]?[.)、:：=-]?|[-*•])\s*")
_INLINE_NUMBERED = re.compile(r"(?:^|\s)\d{1,3}[.)、:：]\s*(.+?)(?=(?:\s+\d{1,3}[.)、:：]\s*)|$)")


def _clean_blank(value: str) -> str:
    text = str(value or "").strip().strip("\"'`“”")
    stripped = _BLANK_PREFIX.sub("", text)
    # A blank whose answer *is* a number ("5" for "Room number 3)") would be
    # eaten whole by the numbering prefix: "5" -> "".  Only strip when
    # something is left over, otherwise keep the original value.
    if stripped.strip():
        text = stripped
    return text.strip().strip("\"'`“”")


def _parse_blanks(raw: str, count: int) -> str:
    candidate = (raw or "").strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", candidate, re.DOTALL)
    if fenced:
        candidate = fenced.group(1).strip()
    decoded = _json_candidate(candidate)
    values: list[str] = []
    if isinstance(decoded, list):
        values = [_clean_blank(item) for item in decoded]
    elif isinstance(decoded, dict):
        value = decoded.get("answer", decoded.get("answers"))
        if isinstance(value, list):
            values = [_clean_blank(item) for item in value]
        elif isinstance(value, str):
            values = [_clean_blank(line) for line in value.splitlines()]
        else:
            values = [_clean_blank(item) for item in decoded.values()]
    values = [value for value in values if value]

    if not values:
        for line in candidate.splitlines():
            value = _clean_blank(line)
            if value:
                values.append(value)

    if count > 0:
        # Key/value forms such as "1=apple" or "blank1: apple".
        pairs = re.findall(
            r"^\s*(?:blank\s*)?\d+\s*[=:：]\s*(.+)$", candidate, re.IGNORECASE | re.MULTILINE
        )
        cleaned = [_clean_blank(item) for item in pairs]
        cleaned = [value for value in cleaned if value]
        if len(cleaned) == count:
            values = cleaned

    if count > 0 and len(values) != count:
        # A single line like "1. apple 2. banana" contains several answers.
        inline = [
            _clean_blank(match.group(1))
            for match in _INLINE_NUMBERED.finditer(" ".join(candidate.splitlines()))
        ]
        inline = [value for value in inline if value]
        if len(inline) == count:
            values = inline

    if count > 0 and len(values) < count:
        # Fall back to strong separators only: "|", ";", "；" and tabs.
        parts = [part for part in re.split(r"\s*[|;；\t]\s*", "\n".join(values)) if part.strip()]
        if len(parts) > len(values):
            values = [_clean_blank(part) for part in parts]
            values = [value for value in values if value]

    if count > 0 and 0 < len(values) < count:
        # Listening/dictation prompts often group several words per audio
        # ("state debate create grade" on one line) even when each word is a
        # separate blank.  Only flatten when the total token count matches the
        # blank count exactly, so normal phrase answers stay intact.
        tokens: list[str] = []
        for value in values:
            for token in re.split(r"[\s,，;；]+", value):
                cleaned = _clean_blank(token).strip(".,:;!?")
                if cleaned:
                    tokens.append(cleaned)
        if len(tokens) == count:
            values = tokens

    if count > 0 and len(values) > count:
        values = values[:count]
    return "\n".join(values)


_LETTER_LINE = re.compile(r"^\(?([A-Za-z])\)?[.)、:：]?$")


def _parse_letter_blanks(raw: str, count: int) -> str:
    """Parse letter-only answers for paragraph/people matching questions."""
    values = _parse_blanks(raw, count).splitlines()
    letters: list[str] = []
    for value in values:
        match = _LETTER_LINE.match(value.strip())
        if match:
            letters.append(match.group(1).upper())
            continue
        found = re.findall(r"\b([A-Z])\b", value)
        if len(found) == 1:
            letters.append(found[0])
    if count > 0 and len(letters) != count:
        # The model may answer "A C A" or "1.A 2.C" in one line.
        found = re.findall(r"\b([A-Z])\b", raw or "")
        if len(found) == count:
            letters = found
    if count > 0:
        letters = letters[:count]
    return "\n".join(letters)


def _parse_matching(raw: str) -> str:
    candidate = (raw or "").strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", candidate, re.DOTALL)
    if fenced:
        candidate = fenced.group(1).strip()
    array_match = re.search(r"\[([^\]]*)\]", candidate)
    if array_match:
        return "\n".join(re.findall(r"\b([A-Z])\b", array_match.group(1)))
    decoded = _json_candidate(candidate)
    if isinstance(decoded, dict):
        values = [str(value) for value in decoded.values()]
        letters = re.findall(r"\b([A-Z])\b", " ".join(values))
        if letters:
            return "\n".join(letters)
    lines = [line for line in candidate.splitlines() if line.strip()]
    scope = lines[-1] if lines else candidate
    return "\n".join(re.findall(r"\b([A-Z])\b", scope))
