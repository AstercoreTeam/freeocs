/**
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 *
 * OneClass (, stu.oneclass.cn) page agent.
 *
 * The 精讲 pages are server-rendered: each exercise page exposes a global
 * `info` object whose `type` selects the recorder (4 选词填空, 6 段落匹配,
 * 15 作文, 16 翻译, 18 阅读理解, 19/30/31/32 听力).  This agent extracts the
 * task from the DOM, asks the module for answers, fills the controls and then
 * stops: it never clicks “完成” unless the user enables auto_submit.
 */

(() => {
  "use strict";

  if (globalThis.__freeocs_oneclass_loaded__) return;
  globalThis.__freeocs_oneclass_loaded__ = true;
  try {
    document.documentElement.dataset.freeocsOneclass = "1";
  } catch (_) {
    // Ignore diagnostic failures.
  }

  const isTop = window.top === window.self;
  if (!isTop) return;

  const PANEL_ID = "freeocs-oneclass-panel";
  const FILL_KEY = "freeocs:oneclass:fill";
  const WEEK_KEY = "freeocs:oneclass:week";
  const SKIP_KEY = "freeocs:oneclass:skip";
  const CLIENT_ID = `oneclass-${Date.now()}-${Math.random().toString(36).slice(2)}`;

  let running = false;
  let stoppedByUser = false;
  let polling = false;
  let pollFailures = 0;
  let status = "正在连接 llmFWL…";
  let pageMode = "none";
  let pendingTarget = null;
  let lastStatusSent = "";
  let lastHandledPage = "";
  let lastRevision = -1;
  let panelHost = null;
  let metrics = { filled: 0, exercises: 0, errors: 0 };
  const logs = [];
  const activeRequests = new Set();

  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  function textOf(element) {
    return String((element && element.textContent) || "").replace(/\s+/g, " ").trim();
  }

  function rawText(element) {
    if (!element) return "";
    return String(element.innerText || element.textContent || "").trim();
  }

  function qsa(selector, root) {
    return Array.from((root || document).querySelectorAll(selector));
  }

  function short(value, limit = 60) {
    const text = String(value || "").replace(/\s+/g, " ").trim();
    return text.length > limit ? `${text.slice(0, limit)}…` : text;
  }

  async function request(path, body, attempts = 3) {
    let lastError = null;
    for (let attempt = 0; attempt < attempts; attempt += 1) {
      if (attempt) await wait(1200);
      const controller = new AbortController();
      activeRequests.add(controller);
      try {
        return await __freeocs.request(`/api/module/oneclass/${path}`, {
          method: "POST",
          body: body || {},
          signal: controller.signal,
        });
      } catch (error) {
        if (controller.signal.aborted) throw new Error("已停止");
        lastError = error;
        const message = String(error && error.message ? error.message : error);
        if (
          !/message channel closed|Extension context invalidated|Failed to fetch|NetworkError|超时/i.test(
            message
          )
        ) {
          break;
        }
      } finally {
        activeRequests.delete(controller);
      }
    }
    throw new Error(lastError && lastError.message ? lastError.message : String(lastError));
  }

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

  function pauseMedia() {
    for (const media of document.querySelectorAll("video, audio")) {
      try {
        media.pause();
      } catch (_) {
        // Detached media element.
      }
    }
  }

  // -- page detection ------------------------------------------------------

  function searchParam(name) {
    try {
      return new URLSearchParams(location.search).get(name) || "";
    } catch (_) {
      return "";
    }
  }

  function detectPage() {
    const path = location.pathname;
    if (path.indexOf("/plan/exercise") === 0) {
      return { kind: "exercise", id: searchParam("id"), week: searchParam("week") };
    }
    if (path.indexOf("/plan/analysis") === 0) {
      return { kind: "analysis", id: searchParam("id"), week: searchParam("week") };
    }
    if (path.indexOf("/plan/explain") === 0) {
      return { kind: "explain", id: searchParam("id") };
    }
    if (path.indexOf("/plan/index") === 0 || path === "/plan" || path === "/plan/") {
      return { kind: "plan", week: searchParam("week") };
    }
    if (path.indexOf("/index/home") === 0) return { kind: "home" };
    if (path.indexOf("/question") === 0) return { kind: "question" };
    if (path.indexOf("/exam") === 0) return { kind: "exam" };
    if (path.indexOf("/mine") === 0) return { kind: "mine" };
    return { kind: "other" };
  }

  function pageInfo() {
    try {
      if (typeof info !== "undefined" && info && typeof info === "object") return info;
    } catch (_) {
      // `info` is not declared on this page.
    }
    return null;
  }

  function pageKey(page) {
    return `${page.kind}:${page.id || ""}:${location.pathname}`;
  }

  function kindOf(type) {
    switch (Number(type)) {
      case 4:
        return "cloze";
      case 6:
        return "matching";
      case 15:
        return "writing";
      case 16:
        return "translation";
      case 18:
        return "choice";
      case 19:
      case 30:
      case 31:
      case 32:
        return "listening";
      default:
        return "";
    }
  }

  function detectKind() {
    if (
      document.querySelector("#blankDropzone .blank_select") ||
      document.querySelector("#blankDropzone .under_line")
    ) {
      return "cloze";
    }
    if (document.querySelector("#replyQuestionDiv .question_options.match")) return "matching";
    if (document.querySelector("#answertext")) {
      return document.querySelector(".question_list") ? "choice" : "writing";
    }
    if (document.querySelector("#replyQuestionDiv .question_options.detailItem")) return "listening";
    if (document.querySelector("#replyQuestionDiv .question_list li.detailItem")) return "choice";
    return "";
  }

  // -- task extraction -----------------------------------------------------

  function transcriptOf(info) {
    let text = String((info && info.parse) || "").trim();
    if (text) {
      const marker = text.indexOf("#:#");
      if (marker >= 0) text = text.slice(marker + 3).trim();
    }
    if (!text && info && info.sentencejson) {
      try {
        text = String(JSON.parse(info.sentencejson).content || "").trim();
      } catch (_) {
        // Keep the empty transcript.
      }
    }
    return text;
  }

  function optionText(input) {
    let text = "";
    if (input.id) {
      const label = document.querySelector(`label[for="${CSS.escape(input.id)}"]`);
      if (label) text = label.innerText || label.textContent || "";
    }
    if (!text && input.parentElement) text = input.parentElement.innerText || "";
    return String(text).replace(/^\s*[A-Z][.、)]\s*/, "").replace(/\s+/g, " ").trim();
  }

  function radioOptions(scope) {
    return qsa("input[type='radio']", scope).map((input) => ({
      key: String(input.value || "").trim(),
      text: optionText(input),
    }));
  }

  function listeningQuestions() {
    return qsa("#replyQuestionDiv .question_options.detailItem").map((item) => ({
      stem: "",
      options: radioOptions(item),
    }));
  }

  function readingQuestions() {
    return qsa("#replyQuestionDiv .train_center_right .question_list li.detailItem").map(
      (item) => ({
        stem: textOf(item.querySelector(".title")),
        options: radioOptions(item),
      })
    );
  }

  function clozePassage() {
    const root =
      document.querySelector("#blankDropzone .question_fill") ||
      document.querySelector("#blankDropzone");
    if (!root) return "";
    let out = "";
    const walk = (node) => {
      if (node.nodeType === 3) {
        out += node.nodeValue;
        return;
      }
      if (node.nodeType !== 1) return;
      const element = node;
      if (element.classList && element.classList.contains("under_line")) {
        out += ` __${element.getAttribute("data-index") || ""}__ `;
        return;
      }
      if (element.tagName === "SELECT" || element.tagName === "OPTION") return;
      for (const child of element.childNodes) walk(child);
    };
    walk(root);
    return out.replace(/\s+/g, " ").trim();
  }

  function clozeWords() {
    const first = document.querySelector("#blankDropzone .blank_select");
    if (first) {
      return Array.from(first.options)
        .map((option) => String(option.value || "").trim())
        .filter(Boolean);
    }
    const tiles = qsa("#dropzone .fill_options[data-word], .fill_options[data-word]");
    if (tiles.length) {
      return tiles
        .map((tile) => String(tile.getAttribute("data-word") || "").trim())
        .filter((word, index, all) => word && all.indexOf(word) === index);
    }
    const words = [];
    for (const select of qsa("#blankDropzone .blank_select")) {
      for (const option of Array.from(select.options)) {
        const value = String(option.value || "").trim();
        if (value && words.indexOf(value) < 0) words.push(value);
      }
    }
    return words;
  }

  function matchingParts() {
    const choices = qsa("#replyQuestionDiv .question_options.match").map((element) => ({
      key: String(element.getAttribute("data-option") || "").trim(),
      text: textOf(element).replace(/^\s*[A-Z][.、)]\s*/, ""),
    }));
    const statements = qsa("#replyQuestionDiv .question_list li .cont").map((element) => ({
      stem: textOf(element),
    }));
    return { choices, statements };
  }

  function wordLimits(info) {
    let min = 0;
    let max = 0;
    if (info && info.topic) {
      try {
        const topic = JSON.parse(info.topic);
        min = Number(topic.minWordCount) || 0;
        max = Number(topic.maxWordCount) || 0;
      } catch (_) {
        // Fall back to the visible word-limit block.
      }
    }
    if (!min && !max) {
      const text = textOf(document.querySelector("#replyQuestionDiv"));
      const lower = text.match(/不得少于\s*(\d+)\s*词/);
      const upper = text.match(/不得多于\s*(\d+)\s*词/);
      if (lower) min = Number(lower[1]) || 0;
      if (upper) max = Number(upper[1]) || 0;
    }
    return { min, max };
  }

  async function transcriptFor(info, allowAsr, usePageText) {
    let transcript = usePageText ? transcriptOf(info) : "";
    if (transcript) return transcript;
    if (!allowAsr || !info) return "";
    const audio = document.getElementById("questionAudio");
    let source = audio ? audio.currentSrc || audio.src : "";
    if (!source && info.audioFile) {
      const path = String(info.audioFile);
      source = path.startsWith("http")
        ? path
        : `https://obs.oneclass.cn${path.startsWith("/") ? path : `/${path}`}`;
    }
    if (!source) return "";
    setStatus("页面没有听力原文，正在转写音频…");
    const result = await request(
      "transcribe",
      { url: location.href, audio_url: source, language: "en" },
      1
    );
    return String((result && result.text) || "").trim();
  }

  async function buildTask(kind, info, title, options) {
    const settings = options || {};
    if (kind === "listening") {
      const questions = listeningQuestions();
      if (!questions.length) throw new Error("没有读到听力题目");
      const transcript = await transcriptFor(
        info,
        settings.allowAsr,
        settings.preferTranscript
      );
      const demand = String((info && info.demand) || "").trim();
      const material = [transcript, demand ? `Directions: ${demand}` : ""]
        .filter(Boolean)
        .join("\n\n");
      return { kind, title: title || "听力", material, questions };
    }
    if (kind === "choice") {
      const questions = readingQuestions();
      if (!questions.length) throw new Error("没有读到阅读理解题目");
      const passage = rawText(
        document.querySelector("#replyQuestionDiv .train_center_left .question_options")
      );
      return { kind, title: title || "阅读理解", material: passage, questions };
    }
    if (kind === "cloze") {
      const selects = qsa("#blankDropzone .blank_select");
      const blanks = qsa("#blankDropzone .under_line");
      const words = clozeWords();
      if ((!selects.length && !blanks.length) || !words.length) {
        throw new Error("没有读到选词填空的空位或词库");
      }
      return {
        kind,
        title: title || "选词填空",
        material: clozePassage(),
        words,
        blanks: selects.length || blanks.length,
      };
    }
    if (kind === "matching") {
      const { choices, statements } = matchingParts();
      if (!choices.length || !statements.length) throw new Error("没有读到段落匹配材料");
      return {
        kind,
        title: title || "段落匹配",
        material: "",
        choices,
        questions: statements,
      };
    }
    if (kind === "translation") {
      const source = rawText(document.querySelector("#replyQuestionDiv .question_options"));
      if (!source) throw new Error("没有读到翻译原文");
      return { kind, title: title || "翻译", material: source };
    }
    const blocks = qsa("#replyQuestionDiv .question_cont").map((element) => rawText(element));
    const material = blocks.filter(Boolean).join("\n\n");
    if (!material) throw new Error("没有读到作文题目");
    const limits = wordLimits(info);
    return {
      kind: "writing",
      title: title || "作文",
      material,
      min_words: limits.min,
      max_words: limits.max,
    };
  }

  // -- filling -------------------------------------------------------------

  function choiceItems(kind) {
    return kind === "listening"
      ? qsa("#replyQuestionDiv .question_options.detailItem")
      : qsa("#replyQuestionDiv .train_center_right .question_list li.detailItem");
  }

  function fillChoices(kind, answers) {
    const items = choiceItems(kind);
    if (!items.length) throw new Error("页面上没有选择题");
    if (!Array.isArray(answers) || answers.length !== items.length) {
      throw new Error(`答案数量与题目不符（${(answers || []).length}/${items.length}）`);
    }
    items.forEach((item, index) => {
      const letter = String(answers[index] || "").trim().toUpperCase();
      const input = qsa("input[type='radio']", item).find(
        (element) => String(element.value || "").trim().toUpperCase() === letter
      );
      if (!input) throw new Error(`第 ${index + 1} 题找不到选项 ${letter}`);
      input.click();
    });
    return items.length;
  }

  function fillMatching(answers) {
    const items = qsa("#replyQuestionDiv .question_list li");
    if (!items.length) throw new Error("页面上没有匹配题");
    if (!Array.isArray(answers) || answers.length !== items.length) {
      throw new Error(`答案数量与句子不符（${(answers || []).length}/${items.length}）`);
    }
    items.forEach((item, index) => {
      const letter = String(answers[index] || "").trim().toUpperCase();
      const slot = item.querySelector(".question_letter");
      if (!slot) throw new Error(`第 ${index + 1} 句没有答案栏`);
      slot.textContent = letter;
    });
    return items.length;
  }

  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, (character) => {
      switch (character) {
        case "&":
          return "&amp;";
        case "<":
          return "&lt;";
        case ">":
          return "&gt;";
        case '"':
          return "&quot;";
        default:
          return "&#39;";
      }
    });
  }

  function fillCloze(answers) {
    const selects = qsa("#blankDropzone .blank_select");
    if (selects.length) {
      if (!Array.isArray(answers) || answers.length !== selects.length) {
        throw new Error(`答案数量与空位不符（${(answers || []).length}/${selects.length}）`);
      }
      selects.forEach((select, index) => {
        select.value = String(answers[index] || "");
        if (!select.value) throw new Error(`第 ${index + 1} 个空填不进答案`);
        select.dispatchEvent(new Event("change", { bubbles: true }));
      });
      try {
        if (typeof refreshBlankSelect === "function") refreshBlankSelect();
      } catch (_) {
        // The page may not expose the helper.
      }
      return selects.length;
    }
    // 新版页面只有拖拽控件：词条在 #dropzone，空位是 .under_line。
    // 页面自己的 droppable.drop 才会把词写进空位、禁用词条并刷新删除按钮，
    // 所以这里用虚拟鼠标真拖一遍；拖不动再退回直接写 DOM（submit() 读的是 .txt）。
    const blanks = qsa("#blankDropzone .under_line");
    if (!blanks.length) throw new Error("页面上没有空位");
    if (!Array.isArray(answers) || answers.length !== blanks.length) {
      throw new Error(`答案数量与空位不符（${(answers || []).length}/${blanks.length}）`);
    }
    return dragCloze(blanks, answers);
  }

  async function dragCloze(blanks, answers) {
    let filled = 0;
    let fellBack = 0;
    for (let index = 0; index < blanks.length; index += 1) {
      const word = String(answers[index] || "").trim();
      if (!word) throw new Error(`第 ${index + 1} 个空没有答案`);
      const blank = blanks[index];
      if (blankText(blank) === word) {
        filled += 1;
        continue;
      }
      if (blankText(blank)) {
        clearBlank(blank);
        await wait(90);
      }
      const chip = clozeChip(word);
      if (!chip) {
        throw new Error(`词库里没有“${word}”`);
      }
      await virtualDrag(chip, blank);
      if (blankText(blank) !== word) {
        // 第一次没落地（元素被遮挡、词条还没启用）时再拖一次。
        await wait(120);
        await virtualDrag(chip, blank);
      }
      if (blankText(blank) !== word) {
        // 还是不行就直接写 DOM，保证 submit() 能读到；同时把词条标成已用。
        blank.innerHTML = `<div class="txt">${escapeHtml(word)}</div>`;
        blank.classList.add("fill", "clearfix");
        markChipUsed(chip);
        fellBack += 1;
      }
      filled += 1;
      await wait(60);
    }
    try {
      if (typeof initRedDot === "function") initRedDot();
    } catch (_) {
      // The page may not expose the helper.
    }
    if (fellBack) log(`有 ${fellBack} 个空位拖动失败，已直接写入答案`, "warn");
    return filled;
  }

  function blankText(blank) {
    const node = blank && blank.querySelector(".txt");
    return node ? String(node.textContent || "").trim() : "";
  }

  function clozeChip(word) {
    const chips = qsa("#dropzone .fill_options[data-word]");
    return (
      chips.find((chip) => String(chip.getAttribute("data-word") || "") === word) || null
    );
  }

  /* 页面的 drop 回调会把词条禁用；走 DOM 兜底时手动补上，避免词条还能再拖。 */
  function markChipUsed(chip) {
    if (!chip) return;
    chip.classList.add("no-drag");
    try {
      if (globalThis.jQuery) globalThis.jQuery(chip).draggable("disable");
    } catch (_) {
      // 没有 jQuery UI 时只加 class。
    }
  }

  /* 点掉空位里的“×”，页面会把词条重新启用。 */
  function clearBlank(blank) {
    const del = blank.querySelector(".del_icon");
    if (del) {
      del.click();
      return true;
    }
    const index = blank.getAttribute("data-index") || "";
    blank.innerHTML = escapeHtml(index);
    blank.classList.remove("fill", "clearfix");
    return false;
  }

  /* -- virtual mouse ------------------------------------------------------
   * 页面的拖拽是 jQuery UI：只认 mousedown → document.mousemove → mouseup
   * 这条真实鼠标序列，直接改 DOM 不会触发 drop 回调。这里照 U校园模块的
   * dragSortable 做法，用一串合成 MouseEvent 把词条“拖”进空位。
   */

  function pointOf(element) {
    const rect = element.getBoundingClientRect();
    return {
      x: rect.left + rect.width / 2,
      y: rect.top + rect.height / 2,
    };
  }

  function fireMouse(target, type, point, buttons) {
    let event;
    try {
      event = new MouseEvent(type, {
        bubbles: true,
        cancelable: true,
        composed: true,
        view: window,
        button: 0,
        buttons: buttons === undefined ? 1 : buttons,
        clientX: point.x,
        clientY: point.y,
        screenX: point.x,
        screenY: point.y,
      });
    } catch (_) {
      return;
    }
    // jQuery UI 读的是 pageX/pageY（以及 which），MouseEvent 构造器不会填这三个，
    // 不补的话拖动会跑到左上角，droppable 永远命中不了。
    try {
      Object.defineProperty(event, "pageX", { value: point.x + window.scrollX });
      Object.defineProperty(event, "pageY", { value: point.y + window.scrollY });
      Object.defineProperty(event, "which", { value: buttons === 0 ? 0 : 1 });
    } catch (_) {
      // 只读属性时忽略，退回 clientX/clientY。
    }
    try {
      target.dispatchEvent(event);
    } catch (_) {
      // 合成事件失败时由调用方退回 DOM 写入。
    }
  }

  async function virtualDrag(source, target) {
    if (!source || !target) return false;
    try {
      source.scrollIntoView({ block: "center", inline: "center" });
    } catch (_) {
      // Older engines ignore the options object.
    }
    await wait(60);
    const start = pointOf(source);
    const end = pointOf(target);
    fireMouse(source, "mouseover", start, 0);
    fireMouse(source, "mousedown", start, 1);
    await wait(80);
    // jQuery UI 有拖动阈值：先走一小步，才会进入 dragging 状态。
    fireMouse(document, "mousemove", { x: start.x + 6, y: start.y + 6 }, 1);
    await wait(40);
    for (let step = 1; step <= 10; step += 1) {
      fireMouse(
        document,
        "mousemove",
        {
          x: start.x + ((end.x - start.x) * step) / 10,
          y: start.y + ((end.y - start.y) * step) / 10,
        },
        1
      );
      await wait(28);
    }
    fireMouse(target, "mousemove", end, 1);
    await wait(60);
    fireMouse(target, "mouseup", end, 0);
    fireMouse(document, "mouseup", end, 0);
    await wait(150);
    return true;
  }

  function fillText(text) {
    const area = document.querySelector("#answertext");
    if (!area) throw new Error("页面上没有作答输入框");
    area.value = String(text || "");
    area.dispatchEvent(new Event("input", { bubbles: true }));
    return 1;
  }

  async function fillTask(kind, data) {
    if (kind === "choice" || kind === "listening") return fillChoices(kind, data.answers);
    if (kind === "matching") return fillMatching(data.answers);
    if (kind === "cloze") return fillCloze(data.answers);
    return fillText(data.text);
  }

  function readFill() {
    try {
      const raw = sessionStorage.getItem(FILL_KEY);
      if (!raw) return null;
      const value = JSON.parse(raw);
      return value && typeof value === "object" ? value : null;
    } catch (_) {
      return null;
    }
  }

  function saveFill(value) {
    try {
      sessionStorage.setItem(FILL_KEY, JSON.stringify(value));
    } catch (_) {
      // Storage may be unavailable in private mode.
    }
  }

  function clearFill() {
    try {
      sessionStorage.removeItem(FILL_KEY);
    } catch (_) {
      // Ignore storage errors.
    }
  }

  function readSkip() {
    try {
      const raw = sessionStorage.getItem(SKIP_KEY);
      const value = raw ? JSON.parse(raw) : [];
      return Array.isArray(value) ? value.map(String) : [];
    } catch (_) {
      return [];
    }
  }

  function writeSkip(values) {
    try {
      sessionStorage.setItem(SKIP_KEY, JSON.stringify(values));
    } catch (_) {
      // Ignore storage errors.
    }
  }

  function addSkip(id) {
    const key = String(id || "");
    if (!key) return;
    const values = readSkip();
    if (values.indexOf(key) < 0) {
      values.push(key);
      writeSkip(values);
    }
  }

  function removeSkip(id) {
    const key = String(id || "");
    const values = readSkip().filter((item) => item !== key);
    writeSkip(values);
  }

  function clearSkip() {
    writeSkip([]);
  }

  // -- planning ------------------------------------------------------------

  function currentWeek() {
    const active = document.querySelector("#weekbtns .this");
    if (active) {
      const value = Number(active.getAttribute("data-week"));
      if (Number.isFinite(value)) return value;
    }
    const fromUrl = Number(searchParam("week"));
    return Number.isFinite(fromUrl) ? fromUrl : 0;
  }

  function weekButtons() {
    return qsa("#weekbtns a[data-week]");
  }

  function weekIndexOf(weekNumber) {
    const target = Number(weekNumber);
    return weekButtons().findIndex(
      (node) => Number(node.getAttribute("data-week")) === target
    );
  }

  /* 计划页切周是单页操作：changeWeek(index) 只重渲染 #questionTbody，不跳转。 */
  function goToWeek(weekNumber) {
    const buttons = weekButtons();
    const index = weekIndexOf(weekNumber);
    if (index < 0) return false;
    const node = buttons[index];
    if (!node || node.classList.contains("lock")) return false;
    try {
      if (typeof globalThis.changeWeek === "function") {
        globalThis.changeWeek(index);
        return true;
      }
      node.click();
      return true;
    } catch (_) {
      return false;
    }
  }

  function weekPendingCount(week, skipped) {
    const items = Array.isArray(week && week.list) ? week.list : [];
    const skip = Array.isArray(skipped) ? skipped : [];
    return items.filter(
      (item) => skip.indexOf(String(item.id)) < 0 && Number(item.isfinish) !== 1
    ).length;
  }

  /* 当前周做完后，按周次顺序找下一个「未锁定且还有未完成练习」的周。 */
  function nextWeekWithWork(plan, afterWeek, skipped) {
    if (!Array.isArray(plan) || !plan.length) return null;
    const weeks = plan
      .map((item) => Number(item.week))
      .filter((value) => Number.isFinite(value) && value > Number(afterWeek))
      .sort((left, right) => left - right);
    for (const weekNumber of weeks) {
      const week = plan.find((item) => Number(item.week) === weekNumber);
      if (!week) continue;
      if (Number(week.isLock) === 1) continue;
      const pending = weekPendingCount(week, skipped);
      if (pending > 0) return { week: weekNumber, pending };
    }
    return null;
  }

  function readPlan() {
    try {
      const value = globalThis.weekList || (typeof weekList !== "undefined" ? weekList : null);
      if (Array.isArray(value) && value.length) return value;
    } catch (_) {
      // Fall through to the rendered table.
    }
    const rows = qsa("#questionTbody tr");
    if (!rows.length) return [];
    const week = currentWeek();
    const items = [];
    for (const row of rows) {
      const link = row.querySelector("a[href*='/plan/exercise']");
      if (!link) continue;
      const href = link.getAttribute("href") || "";
      const id = (href.match(/[?&]id=(\d+)/) || [])[1];
      if (!id) continue;
      items.push({
        id,
        week,
        isfinish: /重新练习/.test(textOf(link)) ? 1 : 0,
        typename: textOf(row.querySelector("td")),
      });
    }
    return [{ week, list: items }];
  }

  function chooseNext(plan, response) {
    if (!Array.isArray(plan) || !plan.length) return null;
    const policy = response.week_policy || "current";
    const current = currentWeek();
    const skipped = readSkip();
    let weeks = [];
    if (policy === "current") {
      weeks = [current];
    } else if (policy === "next_incomplete") {
      for (let index = current; index <= 11; index += 1) weeks.push(index);
    } else {
      weeks = plan.map((week) => Number(week.week));
    }
    for (const weekNumber of weeks) {
      const week = plan.find((item) => Number(item.week) === Number(weekNumber));
      if (!week || !Array.isArray(week.list)) continue;
      for (const item of week.list) {
        if (skipped.indexOf(String(item.id)) >= 0) continue;
        if (response.skip_finished !== false && Number(item.isfinish) === 1) continue;
        return {
          id: String(item.id),
          week: String(item.week === undefined ? weekNumber : item.week),
          typename: String(item.typename || ""),
          type: Number(item.type),
        };
      }
    }
    return null;
  }

  function navigateTo(target) {
    try {
      sessionStorage.setItem(WEEK_KEY, String(target.week));
    } catch (_) {
      // Ignore storage errors.
    }
    location.href = `/plan/exercise?id=${encodeURIComponent(target.id)}&week=${encodeURIComponent(
      target.week
    )}`;
  }

  // -- panel ---------------------------------------------------------------

  function shouldShowPanel() {
    const kind = detectPage().kind;
    return ["plan", "exercise", "analysis", "explain"].indexOf(kind) >= 0;
  }

  function ensurePanel() {
    if (document.getElementById(PANEL_ID)) return document.getElementById(PANEL_ID);
    const host = document.createElement("div");
    host.id = PANEL_ID;
    host.innerHTML = `
      <div class="foc-head">
        <span class="foc-dot"></span>
        <strong>OneClass 助手</strong>
        <button class="foc-collapse" type="button" title="收起">−</button>
      </div>
      <div class="foc-body">
        <div class="foc-status">正在连接…</div>
        <div class="foc-metrics">已填 0 处 · 完成 0 次 · 错误 0</div>
        <div class="foc-actions">
          <button class="foc-start" type="button">开始</button>
          <button class="foc-stop" type="button" disabled>停止</button>
          <button class="foc-next" type="button">下一个</button>
        </div>
        <div class="foc-note">只填写答案，不会点“完成”；请核对后自己提交。</div>
        <div class="foc-logs"></div>
      </div>`;
    const style = document.createElement("style");
    style.id = `${PANEL_ID}-style`;
    style.textContent = `
      #${PANEL_ID}{all:initial;position:fixed;z-index:2147483647;right:16px;bottom:16px;width:280px;box-sizing:border-box;border:1px solid #cfd8e6;border-radius:12px;background:#fff;color:#172033;box-shadow:0 14px 40px rgba(20,35,70,.24);font:12px/1.45 system-ui,-apple-system,"Segoe UI","Noto Sans CJK SC",sans-serif;overflow:hidden;}
      #${PANEL_ID} *{box-sizing:border-box;}
      #${PANEL_ID} .foc-head{display:flex;align-items:center;gap:6px;padding:8px 10px;background:linear-gradient(180deg,#eef5ff,#e3efff);border-bottom:1px solid #d8e6fa;user-select:none;cursor:move;touch-action:none;}
      #${PANEL_ID} .foc-head strong{font-size:12px;white-space:nowrap;}
      #${PANEL_ID} .foc-dot{width:7px;height:7px;border-radius:50%;background:#98a2b3;flex:0 0 auto;}
      #${PANEL_ID} .foc-dot.on{background:#16a34a;}
      #${PANEL_ID} .foc-dot.wait{background:#d97706;}
      #${PANEL_ID} .foc-dot.bad{background:#dc2626;}
      #${PANEL_ID} .foc-collapse{margin-left:auto;border:0;background:transparent;color:#68748a;cursor:pointer;font-size:14px;line-height:1;padding:2px 4px;}
      #${PANEL_ID} .foc-body{padding:9px 10px 10px;max-height:calc(100vh - 96px);overflow-y:auto;}
      #${PANEL_ID}.collapsed .foc-body{display:none;}
      #${PANEL_ID} .foc-status{font-size:12px;color:#172033;min-height:18px;word-break:break-word;}
      #${PANEL_ID} .foc-metrics{margin-top:4px;color:#68748a;font-size:11px;}
      #${PANEL_ID} .foc-actions{display:flex;gap:6px;margin-top:8px;}
      #${PANEL_ID} button{font:inherit;border-radius:6px;cursor:pointer;padding:5px 9px;}
      #${PANEL_ID} .foc-start{border:1px solid #2f6fed;background:#2f6fed;color:#fff;}
      #${PANEL_ID} .foc-stop,#${PANEL_ID} .foc-next{border:1px solid #cfd8e6;background:#fff;color:#172033;}
      #${PANEL_ID} button:disabled{opacity:.45;cursor:not-allowed;}
      #${PANEL_ID} .foc-note{margin-top:7px;color:#8a94a6;font-size:10px;line-height:1.4;}
      #${PANEL_ID} .foc-logs{margin-top:7px;max-height:96px;overflow:auto;display:grid;gap:3px;font-size:10px;}
      #${PANEL_ID} .foc-log-row{display:grid;grid-template-columns:50px minmax(0,1fr);gap:6px;color:#46536a;}
      #${PANEL_ID} .foc-log-time{color:#98a2b3;font-variant-numeric:tabular-nums;}
      #${PANEL_ID} .foc-log-message{overflow-wrap:anywhere;}
      #${PANEL_ID} .foc-log-row.error .foc-log-message{color:#dc2626;}
      @media (prefers-color-scheme: dark){
        #${PANEL_ID}{background:#1a2130;color:#e7edf7;border-color:#3a4760;}
        #${PANEL_ID} .foc-head{background:#202838;border-color:#2b3548;}
        #${PANEL_ID} .foc-head strong,#${PANEL_ID} .foc-status{color:#e7edf7;}
        #${PANEL_ID} .foc-stop,#${PANEL_ID} .foc-next{background:#1a2130;color:#e7edf7;border-color:#3a4760;}
      }`;
    document.documentElement.appendChild(style);
    document.documentElement.appendChild(host);
    panelHost = host;

    host.querySelector(".foc-collapse").addEventListener("click", () => {
      host.classList.toggle("collapsed");
    });
    host.querySelector(".foc-start").addEventListener("click", async (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      stoppedByUser = false;
      try {
        const result = await request("start", {}, 1);
        setStatus((result && result.message) || "已请求开始");
      } catch (error) {
        setStatus(`启动失败：${error.message || error}`);
      } finally {
        button.disabled = false;
      }
    });
    host.querySelector(".foc-stop").addEventListener("click", async () => {
      try {
        await request("stop", {}, 1);
      } catch (_) {
        // The page still stops locally.
      }
      await stopRun("已停止");
    });
    host.querySelector(".foc-next").addEventListener("click", async () => {
      try {
        await handleNext(null);
      } catch (error) {
        setStatus(`切换失败：${error.message || error}`);
      }
    });

    const head = host.querySelector(".foc-head");
    let drag = null;
    head.addEventListener("pointerdown", (event) => {
      if (event.button !== 0 || event.target.closest("button")) return;
      const rect = host.getBoundingClientRect();
      drag = { id: event.pointerId, x: event.clientX - rect.left, y: event.clientY - rect.top };
      try {
        head.setPointerCapture(event.pointerId);
      } catch (_) {
        // Ignore capture errors.
      }
      event.preventDefault();
    });
    head.addEventListener("pointermove", (event) => {
      if (!drag || event.pointerId !== drag.id) return;
      host.style.left = `${Math.max(4, Math.min(event.clientX - drag.x, window.innerWidth - (host.offsetWidth || 280) - 4))}px`;
      host.style.top = `${Math.max(4, Math.min(event.clientY - drag.y, window.innerHeight - 40))}px`;
      host.style.right = "auto";
      host.style.bottom = "auto";
    });
    const endDrag = () => {
      drag = null;
    };
    head.addEventListener("pointerup", endDrag);
    head.addEventListener("pointercancel", endDrag);

    renderPanel();
    return host;
  }

  function renderPanel() {
    const host = document.getElementById(PANEL_ID);
    if (!host) return;
    const dot = host.querySelector(".foc-dot");
    const waiting = /核对|完成|等待|上限|已提交/.test(status) && !running;
    dot.className = `foc-dot ${running ? "on" : waiting ? "wait" : ""}`;
    host.querySelector(".foc-status").textContent = status;
    host.querySelector(".foc-metrics").textContent =
      `已填 ${metrics.filled} 处 · 完成 ${metrics.exercises} 次 · 错误 ${metrics.errors}`;
    const list = host.querySelector(".foc-logs");
    list.replaceChildren();
    for (const entry of logs.slice(-6)) {
      const row = document.createElement("div");
      row.className = `foc-log-row ${entry.level || "info"}`;
      const time = document.createElement("span");
      time.className = "foc-log-time";
      time.textContent = entry.time;
      const message = document.createElement("span");
      message.className = "foc-log-message";
      message.textContent = entry.message;
      row.append(time, message);
      list.appendChild(row);
    }
    host.querySelector(".foc-start").disabled = running;
    host.querySelector(".foc-stop").disabled = !running;
  }

  function log(message, level = "info") {
    const entry = {
      time: new Date().toLocaleTimeString(),
      message: String(message || ""),
      level,
    };
    logs.push(entry);
    logs.splice(0, Math.max(0, logs.length - 12));
    renderPanel();
    void request("event", {
      agent_id: CLIENT_ID,
      type: "log",
      level,
      is_error: level === "error",
      message: entry.message,
    }).catch(() => {});
  }

  function setStatus(message) {
    status = String(message || "");
    renderPanel();
    if (status === lastStatusSent) return;
    lastStatusSent = status;
    void request("event", {
      agent_id: CLIENT_ID,
      type: "status",
      status: {
        url: location.href,
        title: document.title,
        mode: pageMode,
        running: Boolean(running),
        status,
        metrics: {
          filled: metrics.filled,
          exercises: metrics.exercises,
          errors: metrics.errors,
        },
      },
    }).catch(() => {});
  }

  // -- run state -----------------------------------------------------------

  async function stopRun(reason = "已停止") {
    if (stoppedByUser && !running) return;
    stoppedByUser = true;
    running = false;
    abortActiveRequests();
    pauseMedia();
    setStatus(reason);
    try {
      await request("event", { agent_id: CLIENT_ID, type: "stopped", message: reason }, 1);
    } catch (_) {
      // The module falls back to its own timeout.
    }
  }

  async function finish(message) {
    running = false;
    setStatus(message);
    try {
      await request("event", { agent_id: CLIENT_ID, type: "finished", message }, 1);
    } catch (_) {
      // Ignore a lost ack.
    }
  }

  async function reportError(message) {
    metrics.errors += 1;
    setStatus(`出错：${message}`);
    log(message, "error");
    try {
      await request("event", { agent_id: CLIENT_ID, type: "error", message }, 1);
    } catch (_) {
      // Ignore a lost ack.
    }
  }

  function summaryOf(answer) {
    if (answer.answers) return answer.answers.join(" ");
    return String(answer.text || "").slice(0, 500);
  }

  async function autoSubmit() {
    const done = qsa(".bottom_btn a.btn").find((element) => /完成/.test(textOf(element)));
    if (!done) throw new Error("没有找到“完成”按钮");
    setStatus("自动提交中…");
    done.click();
    await wait(600);
    const confirm =
      document.querySelector(".layui-layer-btn0") ||
      document.querySelector(".layui-layer-dialog .layui-layer-btn a");
    if (confirm) confirm.click();
    await request("event", { agent_id: CLIENT_ID, type: "submitted" }, 1).catch(() => {});
    await wait(1200);
  }

  // -- page runners --------------------------------------------------------

  async function runPlan(response, depth) {
    const level = Number(depth) || 0;
    const plan = readPlan();
    if (!plan.length) {
      await reportError("没有读到本周计划，请刷新计划页");
      return;
    }
    const target = chooseNext(plan, response);
    if (!target && response.auto_next_week !== false && level < 12) {
      const current = currentWeek();
      const next = nextWeekWithWork(plan, current, readSkip());
      if (next) {
        const from = current + 1;
        const to = next.week + 1;
        setStatus(`第 ${from} 周已没有未完成的练习，自动跳到第 ${to} 周…`);
        log(`自动跳到第 ${to} 周（还有 ${next.pending} 个未完成）`);
        await request(
          "event",
          {
            agent_id: CLIENT_ID,
            type: "week_switch",
            from_week: current,
            to_week: next.week,
            message: `跳到第 ${to} 周`,
          },
          1
        ).catch(() => {});
        if (goToWeek(next.week)) {
          await wait(700);
          if (stoppedByUser) return;
          await runPlan(response, level + 1);
          return;
        }
        log(`第 ${to} 周暂时无法切换（可能还没解锁），请在计划页手动选择`, "warn");
      }
    }
    if (!target) {
      const skipped = readSkip().length;
      const later = nextWeekWithWork(plan, currentWeek(), readSkip());
      await finish(
        skipped
          ? "当前周未完成的练习都已跳过（刷新页面可重新选择）"
          : later
            ? "当前周已完成；下一周需要手动切换（自动跳转已关闭或暂时锁定）"
            : "所有周次都没有未完成的练习了"
      );
      return;
    }
    pendingTarget = target;
    removeSkip(target.id);
    if (!response.auto_enter) {
      setStatus(`下一个：${target.typename || target.id}（点“下一个”进入）`);
      return;
    }
    setStatus(`准备进入：${target.typename || target.id}…`);
    log(`进入练习 ${target.typename || target.id}`);
    await wait(600);
    navigateTo(target);
  }

  async function runExercise(response, page) {
    const info = pageInfo();
    const kind = kindOf(info && info.type) || detectKind();
    const title = textOf(document.querySelector(".train_head .title")) ||
      String((info && info.showcontent) || "");
    if (!kind) {
      await reportError(`暂不支持这个题型（type=${info ? info.type : "未知"}）`);
      return;
    }
    const saved = readFill();
    if (saved && String(saved.id) === String(page.id) && saved.kind === kind) {
      try {
        const count = await fillTask(kind, saved);
        metrics.filled += count;
        setStatus(`已恢复上次填写的 ${count} 处答案，请核对后点击“完成”`);
        return;
      } catch (error) {
        clearFill();
        log(`恢复旧答案失败：${error.message || error}`, "error");
      }
    }
    if (Number(response.remaining) <= 0) {
      await finish("已达到本次练习上限");
      return;
    }
    setStatus("正在提取题目…");
    const task = await buildTask(kind, info, title, {
      preferTranscript: response.prefer_transcript !== false,
      allowAsr: response.asr_fallback !== false,
    });
    if (response.log_questions) {
      log(`题型 ${kind}，材料 ${task.material ? task.material.length : 0} 字`);
    }
    setStatus(`正在请模型作答：${short(title)}…`);
    const answer = await request(
      "answer",
      { agent_id: CLIENT_ID, url: location.href, task },
      2
    );
    if (stoppedByUser) return;
    const count = await fillTask(kind, answer);
    saveFill({
      id: page.id,
      kind,
      title,
      answers: answer.answers || null,
      text: answer.text || "",
      at: Date.now(),
    });
    metrics.filled += count;
    metrics.exercises += 1;
    setStatus(`已填好 ${count} 处，请核对后点击“完成”`);
    await request("event", {
      agent_id: CLIENT_ID,
      type: "filled",
      exercise_id: page.id,
      title,
      kind,
      count,
      answers: summaryOf(answer),
    }).catch(() => {});
    if (response.auto_submit) await autoSubmit();
  }

  async function runAnalysis(response, page) {
    clearFill();
    if (!response.auto_advance) {
      setStatus("已提交；可在左侧选择下一题，或点“下一个”继续");
      return;
    }
    const week = page.week || searchParam("week") || sessionStorage.getItem(WEEK_KEY) || "0";
    setStatus("已提交，正在返回计划页…");
    await wait(1200);
    location.href = `/plan/index?week=${encodeURIComponent(week)}`;
  }

  async function handleNext(response) {
    const page = detectPage();
    running = false;
    abortActiveRequests();
    pauseMedia();
    if (page.kind === "plan") {
      if (response) {
        await runPlan(response);
        return;
      }
      if (pendingTarget) {
        navigateTo(pendingTarget);
        return;
      }
      const plan = readPlan();
      const target = chooseNext(plan, { week_policy: "current", skip_finished: true });
      if (target) {
        navigateTo(target);
        return;
      }
      // 手动“下一个”也遵守自动跳周：当前周空了就切到下一个有题的周。
      const next = nextWeekWithWork(plan, currentWeek(), readSkip());
      if (next && goToWeek(next.week)) {
        setStatus(`已切到第 ${next.week + 1} 周（还有 ${next.pending} 个未完成），再点“下一个”进入`);
        return;
      }
      setStatus("当前周没有未完成的练习");
      return;
    }
    if (page.kind === "analysis") {
      const week = page.week || sessionStorage.getItem(WEEK_KEY) || "0";
      location.href = `/plan/index?week=${encodeURIComponent(week)}`;
      return;
    }
    if (page.kind === "exercise" && page.id) addSkip(page.id);
    clearFill();
    const week = page.week || sessionStorage.getItem(WEEK_KEY) || "0";
    location.href = `/plan/index?week=${encodeURIComponent(week)}`;
  }

  async function run(response) {
    const page = detectPage();
    lastHandledPage = pageKey(page);
    try {
      if (page.kind === "plan") await runPlan(response);
      else if (page.kind === "exercise") await runExercise(response, page);
      else if (page.kind === "analysis") await runAnalysis(response, page);
      else if (page.kind === "explain") setStatus("精听页面：请回到计划页开始自动练习");
      else setStatus("当前页面没有可执行的练习");
    } catch (error) {
      const message = String(error && error.message ? error.message : error);
      if (/已停止|aborted/i.test(message)) {
        setStatus("已停止");
      } else {
        await reportError(message);
      }
    } finally {
      running = false;
      renderPanel();
    }
  }

  // -- poll loop -----------------------------------------------------------

  async function pollController() {
    if (polling) return;
    polling = true;
    try {
      const page = detectPage();
      pageMode = page.kind;
      if (!document.getElementById(PANEL_ID) && shouldShowPanel()) ensurePanel();
      const response = await request(
        "poll",
        {
          client_id: CLIENT_ID,
          url: location.href,
          title: document.title,
          frame: "top",
          mode: page.kind,
          has_content: ["plan", "exercise", "analysis"].indexOf(page.kind) >= 0,
          running,
          status,
          completed: metrics.filled,
        },
        2
      );
      pollFailures = 0;
      if (response && response.revision !== lastRevision) {
        lastRevision = response.revision;
        lastHandledPage = "";
        clearSkip();
      }
      if (response && response.desired_running) stoppedByUser = false;
      if (response && response.command && response.command.action === "next") {
        await handleNext(response);
        return;
      }
      if (response && (response.stopping || response.active === false) && running) {
        await stopRun("已停止");
        return;
      }
      if (
        response &&
        response.active &&
        response.lease &&
        !running &&
        !stoppedByUser &&
        pageKey(page) !== lastHandledPage
      ) {
        running = true;
        void run(response);
      }
    } catch (error) {
      pollFailures += 1;
      if (pollFailures >= 4 && running) {
        await stopRun("已停止（本地服务已关闭）");
      }
      if (pollFailures === 1) {
        setStatus("等待 llmFWL 连接…");
      }
    } finally {
      polling = false;
    }
  }

  /* 本地调试用（CDP 探针），不参与自动化流程。 */
  globalThis.__ONECLASS__ = {
    detectPage,
    currentWeek,
    goToWeek,
    nextWeekWithWork,
    weekPendingCount,
    readPlan,
    chooseNext,
    readSkip,
    fillCloze,
    virtualDrag,
    blankText,
    buildTask,
    clozeWords,
  };

  async function boot() {
    if (shouldShowPanel()) ensurePanel();
    void pollController();
    window.setInterval(pollController, 1500);
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) void pollController();
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => void boot(), { once: true });
  } else {
    void boot();
  }
})();
