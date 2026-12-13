# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

from packages.src.ucampus.backend.module import UcampusModule
from packages.src.ucampus.backend.prompts import build_prompt, parse_answer


def test_choice_prompt_requests_json() -> None:
    prompt = build_prompt(
        {
            "question": "Choose the best answer.",
            "options": ["A. one", "B. two"],
            "question_type": "choice",
        }
    )
    assert "Choose the best answer." in prompt
    assert "A. one" in prompt
    assert '"answer"' in prompt


def test_blanks_prompt_count() -> None:
    prompt = build_prompt(
        {"question": "Fill in the blanks.", "question_type": "blanks", "blank_count": 3}
    )
    assert "3 个空" in prompt
    assert "3 行" in prompt


def test_multi_choice_prompt() -> None:
    prompt = build_prompt(
        {
            "question": "Choose all correct answers.",
            "options": ["A. one", "B. two", "C. three"],
            "question_type": "multi-choice",
        }
    )
    assert "多选题" in prompt
    assert "A, C" in prompt


def test_reading_context_is_included() -> None:
    prompt = build_prompt(
        {
            "question": "According to the passage, what is the main idea?",
            "options": ["A. one", "B. two"],
            "question_type": "choice",
            "context": "The full reading passage goes here.",
        }
    )
    assert "The full reading passage goes here." in prompt
    assert "补充材料" in prompt


def test_sorting_prompt_requests_sequence() -> None:
    prompt = build_prompt(
        {
            "question": "Arrange the following summaries in the order (1-6).",
            "question_type": "matching",
        }
    )
    assert "排序题" in prompt
    assert "C A D" in prompt


def test_parse_standard_json() -> None:
    assert parse_answer('{"answer":"B","explanation":"because"}', "choice") == ("B", "because")
    assert parse_answer('```json\n{"answer":"A"}\n```', "choice") == ("A", "")


def test_parse_blanks_lines() -> None:
    answer, _ = parse_answer("first\nsecond\nthird", "blanks", 3)
    assert answer == "first\nsecond\nthird"
    answer, _ = parse_answer("1. one\n2. two", "blanks", 2)
    assert answer == "one\ntwo"


def test_parse_blanks_inline_numbering_and_separators() -> None:
    assert parse_answer("1. apple 2. banana 3. cherry", "blanks", 3)[0] == ("apple\nbanana\ncherry")
    assert parse_answer("apple | banana | cherry", "blanks", 3)[0] == ("apple\nbanana\ncherry")
    assert parse_answer('{"answer":["a","b"]}', "blanks", 2)[0] == "a\nb"
    assert parse_answer("1=apple\n2=banana", "blanks", 2)[0] == "apple\nbanana"


def test_parse_blanks_keeps_extra_punctuation_but_strips_numbering() -> None:
    answer, _ = parse_answer("1) in the morning\n2) at night", "blanks", 2)
    assert answer == "in the morning\nat night"


def test_parse_blanks_keeps_numeric_answers() -> None:
    # Accommodation form blanks ("Room number 3)") are answered with a bare
    # number; stripping the "numbering prefix" used to turn "5" into "" and the
    # page then failed with "模型返回 2 个填空答案，页面有 3 个空".
    assert parse_answer("Lee\nJanet\n5", "blanks", 3)[0] == "Lee\nJanet\n5"
    assert parse_answer("5", "blanks", 1)[0] == "5"
    assert parse_answer("1. 5\n2. 7", "blanks", 2)[0] == "5\n7"


def test_parse_blanks_flattens_grouped_dictation_lines() -> None:
    # U校园 listening exercises put four target words on one audio line while
    # the page still has one input per word.
    raw = (
        "state debate create grade\n"
        "complete, recent, theme, compete.\n"
        "identify divide price kite\n"
        "vote promote note hope\n"
        "useful utilize unique university"
    )
    answer, _ = parse_answer(raw, "blanks", 20)
    assert answer.splitlines() == [
        "state", "debate", "create", "grade",
        "complete", "recent", "theme", "compete",
        "identify", "divide", "price", "kite",
        "vote", "promote", "note", "hope",
        "useful", "utilize", "unique", "university",
    ]


def test_parse_blanks_does_not_split_phrase_answers() -> None:
    answer, _ = parse_answer("in the morning\nat night\non time", "blanks", 3)
    assert answer == "in the morning\nat night\non time"


def test_blanks_prompt_without_count_is_generic() -> None:
    prompt = build_prompt({"question": "Fill in.", "question_type": "blanks", "blank_count": 0})
    assert "0 个空" not in prompt
    assert "多空填空题" in prompt


def test_parse_matching() -> None:
    assert parse_answer("D A B C", "matching")[0] == "D\nA\nB\nC"
    assert parse_answer('["D","A"]', "matching")[0] == "D\nA"


def test_banked_cloze_prompt_and_parse() -> None:
    prompt = build_prompt(
        {
            "question": "Fill in the blanks with the words below.",
            "options": ["in advance", "make the most of", "at the heart of"],
            "question_type": "banked",
            "blank_count": 3,
        }
    )
    assert "选词填空题" in prompt
    assert "词库" in prompt
    assert "3 个空" in prompt
    assert "3 行" in prompt
    assert parse_answer("1.in advance\n2.make the most of\n3.at the heart of", "banked", 3)[0] == (
        "in advance\nmake the most of\nat the heart of"
    )


def test_paragraph_match_prompt_and_parse() -> None:
    prompt = build_prompt(
        {
            "question": "Match each statement with the paragraph.",
            "options": ["A", "B", "C"],
            "question_type": "paragraph",
            "blank_count": 2,
        }
    )
    assert "段落信息匹配题" in prompt
    assert "每行一个" in prompt
    assert parse_answer("1.H 2.N", "paragraph", 2)[0] == "H\nN"
    assert parse_answer("H N", "paragraph", 2)[0] == "H\nN"
    assert parse_answer("1) a\n2) c", "paragraph", 2)[0] == "A\nC"


def test_letter_matching_prompt_and_parse() -> None:
    prompt = build_prompt(
        {
            "question": "Match the people to the answers.",
            "options": ["A", "B", "C", "D"],
            "question_type": "matching-letters",
            "blank_count": 3,
        }
    )
    assert "人物/陈述匹配题" in prompt
    assert "每个空只填一个字母" in prompt
    assert parse_answer("C\nA\nD", "matching-letters", 3)[0] == "C\nA\nD"
    assert parse_answer("1.C 2.A 3.D", "matching-letters", 3)[0] == "C\nA\nD"


def test_vocabulary_prompt() -> None:
    prompt = build_prompt(
        {
            "question": "abundant",
            "options": ["A. 丰富的", "B. 稀少的", "C. 精确的"],
            "question_type": "vocabulary",
        }
    )
    assert "词汇题" in prompt
    assert "中文释义" in prompt
    assert "选项字母" in prompt
    assert parse_answer('{"answer":"A"}', "vocabulary") == ("A", "")


def test_blank_answer_retry_covers_new_types() -> None:
    assert UcampusModule._needs_answer_retry("one\ntwo", "banked", 2) is False
    assert UcampusModule._needs_answer_retry("one", "banked", 2) is True
    assert UcampusModule._needs_answer_retry("H\nN", "paragraph", 2) is False
    assert UcampusModule._needs_answer_retry("C\nA\nD", "matching-letters", 3) is False


def test_link_match_prompt_and_parse() -> None:
    prompt = build_prompt(
        {
            "question": "1. Prompt one\n2. Prompt two",
            "options": ["A. Option A", "B. Option B"],
            "question_type": "link-match",
        }
    )
    assert "连线匹配题" in prompt
    assert "1.D 2.C" in prompt
    assert parse_answer("1.B 2.A", "link-match")[0] == "1.B 2.A"


def test_drag_prompt_and_parse() -> None:
    prompt = build_prompt(
        {"question": "Arrange the sentences in order.", "question_type": "drag"}
    )
    assert "拖动/排序题" in prompt


def test_direct_mode_replaces_refusal_instruction() -> None:
    """直接生成必须把“材料不足就返回 error”整条换掉，只追加一句提示没用。"""
    plain = build_prompt(
        {"question": "Discuss the video.", "question_type": "discussion"}
    )
    assert "绝对不要猜测" in plain
    assert '{"error"' in plain

    direct = build_prompt(
        {"question": "Discuss the video.", "question_type": "discussion", "direct": True}
    )
    assert "绝对不要猜测" not in direct
    assert "不要返回 error" in direct
    assert "直接生成" in direct

    oral = build_prompt(
        {
            "question": "Practice giving the talk. Record your talk and upload the recording.",
            "question_type": "oral",
            "direct": True,
        }
    )
    assert "绝对不要猜测" not in oral
    assert "自拟一个与单元主题相关的题目" in oral
    assert "80-100 词" in oral
    assert parse_answer("C A D F B E", "drag")[0] == "C A D F B E"
