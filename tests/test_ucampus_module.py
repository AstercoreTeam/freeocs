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
from freeocs.sdk import ChatResult, ModuleError
from freeocs.transports.browser_bridge import BrowserBridge

from .helpers import ROOT, make_paths

AGENT = ROOT / "packages" / "src" / "ucampus" / "web" / "page-agent.js"


class FakeLLM:
    def chat(self, messages, **kwargs):
        return ChatResult(
            message={"role": "assistant", "content": '{"answer":"B","explanation":"ok"}'}
        )

    def close(self) -> None:
        return None


class FakePageLLM:
    def chat(self, messages, **kwargs):
        return ChatResult(
            message={
                "role": "assistant",
                "content": (
                    '{"actions":['
                    '{"type":"click","index":0,"reason":"提交按钮"},'
                    '{"type":"click","index":1,"reason":"选择 B"}'
                    '],"answer":"B","explanation":"fallback"}'
                ),
            }
        )

    def close(self) -> None:
        return None


class FakeSequenceLLM:
    def __init__(self, replies: list[str]) -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []

    def chat(self, messages, **kwargs):
        self.prompts.append(str(messages[-1].get("content", "")))
        reply = self.replies.pop(0) if self.replies else ""
        return ChatResult(message={"role": "assistant", "content": reply})

    def close(self) -> None:
        return None


class FakeASR:
    def transcribe(self, audio, **kwargs):
        raise AssertionError("not used")


class FakeTTS:
    def synthesize(self, text, **kwargs):
        raise AssertionError("not used")


@pytest.fixture()
def ucampus_host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("FREEOCS_PACKAGES", "source")
    paths = make_paths(tmp_path)
    settings = SettingsStore(paths.settings_file)
    events = EventBus()
    registry = CapabilityRegistry()
    web = BrowserBridge()
    registry.register_core("web.bridge", web)
    manager = PackageManager(paths, settings, events, registry, web=web)
    manager.load_all()
    host = ModuleHost(manager, events, manager.asset_url)
    host.load()
    registry.register_provider("fake_llm", "llm.chat", FakeLLM(), title="fake")
    registry.set_binding("llm.chat", "fake_llm")
    try:
        yield host, registry, manager
    finally:
        host.close()
        manager.close()


def test_page_agent_bare_module_paths_are_prefixed() -> None:
    """面板开关/状态读写走裸路径，扩展只放行 /api/module/，必须自行补前缀。"""
    code = AGENT.read_text(encoding="utf-8")
    start = code.index("function modulePath(")
    end = code.index("function base64ToBlob(", start)
    section = code[start:end]
    assert 'if (!path.startsWith("/api/")) return `/api/module/ucampus${path}`;' in section
    # 保存失败要能看见，不能 catch 后静默。
    assert "开关没有保存" in code
    assert "function syncPanelToggles(" in code


def test_ucampus_loads_and_starts(ucampus_host) -> None:
    host, _registry, _manager = ucampus_host
    assert host.get("ucampus") is not None
    assert host.get("ucampus").available is True
    assert host.start("ucampus")["ok"] is True
    poll = host.handle_agent_request(
        "ucampus",
        "poll",
        {
            "client_id": "c1",
            "url": "https://course.unipus.cn/x",
            "title": "课程",
            "has_content": True,
            "running": False,
        },
    )
    assert poll["active"] is True
    assert poll["lease"] is True
    assert poll["command"]["action"] == "start"
    assert poll["command"]["run_id"]
    state = host.state("ucampus")
    assert state["running"] is True


def test_ucampus_skips_portal_tab_when_binding(ucampus_host, monkeypatch: pytest.MonkeyPatch) -> None:
    """门户页也匹配 *.unipus.cn，但它不跑 Agent：绑上去等于点了开始没反应。"""
    host, _registry, _manager = ucampus_host
    module = host.get("ucampus").module

    class FakeWeb:
        connected = True

        def __init__(self) -> None:
            self.target = ""

        def list_tabs(self, *, timeout: float = 3.0) -> list[dict[str, object]]:
            return [
                {"id": 1, "url": "https://ucloud.unipus.cn/portal", "active": True},
                {"id": 2, "url": "https://ucontent.unipus.cn/pc.html#/course", "active": False},
            ]

        def set_target(self, tab_id, *, timeout: float = 3.0) -> dict[str, object]:
            self.target = str(tab_id)
            return {}

    fake = FakeWeb()
    monkeypatch.setattr(module.ctx, "web", fake, raising=False)
    assert module._choose_target_tab() == "2"
    assert fake.target == "2"


def test_ucampus_binds_target_tab(ucampus_host) -> None:
    host, _registry, _manager = ucampus_host
    host.handle_agent_request("ucampus", "start", {"__tab_id": "101"})
    first = host.handle_agent_request(
        "ucampus",
        "poll",
        {
            "client_id": "client-101",
            "__tab_id": "101",
            "url": "https://course.unipus.cn/app/cmgt/resource-detail/1",
            "has_content": True,
            "is_course_detail": True,
        },
    )
    assert first["lease"] is True
    assert first["command"]["action"] == "start"
    assert first["command"]["run_id"]
    second = host.handle_agent_request(
        "ucampus",
        "poll",
        {
            "client_id": "client-202",
            "__tab_id": "202",
            "url": "https://course.unipus.cn/app/cmgt/resource-detail/2",
            "has_content": True,
            "is_course_detail": True,
        },
    )
    assert second["lease"] is False
    assert "不是当前控制页" in second["status"]


def test_ucampus_auto_start_on_course(ucampus_host) -> None:
    host, _registry, manager = ucampus_host
    manager.settings.save_section("ucampus", {"auto_start_on_course": True})
    poll = host.handle_agent_request(
        "ucampus",
        "poll",
        {
            "client_id": "auto-client",
            "url": "https://course.unipus.cn/app/cmgt/resource-detail/9",
            "title": "课程",
            "is_course_detail": True,
            "has_content": True,
            "running": False,
        },
    )
    assert poll["active"] is True
    assert poll["command"]["action"] == "start"
    assert poll["command"]["run_id"]
    assert "自动开始" in poll["status"]


def test_ucampus_answer(ucampus_host) -> None:
    host, _registry, _manager = ucampus_host
    host.start("ucampus")
    result = host.handle_agent_request(
        "ucampus",
        "answer",
        {
            "question": "Choose the best answer.",
            "options": ["A. one", "B. two"],
            "question_type": "choice",
        },
    )
    assert result["answer"] == "B"
    assert result["explanation"] == "ok"


def test_ucampus_poll_includes_settings(ucampus_host) -> None:
    host, _registry, _manager = ucampus_host
    poll = host.handle_agent_request(
        "ucampus",
        "poll",
        {"client_id": "c1", "url": "https://course.unipus.cn/x", "has_content": True},
    )
    assert poll["settings"]["auto_record_speaking"] is True


def test_ucampus_answer_retries_blank_count_mismatch(ucampus_host) -> None:
    host, registry, _manager = ucampus_host
    host.start("ucampus")
    llm = FakeSequenceLLM(["one", "one\ntwo\nthree"])
    registry.register_provider("seq_llm", "llm.chat", llm, title="seq")
    registry.set_binding("llm.chat", "seq_llm")

    result = host.handle_agent_request(
        "ucampus",
        "answer",
        {
            "question": "Fill in the blanks.",
            "question_type": "blanks",
            "blank_count": 3,
        },
    )

    assert result["answer"] == "one\ntwo\nthree"
    assert len(llm.prompts) == 2
    assert "恰好有 3 个空" in llm.prompts[1]


def test_ucampus_answer_direct_mode_retries_refusal(ucampus_host) -> None:
    host, registry, _manager = ucampus_host
    host.start("ucampus")
    llm = FakeSequenceLLM(
        [
            '{"error":"缺少视频内容，无法确定"}',
            '{"answer":"直接给出的答案","explanation":"direct"}',
        ]
    )
    registry.register_provider("seq_llm", "llm.chat", llm, title="seq")
    registry.set_binding("llm.chat", "seq_llm")

    result = host.handle_agent_request(
        "ucampus",
        "answer",
        {
            "question": "Discuss the questions about the video.",
            "question_type": "discussion",
            "direct": True,
        },
    )

    assert result["answer"] == "直接给出的答案"
    assert len(llm.prompts) == 2
    assert "不要返回 error" in llm.prompts[1]


def test_ucampus_answer_direct_from_settings(ucampus_host) -> None:
    """面板开关写的是设置；即使请求没带 direct，模块也要按设置走直接生成。"""
    host, registry, _manager = ucampus_host
    host.start("ucampus")
    host.handle_agent_request(
        "ucampus", "set-option", {"key": "direct_answer", "value": True}
    )
    llm = FakeSequenceLLM(
        [
            '{"error":"题目仅要求练习并录制口语，未提供演讲主题"}',
            '{"answer":"Good morning everyone. Today I want to talk about ..."}',
        ]
    )
    registry.register_provider("seq_llm", "llm.chat", llm, title="seq")
    registry.set_binding("llm.chat", "seq_llm")

    result = host.handle_agent_request(
        "ucampus",
        "answer",
        {
            "question": "Practice giving the talk. Record your talk and upload the recording.",
            "question_type": "oral",
        },
    )

    assert result["answer"].startswith("Good morning")
    # 第一次请求的 prompt 里就不该再出现“绝对不要猜测”。
    assert "绝对不要猜测" not in llm.prompts[0]
    assert "不要返回 error" in llm.prompts[0]


def test_ucampus_answer_without_direct_raises_on_refusal(ucampus_host) -> None:
    host, registry, _manager = ucampus_host
    host.start("ucampus")
    llm = FakeSequenceLLM(['{"error":"缺少视频内容，无法确定"}'])
    registry.register_provider("seq_llm", "llm.chat", llm, title="seq")
    registry.set_binding("llm.chat", "seq_llm")

    with pytest.raises(ModuleError, match="拒绝猜测"):
        host.handle_agent_request(
            "ucampus",
            "answer",
            {
                "question": "Discuss the questions about the video.",
                "question_type": "discussion",
            },
        )
    assert len(llm.prompts) == 1


def test_ucampus_answer_blank_mismatch_after_retry_raises(ucampus_host) -> None:
    host, registry, _manager = ucampus_host
    host.start("ucampus")
    llm = FakeSequenceLLM(["one", "one"])
    registry.register_provider("seq_llm", "llm.chat", llm, title="seq")
    registry.set_binding("llm.chat", "seq_llm")

    with pytest.raises(ModuleError, match="1 个填空答案，页面有 2 个空"):
        host.handle_agent_request(
            "ucampus",
            "answer",
            {
                "question": "Fill in the blanks.",
                "question_type": "blanks",
                "blank_count": 2,
            },
        )


def test_ucampus_waiting_and_finish(ucampus_host) -> None:
    host, _registry, _manager = ucampus_host
    host.start("ucampus")
    host.handle_agent_request(
        "ucampus",
        "report",
        {"status": "已填完，等待手动提交", "running": False, "completed": 3},
    )
    state = host.state("ucampus")
    assert state["state"] == "waiting"
    assert state["running"] is False
    assert state["stats"]["answered"] == 3
    host.handle_agent_request("ucampus", "finish", {"reason": "等待手动提交"})
    state = host.state("ucampus")
    assert state["running"] is False
    assert state["message"] == "等待手动提交"


def test_ucampus_page_fallback_saves_and_filters_submit(ucampus_host) -> None:
    host, registry, _manager = ucampus_host
    registry.register_provider("page_llm", "llm.chat", FakePageLLM(), title="page")
    registry.set_binding("llm.chat", "page_llm")
    payload = {
        "url": "https://course.unipus.cn/custom/1",
        "title": "自定义题型",
        "reason": "未识别题型",
        "question": "Which one?",
        "question_type": "unsupported",
        "html": "<html><body><button>提交</button><div>B. two</div></body></html>",
        "text": "Which one? B. two",
        "elements": [
            {"index": 0, "tag": "button", "kind": "clickable", "text": "提交"},
            {"index": 1, "tag": "div", "kind": "clickable", "text": "B. two"},
        ],
    }
    saved = host.handle_agent_request("ucampus", "save-page", payload)
    assert saved["page_path"]
    assert Path(saved["page_path"]).is_file()
    result = host.handle_agent_request(
        "ucampus",
        "answer-page",
        {**payload, "page_path": saved["page_path"]},
    )
    assert result["page_path"]
    saved = Path(result["page_path"])
    assert saved.is_file()
    assert "B. two" in saved.read_text(encoding="utf-8")
    assert [action["index"] for action in result["actions"]] == [1]
    assert result["answer"] == "B"


def test_ucampus_publish_shell_waits_for_content_frame(ucampus_host) -> None:
    host, _registry, _manager = ucampus_host
    host.handle_agent_request("ucampus", "start", {"__tab_id": "301"})
    shell_payload = {
        "client_id": "shell-301",
        "__tab_id": "301",
        "frame": "top",
        "url": "https://ucontent.unipus.cn/_ipublishpc_default/pc.html?x=1",
        "has_content": True,
    }

    shell = host.handle_agent_request("ucampus", "poll", shell_payload)

    assert shell["lease"] is False
    assert shell["command"] is None
    assert "等待内容帧" in shell["status"]

    frame = host.handle_agent_request(
        "ucampus",
        "poll",
        {
            "client_id": "ipub-301",
            "__tab_id": "301",
            "frame": "child",
            "url": "https://ipub.unipus.cn/learner/textbook/book/1",
            "has_content": True,
        },
    )
    assert frame["lease"] is True
    assert frame["command"]["action"] == "start"
    assert frame["command"]["run_id"]

    again = host.handle_agent_request("ucampus", "poll", shell_payload)
    assert again["lease"] is False


def test_ucampus_publish_shell_falls_back_after_timeout(ucampus_host) -> None:
    host, _registry, _manager = ucampus_host
    host.handle_agent_request("ucampus", "start", {"__tab_id": "302"})
    payload = {
        "client_id": "shell-302",
        "__tab_id": "302",
        "frame": "top",
        "url": "https://ucontent.unipus.cn/_ipublishpc_default/pc.html",
        "has_content": True,
    }

    first = host.handle_agent_request("ucampus", "poll", payload)
    assert first["command"] is None

    # The page-started run lives in its own per-tab session now.
    host.get("ucampus").sessions["302"]._activated_at -= 5
    second = host.handle_agent_request("ucampus", "poll", payload)

    assert second["lease"] is True
    assert second["command"]["action"] == "start"
    assert second["command"]["run_id"]


def test_page_agent_has_no_auto_submit() -> None:
    code = AGENT.read_text(encoding="utf-8")
    assert "waitingForManual" in code
    assert "publish.click" not in code
    assert "已确认提交弹窗" not in code
    # The safe navigation button list must not include submit labels.
    start = code.index("function pageActionButton()")
    end = code.index("function findSubmitButton()")
    section = code[start:end]
    assert '"提交"' not in section
    assert "confirmSubmitDialog" in code
    assert (
        "button.click();"
        not in code[
            code.index("async function confirmSubmitDialog") : code.index(
                "async function clickPageAction"
            )
        ]
    )
    assert "freeocs-ucampus-panel" in code
    assert "updateControlPanel" in code
    assert "runWebFallback" in code
    assert "answer-page" in code
    assert "isUnsafeActionLabel" in code
    assert "pageContextForModel" in code
    assert "正确答案：" in code
    assert "排序/匹配答案已显示在面板；请手动拖拽后提交" in code
    assert "window.confirm" in code
    assert "save-page" in code
    assert "radioGroups" in code
    assert "checkboxGroups" in code
    assert "isVoicePracticePage" in code
    assert "watchSubmitHandoff" in code
    assert "isContentOnlyPage" in code
    assert "foc-answer" in code
    assert "setPanelAnswer" in code
    assert "looksLikeFillPage" in code
    assert "waitForFillFields" in code
    assert "discussionEditorText" in code
    assert "pointerdown" in code
    assert "initialVideoWithQuestions" in code
    assert "videoWithQuestions && videoNeedsTranscript && !videoTranscript" in code
    assert "isPublishFrame" in code
    assert "processPublishGroups" in code
    publish_start = code.index("async function processPublishGroups")
    publish_end = code.index("async function processQuestion")
    publish_section = code[publish_start:publish_end]
    assert "question-submit" not in publish_section
    assert "isSubmitControl" not in publish_section


def test_page_agent_skips_quiz_summary_question() -> None:
    code = AGENT.read_text(encoding="utf-8")
    assert "function quizSummaryAction()" in code
    start = code.index("const summaryAction = quizSummaryAction();")
    end = code.index("const previewControls = answerControls();", start)
    section = code[start:end]
    assert "查看答题小结" in section
    assert "跳过当前题目" in section
    assert "summaryAction.click();" in section
    assert "skippedSummaryKey" in section


def test_page_agent_waits_for_dropdown_options() -> None:
    code = AGENT.read_text(encoding="utf-8")
    start = code.index("function optionDropdowns")
    end = code.index("function wordFromMediaUrl", start)
    section = code[start:end]
    # Empty wrappers must survive detection; U校园 mounts them before options.
    assert "needsOptions" in section
    assert ".filter((item) => item.trigger);" in section
    assert "item.options.length >= 2" not in section
    assert "function hydrateDropdown" in code
    assert "function hydrateDropdowns" in code
    assert "await hydrateDropdowns(controls);" in code
    assert "题目控件仍在加载" in code
    assert "下拉选项尚未加载完成" in code


def test_ucampus_coverage_writes_jsonl(ucampus_host) -> None:
    import json

    host, _registry, _manager = ucampus_host
    result = host.handle_agent_request(
        "ucampus",
        "coverage",
        {
            "phase": "leave",
            "step_key": "page-1",
            "url": "https://ucontent.unipus.cn/practice/1",
            "question_type": "dropdown",
            "classification": "answerable",
            "status": "skipped",
            "reason": "测试",
        },
    )
    path = Path(result["path"])
    assert path.is_file()
    record = json.loads(path.read_text(encoding="utf-8").splitlines()[-1])
    assert record["phase"] == "leave"
    assert record["step_key"] == "page-1"
    assert record["status"] == "skipped"
    assert record["ts"]


def test_page_agent_reports_page_coverage() -> None:
    code = AGENT.read_text(encoding="utf-8")
    assert "function coverageSnapshot()" in code
    assert "function beginCoveragePage(" in code
    assert "function finishCoveragePage(" in code
    assert "async function processQuestion()" in code
    assert "processQuestionInner()" in code
    assert 'request("/api/module/ucampus/coverage"' in code
    assert "coverageObserve();" in code
    assert "answered:" in code
    assert "skipped" in code
    assert "question_unrecognized" in code
    assert "const snapshot = coverageSnapshot();" in code
    assert "finishCoveragePage(record, outcome)" in code
    assert "}, record.snapshot);" in code


def test_page_agent_read_aloud_items_use_reply_container() -> None:
    code = AGENT.read_text(encoding="utf-8")
    assert ".question-reply-content" in code
    assert ".dialog-follow-question-wrapper" in code
    assert "depth < 6" in code
    assert "回放" in code


def test_page_agent_waits_for_dubbing_recorder_to_start() -> None:
    code = AGENT.read_text(encoding="utf-8")
    assert "function dubbingRecordState(item)" in code
    assert "async function waitDubbingRecordingStarted(" in code
    assert "录音未启动" in code
    assert "完整度为 0" in code
    assert "stroke-dashoffset" in code
    assert "state.progress > 0.02" in code
    assert "if (dubbingRecordState(item).started)" in code


def test_page_agent_retries_dubbing_below_sixty_and_cleans_text() -> None:
    code = AGENT.read_text(encoding="utf-8")
    assert "DUBBING_PASS_SCORE = 60" in code
    assert "Number(score) < DUBBING_PASS_SCORE" in code
    assert "低于 ${DUBBING_PASS_SCORE}" in code
    assert "function cleanDubbingText(" in code
    assert "function dubbingItemText(" in code
    assert "Your browser does not support the" in code
    assert "dubbingItemText(item)" in code
    assert "先跳过该词" in code
    assert "听写已填入" in code


def test_page_agent_reads_dialog_follow_full_sentence() -> None:
    """口语对话补全：练习状态下 scoop 只读，原文只能从 React props.rule 取。"""
    code = AGENT.read_text(encoding="utf-8")
    assert "function dialogFollowRuleFor(" in code
    # 真实页面上这个组件没有 type === "dialog-follow" 这个 prop，按它过滤会永远取不到原文。
    assert 'props.type !== "dialog-follow"' not in code
    assert "rule.lines[role.index]" in code
    assert "function dialogFollowRole(" in code
    # 分数在 .role-wrapper 的 .score-wrapper 上，条目不能停在 .question-reply-content。
    assert 'button.closest(".dialog-follow-question-wrapper .role-wrapper")' in code
    assert 'querySelector?.(".score-wrapper")' in code
    assert "按题目原文朗读" in code


def test_page_agent_batches_table_dropdowns_with_cell_context() -> None:
    code = AGENT.read_text(encoding="utf-8")
    assert 'const cell = wrapper.closest("td, th");' in code
    assert "划线部分：" in code
    assert "所有题目共用同一组选项" in code
    assert "每行只输出选项文本" in code
    assert '.replace(/^\\d+\\s*[.、)]\\s*/, "")' in code


def test_page_agent_skips_discussion_when_account_already_posted() -> None:
    code = AGENT.read_text(encoding="utf-8")
    assert "function currentUserPostedDiscussion()" in code
    assert "function currentUserName()" in code
    assert "function discussionAuthor(item)" in code
    assert "当前账号在本讨论区已有发布" in code
    assert "aria-label*='删除'" in code
    assert 'return "published"' in code
    assert "讨论答案已发布" in code


def test_page_agent_does_not_reanswer_submitted_pages() -> None:
    code = AGENT.read_text(encoding="utf-8")
    assert "function alreadySubmittedPage()" in code
    assert ".course-page-tip-time" in code
    assert "提交时间\\s*[:：]" in code
    assert "提交平均分|作答详情" in code
    assert "跳过重复作答" in code


def test_page_agent_uses_virtual_mouse_for_controls() -> None:
    code = AGENT.read_text(encoding="utf-8")
    assert "function virtualClick(element)" in code
    assert "pointerdown" in code and "mousedown" in code
    assert "virtualClick(pending.trigger)" in code
    assert "virtualClick(matched.input)" in code
    assert "virtualClick(item.button)" in code
    assert "virtualClick(action.element)" in code
    assert "if (visible(element)) virtualClick(element);" in code


def test_page_agent_drags_matching_answers() -> None:
    code = AGENT.read_text(encoding="utf-8")
    assert "sequence-reply-view-item-text" in code
    assert "排序/匹配正确答案" in code
    assert "sortable-list-wrapper" in code
    # 本地行为：匹配题优先自动拖拽，失败才退回手动。
    assert "dragMatchingOptions" in code
    assert "dragSortable" in code
    assert "已用虚拟鼠标完成匹配拖拽" in code
    assert "排序/匹配答案已显示在面板；请手动拖拽后提交" in code
    # 拖拽成功后提交前不再按“需要手动确认”拦截。
    assert '"matching" && !matchingDragged' in code


def test_page_agent_stop_survives_navigation_and_acks() -> None:
    code = AGENT.read_text(encoding="utf-8")
    # 远端的 manualStopAt：刷新/换页后仍然不自动重启。
    assert 'gmSet("manualStopAt", Date.now())' in code
    assert 'gmGet("manualStopAt", 0)' in code
    # 本地的 stopAutomation：中断请求、暂停媒体并向本地服务确认。
    start = code.index("function stopAutomation(")
    end = code.index("async function handleControllerCommand(", start)
    section = code[start:end]
    assert "abortActiveRequests()" in section
    assert "pausePageMedia()" in section
    assert "/api/module/ucampus/stopped" in section
    assert "run_id: currentRunId" in section
    # 两条停止入口都要走完整的 stopAutomation。
    assert 'stopAutomation("控制台请求停止")' in code
    assert 'stopAutomation("面板已停止")' in code


def test_page_agent_control_panel_is_draggable() -> None:
    code = AGENT.read_text(encoding="utf-8")
    assert 'data-foc="head"' in code
    assert "positionControlPanel" in code
    assert "clampControlPanelPosition" in code
    assert "saveControlPanelPosition" in code
    assert "resetControlPanelPosition" in code
    assert "setPointerCapture" in code
    assert "panelPosition" in code
    assert "dblclick" in code

def test_page_agent_detects_role_play_before_other_detectors() -> None:
    code = AGENT.read_text(encoding="utf-8")
    start = code.index("function answerControls(")
    tail = code[start + 1 :]
    end = start + 1 + tail.index("\n  function ")
    section = code[start:end]
    # Step 1 (role cards) and step 2 (recorder + dialogue) must both be recognised.
    assert ".question-role-play, .role-play-wrapper, .role-list-wrapper" in section
    assert "Start role-play|role-play part of the conversation" in section
    assert '"roleplay"' in section
    # 角色扮演页没有题干，不能先点页面动作跳过去。
    process_start = code.index("async function processQuestionInner(")
    process_end = code.index("const summaryAction", process_start)
    process_section = code[process_start:process_end]
    assert "earlyRolePlay" in process_section


def test_page_agent_records_role_play_line_by_line() -> None:
    code = AGENT.read_text(encoding="utf-8")
    start = code.index("async function answerRoleplay(")
    end = code.index("async function waitForUploadResult", start)
    section = code[start:end]
    # The learner's role is picked from the page, each line is gated on the
    # page recorder, and the segment is stopped on its own ring.
    assert ".role-list .role" in section
    assert ".record-seat" in section
    assert "pause-circle-player" in section
    assert "role-play-quiz .list-item-review" in section
    assert "__ucaDubbingStream" in section
    assert "/api/speech" in section
    # Every line must get a fresh MediaStream: the page recorder stops the
    # consumed stream's tracks after each take.
    assert "createMediaStreamDestination" in section
    assert "average < 75" in section
    assert "未提交" in section
    # The mic icon and the per-line ring are SVGs: click() does not exist on
    # SVGElement, so virtualClick has to dispatch a real click event.
    click_start = code.index("function virtualClick(")
    click_end = code.index("function writeText(", click_start)
    click_section = code[click_start:click_end]
    assert 'typeof element.click !== "function"' in click_section
    assert 'new MouseEvent("click"' in click_section

def test_ucampus_agent_state_roundtrip(ucampus_host) -> None:
    host, _registry, _manager = ucampus_host

    saved = host.handle_agent_request(
        "ucampus", "storage-save", {"data": {"panelPosition": {"left": 1, "top": 2}}}
    )
    assert saved == {"saved": True}

    loaded = host.handle_agent_request("ucampus", "storage-load", {})
    assert loaded["data"] == {"panelPosition": {"left": 1, "top": 2}}


def test_ucampus_set_option_updates_setting(ucampus_host) -> None:
    host, _registry, _manager = ucampus_host
    host.start("ucampus")

    host.handle_agent_request(
        "ucampus", "set-option", {"key": "direct_answer", "value": True}
    )

    poll = host.handle_agent_request(
        "ucampus", "poll", {"client_id": "c1", "has_content": True, "running": True}
    )
    assert poll["settings"]["direct_answer"] is True

def test_ucampus_prefers_next_header_task() -> None:
    code = AGENT.read_text(encoding="utf-8")
    assert "function nextHeaderTask()" in code
    assert "pc-header-tasks-row" in code
    assert "pc-header-task-activity" in code
    # 头部任务要排在侧边目录跳转之前
    assert code.index("const headerTask = nextHeaderTask();") < code.index(
        "const menu = nextMenuTarget();"
    )


def test_ucampus_detects_new_roleplay_layout() -> None:
    code = AGENT.read_text(encoding="utf-8")
    assert ".question-role-play, .role-play-wrapper, .role-list-wrapper" in code
    assert '".role-list .role"' in code
    assert "Start role-play" in code
