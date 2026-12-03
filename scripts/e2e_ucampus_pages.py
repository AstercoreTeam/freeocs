# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Page-level E2E checks for the U校园 page agent.

Unlike ``scripts/e2e_ucampus.py`` this harness does not start the app or the
extension: it loads ``packages/src/ucampus/web/page-agent.js`` into local
fixture pages with a stubbed ``window.__freeocs`` bridge.  That makes the two
regressions that used to freeze the courseware tab reproducible offline:

* a Mini-lecture page whose video player mounts a few seconds after the SPA
  route change must still be detected and played;
* an already-submitted Practice page must advance with one click per tab
  instead of re-clicking the same tab until the renderer is saturated.

Usage::

    .venv\\Scripts\\python.exe scripts/e2e_ucampus_pages.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENT = ROOT / "packages" / "src" / "ucampus" / "web" / "page-agent.js"
THORIUM = ROOT / "data" / "chromium" / "thorium.exe"

STUB = r"""
(() => {
  const state = { logs: [], commands: [{ action: "start" }], requests: [], answerBodies: [] };
  window.__focTest = state;
  const ok = (value) => Promise.resolve(value);
  window.__freeocs = {
    request: (path, options) => {
      state.requests.push(path);
      const body = (options && options.body) || {};
      if (path.endsWith("/poll")) {
        return ok({
          ok: true,
          settings: { auto_record_speaking: true, video_rate: "2" },
          command: state.commands.shift() || null,
          active: false,
          lease: null,
          status: "",
        });
      }
      if (path.endsWith("/log")) {
        state.logs.push(String(body.message || ""));
        return ok({ ok: true });
      }
      if (path.endsWith("/answer")) {
        state.answerBodies.push(body);
        return ok({ answer: window.__answerText || "B", question_type: "choice" });
      }
      return ok({ ok: true });
    },
  };
})();
"""

MINI_LECTURE = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>Mini-lecture fixture</title>
<style>
  body { margin: 0; font: 14px/1.5 system-ui, sans-serif; }
  #tabs { position: fixed; top: 12px; left: 0; display: flex; gap: 24px; }
  .pc-task { padding: 6px 10px; border: 1px solid #ddd; cursor: pointer; }
  #stage { margin-top: 80px; }
</style></head>
<body>
<div id="tabs" class="pc-header-tabs-container">
  <div class="pc-task pc-header-task-activity tab" data-tab="mini">Mini-lecture</div>
  <div class="pc-task pc-header-task-default tab" data-tab="practice">Practice</div>
</div>
<div id="stage"></div>
<script>
  window.__practiceClicks = 0;
  window.__maxVideoTime = 0;
  setInterval(() => {
    const video = document.querySelector("video");
    if (video && !video.dataset.tracked) {
      video.dataset.tracked = "1";
      video.addEventListener("timeupdate", () => {
        window.__maxVideoTime = Math.max(window.__maxVideoTime, video.currentTime);
        window.__lastRate = video.playbackRate;
      });
      video.addEventListener("ended", () => { window.__maxVideoTime = 99; });
    }
  }, 250);
  setTimeout(() => {
    document.getElementById("stage").innerHTML =
      '<div class="video-box" style="width:640px;height:360px">' +
      '<div class="video-js"><video class="vjs-tech" style="width:640px;height:360px" ' +
      'src="/media/test.webm" preload="auto"></video></div></div>';
  }, 4000);
  // ?stall=1 simulates the player pausing itself ("are you still watching?")
  // so the agent's stall recovery path can be exercised.
  if (location.search.includes("stall")) {
    let paused = false;
    setInterval(() => {
      const video = document.querySelector("video");
      if (video && !paused && video.currentTime > 0.8) {
        paused = true;
        video.pause();
        window.__stalled = true;
      }
    }, 200);
  }
  document.querySelector('[data-tab="practice"]').addEventListener("click", () => {
    window.__practiceClicks += 1;
    document.querySelector('[data-tab="practice"]').className = "pc-task pc-header-task-activity tab";
    document.querySelector('[data-tab="mini"]').className = "pc-task pc-header-task-default tab";
    document.getElementById("stage").innerHTML =
      '<div class="practice-body"><p>Practice page loaded.</p></div>';
  });
</script>
</body></html>"""

PRACTICE = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>Submitted practice fixture</title>
<style>
  body { margin: 0; font: 14px/1.5 system-ui, sans-serif; }
  #tabs { position: fixed; top: 12px; left: 0; display: flex; gap: 24px; }
  .pc-task { padding: 6px 10px; border: 1px solid #ddd; cursor: pointer; }
  #stage { margin-top: 80px; }
</style></head>
<body>
<div id="tabs" class="pc-header-tabs-container">
  <div class="pc-task pc-header-task-activity tab" data-tab="p1">Practice 1</div>
  <div class="pc-task pc-header-task-default tab" data-tab="p2">Practice 2</div>
  <div class="pc-task pc-header-task-default tab" data-tab="p3">Practice 3</div>
</div>
<div id="stage"><p>Practice 1 question set.</p></div>
<div class="course-page-tip-time">提交时间：2026-01-01 12:00</div>
<div class="course-page-tip-score">提交平均分：80</div>
<script>
  window.__clicks = {};
  document.querySelectorAll("[data-tab]").forEach((tab) => {
    tab.addEventListener("click", () => {
      const label = tab.innerText;
      window.__clicks[label] = (window.__clicks[label] || 0) + 1;
      document.querySelectorAll("[data-tab]").forEach((item) => {
        item.className = "pc-task pc-header-task-default tab";
      });
      tab.className = "pc-task pc-header-task-activity tab";
      document.getElementById("stage").innerHTML =
        "<p>" + label + " question set, " + window.__clicks[label] + " visits.</p>";
    });
  });
</script>
</body></html>"""


READING = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>Reading fixture</title>
<style>
  body { margin: 0; font: 14px/1.5 system-ui, sans-serif; }
  #tabs { position: fixed; top: 12px; left: 0; display: flex; gap: 24px; }
  .pc-task { padding: 6px 10px; border: 1px solid #ddd; cursor: pointer; }
  #stage { margin-top: 90px; max-width: 700px; }
</style></head>
<body>
<div id="tabs" class="pc-header-tabs-container">
  <div class="pc-task pc-header-task-activity tab" data-tab="quote">Quote</div>
  <div class="pc-task pc-header-task-default tab" data-tab="practice">Practice</div>
</div>
<div id="stage">
  <p>人法地，地法天，天法道，道法自然。 ——《道德经》</p>
  <p>Man takes his law from the Earth; the Earth takes its law from Heaven;
  Heaven takes its law from the Tao. The law of the Tao is its being what it is.</p>
  <p>What does the author mean by "the law of the Tao is its being what it is"?</p>
</div>
<script>
  window.__practiceClicks = 0;
  document.querySelector('[data-tab="practice"]').addEventListener("click", () => {
    window.__practiceClicks += 1;
    document.querySelector('[data-tab="practice"]').className = "pc-task pc-header-task-activity tab";
    document.querySelector('[data-tab="quote"]').className = "pc-task pc-header-task-default tab";
    document.getElementById("stage").innerHTML = "<p>Practice page loaded.</p>";
  });
</script>
</body></html>"""


SUBMITTED_CHOICE = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>Submitted choice fixture</title>
<style>
  body { margin: 0; font: 14px/1.5 system-ui, sans-serif; }
  .question-common-abs-choice { width: 700px; margin: 20px; }
  .option { padding: 6px; border: 1px solid #ddd; margin: 4px 0; cursor: pointer; }
  .option.selected { background: #dbeafe; border-color: #2563eb; }
  .ques-title { margin: 12px 0; font-weight: 700; }
  .course-page-tip-time { margin: 20px; color: #888; }
</style></head>
<body>
<div class="question-common-abs-choice">
  <div class="ques-title">Choose the correct answer.</div>
  <div class="option" id="opt-a"><span class="caption">A</span><span class="content">one</span></div>
  <div class="option" id="opt-b"><span class="caption">B</span><span class="content">two</span></div>
</div>
<div class="course-page-tip-time">提交时间：2026-12-02 04:14:19</div>
<div class="course-page-tip-score">提交平均分：--</div>
<script>
  document.querySelectorAll(".option").forEach((option) => {
    option.addEventListener("click", () => {
      document.querySelectorAll(".option").forEach((item) => item.classList.remove("selected"));
      option.classList.add("selected");
    });
  });
</script>
</body></html>"""


DISCUSSION = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>Discussion fixture</title>
<style>
  body { margin: 0; font: 14px/1.5 system-ui, sans-serif; }
  #stage { max-width: 720px; margin: 20px; }
  textarea { width: 100%; height: 60px; margin-top: 12px; }
  button { margin-top: 8px; }
  .discussion-cloud-recordList-item { margin-top: 20px; padding: 8px; border-top: 1px solid #eee; }
</style></head>
<body>
<div id="stage">
  <h2>Discussion</h2>
  <p>Think about the following questions and share your answers on the discussion board.</p>
  <p>1. What are the key characteristics of "I" in the video?</p>
  <p>2. How does the video use imagery and symbolism?</p>
  <textarea placeholder="我来评论"></textarea>
  <button class="btnSubmit" id="publish">发布</button>
  <div class="discussion-cloud-recordList-item">孙缘 2026.11.15 —— 已有评论内容。</div>
</div>
</body></html>"""


BLANK_NUMBERS = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>Numeric blanks fixture</title>
<style>
  body { margin: 0; font: 14px/1.5 system-ui, sans-serif; }
  #stage { max-width: 720px; margin: 20px; }
  .row { margin: 10px 0; }
  .comp-abs-input input { width: 160px; padding: 3px 6px; }
</style></head>
<body>
<div id="stage">
  <h2>Conversation 1</h2>
  <p>Directions: Watch Conversation 1 and complete the following form.</p>
  <div class="question-common-abs-scoop">
    <div class="row">Family name <span class="comp-abs-input"><input></span></div>
    <div class="row">First name <span class="comp-abs-input"><input></span></div>
    <div class="row">Staircase number 6 &nbsp; Room number <span class="comp-abs-input"><input></span></div>
  </div>
  <button class="cmd_submit">提交</button>
</div>
<script>
  // "Room number" is answered with a bare number; the numbering prefix must not
  // eat it (regression: Lee / Janet / 5 -> two answers).
  window.__answerText = "Lee\nJanet\n5";
</script>
</body></html>"""


SELF_EVAL = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>Self-evaluation fixture</title>
<style>
  body { margin: 0; font: 14px/1.5 system-ui, sans-serif; }
  #stage { max-width: 720px; margin: 20px; }
  .evaluation-slider-reply-component-wrapper_option { margin: 14px 0; }
  .evaluation-slider-reply-component-wrapper_option_content_wrapper span {
    display: inline-block; width: 26px; height: 26px; line-height: 26px;
    margin-right: 6px; text-align: center; border: 1px solid #ccc; cursor: pointer;
  }
  .evaluation-slider-reply-component-wrapper_option_content_wrapper span.selected {
    background: #2563eb; color: #fff; border-color: #2563eb;
  }
</style></head>
<body>
<div id="stage">
  <h2>Self-evaluation</h2>
  <p>Directions: Now evaluate your presentation based on the following criteria.</p>
  <div class="evaluation-slider-reply-component-wrapper_option">
    <div class="evaluation-slider-reply-component-wrapper_option_title">Relevance</div>
    <div class="evaluation-slider-reply-component-wrapper_option_content">
      <div class="evaluation-slider-reply-component-wrapper_option_content_wrapper">
        <span>0</span><span>1</span><span>2</span><span>3</span><span>4</span>
      </div>
      <div class="evaluation-slider-reply-component-wrapper_option_content_label">
        <span>Improvement required</span><span>Excellent</span>
      </div>
    </div>
  </div>
  <div class="evaluation-slider-reply-component-wrapper_option">
    <div class="evaluation-slider-reply-component-wrapper_option_title">Reasoning</div>
    <div class="evaluation-slider-reply-component-wrapper_option_content">
      <div class="evaluation-slider-reply-component-wrapper_option_content_wrapper">
        <span>0</span><span>1</span><span>2</span><span>3</span><span>4</span>
      </div>
      <div class="evaluation-slider-reply-component-wrapper_option_content_label">
        <span>Improvement required</span><span>Excellent</span>
      </div>
    </div>
  </div>
  <div class="evaluation-slider-reply-component-wrapper_option">
    <div class="evaluation-slider-reply-component-wrapper_option_title">Organization</div>
    <div class="evaluation-slider-reply-component-wrapper_option_content">
      <div class="evaluation-slider-reply-component-wrapper_option_content_wrapper">
        <span>0</span><span>1</span><span>2</span><span>3</span><span>4</span>
      </div>
      <div class="evaluation-slider-reply-component-wrapper_option_content_label">
        <span>Improvement required</span><span>Excellent</span>
      </div>
    </div>
  </div>
  <button class="cmd_submit">提交</button>
</div>
<script>
  document.querySelectorAll(
    ".evaluation-slider-reply-component-wrapper_option_content_wrapper"
  ).forEach((wrapper) => {
    wrapper.addEventListener("click", (event) => {
      const target = event.target;
      if (!(target instanceof HTMLElement) || target.tagName !== "SPAN") return;
      wrapper.querySelectorAll("span").forEach((item) => item.classList.remove("selected"));
      target.classList.add("selected");
    });
  });
</script>
</body></html>"""


class FixtureHandler(BaseHTTPRequestHandler):
    """Serve the fixture pages and the generated test video."""

    video_path: Path = Path("test.webm")

    def log_message(self, *args):  # noqa: D102
        pass

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        if path in {"/mini-lecture", "/"}:
            return self._send(MINI_LECTURE, "text/html; charset=utf-8")
        if path == "/practice":
            return self._send(PRACTICE, "text/html; charset=utf-8")
        if path == "/reading":
            return self._send(READING, "text/html; charset=utf-8")
        if path == "/submitted-choice":
            return self._send(SUBMITTED_CHOICE, "text/html; charset=utf-8")
        if path == "/discussion":
            return self._send(DISCUSSION, "text/html; charset=utf-8")
        if path == "/self-eval":
            return self._send(SELF_EVAL, "text/html; charset=utf-8")
        if path == "/blank-numbers":
            return self._send(BLANK_NUMBERS, "text/html; charset=utf-8")
        if path == "/media/test.webm" and self.video_path.exists():
            data = self.video_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "video/webm")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_response(404)
        self.end_headers()

    def _send(self, text: str, content_type: str) -> None:
        data = text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def build_video(target: Path) -> bool:
    """Render a three second VP8 clip used by the late-mount scenario."""
    import imageio_ffmpeg

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    command = [
        ffmpeg, "-y", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=black:s=320x180:d=3:r=10",
        "-c:v", "libvpx", "-b:v", "120k", "-an", str(target),
    ]
    done = subprocess.run(command, capture_output=True, check=False)
    if done.returncode != 0:
        print("ffmpeg failed:", done.stderr.decode("utf-8", "ignore")[:400])
    return target.exists() and target.stat().st_size > 0


def start_server(video: Path) -> ThreadingHTTPServer:
    handler = type("Handler", (FixtureHandler,), {"video_path": video})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True, name="fixtures").start()
    return server


def open_fixture(page, url: str) -> None:
    page.goto(url, wait_until="load")
    page.evaluate(STUB)
    page.add_script_tag(path=str(AGENT))
    page.wait_for_selector("#freeocs-ucampus-panel", timeout=15000)


def scenario_video(
    page, base: str, path: str = "/mini-lecture", timeout: float = 45.0
) -> tuple[bool, str]:
    open_fixture(page, f"{base}{path}")
    deadline = time.time() + timeout
    played = False
    while time.time() < deadline:
        state = page.evaluate(
            "() => ({ played: (window.__maxVideoTime || 0) >= 2, clicks: window.__practiceClicks })"
        )
        if state["played"]:
            played = True
            break
        time.sleep(1)
    # The Practice tab is clicked a moment after the video ends.
    click_deadline = time.time() + 15
    clicks = 0
    while time.time() < click_deadline:
        clicks = page.evaluate("() => window.__practiceClicks")
        if clicks >= 1:
            break
        time.sleep(1)
    logs = page.evaluate("() => window.__focTest.logs")
    rate = page.evaluate("() => window.__lastRate || 1")
    detected = any("检测到无题视频" in item for item in logs)
    ok = played and detected and clicks >= 1 and rate >= 1.9
    return ok, f"played={played} detected={detected} practice_clicks={clicks} rate={rate}"


def scenario_submitted(page, base: str) -> tuple[bool, str]:
    open_fixture(page, f"{base}/practice")
    deadline = time.time() + 40
    while time.time() < deadline:
        status = page.evaluate(
            "() => document.querySelector('#freeocs-ucampus-panel .foc-status')?.innerText || ''"
        )
        if "结束" in status or "停止" in status:
            break
        time.sleep(1)
    clicks = page.evaluate("() => window.__clicks")
    total = sum(int(value) for value in clicks.values())
    max_clicks = max([int(value) for value in clicks.values()] + [0])
    ok = total <= 6 and max_clicks <= 3
    return ok, f"clicks={json.dumps(clicks, ensure_ascii=False)} total={total}"


def scenario_reading(page, base: str) -> tuple[bool, str]:
    open_fixture(page, f"{base}/reading")
    deadline = time.time() + 40
    clicks = 0
    while time.time() < deadline:
        clicks = page.evaluate("() => window.__practiceClicks")
        if clicks >= 1:
            break
        time.sleep(1)
    logs = page.evaluate("() => window.__focTest.logs")
    quiet = any("本页没有可作答控件" in item for item in logs)
    reported = any("未识别题型" in item for item in logs)
    ok = quiet and clicks >= 1 and not reported
    return ok, f"quiet={quiet} reported={reported} practice_clicks={clicks}"


def scenario_manual_answer(page, base: str) -> tuple[bool, str]:
    open_fixture(page, f"{base}/submitted-choice")
    # The queued "start" command answers/skips this already-submitted page.
    time.sleep(4)
    clicked = page.evaluate(
        "() => { const b = document.querySelector('#freeocs-ucampus-panel [data-foc=\"redo\"]');"
        " if (!b) return 'no-button'; b.click(); return 'clicked'; }"
    )
    deadline = time.time() + 30
    selected = ""
    while time.time() < deadline:
        selected = page.evaluate(
            "() => document.querySelector('.option.selected .content')?.innerText || ''"
        )
        if selected:
            break
        time.sleep(1)
    logs = page.evaluate("() => window.__focTest.logs")
    manual = any("手动重答当前页面" in item for item in logs)
    ok = clicked == "clicked" and "two" in selected and manual
    return ok, f"button={clicked} selected={selected!r} manual_log={manual}"


def scenario_direct_toggle(page, base: str) -> tuple[bool, str]:
    open_fixture(page, f"{base}/submitted-choice")
    time.sleep(3)
    page.evaluate(
        "() => { const box = document.querySelector('#freeocs-ucampus-panel [data-foc=\"direct\"]');"
        " if (box && !box.checked) box.click(); }"
    )
    clicked = page.evaluate(
        "() => { const b = document.querySelector('#freeocs-ucampus-panel [data-foc=\"redo\"]');"
        " if (!b) return 'no-button'; b.click(); return 'clicked'; }"
    )
    deadline = time.time() + 30
    flag = False
    while time.time() < deadline:
        bodies = page.evaluate("() => window.__focTest.answerBodies")
        if any(body.get("direct") for body in bodies):
            flag = True
            break
        time.sleep(1)
    logs = page.evaluate("() => window.__focTest.logs")
    toggled = any("已开启直接生成" in item for item in logs)
    ok = clicked == "clicked" and flag and toggled
    return ok, f"button={clicked} direct_flag={flag} toggle_log={toggled}"


def scenario_discussion_manual(page, base: str) -> tuple[bool, str]:
    open_fixture(page, f"{base}/discussion")
    # Wait for the queued "start" command to finish filling on its own.
    deadline = time.time() + 25
    while time.time() < deadline:
        status = page.evaluate(
            "() => document.querySelector('#freeocs-ucampus-panel .foc-status')?.innerText || ''"
        )
        if "结束" in status or "停止" in status or "等待手动" in status:
            break
        time.sleep(1)
    page.evaluate("() => { const box = document.querySelector('textarea'); if (box) box.value = ''; }")
    page.evaluate(
        "() => { const b = document.querySelector('#freeocs-ucampus-panel [data-foc=\"redo\"]');"
        " if (b) b.click(); }"
    )
    deadline = time.time() + 30
    text = ""
    while time.time() < deadline:
        text = page.evaluate("() => document.querySelector('textarea')?.value || ''")
        if text.strip():
            break
        time.sleep(1)
    logs = page.evaluate("() => window.__focTest.logs")
    manual = any("手动重答当前页面" in item for item in logs)
    ok = manual and bool(text.strip())
    return ok, f"manual={manual} filled={text[:24]!r}"


def scenario_blank_numbers(page, base: str) -> tuple[bool, str]:
    open_fixture(page, f"{base}/blank-numbers")
    deadline = time.time() + 30
    filled: list[str] = []
    while time.time() < deadline:
        filled = page.evaluate(
            "() => [...document.querySelectorAll('.comp-abs-input input')].map((el) => el.value)"
        )
        if all(item.strip() for item in filled):
            break
        time.sleep(1)
    logs = page.evaluate("() => window.__focTest.logs")
    mismatch = any("个答案，页面有" in item for item in logs)
    ok = filled == ["Lee", "Janet", "5"] and not mismatch
    return ok, f"filled={filled!r} mismatch_log={mismatch}"


def scenario_self_eval(page, base: str) -> tuple[bool, str]:
    open_fixture(page, f"{base}/self-eval")
    # The queued "start" command runs first; then redo the page on its own.
    time.sleep(4)
    clicked = page.evaluate(
        "() => { const b = document.querySelector('#freeocs-ucampus-panel [data-foc=\"redo\"]');"
        " if (!b) return 'no-button'; b.click(); return 'clicked'; }"
    )
    deadline = time.time() + 30
    rows = page.evaluate(
        "() => document.querySelectorAll("
        "'.evaluation-slider-reply-component-wrapper_option_content_wrapper').length"
    )
    scored = 0
    while time.time() < deadline:
        scored = page.evaluate(
            "() => [...document.querySelectorAll("
            "'.evaluation-slider-reply-component-wrapper_option_content_wrapper')]"
            ".filter((wrapper) => wrapper.querySelector('span.selected')?.innerText.trim() === '4')"
            ".length"
        )
        if rows and scored >= rows:
            break
        time.sleep(1)
    logs = page.evaluate("() => window.__focTest.logs")
    scored_log = any("自评已打分" in item for item in logs)
    manual = any("手动重答当前页面" in item for item in logs)
    ok = clicked == "clicked" and rows > 0 and scored >= rows and scored_log and manual
    return ok, f"rows={rows} scored={scored} log={scored_log} manual={manual}"


def main() -> int:
    from playwright.sync_api import sync_playwright

    work = Path(tempfile.mkdtemp(prefix="ucampus-pages-"))
    video = work / "test.webm"
    if not build_video(video):
        print("RESULT: SKIP (cannot render test video)")
        return 0
    if not AGENT.exists():
        print("RESULT: FAIL (page agent missing)")
        return 1
    server = start_server(video)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    failures: list[str] = []
    try:
        with sync_playwright() as playwright:
            launch: dict = {
                "headless": True,
                "args": [
                    "--no-sandbox",
                    "--autoplay-policy=no-user-gesture-required",
                    "--disable-dev-shm-usage",
                ],
            }
            if THORIUM.exists():
                launch["executable_path"] = str(THORIUM)
            browser = playwright.chromium.launch(**launch)
            try:
                for name, scenario, options in (
                    ("mini-lecture-late-video", scenario_video, {}),
                    (
                        "mini-lecture-stalled-player",
                        scenario_video,
                        {"path": "/mini-lecture?stall=1", "timeout": 90.0},
                    ),
                    ("submitted-practice-advance", scenario_submitted, {}),
                    ("reading-page-quiet-skip", scenario_reading, {}),
                    ("manual-answer-submitted-page", scenario_manual_answer, {}),
                    ("direct-toggle-answer-flag", scenario_direct_toggle, {}),
                    ("discussion-manual-answer", scenario_discussion_manual, {}),
                    ("self-evaluation-scored", scenario_self_eval, {}),
                    ("numeric-blank-answers", scenario_blank_numbers, {}),
                ):
                    context = browser.new_context(viewport={"width": 1280, "height": 800})
                    page = context.new_page()
                    errors: list[str] = []
                    page.on("pageerror", lambda error, bucket=errors: bucket.append(str(error)[:200]))
                    try:
                        ok, detail = scenario(page, base, **options)
                    except Exception as exc:  # noqa: BLE001
                        ok, detail = False, f"exception: {str(exc)[:200]}"
                    print(f"[{name}] {'PASS' if ok else 'FAIL'} {detail}")
                    if errors:
                        print(f"[{name}] page errors: {errors[:3]}")
                    if not ok:
                        failures.append(name)
                    context.close()
            finally:
                browser.close()
    finally:
        server.shutdown()

    print("RESULT:", "PASS" if not failures else f"FAIL {failures}")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
