# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""学习通章节页“跳过已完成任务点”的浏览器冒烟测试。

用 mock 页面复现 mooc2 新版章节学习页（mooc1 studentstudy?mooc2=1）：

* 第 10.1 节有两个任务点：任务点 1（视频）在学习通里已标记
  ``.ans-job-finished`` / ``aria-label="任务点已完成"``，任务点 2 是未完成的章节测验；
* 点第二个任务点标签会重新加载 ``knowledge/cards?num=1``；
* 右侧目录 ``.posCatalog_select`` 里 1.3 已完成（带 ``.icon_Completed``）。

期望 Agent：
1. 跳过已完成的任务点 1，不去点播放/触发视频加载；
2. 切到任务点 2，作答并提交测验；
3. 通过目录直接跳过已完成的 1.3，按 1.2 → 1.4 的顺序继续，
   最后所有章节都处理过时报“所有章节都已完成”。

运行：

    .venv/Scripts/python.exe scripts/smoke_chaoxing_taskpoints.py
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENT = ROOT / "packages" / "src" / "chaoxing" / "web" / "page-agent.js"
THORIUM = ROOT / "data" / "chromium" / "thorium.exe"

CATALOG_IDS = [100, 101, 102, 103]
DONE_IDS = {102}

TOP = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>学生学习页面</title>
<style>
body{font:14px/1.5 sans-serif}
#prev_tab li{display:inline-block;margin:4px;padding:4px 10px;border:1px solid #999;cursor:pointer}
#prev_tab li.active{background:#36c;color:#fff}
.prev_white{display:inline-block;min-width:16px;min-height:16px}
#prevNextFocusNext{display:inline-block;margin:8px;padding:6px 12px;border:1px solid #36c;cursor:pointer}
#content{display:block;width:900px;height:520px;margin-top:10px}
.posCatalog_select{display:block;margin:2px;padding:2px}
</style></head><body>
<div class="prev_title">测试章节 __CHAPTER__</div>
<div id="prev_tab" class="prev_list"><ul class="prev_ul clearfix">__TABS__</ul></div>
<div id="prevNextFocusNext" onclick="nextSection()">下一节</div>
<iframe id="content" src="/knowledge/cards?chapterId=__CHAPTER__&num=0"></iframe>
<div id="catalog">__CATALOG__</div>
<script>
function remember(key, value) {
  sessionStorage.setItem(key, JSON.stringify(value));
}
function changeDisplayContent(n) {
  var list = JSON.parse(sessionStorage.getItem('cxChangedTabs') || '[]');
  list.push(n);
  remember('cxChangedTabs', list);
  document.querySelectorAll('#prev_tab li').forEach(function (li, idx) {
    li.classList.toggle('active', idx === n - 1);
  });
  document.getElementById('content').src = '/knowledge/cards?chapterId=__CHAPTER__&num=' + (n - 1);
}
function nextSection() {
  sessionStorage.setItem('cxNextClicks', String(Number(sessionStorage.getItem('cxNextClicks') || 0) + 1));
}
function goChapter(id) {
  var list = JSON.parse(sessionStorage.getItem('cxCatalogClicks') || '[]');
  list.push(id);
  remember('cxCatalogClicks', list);
  location.href = '/mycourse/studentstudy?chapterId=' + id;
}
</script></body></html>"""

FINISHED_VIDEO_CARD = """<!doctype html>
<html><head><meta charset="utf-8"><style>
.ans-job-icon{display:block;width:140px;height:22px}
.ans-attach-online{display:block;width:800px;height:400px}
</style></head><body>
<div class="ans-attach-ct videoContainer ans-job-finished" id="card-__CHAPTER__">
  <div class="ans-job-icon ans-job-video ans-job-icon-clear" aria-label="任务点已完成"></div>
  <iframe class="ans-attach-online ans-insertvideo-online"
    src="/ananas/modules/video/index.html?chapterId=__CHAPTER__"></iframe>
</div></body></html>"""

UNFINISHED_QUIZ_CARD = """<!doctype html>
<html><head><meta charset="utf-8"><style>
.ans-job-icon{display:block;width:140px;height:22px}
.ans-attach-online{display:block;width:800px;height:460px}
</style></head><body>
<div class="ans-attach-ct" id="card-quiz-100">
  <div class="ans-job-icon" aria-label="任务点未完成"></div>
  <iframe class="ans-attach-online"
    src="/ananas/modules/work/index.html?chapterId=100"></iframe>
</div></body></html>"""

VIDEO_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><style>body{margin:0}video{display:block;width:640px;height:320px;background:#000}</style></head>
<body><video id="mock-video" controls></video>
<script>
function touchVideo() {
  try {
    sessionStorage.setItem('cxVideoTouched', String(Number(sessionStorage.getItem('cxVideoTouched') || 0) + 1));
  } catch (error) {}
}
var v = document.getElementById('mock-video');
v.addEventListener('play', touchVideo);
v.addEventListener('click', touchVideo);
var rawPlay = v.play;
v.play = function () { touchVideo(); return rawPlay ? rawPlay.apply(v, arguments) : Promise.resolve(); };
</script></body></html>"""

QUIZ_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><style>
.TiMu{display:block;padding:8px}
.Zy_ulTop{list-style:none;padding:0}
.Zy_ulTop li{display:inline-block;margin:6px;padding:6px 14px;border:1px solid #999;cursor:pointer}
.Zy_ulTop li.check_answer{background:#36c;color:#fff}
.btnSubmit{display:inline-block;margin:10px;padding:6px 16px;border:1px solid #36c;cursor:pointer}
#confirm{display:none;margin:10px;padding:6px 16px;border:1px solid #36c;cursor:pointer}
</style></head><body>
<div class="TiMu"><div>1. 【判断题】地球是圆的。</div>
  <ul class="Zy_ulTop"><li onclick="addChoice(this)">A. 对</li><li onclick="addChoice(this)">B. 错</li></ul>
</div>
<div class="btnSubmit" onclick="submitWork()">提交</div>
<a id="confirm" href="javascript:" onclick="confirmWork()">确认</a>
<div id="result"></div>
<script>
function addChoice(el) {
  el.parentElement.querySelectorAll('li').forEach(function (li) { li.classList.remove('check_answer'); });
  el.classList.add('check_answer');
}
function submitWork() { document.getElementById('confirm').style.display = 'inline-block'; }
function confirmWork() {
  document.getElementById('confirm').style.display = 'none';
  document.getElementById('result').innerHTML = '<div class="newAnswerBx">本次成绩 100 分 已完成</div>';
  sessionStorage.setItem('cxQuizSubmitted', String(Number(sessionStorage.getItem('cxQuizSubmitted') || 0) + 1));
}
</script></body></html>"""

STUB = """
window.__cxCalls = [];
window.__freeocs = {
  request: function (path, options) {
    var body = (options && options.body) || {};
    window.__cxCalls.push({ path: path, body: body });
    if (path.endsWith('/poll')) {
      return Promise.resolve({
        desired_running: true,
        lease: true,
        revision: 7,
        auto_submit: true,
        settings: {
          play_video: true,
          mute_video: true,
          keep_mouse_active: true,
          keep_playback_rate: true,
          auto_next_chapter: true,
          auto_submit: true,
          ocr_questions: false,
          playback_rate: 1,
          allow_short_answer: true,
          max_questions_per_page: 100,
          max_questions_per_batch: 6,
          answer_timeout: 30,
          answer_temperature: 0.2,
          click_interval_ms: 120,
          click_jitter_ms: 0
        },
        click: { interval_ms: 120, jitter_ms: 0 }
      });
    }
    if (path.endsWith('/event')) {
      if (body.type === 'log') {
        var all = JSON.parse(sessionStorage.getItem('cxLogs') || '[]');
        all.push(body.message);
        sessionStorage.setItem('cxLogs', JSON.stringify(all));
      }
      if (body.type === 'finished' || body.type === 'stopped') {
        sessionStorage.setItem('cxFinal', JSON.stringify(body));
      }
      return Promise.resolve({ ok: true });
    }
    if (path.endsWith('/answer')) {
      return Promise.resolve({ answers: ['B'] });
    }
    return Promise.resolve({ ok: true });
  }
};
"""


def tabs_html(count: int) -> str:
    parts = []
    for index in range(1, count + 1):
        active = " active" if index == 1 else ""
        parts.append(
            f'<li class="{active.strip()}" id="dct{index}" cardid="c{index}" '
            f'onclick="changeDisplayContent({index})"><div class="prev_white">'
            f'<span class="num">{index}</span></div></li>'
        )
    return "".join(parts)


def catalog_html(current: int) -> str:
    parts = []
    for chapter in CATALOG_IDS:
        active = " posCatalog_a" if chapter == current else ""
        done = (
            '<span class="icon_Completed prevTips"><span class="prevHoverTips">已完成</span></span>'
            if chapter in DONE_IDS
            else ""
        )
        parts.append(
            f'<div class="posCatalog_select{active}" id="cur{chapter}">'
            f'<span class="posCatalog_name" title="章节 {chapter}" onclick="goChapter({chapter})">'
            f"1.{chapter - 99} 章节 {chapter}</span>{done}</div>"
        )
    return "".join(parts)


def top_page(chapter: int) -> str:
    tabs = 2 if chapter == 100 else 1
    return (
        TOP.replace("__CHAPTER__", str(chapter))
        .replace("__TABS__", tabs_html(tabs))
        .replace("__CATALOG__", catalog_html(chapter))
    )


def main() -> int:
    from playwright.sync_api import sync_playwright

    if not AGENT.is_file():
        print("missing agent", AGENT)
        return 2
    if not THORIUM.is_file():
        print("missing thorium", THORIUM)
        return 2

    def handle(route):
        url = route.request.url
        html = ""
        if "/knowledge/cards" in url:
            chapter = 100
            num = 0
            for part in url.split("?", 1)[1].split("&"):
                key, _, value = part.partition("=")
                if key == "chapterId":
                    chapter = int(value)
                elif key == "num":
                    num = int(value)
            if chapter == 100 and num == 1:
                html = UNFINISHED_QUIZ_CARD
            else:
                html = FINISHED_VIDEO_CARD.replace("__CHAPTER__", str(chapter))
        elif "/ananas/modules/video/index.html" in url:
            html = VIDEO_PAGE
        elif "/ananas/modules/work/index.html" in url:
            html = QUIZ_PAGE
        elif "/mycourse/studentstudy" in url:
            chapter = 100
            for part in url.split("?", 1)[-1].split("&"):
                key, _, value = part.partition("=")
                if key == "chapterId":
                    chapter = int(value)
            html = top_page(chapter)
        else:
            html = top_page(100)
        route.fulfill(status=200, content_type="text/html; charset=utf-8", body=html)

    result = 1
    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=str(THORIUM),
            headless=True,
            args=["--no-sandbox", "--disable-gpu"],
        )
        context = browser.new_context()
        context.route("https://mooc1.chaoxing.com/**", handle)
        context.add_init_script(STUB)
        context.add_init_script(path=str(AGENT))
        page = context.new_page()
        console_logs = []
        page.on("console", lambda m: console_logs.append(m.text))
        page.goto(
            "https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId=100",
            wait_until="domcontentloaded",
        )
        deadline = time.time() + 120
        final = None
        while time.time() < deadline:
            try:
                raw = page.evaluate("() => sessionStorage.getItem('cxFinal')")
            except Exception:
                time.sleep(0.5)
                continue
            if raw:
                final = json.loads(raw)
                break
            time.sleep(1)

        try:
            state = page.evaluate(
                "() => ({logs: JSON.parse(sessionStorage.getItem('cxLogs') || '[]'),"
                " changed: JSON.parse(sessionStorage.getItem('cxChangedTabs') || '[]'),"
                " catalog: JSON.parse(sessionStorage.getItem('cxCatalogClicks') || '[]'),"
                " touched: Number(sessionStorage.getItem('cxVideoTouched') || 0),"
                " submitted: Number(sessionStorage.getItem('cxQuizSubmitted') || 0),"
                " nextClicks: Number(sessionStorage.getItem('cxNextClicks') || 0)})"
            )
        except Exception:
            state = {"logs": [], "changed": [], "catalog": [], "touched": 0, "submitted": 0, "nextClicks": 0}
        if not state["logs"]:
            state["logs"] = [
                line for line in console_logs if line.startswith("[CX]")
            ]
            state["logs"] = [line.replace("[CX] ", "", 1) for line in state["logs"]]
        logs = state["logs"]
        final_message = (final or {}).get("message", "") if isinstance(final, dict) else ""
        print("URL:", page.url)
        print("final event:", json.dumps(final, ensure_ascii=False))
        print("changed tabs:", state["changed"], "catalog clicks:", state["catalog"])
        print("video touched:", state["touched"], "quiz submitted:", state["submitted"], "next clicks:", state["nextClicks"])
        print("agent logs (last 40):")
        for line in logs[-40:]:
            print("  ", line)
        ok = (
            final is not None
            and final.get("type") == "finished"
            and "所有章节都已完成" in final_message
            and "chapterId=103" in page.url
            and 2 in state["changed"]
            and state["catalog"] == [101, 103]
            and state["touched"] == 0
            and state["submitted"] >= 1
            and any("任务点已完成，跳过（第 1/2 个任务点）" in line for line in logs)
            and any("检测到章节内题目" in line for line in logs)
            and any("答题完成并已提交" in line for line in logs)
            and not any("本页检测到 1 个视频任务点" in line for line in logs)
        )
        if not ok:
            print("--- all agent logs ---")
            for line in logs:
                print("  ", line)
        browser.close()
        result = 0 if ok else 1
    print("RESULT:", "PASS" if result == 0 else "FAIL")
    return result


if __name__ == "__main__":
    sys.exit(main())
