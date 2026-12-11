/**
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 */

/* 彩蛋集合。
 *
 * 目前只有一个：首页那句标签每次打开都换一句，点左上角 logo 也能再换一句。
 * 以后要加新彩蛋，调用 EasterEggs.register("id", (egg) => { ... }) 即可，
 * egg 提供 onLogoClick / pick / toast 等小工具，不用再改这个文件的其它部分。
 */
(function () {
  "use strict";

  /* 首页标签的候选句子：轻松一点，别太说教。 */
  const HOME_LINES = [
    "挑个想刷的网站点“开始”，剩下的交给专用浏览器自动搞定。",
    "《学海挂机录》云：“古之学者为己，今之学者为学分。夫水课之漫漫，若无外物代劳，何以腾身而赴图书馆、潜心于真学问？故君子善假于器也——挂机非惰，乃集中精力办大事耳。”",
    "const int FAITH_IN_GPA = 4;",
    "Everything is a file, and every video is an MP4 waiting to be skipped.",
    "滚木彩蛋",
    "",
  ];

  const DEFAULT_LINE = HOME_LINES[0];
  const SUBTITLE_MARK = "home-subtitle";

  const state = {
    started: false,
    lastLine: "",
    eggs: [],
    logoHandlers: [],
    observer: null,
    syncTimer: 0,
  };

  function pick(exclude) {
    const pool = exclude ? HOME_LINES.filter((line) => line !== exclude) : HOME_LINES;
    const list = pool.length ? pool : HOME_LINES;
    return list[Math.floor(Math.random() * list.length)];
  }

  function prefersReducedMotion() {
    return window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  function isHome() {
    return Boolean(window.App && window.App.currentId === "home");
  }

  /* 只认首页的标签，别的页面不碰。 */
  function homeSubtitle() {
    if (!isHome()) return null;
    const content = document.getElementById("page-content");
    if (!content) return null;
    const home = content.querySelector("#home-root");
    if (!home) return null;
    return home.querySelector(".page-subtitle");
  }

  function paint(text, animate) {
    const node = homeSubtitle();
    if (!node) return false;
    node.textContent = text;
    node.dataset.egg = SUBTITLE_MARK;
    if (animate && !prefersReducedMotion()) {
      node.classList.remove("egg-flash");
      void node.offsetWidth; // 连续点击时也能重放动画
      node.classList.add("egg-flash");
      window.setTimeout(() => node.classList.remove("egg-flash"), 700);
    }
    state.lastLine = text;
    return true;
  }

  function sync() {
    const node = homeSubtitle();
    if (!node) return;
    if (node.dataset.egg === SUBTITLE_MARK) return;
    paint(pick(state.lastLine), false);
  }

  function reroll() {
    const line = pick(state.lastLine);
    return paint(line, true) ? line : "";
  }

  function toast(message) {
    if (window.UI && typeof window.UI.toast === "function") {
      window.UI.toast(message, "", 2600);
    }
  }

  function onLogoClick(handler) {
    if (typeof handler === "function") state.logoHandlers.push(handler);
  }

  function runEgg(egg) {
    try {
      egg.start(api);
    } catch (error) {
      console.warn(`[彩蛋] ${egg.id} 初始化失败`, error);
    }
  }

  function register(id, factory) {
    if (typeof id !== "string" || typeof factory !== "function") return;
    if (state.eggs.some((item) => item.id === id)) return;
    const egg = { id, start: factory };
    state.eggs.push(egg);
    if (state.started) runEgg(egg);
  }

  function bindLogo() {
    const logo = document.querySelector(".focs-logo");
    if (!logo) return;
    logo.classList.add("egg-clickable");
    logo.title = "点我换一句";
    logo.addEventListener("click", (event) => {
      event.preventDefault();
      const line = reroll();
      if (!line) {
        // 不在首页：没有标签可换，用一条提示顶上，别让人以为点了没反应。
        toast(pick(state.lastLine));
      }
      state.logoHandlers.forEach((handler) => {
        try {
          handler(line);
        } catch (error) {
          console.warn("[彩蛋] logo 回调失败", error);
        }
      });
    });
  }

  function watchPages() {
    const content = document.getElementById("page-content");
    if (!content || typeof MutationObserver !== "function") return;
    state.observer = new MutationObserver(() => {
      window.clearTimeout(state.syncTimer);
      state.syncTimer = window.setTimeout(sync, 20);
    });
    // 页面切换只替换 #page-content 的直接子节点，不用监听整棵子树（首页日志每秒都会变）。
    state.observer.observe(content, { childList: true });
  }

  function start() {
    if (state.started) return;
    state.started = true;
    bindLogo();
    watchPages();
    state.eggs.forEach(runEgg);
    sync();
  }

  const api = {
    DEFAULT_LINE,
    lines: HOME_LINES.slice(),
    pick,
    reroll,
    onLogoClick,
    register,
    toast,
  };

  window.EasterEggs = api;

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start, { once: true });
  } else {
    start();
  }

  // 彩蛋 1：2.5 秒内连点左上角 Logo 7 次触发成就与旋转动画
  register("logo-combo", (egg) => {
    let count = 0;
    let resetTimer = 0;
    egg.onLogoClick(() => {
      count += 1;
      window.clearTimeout(resetTimer);
      resetTimer = window.setTimeout(() => { count = 0; }, 2500);
      if (count < 7) return;
      count = 0;
      const logo = document.querySelector(".focs-logo");
      if (logo && !prefersReducedMotion()) {
        logo.classList.remove("egg-spin");
        void logo.offsetWidth;
        logo.classList.add("egg-spin");
        window.setTimeout(() => logo.classList.remove("egg-spin"), 850);
      }
      egg.toast("🎉 隐藏成就「水课终结者」：连点 7 次 Logo，今天也要摸鱼快乐！");
    });
  });

  // 彩蛋 2：Konami 秘籍（↑↑↓↓←→←→BA）触发短时流光特效
  register("konami-code", (egg) => {
    const seq = [
      "ArrowUp", "ArrowUp", "ArrowDown", "ArrowDown",
      "ArrowLeft", "ArrowRight", "ArrowLeft", "ArrowRight",
      "b", "a",
    ];
    let pos = 0;
    let glowTimer = 0;
    document.addEventListener("keydown", (event) => {
      const target = event.target;
      if (target && /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName)) return;
      const key = event.key.length === 1 ? event.key.toLowerCase() : event.key;
      if (key === seq[pos]) {
        pos += 1;
        if (pos === seq.length) {
          pos = 0;
          const app = document.getElementById("focs-app");
          if (app) {
            app.classList.add("egg-konami");
            window.clearTimeout(glowTimer);
            glowTimer = window.setTimeout(() => app.classList.remove("egg-konami"), 3500);
          }
          egg.toast("🎮 上上下下左右左右BA！学分 +999，Bug -1（仅精神层面）");
        }
      } else {
        pos = key === seq[0] ? 1 : 0;
      }
    });
  });
})();
