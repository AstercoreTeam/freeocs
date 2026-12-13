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
  const state = { logs: [], commands: [{ action: "start" }], requests: [], answerBodies: [], tts: [] };
  window.__focTest = state;
  const ok = (value) => Promise.resolve(value);
  window.__freeocs = {
    request: (path, options) => {
      state.requests.push(path);
      const body = (options && options.body) || {};
      if (path.endsWith("/poll")) {
        // 默认 active:false（各用例只跑一轮就结束）；需要连续跑的用例（逐句录音）
        // 用 ?active=1 打开，否则第一轮 poll 就会把自动流程按“已停止”打断。
        const stayActive = /(^|[?&])active=1/.test(location.search);
        return ok({
          ok: true,
          settings: {
            auto_record_speaking: true,
            video_rate: "2",
            auto_submit: /(^|[?&])autosubmit=1/.test(location.search),
          },
          command: state.commands.shift() || null,
          active: stayActive,
          lease: stayActive ? { id: "fixture" } : null,
          status: "",
        });
      }
      if (path.endsWith("/log")) {
        state.logs.push(String(body.message || ""));
        return ok({ ok: true });
      }
      if (path.endsWith("/transcribe-url")) {
        return ok({ text: "VIDEO TRANSCRIPT: GRANDAD BROKE HIS ARM, NOT HIS LEG." });
      }
      if (path.endsWith("/tts")) {
        // 逐句跟读：记下送进语音合成的原文，供“念的是不是完整整句”断言。
        state.tts.push(String(body.text || ""));
        return ok({ audio_base64: "@@WAV@@", mime: "audio/wav" });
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

def _tiny_wav_base64() -> str:
    """0.3 s of silence so the dubbing fixtures get a decodable TTS blob."""
    import base64
    import io
    import wave

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(8000)
        handle.writeframes(b"\x00\x00" * 2400)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


STUB_JS = STUB.replace("@@WAV@@", _tiny_wav_base64())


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
  #stage { max-width: 760px; margin: 20px; }
  .discussion-cloud-recordList-content-scroll { max-height: 220px; overflow: auto; }
  .discussion-cloud-recordList-item { margin-top: 12px; padding-top: 8px; border-top: 1px solid #eee; }
  .ds-discussion-bottom { margin-top: 16px; }
  .uai-bbs-ant-input { width: 100%; height: 60px; }
  .submit-btn { margin-top: 8px; }
  .submit-btn-disabled { opacity: .5; }
</style></head>
<body>
<div id="stage">
  <h2>Warming up</h2>
  <p>Look at the photos and discuss the following questions. Share your answers on the discussion board.</p>
  <p>1. Who are the people in the photos?</p>
  <p>2. Where do you think they are?</p>
  <div class="ds-discussion-recordList">
    <div class="discussion-cloud-recordList-title">
      <span class="discussion-cloud-recordList-title-text">全部评论（15条）</span>
      <span class="order-item active">倒序</span><span class="order-item">正序</span>
    </div>
    <div class="discussion-cloud-recordList-content">
      <div class="discussion-cloud-recordList-content-scroll">
        <div class="discussion-cloud-recordList-item"><div class="item-content">
          <div class="avator"><img class="avator-img" alt=""></div>
          <div class="content"><div class="top"><span class="user-name">孙缘</span></div>
          <div class="text">They are a daughter and her parents.</div></div>
        </div></div>
        <div class="discussion-cloud-recordList-item"><div class="item-content">
          <div class="avator"><img class="avator-img" alt=""></div>
          <div class="content"><div class="top"><span class="user-name">钟道辉</span></div>
          <div class="text">Photo A is in a bedroom and photo B is in the garden.</div></div>
        </div></div>
      </div>
    </div>
  </div>
  <div class="ds-discussion-bottom">
    <div class="ds-discussion-bottom-textArea-container">
      <div class="uai-bbs-ant-input-textarea discussion-cloud-bottom-textArea">
        <textarea class="uai-bbs-ant-input" placeholder="说点什么..."></textarea>
      </div>
      <div class="ds-discussion-bottom-textArea-count">
        <span class="discussion-cloud-bottom-textArea-count-terms">0</span> / 5000字符
      </div>
    </div>
    <div class="ds-discussion-bottom-btns">
      <div class="btns-container">
        <div class="btns-emoji"><span class="text">表情</span></div>
        <div class="btns-submit student-btns-submit">
          <button type="button" class="uai-bbs-ant-btn submit-btn submit-btn-disabled" disabled>
            <span>发 布</span>
          </button>
        </div>
      </div>
    </div>
  </div>
</div>
<script>
  window.__answerText = "THE-UNIQUE-DISCUSSION-ANSWER-FOR-TESTING";
  const box = document.querySelector(".ds-discussion-bottom textarea");
  const publish = document.querySelector(".btns-submit .submit-btn");
  const counter = document.querySelector(".discussion-cloud-bottom-textArea-count-terms");
  function sync() {
    counter.textContent = String(box.value.length);
    publish.disabled = !box.value.trim();
    publish.classList.toggle("submit-btn-disabled", !box.value.trim());
  }
  box.addEventListener("input", sync);
  publish.addEventListener("click", () => {
    if (publish.disabled) return;
    window.__published = (window.__published || 0) + 1;
    const item = document.createElement("div");
    item.className = "discussion-cloud-recordList-item";
    item.innerHTML = '<div class="item-content"><div class="content">' +
      '<div class="top"><span class="user-name">我</span></div>' +
      '<div class="text"></div></div></div>';
    item.querySelector(".text").textContent = box.value;
    document.querySelector(".discussion-cloud-recordList-content-scroll").appendChild(item);
    box.value = "";
    sync();
  });
</script>
</body></html>"""


VIDEO_ESSAYS = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>Video + essays fixture</title>
<style>
  body { margin: 0; font: 14px/1.5 system-ui, sans-serif; }
  #stage { max-width: 720px; margin: 20px; }
  .item { margin: 12px 0; }
  textarea { width: 100%; height: 44px; }
</style></head>
<body>
<div id="stage">
  <h2>Exercise 1</h2>
  <p>Directions: Watch the video again. Correct the false statements. Write "Correct" if the statement is true.</p>
  <div class="video-box"><video class="vjs-tech" style="width:480px;height:270px"
    src="/media/test.webm" preload="auto"></video></div>
  <div class="item"><p>1. Grandad broke his leg in the fall.</p>
    <textarea placeholder="Your answer"></textarea></div>
  <div class="item"><p>2. He fell in the kitchen.</p>
    <textarea placeholder="Your answer"></textarea></div>
  <div class="item"><p>3. He had to go to the hospital.</p>
    <textarea placeholder="Your answer"></textarea></div>
  <div class="item"><p>4. He stayed in the hospital for several days.</p>
    <textarea placeholder="Your answer"></textarea></div>
  <div class="item"><p>5. Grandad is feeling anxious.</p>
    <textarea placeholder="Your answer"></textarea></div>
  <button class="cmd_submit">提交</button>
</div>
<script>
  window.__answerText = "Correct";
</script>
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


PRONUNCIATION = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>Pronunciation fixture</title>
<style>
  body { margin: 0; font: 14px/1.5 system-ui, sans-serif; }
  #stage { max-width: 760px; margin: 20px; }
  .abs-direction { font-weight: 600; margin-bottom: 12px; }
  .option { display: flex; gap: 8px; padding: 6px 0; cursor: pointer; }
  .option .caption { width: 22px; }
  .option.picked { background: #e8f0ff; }
</style></head>
<body>
<div id="stage">
  <div class="question-basic question-abs-question">
    <div class="layout-container">
      <div class="layout-direction-container">
        <div class="abs-direction"><span class="title">Directions:</span>
          <div class="component-htmlview content">
            <p>Choose the words in which the stressed syllable changes.</p>
          </div>
        </div>
      </div>
      <div class="layoutBody-container has-reply">
        <div class="question-common-abs-reply">
          <div class="question-common-abs-choice multipleChoice">
            <div class="component-htmlview ques-title"></div>
            <div class="option-wrap">
              <div class="option isNotReview"><div class="caption">A</div>
                <div class="component-htmlview content"><p>achieve &nbsp; achievement</p></div></div>
              <div class="option isNotReview"><div class="caption">B</div>
                <div class="component-htmlview content"><p>standardized &nbsp; standardization</p></div></div>
              <div class="option isNotReview"><div class="caption">C</div>
                <div class="component-htmlview content"><p>scenery &nbsp; scenic</p></div></div>
              <div class="option isNotReview"><div class="caption">D</div>
                <div class="component-htmlview content"><p>nominate &nbsp; nomination</p></div></div>
              <div class="option isNotReview"><div class="caption">E</div>
                <div class="component-htmlview content"><p>publish &nbsp; publication</p></div></div>
              <div class="option isNotReview"><div class="caption">F</div>
                <div class="component-htmlview content"><p>possible &nbsp; possibility</p></div></div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
  <button class="cmd_submit">提交</button>
</div>
<script>
  window.__answerText = "B,D,F";
  document.querySelectorAll(".option").forEach((option) => {
    option.addEventListener("click", () => {
      option.dataset.clicked = "1";
      option.classList.add("picked");
    });
  });
</script>
</body></html>"""


ACTIVITY_PAGER = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>Activity pager fixture</title>
<style>
  body { margin: 0; font: 14px/1.5 system-ui, sans-serif; }
  #stage { max-width: 760px; margin: 20px; }
  .abs-direction { font-weight: 600; margin-bottom: 12px; }
  .option { display: flex; gap: 8px; padding: 6px 0; cursor: pointer; }
  .option .caption { width: 22px; }
  .option.picked { background: #e8f0ff; }
  .question-common-course-page { margin-top: 16px; display: flex; gap: 12px; }
</style></head>
<body>
<div id="stage">
  <div id="item-1">
    <h2>Oral practice 1</h2>
    <p>Directions: Listen and repeat. Notice how the stressed syllable changes.</p>
    <div class="question-common-course-page">
      <button class="prev-btn" disabled>上一题</button>
      <button class="next-btn" id="next">下一题</button>
    </div>
  </div>
</div>
<script>
  window.__nextClicked = 0;
  window.__answerText = "B,D,F";
  document.getElementById("next").addEventListener("click", () => {
    window.__nextClicked += 1;
    document.getElementById("stage").innerHTML = `
      <div class="question-basic question-abs-question">
        <div class="layout-container">
          <div class="layout-direction-container">
            <div class="abs-direction"><span class="title">Directions:</span>
              <div class="component-htmlview content">
                <p>Choose the words in which the stressed syllable changes.</p>
              </div>
            </div>
          </div>
          <div class="layoutBody-container has-reply">
            <div class="question-common-abs-reply">
              <div class="question-common-abs-choice multipleChoice">
                <div class="component-htmlview ques-title"></div>
                <div class="option-wrap">
                  <div class="option isNotReview"><div class="caption">A</div>
                    <div class="component-htmlview content"><p>achieve &nbsp; achievement</p></div></div>
                  <div class="option isNotReview"><div class="caption">B</div>
                    <div class="component-htmlview content"><p>standardized &nbsp; standardization</p></div></div>
                  <div class="option isNotReview"><div class="caption">C</div>
                    <div class="component-htmlview content"><p>scenery &nbsp; scenic</p></div></div>
                  <div class="option isNotReview"><div class="caption">D</div>
                    <div class="component-htmlview content"><p>nominate &nbsp; nomination</p></div></div>
                  <div class="option isNotReview"><div class="caption">E</div>
                    <div class="component-htmlview content"><p>publish &nbsp; publication</p></div></div>
                  <div class="option isNotReview"><div class="caption">F</div>
                    <div class="component-htmlview content"><p>possible &nbsp; possibility</p></div></div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
      <button class="cmd_submit">提交</button>`;
    document.querySelectorAll(".option").forEach((option) => {
      option.addEventListener("click", () => {
        option.dataset.clicked = "1";
        option.classList.add("picked");
      });
    });
  });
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


DIALOG_FOLLOW = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>Oral practice fixture</title>
<style>
  body { margin: 0; font: 14px/1.5 system-ui, sans-serif; }
  .role-wrapper { display: flex; gap: 8px; margin: 10px 0; }
  .score-wrapper { width: 34px; color: #16a34a; font-weight: 600; }
  .button-record { cursor: pointer; display: inline-block; }
  .button-record circle[stroke-dasharray] { transition: none; }
</style></head>
<body>
<div class="question-wrap">
  <div class="layout-container">
    <div class="layout-direction-container">
      <div class="abs-direction"><span class="title">Directions:</span>
        <div class="component-htmlview content">
          <p>Complete the short conversations using the sentences in the box, and then record the lines with missing words.</p>
        </div>
      </div>
    </div>
    <div class="layoutBody-container has-material has-reply">
      <div class="layout-material-container">
        <div class="question-common-abs-material"><div class="text-material-wrapper">
          <div class="component-htmlview"><div autodiv="already"><table><tbody><tr><td>
            <p>kind of</p><p>sound</p><p>you tell me</p><p>in that way</p><p>Go on</p>
          </td></tr></tbody></table></div></div>
        </div></div>
      </div>
      <div class="layout-reply-container"><div class="reply-wrap">
        <div class="question-common-abs-reply">
          <div class="dialog-follow-question-wrapper" id="dialog1">1.
            <div class="role-wrapper">
              <div class="score-wrapper" style="visibility: hidden;"></div>
              <div class="question-reply-content">
                <span class="role-name">A:</span>
                <div class="component-htmlview"><p>Would you say you're an outgoing person?</p></div>
                <div class="reply-buttons"><div class="sample-audio"></div></div>
              </div>
            </div>
            <div class="role-wrapper" id="role-b">
              <div class="score-wrapper" style="visibility: hidden;"></div>
              <div class="question-reply-content">
                <span class="role-name">B:</span>
                <div class="component-htmlview">
                  <p>Well, <span class="fe-scoop" data-scoop-index="0"><div class="comp-abs-input scoop-input"><div class="placeholder"></div><input readonly value=""></div></span>!</p>
                </div>
                <div class="reply-buttons"><div class="record-button-group"><div class="record-button-wrap">
                  <div class="ucomp-recorder">
                    <span class="record-icon button-record">
                      <svg width="1em" height="1em" viewBox="0 0 1024 1024">
                        <circle stroke="#EFEFEF" stroke-width="54" cx="520" cy="520" r="448"></circle>
                        <circle stroke="currentColor" stroke-width="54" cx="520" cy="520" r="448"
                          stroke-dasharray="2814" stroke-dashoffset="0"></circle>
                      </svg>
                    </span>
                  </div>
                </div></div></div>
              </div>
            </div>
          </div>
        </div>
      </div></div>
    </div>
  </div>
</div>
<button class="cmd_submit" id="submit">提交</button>
<script>
  window.__submitted = 0;
  document.getElementById("submit").addEventListener("click", () => {
    window.__submitted += 1;
  });
  // 真实页面把题目原文放在 React fiber 的 props.rule 上：练习状态下 .fe-scoop 里的
  // input 是 readOnly，页面上看不到要填的词，只有 rule.text 才有完整整句。
  const dialog = document.getElementById("dialog1");
  const button = dialog.querySelector(".button-record");
  button.__reactFiber$fixture = {
    memoizedProps: {},
    return: {
      memoizedProps: {
        rule: {
          text: ["Would you say you're an outgoing person?", "Well, you tell me!"],
          words: [["kind of"], ["you tell me"]],
        },
        contents: [{ text: "A" }, { text: "B" }],
      },
      return: null,
    },
  };
  const role = button.closest(".role-wrapper");
  const circle = button.querySelector("circle[stroke-dasharray]");
  let timer = null;
  function finish() {
    circle.setAttribute("stroke-dashoffset", "2814");
    const wrapper = role.querySelector(".score-wrapper");
    wrapper.style.visibility = "visible";
    wrapper.innerHTML = '<span class="score-color-2">88</span>';
    let detail = role.querySelector(".sentence-result-score-detail");
    if (!detail) {
      detail = document.createElement("div");
      detail.className = "sentence-result-score-detail";
      detail.innerHTML =
        '<span class="detail-correctness">准确度：88</span>' +
        '<span class="detail-smooth">流利度：86</span>' +
        '<span class="detail-completed">完整度：100</span>';
      role.querySelector(".question-reply-content").appendChild(detail);
    }
    window.__recorded = (window.__recorded || 0) + 1;
  }
  button.addEventListener("click", () => {
    if (timer) {
      clearInterval(timer);
      timer = null;
      finish();
      return;
    }
    let offset = 2814;
    timer = setInterval(() => {
      offset = Math.max(0, offset - 90);
      circle.setAttribute("stroke-dashoffset", String(offset));
      if (!offset) {
        clearInterval(timer);
        timer = null;
        finish();
      }
    }, 100);
  });
</script>
</body></html>"""


class FixtureHandler(BaseHTTPRequestHandler):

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
        if path == "/video-essays":
            return self._send(VIDEO_ESSAYS, "text/html; charset=utf-8")
        if path == "/pronunciation":
            return self._send(PRONUNCIATION, "text/html; charset=utf-8")
        if path == "/activity-pager":
            return self._send(ACTIVITY_PAGER, "text/html; charset=utf-8")
        if path == "/dialog-follow":
            return self._send(DIALOG_FOLLOW, "text/html; charset=utf-8")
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
    page.evaluate(STUB_JS)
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


def scenario_discussion_publish(page, base: str) -> tuple[bool, str]:
    """The real course-v2 board: textarea "说点什么..." + disabled 发布 button."""
    open_fixture(page, f"{base}/discussion?auto_submit=1")
    deadline = time.time() + 40
    published = 0
    while time.time() < deadline:
        published = page.evaluate("() => window.__published || 0")
        if published:
            break
        time.sleep(1)
    logs = page.evaluate("() => window.__focTest.logs")
    clicked = any("发布讨论" in item for item in logs)
    text = page.evaluate(
        "() => document.querySelector('.discussion-cloud-recordList-content-scroll')"
        ".lastElementChild?.innerText || ''"
    )
    ok = published == 1 and clicked and "THE-UNIQUE-DISCUSSION-ANSWER" in text
    return ok, f"published={published} log={clicked} text={text[:40]!r}"


def scenario_video_essays(page, base: str) -> tuple[bool, str]:
    """A <video> plus five textareas must be answered, not skipped as video-only."""
    open_fixture(page, f"{base}/video-essays")
    deadline = time.time() + 45
    filled: list[str] = []
    while time.time() < deadline:
        filled = page.evaluate(
            "() => [...document.querySelectorAll('textarea')].map((e) => e.value.trim())"
        )
        if filled and all(filled):
            break
        time.sleep(1)
    logs = page.evaluate("() => window.__focTest.logs")
    detected = any("检测到视频+题目" in item for item in logs)
    ok = detected and len(filled) == 5 and all(value == "Correct" for value in filled)
    return ok, f"detected={detected} filled={filled[:2]}"


def scenario_pronunciation(page, base: str) -> tuple[bool, str]:
    """Stem lives in .abs-direction (empty .ques-title) and it is a multi-choice."""
    open_fixture(page, f"{base}/pronunciation")
    deadline = time.time() + 30
    clicked: list[str] = []
    while time.time() < deadline:
        clicked = page.evaluate(
            "() => [...document.querySelectorAll('.option')]"
            ".filter((o) => o.dataset.clicked)"
            ".map((o) => o.querySelector('.caption').textContent.trim())"
        )
        if clicked:
            break
        time.sleep(1)
    bodies = page.evaluate("() => window.__focTest.answerBodies")
    stem_ok = any("stressed syllable" in (body.get("question") or "") for body in bodies)
    multi_ok = any(body.get("question_type") == "multi-choice" for body in bodies)
    ok = stem_ok and multi_ok and set(clicked) == {"B", "D", "F"}
    return ok, f"stem={stem_ok} multi={multi_ok} clicked={clicked}"


def scenario_activity_pager(page, base: str) -> tuple[bool, str]:
    """Item 1 is content with 下一题; the agent must click it instead of leaving."""
    open_fixture(page, f"{base}/activity-pager")
    deadline = time.time() + 45
    clicked: list[str] = []
    next_clicks = 0
    while time.time() < deadline:
        state = page.evaluate(
            """() => ({
              next: window.__nextClicked || 0,
              options: [...document.querySelectorAll('.option')]
                .filter((o) => o.dataset.clicked)
                .map((o) => o.querySelector('.caption').textContent.trim()),
            })"""
        )
        next_clicks = state["next"]
        clicked = state["options"]
        if len(clicked) >= 3:
            break
        time.sleep(1)
    ok = next_clicks == 1 and set(clicked) == {"B", "D", "F"}
    return ok, f"next_clicked={next_clicks} clicked={clicked}"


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


def scenario_dialog_follow(page, base: str) -> tuple[bool, str]:
    """口语对话补全：必须念 rule.text 的完整整句，而不是页面上露出的那半句。"""
    open_fixture(page, f"{base}/dialog-follow?active=1&autosubmit=1")
    deadline = time.time() + 75
    logs: list[str] = []
    while time.time() < deadline:
        logs = page.evaluate("() => window.__focTest.logs.slice(-20)")
        if any("句录制完成" in item or "录音异常" in item for item in logs):
            break
        time.sleep(1)
    # 分数都过线后还要把整页交掉（自动提交开着时）。
    deadline = time.time() + 20
    while time.time() < deadline:
        if page.evaluate("() => window.__submitted || 0"):
            break
        time.sleep(1)
    state = page.evaluate(
        "() => ({tts: window.__focTest.tts, logs: window.__focTest.logs,"
        " recorded: window.__recorded || 0, submitted: window.__submitted || 0})"
    )
    logs = state["logs"]
    tts = state["tts"]
    spoke_full = any("you tell me" in text for text in tts)
    no_short = not any(text.strip() == "Well, !" for text in tts)
    reference_logged = any("按题目原文朗读" in item for item in logs)
    scored_log = any("句录制完成" in item for item in logs)
    submitted = state["submitted"] > 0
    ok = (bool(state["recorded"]) and spoke_full and no_short and
          reference_logged and scored_log and submitted)
    return ok, f"tts={tts[:2]!r} ref={reference_logged} scored={scored_log} sub={submitted}"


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
                    ("discussion-auto-publish", scenario_discussion_publish, {}),
                    ("video-with-essays", scenario_video_essays, {}),
                    ("pronunciation-multi-choice", scenario_pronunciation, {}),
                    ("activity-item-pager", scenario_activity_pager, {}),
                    ("self-evaluation-scored", scenario_self_eval, {}),
                    ("numeric-blank-answers", scenario_blank_numbers, {}),
                    ("oral-practice-dialog-follow", scenario_dialog_follow, {}),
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
