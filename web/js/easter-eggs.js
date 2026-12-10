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
    "课要刷，人也要在。",
    "别让自动化替你上完大学。",
    "今天的进度，明天的底气。",
    "视频在跑，笔记在长。",
    "让机器做重复的事，你去做有意思的事。",
    "作业是自己写的，那才叫作业。",
    "刷课一时爽，期末火葬场——所以还是听两句。",
    "抬头看看窗外，比刷完一门课重要。",
    "进度条不会骗人，GPA 也不会。",
    "点一下 logo，换一句，不换学习态度。",
    "后台在跑，前台在学。",
    "这个按钮不能替你考试，只能替你省时间。",
    "今天该做的事，做完了吗？",
    "别把学校的规定当 bug。",
    "交作业之前，先自己读一遍。",
    "机器负责重复，你负责理解。",
    "刷完记得复盘，不然等于没刷。",
    "困了就睡，学不进去别硬撑。",
    "课表是自己的，生活也是。",
    "用工具，别被工具用。",
    "认真听的那十分钟，抵得过后台跑一整天。",
    "先完成，再完美。",
    "把省下来的时间，拿去做点真正想做的事。",
    "系统在帮你搬砖，脑子还得自己动。",
    "别问刷完了吗，问你学会了吗。",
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
        return;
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
})();
