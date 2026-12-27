# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""学习通空答案/模型失败时禁止自动提交的浏览器冒烟测试。

覆盖三种场景（全部开启 auto_submit）：
1. 模型接口 HTTP 401：批量请求失败后立即停止，不逐题重试，不提交；
2. 模型返回空答案：两题都回填失败，不提交；
3. 部分题目有答案、部分为空：只填写成功的题，审核发现未填写题目后阻止提交。

运行：

    .venv/Scripts/python.exe scripts/smoke_chaoxing_no_blank_submit.py
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENT = ROOT / "packages" / "src" / "chaoxing" / "web" / "page-agent.js"
THORIUM = ROOT / "data" / "chromium" / "thorium.exe"

QUIZ_PAGE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>章节测验</title>
<style>
.TiMu{display:block;padding:8px}
.Zy_ulTop{list-style:none;padding:0}
.Zy_ulTop li{display:inline-block;margin:6px;padding:6px 14px;border:1px solid #999;cursor:pointer}
.Zy_ulTop li.check_answer{background:#36c;color:#fff}
.btnSubmit{display:inline-block;margin:10px;padding:6px 16px;border:1px solid #36c;cursor:pointer}
#confirm{display:none;margin:10px;padding:6px 16px;border:1px solid #36c;cursor:pointer}
</style></head><body>
<div class="TiMu"><div class="Zy_TItle">1. 【判断题】地球是圆的。</div>
  <ul class="Zy_ulTop"><li onclick="addChoice(this)">A. 对</li><li onclick="addChoice(this)">B. 错</li></ul>
</div>
<div class="TiMu"><div class="Zy_TItle">2. 【判断题】太阳从西边升起。</div>
  <ul class="Zy_ulTop"><li onclick="addChoice(this)">A. 对</li><li onclick="addChoice(this)">B. 错</li></ul>
</div>
<div class="btnSubmit" onclick="submitWork()">提交</div>
<div class="popDiv Marking" id="confirm">确认提交？<a href="javascript:" onclick="confirmWork()">提交</a></div>
<div id="result"></div>
<script>
function addChoice(el) {
  el.parentElement.querySelectorAll('li').forEach(function (li) { li.classList.remove('check_answer'); });
  el.classList.add('check_answer');
}
function submitWork() {
  sessionStorage.setItem('cxSubmitClicks', String(Number(sessionStorage.getItem('cxSubmitClicks') || 0) + 1));
  document.getElementById('confirm').style.display = 'inline-block';
}
function confirmWork() {
  sessionStorage.setItem('cxConfirmClicks', String(Number(sessionStorage.getItem('cxConfirmClicks') || 0) + 1));
  document.getElementById('confirm').style.display = 'none';
  document.getElementById('result').innerHTML = '<div class="newAnswerBx">本次成绩 100 分 已完成 提交成功</div>';
}
</script></body></html>"""

STUB = """
window.__cxCalls = [];
window.__cxScenario = __SCENARIO__;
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
          play_video: false,
          mute_video: true,
          keep_mouse_active: true,
          keep_playback_rate: true,
          auto_next_chapter: false,
          auto_submit: true,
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
        var all = JSON.parse(sessionStorage.getItem('cxLogs') || '[]');
        all.push(body.message);
        sessionStorage.setItem('cxLogs', JSON.stringify(all));
      }
      if (body.type === 'finished' || body.type === 'stopped') {
        sessionStorage.setItem('cxFinal', JSON.stringify(body));
      }
      return Promise.resolve({ ok: true });
    }
    if (path.endsWith('/answer-batch')) {
      if (window.__cxScenario === 'auth') {
        return Promise.reject(new Error('模型服务返回 HTTP 401：Authentication Fails, Your api key: ****8583 is invalid'));
      }
      if (window.__cxScenario === 'empty') return Promise.resolve({ answers: {} });
      if (window.__cxScenario === 'partial') return Promise.resolve({ answers: { '1': ['B'] } });
    }
    if (path.endsWith('/answer')) {
      if (window.__cxScenario === 'auth') {
        return Promise.reject(new Error('模型服务返回 HTTP 401：Authentication Fails, Your api key: ****8583 is invalid'));
      }
      if (window.__cxScenario === 'empty' || window.__cxScenario === 'partial') {
        return Promise.resolve({ answers: [] });
      }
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
    try:
        context = browser.new_context()
        context.route(
            "https://mooc1.chaoxing.com/**",
            lambda route: route.fulfill(
                status=200, content_type="text/html; charset=utf-8", body=QUIZ_PAGE
            ),
        )
        context.add_init_script(STUB.replace("__SCENARIO__", json.dumps(scenario)))
        context.add_init_script(path=str(AGENT))
        page = context.new_page()
        page.goto(
            "https://mooc1.chaoxing.com/work/doHomeWorkNew?courseId=1",
            wait_until="domcontentloaded",
        )
        deadline = time.time() + 20
        final = None
        while time.time() < deadline:
            try:
                raw = page.evaluate("() => sessionStorage.getItem('cxFinal')")
            except Exception:
                raw = None
            if raw:
                final = json.loads(raw)
                break
            time.sleep(0.25)
        state = page.evaluate(
            "() => ({"
            "logs: JSON.parse(sessionStorage.getItem('cxLogs') || '[]'),"
            "submitClicks: Number(sessionStorage.getItem('cxSubmitClicks') || 0),"
            "confirmClicks: Number(sessionStorage.getItem('cxConfirmClicks') || 0),"
            "selected: Array.from(document.querySelectorAll('.TiMu')).map(el => !!el.querySelector('li.check_answer')),"
            "calls: (window.__cxCalls || []).map(item => item.path)"
            "})"
        )
        logs = state["logs"]
        calls = state["calls"]
        final_message = str((final or {}).get("message", ""))
        blocked = (
            final is not None
            and final.get("type") == "stopped"
            and "答题未完成，已阻止提交" in final_message
            and state["submitClicks"] == 0
            and state["confirmClicks"] == 0
            and any(
                "答题未完成" in line and ("已阻止" in line or "阻止自动提交" in line)
                for line in logs
            )
        )
        if scenario == "auth":
            ok = (
                blocked
                and any("模型认证/配置失败" in line for line in logs)
                and sum(str(path).endswith("/answer-batch") for path in calls) == 1
                and sum(str(path).endswith("/answer") for path in calls) == 0
                and state["selected"] == [False, False]
            )
        elif scenario == "empty":
            ok = (
                blocked
                and sum(str(path).endswith("/answer-batch") for path in calls) == 1
                and sum(str(path).endswith("/answer") for path in calls) == 2
                and state["selected"] == [False, False]
            )
        else:
            ok = blocked and state["selected"] == [True, False]
        return ok, {
            "scenario": scenario,
            "final": final,
            "submitClicks": state["submitClicks"],
            "confirmClicks": state["confirmClicks"],
            "selected": state["selected"],
            "answerCalls": sum(str(path).endswith("/answer") for path in calls),
            "batchCalls": sum(str(path).endswith("/answer-batch") for path in calls),
            "logs": logs[-8:],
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
        for scenario in ("auth", "empty", "partial"):
            ok, detail = run_scenario(p, scenario)
            print(("PASS" if ok else "FAIL"), scenario, json.dumps(detail, ensure_ascii=False))
            if not ok:
                failed += 1
    print("RESULT:", "PASS" if not failed else f"FAIL ({failed})")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
