# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""WE Learn page-agent end-to-end tests against local DOM fixtures.

These tests do not touch the real course site: every page is served from a
local fixture, and a stubbed ``__freeocs`` bridge returns deterministic
answers.  They cover classic/AI courseware, matching, content-page skipping,
auto submit/advance, listening transcript injection, KokoClone speaking and
the floating panel/console page.

Run with::

    .venv\\Scripts\\python.exe scripts\\e2e_welearn.py

Playwright and a Chromium/Edge browser are required (the same dependency as
scripts/e2e_ucampus.py).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
AGENT = Path(
    os.environ.get("WELEARN_AGENT")
    or ROOT / "packages" / "src" / "welearn" / "web" / "page-agent.js"
)
CONSOLE = ROOT / "web" / "console.html"

WAV_JS = r"""
function wavB64(){const sr=16000,dur=0.6,n=Math.floor(sr*dur),buf=new ArrayBuffer(44+n*2),v=new DataView(buf);
const w=(o,s)=>{for(let i=0;i<s.length;i++)v.setUint8(o+i,s.charCodeAt(i));};
w(0,'RIFF');v.setUint32(4,36+n*2,true);w(8,'WAVE');w(12,'fmt ');v.setUint32(16,16,true);
v.setUint16(20,1,true);v.setUint16(22,1,true);v.setUint32(24,sr,true);v.setUint32(28,sr*2,true);
v.setUint16(32,2,true);v.setUint16(34,16,true);w(36,'data');v.setUint32(40,n*2,true);
for(let i=0;i<n;i++){v.setInt16(44+i*2,Math.sin(2*Math.PI*440*i/sr)*12000,true);}
let s='';const u=new Uint8Array(buf);for(let i=0;i<u.length;i++)s+=String.fromCharCode(u[i]);return btoa(s);}
"""


def poll_stub(
    *, active=True, auto_submit=False, auto_advance=True, short_answer=None, extra=""
):
    active_js = "true" if active else "false"
    advance_js = "true" if auto_advance else "false"
    submit_js = "true" if auto_submit else "false"
    short_js = json.dumps(short_answer)
    return (
        "window.__answers=[];window.__reqs=[];"
        + extra
        + "window.__freeocs={request:async(p,o)=>{window.__reqs.push(p.split('/').pop());"
        + "if(p.endsWith('/poll')) return {active:"
        + active_js
        + ",lease:"
        + active_js
        + ",prefer_official_key:false,generic_fallback:true,auto_enter_task:false,"
        + "auto_advance:"
        + advance_js
        + ",auto_speak:true,listening_asr:true,auto_submit:"
        + submit_js
        + ",fill_interval_ms:30,max_questions:10};"
        + "if(p.endsWith('/transcribe-url')) return {text:'LISTENING TRANSCRIPT ABOUT ROBBIE'};"
        + "if(p.endsWith('/storage-load')) return {data:window.__storage||{}};"
        + "if(p.endsWith('/storage-save')){window.__storage=(o.body||{}).data||window.__storage||{};"
        + "window.__storageSaves=(window.__storageSaves||0)+1;return {saved:true};}"
        + "if(p.endsWith('/tts')) return {audio_base64:wavB64(),mime:'audio/wav',ext:'wav',duration:0.6};"
        + "if(p.endsWith('/answer')){window.__answers.push(o.body.question);"
        + "const q=o.body.question||{};if(q.type==='fill'){const n=q.blanks||1;"
        + "return {answers:Array.from({length:n},(_,i)=>'ans'+(i+1))};}"
        + f"const short={short_js};if(short!==null) return {{answers:[short]}};"
        + "return {answers:['B']};}return {ok:true};}};"
    )


def open_page(browser, name, html, stub, viewport=None):
    page = browser.new_page(viewport=viewport or {"width": 1100, "height": 800})
    page.add_init_script(stub)
    page.route(
        f"**/{name}",
        lambda route, request, body=html: route.fulfill(
            status=200, content_type="text/html; charset=utf-8", body=body
        ),
    )
    page.goto(f"https://centercourseware.sflep.com/test/{name}")
    page.wait_for_timeout(300)
    page.add_script_tag(path=str(AGENT))
    return page


def case_cloze(browser):
    html = """<html><body><div class="normal_filling"><div class="block_white"><p>Please fill in the blank with the correct word from the reading passage.
    <input type="text"></p><p>Another sentence with a second blank here. <input type="text"></p></div></div></body></html>"""
    page = open_page(browser, "cloze.html", html, poll_stub())
    page.wait_for_timeout(3500)
    values = page.evaluate("() => [...document.querySelectorAll('input[type=text]')].map(e=>e.value)")
    page.close()
    return values == ["ans1", "ans2"], values


def case_cloze_answer_count_mismatch(browser):
    html = """<html><body><div class="normal_filling"><div class="block_white"><p>Please fill in the blank with the correct word from the reading passage.
    <input type="text"></p><p>Another sentence with a second blank here. <input type="text"></p></div></div></body></html>"""
    stub = (
        "window.__answers=[];window.__reqs=[];"
        "window.__freeocs={request:async(p,o)=>{"
        "if(p.endsWith('/poll')) return {active:true,lease:true,prefer_official_key:false,"
        "generic_fallback:true,auto_enter_task:false,auto_advance:false,auto_speak:false,"
        "listening_asr:false,auto_submit:false,fill_interval_ms:30,max_questions:10};"
        "if(p.endsWith('/answer')){const q=o.body.question||{};"
        "if(q.type==='fill') return {answers:['only-one']};"
        "return {answers:['B']};}return {ok:true};}};"
    )
    page = open_page(browser, "cloze-mismatch.html", html, stub)
    page.wait_for_timeout(3500)
    values = page.evaluate("() => [...document.querySelectorAll('input[type=text]')].map(e=>e.value)")
    page.close()
    return values == ["", ""], values


def case_cloze_direct_fill(browser):
    html = """<html><body><div class="normal_filling"><div class="block_white"><p>Please fill in the blank with the correct word from the reading passage.
    <input type="text"></p><p>Another sentence with a second blank here. <input type="text"></p></div></div></body></html>"""
    stub = (
        "window.__answers=[];window.__reqs=[];"
        "window.__freeocs={request:async(p,o)=>{"
        "if(p.endsWith('/poll')) return {active:true,lease:true,prefer_official_key:false,"
        "generic_fallback:true,auto_enter_task:false,auto_advance:false,auto_speak:false,"
        "listening_asr:false,auto_submit:false,fill_interval_ms:30,max_questions:10,"
        "fill_direct:true};"
        "if(p.endsWith('/answer')){const q=o.body.question||{};"
        "if(q.type==='fill') return {answers:['only-one']};"
        "return {answers:['B']};}return {ok:true};}};"
    )
    page = open_page(browser, "cloze-direct.html", html, stub)
    page.wait_for_timeout(3500)
    values = page.evaluate("() => [...document.querySelectorAll('input[type=text]')].map(e=>e.value)")
    page.close()
    return values == ["only-one", ""], values


def case_choice(browser):
    html = """<html><body><div class="subjective">
    <div data-controltype="choice"><ul data-itemtype="options"><li>A. one</li><li>B. two</li></ul>
    <div><span data-itemtype="stem">Choose two</span></div></div>
    <div data-controltype="choice"><ul data-itemtype="options"><li>A. red</li><li>B. blue</li></ul>
    <div><span data-itemtype="stem">Choose blue</span></div></div>
    </div><script>
    document.querySelectorAll('[data-itemtype=options] li').forEach(li=>li.addEventListener('click',()=>li.dataset.clicked='1'));
    </script></body></html>"""
    page = open_page(browser, "choice.html", html, poll_stub())
    page.wait_for_timeout(4000)
    clicked = page.evaluate("() => [...document.querySelectorAll('[data-itemtype=options] li')].map(e=>e.dataset.clicked||'')")
    page.close()
    return clicked == ["", "1", "", "1"], clicked


def case_matching(browser):
    html = """<html><body><div class="subjective">
    <div class="matching_subject"><span data-itemtype="matching_click">?</span>
      <span class="unittestresult"><input data-itemtype="input" data-solution="B" style="display:none"></span>
      <span data-itemtype="sn">1.</span><span>statement one</span></div>
    <div class="matching_subject"><span data-itemtype="matching_click">?</span>
      <span class="unittestresult"><input data-itemtype="input" data-solution="C" style="display:none"></span>
      <span data-itemtype="sn">2.</span><span>statement two</span></div>
    </div><script>
    document.querySelectorAll('[data-itemtype=matching_click]').forEach(btn=>btn.addEventListener('click',()=>{
      document.querySelectorAll('.letters').forEach(x=>x.remove());
      const box=document.createElement('div');box.className='letters';
      ['A','B','C'].forEach(letter=>{const h=document.createElement('h5');h.textContent=letter;
        h.onclick=()=>{btn.parentElement.querySelector('input').value=letter;box.remove();};box.appendChild(h);});
      document.body.appendChild(box);
    }));
    </script></body></html>"""
    page = open_page(browser, "matching.html", html, poll_stub())
    page.wait_for_timeout(4500)
    values = page.evaluate("() => [...document.querySelectorAll('.matching_subject input')].map(e=>e.value)")
    page.close()
    return values == ["B", "C"], values


NEW_SUBMIT_JS = """
function newSubmit(btn) {
  window.__submitted = (window.__submitted || 0) + 1;
  document.querySelectorAll(
    '[data-controltype="filling"], [data-controltype="fillinglong"], ' +
    '[data-controltype="choice"], [data-controltype="multichoice"], ' +
    '[data-controltype="writing"]'
  ).forEach((el) => el.setAttribute('data-submitted', ''));
  btn.style.display = 'none';
}
"""


def case_real_filling_direct(browser):
    """新版 pagecontrol 填空直接使用 DOM 内嵌 data-solution，不调用模型。"""
    html = """<html><body>
    <div data-controltype="pagecontrol"><ul>
      <li data-controltype="page" data-scoid="mock-fill"><div data-controltype="group">
        <section><div class="body"><article class="block_white"><div class="white_frame">
          <div data-controltype="filling" isblur="/">
            <span data-itemtype="sn">1)</span><input type="text" data-itemtype="input" data-solution="hearing">
          </div>
          <div data-controltype="filling" isblur="/">
            <span data-itemtype="sn">2)</span><input type="text" data-itemtype="input" data-solution="eighteen/18">
          </div>
          <div class="cmdbox">
            <a data-controltype="submit" class="cmd cmd_submit" onclick="newSubmit(this)">Submit</a>
          </div>
        </div></article></div></section>
      </div></li>
    </ul></div>
    <div class="nextcmd" onclick="window.__next=(window.__next||0)+1">下节</div>
    <script>""" + NEW_SUBMIT_JS + """</script></body></html>"""
    page = open_page(browser, "real-fill.html", html, poll_stub(auto_submit=True))
    page.wait_for_timeout(5200)
    data = page.evaluate(
        """() => ({
          values: [...document.querySelectorAll('input')].map(e => e.value),
          answers: window.__answers.length,
          submitted: window.__submitted || 0,
          next: window.__next || 0,
          status: document.querySelector('[data-role=status]')?.textContent || ''
        })"""
    )
    page.close()
    return (
        data["values"] == ["hearing", "eighteen"]
        and data["answers"] == 0
        and data["submitted"] == 1
        and data["next"] == 1
    ), data


def case_real_fillinglong_reference(browser):
    """新版长填空：优先 data-solution，缺失时取隐藏参考答案。"""
    html = """<html><body>
    <div data-controltype="pagecontrol"><ul>
      <li data-controltype="page" data-scoid="mock-long"><div data-controltype="group">
        <section><div class="body"><article class="block_white"><div class="white_frame">
          <div data-controltype="fillinglong" isblur="/">
            <textarea data-itemtype="textarea" data-solution="first answer/second answer"></textarea>
          </div>
          <div data-controltype="fillinglong" isblur="/">
            <textarea data-itemtype="textarea" data-solution=""></textarea>
            <div data-itemtype="result" style="display:none">
              <div><span>•</span><span>Reference point one.</span></div>
              <div><span>•</span><span>Reference point two.</span></div>
            </div>
          </div>
          <div class="cmdbox">
            <a data-controltype="submit" class="cmd cmd_submit" onclick="newSubmit(this)">Submit</a>
          </div>
        </div></article></div></section>
      </div></li>
    </ul></div>
    <div class="nextcmd" onclick="window.__next=(window.__next||0)+1">下节</div>
    <script>""" + NEW_SUBMIT_JS + """</script></body></html>"""
    page = open_page(browser, "real-long.html", html, poll_stub(auto_submit=True))
    page.wait_for_timeout(5200)
    data = page.evaluate(
        """() => ({
          values: [...document.querySelectorAll('textarea')].map(e => e.value),
          answers: window.__answers.length,
          submitted: window.__submitted || 0,
          next: window.__next || 0
        })"""
    )
    page.close()
    return (
        data["values"]
        == ["first answer", "Reference point one. Reference point two."]
        and data["answers"] == 0
        and data["submitted"] == 1
        and data["next"] == 1
    ), data


def case_real_choice_embedded(browser):
    """新版 choice/multichoice：按 data-solution 标记直接点正确选项。"""
    html = """<html><body>
    <div data-controltype="pagecontrol"><ul>
      <li data-controltype="page" data-scoid="mock-choice"><div data-controltype="group">
        <section><div class="body"><article class="block_white"><div class="white_frame">
          <div class="normal_choice">
            <div data-controltype="choice">
              <span data-itemtype="stem">Choose the right one.</span>
              <ul data-itemtype="options">
                <li><span>A) wrong</span></li>
                <li data-solution=""><span>B) right</span></li>
              </ul>
            </div>
          </div>
          <div class="normal_choice">
            <div data-controltype="multichoice">
              <span data-itemtype="stem">Choose all right ones.</span>
              <ul data-itemtype="options">
                <li data-solution=""><span>A. one</span></li>
                <li><span>B. wrong</span></li>
                <li data-solution=""><span>C. three</span></li>
              </ul>
            </div>
          </div>
          <div class="cmdbox">
            <a data-controltype="submit" class="cmd cmd_submit" onclick="newSubmit(this)">Submit</a>
          </div>
        </div></article></div></section>
      </div></li>
    </ul></div>
    <div class="nextcmd" onclick="window.__next=(window.__next||0)+1">下节</div>
    <script>
    """ + NEW_SUBMIT_JS + """
    document.querySelectorAll('[data-controltype="choice"] [data-itemtype=options] > li').forEach((li) => {
      li.addEventListener('click', () => {
        li.closest('[data-controltype]').querySelectorAll('[data-choiced]').forEach(x => x.removeAttribute('data-choiced'));
        li.setAttribute('data-choiced', '');
      });
    });
    document.querySelectorAll('[data-controltype="multichoice"] [data-itemtype=options] > li').forEach((li) => {
      li.addEventListener('click', () => {
        if (li.hasAttribute('data-choiced')) li.removeAttribute('data-choiced');
        else li.setAttribute('data-choiced', '');
      });
    });
    </script></body></html>"""
    page = open_page(browser, "real-choice.html", html, poll_stub(auto_submit=True))
    page.wait_for_timeout(5200)
    data = page.evaluate(
        """() => ({
          selected: [...document.querySelectorAll('[data-itemtype=options]')].map(
            ul => [...ul.children].map((li, i) => li.hasAttribute('data-choiced') ? i : -1).filter(i => i >= 0)
          ),
          answers: window.__answers.length,
          submitted: window.__submitted || 0,
          next: window.__next || 0
        })"""
    )
    page.close()
    return (
        data["selected"] == [[1], [0, 2]]
        and data["answers"] == 0
        and data["submitted"] == 1
        and data["next"] == 1
    ), data


def case_real_writing(browser):
    """新版写作：先点写作入口打开隐藏编辑框，再用模型作文提交。"""
    long_answer = " ".join(["dream"] * 125)
    html = """<html><body>
    <div data-controltype="pagecontrol"><ul>
      <li data-controltype="page" data-scoid="mock-writing"><div data-controltype="group">
        <section><div class="body"><article class="block_white">
          <div class="common_writing">
            <div class="writing_create" onclick="document.querySelector('.writting_pageBox').style.display='block'">开始写作</div>
          </div>
          <div class="writting_pageBox" style="display:none">
            <div data-controltype="writing" data-question="Work individually on a paragraph about My Dream Job. You must write a paragraph of no less than 120 words.">
              <textarea data-itemtype="textarea"></textarea>
            </div>
            <div class="cmdbox">
              <a data-controltype="submit" class="cmd cmd_submit" onclick="newSubmit(this)">Submit</a>
            </div>
          </div>
        </article></div></section>
      </div></li>
    </ul></div>
    <div class="nextcmd" onclick="window.__next=(window.__next||0)+1">下节</div>
    <script>""" + NEW_SUBMIT_JS + """</script></body></html>"""
    page = open_page(
        browser,
        "real-writing.html",
        html,
        poll_stub(auto_submit=True, short_answer=long_answer),
    )
    page.wait_for_timeout(7200)
    data = page.evaluate(
        """() => ({
          value: document.querySelector('textarea').value,
          answers: window.__answers.length,
          submitted: window.__submitted || 0,
          next: window.__next || 0,
          visible: !!document.querySelector('.writting_pageBox').offsetWidth
        })"""
    )
    page.close()
    return (
        data["value"] == long_answer
        and data["answers"] == 1
        and data["submitted"] == 1
        and data["next"] == 1
        and data["visible"] is True
    ), {**data, "value": data["value"][:40], "length": len(data["value"])}


def case_real_already_submitted(browser):
    """新版已提交页直接跳过，不重复调用模型，也不重复点击提交。"""
    html = """<html><body>
    <div data-controltype="pagecontrol"><ul>
      <li data-controltype="page" data-scoid="mock-done"><div data-controltype="group">
        <section><div class="body"><article class="block_white"><div class="white_frame">
          <div data-controltype="filling" data-submitted="">
            <input type="text" data-itemtype="input" data-solution="already" readonly value="already">
          </div>
          <div class="cmdbox">
            <a data-controltype="submit" class="cmd cmd_submit" style="display:none"
               onclick="window.__submitted=(window.__submitted||0)+1">Submit</a>
          </div>
        </div></article></div></section>
      </div></li>
    </ul></div>
    <div class="nextcmd" onclick="window.__next=(window.__next||0)+1">下节</div>
    </body></html>"""
    page = open_page(browser, "real-done.html", html, poll_stub(auto_submit=True))
    page.wait_for_timeout(4200)
    data = page.evaluate(
        """() => ({
          answers: window.__answers.length,
          submitted: window.__submitted || 0,
          next: window.__next || 0,
          status: document.querySelector('[data-role=status]')?.textContent || ''
        })"""
    )
    page.close()
    return (
        data["answers"] == 0 and data["submitted"] == 0 and data["next"] == 1
    ), data


def case_real_writing_sample(browser):
    """写作题有课件范文时直接用范文，模型不可用也能完成提交。"""
    sample = "<h4>My Dream Job</h4><div>" + " ".join(["career"] * 130) + "</div>"
    html = """<html><body>
    <div data-controltype="pagecontrol"><ul>
      <li data-controltype="page" data-scoid="mock-writing-sample"><div data-controltype="group">
        <section><div class="body"><article class="block_white">
          <div class="common_writing">
            <div class="writing_create" onclick="document.querySelector('.writting_pageBox').style.display='block'">开始写作</div>
          </div>
          <div class="samplePageBox" style="display:none"><div class="samplePage"><div class="samplecon">""" + sample + """</div></div></div>
          <div class="writting_pageBox" style="display:none">
            <div data-controltype="writing" data-question="Write a paragraph about My Dream Job. You must write a paragraph of no less than 120 words.">
              <textarea data-itemtype="textarea"></textarea>
            </div>
            <div class="cmdbox">
              <a data-controltype="submit" class="cmd cmd_submit" onclick="newSubmit(this)">Submit</a>
            </div>
          </div>
        </article></div></section>
      </div></li>
    </ul></div>
    <div class="nextcmd" onclick="window.__next=(window.__next||0)+1">下节</div>
    <script>""" + NEW_SUBMIT_JS + """</script></body></html>"""
    expected = " ".join(["career"] * 130)
    page = open_page(
        browser,
        "real-writing-sample.html",
        html,
        poll_stub(auto_submit=True, short_answer="unused model answer"),
    )
    page.wait_for_timeout(5200)
    data = page.evaluate(
        """() => ({
          value: document.querySelector('textarea').value,
          answers: window.__answers.length,
          submitted: window.__submitted || 0,
          next: window.__next || 0
        })"""
    )
    page.close()
    return (
        data["value"] == expected
        and data["answers"] == 0
        and data["submitted"] == 1
        and data["next"] == 1
    ), {**data, "value": data["value"][:40], "length": len(data["value"])}


def case_real_open_question_fallback(browser):
    """只有 (Answers may vary.) 的开放题兜底填充，不因模型不可用而跳过。"""
    html = """<html><body>
    <div data-controltype="pagecontrol"><ul>
      <li data-controltype="page" data-scoid="mock-open"><div data-controltype="group">
        <section><div class="body"><article class="block_white"><div class="white_frame">
          <div class="subjective">
            <div>Which part of Yeh’s life stories touches you the most?
              <div data-controltype="fillinglong" isblur="/">
                <textarea data-itemtype="textarea" data-solution=""></textarea>
                <div data-itemtype="result">(Answers may vary.)</div>
              </div>
            </div>
          </div>
          <div class="cmdbox">
            <a data-controltype="submit" class="cmd cmd_submit" onclick="newSubmit(this)">Submit</a>
          </div>
        </div></article></div></section>
      </div></li>
    </ul></div>
    <div class="nextcmd" onclick="window.__next=(window.__next||0)+1">下节</div>
    <script>""" + NEW_SUBMIT_JS + """</script></body></html>"""
    page = open_page(browser, "real-open.html", html, poll_stub(auto_submit=True))
    page.wait_for_timeout(5200)
    data = page.evaluate(
        """() => ({
          value: document.querySelector('textarea').value,
          answers: window.__answers.length,
          submitted: window.__submitted || 0,
          next: window.__next || 0
        })"""
    )
    page.close()
    return (
        "Yeh" in data["value"]
        and data["answers"] == 0
        and data["submitted"] == 1
        and data["next"] == 1
    ), data


def case_word_skip(browser):
    html = """<html><body><div class="subjective"><div class="word_card">infection</div>
    <div class="word_card">insurance</div></div>
    <div class="nextcmd" onclick="window.__next=(window.__next||0)+1">下节</div></body></html>"""
    page = open_page(browser, "word.html", html, poll_stub())
    page.wait_for_timeout(6500)
    data = page.evaluate("() => ({next:window.__next||0, answers:window.__answers.length})")
    page.close()
    return data == {"next": 1, "answers": 0}, data


def case_submit_advance(browser):
    html = """<html><body><div class="block_white"><p>Please fill in the blank with the correct word from the reading passage.
    <input type="text"></p></div>
    <a class="cmd cmd_submit" onclick="window.__submitted=(window.__submitted||0)+1">Submit</a>
    <div class="nextcmd" onclick="window.__next=(window.__next||0)+1">下节</div></body></html>"""
    page = open_page(browser, "submit.html", html, poll_stub(auto_submit=True))
    page.wait_for_timeout(9000)
    data = page.evaluate("() => ({submitted:window.__submitted||0,next:window.__next||0})")
    page.close()
    return data == {"submitted": 1, "next": 1}, data


def case_submit_confirm(browser):
    html = """<html><body><div class="normal_filling"><div class="block_white"><p>Please fill in the blank with the correct word from the reading passage.
    <input type="text"></p></div></div>
    <a class="cmd cmd_submit" id="submit">Submit</a>
    <div class="nextcmd" onclick="window.__next=(window.__next||0)+1">下节</div>
    <script>
    document.getElementById('submit').addEventListener('click',()=>{
      window.__submitted=(window.__submitted||0)+1;
      const box=document.createElement('div');box.className='layui-layer-btn';
      const yes=document.createElement('a');yes.textContent='是';yes.onclick=()=>{window.__yes=1;box.remove();};
      const no=document.createElement('a');no.textContent='否';
      box.append(yes,no);document.body.appendChild(box);
    });
    </script></body></html>"""
    page = open_page(browser, "confirm.html", html, poll_stub(auto_submit=True))
    page.wait_for_timeout(9000)
    data = page.evaluate("() => ({submitted:window.__submitted||0,yes:window.__yes||0,next:window.__next||0})")
    page.close()
    return data == {"submitted": 1, "yes": 1, "next": 1}, data


def case_submit_ai_courseware(browser):
    # The AI courseware renders its action bar as <div>/<span>, not <button>.
    html = """<html><body><div class="normal_choice"><div class="block_white">
    <p>Please fill in the blank with the correct word from the reading passage. <input type="text"></p></div>
    <div style="display:none" onclick="window.__hidden=(window.__hidden||0)+1">提交</div>
    <div class="normal_btn" onclick="window.__submitted=(window.__submitted||0)+1"><span>提交</span></div>
    <div class="nextcmd" onclick="window.__next=(window.__next||0)+1">下节</div></div></body></html>"""
    page = open_page(browser, "ai-submit.html", html, poll_stub(auto_submit=True))
    page.wait_for_timeout(9000)
    data = page.evaluate(
        "() => ({submitted:window.__submitted||0,hidden:window.__hidden||0,next:window.__next||0})"
    )
    page.close()
    return data == {"submitted": 1, "hidden": 0, "next": 1}, data


def case_media_not_skipped(browser):
    html = """<html><body><div class="subjective"><video src="https://appcourse.sflep.com/test/movie.mp4"></video>
    </div><div class="nextcmd" onclick="window.__next=(window.__next||0)+1">下节</div></body></html>"""
    page = open_page(browser, "media.html", html, poll_stub())
    page.wait_for_timeout(7000)
    data = page.evaluate("() => ({next:window.__next||0, answers:window.__answers.length})")
    page.close()
    return data == {"next": 1, "answers": 0}, data


def case_unfillable_skip(browser):
    html = """<html><body><div class="normal_filling"><div class="block_white"><p>Please fill in the blank with the correct word from the reading passage.
    <input type="text"></p></div></div>
    <a class="cmd cmd_submit" id="submit">Submit</a>
    <div class="nextcmd" onclick="window.__next=(window.__next||0)+1">下节</div>
    <script>document.getElementById('submit').addEventListener('click',()=>window.__submitted=(window.__submitted||0)+1);</script>
    </body></html>"""
    stub = (
        "window.__freeocs={request:async(p,o)=>{"
        "if(p.endsWith('/poll')) return {active:true,lease:true,prefer_official_key:false,"
        "generic_fallback:true,auto_enter_task:false,auto_advance:true,auto_speak:false,"
        "listening_asr:false,auto_submit:true,fill_interval_ms:30,max_questions:5};"
        "if(p.endsWith('/answer')) return {answers:[]};return {ok:true};}};"
    )
    page = open_page(browser, "unfillable.html", html, stub)
    page.wait_for_timeout(6500)
    data = page.evaluate("() => ({submitted:window.__submitted||0,next:window.__next||0})")
    page.close()
    return data == {"submitted": 0, "next": 1}, data


def case_listening(browser):
    html = """<html><body><div class="subjective"><video src="https://appcourse.sflep.com/test/movie.mp4"></video>
    <div class="block_white"><p>Listen to the video and fill in the blank with the correct word. <input type="text"></p></div></div></body></html>"""
    page = open_page(browser, "listening.html", html, poll_stub())
    page.wait_for_timeout(5000)
    data = page.evaluate("""() => ({value:document.querySelector('input').value,
      material:(window.__answers[0]||{}).material||''})""")
    page.close()
    return data.get("value") == "ans1" and "LISTENING TRANSCRIPT" in data.get("material", ""), data


def case_speaking(browser):
    html = """<html><body><div class="subjective"><div class="block_white"><p>Describe your dream in English.</p></div>
    <button class="record_voice">录制语音</button></div><script>
    window.__size=0;let rec=null,chunks=[];
    document.querySelector('.record_voice').onclick=async()=>{
      if(rec){rec.stop();return;}
      const stream=await navigator.mediaDevices.getUserMedia({audio:true});
      rec=new MediaRecorder(stream);chunks=[];
      rec.ondataavailable=e=>{if(e.data.size)chunks.push(e.data);};
      rec.onstop=()=>{window.__size=chunks.reduce((a,b)=>a+b.size,0);rec=null;};
      rec.start();
    };</script></body></html>"""
    page = open_page(browser, "speaking.html", html, poll_stub(extra=WAV_JS))
    page.wait_for_timeout(8000)
    data = page.evaluate("() => ({size:window.__size||0, subjective:!!(window.__answers[0]||{}).subjective})")
    page.close()
    return data.get("size", 0) > 1000 and data.get("subjective") is True, data


def case_submitted_once(browser):
    """作品列表里已经有内容时，不再重复录音/提交。"""
    html = """<html><body>
    <div class="xcontainer_audio_item"><span class="my_audio_name">作品 1</span>
      <div data-audiofile="https://courserec.sflep.com/a.mp3"></div></div>
    <div class="subjective"><button class="record_voice">录制语音</button></div>
    <script>window.__recClicks=0;
    document.querySelector('.record_voice').addEventListener('click',()=>{window.__recClicks+=1;});</script>
    </body></html>"""
    page = open_page(browser, "submitted.html", html, poll_stub(auto_advance=False, extra=WAV_JS))
    page.wait_for_timeout(6000)
    data = page.evaluate(
        """() => ({clicks: window.__recClicks || 0,
          logs: [...document.querySelectorAll('.foc-log-row')].map((r) => r.textContent).join(' | '),
          status: (document.querySelector('[data-role=status]') || {}).textContent || ''})"""
    )
    page.close()
    ok = data["clicks"] == 0 and "已有 1 个作品" in data["logs"]
    return ok, data


def case_reading_aloud(browser):
    """Reading Aloud：每句一个 record 控件，逐句录音并回填评分。"""
    html = """<html><body><style>[data-controltype=record]{width:40px;height:40px;background:#eee}</style>
    <div class="lrreading"><div data-controltype="record" data-maxcount="3" data-script="I e-mailed DJ Shiftee when I was 25.">
      <div></div><span data-item="remain">0/3</span></div>
      <div class="score"><div><span style="display:none">0</span></div></div></div>
    <div class="lrreading"><div data-controltype="record" data-maxcount="3" data-script="He wrote back the next day: challenge accepted.">
      <div></div><span data-item="remain">0/3</span></div>
      <div class="score"><div><span style="display:none">0</span></div></div></div>
    <script>
    document.querySelectorAll('[data-controltype=record]').forEach((el)=>{
      el.addEventListener('click',()=>{
        el.dataset.clicks=String(Number(el.dataset.clicks||0)+1);
        if(!el.hasAttribute('data-recording')){el.setAttribute('data-recording','');return;}
        el.removeAttribute('data-recording');
        setTimeout(()=>{
          const row=el.closest('.lrreading');
          const span=row.querySelector('.score span');span.textContent='85';span.style.display='';
          el.querySelector('[data-item=remain]').textContent='1/3';
        },800);
      });
    });
    </script></body></html>"""
    page = open_page(browser, "readaloud.html", html, poll_stub(extra=WAV_JS))
    page.wait_for_timeout(14000)
    data = page.evaluate("""() => ({
      clicks:[...document.querySelectorAll('[data-controltype=record]')].map(e=>e.dataset.clicks||'0'),
      scores:[...document.querySelectorAll('.score span')].map(e=>e.textContent),
      logs:[...document.querySelectorAll('.foc-log-row')].map(r=>r.textContent).join(' | ')})""")
    page.close()
    ok = (
        data["clicks"] == ["2", "2"]
        and data["scores"] == ["85", "85"]
        and "已录好并上传" in data["logs"]
    )
    return ok, data


def case_reload_no_repeat(browser):
    """同一页被平台重新加载后不再作答，避免同一节反复提交。"""
    html = """<html><body><div class="subjective">
    <div data-controltype="choice"><ul data-itemtype="options"><li>A. one</li><li>B. two</li></ul>
    <div><span data-itemtype="stem">Choose the right answer from the options below</span></div></div>
    </div><script>
    document.querySelectorAll('[data-itemtype=options] li').forEach(li=>li.addEventListener('click',()=>{
      const n=Number(localStorage.getItem('__clicks')||0)+1;
      localStorage.setItem('__clicks', String(n)); li.dataset.clicked='1';}));
    </script></body></html>"""
    stub = (
        "window.__freeocs={request:async(p,o)=>{"
        "if(p.endsWith('/poll')) return {active:true,lease:true,revision:7,"
        "prefer_official_key:false,generic_fallback:true,auto_enter_task:false,"
        "auto_advance:false,auto_speak:false,listening_asr:false,auto_submit:false,"
        "fill_interval_ms:30,max_questions:10};"
        "if(p.endsWith('/storage-load')) return {data:JSON.parse(localStorage.getItem('__store')||'{}')};"
        "if(p.endsWith('/storage-save')){localStorage.setItem('__store',JSON.stringify((o.body||{}).data||{}));"
        "return {saved:true};}"
        "if(p.endsWith('/answer')){const n=Number(localStorage.getItem('__asks')||0)+1;"
        "localStorage.setItem('__asks',String(n));return {answers:['B']};}"
        "return {ok:true};}};"
    )
    page = browser.new_page(viewport={"width": 1100, "height": 800})
    page.add_init_script(stub)
    page.add_init_script(path=str(AGENT))
    page.route(
        "**/reload.html",
        lambda route: route.fulfill(
            status=200, content_type="text/html; charset=utf-8", body=html
        ),
    )
    page.goto("https://centercourseware.sflep.com/test/reload.html")
    page.wait_for_timeout(3500)
    first = page.evaluate("""() => ({asks:localStorage.getItem('__asks'),
      clicks:localStorage.getItem('__clicks'),
      status:document.querySelector('[data-role=status]').textContent})""")
    page.reload(wait_until="domcontentloaded")
    page.wait_for_timeout(4000)
    second = page.evaluate("""() => ({asks:localStorage.getItem('__asks'),
      clicks:localStorage.getItem('__clicks'),
      status:document.querySelector('[data-role=status]').textContent,
      handled:window.__WELEARN__.handled()})""")
    page.close()
    ok = (
        first["asks"] == "1"
        and first["clicks"] == "1"
        and second["asks"] == "1"
        and second["clicks"] == "1"
        and "已经处理过" in second["status"]
    )
    return ok, {"first": first, "second": second}


def case_panel_drag(browser):
    html = """<html><body><div class="subjective"><div class="block_white"><p>Please fill in the blank with the correct word from the reading passage.
    <input type="text"></p></div></div></body></html>"""
    page = open_page(browser, "drag.html", html, poll_stub(active=False))
    page.wait_for_timeout(1200)
    head = page.evaluate("""() => { const r=document.querySelector('#freeocs-welearn-panel [data-role=head]').getBoundingClientRect();
      return {x:r.left+r.width/2,y:r.top+r.height/2}; }""")
    page.mouse.move(head["x"], head["y"])
    page.mouse.down()
    page.mouse.move(head["x"] - 160, head["y"] - 120, steps=4)
    page.mouse.up()
    page.wait_for_timeout(400)
    data = page.evaluate("""() => { const h=document.querySelector('#freeocs-welearn-panel');
      return {left:h.style.left, top:h.style.top,
        saved: JSON.stringify((window.__storage||{}).panelPosition||null),
        saves: window.__storageSaves||0}; }""")
    page.close()
    ok = bool(data["left"]) and data["saved"] not in ("null", "undefined") and data["saves"] >= 1
    return ok, data


def case_console(browser):
    stub = """window.__saved=null;window.pywebview={api:{
     get_module:async()=>({ok:true,module:{id:'welearn',name:'WE Learn',description:'test'}}),
     get_settings_schema:async()=>({ok:true,sections:[{id:'welearn',title:'WE Learn',fields:[
       {key:'auto_submit',type:'boolean',label:'自动提交',default:false},
       {key:'fill_interval_ms',type:'integer',label:'填写间隔',default:600}]}]}),
     get_settings_values:async()=>({ok:true,values:{welearn:{auto_submit:true,fill_interval_ms:700},ui:{theme:'dark'}}}),
     get_module_state:async()=>({ok:true,state:{running:true,message:'已连接',stats:{filled:3}}}),
     get_events:async()=>({ok:true,events:[{seq:1,ts:new Date().toISOString(),package:'welearn',level:'info',message:'测试日志'}],last_seq:1}),
     module_start:async()=>({ok:true}),module_stop:async()=>({ok:true}),
     close_module_console:async()=>({ok:true}),
     save_settings:async(s,v)=>{window.__saved={s,v};return {ok:true};}
    }};"""
    page = browser.new_page(viewport={"width": 1100, "height": 800})
    page.add_init_script(stub)
    page.goto(CONSOLE.as_uri() + "?module=welearn")
    page.wait_for_timeout(1200)
    data = page.evaluate("""() => ({name:document.querySelector('#console-name').textContent,
      auto:document.querySelector('[data-key=auto_submit]').checked,
      logs:document.querySelectorAll('.console-log-row').length,
      theme:document.documentElement.dataset.theme})""")
    page.close()
    return data.get("name") == "WE Learn" and data.get("auto") is True and data.get("logs") == 1, data


CASES = [
    ("ET 课件回填", None),  # covered by welearn_smoke.py separately
    ("AI 填空", case_cloze),
    ("填空答案数量不匹配不填", case_cloze_answer_count_mismatch),
    ("填空直接填写模式", case_cloze_direct_fill),
    ("AI 选择", case_choice),
    ("AI 匹配", case_matching),
    ("新版内嵌答案填空", case_real_filling_direct),
    ("新版长填空参考答案", case_real_fillinglong_reference),
    ("新版内嵌答案选择/多选", case_real_choice_embedded),
    ("新版写作打开编辑器", case_real_writing),
    ("新版写作使用范文", case_real_writing_sample),
    ("新版开放题无模型兜底", case_real_open_question_fallback),
    ("新版已提交页跳过", case_real_already_submitted),
    ("单词内容页跳过", case_word_skip),
    ("无法填写题目跳过", case_unfillable_skip),
    ("自动提交并下一节", case_submit_advance),
    ("自动提交确认“是”", case_submit_confirm),
    ("AI 课件 div 提交按钮", case_submit_ai_courseware),
    ("无题视频页也跳过", case_media_not_skipped),
    ("听力转写材料", case_listening),
    ("口语 TTS 录音", case_speaking),
    ("逐句朗读录音", case_reading_aloud),
    ("已交过就不再提交", case_submitted_once),
    ("同页刷新不重复作答", case_reload_no_repeat),
    ("悬浮窗拖动", case_panel_drag),
    ("模块控制台", case_console),
]


def main() -> int:
    failures = []
    with sync_playwright() as playwright:
        channel = "msedge" if sys.platform == "win32" else None
        browser = playwright.chromium.launch(channel=channel, headless=True)
        for name, fn in CASES:
            if fn is None:
                continue
            try:
                ok, detail = fn(browser)
            except Exception as exc:  # noqa: BLE001
                ok, detail = False, f"exception: {exc}"
            print(("PASS" if ok else "FAIL"), name, json.dumps(detail, ensure_ascii=False)[:300])
            if not ok:
                failures.append(name)
        browser.close()
    print("FAILED:", failures if failures else "none")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
