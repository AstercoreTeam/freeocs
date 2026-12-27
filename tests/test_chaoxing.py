# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

from pathlib import Path

import pytest

from freeocs.capabilities import CapabilityRegistry
from freeocs.config import SettingsStore
from freeocs.events import EventBus
from freeocs.modules import ModuleHost
from freeocs.packages import PackageManager
from freeocs.sdk import ChatResult, ModuleError, OCRBlock, OCRResult

from .helpers import make_paths


class FakeWeb:
    connected = True

    def __init__(self) -> None:
        self.target = ""

    def list_tabs(self) -> list[dict[str, object]]:
        return [
            {
                "id": "42",
                "url": "https://mooc2-ans.chaoxing.com/mooc2-ans/mycourse/stu?courseid=1",
                "active": True,
            }
        ]

    def set_target(self, tab_id: str) -> dict[str, object]:
        self.target = tab_id
        return {"ok": True}

    def screenshot(self) -> dict[str, object]:
        return {"data_url": ONE_PIXEL_PNG}


class FakeLLM:
    def __init__(self, content: str | list[str] = '{"answers":["B"]}') -> None:
        self.contents = list(content) if isinstance(content, list) else [content]
        self.content = self.contents[0]
        self.calls: list[list[dict[str, object]]] = []

    def chat(self, messages, **kwargs):
        self.calls.append(list(messages))
        index = min(len(self.calls) - 1, len(self.contents) - 1)
        return ChatResult(message={"role": "assistant", "content": self.contents[index]})

    def close(self) -> None:
        return None


class FakeOCR:
    def __init__(self, text: str) -> None:
        self.text = text
        self.calls: list[bytes] = []

    def extract(self, image: bytes, *, language: str | None = None) -> OCRResult:
        self.calls.append(image)
        return OCRResult(
            text=self.text,
            blocks=[OCRBlock(text=line, box=(0, 0, 10, 10)) for line in self.text.splitlines()],
        )


def build_host(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    content: str | list[str] = '{"answers":["B"]}',
    ocr_text: str | None = None,
):
    monkeypatch.setenv("FREEOCS_PACKAGES", "source")
    paths = make_paths(tmp_path)
    settings = SettingsStore(paths.settings_file)
    events = EventBus()
    registry = CapabilityRegistry()
    web = FakeWeb()
    llm = FakeLLM(content)
    registry.register_core("web.bridge", web)
    registry.register_provider("fake_llm", "llm.chat", llm, title="fake")
    registry.set_binding("llm.chat", "fake_llm")
    if ocr_text is not None:
        registry.register_provider("fake_ocr", "media.ocr", FakeOCR(ocr_text), title="fake")
        registry.set_binding("media.ocr", "fake_ocr")
    manager = PackageManager(paths, settings, events, registry, web=web)
    manager.load_all()
    host = ModuleHost(manager, events, manager.asset_url)
    host.load()
    return host, manager, web, llm


def _take_answer_lease(host) -> None:
    host.start("chaoxing")
    poll = host.handle_agent_request(
        "chaoxing",
        "poll",
        {
            "client_id": "agent-1",
            "url": "https://mooc2-ans.chaoxing.com/mooc2-ans/mycourse/stu?courseid=1",
            "title": "军事课",
            "mode": "course",
            "has_content": True,
            "__tab_id": "42",
        },
    )
    assert poll["lease"] is True


def test_chaoxing_manifest_uses_browser_bridge(tmp_path: Path, monkeypatch) -> None:
    host, manager, _web, _llm = build_host(tmp_path, monkeypatch)
    try:
        entry = host.get("chaoxing")
        assert entry is not None
        assert entry.available is True
        assert entry.package.manifest.platform == "web"
        assert entry.package.manifest.requires == ["llm.chat", "web.bridge"]
        assert entry.package.manifest.page_agents[0]["matches"] == [
            "*://chaoxing.com/*",
            "*://*.chaoxing.com/*",
            "*://xuexitong.com/*",
            "*://*.xuexitong.com/*",
        ]
        settings = manager.settings.package_values("chaoxing")
        assert settings["auto_submit"] is False
        assert settings["auto_next_chapter"] is True
        assert settings["play_video"] is True
    finally:
        host.close()
        manager.close()


def test_chaoxing_page_agent_and_answer(tmp_path: Path, monkeypatch) -> None:
    host, manager, web, llm = build_host(tmp_path, monkeypatch)
    try:
        host.start("chaoxing")
        poll = host.handle_agent_request(
            "chaoxing",
            "poll",
            {
                "client_id": "agent-1",
                "url": "https://mooc2-ans.chaoxing.com/mooc2-ans/mycourse/stu?courseid=1",
                "title": "军事课",
                "mode": "course",
                "has_content": True,
                "__tab_id": "42",
            },
        )
        assert poll["lease"] is True
        assert poll["desired_running"] is True
        assert poll["auto_submit"] is False
        assert web.target == "42"

        other_tab = host.handle_agent_request(
            "chaoxing",
            "poll",
            {
                "client_id": "agent-2",
                "url": "https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId=2",
                "mode": "other",
                "has_content": False,
                "__tab_id": "99",
            },
        )
        assert other_tab["lease"] is False
        assert other_tab["desired_running"] is False

        with pytest.raises(ModuleError, match="自动化控制权"):
            host.handle_agent_request(
                "chaoxing",
                "event",
                {
                    "agent_id": "other-agent",
                    "__tab_id": "42",
                    "type": "finished",
                    "message": "伪造完成",
                },
            )
        assert host.state("chaoxing")["running"] is True

        answer = host.handle_agent_request(
            "chaoxing",
            "answer",
            {
                "agent_id": "agent-1",
                "__tab_id": "42",
                "url": "https://mooc2-ans.chaoxing.com/mooc2-ans/mycourse/stu?courseid=1",
                "question": {
                    "id": "q1",
                    "type": "single",
                    "stem": "1 + 1 = ?",
                    "options": [
                        {"key": "A", "text": "1"},
                        {"key": "B", "text": "2"},
                    ],
                    "blanks": 0,
                },
            },
        )
        assert answer["answers"] == ["B"]
        assert llm.calls
        assert host.state("chaoxing")["extra"]["last_answer"] == "B"
    finally:
        host.close()
        manager.close()


def test_chaoxing_accepts_new_content_tab_from_course_page(tmp_path: Path, monkeypatch) -> None:
    host, manager, web, _llm = build_host(tmp_path, monkeypatch)
    try:
        host.start("chaoxing")
        first = host.handle_agent_request(
            "chaoxing",
            "poll",
            {
                "client_id": "course-agent",
                "url": "https://mooc2-ans.chaoxing.com/mooc2-ans/mycourse/stu?courseid=1",
                "mode": "course",
                "has_content": True,
                "__tab_id": "42",
            },
        )
        assert first["lease"] is True

        chapter = host.handle_agent_request(
            "chaoxing",
            "poll",
            {
                "client_id": "chapter-agent",
                "url": "https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId=2",
                "mode": "chapter",
                "has_content": True,
                "__tab_id": "77",
            },
        )
        assert chapter["lease"] is True
        assert chapter["desired_running"] is True
        assert host.state("chaoxing")["extra"]["target_tab_id"] == "77"

        old = host.handle_agent_request(
            "chaoxing",
            "poll",
            {
                "client_id": "course-agent",
                "url": "https://mooc2-ans.chaoxing.com/mooc2-ans/mycourse/stu?courseid=1",
                "mode": "course",
                "has_content": True,
                "__tab_id": "42",
            },
        )
        assert old["lease"] is False
    finally:
        host.close()
        manager.close()


def test_chaoxing_rejects_non_site_and_non_lease_answer(tmp_path: Path, monkeypatch) -> None:
    host, manager, _web, _llm = build_host(tmp_path, monkeypatch)
    try:
        host.start("chaoxing")
        with pytest.raises(ModuleError, match="学习通网页"):
            host.handle_agent_request(
                "chaoxing",
                "poll",
                {"client_id": "agent-1", "url": "https://example.com", "has_content": True},
            )
        with pytest.raises(ModuleError, match="自动化控制权"):
            host.handle_agent_request(
                "chaoxing",
                "answer",
                {
                    "agent_id": "other-agent",
                    "url": "https://mooc1.chaoxing.com/work/doHomeWorkNew",
                    "question": {"type": "single", "stem": "题目", "options": []},
                },
            )
    finally:
        host.close()
        manager.close()


def test_chaoxing_storage_roundtrip_and_corruption_protection(
    tmp_path: Path, monkeypatch
) -> None:
    host, manager, _web, _llm = build_host(tmp_path, monkeypatch)
    try:
        module = host.get("chaoxing").module
        module.handle_agent_request(
            "storage-save",
            {"data": {"cx_course_url": "https://mooc2-ans.chaoxing.com/course/1"}},
        )
        loaded = module.handle_agent_request("storage-load", {})
        assert loaded["data"]["cx_course_url"].endswith("/course/1")

        module._storage_path.write_text("{", encoding="utf-8")
        with pytest.raises(ModuleError, match="学习通 页面状态"):
            module.handle_agent_request("storage-load", {})
        assert module._storage_path.read_text(encoding="utf-8") == "{"
    finally:
        host.close()
        manager.close()


@pytest.mark.parametrize(
    ("reply", "question_type", "blanks", "expected"),
    [
        ('{"answers":["B"]}', "single", 0, ["B"]),
        ("B", "judge", 0, ["B"]),
        ("答案是 B", "single", 0, ["B"]),
        ('{"answers":["A","C"]}', "multiple", 0, ["A", "C"]),
        ("AC", "multiple", 0, ["A", "C"]),
        ('{"answers":["hello","world"]}', "fill", 2, ["hello", "world"]),
        ("hello\nworld", "fill", 2, ["hello", "world"]),
    ],
)
def test_chaoxing_answer_parser(
    reply: str, question_type: str, blanks: int, expected: list[str]
) -> None:
    from packages.src.chaoxing.backend.module import _parse_answers

    assert _parse_answers(reply, question_type, blanks) == expected


def test_chaoxing_parse_answers_rejects_empty() -> None:
    from packages.src.chaoxing.backend.module import _parse_answers

    with pytest.raises(ModuleError):
        _parse_answers('{"answers":[]}', "single", 0)


OCR_SINGLE = """1 【单选题】
1999年5月7日午夜，以美国为首的( )悍然使用了5枚制导炸弹袭击了中华人民共和国驻南斯拉夫联盟共和国大使馆。
A、 华约
B、 北约
C、 北美联合组织
D、 欧洲共同体
"""

ONE_PIXEL_PNG = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def test_chaoxing_parse_ocr_question_single() -> None:
    from packages.src.chaoxing.backend.module import parse_ocr_question

    parsed = parse_ocr_question(OCR_SINGLE, type_hint="single", letters=["A", "B", "C", "D"])
    assert parsed["type"] == "single"
    assert "1999年5月7日" in parsed["stem"]
    assert "【单选题】" not in parsed["stem"]
    assert [option["key"] for option in parsed["options"]] == ["A", "B", "C", "D"]
    assert parsed["options"][1]["text"] == "北约"
    assert "A、" not in parsed["stem"]


def test_chaoxing_parse_ocr_question_merged_judge() -> None:
    from packages.src.chaoxing.backend.module import parse_ocr_question

    text = (
        "2 【判断题】 中国的国防政策是防御性的。\n"
        "A、对 B、错\n"
        "我的答案：A\n"
        "正确答案：A\n"
        "AI讲解"
    )
    parsed = parse_ocr_question(text, type_hint="single", letters=["A", "B"])
    assert parsed["type"] == "judge"
    assert [option["text"] for option in parsed["options"]] == ["对", "错"]
    assert "中国的国防政策" in parsed["stem"]
    assert "我的答案" not in parsed["stem"]


def test_chaoxing_parse_ocr_question_without_letters_and_type() -> None:
    from packages.src.chaoxing.backend.module import parse_ocr_question

    parsed = parse_ocr_question("以下哪项正确？\nA. 甲\nB. 乙\nC. 丙", type_hint="")
    assert parsed["type"] == "single"
    assert [option["key"] for option in parsed["options"]] == ["A", "B", "C"]
    assert parsed["options"][2]["text"] == "丙"


def test_chaoxing_parse_ocr_question_judge_without_separator() -> None:
    from packages.src.chaoxing.backend.module import parse_ocr_question

    text = (
        "1【判断题】中华民族5000年文明史，中国国防有丽日经天、有万国归附威震欧亚的光荣，"
        "但是也有积贫积弱、有国无防、山河破碎的残局。\n"
        "A广对\n"
        "B错"
    )
    parsed = parse_ocr_question(text, type_hint="judge", letters=["A", "B"])
    assert parsed["type"] == "judge"
    assert [option["text"] for option in parsed["options"]] == ["对", "错"]
    assert parsed["stem"].startswith("中华民族5000年文明史")
    assert "A对" not in parsed["stem"]


def test_chaoxing_parse_ocr_question_split_option_lines() -> None:
    from packages.src.chaoxing.backend.module import parse_ocr_question

    text = (
        "1【单选题】清朝前期中国的版图疆域西跨葱岭，西南一直到(的上游\n"
        "流域区域。\n"
        "A\n黄河\nB\n长江\nC\n印度\nD\n雅鲁藏布江"
    )
    parsed = parse_ocr_question(text, type_hint="single", letters=["A", "B", "C", "D"])
    assert [option["key"] for option in parsed["options"]] == ["A", "B", "C", "D"]
    assert parsed["options"][3]["text"] == "雅鲁藏布江"
    assert "流域区域" in parsed["stem"]
    assert "\nA\n" not in parsed["stem"]


def test_chaoxing_parse_ocr_question_kangxi_icon() -> None:
    from packages.src.chaoxing.backend.module import parse_ocr_question

    # OCR 把单选圈识别成康熙部首“⼴”（U+2F34），也要能解析出 A/B。
    parsed = parse_ocr_question("A\u2f34 对 B错", type_hint="judge", letters=["A", "B"])
    assert [option["key"] for option in parsed["options"]] == ["A", "B"]
    assert [option["text"] for option in parsed["options"]] == ["对", "错"]


def test_chaoxing_read_question_uses_ocr_provider(tmp_path: Path, monkeypatch) -> None:
    host, manager, _web, _llm = build_host(tmp_path, monkeypatch, ocr_text=OCR_SINGLE)
    try:
        module = host.get("chaoxing").module
        result = module.handle_agent_request(
            "read-question",
            {"image": ONE_PIXEL_PNG, "type": "single", "letters": ["A", "B", "C", "D"]},
        )
        assert result["stem"].startswith("1999年5月7日")
        assert result["options"][1] == {"key": "B", "text": "北约"}
        provider = module.ctx.optional("media.ocr")
        assert provider.calls and provider.calls[0][:8] == b"\x89PNG\r\n\x1a\n"
    finally:
        host.close()
        manager.close()


def test_chaoxing_read_question_rejects_bad_image(tmp_path: Path, monkeypatch) -> None:
    host, manager, _web, _llm = build_host(tmp_path, monkeypatch, ocr_text=OCR_SINGLE)
    try:
        module = host.get("chaoxing").module
        with pytest.raises(ModuleError, match="截图"):
            module.handle_agent_request("read-question", {"image": "data:image/png;base64,"})
    finally:
        host.close()
        manager.close()

# Real OCR output from a 学习通 chapter quiz screenshot ("人民军队的发展历程"),
# where RapidOCR returns the option letter *after* its text and sometimes drops
# some of them entirely.
OCR_LETTERS_AFTER_TEXT = """4.5人民军队的发展历程：土地革命战争
题量: 2  满分: 100.0
一.多选题 (共1题)
1【多选题】1927年,蒋介石、汪精卫相继叛变革命,分别在()和()宣布“清共”。
上海
A
武汉
B
南京
C"""


def test_chaoxing_parse_ocr_letters_after_text() -> None:
    from packages.src.chaoxing.backend.module import parse_ocr_question

    parsed = parse_ocr_question(
        OCR_LETTERS_AFTER_TEXT, type_hint="multiple", letters=["A", "B", "C", "D"]
    )

    assert parsed["type"] == "multiple"
    assert parsed["stem"] == "1927年,蒋介石、汪精卫相继叛变革命,分别在()和()宣布“清共”。"
    assert [item["key"] for item in parsed["options"]] == ["A", "B", "C"]
    assert [item["text"] for item in parsed["options"]] == ["上海", "武汉", "南京"]


def test_chaoxing_parse_ocr_without_letters() -> None:
    from packages.src.chaoxing.backend.module import parse_ocr_question

    text = OCR_LETTERS_AFTER_TEXT.replace("\nA\n", "\n").replace("\nB\n", "\n").replace("\nC", "")
    parsed = parse_ocr_question(text, type_hint="multiple", letters=[])

    assert [item["text"] for item in parsed["options"]] == ["上海", "武汉", "南京"]
    assert "()和()" in parsed["stem"]


def test_chaoxing_parse_ocr_keeps_normal_characters() -> None:
    """选项前的圆圈图标清理不能吃掉“广州/口罩”这类正常字。"""
    from packages.src.chaoxing.backend.module import parse_ocr_question

    parsed = parse_ocr_question(
        "中国的首都是（）\nA、北京\nB、上海\nC、广州", letters=["A", "B", "C"]
    )

    assert [item["text"] for item in parsed["options"]] == ["北京", "上海", "广州"]

def test_chaoxing_parse_batch_answers() -> None:
    from packages.src.chaoxing.backend.module import _parse_batch_answers

    questions = [
        {"index": 1, "type": "multiple", "blanks": 0},
        {"index": 2, "type": "single", "blanks": 0},
        {"index": 3, "type": "fill", "blanks": 2},
    ]
    reply = (
        '{"answers":[{"index":1,"answers":["A","B"]},{"index":2,"answers":["C"]},'
        '{"index":3,"answers":["北京","上海"]}]}'
    )

    parsed = _parse_batch_answers(reply, questions)

    assert parsed == {"1": ["A", "B"], "2": ["C"], "3": ["北京", "上海"]}


def test_chaoxing_parse_batch_answers_tolerates_fences_and_gaps() -> None:
    from packages.src.chaoxing.backend.module import _parse_batch_answers

    questions = [{"index": 1, "type": "single", "blanks": 0}, {"index": 2, "type": "single", "blanks": 0}]
    reply = "```json\n{\"answers\": [{\"index\": 2, \"answers\": [\"B\"]}]}\n```"

    parsed = _parse_batch_answers(reply, questions)

    assert parsed == {"2": ["B"]}


def test_chaoxing_answer_batch_endpoint(tmp_path: Path, monkeypatch) -> None:
    batch_reply = (
        '{"answers":[{"index":1,"answers":["B"]},{"index":2,"answers":["A"]}]}'
    )
    host, manager, _web, llm = build_host(tmp_path, monkeypatch, content=batch_reply)
    try:
        host.start("chaoxing")
        host.handle_agent_request(
            "chaoxing",
            "poll",
            {
                "client_id": "agent-1",
                "url": "https://mooc2-ans.chaoxing.com/mooc2-ans/mycourse/stu?courseid=1",
                "title": "军事课",
                "mode": "course",
                "has_content": True,
                "__tab_id": "42",
            },
        )

        result = host.handle_agent_request(
            "chaoxing",
            "answer-batch",
            {
                "agent_id": "agent-1",
                "__tab_id": "42",
                "url": "https://mooc2-ans.chaoxing.com/mooc2-ans/mycourse/stu?courseid=1",
                "questions": [
                    {"index": 1, "type": "single", "stem": "1+1=?", "options": [
                        {"key": "A", "text": "1"}, {"key": "B", "text": "2"}], "blanks": 0},
                    {"index": 2, "type": "single", "stem": "2+2=?", "options": [
                        {"key": "A", "text": "4"}, {"key": "B", "text": "5"}], "blanks": 0},
                ],
            },
        )

        assert result["answers"] == {"1": ["B"], "2": ["A"]}
        assert result["batch"] == 2
        assert len(llm.calls) == 1
        prompt = llm.calls[0][-1]["content"]
        assert "下面有 2 道题" in prompt
        assert "1+1=?" in prompt and "2+2=?" in prompt
    finally:
        host.close()
        manager.close()


def test_chaoxing_empty_single_reply_retries_then_succeeds(tmp_path: Path, monkeypatch) -> None:
    host, manager, _web, llm = build_host(
        tmp_path, monkeypatch, content=["   ", '{"answers":["B"]}']
    )
    try:
        _take_answer_lease(host)
        result = host.handle_agent_request(
            "chaoxing",
            "answer",
            {
                "agent_id": "agent-1",
                "__tab_id": "42",
                "url": "https://mooc1.chaoxing.com/work/doHomeWorkNew?courseId=1",
                "question": {
                    "id": "q1",
                    "type": "single",
                    "stem": "1 + 1 = ?",
                    "options": [{"key": "A", "text": "1"}, {"key": "B", "text": "2"}],
                    "blanks": 0,
                },
            },
        )
        assert result["answers"] == ["B"]
        assert len(llm.calls) == 2
        assert "上一次返回为空" in llm.calls[1][-1]["content"]
    finally:
        host.close()
        manager.close()


def test_chaoxing_empty_single_reply_twice_raises(tmp_path: Path, monkeypatch) -> None:
    host, manager, _web, llm = build_host(tmp_path, monkeypatch, content=["", "   "])
    try:
        _take_answer_lease(host)
        with pytest.raises(ModuleError, match="空响应"):
            host.handle_agent_request(
                "chaoxing",
                "answer",
                {
                    "agent_id": "agent-1",
                    "__tab_id": "42",
                    "url": "https://mooc1.chaoxing.com/work/doHomeWorkNew?courseId=1",
                    "question": {
                        "id": "q1",
                        "type": "single",
                        "stem": "1 + 1 = ?",
                        "options": [{"key": "A", "text": "1"}, {"key": "B", "text": "2"}],
                        "blanks": 0,
                    },
                },
            )
        assert len(llm.calls) == 2
        assert "上一次返回为空" in llm.calls[1][-1]["content"]
    finally:
        host.close()
        manager.close()


def test_chaoxing_empty_batch_reply_retries_then_succeeds(tmp_path: Path, monkeypatch) -> None:
    batch_reply = '{"answers":[{"index":1,"answers":["B"]},{"index":2,"answers":["A"]}]}'
    host, manager, _web, llm = build_host(tmp_path, monkeypatch, content=["", batch_reply])
    try:
        _take_answer_lease(host)
        result = host.handle_agent_request(
            "chaoxing",
            "answer-batch",
            {
                "agent_id": "agent-1",
                "__tab_id": "42",
                "url": "https://mooc1.chaoxing.com/work/doHomeWorkNew?courseId=1",
                "questions": [
                    {
                        "index": 1,
                        "type": "single",
                        "stem": "1 + 1 = ?",
                        "options": [{"key": "A", "text": "1"}, {"key": "B", "text": "2"}],
                        "blanks": 0,
                    },
                    {
                        "index": 2,
                        "type": "single",
                        "stem": "2 + 2 = ?",
                        "options": [{"key": "A", "text": "4"}, {"key": "B", "text": "5"}],
                        "blanks": 0,
                    },
                ],
            },
        )
        assert result["answers"] == {"1": ["B"], "2": ["A"]}
        assert len(llm.calls) == 2
        assert "上一次返回为空" in llm.calls[1][-1]["content"]
    finally:
        host.close()
        manager.close()


def test_chaoxing_empty_batch_reply_twice_raises(tmp_path: Path, monkeypatch) -> None:
    host, manager, _web, llm = build_host(tmp_path, monkeypatch, content=["   ", ""])
    try:
        _take_answer_lease(host)
        with pytest.raises(ModuleError, match="空响应"):
            host.handle_agent_request(
                "chaoxing",
                "answer-batch",
                {
                    "agent_id": "agent-1",
                    "__tab_id": "42",
                    "url": "https://mooc1.chaoxing.com/work/doHomeWorkNew?courseId=1",
                    "questions": [
                        {
                            "index": 1,
                            "type": "single",
                            "stem": "1 + 1 = ?",
                            "options": [{"key": "A", "text": "1"}, {"key": "B", "text": "2"}],
                            "blanks": 0,
                        }
                    ],
                },
            )
        assert len(llm.calls) == 2
    finally:
        host.close()
        manager.close()


def test_chaoxing_question_log_writes_structured_records(tmp_path: Path, monkeypatch) -> None:
    from packages.src.chaoxing.backend.question_log import QuestionLog

    log = QuestionLog(tmp_path / "question-log")

    path = log.append({"kind": "ocr", "index": 1, "stem": "题干", "options": [{"key": "A", "text": "甲"}]})
    log.append({"kind": "answer", "index": 1, "answers": ["A"]})

    assert path and Path(path).is_file()
    records = log.tail(10)
    assert [record["kind"] for record in records] == ["ocr", "answer"]
    assert records[0]["stem"] == "题干"
    assert records[1]["answers"] == ["A"]


def test_chaoxing_question_log_drops_invalid_records(tmp_path: Path) -> None:
    from packages.src.chaoxing.backend.question_log import QuestionLog

    log = QuestionLog(tmp_path / "question-log")

    assert log.append({}) == ""
    assert log.append({"bad": object()}) == ""
    assert log.tail(5) == []


def test_chaoxing_question_log_off_by_default(tmp_path: Path, monkeypatch) -> None:
    host, manager, _web, _llm = build_host(tmp_path, monkeypatch, ocr_text="题干\nA\n甲\nB\n乙")
    try:
        module = host.get("chaoxing").module
        module.handle_agent_request(
            "read-question", {"image": ONE_PIXEL_PNG, "type": "single", "letters": ["A", "B"]}
        )

        folder = manager.paths.package_data("chaoxing") / "question-log"
        assert not list(folder.glob("*.jsonl")) if folder.is_dir() else True
    finally:
        host.close()
        manager.close()


def test_chaoxing_question_log_when_enabled(tmp_path: Path, monkeypatch) -> None:
    host, manager, _web, _llm = build_host(tmp_path, monkeypatch, ocr_text="题干\nA\n甲\nB\n乙")
    try:
        manager.settings.save_section("chaoxing", {"question_log": True})
        module = host.get("chaoxing").module
        module.handle_agent_request(
            "read-question",
            {"image": ONE_PIXEL_PNG, "type": "single", "letters": ["A", "B"], "index": 3},
        )

        folder = manager.paths.package_data("chaoxing") / "question-log"
        files = list(folder.glob("*.jsonl"))
        assert files, "question_log 开启后应当写入文件"
        content = files[0].read_text(encoding="utf-8")
        assert '"kind": "ocr"' in content
        assert '"index": 3' in content
        assert "题干" in content
    finally:
        host.close()
        manager.close()


def test_chaoxing_skip_toggles_live_in_console_settings(tmp_path: Path, monkeypatch) -> None:
    host, manager, _web, _llm = build_host(tmp_path, monkeypatch)
    try:
        host.start("chaoxing")
        section = manager.settings.section("chaoxing")
        fields = {field["key"]: field for field in section["fields"]}
        assert fields["skip_video"]["type"] == "boolean"
        assert fields["skip_answer"]["type"] == "boolean"
        assert fields["skip_video"]["default"] is False
        assert fields["skip_answer"]["default"] is False

        manager.settings.save_section("chaoxing", {"skip_video": True, "skip_answer": True})
        values = manager.settings.package_values("chaoxing")
        assert values["skip_video"] is True
        assert values["skip_answer"] is True

        poll = host.handle_agent_request(
            "chaoxing",
            "poll",
            {
                "client_id": "agent-1",
                "url": "https://mooc2-ans.chaoxing.com/mooc2-ans/mycourse/stu?courseid=1",
                "mode": "course",
                "has_content": True,
                "__tab_id": "42",
            },
        )
        assert poll["settings"]["skip_video"] is True
        assert poll["settings"]["skip_answer"] is True
    finally:
        host.close()
        manager.close()

def test_chaoxing_video_only_and_no_replay() -> None:
    import json

    manifest = json.loads(
        (Path(__file__).resolve().parent.parent / "packages/src/chaoxing/manifest.json")
        .read_text(encoding="utf-8")
    )
    keys = {field["key"]: field for section in manifest["settings"] for field in section["fields"]}
    assert keys["video_only"]["type"] == "boolean"
    assert keys["video_only"]["default"] is False

    agent = (
        Path(__file__).resolve().parent.parent / "packages/src/chaoxing/web/page-agent.js"
    ).read_text(encoding="utf-8")
    assert "CFG.videoOnly = settings.video_only === true" in agent
    assert "仅自动播放视频：跳过本页题目" in agent
    assert "仅自动播放视频：跳过题目页" in agent
    assert "function videoAlreadyDone(video)" in agent
    assert "function markVideoPlayed(video)" in agent
    assert "foc-cx-played-videos" in agent
    assert "视频已完成，跳过重复播放" in agent


def test_chaoxing_dismisses_pending_task_dialog() -> None:
    agent = (
        Path(__file__).resolve().parent.parent / "packages/src/chaoxing/web/page-agent.js"
    ).read_text(encoding="utf-8")
    assert "function findPendingTaskDialog()" in agent
    assert "还有任务点未完成" in agent
    assert "选择“${pendingDialog.label}”" in agent or "pendingDialog.label" in agent


def test_chaoxing_views_document_tasks_once() -> None:
    import json

    root = Path(__file__).resolve().parent.parent
    manifest = json.loads((root / "packages/src/chaoxing/manifest.json").read_text(encoding="utf-8"))
    keys = {field["key"]: field for section in manifest["settings"] for field in section["fields"]}
    assert keys["auto_view_document"]["type"] == "boolean"
    assert keys["auto_view_document"]["default"] is True

    agent = (root / "packages/src/chaoxing/web/page-agent.js").read_text(encoding="utf-8")
    assert "CFG.autoViewDocument = settings.auto_view_document !== false" in agent
    assert "function findDocTask()" in agent
    assert "async function viewDocumentTask(task)" in agent
    assert "foc-cx-viewed-docs" in agent
    assert "文档/PPT 已完成，跳过重复浏览" in agent


def test_chaoxing_plays_every_video_on_the_page() -> None:
    agent = (
        Path(__file__).resolve().parent.parent / "packages/src/chaoxing/web/page-agent.js"
    ).read_text(encoding="utf-8")
    assert "function pageVideos()" in agent
    assert "async function scrollVideoIntoView(video)" in agent
    assert "async function waitVideoReady(video" in agent
    assert "本页检测到 ${pendingVideos.length} 个视频任务点" in agent
    # 已完成的判断只看播放器自己的界面文本，避免父页面“已完成”误伤同页其它视频
    assert "video.ownerDocument?.body?.innerText" in agent


def test_chaoxing_kicks_lazy_video_player() -> None:
    agent = (
        Path(__file__).resolve().parent.parent / "packages/src/chaoxing/web/page-agent.js"
    ).read_text(encoding="utf-8")
    assert "function kickVideoPlayer(video)" in agent
    assert "vjs-big-play-button" in agent
    assert "视频地址为空，跳过该视频" in agent
    assert "视频尚未加载出时长，本轮先跳过" not in agent


def test_chaoxing_skips_finished_task_points_and_advances() -> None:
    agent = (
        Path(__file__).resolve().parent.parent / "packages/src/chaoxing/web/page-agent.js"
    ).read_text(encoding="utf-8")
    # 任务点完成标记来自 knowledge/cards 的 .ans-attach-ct / aria-label，而不是播放器
    for needle in (
        "function taskCardOf(node)",
        "function taskCardFinished(card)",
        "ans-job-finished",
        "任务点已完成",
        "任务点未完成",
        "function taskTabState()",
        "function activeChapterCards(",
        "function advanceAfterTaskPoint(",
        "function chapterCatalogInfo()",
        "function gotoNextChapter(",
        "function nextUnfinishedChapter(",
        "foc-cx-visited-chapters",
        "任务点已完成，跳过（第 ${tabs.activeIndex + 1}/${tabs.items.length} 个任务点）",
        "切换到第 ${index + 1}/${total} 个任务点",
        "进入下一章：${title}",
        "等待章节内容加载…",
    ):
        assert needle in agent
    # 已完成的视频不再触发加载/播放，且读取文档任务时同时看卡片完成标记
    assert "if (card && taskCardFinished(card)) return true;" in agent
    assert "Boolean(card && taskCardFinished(card)) || /已看完|已学完|已完成/" in agent
    # “当前章节还有任务点未完成”弹窗：真实 mooc1 页面的结构是 .jobFinishTip
    assert ".jobFinishTip" in agent
    assert "nextChapter" in agent
    # 不要再用单一的“已完成”文本误把播放器外层的其它任务点算进来
    assert "video.ownerDocument?.body?.innerText" in agent


def test_chaoxing_page_agent_blocks_submit_for_empty_answers() -> None:
    agent = (
        Path(__file__).resolve().parent.parent / "packages/src/chaoxing/web/page-agent.js"
    ).read_text(encoding="utf-8")
    for needle in (
        "const AGENT_VERSION = '0.1.19';",
        "function questionAnsweredNow(question)",
        "function quizAnswerAudit()",
        "function isFatalModelError(error)",
        "if (audit.remaining > 0 || failedQuestions.size > 0)",
        "已阻止自动提交",
        "提交前检查未通过",
        "if (outcome === 'incomplete')",
        "setStatus('模型认证失败，未提交')",
        "答题未完成，已阻止提交",
    ):
        assert needle in agent


def test_chaoxing_refreshes_and_replays_video_ten_times_before_pausing() -> None:
    import json

    root = Path(__file__).resolve().parent.parent
    manifest = json.loads((root / "packages/src/chaoxing/manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == "0.1.19"
    agent = (root / "packages/src/chaoxing/web/page-agent.js").read_text(encoding="utf-8")
    for needle in (
        "const AGENT_VERSION = '0.1.19';",
        "const VIDEO_REFRESH_MAX_RETRIES = 10;",
        "const VIDEO_REFRESH_INTERVAL_MS = 10000;",
        "const VIDEO_REFRESH_STATE_KEY = 'foc-cx-video-refresh-retry';",
        "async function handleVideoPlaybackFailure(video, reason)",
        "await sleep(VIDEO_REFRESH_INTERVAL_MS);",
        "location.reload();",
        "function pauseAfterVideoRetries(video, reason, attempts)",
        "已暂停进程",
        "async function restoreVideoRefreshTab(retryUi)",
        "clearVideoRefreshRetry();",
        "所有可用线路均已尝试，仍无法播放",
        "检测到视频刷新重试状态：开始第 ${attempt}/${VIDEO_REFRESH_MAX_RETRIES} 次刷新后的重新播放",
    ):
        assert needle in agent
    # 所有线路必须在一次 switchVideoLine 内依次试完，全部失败才刷新，不能只试一条就刷新。
    switch_body = agent.split("async function switchVideoLine()", 1)[1].split(
        "const PLAYED_VIDEO_KEY", 1
    )[0]
    assert "while (!S.stopped && switches < 24)" in switch_body
    assert "if (!next) {" in switch_body
    assert "return null;" in switch_body
    assert "switchVideoLine();" in agent.split("async function playVideoToEnd(video)", 1)[1]


def test_chaoxing_video_refresh_exhausted_stops_automation(
    tmp_path: Path, monkeypatch
) -> None:
    host, manager, _web, _llm = build_host(tmp_path, monkeypatch)
    try:
        host.start("chaoxing")
        poll = host.handle_agent_request(
            "chaoxing",
            "poll",
            {
                "client_id": "agent-video",
                "url": "https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId=900",
                "title": "章节学习",
                "mode": "chapter",
                "has_content": True,
                "__tab_id": "42",
            },
        )
        assert poll["desired_running"] is True
        host.handle_agent_request(
            "chaoxing",
            "event",
            {
                "agent_id": "agent-video",
                "__tab_id": "42",
                "type": "stopped",
                "message": "视频切换线路并刷新重试 10 次仍无法播放，已暂停进程",
            },
        )
        state = host.state("chaoxing")
        assert state["running"] is False
        assert state["extra"]["active"] is False
        assert "刷新重试 10 次" in state["message"]
        assert "已暂停进程" in state["message"]
        stopped_poll = host.handle_agent_request(
            "chaoxing",
            "poll",
            {
                "client_id": "agent-video",
                "url": "https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId=900",
                "mode": "chapter",
                "has_content": True,
                "__tab_id": "42",
            },
        )
        assert stopped_poll["desired_running"] is False
        # 暂停后允许用户再次点“开始”，启动一轮全新的重试计数。
        host.start("chaoxing")
        restarted = host.handle_agent_request(
            "chaoxing",
            "poll",
            {
                "client_id": "agent-video-2",
                "url": "https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId=900",
                "mode": "chapter",
                "has_content": True,
                "__tab_id": "42",
            },
        )
        assert restarted["desired_running"] is True
    finally:
        host.close()
        manager.close()


def test_chaoxing_start_from_page_grants_lease_and_preserves_progress(
    tmp_path: Path, monkeypatch
) -> None:
    host, manager, web, _llm = build_host(tmp_path, monkeypatch)
    try:
        res = host.handle_agent_request(
            "chaoxing",
            "start",
            {"client_id": "agent-panel", "__tab_id": "77"},
        )
        assert web.target == "77"
        assert isinstance(res.get("revision"), int) and res["revision"] >= 1

        # 即使当前页刚加载完 has_content=False，悬浮窗点开始后也不会立刻丢租约
        poll = host.handle_agent_request(
            "chaoxing",
            "poll",
            {
                "client_id": "agent-panel",
                "url": "https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId=2",
                "title": "章节学习",
                "mode": "chapter",
                "has_content": False,
                "__tab_id": "77",
            },
        )
        assert poll["lease"] is True
        assert poll["desired_running"] is True

        host.handle_agent_request(
            "chaoxing",
            "event",
            {
                "agent_id": "agent-panel",
                "__tab_id": "77",
                "type": "status",
                "status": {
                    "url": "https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId=2",
                    "mode": "chapter",
                    "running": True,
                    "status": "播放中 1:20 / 5:00（4×）",
                },
            },
        )
        # 后续轮询不应覆盖进度文案
        host.handle_agent_request(
            "chaoxing",
            "poll",
            {
                "client_id": "agent-panel",
                "url": "https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId=2",
                "title": "章节学习",
                "mode": "chapter",
                "has_content": True,
                "__tab_id": "77",
            },
        )
        state = host.state("chaoxing")
        assert state["message"] == "播放中 1:20 / 5:00（4×）"
        assert state["extra"]["connected"] is True
    finally:
        host.close()
        manager.close()


def test_chaoxing_batch_partial_retry_merges_and_keeps_first_answers(
    tmp_path: Path, monkeypatch
) -> None:
    first_reply = '{"answers":[{"index":1,"answers":["B"]}]}'
    second_reply = '{"answers":[{"index":2,"answers":["A"]}]}'
    host, manager, _web, llm = build_host(
        tmp_path, monkeypatch, content=[first_reply, second_reply]
    )
    try:
        _take_answer_lease(host)
        result = host.handle_agent_request(
            "chaoxing",
            "answer-batch",
            {
                "agent_id": "agent-1",
                "__tab_id": "42",
                "url": "https://mooc1.chaoxing.com/work/doHomeWorkNew?courseId=1",
                "questions": [
                    {
                        "index": 1,
                        "type": "single",
                        "stem": "1 + 1 = ?",
                        "options": [{"key": "A", "text": "1"}, {"key": "B", "text": "2"}],
                        "blanks": 0,
                    },
                    {
                        "index": 2,
                        "type": "single",
                        "stem": "2 + 2 = ?",
                        "options": [{"key": "A", "text": "4"}, {"key": "B", "text": "5"}],
                        "blanks": 0,
                    },
                ],
            },
        )
        assert result["answers"] == {"1": ["B"], "2": ["A"]}
        assert len(llm.calls) == 2
        # 重试只问漏掉的第 2 题
        retry_prompt = llm.calls[1][-1]["content"]
        assert "2 + 2 = ?" in retry_prompt
        assert "1 + 1 = ?" not in retry_prompt
    finally:
        host.close()
        manager.close()


def test_chaoxing_batch_partial_retry_empty_preserves_first_answers(
    tmp_path: Path, monkeypatch
) -> None:
    first_reply = '{"answers":[{"index":1,"answers":["B"]}]}'
    host, manager, _web, llm = build_host(tmp_path, monkeypatch, content=[first_reply, "   "])
    try:
        _take_answer_lease(host)
        result = host.handle_agent_request(
            "chaoxing",
            "answer-batch",
            {
                "agent_id": "agent-1",
                "__tab_id": "42",
                "url": "https://mooc1.chaoxing.com/work/doHomeWorkNew?courseId=1",
                "questions": [
                    {
                        "index": 1,
                        "type": "single",
                        "stem": "1 + 1 = ?",
                        "options": [{"key": "A", "text": "1"}, {"key": "B", "text": "2"}],
                        "blanks": 0,
                    },
                    {
                        "index": 2,
                        "type": "single",
                        "stem": "2 + 2 = ?",
                        "options": [{"key": "A", "text": "4"}, {"key": "B", "text": "5"}],
                        "blanks": 0,
                    },
                ],
            },
        )
        assert result["answers"] == {"1": ["B"]}
        assert len(llm.calls) == 2
    finally:
        host.close()
        manager.close()


def test_chaoxing_parse_ocr_preserves_multiline_options_and_stops_at_footer() -> None:
    from packages.src.chaoxing.backend.module import parse_ocr_question

    text = (
        "1【单选题】以下关于中国特色社会主义的说法正确的是（）\n"
        "A、坚持党的领导、人民当家作主、\n"
        "依法治国有机统一\n"
        "B、仅靠市场自发调节\n"
        "我的答案：A\n"
        "正确答案：A\n"
        "AI讲解"
    )
    parsed = parse_ocr_question(text, type_hint="single", letters=["A", "B"])
    assert parsed["options"] == [
        {"key": "A", "text": "坚持党的领导、人民当家作主、依法治国有机统一"},
        {"key": "B", "text": "仅靠市场自发调节"},
    ]


def test_chaoxing_screenshot_aligns_sender_tab(tmp_path: Path, monkeypatch) -> None:
    host, manager, web, _llm = build_host(tmp_path, monkeypatch)
    try:
        res = host.handle_agent_request("chaoxing", "screenshot", {"__tab_id": "88"})
        assert res["data_url"].startswith("data:image/")
        assert web.target == "88"
    finally:
        host.close()
        manager.close()


def test_chaoxing_page_agent_bugfixes_present() -> None:
    agent = (
        Path(__file__).resolve().parent.parent / "packages/src/chaoxing/web/page-agent.js"
    ).read_text(encoding="utf-8")
    for needle in (
        "function richTextEditors(root)",
        "function taskCardUnfinished(card)",
        "proto.get.call(SPEED_GUARD.video)",
        "keys.splice(1)",
        "client_id: S.agentId",
        "let polling = false;",
        "const ownFrame = doc?.defaultView?.frameElement;",
        "const effectiveType = item.ask.type || item.question.type;",
    ):
        assert needle in agent
