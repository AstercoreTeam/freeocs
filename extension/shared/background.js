/**
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 */

/* llmFWL browser bridge - background service worker / event page. */
const ext = globalThis.browser || globalThis.chrome;
const VERSION = "0.2.5";
const CLIENT_HEADER = "X-FreeOCS-Client";
const CLIENT_VALUE = "browser-bridge";
const DEFAULT_PORT = 8765;

let config = { port: DEFAULT_PORT, enabled: true };
let polling = false;
let lastError = "";
let targetTabId = null;

// 在 u校园页面脚本之前注入虚拟麦克风垫片（MAIN world）。
try {
  if (ext.scripting && typeof ext.scripting.registerContentScripts === "function") {
    ext.scripting
      .registerContentScripts([
        {
          id: "freeocs-virtual-mic",
          matches: ["*://ucontent.unipus.cn/*", "*://ucloud.unipus.cn/*"],
          js: ["mic-shim.js"],
          runAt: "document_start",
          world: "MAIN",
        },
      ])
      .catch(() => {});
  }
} catch (error) {
  // 已注册或浏览器不支持时忽略。
}

function baseUrl() {
  return `http://127.0.0.1:${config.port}`;
}

function clientHeaders(extra) {
  return Object.assign(
    { [CLIENT_HEADER]: CLIENT_VALUE, "X-FreeOCS-Extension-Version": VERSION },
    extra || {}
  );
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function arrayBufferToBase64(buffer) {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  const chunk = 0x8000;
  for (let index = 0; index < bytes.length; index += chunk) {
    binary += String.fromCharCode.apply(null, bytes.subarray(index, index + chunk));
  }
  return btoa(binary);
}

function browserName() {
  const ua = navigator.userAgent || "";
  if (/Firefox\//.test(ua)) return "firefox";
  if (/Edg\//.test(ua)) return "edge";
  if (/Chrome\//.test(ua)) return "chrome";
  return "unknown";
}

async function loadConfig() {
  try {
    const stored = await ext.storage.local.get({ port: DEFAULT_PORT, enabled: true });
    config.port = Number(stored.port) || DEFAULT_PORT;
    config.enabled = stored.enabled !== false;
  } catch (error) {
    console.warn("[llmFWL] storage unavailable", error);
  }
}

async function register() {
  try {
    const response = await fetch(`${baseUrl()}/extension/register`, {
      method: "POST",
      headers: clientHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({
        browser: browserName(),
        version: VERSION,
        extension_id: ext.runtime.id || "",
        user_agent: navigator.userAgent,
      }),
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    lastError = "";
  } catch (error) {
    lastError = String(error && error.message ? error.message : error);
  }
}

function isHttpTab(tab) {
  return Boolean(tab && tab.id && /^https?:/i.test(tab.url || ""));
}

async function getTargetTab() {
  if (targetTabId !== null) {
    try {
      const existing = await ext.tabs.get(targetTabId);
      if (isHttpTab(existing)) return existing;
    } catch (error) {
      /* target tab closed */
    }
    targetTabId = null;
  }
  // Look at active tabs in *all* windows, not just the window the extension
  // background page happens to be associated with.
  const activeTabs = (await ext.tabs.query({ active: true })).filter(isHttpTab);
  if (activeTabs.length) {
    activeTabs.sort((left, right) => (right.lastAccessed || 0) - (left.lastAccessed || 0));
    targetTabId = activeTabs[0].id;
    return activeTabs[0];
  }
  const allTabs = (await ext.tabs.query({})).filter(isHttpTab);
  if (!allTabs.length) throw new Error("没有可操作的 http(s) 标签页");
  targetTabId = allTabs[0].id;
  return allTabs[0];
}

async function sendToTab(tabId, message) {
  try {
    return await ext.tabs.sendMessage(tabId, message);
  } catch (error) {
    // Content script may not be injected yet (e.g. extension loaded after page).
    try {
      await ext.scripting.executeScript({ target: { tabId }, files: ["content.js"] });
    } catch (injectError) {
      throw new Error(`无法注入 content script：${injectError.message || injectError}`);
    }
    return await ext.tabs.sendMessage(tabId, message);
  }
}

function captureTab(windowId) {
  return new Promise((resolve, reject) => {
    let settled = false;
    const done = (value, error) => {
      if (settled) return;
      settled = true;
      if (error) reject(error);
      else resolve(value);
    };
    try {
      const maybe = ext.tabs.captureVisibleTab(windowId, { format: "png" }, (data) => {
        const error = ext.runtime.lastError;
        done(data, error ? new Error(error.message || "截图失败") : null);
      });
      if (maybe && typeof maybe.then === "function") {
        maybe.then((data) => done(data)).catch((error) => done(null, error));
      }
    } catch (error) {
      done(null, error);
    }
  });
}

async function fetchAsBase64(url, options) {
  const response = await fetch(url, options);
  const buffer = await response.arrayBuffer();
  let binary = "";
  const bytes = new Uint8Array(buffer);
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return {
    status: response.status,
    headers: Object.fromEntries(response.headers.entries()),
    body_base64: btoa(binary),
  };
}

async function dispatch(task) {
  const action = task.action;
  const args = task.args || {};
  if (action === "dom.call") {
    const tab = await getTargetTab();
    const result = await sendToTab(tab.id, {
      type: "freeocs:dom",
      method: args.method,
      args: args.args || [],
    });
    if (result && result.error) throw new Error(result.error);
    return result ? result.result : null;
  }
  if (action === "page.info") {
    const tab = await getTargetTab();
    let info = {};
    try {
      const result = await sendToTab(tab.id, { type: "freeocs:dom", method: "getPageInfo", args: [] });
      info = (result && result.result) || {};
    } catch (error) {
      info = { error: String(error.message || error) };
    }
    return Object.assign({ id: tab.id, url: tab.url, title: tab.title, active: Boolean(tab.active), target: true }, info);
  }
  if (action === "page.navigate") {
    const tab = await getTargetTab();
    if (!args.url || !/^https?:/i.test(args.url)) throw new Error("只允许 http(s) 导航");
    await ext.tabs.update(tab.id, { url: args.url });
    return { ok: true, url: args.url };
  }
  if (action === "tabs.list") {
    const tabs = await ext.tabs.query({});
    return tabs.map((tab) => ({
      id: tab.id,
      url: tab.url || "",
      title: tab.title || "",
      active: Boolean(tab.active),
      target: tab.id === targetTabId,
      windowId: tab.windowId,
    }));
  }
  if (action === "tabs.activate") {
    const pattern = String(args.url_pattern || "");
    if (!pattern) throw new Error("缺少 url_pattern");
    const tabs = await ext.tabs.query({});
    const tab = tabs.find((item) => (item.url || "").includes(pattern) || (item.title || "").includes(pattern));
    if (!tab) throw new Error(`未找到匹配标签页：${pattern}`);
    await ext.tabs.update(tab.id, { active: true });
    targetTabId = tab.id;
    if (tab.windowId) {
      try { await ext.windows.update(tab.windowId, { focused: true }); } catch (error) { /* ignore */ }
    }
    return { ok: true, tab: { id: tab.id, url: tab.url, title: tab.title, target: true } };
  }
  if (action === "tabs.target") {
    const tabId = args.tab_id;
    if (tabId === undefined || tabId === null || tabId === "") throw new Error("缺少 tab_id");
    let tab;
    try {
      tab = await ext.tabs.get(Number(tabId));
    } catch (error) {
      throw new Error(`标签页不存在：${tabId}`);
    }
    if (!isHttpTab(tab)) throw new Error("目标标签页不是 http(s) 页面");
    targetTabId = tab.id;
    return { ok: true, tab: { id: tab.id, url: tab.url, title: tab.title, target: true } };
  }
  if (action === "agent.eval") {
    const tab = await getTargetTab();
    const result = await sendToTab(tab.id, { type: "freeocs:eval", code: String(args.code || "") });
    if (result && result.error) throw new Error(result.error);
    return result ? result.result : null;
  }
  if (action === "fetch") {
    if (!args.url || !/^https?:/i.test(args.url)) throw new Error("只允许 http(s) 下载");
    return await fetchAsBase64(args.url, {
      method: args.method || "GET",
      headers: args.headers || {},
    });
  }
  if (action === "screenshot") {
    const tab = await getTargetTab();
    try { await ext.tabs.update(tab.id, { active: true }); } catch (error) { /* ignore */ }
    await sleep(200);
    const dataUrl = await captureTab(tab.windowId);
    return { data_url: dataUrl, tab_id: tab.id };
  }
  if (action === "ping") {
    return { ok: true, version: VERSION };
  }
  throw new Error(`未知动作：${action}`);
}

async function pollLoop() {
  if (polling) return;
  polling = true;
  while (config.enabled) {
    try {
      const response = await fetch(`${baseUrl()}/extension/poll?timeout=25`, {
        headers: clientHeaders(),
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const task = await response.json();
      if (!task || !task.id) continue;
      let payload;
      try {
        payload = { id: task.id, ok: true, result: await dispatch(task) };
      } catch (error) {
        payload = { id: task.id, ok: false, error: String(error && error.message ? error.message : error) };
      }
      await fetch(`${baseUrl()}/extension/result`, {
        method: "POST",
        headers: clientHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(payload),
      });
    } catch (error) {
      lastError = String(error && error.message ? error.message : error);
      await sleep(2000);
    }
  }
  polling = false;
}

async function handleMessage(message, sender) {
  if (!message || typeof message !== "object") return null;
  if (message.type === "freeocs:get-agents") {
    try {
      const url = encodeURIComponent(message.url || (sender.tab && sender.tab.url) || "");
      const token = encodeURIComponent(message.token || "");
      const response = await fetch(`${baseUrl()}/extension/agents?url=${url}&token=${token}`, {
        headers: clientHeaders(),
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return await response.json();
    } catch (error) {
      return { agents: [], error: String(error && error.message ? error.message : error) };
    }
  }
  if (message.type === "freeocs:media") {
    const url = String(message.url || "");
    if (!/^https?:\/\//i.test(url)) {
      return { ok: false, error: "只支持 http(s) 媒体地址" };
    }
    try {
      // Extension fetches carry the browser's cookies for the media host,
      // which the local server download cannot provide.
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 30000);
      let response;
      try {
        response = await fetch(url, {
          credentials: "include",
          cache: "no-store",
          redirect: "follow",
          signal: controller.signal,
        });
      } finally {
        clearTimeout(timer);
      }
      if (!response.ok) {
        return { ok: false, error: `HTTP ${response.status}`, status: response.status };
      }
      const buffer = await response.arrayBuffer();
      if (!buffer.byteLength) {
        return { ok: false, error: "媒体内容为空" };
      }
      if (buffer.byteLength > 60 * 1024 * 1024) {
        return { ok: false, error: "媒体文件过大（超过 60 MB）" };
      }
      return {
        ok: true,
        result: {
          base64: arrayBufferToBase64(buffer),
          mime: response.headers.get("content-type") || "",
          bytes: buffer.byteLength,
        },
      };
    } catch (error) {
      return { ok: false, error: String(error && error.message ? error.message : error) };
    }
  }
  if (message.type === "freeocs:api") {
    const path = String(message.path || "");
    if (!path.startsWith("/api/module/")) {
      return { ok: false, error: "只允许访问模块接口" };
    }
    const pageUrl = String(message.pageUrl || (sender.tab && sender.tab.url) || "");
    let origin = "";
    try { origin = new URL(pageUrl).origin; } catch (error) { origin = ""; }
    try {
      const response = await fetch(`${baseUrl()}${path}`, {
        method: message.method || "POST",
        headers: clientHeaders({
          "Content-Type": "application/json",
          "X-FreeOCS-Page-URL": pageUrl,
          "X-FreeOCS-Page-Origin": origin,
          "X-FreeOCS-Tab-Id": sender.tab && sender.tab.id != null ? String(sender.tab.id) : "",
          "X-FreeOCS-Opener-Tab-Id":
            sender.tab && sender.tab.openerTabId != null ? String(sender.tab.openerTabId) : "",
        }),
        body: JSON.stringify(message.body || {}),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        return { ok: false, error: (data && data.error) || `HTTP ${response.status}` };
      }
      return data;
    } catch (error) {
      return { ok: false, error: String(error && error.message ? error.message : error) };
    }
  }
  if (message.type === "freeocs:inject-mic-shim") {
    const tabId = sender.tab && sender.tab.id;
    if (tabId == null) return { ok: false, error: "缺少目标标签页" };
    try {
      await ext.scripting.executeScript({
        target: { tabId, allFrames: true },
        world: "MAIN",
        files: ["mic-shim.js"],
      });
      return { ok: true };
    } catch (error) {
      return { ok: false, error: String(error && error.message ? error.message : error) };
    }
  }
  if (message.type === "freeocs:inject-agent") {
    const tabId = sender.tab && sender.tab.id;
    const frameId = typeof sender.frameId === "number" ? sender.frameId : 0;
    if (tabId == null) return { ok: false, error: "缺少目标标签页" };
    try {
      const response = await fetch(String(message.url || ""));
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const code = await response.text();
      if (!code) throw new Error("Agent 脚本为空");
      // MAIN-world injection bypasses a strict page CSP (Firefox 128+ /
      // Chromium 95+), unlike a <script src> element the page can block.
      const run = (target) =>
        ext.scripting.executeScript({
          target,
          world: "MAIN",
          func: (source) => {
            (0, eval)(source);
          },
          args: [code],
        });
      try {
        await run({ tabId, frameIds: [frameId] });
      } catch (error) {
        // Browsers without frameIds support: the agent only runs in the top
        // frame, so retry there.
        await run({ tabId });
      }
      return { ok: true };
    } catch (error) {
      return { ok: false, error: String(error && error.message ? error.message : error) };
    }
  }
  if (message.type === "freeocs:log") {
    try {
      await fetch(`${baseUrl()}/extension/log`, {
        method: "POST",
        headers: clientHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({
          message: String(message.message || ""),
          level: message.level || "info",
          page_url: (sender.tab && sender.tab.url) || "",
        }),
      });
    } catch (error) {
      /* logging must never break the page */
    }
    return { ok: true };
  }
  if (message.type === "freeocs:status") {
    return { ok: true, config, lastError, version: VERSION, browser: browserName() };
  }
  return null;
}

ext.runtime.onMessage.addListener((message, sender, sendResponse) => {
  const promise = handleMessage(message, sender);
  if (!promise) return false;
  promise.then((result) => sendResponse(result)).catch((error) => sendResponse({ ok: false, error: String(error) }));
  return true;
});

ext.runtime.onInstalled.addListener(() => {
  register();
  pollLoop();
});
ext.runtime.onStartup.addListener(() => {
  register();
  pollLoop();
});
ext.storage.onChanged.addListener((changes, area) => {
  if (area !== "local") return;
  if (changes.port) config.port = Number(changes.port.newValue) || DEFAULT_PORT;
  if (changes.enabled) config.enabled = changes.enabled.newValue !== false;
  if (config.enabled) pollLoop();
});

(async function start() {
  await loadConfig();
  await register();
  pollLoop();
})();
