/**
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 */

(function () {
  "use strict";

  const moduleId = new URLSearchParams(location.search).get("module") || "";
  const $ = (selector) => document.querySelector(selector);
  const state = {
    module: null,
    section: null,
    sectionId: "",
    values: {},
    lastSeq: 0,
    events: [],
    pollTimer: 0,
    logTimer: 0,
  };

  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function apiReady() {
    return Boolean(window.pywebview && window.pywebview.api);
  }

  function waitForApi(timeoutMs = 12000) {
    const started = Date.now();
    return new Promise((resolve, reject) => {
      const tick = () => {
        if (apiReady()) return resolve(window.pywebview.api);
        if (Date.now() - started > timeoutMs) return reject(new Error("pywebview 接口未就绪"));
        window.setTimeout(tick, 80);
      };
      window.addEventListener("pywebviewready", () => resolve(window.pywebview.api), { once: true });
      tick();
    });
  }

  async function call(method, ...args) {
    const api = window.pywebview && window.pywebview.api;
    if (!api || typeof api[method] !== "function") {
      throw new Error(`接口不可用：${method}`);
    }
    const result = await api[method](...args);
    if (!result || result.ok === false) {
      throw new Error((result && result.error) || `请求失败：${method}`);
    }
    return result;
  }

  function levelText(level) {
    return { info: "信息", warn: "警告", error: "错误", success: "成功", debug: "调试" }[level] || level || "信息";
  }

  function statusText(moduleState) {
    if (moduleState && moduleState.running) return "运行中";
    if (moduleState && moduleState.state === "waiting") return "等待人工确认";
    if (moduleState && moduleState.state === "error") return "错误";
    return "未运行";
  }

  function statusClass(moduleState) {
    if (moduleState && moduleState.running) return "success";
    if (moduleState && moduleState.state === "waiting") return "warning";
    if (moduleState && moduleState.state === "error") return "danger";
    return "";
  }

  function fieldValue(field) {
    const values = state.values || {};
    return Object.prototype.hasOwnProperty.call(values, field.key)
      ? values[field.key]
      : field.default;
  }

  function renderField(field) {
    const key = String(field.key || "");
    if (!key) return "";
    const label = escapeHtml(field.label || key);
    const help = field.help ? `<p class="form-help">${escapeHtml(field.help)}</p>` : "";
    if (field.type === "boolean") {
      const checked = fieldValue(field) === true ? "checked" : "";
      return `
        <div class="console-field">
          <label class="console-field-inline">
            <input type="checkbox" data-key="${escapeHtml(key)}" data-type="boolean" ${checked} />
            <span>${label}</span>
          </label>
          ${help}
        </div>`;
    }
    if (field.type === "select") {
      const current = String(fieldValue(field) == null ? "" : fieldValue(field));
      const options = (field.options || [])
        .map((option) => {
          const value = String(option.value == null ? "" : option.value);
          const selected = value === current ? "selected" : "";
          return `<option value="${escapeHtml(value)}" ${selected}>${escapeHtml(option.label || value)}</option>`;
        })
        .join("");
      return `
        <div class="console-field">
          <label for="f-${escapeHtml(key)}">${label}</label>
          <select class="input" id="f-${escapeHtml(key)}" data-key="${escapeHtml(key)}" data-type="select">${options}</select>
          ${help}
        </div>`;
    }
    const numeric = field.type === "integer" || field.type === "number";
    const value = fieldValue(field);
    const attributes = [
      `class="input"`,
      `id="f-${escapeHtml(key)}"`,
      `data-key="${escapeHtml(key)}"`,
      `data-type="${numeric ? "number" : "text"}"`,
      `value="${escapeHtml(value == null ? "" : value)}"`,
      field.placeholder ? `placeholder="${escapeHtml(field.placeholder)}"` : "",
      numeric && field.min != null ? `min="${escapeHtml(field.min)}"` : "",
      numeric && field.max != null ? `max="${escapeHtml(field.max)}"` : "",
      numeric && field.step != null ? `step="${escapeHtml(field.step)}"` : "",
      field.type === "password" ? 'type="password"' : numeric ? 'type="number"' : 'type="text"',
    ]
      .filter(Boolean)
      .join(" ");
    return `
      <div class="console-field">
        <label for="f-${escapeHtml(key)}">${label}</label>
        <input ${attributes} />
        ${help}
      </div>`;
  }

  function renderSettings() {
    const root = $("#settings-form");
    const section = state.section;
    if (!section) {
      root.innerHTML = '<p class="muted">该模块没有专属设置。</p>';
      return;
    }
    $("#console-section-title").textContent = section.description || section.title || "专属设置";
    const fields = Array.isArray(section.fields) ? section.fields : [];
    root.innerHTML = fields.length
      ? fields.map(renderField).join("")
      : '<p class="muted">该模块没有专属设置。</p>';
    root.querySelectorAll("[data-key]").forEach((element) => {
      if (element.dataset.type === "boolean" && element.dataset.key === "auto_submit") {
        element.addEventListener("change", () => void saveSettings(true));
      }
    });
  }

  function collectValues() {
    const values = Object.assign({}, state.values);
    document.querySelectorAll("#settings-form [data-key]").forEach((element) => {
      const key = element.dataset.key;
      if (!key) return;
      if (element.dataset.type === "boolean") {
        values[key] = Boolean(element.checked);
      } else if (element.dataset.type === "number") {
        const raw = element.value.trim();
        values[key] = raw === "" ? null : Number(raw);
      } else {
        values[key] = element.value;
      }
    });
    return values;
  }

  async function saveSettings(auto = false) {
    if (!state.sectionId) return;
    const hint = $("#save-hint");
    try {
      const values = collectValues();
      const result = await call("save_settings", state.sectionId, values);
      state.values = values;
      hint.textContent = result.needs_restart
        ? "已保存；这项修改需要重启应用后生效。"
        : auto
          ? "已自动保存。"
          : "设置已保存。";
      hint.style.color = "#15803d";
    } catch (error) {
      hint.textContent = error.message || "保存失败";
      hint.style.color = "#dc2626";
    }
  }

  function renderStats(moduleState) {
    const stats = (moduleState && moduleState.stats) || {};
    const entries = Object.entries(stats);
    $("#console-stats").innerHTML = entries.length
      ? entries
          .map(([key, value]) => `<span>${escapeHtml(key)} <b>${escapeHtml(value)}</b></span>`)
          .join("")
      : '<span class="muted">暂无统计</span>';
  }

  function renderLogs() {
    const onlyModule = $("#only-module").checked;
    const events = onlyModule
      ? state.events.filter((event) => event.package === moduleId)
      : state.events.slice();
    const list = $("#log-list");
    if (!events.length) {
      list.innerHTML = '<li class="console-empty">暂无日志</li>';
      return;
    }
    const rows = events.slice(-300).map((event) => {
      const time = String(event.ts || "").replace("T", " ").slice(11, 19);
      const level = String(event.level || "info");
      return `<li class="console-log-row ${escapeHtml(level)}">
        <span class="console-log-time">${escapeHtml(time)}</span>
        <span class="console-log-level">${escapeHtml(levelText(level))}</span>
        <span class="console-log-message">${escapeHtml(event.message || "")}</span>
      </li>`;
    });
    list.innerHTML = rows.join("");
    list.scrollTop = list.scrollHeight;
  }

  async function pollEvents() {
    try {
      const result = await call("get_events", state.lastSeq, 300);
      const events = Array.isArray(result.events) ? result.events : [];
      if (events.length) {
        state.events.push(...events);
        if (state.events.length > 800) state.events.splice(0, state.events.length - 800);
        state.lastSeq = Number(result.last_seq || events[events.length - 1].seq || state.lastSeq);
        renderLogs();
      }
    } catch (error) {
      /* transient during startup */
    }
  }

  async function pollState() {
    try {
      const result = await call("get_module_state", moduleId);
      const moduleState = result.state || {};
      const badge = $("#console-state");
      badge.className = `badge ${statusClass(moduleState)}`;
      badge.textContent = statusText(moduleState);
      $("#console-message").textContent = moduleState.message || "等待模块状态…";
      $("#btn-start").disabled = Boolean(moduleState.running);
      $("#btn-stop").disabled = !moduleState.running;
      renderStats(moduleState);
    } catch (error) {
      $("#console-message").textContent = error.message || "读取模块状态失败";
    }
  }

  async function loadModule() {
    if (!moduleId) throw new Error("缺少 module 参数");
    const info = await call("get_module", moduleId);
    state.module = info.module || {};
    document.title = `${state.module.name || moduleId} 控制台 - llmFWL`;
    $("#console-name").textContent = state.module.name || moduleId;
    const schema = await call("get_settings_schema");
    const sections = Array.isArray(schema.sections) ? schema.sections : [];
    state.section =
      sections.find((section) => section.id === moduleId) ||
      sections.find((section) => section.package_id === moduleId) ||
      null;
    state.sectionId = state.section ? state.section.id : "";
    const values = await call("get_settings_values");
    const allValues = values.values || {};
    const theme = (allValues.ui && allValues.ui.theme) || "light";
    if (["light", "dark", "system"].includes(theme)) {
      document.documentElement.dataset.theme = theme;
    }
    state.values = state.sectionId ? allValues[state.sectionId] || {} : {};
    renderSettings();
  }

  function bind() {
    $("#btn-start").addEventListener("click", async () => {
      try {
        await call("module_start", moduleId);
        await pollState();
      } catch (error) {
        $("#console-message").textContent = error.message || "启动失败";
      }
    });
    $("#btn-stop").addEventListener("click", async () => {
      try {
        await call("module_stop", moduleId);
        await pollState();
      } catch (error) {
        $("#console-message").textContent = error.message || "停止失败";
      }
    });
    $("#btn-close").addEventListener("click", async () => {
      try {
        await call("close_module_console", moduleId);
      } catch (error) {
        window.close();
      }
    });
    $("#btn-save").addEventListener("click", () => void saveSettings(false));
    $("#only-module").addEventListener("change", renderLogs);
  }

  async function boot() {
    bind();
    try {
      await waitForApi();
      await loadModule();
      await pollState();
      await pollEvents();
      state.pollTimer = window.setInterval(pollState, 2000);
      state.logTimer = window.setInterval(pollEvents, 2000);
    } catch (error) {
      $("#console-message").textContent = error.message || "控制台初始化失败";
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot, { once: true });
  } else {
    boot();
  }
})();
