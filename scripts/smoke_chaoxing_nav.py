# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""学习通章节页“答完/跳过题目后自动进入下一节”的浏览器冒烟测试。

这是开发者测试，不进入常规测试套件。它用 mock 页面复现 mooc2 章节页的
两个关键行为：

* 章节里的作业已经提交（``selectWorkQuestionYiPiYue`` 查看页）时，不能停住，
  必须点“下一节”继续；
* 一道题处理完后，必须继续推进到下一章，而不是把整次自动化结束掉。

运行：

    .venv/Scripts/python.exe scripts/smoke_chaoxing_nav.py
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENT = ROOT / "packages" / "src" / "chaoxing" / "web" / "page-agent.js"
THORIUM = ROOT / "data" / "chromium" / "thorium.exe"

PAGE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>学生学习页面</title>
<style>body{font:14px/1.5 sans-serif}#prevNextFocusNext{cursor:pointer;padding:8px;border:1px solid #36c;width:80px;text-align:center}</style>
</head><body>
<div id="chapter">章节</div>
<div id="prevNextFocusNext" onclick="nextStep()">下一节</div>
<iframe id="iframe" src="/blank.html" style="width:900px;height:400px"></iframe>
<script>
window.__nextClicks = 0;
function nextStep() {
  window.__nextClicks += 1;
  sessionStorage.setItem('cxClicks', String(Number(sessionStorage.getItem('cxClicks') || 0) + 1));
  const url = new URL(location.href);
  const chapter = url.searchParams.get('chapterId');
  const iframe = document.getElementById('iframe');
  if (chapter === '3') { window.__finished = true; return; }
  if (window.__nextClicks === 1) {
    iframe.src = '/quiz-review.html?' + chapter;
    return;
  }
  location.href = '/mycourse/studentstudy?chapterId=' + (Number(chapter) + 1);
}
</script>
</body></html>"""

QUIZ = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>查看已批阅作业</title></head>
<body>
<div class="newAnswerBx">
  <div class="questionLi"><div class="TiMu">1. 已提交的题目</div><div>我的答案：A</div></div>
</div>
</body></html>"""

BLANK = "<!doctype html><html><body>loading</body></html>"

STUB = """
window.__cxCalls = [];
window.__freeocs = {
  request: (path, options) => {
    const body = (options && options.body) || {};
    window.__cxCalls.push({path, body});
    if (path.endsWith('/poll')) {
      return Promise.resolve({
        desired_running: true,
        lease: true,
        revision: 7,
        auto_submit: true,
        settings: {
          play_video: false,
          mute_video: true,
          keep_mouse_active: true,
          keep_playback_rate: true,
          auto_next_chapter: true,
          playback_rate: 1,
          allow_short_answer: true,
          max_questions_per_page: 100,
          answer_timeout: 30,
          answer_temperature: 0.2,
          click_interval_ms: 200,
          click_jitter_ms: 0
        },
        click: {interval_ms: 200, jitter_ms: 0}
      });
    }
    if (path.endsWith('/event')) {
      if (body.type === 'log') {
        const all = JSON.parse(sessionStorage.getItem('cxLogs') || '[]');
        all.push(body.message);
        sessionStorage.setItem('cxLogs', JSON.stringify(all));
      }
      if (body.type === 'finished' || body.type === 'stopped') {
        sessionStorage.setItem('cxFinal', JSON.stringify(body));
      }
      return Promise.resolve({ok: true});
    }
    if (path.endsWith('/answer')) {
      return Promise.resolve({answers: ['B']});
    }
    return Promise.resolve({ok: true});
  }
};
"""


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
        if "/quiz-review.html" in url:
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=QUIZ)
        elif "/blank.html" in url:
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=BLANK)
        elif "/mycourse/studentstudy" in url:
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=PAGE)
        else:
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=PAGE)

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
        logs = []
        page.on("console", lambda m: logs.append(m.text))
        page.goto(
            "https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId=1",
            wait_until="domcontentloaded",
        )
        deadline = time.time() + 120
        while time.time() < deadline:
            try:
                state = page.evaluate(
                    "() => window.__CHAOXING__ ? window.__CHAOXING__.state : null"
                )
            except Exception:
                time.sleep(0.5)
                continue
            if state and state.get("mode") == "chapter" and not state.get("busy") and not state.get("running") and state.get("logs"):
                break
            time.sleep(1)
            if "chapterId=3" in page.url:
                break

        state = page.evaluate("() => window.__CHAOXING__ ? window.__CHAOXING__.state : null") or {}
        agent_logs = page.evaluate("() => JSON.parse(sessionStorage.getItem('cxLogs') || '[]')")
        final = page.evaluate("() => JSON.parse(sessionStorage.getItem('cxFinal') || 'null')")
        review_logs = [line for line in agent_logs if "跳过作答" in line]
        clicks = page.evaluate("() => Number(sessionStorage.getItem('cxClicks') || 0)")
        print("URL:", page.url)
        print("agent logs:", json.dumps(agent_logs[-8:], ensure_ascii=False))
        print("review skips:", len(review_logs), "next clicks:", clicks)
        print("final event:", json.dumps(final, ensure_ascii=False))
        ok = (
            "chapterId=3" in page.url
            and len(review_logs) >= 2
            and clicks >= 4
        )
        if not ok:
            for line in agent_logs:
                print("  log:", line)
        browser.close()
        result = 0 if ok else 1
    print("RESULT:", "PASS" if result == 0 else "FAIL")
    return result


if __name__ == "__main__":
    sys.exit(main())
