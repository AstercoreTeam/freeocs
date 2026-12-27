/**
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 *
 * 学习通（超星）页面 Agent。
 *
 * 只在顶层页面运行：旧版课程页的章节内容、视频播放器都通过同源 iframe
 * 暴露给顶层页面，因此顶层页面可以统一驱动视频、弹题与测验。
 */

(() => {
  'use strict';

  if (window.top !== window) return;

  const AGENT_VERSION = '0.1.19';
  const CFG = {
    playVideo: true,
    skipVideo: false,
    skipAnswer: false,
    muteVideo: true,
    keepMouseActive: true,
    playbackRate: 4,
    videoOnly: false,
    autoViewDocument: true,
    keepPlaybackRate: true,
    autoNextChapter: true,
    autoSubmit: false,
    ocrQuestions: true,
    questionLog: false,
    allowShortAnswer: true,
    maxQuestions: 100,
    maxQuestionsPerBatch: 6,
    answerTimeoutMs: 180000,
    clickIntervalMs: 1200,
    clickJitterMs: 400,
    maxTasksPerRun: 80,
  };
  const S = {
    running: false,
    busy: false,
    stopped: false,
    mode: '',
    status: '初始化',
    connected: null,
    agentId: '',
    revision: -1,
    answered: 0,
    completedSets: 0,
    errors: 0,
    lastQuestion: '',
    lastAnswer: '',
    logs: [],
    startedAt: 0,
    stopAcked: false,
    pollFailures: 0,
  };
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const now = () => Date.now();
  const activeRequests = new Set();
  function abortActiveRequests() {
    for (const controller of activeRequests) {
      try {
        controller.abort();
      } catch (_) {
        // Already settled.
      }
    }
    activeRequests.clear();
  }
  const norm = (value) =>
    String(value ?? '')
      .replace(/\u00a0/g, ' ')
      .replace(/[ \t]+/g, ' ')
      .replace(/\n{3,}/g, '\n\n')
      .trim();
  // 学习通用 font-cxsecret 字体做文字反爬：DOM 里是生僻替换字，字体渲染后
  // 才是真实汉字。这里内置常见字形的反解表；遇到未知替换字会原样保留。
  const SECRET_MAP = {
    '\u5461': '面',
    '\u5463': '和',
    '\u5464': '里',
    '\u5465': '土',
    '\u5466': '平',
    '\u5467': '积',
    '\u5469': '界',
    '\u546A': '国',
    '\u546B': '卫',
    '\u546C': '不',
    '\u546D': '放',
    '\u546E': '们',
    '\u546F': '的',
    '\u5470': '上',
    '\u5471': '领',
    '\u5472': '家',
    '\u6DCD': '世',
    '\u8FE1': '多',
  };
  const SECRET_RE = new RegExp(`[${Object.keys(SECRET_MAP).join('')}]`, 'g');
  function decodeSecret(value) {
    return String(value ?? '').replace(SECRET_RE, (character) => SECRET_MAP[character] || character);
  }
  const escapeHtml = (value) =>
    String(value ?? '').replace(/[&<>]/g, (character) => (
      { '&': '&amp;', '<': '&lt;', '>': '&gt;' }[character]
    ));
  function moduleRequest(method, body = {}) {
    const controller = new AbortController();
    activeRequests.add(controller);
    return __freeocs.request(`/api/module/chaoxing/${method}`, {
      method: 'POST',
      body,
      signal: controller.signal,
    }).finally(() => {
      activeRequests.delete(controller);
    });
  }
  /* ------------------------------------------------------------------ */
  /* 悬浮状态窗                                                         */
  /* ------------------------------------------------------------------ */
  const PANEL_ID = 'cx-auto-panel-host';
  const PANEL_CSS = `
    .panel{width:250px;background:rgba(13,23,38,.95);color:#e3edf8;border:1px solid #2b3f5a;
      border-radius:10px;box-shadow:0 10px 26px rgba(0,0,0,.38);font:12px/1.55 "Segoe UI","Microsoft YaHei",sans-serif;
      overflow:hidden;user-select:none}
    .head{display:flex;align-items:center;gap:6px;padding:7px 9px;background:#16273d;cursor:move}
    .dot{width:8px;height:8px;border-radius:50%;background:#7d8ea3;flex:0 0 auto}
    .dot.on{background:#32c981;box-shadow:0 0 8px #32c981aa}
    .dot.warn{background:#e0a54a}
    .dot.err{background:#e56868}
    .title{flex:1 1 auto;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
    .head button{border:0;background:transparent;color:#93a4ba;font:inherit;cursor:pointer;padding:0 2px}
    .body{padding:8px 9px 9px}
    .line{display:flex;gap:8px;justify-content:space-between;margin-bottom:2px}
    .line span{color:#8fa2b8;flex:0 0 auto}
    .line b{font-weight:600;color:#dce8f6;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
    .metrics{display:flex;gap:8px;color:#9fb4c9;margin-top:6px;font-size:11px}
    .buttons{display:flex;gap:6px;margin-top:8px}
    .buttons button{flex:1;border:1px solid #33506f;background:#1d3248;color:#d8e6f5;
      border-radius:6px;padding:4px 0;font:inherit;cursor:pointer}
    .buttons button.primary{background:#1f6feb;border-color:#1f6feb;color:#fff}
    .buttons button:disabled{opacity:.45;cursor:default}
    .logs{margin-top:6px;border-top:1px solid #22344a;padding-top:5px;color:#8fa2b8;font-size:11px}
    .logs div{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
    .logs div.err{color:#ff9b9b}
    .collapsed .body{display:none}
  `;
  let panel = null;
  let panelDrag = null;
  function setText(el, value) {
    if (el && el.textContent !== String(value ?? '')) el.textContent = String(value ?? '');
  }
  function ensurePanel() {
    if (panel) return panel;
    if (!document.documentElement) return null;
    document.getElementById(PANEL_ID)?.remove();
    const host = document.createElement('div');
    host.id = PANEL_ID;
    host.style.cssText = 'position:fixed;right:18px;bottom:18px;z-index:2147483647;';
    const shadow = host.attachShadow ? host.attachShadow({ mode: 'open' }) : host;
    shadow.innerHTML = `<style>${PANEL_CSS}</style>
      <div class="panel" id="panel">
        <div class="head" id="head">
          <span class="dot" id="dot"></span>
          <span class="title">学习通自动学习</span>
          <button id="toggle" type="button" title="收起 / 展开">—</button>
        </div>
        <div class="body">
          <div class="line"><span>状态</span><b id="state">初始化</b></div>
          <div class="line"><span>操作</span><b id="action">等待启动</b></div>
          <div class="line"><span>页面</span><b id="page">-</b></div>
          <div class="metrics"><span id="mAnswered">答题 0</span><span id="mSets">完成 0</span><span id="mErrors">错误 0</span></div>
          <div class="buttons">
            <button id="start" class="primary" type="button">开始</button>
            <button id="stop" type="button">停止</button>
            <button id="diag" type="button">诊断</button>
          </div>
          <div class="logs" id="logs"><div>等待启动…</div></div>
        </div>
      </div>`;
    const pick = (id) => shadow.getElementById(id) || shadow.querySelector(`#${id}`);
    panel = {
      host,
      panel: pick('panel'),
      dot: pick('dot'),
      toggle: pick('toggle'),
      state: pick('state'),
      action: pick('action'),
      page: pick('page'),
      mAnswered: pick('mAnswered'),
      mSets: pick('mSets'),
      mErrors: pick('mErrors'),
      logs: pick('logs'),
      start: pick('start'),
      stop: pick('stop'),
      diag: pick('diag'),
    };
    pick('start').addEventListener('click', () => void startFromPanel());
    pick('stop').addEventListener('click', () => void stopFromPanel());
    pick('diag').addEventListener('click', () => void diagnose());
    pick('toggle').addEventListener('click', () => {
      panel.panel.classList.toggle('collapsed');
    });
    pick('head').addEventListener('pointerdown', (event) => {
      if (event.target === pick('toggle')) return;
      const rect = host.getBoundingClientRect();
      panelDrag = { left: rect.left, top: rect.top, x: event.clientX, y: event.clientY };
      try { pick('head').setPointerCapture?.(event.pointerId); } catch (error) { /* ignore */ }
    });
    pick('head').addEventListener('pointermove', (event) => {
      if (!panelDrag) return;
      const maxLeft = Math.max(8, window.innerWidth - 260);
      const maxTop = Math.max(8, window.innerHeight - 80);
      host.style.left = `${Math.min(Math.max(8, panelDrag.left + event.clientX - panelDrag.x), maxLeft)}px`;
      host.style.top = `${Math.min(Math.max(8, panelDrag.top + event.clientY - panelDrag.y), maxTop)}px`;
      host.style.right = 'auto';
      host.style.bottom = 'auto';
    });
    pick('head').addEventListener('pointerup', () => { panelDrag = null; });
    pick('head').addEventListener('pointercancel', () => { panelDrag = null; });
    document.documentElement.appendChild(host);
    return panel;
  }
  const MODE_LABELS = {
    course: '课程目录',
    chapter: '章节学习',
    video: '视频页',
    quiz: '作业/测验',
    review: '答案查看页',
    result: '成绩页',
    loading: '页面跳转中',
    other: '其他页面',
  };
  function hasEditableQuestionControls(doc) {
    if (!doc) return false;
    return Boolean(
      doc.querySelector(
        'li[onclick*="addChoice"], li[onclick*="addMultipleChoice"], .Zy_ulTop li[onclick], ' +
        '.questionLi textarea, .TiMu textarea, .questionLi input[type="text"], .TiMu input[type="text"], ' +
        '.questionLi [contenteditable="true"], .TiMu [contenteditable="true"]'
      )
    );
  }
  function isReviewPage() {
    if (/selectWorkQuestionYiPiYue/i.test(location.href)) return true;
    const docs = allDocs();
    if (/selectWorkQuestion/i.test(location.href)) {
      const editable = docs.some((doc) => hasEditableQuestionControls(doc)) || Boolean(findSubmitButton());
      if (!editable) return true;
    }
    for (const doc of docs) {
      if (!doc.querySelector('.newAnswerBx, .myAnswerBx')) continue;
      if (!hasEditableQuestionControls(doc)) return true;
    }
    return false;
  }
  function refreshPanel() {
    const els = ensurePanel();
    if (!els) return;
    els.dot.className = 'dot';
    if (S.connected === false) els.dot.classList.add('err');
    else if (S.running || S.busy) els.dot.classList.add('on');
    else if (S.connected === null) els.dot.classList.add('warn');
    setText(els.state, S.running || S.busy ? '运行中' : (S.stopped ? '已停止' : '待启动'));
    setText(els.action, S.status || '-');
    setText(els.page, MODE_LABELS[S.mode] || S.mode || '-');
    setText(els.mAnswered, `答题 ${S.answered}`);
    setText(els.mSets, `完成 ${S.completedSets}`);
    setText(els.mErrors, `错误 ${S.errors}`);
    els.start.disabled = S.running || S.busy;
    els.stop.disabled = !S.running && !S.busy;
    if (S.logs.length) {
      const signature = S.logs.map((item) => item.message).join('|');
      if (els.logs.dataset.signature !== signature) {
        els.logs.dataset.signature = signature;
        els.logs.replaceChildren();
        for (const item of S.logs) {
          const row = document.createElement('div');
          if (item.error) row.className = 'err';
          row.textContent = item.message;
          els.logs.appendChild(row);
        }
      }
    }
  }
  function log(message, isError = false) {
    const text = String(message || '').slice(0, 1000);
    S.logs.push({ message: text, error: Boolean(isError) });
    if (S.logs.length > 5) S.logs.shift();
    if (isError) console.warn('[CX]', text); else console.log('[CX]', text);
    reportEvent('log', { message: text, is_error: Boolean(isError) });
    refreshPanel();
  }
  function setStatus(text) {
    S.status = String(text || '');
    refreshPanel();
  }
  let statusTimer = 0;
  function reportStatus() {
    if (statusTimer) return;
    statusTimer = setTimeout(() => {
      statusTimer = 0;
      reportEvent('status', {
        status: {
          running: S.running,
          status: S.status,
          mode: S.mode,
          url: location.href,
          title: document.title,
          metrics: {
            questionsAnswered: S.answered,
            completedSets: S.completedSets,
            errors: S.errors,
          },
        },
      });
    }, 250);
  }
  function reportEvent(type, data = {}) {
    if (!S.agentId) return;
    moduleRequest('event', { agent_id: S.agentId, type, ...data }).catch(() => {});
  }
  /* ------------------------------------------------------------------ */
  /* 页面与通用 DOM 工具                                                */
  /* ------------------------------------------------------------------ */
  function rendered(el) {
    if (!el || !el.getBoundingClientRect) return false;
    const rect = el.getBoundingClientRect();
    if (rect.width < 4 || rect.height < 4) return false;
    const win = el.ownerDocument?.defaultView;
    if (!win) return false;
    try {
      const style = win.getComputedStyle(el);
      if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
    } catch (error) {
      return false;
    }
    return true;
  }
  function allDocs(depth = 3) {
    const docs = [];
    const visit = (doc, level) => {
      if (!doc || docs.includes(doc)) return;
      docs.push(doc);
      if (level >= depth) return;
      for (const frame of doc.querySelectorAll('iframe')) {
        try {
          const child = frame.contentDocument;
          if (child) visit(child, level + 1);
        } catch (error) {
          /* cross-origin */
        }
      }
    };
    visit(document, 0);
    return docs;
  }
  // 学习通播放器/线路选择器在部分课程里是 custom element（shadow DOM），
  // 普通 querySelectorAll 看不到；这里同时穿透 iframe 和 shadow root。
  function allRoots(depth = 3) {
    const roots = [];
    const visit = (root, level) => {
      if (!root || roots.includes(root)) return;
      roots.push(root);
      if (level >= depth) return;
      let frames = [];
      try { frames = [...root.querySelectorAll('iframe')]; } catch (error) { frames = []; }
      for (const frame of frames) {
        try {
          const child = frame.contentDocument;
          if (child) visit(child, level + 1);
        } catch (error) {
          /* cross-origin */
        }
      }
      let nodes = [];
      try { nodes = [...root.querySelectorAll('*')]; } catch (error) { nodes = []; }
      for (const el of nodes) {
        if (el.shadowRoot) visit(el.shadowRoot, level + 1);
      }
    };
    visit(document, 0);
    return roots;
  }
  function textOf(el) {
    return decodeSecret(norm(el?.innerText || el?.textContent || ''));
  }
  function clickEl(el) {
    if (!el) return false;
    try { el.scrollIntoView({ block: 'center', inline: 'nearest' }); } catch (error) { /* ignore */ }
    try {
      const rect = el.getBoundingClientRect();
      const opts = {
        bubbles: true,
        cancelable: true,
        clientX: rect.left + rect.width / 2,
        clientY: rect.top + rect.height / 2,
      };
      el.dispatchEvent(new MouseEvent('pointerdown', opts));
      el.dispatchEvent(new MouseEvent('mousedown', opts));
      el.dispatchEvent(new MouseEvent('pointerup', opts));
      el.dispatchEvent(new MouseEvent('mouseup', opts));
      el.click();
      return true;
    } catch (error) {
      return false;
    }
  }
  let lastClickAt = 0;
  async function humanClick(el, label) {
    if (!el) return false;
    const jitter = CFG.clickJitterMs > 0 ? (Math.random() * 2 - 1) * CFG.clickJitterMs : 0;
    const delay = Math.max(120, Math.round(CFG.clickIntervalMs + jitter));
    const wait = lastClickAt + delay - now();
    if (wait > 0) await sleep(wait);
    if (S.stopped) return false;
    lastClickAt = now();
    const name = String(label || textOf(el) || el.tagName || '').slice(0, 60);
    setStatus(`点击：${name}`);
    const ok = clickEl(el);
    reportEvent('click', {
      label: name || '点击',
      target: typeof el.className === 'string' ? el.className.slice(0, 80) : '',
      interval_ms: delay,
    });
    return ok;
  }
  async function waitFor(fn, timeout = 10000, interval = 300) {
    const started = now();
    while (now() - started < timeout) {
      if (S.stopped) return null;
      try {
        const value = fn();
        if (value) return value;
      } catch (error) { /* ignore */ }
      await sleep(interval);
    }
    return null;
  }
  function hash(value) {
    let h = 2166136261;
    for (let i = 0; i < value.length; i++) {
      h ^= value.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    return (h >>> 0).toString(36);
  }
  function findButton(pattern, docs = null) {
    const list = docs || allDocs();
    for (const doc of list) {
      const nodes = doc.querySelectorAll('button, a, [role="button"], div, span, input[type="button"], input[type="submit"]');
      for (const el of nodes) {
        if (!rendered(el)) continue;
        const text = textOf(el);
        if (!text || text.length > 40) continue;
        if (pattern.test(text)) return el;
      }
    }
    return null;
  }
  function detectMode() {
    const url = location.href;
    if (/\/mycourse\/transfer|\/transfer\?/i.test(url)) return 'loading';
    if (isReviewPage()) return 'review';
    if (/\/work\/|dowork|doHomeWork|selectWorkQuestion|work\/select/i.test(url)) return 'quiz';
    if (/\/exam\/|exam-ans|reVersionTest|test\/reVersion/i.test(url)) return 'quiz';
    if (/ananas\/modules\/video|\/video\/index\.html/i.test(url)) return 'video';
    if (/knowledge\/cards|mycourse\/studentstudy/i.test(url)) return 'chapter';
    if (/mycourse\/stu/i.test(url)) return 'course';
    if (document.querySelector('.questionLi, .TiMu, .exam-question')) return 'quiz';
    if (document.querySelector('video')) return 'video';
    if (document.querySelector('.chapter_item, [class*="chapter_item"]')) return 'course';
    return 'other';
  }
  function hasContent() {
    if (S.mode === 'course') return true;
    if (findVideo()) return true;
    if (questionRoots().length) return true;
    if (findPopup()) return true;
    return S.mode === 'chapter' && allDocs().length > 1;
  }
  /* ------------------------------------------------------------------ */
  /* 题目识别                                                           */
  /* ------------------------------------------------------------------ */
  const TYPE_RE = /(单选题|多选题|多项选择题|不定项选择题|判断题|填空题|简答题|论述题|主观题)/;
  function questionRoots() {
    const roots = [];
    for (const doc of allDocs()) {
      const nodes = doc.querySelectorAll('.questionLi, .TiMu, .question-item, .exam-question');
      for (const el of nodes) {
        if (!rendered(el)) continue;
        if (!inActiveTask(el)) continue;
        if (roots.some((item) => item.el.contains(el))) continue;
        if ([...el.querySelectorAll('.questionLi, .TiMu')].some((child) => child !== el)) continue;
        roots.push({ el, doc });
      }
    }
    return roots;
  }
  function optionClickTarget(el) {
    if (!el) return null;
    // 学习通把 addChoice(this) 绑在 li 上；点内部 <a> 可能被页面拦截。
    if (el.hasAttribute?.('onclick') || el.onclick) return el;
    return el.querySelector('input[type="radio"], input[type="checkbox"]') || el.querySelector('a') || el;
  }
  function collectOptions(root) {
    const byKey = new Map();
    const judge = [];
    const nodes = root.querySelectorAll(
      '.Zy_ulTop li, ul.Zy_ulTop > li, .answerList li, .option-item, .option, li'
    );
    for (const el of nodes) {
      if (!rendered(el)) continue;
      if (el.querySelector('.questionLi, .Zy_TItle')) continue;
      const raw = textOf(el);
      if (!raw || raw.length > 400) continue;
      if (/^(对|错|正确|错误|是|否|true|false)$/i.test(raw)) {
        judge.push({ el, text: raw });
        continue;
      }
      const match = raw.match(/^([A-Ha-h])\s*[.、．)）:：]?\s*([\s\S]+)$/);
      if (!match) continue;
      const key = match[1].toUpperCase();
      const text = norm(match[2]).replace(/^[.、．)）:：]\s*/, '');
      if (!text || !/[\u4e00-\u9fa5A-Za-z0-9]/.test(text)) continue;
      const candidate = {
        key,
        text,
        el,
        clickable: optionClickTarget(el),
        size: el.querySelectorAll('*').length,
        hasInput: Boolean(el.querySelector('input')),
      };
      const old = byKey.get(key);
      if (!old) { byKey.set(key, candidate); continue; }
      if (candidate.hasInput !== old.hasInput) {
        if (candidate.hasInput) byKey.set(key, candidate);
        continue;
      }
      if (candidate.size < old.size) byKey.set(key, candidate);
    }
    if (!byKey.size) {
      const videoOptions = [...root.querySelectorAll('.ans-videoquiz-opt')].filter((el) => rendered(el));
      if (videoOptions.length >= 2 && videoOptions.length <= 8) {
        videoOptions.forEach((el, index) => {
          const key = String.fromCharCode(65 + index);
          byKey.set(key, {
            key,
            text: textOf(el) || `选项 ${key}`,
            el,
            clickable: optionClickTarget(el),
            size: el.querySelectorAll('*').length,
            hasInput: Boolean(el.querySelector('input')),
          });
        });
      }
    }
    if (!byKey.size && judge.length === 2) {
      judge.forEach((item, index) => {
        const key = String.fromCharCode(65 + index);
        byKey.set(key, {
          key,
          text: item.text,
          el: item.el,
          clickable: optionClickTarget(item.el),
          size: item.el.querySelectorAll('*').length,
          hasInput: Boolean(item.el.querySelector('input')),
        });
      });
    }
    return [...byKey.values()].sort((a, b) => a.key.localeCompare(b.key));
  }
  function optionSelected(option) {
    const el = option.el;
    if (!el) return false;
    if (el.querySelector('input:checked, [aria-checked="true"], [aria-selected="true"]')) return true;
    if (el.querySelector('.check_answer, .check_answer_dx, .checked, .selected, .is-checked, .cur')) return true;
    const check = (node) => /(^|\s)(check_answer|check_answer_dx|checked|selected|cur|active|is-checked|sel)(\s|$)/.test(
      String(node?.className || '')
    );
    for (let node = el, i = 0; node && i < 3; i++, node = node.parentElement) {
      if (check(node)) return true;
    }
    return false;
  }
  function detectType(root, options, inputs, editors = []) {
    const text = textOf(root).slice(0, 400);
    if (/多项选择题|多选题|不定项/.test(text)) return 'multiple';
    if (/判断题/.test(text)) return 'judge';
    if (/填空题/.test(text)) return 'fill';
    if (/简答题|论述题|主观题/.test(text)) return 'short';
    if (root.querySelector('input[type="checkbox"]')) return 'multiple';
    if (options.length === 2 && options.every((o) => /^(对|错|正确|错误|是|否|true|false)$/i.test(o.text))) {
      return 'judge';
    }
    if (inputs.length) return 'fill';
    if (editors.length) return 'short';
    return 'single';
  }
  function stemOf(root, options) {
    const node = root.querySelector('.Zy_TItle, .newZy_TItle, .question-title, .stem') || root;
    const lines = textOf(node || root).split('\n').map((line) => norm(line)).filter(Boolean);
    const filtered = lines.filter((line) => {
      if (/^\d*\s*[.、]?\s*(单选题|多选题|多项选择题|判断题|填空题|简答题|论述题|主观题)/.test(line)) return false;
      if (/^[A-Ha-h]\s*[.、．)）:：]\s*\S/.test(line)) return false;
      if (options.some((option) => norm(option.text) === line)) return false;
      if (/^(答题卡|已作答|未作答|上一题|下一题|提交|交卷)$/.test(line)) return false;
      return true;
    });
    let stem = filtered.join('\n');
    stem = stem.replace(/^\s*\d{1,3}\s*\n/, '');
    stem = stem.replace(/^\s*【(单选题|多选题|多项选择题|判断题|填空题|简答题|论述题|主观题)】\s*/, '');
    return stem.trim().slice(0, 4000);
  }
  function fillInputs(root) {
    return [...root.querySelectorAll('input, textarea')].filter((el) => {
      if (!rendered(el)) return false;
      if (el.type && /^(button|submit|reset|checkbox|radio|file|hidden|search)$/i.test(el.type)) return false;
      if (el.closest('#cx-auto-panel-host')) return false;
      return true;
    });
  }
  function richTextEditors(root) {
    if (!root) return [];
    const editors = [];
    for (const frame of root.querySelectorAll('iframe')) {
      if (!rendered(frame)) continue;
      if (frame.closest('#cx-auto-panel-host')) continue;
      try {
        const body = frame.contentDocument?.body;
        if (!body) continue;
        const editable = body.isContentEditable
          || body.getAttribute('contenteditable') === 'true'
          || frame.id?.startsWith('ueditor_')
          || /ueditor|edui/i.test(String(frame.className || frame.parentElement?.className || ''));
        if (editable) editors.push({ kind: 'iframe', frame, body });
      } catch (error) {
        /* cross-origin */
      }
    }
    for (const el of root.querySelectorAll('[contenteditable="true"]')) {
      if (!rendered(el)) continue;
      if (el.closest('#cx-auto-panel-host')) continue;
      editors.push({ kind: 'editable', el });
    }
    return editors;
  }
  function richEditorText(editor) {
    if (!editor) return '';
    const node = editor.kind === 'iframe' ? editor.body : editor.el;
    return norm(node?.innerText || node?.textContent || '');
  }
  function buildQuestion(rootInfo, index) {
    const root = rootInfo.el;
    const options = collectOptions(root);
    const inputs = fillInputs(root);
    const editors = inputs.length ? [] : richTextEditors(root);
    if (!options.length && !inputs.length && !editors.length) return null;
    const type = detectType(root, options, inputs, editors);
    if (type === 'single' && options.length < 2) return null;
    const stem = stemOf(root, options);
    if (!stem || stem.length < 2) return null;
    const blanks = Math.max(inputs.length, editors.length, (stem.match(/_{2,}/g) || []).length, 1);
    const id = hash(`${type}|${stem}|${options.map((o) => `${o.key}${o.text}`).join('|')}`);
    const question = { id, index, type, stem, options, inputs, editors, blanks, root };
    question.answered = questionAnsweredNow(question);
    return question;
  }
  function questionAnsweredNow(question) {
    if (!question) return false;
    if (question.type === 'fill' || question.type === 'short') {
      const inputs = question.inputs && question.inputs.length
        ? question.inputs
        : fillInputs(question.root);
      if (inputs.length > 0) {
        return inputs.every((el) => String(el.value || '').trim());
      }
      const editors = question.editors && question.editors.length
        ? question.editors
        : richTextEditors(question.root);
      return editors.length > 0 && editors.every((ed) => Boolean(richEditorText(ed)));
    }
    return question.options.some(optionSelected);
  }
  function quizAnswerAudit() {
    const roots = questionRoots();
    const unanswered = [];
    const unknown = [];
    roots.forEach((rootInfo, index) => {
      const question = buildQuestion(rootInfo, index + 1);
      if (!question) {
        unknown.push(index + 1);
        return;
      }
      if (!questionAnsweredNow(question)) unanswered.push(index + 1);
    });
    return {
      total: roots.length,
      remaining: unanswered.length + unknown.length,
      unanswered,
      unknown,
    };
  }
  function currentQuestion(roots = questionRoots()) {
    for (const [index, info] of roots.entries()) {
      const question = buildQuestion(info, index + 1);
      if (question) return question;
    }
    return null;
  }
  /* ------------------------------------------------------------------ */
  /* 视频与弹题                                                         */
  /* ------------------------------------------------------------------ */
  function findVideo(exclude = null) {
    for (const doc of allDocs()) {
      const videos = [...doc.querySelectorAll('video')];
      for (const video of videos) {
        if (exclude && exclude.has(video)) continue;
        if (!rendered(video)) continue;
        if (!inActiveTask(video)) continue;
        if (video.readyState === 0 && !video.currentSrc && !video.src) continue;
        return video;
      }
    }
    return null;
  }
  const VIDEO_ERROR_RE = /视频(?:因格式不支持|格式不支持|无法加载|加载失败|播放失败)|格式不支持或者服务器|尝试其他线路/;
  const VIDEO_LINE_RE = /^(?:公网|线路|源)\s*[0-9一二三四五六七八九十]+/;
  // 所有线路都失败后：刷新页面重新播放，最多刷新重播 10 次；
  // 刷新后仍失败时每次等待 10 秒再刷新下一次，第 10 次仍失败则停止自动化进程。
  const VIDEO_REFRESH_MAX_RETRIES = 10;
  const VIDEO_REFRESH_INTERVAL_MS = 10000;
  const VIDEO_REFRESH_STATE_KEY = 'foc-cx-video-refresh-retry';
  // 刷新会销毁页面 JS 内存，重试状态必须放进 sessionStorage；过期时间需覆盖一轮重试。
  const VIDEO_REFRESH_STATE_TTL_MS = 60 * 60 * 1000;
  // 播放器的“视频因格式不支持/网络问题无法加载”浮层：只要它可见就说明真的失败了。
  // 只看文本会被残留的隐藏节点骗到，所以先看浮层是否可见。
  function videoErrorPanelVisible() {
    for (const root of allRoots()) {
      for (const panel of root.querySelectorAll('[class*="vjserrdisplay"], .vjs-error-display')) {
        if (rendered(panel)) return true;
      }
    }
    return false;
  }
  function hasVideoLoadError() {
    if (videoErrorPanelVisible()) return true;
    for (const root of allRoots()) {
      let text = String(root.body?.innerText || root.textContent || '');
      if (!text) continue;
      const panel = (root.getElementById ? root.getElementById(PANEL_ID) : null);
      if (panel) {
        const panelText = String(panel.innerText || '');
        if (panelText) text = text.split(panelText).join(' ');
      }
      if (VIDEO_ERROR_RE.test(text)) return true;
    }
    return false;
  }
  function videoLineCandidates() {
    const result = [];
    const seen = new Set();
    const push = (item) => {
      const label = String(item.label || '').replace(/\s+/g, ' ').trim();
      if (!label || seen.has(label)) return;
      seen.add(label);
      result.push({ ...item, label });
    };
    // 1) 加载失败浮层：li.ans-vjserrdisplay-opt > label > input[type=radio]。
    //    它是一组单选按钮，点 li 不会触发 change —— 这就是“点了切换线路没反应”的原因，
    //    必须点 input（或 label），让原生 change 事件跑到播放器。
    for (const root of allRoots()) {
      for (const item of root.querySelectorAll('.ans-vjserrdisplay-opt, [class*="vjserrdisplay-opts"] > li')) {
        const input = item.querySelector('input[type="radio"]');
        const label = textOf(item);
        if (!label || label.length > 30) continue;
        push({
          el: input || item.querySelector('label') || item,
          label,
          active: Boolean(input && input.checked),
          disabled: Boolean(input && input.disabled),
          kind: 'radio',
        });
      }
    }
    // 2) 控制条上的线路菜单（.vjs-playline-button）。菜单收起时不可见，
    //    但 li 上的 click 处理器一直有效，可以直接派发点击。
    for (const root of allRoots()) {
      const items = root.querySelectorAll(
        '.vjs-playline-button .vjs-menu-content li, .vjs-resolution-button .vjs-menu-content li, ul.video_line.video_playline > li'
      );
      for (const item of items) {
        const label = textOf(item);
        if (!label || label.length > 30 || !VIDEO_LINE_RE.test(label)) continue;
        push({
          el: item,
          label,
          active: item.classList.contains('vjs-selected') || item.classList.contains('active'),
          disabled: false,
          kind: 'menu',
        });
      }
    }
    // 3) 兜底：页面上其他可见的“公网1 / 线路2”文字。
    for (const root of allRoots()) {
      for (const el of root.querySelectorAll('a, button, li, span, div, p, label')) {
        if (el.closest(`#${PANEL_ID}`)) continue;
        if (el.closest('.vjs-resolution-button, .vjs-playline-button')) continue;
        if (!rendered(el)) continue;
        const text = textOf(el);
        if (!text || text.length > 30 || !VIDEO_LINE_RE.test(text)) continue;
        let target = el;
        if (!['A', 'BUTTON', 'LI'].includes(el.tagName)) {
          const clickable = el.closest('a, button, li, label, [role="button"], [onclick]');
          if (clickable) target = clickable;
        }
        const cls = [el.className, target.className]
          .map((value) => (typeof value === 'string' ? value : ''))
          .join(' ');
        const active = /(?:^|\s)(?:active|selected|cur|current|on)(?:\s|$)/i.test(cls)
          || el.getAttribute('aria-selected') === 'true'
          || target.getAttribute('aria-selected') === 'true';
        push({ el: target, label: text, active, disabled: false, kind: 'text' });
      }
    }
    return result;
  }
  function videoPathOf(video) {
    if (!video) return '';
    try {
      const source = video.querySelector('source');
      const raw = String(
        video.currentSrc || video.src || source?.getAttribute('src') || ''
      );
      if (!raw) return '';
      return new URL(raw, location.href).pathname;
    } catch (error) {
      return '';
    }
  }
  function videoRefreshPageKey() {
    try {
      const url = new URL(location.href);
      const chapter = url.searchParams.get('chapterId')
        || url.searchParams.get('knowledgeid')
        || '';
      return `${url.pathname}|${chapter}`;
    } catch (error) {
      return location.pathname;
    }
  }
  function readVideoRefreshRetry() {
    try {
      const raw = sessionStorage.getItem(VIDEO_REFRESH_STATE_KEY);
      if (!raw) return null;
      const state = JSON.parse(raw);
      const updated = Number(state?.updatedAt || state?.refreshedAt || 0);
      if (!state || typeof state !== 'object' || !updated
        || now() - updated > VIDEO_REFRESH_STATE_TTL_MS) {
        sessionStorage.removeItem(VIDEO_REFRESH_STATE_KEY);
        return null;
      }
      return state;
    } catch (error) {
      return null;
    }
  }
  function writeVideoRefreshRetry(state) {
    try {
      sessionStorage.setItem(VIDEO_REFRESH_STATE_KEY, JSON.stringify(state));
      return true;
    } catch (error) {
      return false;
    }
  }
  function clearVideoRefreshRetry() {
    try {
      sessionStorage.removeItem(VIDEO_REFRESH_STATE_KEY);
    } catch (error) {
      /* ignore */
    }
  }
  function videoRefreshTarget(video) {
    const tabs = taskTabState();
    const hasTabs = Boolean(tabs && tabs.items.length);
    const activeIndex = hasTabs ? tabs.activeIndex : -1;
    let ordinal = activeTaskVideos().indexOf(video);
    if (ordinal < 0) ordinal = pageVideos().indexOf(video);
    return {
      chapter: videoRefreshPageKey(),
      tabKey: hasTabs ? taskTabKey(tabs, activeIndex) : '',
      tabIndex: activeIndex,
      ordinal: ordinal >= 0 ? ordinal : 0,
      videoPath: videoPathOf(video) || videoKey(video).slice(0, 200),
      revision: Number(S.revision),
    };
  }
  function videoMatchesRefreshState(state, video) {
    if (!state || !video) return false;
    if (Number(state.revision) !== Number(S.revision)) return false;
    if (state.chapter !== videoRefreshPageKey()) return false;
    const tabs = taskTabState();
    if (state.tabKey) {
      if (!tabs || !tabs.items.length || taskTabKey(tabs, tabs.activeIndex) !== state.tabKey) {
        return false;
      }
    } else if (Number(state.tabIndex) >= 0) {
      if (!tabs || !tabs.items.length || tabs.activeIndex !== Number(state.tabIndex)) {
        return false;
      }
    } else if (tabs && tabs.items.length) {
      return false;
    }
    const videos = activeTaskVideos();
    const index = Number(state.ordinal);
    if (Number.isInteger(index) && index >= 0 && videos[index] === video) return true;
    return Boolean(state.videoPath && videoPathOf(video) === state.videoPath);
  }
  function activeVideoRefreshState(video) {
    const state = readVideoRefreshRetry();
    return videoMatchesRefreshState(state, video) ? state : null;
  }
  function clearVideoRefreshRetryFor(video, note = '') {
    const state = readVideoRefreshRetry();
    if (!state) return;
    if (Number(state.revision) !== Number(S.revision)
      || state.chapter !== videoRefreshPageKey()) return;
    const attempt = Number(state.attempt) || 0;
    clearVideoRefreshRetry();
    if (attempt > 0) {
      log(`视频已恢复播放（${note || '已完成'}），已清除刷新重试状态（此前第 ${attempt}/${VIDEO_REFRESH_MAX_RETRIES} 次刷新重播）`);
    }
  }
  // “这条线路试过没有”按 页面+任务点+视频序号 记账：同一条视频切换不同线路时
  // pathname 也可能变化，不能用当前播放地址当 key；换章节/换视频则重新开始。
  const LINE_TRIED = new Map();
  const LINE_ROUNDS = new Map();
  function lineTried(key, label) {
    const tried = LINE_TRIED.get(key);
    return Boolean(tried && tried.has(label));
  }
  function markLineTried(key, label) {
    const tried = LINE_TRIED.get(key) || new Set();
    tried.add(label);
    LINE_TRIED.set(key, tried);
    while (LINE_TRIED.size > 40) {
      LINE_TRIED.delete(LINE_TRIED.keys().next().value);
    }
  }
  function activateLine(item) {
    const el = item?.el;
    if (!el) return false;
    try { el.scrollIntoView({ block: 'center', inline: 'nearest' }); } catch (error) { /* ignore */ }
    if (el.tagName === 'INPUT') {
      try { el.click(); } catch (error) { /* ignore */ }
      if (!el.checked) {
        try {
          el.checked = true;
          el.dispatchEvent(new Event('change', { bubbles: true }));
          el.dispatchEvent(new Event('input', { bubbles: true }));
        } catch (error) { /* ignore */ }
      }
      return true;
    }
    try { el.click(); } catch (error) { /* ignore */ }
    return true;
  }
  async function switchVideoLine() {
    // 一次调用内把所有可用线路都试完：只有任意线路恢复才返回 video，
    // 全部线路（以及一次重置后的第二轮）都失败才返回 null。
    let switches = 0;
    while (!S.stopped && switches < 24) {
      const lines = videoLineCandidates();
      if (!lines.length) {
        log('检测到视频加载失败，但没有找到“公网/线路”按钮', true);
        return null;
      }
      const target = videoRefreshTarget(findVideo());
      const key = `line|${target.chapter}|${target.tabKey || target.tabIndex}|${target.ordinal}`;
      // 控制条上的线路按钮标签就是“当前正在用的线路”，比菜单里的 vjs-selected
      // 可靠（刷新后 class 会滞后，导致第一次“切换”其实切回了本线路）。
      let labelText = '';
      for (const root of allRoots()) {
        const label = root.querySelector('.vjs-resolution-button-label');
        // 出错时控制条是隐藏的（rect 为 0），但标签文字仍然准确，所以不能要求可见。
        if (label) {
          labelText = textOf(label);
          if (labelText) break;
        }
      }
      const current = lines.find((item) => labelText && item.label === labelText)
        || lines.find((item) => item.active)
        || null;
      const usable = lines.filter((item) => !item.disabled);
      let fresh = usable.filter((item) => !lineTried(key, item.label));
      if (!fresh.length && usable.length > 1) {
        // 一轮都试完仍不可用：清空记录重来一次（部分课程第一次切换会失败，
        // 重新选一次就正常）。
        const rounds = LINE_ROUNDS.get(key) || 0;
        if (rounds < 1) {
          LINE_ROUNDS.set(key, rounds + 1);
          LINE_TRIED.delete(key);
          fresh = usable.slice();
          log('线路都试过一遍仍无法播放，重置后重新尝试', true);
        }
      }
      const next = fresh.find((item) => !current || item.label !== current.label) || fresh[0];
      if (!next) {
        log('所有可用线路均已尝试，仍无法播放', true);
        return null;
      }
      markLineTried(key, next.label);
      switches += 1;
      setStatus(`视频加载失败，切换到线路：${next.label}`);
      log(`视频加载失败，切换到线路：${next.label}`, true);
      activateLine(next);
      reportEvent('click', { label: next.label, target: '视频线路' });
      let errorStreak = 0;
      let recovered = null;
      for (let index = 0; index < 15; index += 1) {
        await sleep(1000);
        if (S.stopped) return null;
        const candidate = findVideo();
        if (candidate && !candidate.error && candidate.readyState >= 2 && !videoErrorPanelVisible()) {
          recovered = candidate;
          break;
        }
        // 换了线路还是立刻报错（比如这条线也被墙/文件就是坏的），别死等 15 秒。
        if (candidate && candidate.error) {
          errorStreak += 1;
          if (errorStreak >= 5) break;
        } else {
          errorStreak = 0;
        }
      }
      if (recovered) {
        log(`线路“${next.label}”已恢复播放`, true);
        return recovered;
      }
      log(`线路“${next.label}”仍然无法播放`, true);
    }
    if (!S.stopped) log('视频线路切换次数达到上限，仍有线路无法恢复播放', true);
    return null;
  }
  const PLAYED_VIDEO_KEY = 'foc-cx-played-videos';
  function videoStorage() {
    try {
      return window.top.localStorage;
    } catch (error) {
      return null;
    }
  }
  function videoKey(video) {
    if (!video) return '';
    try {
      const source = video.querySelector('source');
      return String(
        video.currentSrc || video.src || source?.getAttribute('src') || ''
      ).slice(0, 1000);
    } catch (error) {
      return '';
    }
  }
  function playedVideoMap() {
    const store = videoStorage();
    if (!store) return {};
    try {
      const raw = store.getItem(PLAYED_VIDEO_KEY);
      const data = raw ? JSON.parse(raw) : {};
      return data && typeof data === 'object' ? data : {};
    } catch (error) {
      return {};
    }
  }
  function markVideoPlayed(video) {
    clearVideoRefreshRetryFor(video, '视频已播放完成');
    const key = videoKey(video);
    const store = videoStorage();
    if (!key || !store) return;
    try {
      const data = playedVideoMap();
      data[key] = Date.now();
      const trimmed = Object.fromEntries(
        Object.entries(data).sort((left, right) => right[1] - left[1]).slice(0, 300)
      );
      store.setItem(PLAYED_VIDEO_KEY, JSON.stringify(trimmed));
    } catch (error) {
      /* ignore */
    }
  }
  function videoAlreadyDone(video) {
    if (!video) return true;
    try {
      if (video.ended) return true;
      if (Number.isFinite(video.duration) && video.duration > 0 &&
        video.currentTime >= video.duration - 1) return true;
    } catch (error) {
      /* ignore */
    }
    // 学习通自己的任务点完成标记（位于 cards 页的 .ans-attach-ct 上，而不是播放器里）。
    // 只看这个视频所属的任务点卡片，避免同页其它已完成任务点造成误跳过。
    let explicitlyUnfinished = false;
    try {
      const card = taskCardOf(video);
      if (card && taskCardFinished(card)) return true;
      if (card && taskCardUnfinished(card)) explicitlyUnfinished = true;
    } catch (error) {
      /* ignore */
    }
    // 只看视频所在播放器自己的界面文本；父页面/任务卡片里的“已完成”属于
    // 其它任务点，不能当成这个视频已经播完（同页多视频时会误跳过）。
    try {
      const uiText = String(video.ownerDocument?.body?.innerText || '')
        .replace(/\s+/g, ' ');
      if (/已看完|看完了|视频已完成/.test(uiText)) return true;
    } catch (error) {
      /* ignore */
    }
    // 任务点明确标注“未完成”时，不以本地 localStorage 缓存误跳过（换账号或重置进度）。
    if (explicitlyUnfinished) return false;
    const key = videoKey(video);
    return Boolean(key && playedVideoMap()[key]);
  }
  function findPopup() {
    for (const doc of allDocs()) {
      const nodes = doc.querySelectorAll(
        '#popup, .popup, .popup_container, .ans-videoquiz, .videoquiz, .ans-videoquizbox, #ti-sandbox, .ti-sandbox, [class*="videoquiz"]'
      );
      for (const el of nodes) {
        if (!rendered(el)) continue;
        const text = textOf(el);
        if (text.length < 4) continue;
        if (!/(题|选择|判断|填空|提交|跳过|正确|错误)/.test(text)) continue;
        return el;
      }
    }
    return null;
  }
  function popupStem(popup, options) {
    let text = textOf(popup);
    for (const option of options) {
      text = text.split(option.text).join(' ');
    }
    return text
      .split('\n')
      .map((line) => norm(line))
      .filter((line) => line && !/^[A-Ha-h]\s*[.、．)）:：]?$/.test(line))
      .join('\n')
      .slice(0, 2000);
  }
  function popupType(popup, options) {
    const text = textOf(popup);
    if (/多选/.test(text) || popup.querySelector('input[type="checkbox"]')) return 'multiple';
    if (/判断/.test(text)) return 'judge';
    if (/填空/.test(text)) return 'fill';
    if (options.length === 2 && options.every((o) => /^(对|错|正确|错误|是|否)$/.test(o.text))) return 'judge';
    return 'single';
  }
  async function handlePopup(popup) {
    const options = collectOptions(popup);
    const submitButton = () => popup.querySelector(
      'a.ans-videoquiz-submit, #videoquiz-submitting, .ans-videoquiz-submit'
    ) || [...popup.querySelectorAll('button, a, div, span')]
      .find((el) => rendered(el) && /^(提交|确定|保存)$/.test(textOf(el))) || null;
    const continueButton = () => [...popup.querySelectorAll('a, button, div, span')]
      .find((el) => rendered(el) && /^(继续学习|继续|关闭|我知道了|知道了)$/.test(textOf(el))) || null;
    const skipButton = () => [...popup.querySelectorAll('a, button, div, span')]
      .find((el) => rendered(el) && /^(跳过|关闭|取消|下次再说)$/.test(textOf(el))) || null;

    if (options.length >= 2) {
      const type = popupType(popup, options);
      const stem = popupStem(popup, options);
      if (stem) {
        try {
          const answers = await askModel({
            id: hash(`popup|${stem}`),
            type,
            stem,
            options: options.map(({ key, text }) => ({ key, text })),
            blanks: 0,
            context: '',
          });
          await applyChoice(options, answers, type);
          await sleep(400);
          const submit = submitButton();
          if (submit) {
            await humanClick(submit, textOf(submit) || '提交弹题');
            await sleep(1200);
          }
          if (!rendered(popup)) {
            log('已完成视频弹题');
            return true;
          }
          const next = continueButton();
          if (next) {
            await humanClick(next, textOf(next));
            await sleep(900);
          }
          if (!rendered(popup)) {
            log('已完成视频弹题');
            return true;
          }
        } catch (error) {
          log(`视频弹题作答失败：${error.message || error}`, true);
        }
      }
    }
    const skip = skipButton();
    if (skip) {
      await humanClick(skip, textOf(skip) || '跳过弹题');
      await sleep(800);
      return true;
    }
    setStatus('视频弹题无法自动作答，等待人工处理');
    log('视频弹题无法自动作答，已暂停；请手动处理后再点开始', true);
    S.stopped = true;
    reportEvent('stopped', { message: '视频弹题等待人工处理' });
    return false;
  }
  const MOUSE_GUARD = {
    enabled: false,
    win: null,
    doc: null,
    video: null,
    originalPause: null,
    handler: null,
    timer: 0,
    suppressed: 0,
  };
  function installMouseGuard(video) {
    if (!CFG.keepMouseActive || !video) return;
    const win = video.ownerDocument?.defaultView;
    if (!win || !win.HTMLMediaElement) return;
    if (MOUSE_GUARD.enabled && MOUSE_GUARD.win === win) {
      MOUSE_GUARD.video = video;
      return;
    }
    removeMouseGuard();
    MOUSE_GUARD.enabled = true;
    MOUSE_GUARD.win = win;
    MOUSE_GUARD.doc = win.document;
    MOUSE_GUARD.video = video;

    // 学习通播放器在 mouseout.relatedTarget 为空时判定鼠标离开页面并 pause。
    // 捕获阶段截住该事件，避免它到达播放器。
    const block = (event) => {
      if (!MOUSE_GUARD.enabled || S.stopped) return;
      if (!event.relatedTarget) {
        event.stopImmediatePropagation();
        event.stopPropagation();
      }
    };
    MOUSE_GUARD.handler = block;
    win.addEventListener('mouseout', block, true);
    win.addEventListener('mouseleave', block, true);
    win.document.addEventListener('mouseout', block, true);
    win.document.addEventListener('mouseleave', block, true);

    const proto = win.HTMLMediaElement.prototype;
    MOUSE_GUARD.originalPause = proto.pause;
    proto.pause = function patchedPause(...args) {
      let popupVisible = false;
      try { popupVisible = Boolean(findPopup()); } catch (error) { /* ignore */ }
      const hidden = MOUSE_GUARD.doc?.visibilityState === 'hidden';
      if (MOUSE_GUARD.enabled && !S.stopped && !hidden
        && this === MOUSE_GUARD.video && !popupVisible) {
        MOUSE_GUARD.suppressed += 1;
        return undefined;
      }
      return MOUSE_GUARD.originalPause.apply(this, args);
    };

    // 有些检测要求持续有鼠标移动；定时在播放器上派发合成事件。
    MOUSE_GUARD.timer = win.setInterval(() => {
      if (!MOUSE_GUARD.enabled || S.stopped) return;
      const target = MOUSE_GUARD.video;
      if (!target) return;
      try {
        const rect = target.getBoundingClientRect();
        const options = {
          bubbles: true,
          cancelable: true,
          clientX: rect.left + rect.width / 2,
          clientY: rect.top + rect.height / 2,
          view: win,
        };
        target.dispatchEvent(new win.MouseEvent('mousemove', options));
        target.dispatchEvent(new win.MouseEvent('mouseover', options));
        win.document.dispatchEvent(new win.MouseEvent('mousemove', options));
      } catch (error) {
        /* ignore */
      }
    }, 4000);
    log('已启用鼠标离开保护');
  }
  function removeMouseGuard() {
    if (!MOUSE_GUARD.enabled) return;
    MOUSE_GUARD.enabled = false;
    try { MOUSE_GUARD.win?.clearInterval(MOUSE_GUARD.timer); } catch (error) { /* ignore */ }
    try {
      if (MOUSE_GUARD.win && MOUSE_GUARD.handler) {
        MOUSE_GUARD.win.removeEventListener('mouseout', MOUSE_GUARD.handler, true);
        MOUSE_GUARD.win.removeEventListener('mouseleave', MOUSE_GUARD.handler, true);
        MOUSE_GUARD.win.document.removeEventListener('mouseout', MOUSE_GUARD.handler, true);
        MOUSE_GUARD.win.document.removeEventListener('mouseleave', MOUSE_GUARD.handler, true);
      }
    } catch (error) { /* ignore */ }
    try {
      if (MOUSE_GUARD.win && MOUSE_GUARD.originalPause) {
        MOUSE_GUARD.win.HTMLMediaElement.prototype.pause = MOUSE_GUARD.originalPause;
      }
    } catch (error) { /* ignore */ }
    MOUSE_GUARD.win = null;
    MOUSE_GUARD.doc = null;
    MOUSE_GUARD.video = null;
    MOUSE_GUARD.originalPause = null;
    MOUSE_GUARD.handler = null;
  }
  const SPEED_GUARD = {
    video: null,
    proto: null,
    timer: 0,
    current: 1,
  };
  function speedTarget() {
    const value = Number(CFG.playbackRate);
    return Number.isFinite(value) ? Math.min(4, Math.max(0.5, value)) : 1;
  }
  function installSpeedGuard(video) {
    if (!video) return;
    const win = video.ownerDocument?.defaultView;
    const proto = win && Object.getOwnPropertyDescriptor(win.HTMLMediaElement.prototype, 'playbackRate');
    if (!proto || !proto.set) return;
    if (SPEED_GUARD.video === video && SPEED_GUARD.proto === proto) {
      SPEED_GUARD.current = speedTarget();
      try { proto.set.call(video, SPEED_GUARD.current); } catch (error) { /* ignore */ }
      return;
    }
    removeSpeedGuard();
    SPEED_GUARD.video = video;
    SPEED_GUARD.proto = proto;
    SPEED_GUARD.current = speedTarget();
    Object.defineProperty(video, 'playbackRate', {
      configurable: true,
      enumerable: true,
      get() { return SPEED_GUARD.current; },
      set(value) {
        const next = CFG.keepPlaybackRate
          ? speedTarget()
          : (Number.isFinite(Number(value)) ? Math.min(4, Math.max(0.5, Number(value))) : 1);
        SPEED_GUARD.current = next;
        try { proto.set.call(video, next); } catch (error) { /* ignore */ }
      },
    });
    try { proto.set.call(video, SPEED_GUARD.current); } catch (error) { /* ignore */ }
    SPEED_GUARD.timer = win.setInterval(() => {
      if (!SPEED_GUARD.video) return;
      const wanted = speedTarget();
      // 必须通过原型 getter 读取真实播放倍速，避免被上面重写的 getter 欺骗。
      const actual = proto.get
        ? (Number(proto.get.call(SPEED_GUARD.video)) || 1)
        : (Number(SPEED_GUARD.video.playbackRate) || 1);
      if (Math.abs(SPEED_GUARD.current - wanted) > 0.001 || Math.abs(actual - wanted) > 0.001) {
        SPEED_GUARD.current = wanted;
        try { proto.set.call(SPEED_GUARD.video, wanted); } catch (error) { /* ignore */ }
      }
    }, 2000);
    if (SPEED_GUARD.current !== 1) log(`视频倍速：${SPEED_GUARD.current}×`);
  }
  function removeSpeedGuard() {
    if (SPEED_GUARD.timer) {
      try { SPEED_GUARD.video?.ownerDocument?.defaultView?.clearInterval(SPEED_GUARD.timer); } catch (error) { /* ignore */ }
      SPEED_GUARD.timer = 0;
    }
    const video = SPEED_GUARD.video;
    const proto = SPEED_GUARD.proto;
    if (video) {
      try { delete video.playbackRate; } catch (error) { /* ignore */ }
      try { proto?.set?.call(video, 1); } catch (error) { /* ignore */ }
    }
    SPEED_GUARD.video = null;
    SPEED_GUARD.proto = null;
    SPEED_GUARD.current = 1;
  }
  function reportUnsupportedVideoCodec() {
    log('视频编码不受支持：当前浏览器缺少 H.264/AAC 解码，且未找到“公网/线路”按钮；请改用带专有编解码器的 Thorium/Chrome', true);
    reportEvent('stopped', { message: '浏览器缺少 H.264/AAC 解码' });
    return false;
  }
  async function _playVideoOnce(video) {
    const doc = video.ownerDocument;
    installMouseGuard(video);
    if (CFG.keepPlaybackRate) installSpeedGuard(video);
    try {
      video.muted = CFG.muteVideo;
      video.playbackRate = CFG.playbackRate;
      video.volume = CFG.muteVideo ? 0 : 1;
    } catch (error) { /* ignore */ }

    if (video.error) {
      if (videoLineCandidates().length) return 'switch';
      if (video.error.code === 4) return reportUnsupportedVideoCodec();
      return 'failed';
    }

    let blocked = false;
    try {
      await video.play();
    } catch (error) {
      if (video.error) {
        if (videoLineCandidates().length) return 'switch';
        if (video.error.code === 4) return reportUnsupportedVideoCodec();
        return 'failed';
      }
      blocked = true;
    }
    if (blocked) {
      const playButton = doc.querySelector(
        '.vjs-big-play-button, .vjs-play-control, .play-btn, [class*="play-button"], [class*="play_btn"]'
      );
      if (playButton) {
        clickEl(playButton);
        await sleep(900);
        try { await video.play(); blocked = false; } catch (error) { /* ignore */ }
      }
    }
    if (blocked) {
      setStatus('浏览器阻止自动播放，请手动点一次播放');
      log('浏览器阻止自动播放：请手动点一次视频播放，然后重新点“开始”', true);
      reportEvent('stopped', { message: '等待手动播放' });
      return false;
    }

    log('开始播放视频');
    let lastReport = 0;
    let stalledSince = 0;
    while (!S.stopped) {
      const popup = findPopup();
      if (popup) {
        const handled = await handlePopup(popup);
        if (!handled) return false;
        continue;
      }
      if (video.error) return videoLineCandidates().length ? 'switch' : 'failed';
      if (hasVideoLoadError() && video.readyState < 2 && videoLineCandidates().length) return 'switch';
      if (video.ended) break;
      const duration = Number(video.duration);
      if (Number.isFinite(duration) && duration > 0 && video.currentTime >= duration - 0.6) break;
      // 卡在 0 秒（readyState 上不去）时，播放器既不报错也不前进：
      // 等到 20 秒还没数据就换线路，别在这儿干耗。
      if (video.readyState < 2) {
        if (!stalledSince) stalledSince = now();
        if (now() - stalledSince > 20000) {
          if (videoLineCandidates().length) {
            log('视频长时间没有缓冲，尝试切换线路', true);
            return 'switch';
          }
          if (now() - stalledSince > 40000) {
            log('视频长时间没有缓冲，且没有可切换的线路；请检查网络', true);
            return 'failed';
          }
        }
      } else {
        stalledSince = 0;
      }
      if (video.paused) {
        try { await video.play(); } catch (error) { /* ignore */ }
      }
      if (now() - lastReport > 8000) {
        lastReport = now();
        const current = formatTime(video.currentTime);
        const total = Number.isFinite(duration) ? formatTime(duration) : '?';
        const speed = speedTarget();
        setStatus(`播放中 ${current} / ${total}${speed !== 1 ? `（${speed}×）` : ''}`);
        reportStatus();
      }
      await sleep(1000);
    }
    if (S.stopped) return false;
    setStatus('视频播放完成');
    log('视频播放完成');
    return true;
  }
  function pauseAfterVideoRetries(video, reason, attempts) {
    clearVideoRefreshRetry();
    S.errors += 1;
    S.stopped = true;
    removeMouseGuard();
    removeSpeedGuard();
    try { video?.pause?.(); } catch (error) { /* ignore */ }
    const message = attempts > 0
      ? `视频切换线路并刷新重试 ${attempts} 次仍无法播放，已暂停进程`
      : '视频无法播放，已暂停进程';
    setStatus('视频无法播放，已暂停进程');
    log(`${message}（${reason}）`, true);
    reportEvent('stopped', { message });
  }
  async function handleVideoPlaybackFailure(video, reason) {
    if (S.stopped) return false;
    const targetVideo = video || findVideo();
    if (!targetVideo) {
      pauseAfterVideoRetries(null, `${reason}；未找到视频元素`, 0);
      return false;
    }
    const stored = readVideoRefreshRetry();
    const pending = stored
      && Number(stored.revision) === Number(S.revision)
      && stored.chapter === videoRefreshPageKey()
      ? stored
      : null;
    const attempt = pending ? Number(pending.attempt) || 0 : 0;
    if (attempt >= VIDEO_REFRESH_MAX_RETRIES) {
      pauseAfterVideoRetries(targetVideo, reason, attempt);
      return false;
    }
    if (attempt > 0) {
      const seconds = VIDEO_REFRESH_INTERVAL_MS / 1000;
      setStatus(`视频仍无法播放，等待 ${seconds} 秒后刷新重试（已完成 ${attempt}/${VIDEO_REFRESH_MAX_RETRIES} 次）`);
      log(`第 ${attempt}/${VIDEO_REFRESH_MAX_RETRIES} 次刷新重播仍无法播放：${reason}；等待 ${seconds} 秒后刷新重试`, true);
      await sleep(VIDEO_REFRESH_INTERVAL_MS);
      if (S.stopped) return false;
    }
    const next = attempt + 1;
    if (next > VIDEO_REFRESH_MAX_RETRIES) {
      pauseAfterVideoRetries(targetVideo, reason, attempt);
      return false;
    }
    const saved = writeVideoRefreshRetry({
      ...videoRefreshTarget(targetVideo),
      attempt: next,
      refreshedAt: now(),
      updatedAt: now(),
    });
    if (!saved) {
      pauseAfterVideoRetries(targetVideo, `${reason}；无法保存刷新重试状态`, attempt);
      return false;
    }
    setStatus(`视频无法播放，正在刷新页面并重播（第 ${next}/${VIDEO_REFRESH_MAX_RETRIES} 次重试）`);
    log(`切换线路后仍无法播放：${reason}；刷新页面并重新播放视频（第 ${next}/${VIDEO_REFRESH_MAX_RETRIES} 次重试）`, true);
    // 等日志/状态上报后再刷新；刷新后由同一 revision 的 desired_running 自动续跑。
    await sleep(350);
    if (S.stopped) return false;
    S.stopped = true;
    try {
      location.reload();
    } catch (error) {
      pauseAfterVideoRetries(targetVideo, `刷新页面失败：${error.message || error}`, next);
    }
    return false;
  }
  async function playVideoToEnd(video) {
    const resumeState = activeVideoRefreshState(video);
    if (resumeState) {
      const attempt = Number(resumeState.attempt) || 0;
      log(`检测到视频刷新重试状态：开始第 ${attempt}/${VIDEO_REFRESH_MAX_RETRIES} 次刷新后的重新播放`, true);
      setStatus(`视频刷新重试 ${attempt}/${VIDEO_REFRESH_MAX_RETRIES}：重新播放`);
    }
    for (let attempt = 0; attempt < 64 && !S.stopped; attempt += 1) {
      const currentVideo = video || findVideo();
      if (currentVideo?.error?.code === 4 && !videoLineCandidates().length) {
        return reportUnsupportedVideoCodec();
      }
      // 只有“确实播不了”才去换线路；换成能用的线路后，残留的错误浮层
      // 不会再把它误判成失败（否则会自己把跑通的视频掐掉）。
      const stuck = hasVideoLoadError() && (!video || video.error || video.readyState < 2);
      if (stuck) {
        if (resumeState) {
          // 已经走过一轮“全线路失败”，刷新后的重试只负责重播；
          // 仍失败就按 10 秒节奏继续下一次刷新，不再重复耗时的全线路切换。
          await handleVideoPlaybackFailure(video || findVideo(), '刷新重播后仍无法播放');
          return false;
        }
        const switched = await switchVideoLine();
        if (S.stopped) return false;
        if (switched) {
          video = switched;
          continue;
        }
        await handleVideoPlaybackFailure(video || findVideo(), '切换线路后仍无法播放');
        return false;
      }
      const outcome = await _playVideoOnce(video);
      if (S.stopped) return false;
      if (outcome === 'switch') {
        if (resumeState) {
          await handleVideoPlaybackFailure(video || findVideo(), '刷新重播后播放失败');
          return false;
        }
        const switched = await switchVideoLine();
        if (S.stopped) return false;
        if (switched) {
          video = switched;
          continue;
        }
        await handleVideoPlaybackFailure(video || findVideo(), '所有线路均无法播放');
        return false;
      }
      if (outcome === 'failed') {
        await handleVideoPlaybackFailure(video || findVideo(), '视频加载或缓冲失败');
        return false;
      }
      if (outcome === true) {
        clearVideoRefreshRetryFor(video, '视频已播放完成');
        return true;
      }
      return false;
    }
    if (S.stopped) return false;
    await handleVideoPlaybackFailure(video || findVideo(), '线路切换次数超过上限');
    return false;
  }
  function formatTime(seconds) {
    const value = Math.max(0, Math.round(Number(seconds) || 0));
    const minutes = Math.floor(value / 60);
    return `${minutes}:${String(value % 60).padStart(2, '0')}`;
  }
  /* ------------------------------------------------------------------ */
  /* 向模型要答案并写入页面                                             */
  /* ------------------------------------------------------------------ */
  function loadImage(url) {
    return new Promise((resolve, reject) => {
      const image = new Image();
      image.onload = () => resolve(image);
      image.onerror = () => reject(new Error('截图解码失败'));
      image.src = url;
    });
  }
  // 题目常在 iframe 里，getBoundingClientRect 是 iframe 内坐标；截图是顶层视口，
  // 需要把每一层 iframe 的位置累加进来。
  function frameOffset(win) {
    let x = 0;
    let y = 0;
    let current = win;
    while (current && current !== window.top) {
      let frame = null;
      try { frame = current.frameElement; } catch (error) { frame = null; }
      if (!frame) break;
      const rect = frame.getBoundingClientRect();
      x += rect.left + (frame.clientLeft || 0);
      y += rect.top + (frame.clientTop || 0);
      let parent = null;
      try { parent = current.parent; } catch (error) { parent = null; }
      if (!parent) break;
      current = parent;
    }
    return { x, y };
  }
  // 学习通用 font-cxsecret 把真字映射成生僻替换字，DOM 文本对模型没有意义。
  // 浏览器截图是字体渲染后的真实文字，所以截取题目区域交给本地 OCR。
  async function captureElement(el) {
    if (!el || !el.getBoundingClientRect) return null;
    const panel = document.getElementById(PANEL_ID);
    const previous = panel ? panel.style.display : '';
    const hiders = [];
    try {
      const initialRect = el.getBoundingClientRect();
      const scrollBlock = initialRect.height > window.innerHeight * 0.85 ? 'start' : 'center';
      try { el.scrollIntoView({ block: scrollBlock, inline: 'nearest' }); } catch (error) { /* ignore */ }
      await sleep(450);
      if (panel) panel.style.display = 'none';
      // 弹窗/遮罩可能位于顶层页面或作业 iframe 内部，截图前在两个文档同时临时隐藏。
      const targetDocs = [document];
      if (el.ownerDocument && el.ownerDocument !== document) targetDocs.push(el.ownerDocument);
      for (const targetDoc of targetDocs) {
        try {
          const styleEl = targetDoc.createElement('style');
          styleEl.id = 'freeocs-ocr-hide';
          styleEl.textContent = '.maskDiv,.popDiv,.layui-layer,.layui-layer-shade{visibility:hidden !important}';
          targetDoc.documentElement.appendChild(styleEl);
          hiders.push(styleEl);
        } catch (error) {
          /* ignore */
        }
      }
      await sleep(180);
      const shot = await moduleRequest('screenshot', {});
      const dataUrl = shot && shot.data_url;
      if (!dataUrl) return null;
      const rect = el.getBoundingClientRect();
      if (rect.width < 20 || rect.height < 12) return null;
      const offset = frameOffset(el.ownerDocument?.defaultView || window);
      const image = await loadImage(dataUrl);
      const ratio = image.width / Math.max(1, window.innerWidth);
      const pad = Math.max(2, Math.round(6 * ratio));
      const sx = Math.max(0, Math.round((offset.x + rect.left) * ratio) - pad);
      const sy = Math.max(0, Math.round((offset.y + rect.top) * ratio) - pad);
      const sw = Math.min(image.width - sx, Math.round(rect.width * ratio) + pad * 2);
      const sh = Math.min(image.height - sy, Math.round(rect.height * ratio) + pad * 2);
      if (sw < 20 || sh < 12) return null;
      const scale = 2;
      const canvas = document.createElement('canvas');
      canvas.width = Math.round(sw * scale);
      canvas.height = Math.round(sh * scale);
      const ctx = canvas.getContext('2d');
      if (!ctx) return null;
      ctx.imageSmoothingEnabled = true;
      ctx.imageSmoothingQuality = 'high';
      ctx.drawImage(image, sx, sy, sw, sh, 0, 0, canvas.width, canvas.height);
      return canvas.toDataURL('image/png');
    } finally {
      for (const node of hiders) {
        try { node.remove(); } catch (error) { /* ignore */ }
      }
      if (panel) panel.style.display = previous;
    }
  }
  async function ocrQuestionPayload(question, context) {
    const image = await captureElement(question.root);
    if (!image) return null;
    const letters = question.options.map((option) => option.key).filter(Boolean);
    const result = await moduleRequest('read-question', {
      image,
      type: question.type,
      blanks: question.blanks,
      letters,
      index: question.index,
      url: location.href,
    });
    if (!result || !result.stem) return null;
    const options = Array.isArray(result.options) ? result.options : [];
    if (!options.length && question.type !== 'fill' && question.type !== 'short') return null;
    const type = ['single', 'multiple', 'judge', 'fill', 'short'].includes(result.type)
      ? result.type
      : question.type;
    return {
      id: question.id,
      type,
      stem: String(result.stem).slice(0, 4000),
      options: options.slice(0, 12).map((option, index) => ({
        key: String(option.key || letters[index] || ''),
        text: String(option.text || '').slice(0, 1000),
      })),
      blanks: Number(result.blanks) || question.blanks,
      context,
    };
  }
  async function askModelBatch(batch) {
    const result = await moduleRequest('answer-batch', {
      agent_id: S.agentId,
      url: location.href,
      questions: batch.map((item) => ({
        index: item.index,
        type: item.ask.type,
        stem: item.ask.stem,
        options: (item.ask.options || []).map(({ key, text }) => ({ key, text })),
        blanks: item.ask.blanks || 0,
        context: item.ask.context || '',
      })),
    });
    const raw = result && result.answers;
    if (!raw || typeof raw !== 'object') throw new Error('模型没有返回批量答案');
    const answers = {};
    for (const [key, value] of Object.entries(raw)) {
      if (Array.isArray(value) && value.length) {
        answers[String(key)] = value.map((entry) => String(entry));
      }
    }
    if (!Object.keys(answers).length) throw new Error('模型没有返回批量答案');
    S.lastQuestion = batch.map((item) => `#${item.index}`).join(' ');
    S.lastAnswer = Object.entries(answers)
      .map(([key, value]) => `${key}: ${value.join('')}`)
      .join(' | ')
      .slice(0, 300);
    log(`批量答案：${S.lastAnswer}`);
    return answers;
  }
  async function askModel(question) {
    const context = question.context || '';
    setStatus(`请求模型：${question.type}`);
    const result = await moduleRequest('answer', {
      agent_id: S.agentId,
      url: location.href,
      question: {
        id: question.id,
        type: question.type,
        stem: question.stem,
        options: question.options.map(({ key, text }) => ({ key, text })),
        blanks: question.blanks,
        context,
      },
    });
    const answers = Array.isArray(result?.answers) ? result.answers.map((item) => String(item)) : [];
    if (!answers.length) throw new Error('模型没有返回答案');
    S.lastQuestion = question.stem.slice(0, 200);
    S.lastAnswer = answers.join(' | ');
    log(`答案：${S.lastAnswer}`);
    return answers;
  }
  function isFatalModelError(error) {
    const text = String(error?.message || error || '');
    return /HTTP\s*(?:401|403|404)\b|API\s*Key\s*(?:不可用|未填写)|已暂停答题|Authentication Fails|invalid[^.\n]*api key|api key[^.\n]*invalid|未配置(?:大模型|模型|API)|缺少能力 llm\.chat/i.test(text);
  }
  function forceSelectOption(option, type) {
    try {
      const el = option.el;
      const doc = el.ownerDocument || document;
      const qid = el.getAttribute('qid') || '';
      const span = el.querySelector('.num_option, .num_option_dx');
      const hidden = qid ? doc.getElementById(`answer${qid}`) : null;
      const value = span?.getAttribute('data') || option.key;
      if (span) span.classList.add(type === 'multiple' ? 'check_answer_dx' : 'check_answer');
      el.setAttribute('aria-checked', 'true');
      el.setAttribute('aria-pressed', 'true');
      if (hidden) {
        if (type === 'multiple') {
          const scope = el.closest('.questionLi, .TiMu, .question-item, .exam-question') || doc;
          const selector = qid
            ? `.choice${qid}.check_answer, .choice${qid}.check_answer_dx, .num_option.check_answer, .num_option_dx.check_answer_dx`
            : '.num_option.check_answer, .num_option_dx.check_answer_dx';
          const selected = [...scope.querySelectorAll(selector)]
            .map((node) => node.getAttribute('data') || '')
            .filter(Boolean)
            .join('');
          hidden.value = selected || value;
        } else {
          hidden.value = value;
        }
      }
      log(`兜底写入 qid=${qid} span=${span ? 1 : 0} hidden=${hidden ? 1 : 0} html=${el.outerHTML.slice(0, 180)}`, true);
      return Boolean(span || hidden);
    } catch (error) {
      log(`兜底写入异常：${error.message || error}`, true);
      return false;
    }
  }
  async function applyChoice(options, answers, type) {
    const keys = [...new Set(
      answers.flatMap((value) => {
        const text = String(value || '').trim();
        const letter = text.match(/^([A-Ha-h])(?![A-Za-z])/);
        if (letter) return [letter[1].toUpperCase()];
        const hit = options.find((option) => norm(option.text) === norm(text) || norm(option.text).includes(norm(text)));
        return hit ? [hit.key] : [];
      })
    )].filter((key) => options.some((option) => option.key === key));
    if (!keys.length) throw new Error(`答案无法匹配选项：${answers.join(',')}`);
    if ((type === 'single' || type === 'judge') && keys.length > 1) {
      log(`单选/判断题返回了多个选项，已按 ${keys[0]} 处理`, true);
      keys.splice(1);
    }
    for (const option of options) {
      if (!keys.includes(option.key)) continue;
      if (optionSelected(option)) continue;
      await humanClick(option.clickable, `选项 ${option.key}`);
      await sleep(150);
      if (!optionSelected(option)) {
        await humanClick(option.el, `选项 ${option.key}`);
        await sleep(150);
      }
      if (!optionSelected(option)) {
        const inner = option.el.querySelector('.num_option, .num_option_dx, a');
        if (inner && inner !== option.clickable) {
          await humanClick(inner, `选项 ${option.key}`);
          await sleep(150);
        }
      }
      if (!optionSelected(option)) {
        const forced = forceSelectOption(option, type);
        if (!forced) throw new Error(`选项 ${option.key} 点击后仍未选中`);
        log(`选项 ${option.key} 点击未生效，已直接写入答案字段`, true);
      }
    }
  }
  async function applyFill(question, answers) {
    let inputs = question.inputs || [];
    if (!inputs.length) inputs = fillInputs(question.root);
    const values = answers.slice();
    if (!inputs.length) {
      const editors = question.editors && question.editors.length
        ? question.editors
        : richTextEditors(question.root);
      if (!editors.length) throw new Error('未找到填空输入框');
      if (editors.length === 1 && values.length > 1) {
        values.splice(0, values.length, values.join('\n'));
      }
      for (let index = 0; index < editors.length; index++) {
        const editor = editors[index];
        const value = String(values[index] ?? '');
        if (editor.kind === 'iframe') {
          const { frame, body } = editor;
          const html = value.split('\n').map((line) => `<p>${escapeHtml(line)}</p>`).join('');
          let synced = false;
          try {
            const ueInstants = frame.ownerDocument?.defaultView?.UE?.instants || {};
            for (const ue of Object.values(ueInstants)) {
              if (ue && (ue.iframe === frame || ue.body === body)) {
                ue.setContent(html);
                synced = true;
                break;
              }
            }
          } catch (error) {
            /* 编辑器实例不可用 */
          }
          if (!synced) {
            body.innerHTML = html;
            body.dispatchEvent(new InputEvent('input', {
              bubbles: true,
              inputType: 'insertText',
              data: value,
            }));
          }
        } else {
          editor.el.focus();
          editor.el.innerText = value;
          editor.el.dispatchEvent(new InputEvent('input', {
            bubbles: true,
            inputType: 'insertText',
            data: value,
          }));
        }
        await sleep(80);
      }
      return;
    }
    if (inputs.length === 1 && values.length > 1) values.splice(0, values.length, values.join('；'));
    for (let index = 0; index < inputs.length; index++) {
      const el = inputs[index];
      const value = values[index] ?? '';
      el.focus();
      const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
      if (setter) setter.call(el, value); else el.value = value;
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
      el.dispatchEvent(new Event('blur', { bubbles: true }));
      await sleep(80);
      if (!String(el.value || '').trim() && value) {
        // 受控组件可能回滚一次
        if (setter) setter.call(el, value); else el.value = value;
        el.dispatchEvent(new Event('input', { bubbles: true }));
        await sleep(80);
      }
    }
  }
  function pageContext(question) {
    const doc = question.root.ownerDocument || document;
    for (const selector of ['.readTxt', '.read_txt', '.passage', '.article', '.material', '.questionContext', '.reading']) {
      const el = doc.querySelector(selector);
      if (!el || !rendered(el)) continue;
      const text = textOf(el);
      if (text.length > 20) return text.slice(0, 4000);
    }
    const body = doc.body ? textOf(doc.body) : '';
    if (body.length <= question.stem.length + 200) return '';
    return body.slice(0, 3000);
  }
  async function solveQuiz() {
    if (isReviewPage()) {
      log('当前是已提交的作业/答案查看页，跳过作答');
      setStatus('答案查看页，跳过');
      return 'review';
    }
    const roots = questionRoots();
    if (!roots.length) {
      log('当前页没有识别到题目', true);
      return 'empty';
    }
    // 1) 先数题：逐题截图 + OCR，把题目文本准备好（这一步不请求模型）。
    const queue = [];
    for (let index = 0; index < roots.length && index < CFG.maxQuestions; index++) {
      if (S.stopped) return 'stopped';
      const question = buildQuestion(roots[index], index + 1);
      if (!question) continue;
      if (question.answered) {
        log(`第 ${index + 1} 题已有答案，跳过`);
        continue;
      }
      if (question.type === 'short' && !CFG.allowShortAnswer) {
        log('主观题已禁用，停在当前题等待人工处理', true);
        setStatus('主观题已禁用，等待人工处理');
        reportEvent('stopped', { message: '主观题已禁用' });
        return 'stopped';
      }
      setStatus(`识别第 ${index + 1} 题（${question.type}）`);
      const context = pageContext(question);
      let ask = { ...question, context };
      if (CFG.ocrQuestions) {
        try {
          const fromOcr = await ocrQuestionPayload(question, context);
          if (fromOcr) {
            ask = fromOcr;
            log(`第 ${index + 1} 题截图 OCR：${fromOcr.type} / ${fromOcr.options.length} 个选项 / ${fromOcr.stem.slice(0, 60)}`);
            if (CFG.questionLog) {
              log(`第 ${index + 1} 题已写入题目日志（可在 package-data/chaoxing/question-log 查看）`);
            }
          } else {
            log(`第 ${index + 1} 题截图 OCR 没有识别出完整题目，回退 DOM 文本`);
          }
        } catch (error) {
          log(`第 ${index + 1} 题截图 OCR 失败，回退 DOM 文本：${error.message || error}`, true);
        }
      }
      queue.push({ index: index + 1, question, ask });
    }
    const batchSize = Math.max(1, Math.min(12, Number(CFG.maxQuestionsPerBatch) || 6));
    log(`共识别 ${queue.length} 道题；按每批 ${batchSize} 题提交模型`);
    setStatus(`识别完成：${queue.length} 题`);
    let processed = 0;
    let fatalError = '';
    const failedQuestions = new Set();
    // 2) 分批交给模型（每批不超过 batchSize），再逐题回填。
    for (let start = 0; start < queue.length && !fatalError; start += batchSize) {
      if (S.stopped) return 'stopped';
      const batch = queue.slice(start, start + batchSize);
      setStatus(`请求模型：第 ${start + 1}-${start + batch.length} 题`);
      log(`本批 ${batch.length} 题：第 ${start + 1}-${start + batch.length} 题`);
      let answersByIndex = {};
      try {
        answersByIndex = await askModelBatch(batch);
      } catch (error) {
        S.errors++;
        const message = String(error?.message || error || '');
        if (isFatalModelError(message)) {
          fatalError = message;
          log(`模型认证/配置失败，已停止答题：${message}`, true);
          break;
        }
        log(`批量请求失败，改为逐题：${message}`, true);
      }
      for (const item of batch) {
        if (S.stopped) return 'stopped';
        let answers = answersByIndex[String(item.index)];
        if (!answers || !answers.length) {
          try {
            answers = await askModel(item.ask);
          } catch (error) {
            S.errors++;
            const message = String(error?.message || error || '');
            failedQuestions.add(item.index);
            log(`第 ${item.index} 题失败：${message}`, true);
            if (isFatalModelError(message)) {
              fatalError = message;
              break;
            }
            continue;
          }
        }
        try {
          if (!Array.isArray(answers) || !answers.length) throw new Error('模型没有返回有效答案');
          const effectiveType = item.ask.type || item.question.type;
          const isFillLike = effectiveType === 'fill' || effectiveType === 'short';
          if (isFillLike && !item.question.options.length) {
            await applyFill(item.question, answers);
          } else if (item.question.options.length) {
            await applyChoice(item.question.options, answers, effectiveType);
          } else {
            await applyFill(item.question, answers);
          }
          if (!questionAnsweredNow(item.question)) throw new Error('回填后仍未检测到有效答案');
          failedQuestions.delete(item.index);
          S.answered++;
          processed++;
          log(`第 ${item.index} 题已填写：${answers.join(' ')}`);
        } catch (error) {
          S.errors++;
          failedQuestions.add(item.index);
          log(`第 ${item.index} 题回填失败：${error.message || error}`, true);
        }
        await sleep(250);
      }
    }
    if (S.stopped) return 'stopped';
    if (fatalError) {
      log(`答题未完成：模型调用失败，已暂停答题并阻止自动提交（${fatalError}）`, true);
      if (/HTTP\s*404\b|API\s*Key|已暂停答题/i.test(fatalError)) {
        setStatus(fatalError.slice(0, 120));
      } else {
        setStatus('模型认证失败，未提交');
      }
      return 'incomplete';
    }
    const audit = quizAnswerAudit();
    if (audit.remaining > 0 || failedQuestions.size > 0) {
      const parts = [];
      if (audit.unanswered.length) parts.push(`${audit.unanswered.length} 题未填写`);
      if (audit.unknown.length) parts.push(`${audit.unknown.length} 题无法识别`);
      if (failedQuestions.size) parts.push(`${failedQuestions.size} 题生成/回填失败`);
      log(`答题未完成：${parts.join('，') || `仍有 ${audit.remaining} 题无答案`}，已阻止自动提交`, true);
      setStatus('答题未完成，已阻止提交');
      return 'incomplete';
    }
    if (!processed) log('本页所有题目已有答案，无需重复填写');
    if (CFG.autoSubmit) {
      const submitted = await submitQuiz();
      if (submitted) {
        S.completedSets++;
        log('答题完成并已提交');
        return 'submitted';
      }
      log('自动提交未完成，停在当前页', true);
      return 'submit-failed';
    }
    setStatus('答题完成，已停在提交前');
    log('答题完成；自动提交关闭，等待人工核对和提交');
    return 'waiting';
  }
  function findSubmitButton() {
    // 优先使用作业页真实的提交控件，避免点到顶层的弹窗模板或 <span> 文本。
    for (const doc of allDocs()) {
      const preferred = doc.querySelectorAll(
        'a.btnSubmit, .btnSubmit, a.workBtnIndex, input[type="submit"], button[type="submit"]'
      );
      for (const el of preferred) {
        if (!rendered(el)) continue;
        if (el.closest('#cx-auto-panel-host')) continue;
        // 同一行的“暂时保存”也有 workBtnIndex，必须按文字排除。
        if (!/^(提交作业|提交试卷|提交答案|交卷|提交)/.test(textOf(el))) continue;
        return el;
      }
    }
    for (const doc of allDocs()) {
      const nodes = doc.querySelectorAll('button, a, [role="button"], input[type="button"], input[type="submit"], div, span');
      for (const el of nodes) {
        if (!rendered(el)) continue;
        const text = textOf(el);
        if (!text || text.length > 24) continue;
        if (!/^(提交作业|提交试卷|提交答案|交卷|提交)\s*(\(\d+\))?$/.test(text)) continue;
        if (el.closest('.questionLi')) continue;
        if (el.closest('#cx-auto-panel-host')) continue;
        return el;
      }
    }
    return null;
  }
  async function submitQuiz() {
    const audit = quizAnswerAudit();
    if (!audit.total || audit.remaining > 0) {
      log(`提交前检查未通过：${audit.remaining} 题未填写或无法识别，已取消提交`, true);
      setStatus('答题未完成，已阻止提交');
      return false;
    }
    const button = findSubmitButton();
    if (!button) {
      log('未找到全局提交按钮，停在当前页', true);
      return false;
    }
    await humanClick(button, textOf(button));
    log(`提交按钮：${button.tagName}.${String(button.className || '').slice(0, 40)}`);
    await sleep(900);
    // 学习通会先请求 /work/validate，再在顶层页面弹 workPop 确认框，慢的时候要 5-10 秒。
    for (let i = 0; i < 30; i++) {
      // 学习通的确认框是 .popDiv.Marking：提示 / 确认提交？ / 提交 / 取消。
      // 必须在弹窗内部找“提交”，不能再用全局文字匹配，否则会重复点主提交按钮。
      const confirm = findSubmitConfirm();
      if (confirm) {
        await humanClick(confirm.el, confirm.label || '提交');
        break;
      }
      const legacy = findButton(/^(确定|确认|确认提交|继续提交)$/);
      if (legacy) {
        await humanClick(legacy, textOf(legacy));
        break;
      }
      await sleep(500);
    }
    const done = await waitFor(() => submissionConfirmed(), 25000, 500);
    if (done) {
      log('提交成功');
      return true;
    }
    log('未能确认提交结果，请人工检查', true);
    return false;
  }
  function findSubmitConfirm() {
    for (const doc of allDocs()) {
      const boxes = doc.querySelectorAll(
        '.popDiv, .maskDiv, .layui-layer, [class*="dialog"], [class*="popup"], [class*="pop-box"]'
      );
      for (const box of boxes) {
        if (!rendered(box)) continue;
        const text = textOf(box);
        if (!/确认提交|确认交卷|确认发布|是否提交/.test(text)) continue;
        const buttons = [...box.querySelectorAll('a, button, div, span, input[type="button"]')]
          .filter((el) => rendered(el) && /^(提交|确定|确认)$/.test(textOf(el)));
        if (!buttons.length) continue;
        const target = buttons[buttons.length - 1];
        return { el: target, label: textOf(target) || '提交' };
      }
    }
    return null;
  }
  // 提交成功后学习通会把作业 iframe 换成“查看已批阅/已完成”页，结果只在子页面里，
  // 所以必须遍历所有 frame，不能只看顶层 document.body。
  function submissionConfirmed() {
    for (const doc of allDocs()) {
      let href = '';
      try { href = doc.location.href; } catch (error) { continue; }
      const text = doc.body ? textOf(doc.body) : '';
      if (/selectWorkQuestionYiPiYue|selectWorkQuestion/i.test(href) && /已完成|本次成绩|待批阅|重新作答/.test(text)) {
        return true;
      }
      if (/提交成功|本次成绩|待批阅|作业已完成|测验已完成/.test(text)) return true;
      if (/第\s*\d+\s*次作答/.test(text) && /成绩/.test(text)) return true;
    }
    return !findSubmitButton() && /已完成|成绩/.test(textOf(document.body));
  }
  /* ------------------------------------------------------------------ */
  /* 课程目录                                                           */
  /* ------------------------------------------------------------------ */
  function chapterRows() {
    const rows = [];
    const seen = new Set();
    const add = (row) => {
      if (!row || !row.el || seen.has(row.container)) return;
      seen.add(row.container);
      rows.push(row);
    };

    // 新版学习通课程页：章节列表在 iframe（studentcourse）中。
    for (const doc of allDocs()) {
      for (const el of doc.querySelectorAll('.chapter_item[id^="cur"], .chapter_item[onclick*="toOld"]')) {
        if (!rendered(el)) continue;
        const numberEl = el.querySelector('.catalog_sbar');
        const nameEl = el.querySelector('.catalog_name');
        const number = numberEl ? norm(textOf(numberEl)).replace(/[^\d.]/g, '') : '';
        let title = norm(el.getAttribute('title') || (nameEl ? textOf(nameEl) : ''));
        if (number && title.startsWith(number)) title = norm(title.slice(number.length));
        if (!title) continue;
        const countInput = el.querySelector('.knowledgeJobCount');
        let count = countInput ? Number(countInput.value) : null;
        if (!Number.isFinite(count)) {
          const points = el.querySelector('.catalog_points_yi');
          count = points ? Number(norm(textOf(points))) : null;
          if (!Number.isFinite(count)) count = null;
        }
        add({
          el,
          container: el,
          number,
          title,
          count,
          done: chapterDone({ container: el }),
        });
      }
    }

    // 旧版/兜底：a 行文本形如 "1.2 标题 1"
    for (const doc of allDocs()) {
      for (const el of doc.querySelectorAll('a, [role="link"]')) {
        if (!rendered(el)) continue;
        const text = textOf(el);
        const match = text.match(/^(\d+(?:\.\d+)+)\s+(.{2,80})$/);
        if (!match) continue;
        if (el.querySelectorAll('a').length > 0) continue;
        const container = el.closest('li, .chapter_item, [class*="chapter_item"], [class*="chapter-list"] > *') || el;
        let title = norm(match[2]);
        let count = null;
        const badge = [...el.children].find((child) => /^\d{1,3}$/.test(textOf(child)));
        if (badge) {
          count = Number(textOf(badge));
          const badgeText = textOf(badge);
          if (title.endsWith(badgeText)) title = norm(title.slice(0, -badgeText.length));
        } else {
          const trailing = title.match(/^(.*\S)\s+(\d{1,3})$/);
          if (trailing) {
            title = norm(trailing[1]);
            count = Number(trailing[2]);
          }
        }
        add({
          el,
          container,
          number: match[1],
          title,
          count,
          done: chapterDone({ container }),
        });
      }
    }
    return rows;
  }
  function chapterDone(row) {
    if (row.done) return true;
    const container = row.container;
    if (!container) return false;
    const marker = container.querySelector(
      '[class*="duihao"], [class*="wancheng"], [class*="yiwanc"], [class*="complete"], [class*="finish"], [class*="done"], .icon-duihao, .icon_yiwanc'
    );
    if (marker) return true;
    const state = container.querySelector('.catalog_state');
    if (state && (/已完成|已学完/.test(textOf(state)) || /yiwanc/i.test(String(state.className || '')))) {
      return true;
    }
    const use = container.querySelector('svg use');
    if (use) {
      const href = use.getAttribute('href') || use.getAttribute('xlink:href') || '';
      if (/check|dui|wan|complete/i.test(href)) return true;
    }
    const image = container.querySelector('img');
    if (image && /dui|check|wan|complete|finish/i.test(image.getAttribute('src') || '')) return true;
    const html = String(container.innerHTML || '').slice(0, 3000);
    if (/(duihao|wancheng|yiwanc|icon-dui|icon-wan|icon-check|complete|finish)/i.test(html)) return true;
    return /已完成|已学完/.test(textOf(container));
  }
  async function runCourse() {
    let rows = chapterRows();
    // 课程页的章节列表在 iframe 中异步加载；刚打开时可能还是空文档。
    for (let attempt = 0; !rows.length && attempt < 12 && !S.stopped; attempt++) {
      if (attempt === 0) log('等待章节列表加载…');
      await sleep(800);
      rows = chapterRows();
    }
    if (!rows.length) {
      for (const doc of allDocs()) {
        try {
          const href = String(doc.location?.href || '');
          const count = doc.querySelectorAll('.chapter_item').length;
          const text = String(doc.body?.innerText || '').replace(/\s+/g, ' ').slice(0, 120);
          log(`诊断 frame=${href.slice(0, 140)} chapter=${count} text=${text}`, true);
        } catch (error) {
          log(`诊断 frame 读取失败：${error.message || error}`, true);
        }
      }
      log('未识别到章节列表，请确认已进入课程“章节”页', true);
      if (/mooc2-ans\.chaoxing\.com/i.test(location.host) && /\/mycourse\/stu/i.test(location.href)) {
        log('课程首页的章节列表 iframe 设置了不同的 document.domain，顶层页面无法读取；请直接打开任意章节学习页后点“开始”', true);
      }
      reportEvent('stopped', { message: '未识别到章节列表' });
      return false;
    }
    let pending = rows.filter((row) => !chapterDone(row));
    if (!pending.length) {
      // 折叠的章节不会渲染，展开后再扫一次
      let expand = null;
      for (const doc of allDocs()) {
        expand = [...doc.querySelectorAll('a, span, div')]
          .find((el) => rendered(el) && /^展开全部章节$/.test(textOf(el)));
        if (expand) break;
      }
      if (expand) {
        await humanClick(expand, '展开全部章节');
        await sleep(1200);
        rows = chapterRows();
        pending = rows.filter((row) => !chapterDone(row));
      }
    }
    log(`课程目录：共 ${rows.length} 节，未完成 ${pending.length} 节`);
    if (!pending.length) {
      setStatus('所有章节都已完成');
      log('所有章节都显示已完成');
      reportEvent('finished', { message: '所有章节已完成' });
      return false;
    }
    const next = pending[0];
    setStatus(`打开章节：${next.number} ${next.title}`);
    log(`打开下一节：${next.number} ${next.title}`);
    await humanClick(next.el, `章节 ${next.number}`);
    await sleep(2500);
    return true;
  }
  /* ------------------------------------------------------------------ */
  /* 章节学习页                                                         */
  /* ------------------------------------------------------------------ */
  const VIEWED_DOC_KEY = 'foc-cx-viewed-docs';
  function docStorageMap() {
    try {
      const raw = window.top.localStorage.getItem(VIEWED_DOC_KEY);
      const data = raw ? JSON.parse(raw) : {};
      return data && typeof data === 'object' ? data : {};
    } catch (error) {
      return {};
    }
  }
  function markDocViewed(key) {
    if (!key) return;
    try {
      const data = docStorageMap();
      data[key] = Date.now();
      const trimmed = Object.fromEntries(
        Object.entries(data).sort((left, right) => right[1] - left[1]).slice(0, 300)
      );
      window.top.localStorage.setItem(VIEWED_DOC_KEY, JSON.stringify(trimmed));
    } catch (error) {
      /* ignore */
    }
  }
  function docTaskKey(doc) {
    // 优先取当前文档自身所属 iframe 的地址（带 objectid），避免同页多个文档任务点共用同一个 key。
    try {
      const ownFrame = doc?.defaultView?.frameElement;
      const ownSrc = ownFrame ? String(ownFrame.getAttribute('src') || ownFrame.src || '') : '';
      if (ownSrc) {
        try {
          const url = new URL(ownSrc, location.href);
          return `${url.pathname}${url.search}`.slice(0, 900);
        } catch (error) {
          return ownSrc.slice(0, 900);
        }
      }
    } catch (error) {
      /* ignore */
    }
    try {
      const ownHref = String(doc?.location?.href || '');
      if (ownHref && ownHref !== 'about:blank') {
        const url = new URL(ownHref, location.href);
        return `${url.pathname}${url.search}`.slice(0, 900);
      }
    } catch (error) {
      /* ignore */
    }
    for (const frame of allDocs()) {
      let el = null;
      try {
        el = frame.querySelector(
          'iframe.insertdoc-online-pdf, iframe[class*="insertdoc-online"], iframe[class*="ans-attach-online"]'
        );
      } catch (error) {
        el = null;
      }
      if (!el) continue;
      const src = String(el.getAttribute('src') || el.src || '');
      if (!src) continue;
      try {
        const url = new URL(src, location.href);
        return `${url.pathname}${url.search}`.slice(0, 900);
      } catch (error) {
        return src.slice(0, 900);
      }
    }
    try {
      return `${location.pathname}|${doc.querySelectorAll('span.pageNum').length}`.slice(0, 900);
    } catch (error) {
      return '';
    }
  }
  function findDocTask() {
    if (!CFG.autoViewDocument) return null;
    for (const doc of allDocs()) {
      try {
        const pages = doc.querySelectorAll('span.pageNum');
        if (pages.length < 2) continue;
        const scroller = doc.scrollingElement || doc.documentElement;
        if (!scroller || scroller.scrollHeight <= (scroller.clientHeight || 0) + 100) continue;
        const card = taskCardOf(doc);
        const tabs = taskTabState();
        if (tabs && tabs.items.length) {
          // 有任务点标签时只看当前激活任务点的文档，避免读到其它任务点残留的 iframe。
          const activeCards = activeChapterCards(tabs);
          if (!card || !activeCards.includes(card)) continue;
        }
        return {
          doc,
          pages: pages.length,
          scroller,
          key: docTaskKey(doc),
          done: Boolean(card && taskCardFinished(card)) || /已看完|已学完|已完成/.test(textOf(doc.body)),
        };
      } catch (error) {
        /* ignore */
      }
    }
    return null;
  }
  /* ------------------------------------------------------------------ */
  /* 任务点完成状态与章节内任务点切换（mooc2 章节学习页）               */
  /* ------------------------------------------------------------------ */
  // 找到元素/文档所属的任务点卡片（knowledge/cards 里的 .ans-attach-ct）。
  // 视频/文档在卡片内部的 iframe 中，需要沿 frameElement 向上爬。
  function taskCardOf(node) {
    if (!node) return null;
    let doc = null;
    try {
      doc = node.nodeType === 9 ? node : node.ownerDocument;
    } catch (error) {
      return null;
    }
    let hops = 0;
    while (doc && hops < 8) {
      hops += 1;
      if (node && node.nodeType !== 9) {
        try {
          const direct = node.closest ? node.closest('.ans-attach-ct') : null;
          if (direct) return direct;
        } catch (error) {
          /* ignore */
        }
      }
      let frame = null;
      try {
        frame = doc.defaultView?.frameElement || null;
      } catch (error) {
        frame = null;
      }
      if (!frame) break;
      try {
        const card = frame.closest ? frame.closest('.ans-attach-ct') : null;
        if (card) return card;
      } catch (error) {
        /* ignore */
      }
      node = frame;
      try {
        doc = frame.ownerDocument;
      } catch (error) {
        break;
      }
    }
    return null;
  }
  function taskCardUnfinished(card) {
    if (!card || !card.classList) return false;
    if (card.classList.contains('ans-job-finished')) return false;
    const icon = card.querySelector('.ans-job-icon');
    if (!icon) return false;
    const label = String(icon.getAttribute('aria-label') || icon.getAttribute('title') || '')
      .replace(/\s+/g, '');
    return /未完成/.test(label);
  }
  function taskCardFinished(card) {
    if (!card || !card.classList) return false;
    if (card.classList.contains('ans-job-finished')) return true;
    const icon = card.querySelector('.ans-job-icon');
    if (icon) {
      const label = String(icon.getAttribute('aria-label') || icon.getAttribute('title') || '')
        .replace(/\s+/g, '');
      if (label) {
        if (/未完成/.test(label)) return false;
        if (/已完成|已学完|已看完/.test(label)) return true;
      } else if (icon.classList.contains('ans-job-icon-clear')) {
        // 没有 aria-label 的旧版播放器：已完成时图标会带 ans-job-icon-clear。
        return true;
      }
      if (icon.querySelector('.icon_Completed')) return true;
    }
    return Boolean(card.querySelector('.icon_Completed'));
  }
  function currentChapterId() {
    try {
      return new URL(location.href).searchParams.get('chapterId') || '';
    } catch (error) {
      return '';
    }
  }
  // 通过目录切换章节会让页面整页跳转，JS 内存里的“本轮已处理章节”会丢；
  // 放进 sessionStorage，并用模块 revision 区分“同一轮自动学习”和“用户重新开始”。
  const VISITED_CHAPTER_KEY = 'foc-cx-visited-chapters';
  function loadVisitedChapters() {
    try {
      const raw = sessionStorage.getItem(VISITED_CHAPTER_KEY);
      if (!raw) return new Set();
      const data = JSON.parse(raw);
      if (!data || Number(data.revision) !== Number(S.revision)) return new Set();
      if (now() - Number(data.ts || 0) > 2 * 60 * 60 * 1000) return new Set();
      return new Set(Array.isArray(data.ids) ? data.ids.map(String) : []);
    } catch (error) {
      return new Set();
    }
  }
  function saveVisitedChapters(visited) {
    try {
      sessionStorage.setItem(VISITED_CHAPTER_KEY, JSON.stringify({
        revision: S.revision,
        ts: now(),
        ids: [...visited].slice(-300),
      }));
    } catch (error) {
      /* ignore */
    }
  }
  function markChapterVisited(visited, chapterId) {
    if (!chapterId || visited.has(chapterId)) return;
    visited.add(chapterId);
    saveVisitedChapters(visited);
  }
  // 新版章节学习页（mooc2=1）在顶部用 #prev_tab 的 li#dctN 切换本章的任务点，
  // 点击后通过 changeDisplayContent 重新加载 knowledge/cards?num=N-1。
  function taskTabState() {
    const docs = [document, ...allDocs()];
    for (const doc of docs) {
      let items = [];
      try {
        items = [...doc.querySelectorAll(
          '#prev_tab li[id^="dct"], #prev_tab li[onclick*="changeDisplayContent"], ' +
          '.prev_list li[onclick*="changeDisplayContent"]'
        )];
      } catch (error) {
        items = [];
      }
      const unique = [...new Set(items)].filter((el) => rendered(el));
      if (!unique.length) continue;
      const activeIndex = unique.findIndex((el) =>
        /(^|\s)(active|current|cur|on)(\s|$)/.test(String(el.className || '')));
      return { doc, items: unique, activeIndex: activeIndex >= 0 ? activeIndex : 0 };
    }
    return null;
  }
  function taskTabKey(tabs, index) {
    const el = tabs?.items?.[index];
    const chapter = currentChapterId() || 'chapter';
    const id = String(el?.id || index);
    const cardid = String(el?.getAttribute?.('cardid') || '');
    return `${chapter}|${id}|${cardid}`;
  }
  function cardsNumOf(doc) {
    try {
      const raw = new URL(doc.location.href).searchParams.get('num');
      if (raw === null || raw === '') return null;
      const num = Number(raw);
      return Number.isFinite(num) ? num : null;
    } catch (error) {
      return null;
    }
  }
  // 当前激活任务点所属的 .ans-attach-ct 卡片：只取 num 与激活标签一致的 cards 文档，
  // 避免切换任务点的瞬间把上一个任务点的“已完成”卡片误当成新任务点。
  function activeChapterCards(tabs = undefined) {
    const current = tabs === undefined ? taskTabState() : tabs;
    const cards = [];
    for (const doc of allDocs()) {
      let href = '';
      try { href = doc.location.href; } catch (error) { continue; }
      if (!/\/knowledge\/cards/i.test(href)) continue;
      if (current && current.items.length) {
        const num = cardsNumOf(doc);
        if (num !== null && num !== current.activeIndex) continue;
      }
      try {
        for (const card of doc.querySelectorAll('.ans-attach-ct')) cards.push(card);
      } catch (error) {
        /* ignore */
      }
    }
    return cards;
  }
  // 节点是否属于当前激活的任务点；没有任务点标签的旧版页面一律返回 true。
  function inActiveTask(node) {
    const tabs = taskTabState();
    if (!tabs || !tabs.items.length) return true;
    const cards = activeChapterCards(tabs);
    if (!cards.length) return false;
    const card = taskCardOf(node);
    return Boolean(card && cards.includes(card));
  }
  function activeTaskVideos() {
    const videos = pageVideos();
    const tabs = taskTabState();
    if (!tabs || !tabs.items.length) return videos;
    const cards = activeChapterCards(tabs);
    if (!cards.length) return [];
    return videos.filter((video) => {
      const card = taskCardOf(video);
      return Boolean(card && cards.includes(card));
    });
  }
  // 章节学习页右侧目录：.posCatalog_select#cur<knowledgeid>，已完成章节带 .icon_Completed。
  function chapterCatalogInfo() {
    for (const doc of allDocs()) {
      let items = [];
      try {
        items = [...doc.querySelectorAll('.posCatalog_select')];
      } catch (error) {
        items = [];
      }
      const entries = [];
      for (const el of items) {
        const id = String(el.id || '');
        if (!/^cur\d+$/.test(id)) continue;
        const nameEl = el.querySelector('.posCatalog_name, .posCatalog_title') || el;
        entries.push({
          el,
          nameEl,
          knowledgeId: id.slice(3),
          title: textOf(nameEl).slice(0, 80),
          done: Boolean(el.querySelector('.icon_Completed')),
          active: /(^|\s)(posCatalog_a|active)(\s|$)/.test(String(el.className || '')),
        });
      }
      if (!entries.length) continue;
      const currentId = currentChapterId();
      let currentIndex = entries.findIndex((entry) => entry.knowledgeId === currentId);
      if (currentIndex < 0) currentIndex = entries.findIndex((entry) => entry.active);
      return { doc, entries, currentIndex: currentIndex >= 0 ? currentIndex : 0 };
    }
    return null;
  }
  function nextUnfinishedChapter(visited) {
    const catalog = chapterCatalogInfo();
    if (!catalog || !catalog.entries.length) return null;
    const currentId = currentChapterId();
    const total = catalog.entries.length;
    for (let step = 1; step <= total; step++) {
      const entry = catalog.entries[(catalog.currentIndex + step) % total];
      if (!entry || entry.done) continue;
      if (visited.has(entry.knowledgeId)) continue;
      if (currentId && entry.knowledgeId === currentId) continue;
      return entry;
    }
    return null;
  }
  async function gotoNextChapter(visited) {
    const catalog = chapterCatalogInfo();
    const next = nextUnfinishedChapter(visited);
    if (next) {
      const before = location.href;
      const title = next.title || '下一章';
      setStatus(`进入下一章：${title}`);
      log(`进入下一章：${title}`);
      await humanClick(next.nameEl, title);
      const changed = await waitFor(() => location.href !== before, 8000, 300);
      if (changed) {
        await sleep(800);
        return 'chapter';
      }
      log('点击目录章节后页面没有变化，改用“下一节”', true);
      const fallback = await advanceNextSection();
      return fallback ? 'chapter' : 'none';
    }
    if (catalog && catalog.entries.length) {
      // 目录里已经没有本轮还没处理过的未完成章节。
      return 'none';
    }
    const fallback = await advanceNextSection();
    return fallback ? 'chapter' : 'none';
  }
  async function advanceAfterTaskPoint(tabs, handledTabs, visited) {
    if (tabs && tabs.items.length) {
      handledTabs.add(taskTabKey(tabs, tabs.activeIndex));
      const total = tabs.items.length;
      for (let step = 1; step < total; step++) {
        const index = (tabs.activeIndex + step) % total;
        const key = taskTabKey(tabs, index);
        if (handledTabs.has(key)) continue;
        const el = tabs.items[index];
        if (!el) continue;
        log(`切换到第 ${index + 1}/${total} 个任务点`);
        setStatus(`切换到任务点 ${index + 1}/${total}`);
        await humanClick(el, `任务点 ${index + 1}`);
        const startedAt = now();
        const switched = await waitFor(() => {
          const current = taskTabState();
          if (!current || current.activeIndex !== index) return null;
          // 等新任务点的 cards iframe 真正加载出来（num 已切到 index），
          // 避免立刻把上一个任务点残留的视频/卡片算到新任务点头上。
          if (activeChapterCards(current).length) return current;
          return now() - startedAt > 3000 ? current : null;
        }, 8000, 300);
        if (switched) {
          await sleep(400);
          return 'tab';
        }
        log(`第 ${index + 1} 个任务点点击后没有切换，继续尝试下一个`, true);
        handledTabs.add(key);
      }
    }
    if (!CFG.autoNextChapter) return 'waiting';
    markChapterVisited(visited, currentChapterId());
    return gotoNextChapter(visited);
  }
  function pageVideos() {
    const videos = [];
    for (const doc of allDocs()) {
      try {
        for (const video of doc.querySelectorAll('video')) {
          if (!videos.includes(video)) videos.push(video);
        }
      } catch (error) {
        /* ignore */
      }
    }
    return videos;
  }
  async function scrollVideoIntoView(video) {
    try {
      const frame = video.ownerDocument?.defaultView?.frameElement;
      if (frame && typeof frame.scrollIntoView === 'function') {
        frame.scrollIntoView({ block: 'center', inline: 'nearest' });
      }
    } catch (error) {
      /* ignore */
    }
    await sleep(700);
  }
  async function waitVideoReady(video, timeout = 6000) {
    const started = Date.now();
    while (Date.now() - started < timeout && !S.stopped) {
      if (video.readyState >= 1 && Number.isFinite(video.duration)) return true;
      await sleep(500);
    }
    return Boolean(video.readyState >= 1);
  }
  function kickVideoPlayer(video) {
    // 学习通的视频要等封面的播放按钮被点过才开始加载；不要用 video.load()
    // 反复重置，否则一直拿不到时长。
    try {
      const doc = video.ownerDocument;
      const button = doc.querySelector(
        '.vjs-big-play-button, .vjs-play-control, .play-btn, ' +
        '[class*="play-button"], [class*="play_btn"], .vjs-poster'
      );
      if (button) {
        clickEl(button);
        return;
      }
      video.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
      video.dispatchEvent(new MouseEvent('click', { bubbles: true }));
      if (typeof video.click === 'function') video.click();
    } catch (error) {
      /* ignore */
    }
  }
  async function viewDocumentTask(task) {
    const doc = task.doc;
    const win = doc.defaultView || window;
    const scroller = task.scroller;
    const total = Math.max(scroller.scrollHeight, 1);
    const step = Math.max(260, Math.floor((win.innerHeight || 600) * 0.8));
    log(`文档/PPT 任务：共 ${task.pages} 页，开始自动浏览`);
    setStatus('正在自动浏览文档/PPT…');
    let position = 0;
    let guard = 0;
    while (position < total && !S.stopped && guard < 500) {
      guard += 1;
      position = Math.min(total, position + step);
      try {
        scroller.scrollTop = position;
        win.scrollTo?.(0, position);
        win.dispatchEvent(new Event('scroll'));
        doc.dispatchEvent(new WheelEvent('wheel', {
          deltaY: step, bubbles: true, cancelable: true,
        }));
      } catch (error) {
        /* ignore */
      }
      await sleep(500);
    }
    if (S.stopped) return false;
    log('文档/PPT 已滑到底');
    await sleep(1200);
    return true;
  }
  function findPendingTaskDialog() {
    // 点“下一节”时学习通会弹「当前章节还有任务点未完成，是否去完成？」，
    // 按钮是“去学习 / 下一节”。我们要继续往下走，所以点“下一节”。
    for (const doc of allDocs()) {
      const nodes = doc.querySelectorAll(
        '.jobFinishTip, .layui-layer, .layui-layer-page, .layui-layer-dialog, .popDiv, ' +
        '[class*="dialog"], [class*="pop-box"]'
      );
      for (const node of nodes) {
        if (!rendered(node)) continue;
        const text = textOf(node);
        if (!/还有任务点未完成|任务点未完成/.test(text)) continue;
        const buttons = [...node.querySelectorAll(
          'button, a, span, div, [role="button"], .layui-layer-btn a'
        )].filter((el) => rendered(el) && textOf(el));
        // .jobFinishTip 里的 a.nextChapter 是“下一节”；也可能有仅显示文字的按钮。
        const next = buttons.find((el) => /^下一节$/.test(textOf(el)) || /(^|\s)nextChapter(\s|$)/.test(String(el.className || '')));
        if (next) return { el: next, label: '下一节' };
        return null;
      }
    }
    return null;
  }
  function nextTaskControl() {
    // mooc2 章节页顶部固定有 #prevNextFocusNext（onclick=PCount.next），
    // 这是最可靠的“下一节”入口；它不在 iframe 里，切换任务点时不会失效。
    for (const doc of allDocs()) {
      for (const selector of ['#prevNextFocusNext', 'a.nextChapter', '.nextChapter']) {
        const el = doc.querySelector(selector);
        if (!el || !rendered(el)) continue;
        const label = textOf(el) || '下一节';
        if (!/^下一/.test(label)) continue;
        return { el, label };
      }
    }
    const pattern = /^(下一节|下一章|下一个|下一任务|下一节内容|继续学习|下一页)$/;
    for (const doc of allDocs()) {
      const nodes = doc.querySelectorAll('button, a, div, span, [role="button"]');
      for (const el of nodes) {
        if (!rendered(el)) continue;
        const text = textOf(el);
        if (!text || text.length > 12) continue;
        if (!pattern.test(text)) continue;
        if (el.closest('#cx-auto-panel-host')) continue;
        return { el, label: text };
      }
    }
    return null;
  }
  async function advanceNextSection() {
    const next = await waitFor(() => nextTaskControl(), 6000, 400);
    if (!next) return false;
    await humanClick(next.el, next.label);
    await sleep(2400);
    return true;
  }
  // 当前题目页的指纹：题目所在文档 + 题干。切换任务点或换章后指纹会变，
  // 用来避免在同一页反复作答，同时允许下一个任务点再次触发作答。
  function quizPageKey() {
    const roots = questionRoots();
    if (!roots.length) return '';
    const docs = [...new Set(roots.map((root) => {
      try { return root.doc.location.href; } catch (error) { return '?'; }
    }))];
    return hash(`${docs.join('|')}|${roots.length}|${norm(textOf(roots[0].el)).slice(0, 200)}`);
  }
  function nextTaskCard() {
    for (const doc of allDocs()) {
      const cards = [...doc.querySelectorAll('.cards .card, .card')].filter((el) => rendered(el));
      if (!cards.length) continue;
      const active = cards.findIndex((el) => /(^|\s)(active|current|cur|selected)(\s|$)/.test(String(el.className || '')));
      const nextIndex = active >= 0 ? active + 1 : 0;
      const card = cards[nextIndex];
      if (!card) continue;
      const clickable = card.querySelector('a, .card_title, [class*="title"]') || card;
      return { el: clickable, label: `任务 ${nextIndex + 1}` };
    }
    return null;
  }
  // 刷新页面后 mooc2 的任务点通常回到第一个标签。若刷新重试状态记的是
  // 后面的任务点，先切回上次失败的任务点，再去重播同一个视频。
  async function restoreVideoRefreshTab(retryUi) {
    if (retryUi.done) return false;
    const state = readVideoRefreshRetry();
    if (!state || Number(state.revision) !== Number(S.revision)
      || state.chapter !== videoRefreshPageKey()) return false;
    const tabs = taskTabState();
    if (!tabs || !tabs.items.length || Number(state.tabIndex) < 0) {
      retryUi.done = true;
      return false;
    }
    let target = Number(state.tabIndex);
    if (state.tabKey) {
      const byKey = tabs.items.findIndex((_, index) => taskTabKey(tabs, index) === state.tabKey);
      if (byKey >= 0) target = byKey;
    }
    if (target < 0 || target >= tabs.items.length) {
      retryUi.done = true;
      return false;
    }
    if (tabs.activeIndex === target) {
      retryUi.done = true;
      return false;
    }
    retryUi.done = true;
    log(`视频刷新重试：切回上次失败的任务点（第 ${target + 1}/${tabs.items.length} 个）`);
    setStatus(`视频重试：切换到任务点 ${target + 1}/${tabs.items.length}`);
    await humanClick(tabs.items[target], `任务点 ${target + 1}`);
    const switched = await waitFor(() => {
      const current = taskTabState();
      return current && current.activeIndex === target && activeChapterCards(current).length > 0
        ? current
        : null;
    }, 8000, 300);
    if (!switched) log('视频刷新重试：任务点没有切换成功，继续按页面当前任务点处理', true);
    return true;
  }
  async function runChapter() {
    log('进入章节学习页');
    const played = new WeakSet();
    const handledQuizzes = new Set();
    const handledTabs = new Set();
    const retryUi = { done: false };
    const visitedChapters = loadVisitedChapters();
    let lastNext = null;
    let sameNext = 0;
    let sameQuiz = 0;
    const contentReady = () => {
      if (findPopup() || questionRoots().length || findVideo(played) || findDocTask()) return true;
      if (activeTaskVideos().some((item) => !played.has(item))) return true;
      // 任务点卡片本身已标记完成，或卡片里暂时没有可识别内容但任务点就是已完成时，
      // 不需要再等内容（例如已提交测验的查看页）。
      const cards = activeChapterCards();
      return cards.length > 0 && cards.every(taskCardFinished);
    };
    const finish = (message) => {
      setStatus('本节任务已处理完成');
      reportEvent('finished', { message });
      return true;
    };
    for (let i = 0; i < CFG.maxTasksPerRun; i++) {
      if (S.stopped) return false;
      const pendingDialog = findPendingTaskDialog();
      if (pendingDialog) {
        log(`提示“当前章节还有任务点未完成”，选择“${pendingDialog.label}”`);
        await humanClick(pendingDialog.el, pendingDialog.label);
        await sleep(2000);
        continue;
      }
      // 章节页先加载 studentstudy → cards → 视频/作业 iframe，刚跳转时内容为空。
      if (!contentReady()) {
        log('等待章节内容加载…');
        for (let wait = 0; wait < 15 && !S.stopped; wait++) {
          await sleep(800);
          if (contentReady()) break;
        }
        if (S.stopped) return false;
      }
      if (await restoreVideoRefreshTab(retryUi)) {
        lastNext = null;
        sameNext = 0;
        continue;
      }
      const tabs = taskTabState();
      let activeTabKey = '';
      if (tabs) {
        activeTabKey = taskTabKey(tabs, tabs.activeIndex);
        if (handledTabs.has(activeTabKey)) {
          const moved = await advanceAfterTaskPoint(tabs, handledTabs, visitedChapters);
          if (moved === 'tab' || moved === 'chapter') {
            lastNext = null;
            sameNext = 0;
            continue;
          }
          if (moved === 'waiting') return finish('本节任务已处理完成，等待人工进入下一节');
          return finish('所有章节都已完成');
        }
        // 任务点卡片上带学习通的完成标记（.ans-job-finished / aria-label=任务点已完成）时，
        // 直接跳过这个任务点，不播放视频、不重复答题。
        const cards = activeChapterCards(tabs);
        if (cards.length && cards.every(taskCardFinished)) {
          handledTabs.add(activeTabKey);
          const label = `任务点已完成，跳过（第 ${tabs.activeIndex + 1}/${tabs.items.length} 个任务点）`;
          log(label);
          setStatus(label);
          continue;
        }
      }
      const popup = findPopup();
      if (popup) {
        if (!(await handlePopup(popup))) return false;
        continue;
      }
      if (questionRoots().length) {
        if (CFG.videoOnly) {
          log('仅自动播放视频：跳过本页题目');
          setStatus('仅播放视频：跳过题目');
          const skippedKey = quizPageKey();
          if (skippedKey) handledQuizzes.add(skippedKey);
          const moved = await advanceAfterTaskPoint(tabs, handledTabs, visitedChapters);
          if (moved === 'tab' || moved === 'chapter') {
            lastNext = null;
            sameNext = 0;
            continue;
          }
          reportEvent('finished', { message: '仅播放视频：题目已跳过，等待手动进入下一节' });
          return true;
        }
        if (CFG.skipAnswer) {
          log('已开启“跳过题目”，跳过本页题目');
          const skippedKey = quizPageKey();
          if (skippedKey) handledQuizzes.add(skippedKey);
          const moved = await advanceAfterTaskPoint(tabs, handledTabs, visitedChapters);
          if (moved === 'tab' || moved === 'chapter') {
            lastNext = null;
            sameNext = 0;
            continue;
          }
          reportEvent('finished', { message: '跳过题目，等待人工进入下一节' });
          return true;
        }
        const key = quizPageKey();
        if (key && !handledQuizzes.has(key)) {
          log('检测到章节内题目');
          const outcome = await solveQuiz();
          if (outcome === 'stopped') return false;
          if (outcome === 'incomplete') {
            reportEvent('stopped', { message: '答题未完成，已阻止提交' });
            return false;
          }
          if (outcome === 'waiting') {
            reportEvent('finished', { message: '等待手动提交' });
            return true;
          }
          if (outcome === 'submit-failed') {
            reportEvent('stopped', { message: '自动提交未完成' });
            return false;
          }
          handledQuizzes.add(key);
          sameQuiz = 0;
        } else {
          sameQuiz += 1;
          if (sameQuiz >= 3) {
            log('题目页已处理，但页面连续多次没有进入下一节，已停止', true);
            reportEvent('stopped', { message: '题目页无法继续' });
            return false;
          }
        }
        // 关键：题目答完/已提交后标记当前任务点，再切换到下一个任务点或下一节。
        const moved = await advanceAfterTaskPoint(tabs, handledTabs, visitedChapters);
        if (moved === 'tab' || moved === 'chapter') {
          lastNext = null;
          sameNext = 0;
          continue;
        }
        if (moved === 'waiting') return finish('答题完成，等待人工进入下一节');
        log('本节题目已完成，但未找到“下一节”入口', true);
        reportEvent('finished', { message: '本节已完成，未找到下一节' });
        return true;
      }
      const docTask = findDocTask();
      if (docTask) {
        const key = docTask.key;
        const viewed = Boolean(key && docStorageMap()[key]);
        if (viewed || docTask.done) {
          log('文档/PPT 已完成，跳过重复浏览');
        } else if (await viewDocumentTask(docTask)) {
          markDocViewed(key);
          log('文档/PPT 浏览完成');
        } else {
          return false;
        }
        await sleep(800);
      }
      // 同一个章节页可能有多个视频任务点，逐个播放，不能只处理第一个。
      const pendingVideos = activeTaskVideos().filter((item) => !played.has(item));
      if (pendingVideos.length && CFG.skipVideo) {
        log(`已开启“跳过视频”，跳过本页 ${pendingVideos.length} 个视频`);
        for (const video of pendingVideos) played.add(video);
      } else if (pendingVideos.length && CFG.playVideo) {
        log(`本页检测到 ${pendingVideos.length} 个视频任务点`);
        for (const video of pendingVideos) {
          if (S.stopped) return false;
          // 先看任务点自己的完成标记；已完成就不要点播放/触发加载。
          if (videoAlreadyDone(video)) {
            clearVideoRefreshRetryFor(video, '视频任务点已完成');
            log('视频任务点已完成，跳过重复播放');
            played.add(video);
            continue;
          }
          await scrollVideoIntoView(video);
          const source = video.currentSrc || video.src ||
            video.querySelector('source')?.getAttribute('src') || '';
          if (!source) {
            log('视频地址为空，跳过该视频', true);
            played.add(video);
            continue;
          }
          if (!(await waitVideoReady(video))) {
            // 还没加载出时长：点一下封面播放按钮触发加载，再等一轮；
            // 仍然没有就交给 playVideoToEnd（它的 play() 也会触发加载）。
            kickVideoPlayer(video);
            await waitVideoReady(video);
          }
          if (videoAlreadyDone(video)) {
            clearVideoRefreshRetryFor(video, '视频已完成');
            log('视频已完成，跳过重复播放');
            played.add(video);
            continue;
          }
          if (!(await playVideoToEnd(video))) return false;
          played.add(video);
          markVideoPlayed(video);
          await sleep(1000);
        }
      }
      if (tabs) {
        // 当前任务点的视频/文档已处理完：切到本章下一个未处理任务点，全部处理完再进下一章。
        const moved = await advanceAfterTaskPoint(tabs, handledTabs, visitedChapters);
        if (moved === 'tab' || moved === 'chapter') {
          lastNext = null;
          sameNext = 0;
          continue;
        }
        if (moved === 'waiting') return finish('本节任务已处理完成，等待人工进入下一节');
        return finish('所有章节都已完成');
      }
      if (!CFG.autoNextChapter) {
        log('设置中已关闭“完成一节后自动进入下一节”');
        return finish('本节任务已处理完成，等待人工进入下一节');
      }
      const next = nextTaskControl();
      if (next) {
        if (next.el === lastNext) {
          sameNext += 1;
          if (sameNext >= 3) {
            log('“下一节”按钮连续多次没有推进页面，已停止', true);
            reportEvent('stopped', { message: '下一节按钮无响应' });
            return false;
          }
        } else {
          lastNext = next.el;
          sameNext = 0;
        }
        await humanClick(next.el, next.label);
        await sleep(2000);
        continue;
      }
      const card = nextTaskCard();
      if (card) {
        await humanClick(card.el, card.label);
        await sleep(2000);
        continue;
      }
      // 没有“下一节”按钮时，用右侧目录找下一个未完成章节。
      if (chapterCatalogInfo()) {
        markChapterVisited(visitedChapters, currentChapterId());
        const moved = await gotoNextChapter(visitedChapters);
        if (moved === 'chapter') {
          lastNext = null;
          sameNext = 0;
          continue;
        }
        return finish('所有章节都已完成');
      }
      if (pendingVideos.length || docTask) {
        return finish('本节已完成，等待进入下一节');
      }
      log('当前章节没有可处理的视频、题目或“下一节”按钮', true);
      reportEvent('stopped', { message: '当前章节没有可处理内容' });
      return false;
    }
    log('单次运行处理任务过多，已暂停', true);
    reportEvent('stopped', { message: '任务过多' });
    return false;
  }
  /* ------------------------------------------------------------------ */
  /* 启动 / 停止 / 轮询                                                 */
  /* ------------------------------------------------------------------ */
  async function start(auto = false) {
    if (S.running || S.busy) return;
    S.running = true;
    S.busy = true;
    S.stopped = false;
    S.startedAt = now();
    S.mode = detectMode();
    setStatus(`启动（${MODE_LABELS[S.mode] || S.mode}）`);
    log(`启动，页面类型：${S.mode}`);
    reportStatus();
    try {
      if (S.mode === 'loading') {
        log('页面跳转中，等待目标页面加载');
        setStatus('页面跳转中…');
        return;
      }
      if (S.mode === 'course') {
        await runCourse();
      } else if (S.mode === 'chapter') {
        await runChapter();
      } else if (S.mode === 'video') {
        if (CFG.skipVideo) {
          log('已开启“跳过视频”，本页不播放');
          reportEvent('finished', { message: '跳过视频' });
        } else if (!CFG.playVideo) {
          log('设置中已关闭自动播放', true);
        } else {
          const video = findVideo();
          if (!video) log('当前视频页未找到 video 元素', true);
          else if (videoAlreadyDone(video)) {
            clearVideoRefreshRetryFor(video, '视频已完成');
            log('视频已完成，跳过重复播放');
          }
          else if (await playVideoToEnd(video)) markVideoPlayed(video);
        }
      } else if (S.mode === 'quiz') {
        if (CFG.skipAnswer) {
          log('已开启“跳过题目”，本页不答题');
          reportEvent('finished', { message: '跳过题目' });
          return;
        }
        if (CFG.videoOnly) {
          log('仅自动播放视频：跳过题目页', true);
          setStatus('仅播放视频：跳过题目页');
          reportEvent('finished', { message: '仅播放视频，题目页已跳过' });
          return;
        }
        const outcome = await solveQuiz();
        if (outcome === 'submitted') {
          reportEvent('finished', { message: '已自动提交' });
        } else if (outcome === 'incomplete') {
          reportEvent('stopped', { message: '答题未完成，已阻止提交' });
        } else if (outcome === 'waiting' || outcome === 'submit-failed') {
          reportEvent('finished', { message: '等待手动提交' });
        } else if (outcome === 'review') {
          reportEvent('finished', { message: '答案查看页' });
        } else if (outcome === 'empty') {
          reportEvent('stopped', { message: '当前页没有识别到题目' });
        }
      } else if (S.mode === 'review') {
        log('当前是已提交的作业/答案查看页，不自动作答', true);
        setStatus('答案查看页，不自动作答');
        reportEvent('stopped', { message: '答案查看页' });
      } else {
        log('当前页面不是课程、视频或题目页，请先进入对应页面', true);
        reportEvent('stopped', { message: '页面类型不支持' });
      }
    } catch (error) {
      S.errors++;
      log(`运行异常：${error.message || error}`, true);
      setStatus('运行异常，已停止');
      reportEvent('stopped', { message: '运行异常' });
    } finally {
      S.running = false;
      S.busy = false;
      removeMouseGuard();
      removeSpeedGuard();
      refreshPanel();
    }
  }
  function stop(report = true) {
    clearVideoRefreshRetry();
    S.stopped = true;
    S.running = false;
    S.busy = false;
    S.stopAcked = true;
    abortActiveRequests();
    const video = MOUSE_GUARD.video;
    removeMouseGuard();
    removeSpeedGuard();
    try { video?.pause(); } catch (error) { /* ignore */ }
    setStatus('已停止');
    log('用户停止');
    if (report) reportEvent('stopped', { message: '用户停止' });
  }
  async function startFromPanel() {
    if (S.running || S.busy) return;
    try {
      const result = await moduleRequest('start', {
        client_id: S.agentId,
        url: location.href,
        title: document.title,
      });
      const rev = Number(result?.revision);
      if (Number.isFinite(rev)) S.revision = rev;
    } catch (error) {
      log(`启动模块失败：${error.message || error}`, true);
    }
    await start(false);
  }
  async function stopFromPanel() {
    try {
      await moduleRequest('stop', {});
    } catch (error) { /* ignore */ }
    stop(false);
  }
  function applySettings(settings) {
    if (!settings || typeof settings !== 'object') return;
    CFG.playVideo = settings.play_video !== false;
    CFG.skipVideo = settings.skip_video === true;
    CFG.skipAnswer = settings.skip_answer === true;
    CFG.videoOnly = settings.video_only === true;
    CFG.autoViewDocument = settings.auto_view_document !== false;
    CFG.muteVideo = settings.mute_video !== false;
    CFG.keepMouseActive = settings.keep_mouse_active !== false;
    CFG.keepPlaybackRate = settings.keep_playback_rate !== false;
    CFG.autoNextChapter = settings.auto_next_chapter !== false;
    CFG.ocrQuestions = settings.ocr_questions !== false;
    CFG.questionLog = settings.question_log === true;
    CFG.allowShortAnswer = settings.allow_short_answer !== false;
    const rate = Number(settings.playback_rate);
    CFG.playbackRate = Number.isFinite(rate) ? Math.min(4, Math.max(0.5, rate)) : 1;
    const maxQuestions = Number(settings.max_questions_per_page);
    CFG.maxQuestions = Number.isFinite(maxQuestions) ? Math.min(300, Math.max(1, maxQuestions)) : 100;
    const maxPerBatch = Number(settings.max_questions_per_batch);
    CFG.maxQuestionsPerBatch = Number.isFinite(maxPerBatch)
      ? Math.min(12, Math.max(1, Math.round(maxPerBatch)))
      : 6;
    const timeout = Number(settings.answer_timeout);
    CFG.answerTimeoutMs = Number.isFinite(timeout) ? Math.max(10, timeout) * 1000 : 180000;
  }
  function applyClick(click) {
    if (!click || typeof click !== 'object') return;
    const interval = Number(click.interval_ms);
    const jitter = Number(click.jitter_ms);
    if (Number.isFinite(interval) && interval > 0) CFG.clickIntervalMs = Math.min(10000, Math.max(200, interval));
    if (Number.isFinite(jitter) && jitter >= 0) CFG.clickJitterMs = Math.min(5000, jitter);
  }
  let polling = false;
  async function poll() {
    if (polling) return;
    polling = true;
    try {
      const response = await moduleRequest('poll', {
        client_id: S.agentId,
        url: location.href,
        title: document.title,
        mode: detectMode(),
        has_content: hasContent(),
      });
      S.connected = true;
      S.pollFailures = 0;
      applySettings(response?.settings);
      applyClick(response?.click);
      CFG.autoSubmit = Boolean(response?.auto_submit);
      const revision = Number(response?.revision);
      if (Number.isFinite(revision)) {
        if (response.desired_running && response.lease && !S.running && !S.busy && revision !== S.revision) {
          S.revision = revision;
          void start(true);
        }
      }
      if ((!response?.desired_running || !response?.lease) && (S.running || S.busy)) {
        // The backend stopped the module (button / home page).  Report the ack
        // so the module can leave "正在停止…" immediately.
        stop(true);
      }
      if (response?.desired_running) S.stopAcked = false;
      if (response?.stopping && !S.running && !S.busy && !S.stopAcked) {
        // Idle page confirms the stop (the run that had to be stopped may have
        // lived in another frame or before a navigation).
        S.stopAcked = true;
        reportEvent('stopped', { message: '已停止' });
      }
      reportStatus();
    } catch (error) {
      S.connected = false;
      S.pollFailures += 1;
      if (S.pollFailures >= 4 && (S.running || S.busy)) {
        // The local service is gone (app closed/crashed).
        stop(false);
        log('本地服务已关闭，自动化已停止', true);
      }
      if (now() - (S.lastErrorAt || 0) > 30000) {
        S.lastErrorAt = now();
        log(`本机控制台连接失败：${error.message || error}`, true);
      }
    } finally {
      polling = false;
    }
    refreshPanel();
  }
  /* ------------------------------------------------------------------ */
  /* 诊断                                                               */
  /* ------------------------------------------------------------------ */
  async function testOcr() {
    const roots = questionRoots();
    if (!roots.length) return { ok: false, error: '当前页没有识别到题目' };
    const question = buildQuestion(roots[0], 1);
    if (!question) return { ok: false, error: '题目解析失败' };
    const image = await captureElement(question.root);
    if (!image) return { ok: false, error: '题目截图失败' };
    const result = await moduleRequest('read-question', {
      image,
      type: question.type,
      blanks: question.blanks,
      letters: question.options.map((option) => option.key).filter(Boolean),
    });
    return {
      ok: true,
      image_bytes: image.length,
      dom: {
        type: question.type,
        stem: question.stem.slice(0, 400),
        options: question.options.map((option) => `${option.key}. ${option.text}`).slice(0, 10),
      },
      ocr: result,
    };
  }
  function taskPointSummary() {
    const tabs = taskTabState();
    if (!tabs) return null;
    const cards = activeChapterCards(tabs);
    return {
      tabs: tabs.items.length,
      active: tabs.activeIndex + 1,
      cards: cards.length,
      done: cards.length > 0 && cards.every(taskCardFinished),
    };
  }
  function describeTaskPoints() {
    const summary = taskPointSummary();
    if (!summary) return '无任务点标签';
    return `任务点 ${summary.active}/${summary.tabs}，卡片 ${summary.cards} 个，${summary.done ? '已完成' : '未完成'}`;
  }
  async function diagnose() {
    const docs = allDocs();
    const info = {
      url: location.href,
      mode: detectMode(),
      frames: docs.map((doc) => {
        let href = '';
        try { href = doc.location.href; } catch (error) { href = '(cross-origin)'; }
        return {
          url: href.slice(0, 160),
          video: doc.querySelectorAll('video').length,
          question: doc.querySelectorAll('.questionLi, .TiMu').length,
          iframe: doc.querySelectorAll('iframe').length,
        };
      }),
      videos: [...document.querySelectorAll('video')].map((video) => ({
        id: video.id,
        cls: String(video.className || '').slice(0, 60),
        ready: video.readyState,
        duration: Math.round(Number(video.duration) || 0),
      })),
      questionRoots: questionRoots().length,
      taskPoints: taskPointSummary(),
      rows: chapterRows().slice(0, 8).map((row) => ({
        number: row.number,
        title: row.title,
        count: row.count,
        done: chapterDone(row),
      })),
      text: textOf(document.body).slice(0, 400),
    };
    const payload = JSON.stringify(info);
    log(`诊断：${payload.slice(0, 900)}`);
    if (payload.length > 900) log(`诊断续：${payload.slice(900, 1800)}`);
    log(`诊断任务点：${describeTaskPoints()}`);
    setStatus('诊断信息已输出到日志');
  }
  /* ------------------------------------------------------------------ */
  /* 启动                                                               */
  /* ------------------------------------------------------------------ */
  function codecReport() {
    const probe = document.createElement('video');
    return {
      h264: probe.canPlayType('video/mp4; codecs="avc1.42E01E"'),
      aac: probe.canPlayType('audio/mp4; codecs="mp4a.40.2"'),
    };
  }
  async function boot() {
    S.agentId = globalThis.crypto?.randomUUID?.() || `${now()}-${Math.random().toString(36).slice(2)}`;
    S.mode = detectMode();
    ensurePanel();
    log(`llmFWL 学习通 Agent ${AGENT_VERSION} 已加载`);
    try {
      const codecs = codecReport();
      if (!codecs.h264 || !codecs.aac) {
        log('当前浏览器缺少 H.264/AAC 解码，学习通视频可能提示安装 Flash；请改用 Edge/Chrome 或带专有编解码器的 Chromium', true);
      }
    } catch (error) {
      /* ignore */
    }
    setStatus(`待启动（${MODE_LABELS[S.mode] || S.mode}）`);
    refreshPanel();
    await poll();
    setInterval(() => { void poll(); }, 1500);
    setInterval(() => { refreshPanel(); }, 1000);
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) void poll();
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => { void boot(); }, { once: true });
  } else {
    void boot();
  }

  window.__CHAOXING__ = {
    start,
    stop,
    diagnose,
    testOcr,
    detectMode,
    isReviewPage,
    chapterRows,
    questionRoots,
    collectOptions,
    buildQuestion,
    questionAnsweredNow,
    richTextEditors,
    optionSelected,
    forceSelectOption,
    fillInputs,
    stemOf,
    detectType,
    docTaskKey,
    findVideo,
    videoLineCandidates,
    switchVideoLine,
    hasVideoLoadError,
    findPopup,
    handlePopup,
    config: CFG,
    state: S,
  };
})();
