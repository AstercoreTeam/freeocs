/**
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 */

/* Main shell: navigation, page loading, header status and event polling. */
(function () {
  "use strict";

  // Bump when web/js or web/pages change so WebView drops its cached copies.
  const ASSET_VERSION = "20261218-1";

  const state = {
    bootstrap: null,
    currentPage: null,
    currentId: "",
    params: {},
    eventSeq: 0,
    eventTimer: null,
    statusTimer: null,
    loadToken: 0,
    pageDefs: {},
    loadedScripts: new Set(),
    loadedCss: new Set(),
  };

  const NAV_ICONS = {
    home: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V20a1 1 0 0 0 1 1h4v-6h4v6h4a1 1 0 0 0 1-1V9.5"/></svg>',
    apps: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg>',
    models: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3 4 7.5v9L12 21l8-4.5v-9L12 3Z"/><path d="m12 12 8-4.5"/><path d="M12 12v9"/><path d="M12 12 4 7.5"/></svg>',
    guide: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><path d="M12 17h.01"/></svg>',
    settings: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z"/></svg>',
    logs: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M8 6h13"/><path d="M8 12h13"/><path d="M8 18h13"/><path d="M3 6h.01"/><path d="M3 12h.01"/><path d="M3 18h.01"/></svg>',
    updates: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>',
    themes: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="13.5" cy="6.5" r=".5" fill="currentColor"/><circle cx="17.5" cy="10.5" r=".5" fill="currentColor"/><circle cx="8.5" cy="7.5" r=".5" fill="currentColor"/><circle cx="6.5" cy="12.5" r=".5" fill="currentColor"/><path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10c.926 0 1.648-.746 1.648-1.688 0-.437-.18-.835-.437-1.125-.29-.289-.438-.652-.438-1.125a1.64 1.64 0 0 1 1.668-1.668h1.996c3.051 0 5.555-2.503 5.555-5.554C21.965 6.012 17.461 2 12 2z"/></svg>',
    "ai-calls": '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3Z"/><path d="M5 19l1 2 2 1-2 1-1 2-1-2-2-1 2-1 1-2Z"/></svg>',
    mcp: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22v-5"/><path d="M9 8V2"/><path d="M15 8V2"/><path d="M18 8v5a4 4 0 0 1-4 4h-4a4 4 0 0 1-4-4V8Z"/></svg>',
  };

  const THEME_ICONS = {
    light: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>',
    dark: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/></svg>',
    system: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8"/><path d="M12 17v4"/></svg>',
  };

  function t(key, fallback) {
    return fallback || key;
  }

  function applyTheme(theme, pack) {
    const value = ["light", "dark", "system"].includes(theme) ? theme : "light";
    if (window.ThemeRuntime) {
      if (pack !== undefined) {
        window.ThemeRuntime.apply(value, pack);
      } else {
        window.ThemeRuntime.setMode(value);
      }
    } else {
      document.documentElement.dataset.theme = value;
    }
    if (state.bootstrap) {
      if (state.bootstrap.ui) state.bootstrap.ui.theme = value;
      if (pack !== undefined) state.bootstrap.active_theme = pack;
    }
    const button = document.getElementById("btn-theme");
    if (button) {
      const labelText = value === "dark" ? "浅色" : (value === "system" ? "跟随系统" : "深色");
      const label = button.querySelector(".btn-label");
      const icon = button.querySelector(".btn-svg");
      if (icon) icon.innerHTML = THEME_ICONS[value] || THEME_ICONS.light;
      if (label) {
        label.textContent = labelText;
      } else {
        button.textContent = labelText;
      }
    }
  }

  function renderNav(items) {
    const nav = document.getElementById("focs-nav");
    nav.innerHTML = "";
    (items || []).forEach((item) => {
      const el = document.createElement("div");
      el.className = "nav-item";
      el.dataset.page = item.id;
      el.title = item.title || "";
      el.setAttribute("role", "button");
      el.tabIndex = 0;
      el.innerHTML = `<span class="nav-icon" aria-hidden="true">${NAV_ICONS[item.id] || "•"}</span><span class="nav-text">${UI.escapeHtml(item.title)}</span>`;
      el.addEventListener("click", () => navigate(item.id));
      el.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          navigate(item.id);
        }
      });
      nav.appendChild(el);
    });
  }

  function setActiveNav(id) {
    document.querySelectorAll("#focs-nav .nav-item").forEach((item) => {
      item.classList.toggle("active", item.dataset.page === id);
    });
  }

  function renderStatus() {
    const data = state.bootstrap || {};
    const settings = data.settings || {};
    const bridge = data.bridge || {};
    const llm = settings.llm || {};
    const container = document.getElementById("global-status");
    if (!container) return;
    const chips = [];
    chips.push({
      cls: llm.configured ? "ok" : "warn",
      text: llm.configured ? `大模型 ${llm.model || ""}` : "大模型未配置",
      action: "home",
      title: llm.base_url || "点击配置大模型",
    });
    chips.push({
      cls: bridge.connected ? (bridge.stale ? "warn" : "ok") : "",
      text: bridge.stale
        ? `扩展需重新加载（${(bridge.info || {}).version || "旧版"}）`
        : bridge.connected
          ? "浏览器已连接"
          : "浏览器未连接",
      action: "guide",
      title: bridge.stale
        ? `扩展应为 ${bridge.expected_version}，请在 chrome://extensions 重新加载`
        : bridge.server || "点击查看安装指南",
    });
    container.innerHTML = chips.map((chip) => `
      <span class="status-chip ${chip.cls}" role="button" tabindex="0" data-go="${chip.action}" title="${UI.escapeHtml(chip.title)}">
        <span class="dot"></span>${UI.escapeHtml(chip.text)}
      </span>`).join("");
    container.querySelectorAll("[data-go]").forEach((el) => {
      el.addEventListener("click", () => navigate(el.dataset.go));
      el.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          navigate(el.dataset.go);
        }
      });
    });
  }

  async function refreshBridgeStatus() {
    try {
      const result = await API.call("get_bridge_status");
      if (result && result.ok && state.bootstrap) {
        state.bootstrap.bridge = result.bridge;
        renderStatus();
      }
    } catch (error) {
      console.warn("刷新浏览器状态失败", error);
    }
  }

  // Shell toggles are persisted by the backend (data/ui-state.json); the shell
  // only mirrors the last known values, so a WebView profile reset cannot
  // silently change the layout.
  const SHELL_KEYS = {
    nav: "navCollapsed",
    header: "headerHidden",
  };
  let headerBound = false;
  const uiState = { navCollapsed: false, headerHidden: false, lastSite: "" };
  let uiStateHydrated = false;

  function hydrateUiState() {
    // bootstrap arrives asynchronously, so pick it up on the first use.
    if (uiStateHydrated) return;
    const saved = (state.bootstrap && state.bootstrap.ui_state) || null;
    if (saved) Object.assign(uiState, saved);
    uiStateHydrated = Boolean(saved);
  }

  function readShellFlag(key) {
    hydrateUiState();
    return Boolean(uiState[key]);
  }

  function writeShellFlag(key, value) {
    uiState[key] = Boolean(value);
    if (typeof API === "undefined" || !API.call) return;
    API.call("update_ui_state", { [key]: Boolean(value) }).catch(() => {});
  }

  function applyShellVisibility() {
    const app = document.getElementById("focs-app");
    const restoreBar = document.getElementById("shell-restore-bar");
    const navBtn = document.getElementById("btn-toggle-nav");
    if (!app) return;
    const navCollapsed = readShellFlag(SHELL_KEYS.nav);
    const headerHidden = readShellFlag(SHELL_KEYS.header);
    app.dataset.navCollapsed = navCollapsed ? "true" : "false";
    app.dataset.headerHidden = headerHidden ? "true" : "false";
    if (restoreBar) restoreBar.hidden = !headerHidden;
    if (navBtn) {
      navBtn.setAttribute("aria-pressed", navCollapsed ? "true" : "false");
      navBtn.title = navCollapsed ? "展开侧边栏 (Ctrl+B)" : "收起侧边栏 (Ctrl+B)";
    }
  }

  function toggleNav() {
    writeShellFlag(SHELL_KEYS.nav, !readShellFlag(SHELL_KEYS.nav));
    applyShellVisibility();
  }

  function toggleHeader() {
    writeShellFlag(SHELL_KEYS.header, !readShellFlag(SHELL_KEYS.header));
    applyShellVisibility();
  }

  function bindHeader() {
    applyShellVisibility();
    if (headerBound) return;
    headerBound = true;
    const toggleNavBtn = document.getElementById("btn-toggle-nav");
    const toggleHeaderBtn = document.getElementById("btn-toggle-header");
    const restoreNavBtn = document.getElementById("btn-restore-nav");
    const restoreHeaderBtn = document.getElementById("btn-restore-header");
    if (toggleNavBtn) toggleNavBtn.addEventListener("click", toggleNav);
    if (toggleHeaderBtn) toggleHeaderBtn.addEventListener("click", toggleHeader);
    if (restoreNavBtn) restoreNavBtn.addEventListener("click", toggleNav);
    if (restoreHeaderBtn) restoreHeaderBtn.addEventListener("click", toggleHeader);
    document.addEventListener("keydown", (event) => {
      if ((event.ctrlKey || event.metaKey) && !event.shiftKey && !event.altKey && event.key.toLowerCase() === "b") {
        const tag = (event.target && event.target.tagName) || "";
        if (["INPUT", "TEXTAREA", "SELECT"].includes(tag)) return;
        event.preventDefault();
        toggleNav();
      }
    });
    document.getElementById("btn-settings").addEventListener("click", () => navigate("settings"));
    document.getElementById("btn-theme").addEventListener("click", async () => {
      const current = document.documentElement.dataset.theme;
      const next = current === "dark" ? "light" : "dark";
      applyTheme(next);
      try {
        await API.must("save_settings", "ui", { theme: next });
        if (state.bootstrap) state.bootstrap.ui.theme = next;
      } catch (error) {
        UI.toast(error.message || "主题保存失败", "error");
      }
    });
    document.getElementById("btn-about").addEventListener("click", async () => {
      const info = (state.bootstrap && state.bootstrap.app) || {};
      await UI.modal({
        title: "关于 llmFWL",
        subtitle: "老实刷课，很枯燥吧",
        image: "assets/onboarding-hero.jpg",
        message: `版本：${info.version || "?"}\n平台：${info.platform || "?"}\nPython：${info.python || "?"}\n数据目录：${info.data_dir || "?"}\n设置目录：${info.config_dir || "?"}\n\nCopyright 2026 AstercoreTeam\n作者：\nqincnd <qincnd@qq.com>\nXueZicheng <xuezicheng842@outlook.com>\n\n许可：GNU Affero General Public License v3.0 only\nhttps://spdx.org/licenses/AGPL-3.0-only.html\n\n本地优先 · 插件化`,
        confirmText: "知道了",
        cancelText: "关闭",
      });
    });
  }

  function loadScript(src) {
    if (state.loadedScripts.has(src)) return Promise.resolve();
    return new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = src;
      script.charset = "utf-8";
      script.onload = () => {
        state.loadedScripts.add(src);
        resolve();
      };
      script.onerror = () => reject(new Error(`脚本加载失败：${src}`));
      document.body.appendChild(script);
    });
  }

  function loadCss(href) {
    if (state.loadedCss.has(href)) return;
    state.loadedCss.add(href);
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = href;
    document.head.appendChild(link);
  }

  async function loadPage(id, params) {
    const token = ++state.loadToken;
    if (state.currentPage && typeof state.currentPage.destroy === "function") {
      try { state.currentPage.destroy(); } catch (error) { console.warn(error); }
    }
    state.currentPage = null;
    state.currentId = id;
    state.params = params || {};
    setActiveNav(id === "module" ? "apps" : id);

    const content = document.getElementById("page-content");
    content.innerHTML = '<div class="page-loading"><span class="spinner"></span> 正在加载…</div>';
    try {
      const assetVersion = ASSET_VERSION;
      await loadScript(`pages/${id}/page.js?v=${assetVersion}`);
      loadCss(`pages/${id}/page.css?v=${assetVersion}`);
      const response = await fetch(`pages/${id}/index.html`, { cache: "no-store" });
      if (!response.ok) throw new Error(`页面不存在：pages/${id}/index.html`);
      const html = await response.text();
      if (token !== state.loadToken) return;
      content.innerHTML = html;
      const definition = state.pageDefs[id];
      if (!definition) throw new Error(`页面未注册：${id}`);
      if (typeof definition.init === "function") {
        const instance = await definition.init(state.params, content);
        if (token !== state.loadToken) {
          if (instance && typeof instance.destroy === "function") instance.destroy();
          return;
        }
        state.currentPage = instance || definition;
      } else {
        state.currentPage = definition;
      }
    } catch (error) {
      console.error(error);
      content.innerHTML = `<div class="focs-page"><div class="card">${UI.empty(error.message || "页面加载失败", "!")}</div></div>`;
    }
  }

  function parseHash() {
    const raw = (location.hash || "").replace(/^#\/?/, "");
    if (!raw) return null;
    const parts = raw.split("/").filter(Boolean);
    if (!parts.length) return null;
    if (parts[0] === "module" && parts[1]) {
      return { id: "module", params: { id: decodeURIComponent(parts[1]) } };
    }
    if (parts[0] === "settings" && parts[1]) {
      return { id: "settings", params: { section: decodeURIComponent(parts[1]) } };
    }
    if (parts[0] === "models" && parts[1]) {
      return { id: "models", params: { highlight: decodeURIComponent(parts[1]) } };
    }
    if (parts[0] === "themes" && parts[1]) {
      return { id: "themes", params: { tab: decodeURIComponent(parts[1]) } };
    }
    const known = ["home", "apps", "models", "guide", "updates", "themes", "settings", "logs", "ai-calls", "mcp"];
    if (known.includes(parts[0])) return { id: parts[0], params: {} };
    return null;
  }

  function navigate(id, params = {}) {
    const nextParams = params || {};
    let hash = `#/${id}`;
    if (id === "module" && nextParams.id) {
      hash = `#/module/${encodeURIComponent(nextParams.id)}`;
    } else if (id === "settings" && nextParams.section) {
      hash = `#/settings/${encodeURIComponent(nextParams.section)}`;
    } else if (id === "models" && nextParams.highlight) {
      hash = `#/models/${encodeURIComponent(nextParams.highlight)}`;
    } else if (id === "themes" && nextParams.tab) {
      hash = `#/themes/${encodeURIComponent(nextParams.tab)}`;
    }
    if (location.hash === hash) {
      loadPage(id, nextParams);
      return;
    }
    location.hash = hash;
    // hashchange will trigger loadPage
  }

  function showLicenseGate() {
    const gate = document.getElementById("license-gate");
    const check = document.getElementById("license-check");
    const accept = document.getElementById("license-accept");
    const decline = document.getElementById("license-decline");
    const doc = document.getElementById("license-doc");
    if (!gate || !check || !accept || !decline) return;
    gate.hidden = false;
    // Never inherit browser form restoration from a previous launch.
    check.checked = false;
    accept.disabled = true;
    check.addEventListener("change", () => {
      accept.disabled = !check.checked;
    });

    const scrollBox = doc ? doc.querySelector(".license-doc-inner") : null;
    const docBody = document.getElementById("license-doc-body");
    let docLoaded = false;
    const openDoc = () => {
      if (!doc) return;
      doc.hidden = false;
      gate.classList.add("show-doc");
      if (scrollBox) scrollBox.scrollTop = 0;
      if (!docLoaded && docBody && window.LegalDoc) {
        docLoaded = true;
        void window.LegalDoc.mount(docBody, { title: false });
      }
      const close = document.getElementById("license-doc-close");
      if (close) close.focus();
    };
    const closeDoc = () => {
      if (!doc) return;
      doc.hidden = true;
      gate.classList.remove("show-doc");
    };
    const agreeDoc = () => {
      check.checked = true;
      accept.disabled = false;
      closeDoc();
      accept.focus();
    };
    const openButton = document.getElementById("license-open-doc");
    if (openButton) openButton.addEventListener("click", openDoc);
    const closeButton = document.getElementById("license-doc-close");
    if (closeButton) closeButton.addEventListener("click", closeDoc);
    const backButton = document.getElementById("license-doc-back");
    if (backButton) backButton.addEventListener("click", closeDoc);
    const agreeButton = document.getElementById("license-doc-agree");
    if (agreeButton) agreeButton.addEventListener("click", agreeDoc);
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && doc && !doc.hidden) closeDoc();
    });

    accept.addEventListener("click", async () => {
      if (!check.checked) return;
      try {
        await API.must("accept_license");
        gate.hidden = true;
        await boot();
      } catch (error) {
        UI.toast(error.message || "无法保存协议同意状态", "error");
      }
    });
    decline.addEventListener("click", async () => {
      try {
        await API.call("decline_license");
      } catch (_) {
        // Closing the window below is the final fallback.
      }
      try { window.close(); } catch (_) { /* ignore */ }
    });
  }

  async function boot() {
    try {
      const result = await API.call("get_bootstrap");
      if (!result || result.ok !== true) {
        throw new Error((result && result.error) || "无法读取启动信息");
      }
      state.bootstrap = result;
      state.eventSeq = result.last_seq || 0;
      if (result.license && result.license.required) {
        showLicenseGate();
        return;
      }
      if (result.onboarding && result.onboarding.required && window.Onboarding) {
        window.Onboarding.show(boot);
        return;
      }
      applyTheme((result.ui && result.ui.theme) || "light", result.active_theme || null);
      renderNav(result.nav || []);
      bindHeader();
      renderStatus();

      const route = parseHash();
      const startPage = (result.ui && result.ui.start_page) || "home";
      if (route) {
        await loadPage(route.id, route.params);
      } else {
        await loadPage(["home", "apps", "models", "guide"].includes(startPage) ? startPage : "home", {});
      }
      startEventPolling();
      state.statusTimer = window.setInterval(refreshBridgeStatus, 8000);
    } catch (error) {
      console.error(error);
      document.getElementById("page-content").innerHTML = `
        <div class="focs-page"><div class="card">
          <h1 class="page-title">启动失败</h1>
          <p class="page-subtitle">${UI.escapeHtml(error.message || String(error))}</p>
          <p class="form-help"><a href="javascript:location.reload();">请点击F5来刷新页面，或者直接点击这句话来刷新页面，一般就没问题了。</a>请查看终端日志，或重新启动应用。</p>
        </div></div>`;
    }
  }

  function startEventPolling() {
    if (state.eventTimer) window.clearInterval(state.eventTimer);
    state.eventTimer = window.setInterval(async () => {
      if (document.hidden) return;
      try {
        const result = await API.call("get_events", state.eventSeq, 200);
        if (!result || result.ok !== true) return;
        state.eventSeq = result.last_seq || state.eventSeq;
        const events = result.events || [];
        if (events.length) {
          document.dispatchEvent(new CustomEvent("focs:events", { detail: events }));
        }
      } catch (error) {
        console.warn("事件轮询失败", error);
      }
    }, 900);
  }

  window.addEventListener("hashchange", () => {
    const route = parseHash();
    if (route) loadPage(route.id, route.params);
  });

  window.definePage = function (id, definition) {
    state.pageDefs[id] = definition;
  };

  window.App = {
    navigate,
    applyTheme,
    loadScript,
    assetVersion: ASSET_VERSION,
    toast: UI.toast,
    get params() { return state.params; },
    get bootstrap() { return state.bootstrap; },
    get currentId() { return state.currentId; },
    reloadBootstrap: async () => {
      const result = await API.call("get_bootstrap");
      if (result && result.ok) {
        state.bootstrap = result;
        renderStatus();
      }
      return result;
    },
    refreshStatus: renderStatus,
    formatTime: UI.formatTime,
    escape: UI.escapeHtml,
    openPath: (path) => API.must("open_path", path),
    openExternal: (url) => API.must("open_external", url),
  };

  let bootStarted = false;
  function startApp() {
    if (bootStarted) return;
    if (!window.pywebview || !window.pywebview.api) return;
    bootStarted = true;
    boot();
  }
  if (window.pywebview && window.pywebview.api) {
    startApp();
  } else {
    window.addEventListener("pywebviewready", startApp, { once: true });
    const poll = window.setInterval(() => {
      if (window.pywebview && window.pywebview.api) {
        window.clearInterval(poll);
        startApp();
      }
    }, 100);
  }
})();
