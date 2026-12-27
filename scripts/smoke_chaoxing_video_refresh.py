# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""学习通“所有线路都无法播放 → 刷新重播 → 10 次仍失败暂停进程”冒烟测试。

用 Playwright + 内置 Thorium 无头浏览器模拟 mooc2 双任务点章节页：
* 任务点 1 已完成，任务点 2 是待完成视频；
* 切换任何“公网/线路”都失败时，Agent 应刷新页面、切回任务点 2 并重新播放；
* 刷新后仍失败，每次等待 10 秒再试；最多刷新重播 10 次，第 10 次仍失败
  必须发出 stopped 事件并暂停自动化，不能继续切到下一节；
* 如果中途某次刷新后视频可以播放，应清除重试状态并继续完成流程。

为了不让浏览器冒烟等满真实 100 秒，测试把页面的 setTimeout 压缩为 15ms，
同时记录 Agent 实际请求的长延时，确认每次重试等待都请求了 10000ms。

运行：

    .venv/Scripts/python.exe scripts/smoke_chaoxing_video_refresh.py
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
AGENT = ROOT / "packages" / "src" / "chaoxing" / "web" / "page-agent.js"
THORIUM = ROOT / "data" / "chromium" / "thorium.exe"

TOP_PAGE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>章节学习</title>
<style>
body{font:14px/1.5 sans-serif;margin:0;padding:16px}
#prev_tab li{display:inline-block;margin:4px;padding:4px 10px;border:1px solid #999;cursor:pointer}
#prev_tab li.active{background:#36c;color:#fff}
.prev_white{display:inline-block;min-width:16px;min-height:16px}
#content{display:block;width:900px;height:560px;margin-top:10px}
</style></head><body>
<div class="prev_title">测试章节 9.1</div>
<div id="prev_tab" class="prev_list"><ul class="prev_ul clearfix">
  <li class="active" id="dct1" cardid="c1" onclick="changeDisplayContent(1)">
    <div class="prev_white"><span class="num">1</span></div></li>
  <li id="dct2" cardid="c2" onclick="changeDisplayContent(2)">
    <div class="prev_white"><span class="num">2</span></div></li>
</ul></div>
<iframe id="content" src="/knowledge/cards?chapterId=900&num=0&top=__TOP__"></iframe>
<script>
function changeDisplayContent(n) {
  document.querySelectorAll('#prev_tab li').forEach(function (li, idx) {
    li.classList.toggle('active', idx === n - 1);
  });
  document.getElementById('content').src =
    '/knowledge/cards?chapterId=900&num=' + (n - 1) + '&top=__TOP__&t=' + Date.now();
}
</script></body></html>"""

DONE_CARD = """<!doctype html>
<html><head><meta charset="utf-8"><style>
.ans-job-icon{display:block;width:140px;height:22px}
</style></head><body>
<div class="ans-attach-ct ans-job-finished" id="card-done">
  <div class="ans-job-icon ans-job-icon-clear" aria-label="任务点已完成"></div>
</div></body></html>"""

ACTIVE_CARD = """<!doctype html>
<html><head><meta charset="utf-8"><style>
.ans-job-icon{display:block;width:140px;height:22px}
.ans-attach-online{display:block;width:900px;height:560px;border:0}
</style></head><body>
<div class="ans-attach-ct" id="card-video">
  <div class="ans-job-icon" aria-label="任务点未完成"></div>
  <iframe class="ans-attach-online"
    src="/ananas/modules/video/index.html?chapterId=900&num=1&mode=__MODE__&load=__TOP__"></iframe>
</div></body></html>"""

FAIL_VIDEO_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><style>
html,body{margin:0}
video{display:block;width:640px;height:320px;background:#000}
.vjs-error-display{display:block;width:640px;min-height:120px;padding:8px;box-sizing:border-box;background:#fff;color:#333}
.ans-vjserrdisplay-opts{display:block;list-style:none;margin:0;padding:0}
.ans-vjserrdisplay-opt{display:block;padding:2px 0}
.ans-vjserrdisplay-opt label{display:inline-block;min-width:80px;min-height:20px}
</style></head><body>
<video id="lesson"></video>
<div class="vjs-error-display">
  <div>视频因格式不支持或者服务器或网络的问题无法加载。您可以尝试其他线路</div>
  <ul class="ans-vjserrdisplay-opts">
    <li class="ans-vjserrdisplay-opt"><label><input type="radio" name="line" checked> 公网1</label></li>
    <li class="ans-vjserrdisplay-opt"><label><input type="radio" name="line"> 公网2</label></li>
  </ul>
</div>
<script>
(function () {
  var v = document.getElementById('lesson');
  function fixed(name, value) {
    Object.defineProperty(v, name, { configurable: true, get: function () { return value; } });
  }
  fixed('readyState', 1);
  fixed('currentSrc', 'https://mooc1.chaoxing.com/media/lesson.mp4?line=failed');
  fixed('src', 'https://mooc1.chaoxing.com/media/lesson.mp4?line=failed');
  fixed('duration', 120);
  fixed('currentTime', 0);
  fixed('paused', true);
  fixed('ended', false);
  fixed('error', { code: 2, message: 'network error' });
  v.play = function () { return Promise.reject(new Error('video error')); };
  v.pause = function () {};
  document.querySelectorAll('.ans-vjserrdisplay-opt input').forEach(function (input) {
    input.addEventListener('click', function () {
      var clicks = Number(sessionStorage.getItem('cxLineClicks') || 0) + 1;
      sessionStorage.setItem('cxLineClicks', String(clicks));
      sessionStorage.setItem('cxLastLine', input.parentElement.textContent.trim());
    });
  });
  sessionStorage.setItem('cxFailedVideoSeen', String(Number(sessionStorage.getItem('cxFailedVideoSeen') || 0) + 1));
})();
</script></body></html>"""

OK_VIDEO_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><style>
html,body{margin:0}
video{display:block;width:640px;height:320px;background:#000}
</style></head><body>
<video id="lesson"></video>
<script>
(function () {
  var v = document.getElementById('lesson');
  var current = 0;
  var ended = false;
  var paused = true;
  Object.defineProperty(v, 'readyState', { configurable: true, get: function () { return 3; } });
  Object.defineProperty(v, 'currentSrc', { configurable: true, get: function () { return 'https://mooc1.chaoxing.com/media/lesson.mp4?line=ok'; } });
  Object.defineProperty(v, 'src', { configurable: true, get: function () { return 'https://mooc1.chaoxing.com/media/lesson.mp4?line=ok'; } });
  Object.defineProperty(v, 'duration', { configurable: true, get: function () { return 2; } });
  Object.defineProperty(v, 'currentTime', {
    configurable: true,
    get: function () { return current; },
    set: function (value) { current = Number(value) || 0; }
  });
  Object.defineProperty(v, 'paused', { configurable: true, get: function () { return paused; } });
  Object.defineProperty(v, 'ended', { configurable: true, get: function () { return ended; } });
  Object.defineProperty(v, 'error', { configurable: true, get: function () { return null; } });
  v.play = function () {
    paused = false;
    if (!ended) {
      setTimeout(function () { current = 2; ended = true; }, 20);
    }
    return Promise.resolve();
  };
  v.pause = function () { paused = true; };
  sessionStorage.setItem('cxPlayableVideoSeen', String(Number(sessionStorage.getItem('cxPlayableVideoSeen') || 0) + 1));
})();
</script></body></html>"""

STUB = """
window.__cxCalls = [];
(function () {
  var nativeSetTimeout = window.setTimeout.bind(window);
  window.setTimeout = function (fn, delay) {
    var args = Array.prototype.slice.call(arguments, 2);
    var ms = Number(delay) || 0;
    if (ms >= 5000) {
      try {
        var calls = JSON.parse(sessionStorage.getItem('cxDelayCalls') || '[]');
        calls.push(ms);
        sessionStorage.setItem('cxDelayCalls', JSON.stringify(calls));
      } catch (error) {}
    }
    return nativeSetTimeout.apply(window, [fn, Math.min(ms, 15)].concat(args));
  };
})();
window.__freeocs = {
  request: function (path, options) {
    var body = (options && options.body) || {};
    window.__cxCalls.push({ path: path, body: body });
    if (path.endsWith('/poll')) {
      return Promise.resolve({
        desired_running: true,
        lease: true,
        revision: 7,
        auto_submit: false,
        settings: {
          play_video: true,
          skip_video: false,
          skip_answer: false,
          mute_video: true,
          keep_mouse_active: true,
          keep_playback_rate: true,
          auto_next_chapter: false,
          video_only: false,
          auto_view_document: false,
          ocr_questions: false,
          playback_rate: 1,
          allow_short_answer: true,
          max_questions_per_page: 100,
          max_questions_per_batch: 6,
          answer_timeout: 30,
          answer_temperature: 0.2,
          click_interval_ms: 200,
          click_jitter_ms: 0
        },
        click: { interval_ms: 200, jitter_ms: 0 }
      });
    }
    if (path.endsWith('/event')) {
      if (body.type === 'log') {
        var logs = JSON.parse(sessionStorage.getItem('cxLogs') || '[]');
        logs.push(body.message);
        sessionStorage.setItem('cxLogs', JSON.stringify(logs));
      }
      if (body.type === 'finished' || body.type === 'stopped') {
        sessionStorage.setItem('cxFinal', JSON.stringify(body));
      }
      return Promise.resolve({ ok: true });
    }
    return Promise.resolve({ ok: true });
  }
};
"""


def run_scenario(playwright, scenario: str) -> tuple[bool, dict[str, object]]:
    browser = playwright.chromium.launch(
        executable_path=str(THORIUM),
        headless=True,
        args=["--no-sandbox", "--disable-gpu"],
    )
    top_loads = {"count": 0}
    try:
        context = browser.new_context()

        def handle(route):
            parsed = urlparse(route.request.url)
            query = parse_qs(parsed.query)
            if parsed.path == "/mycourse/studentstudy":
                top_loads["count"] += 1
                html = TOP_PAGE.replace("__TOP__", str(top_loads["count"]))
            elif parsed.path == "/knowledge/cards":
                num = int(query.get("num", ["0"])[0])
                if num == 0:
                    html = DONE_CARD
                else:
                    mode = "fail"
                    if scenario == "recover" and top_loads["count"] >= 4:
                        mode = "ok"
                    html = (
                        ACTIVE_CARD.replace("__MODE__", mode)
                        .replace("__TOP__", str(top_loads["count"]))
                    )
            elif parsed.path == "/ananas/modules/video/index.html":
                mode = query.get("mode", ["fail"])[0]
                html = OK_VIDEO_PAGE if mode == "ok" else FAIL_VIDEO_PAGE
            else:
                route.fulfill(status=404, content_type="text/plain", body="not found")
                return
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=html)

        context.route("https://mooc1.chaoxing.com/**", handle)
        context.add_init_script(STUB)
        context.add_init_script(path=str(AGENT))
        page = context.new_page()
        page.goto(
            "https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId=900",
            wait_until="domcontentloaded",
        )
        deadline = time.time() + 35
        final = None
        while time.time() < deadline:
            try:
                raw = page.evaluate("() => sessionStorage.getItem('cxFinal')")
            except Exception:
                raw = None
            if raw:
                final = json.loads(raw)
                break
            time.sleep(0.2)
        try:
            state = page.evaluate(
                "() => ({"
                " logs: JSON.parse(sessionStorage.getItem('cxLogs') || '[]'),"
                " delays: JSON.parse(sessionStorage.getItem('cxDelayCalls') || '[]'),"
                " retryState: sessionStorage.getItem('foc-cx-video-refresh-retry'),"
                " lineClicks: Number(sessionStorage.getItem('cxLineClicks') || 0),"
                " failedVideoSeen: Number(sessionStorage.getItem('cxFailedVideoSeen') || 0),"
                " playableVideoSeen: Number(sessionStorage.getItem('cxPlayableVideoSeen') || 0)"
                "})"
            )
        except Exception as exc:  # navigation still in flight
            state = {
                "logs": [],
                "delays": [],
                "retryState": None,
                "lineClicks": 0,
                "failedVideoSeen": 0,
                "playableVideoSeen": 0,
                "error": str(exc),
            }
        logs = [str(line) for line in state["logs"]]
        delays = state["delays"]
        final_message = str((final or {}).get("message", "")) if isinstance(final, dict) else ""
        scheduled = [
            n for n in range(1, 11)
            if any(
                "刷新页面并重新播放视频" in line and f"第 {n}/10 次重试" in line
                for line in logs
            )
        ]
        resumed = [
            n for n in range(1, 11)
            if any(
                f"开始第 {n}/10 次刷新后的重新播放" in line
                for line in logs
            )
        ]
        tried_lines = any("切换到线路：公网" in line for line in logs)
        all_lines_failed = any("所有可用线路均已尝试，仍无法播放" in line for line in logs)
        if scenario == "exhausted":
            ok = (
                isinstance(final, dict)
                and final.get("type") == "stopped"
                and "刷新重试 10 次仍无法播放" in final_message
                and "已暂停进程" in final_message
                and top_loads["count"] == 11
                and scheduled == list(range(1, 11))
                and resumed == list(range(1, 11))
                and delays == [10000] * 9
                and state["retryState"] is None
                and tried_lines
                and all_lines_failed
                and state["lineClicks"] >= 2
            )
        else:
            ok = (
                isinstance(final, dict)
                and final.get("type") == "finished"
                and top_loads["count"] == 4
                and scheduled == [1, 2, 3]
                and resumed == [1, 2, 3]
                and delays == [10000, 10000]
                and state["retryState"] is None
                and state["playableVideoSeen"] >= 1
                and any("已清除刷新重试状态（此前第 3/10 次刷新重播）" in line for line in logs)
                and not any("已暂停进程" in line for line in logs)
            )
        return ok, {
            "scenario": scenario,
            "final": final,
            "topLoads": top_loads["count"],
            "scheduled": scheduled,
            "resumed": resumed,
            "delays": delays,
            "retryState": state["retryState"],
            "lineClicks": state["lineClicks"],
            "failedVideoSeen": state["failedVideoSeen"],
            "playableVideoSeen": state["playableVideoSeen"],
            "logs": logs[-18:],
        }
    finally:
        browser.close()


def main() -> int:
    from playwright.sync_api import sync_playwright

    if not AGENT.is_file():
        print("missing agent", AGENT)
        return 2
    if not THORIUM.is_file():
        print("missing thorium", THORIUM)
        return 2
    failed = 0
    with sync_playwright() as p:
        for scenario in ("exhausted", "recover"):
            ok, detail = run_scenario(p, scenario)
            print(("PASS" if ok else "FAIL"), scenario, json.dumps(detail, ensure_ascii=False))
            if not ok:
                failed += 1
    print("RESULT:", "PASS" if not failed else f"FAIL ({failed})")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
