/**
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 */

(function () {
  "use strict";

  // The last opened site is stored by the backend (data/ui-state.json); the
  // home page keeps it in memory for the current render only.
  const uiState = { lastSite: "" };

  function statusLabel(state) {
    if (state && state.running) return "运行中";
    if (state && state.state === "waiting") return "等待操作";
    if (state && state.state === "error") return "错误";
    return "未运行";
  }

  function statusClass(state) {
    if (state && state.running) return "success";
    if (state && state.state === "waiting") return "warning";
    if (state && state.state === "error") return "danger";
    return "";
  }

  function readSelectedSite() {
    return uiState.lastSite || "";
  }

  function writeSelectedSite(siteId) {
    uiState.lastSite = siteId || "";
    if (typeof API === "undefined" || !API.call) return;
    API.call("update_ui_state", { lastSite: uiState.lastSite }).catch(() => {});
  }

  function hydrateSelectedSite(home) {
    const saved = (home && home.ui_state) || null;
    if (!saved && typeof API !== "undefined" && API.call) {
      API.call("get_ui_state")
        .then((result) => {
          if (result && result.ok && result.state) uiState.lastSite = result.state.lastSite || "";
        })
        .catch(() => {});
      return;
    }
    if (saved) uiState.lastSite = saved.lastSite || "";
  }

  function mount(target, initialHome, sections, initialValues, initialVoiceSample) {
    let home = initialHome;
    let values = initialValues;
    let voiceSample = initialVoiceSample;
    hydrateSelectedSite(initialHome);
    let selectedSiteId =
      new URLSearchParams(window.location.search).get("site") || readSelectedSite();
    let events = Array.isArray(home.events) ? home.events.slice() : [];
    let polling = false;
    let destroyed = false;
    let lastStatusSig = "";
    let lastTasksSig = "";
    let lastUsageSig = "";
    let lastLogsSig = "";
    const expandedTasks = new Set();

    const sites = home.websites || [];
    if (!sites.some((site) => site.id === selectedSiteId)) selectedSiteId = "";

    target.innerHTML = `
      <div class="page-header">
        <div>
          <h1 class="page-title">首页</h1>
          <p class="page-subtitle">选择网页、准备语音样本和常用配置；其余选项在对应页面中调整。</p>
        </div>
        <div class="home-page-actions">
          <button class="btn btn-sm" data-action="guide">操作指南</button>
        </div>
      </div>

      <div class="home-workbench">
        <div class="home-col-main">
          <section class="card home-section">
            <div class="home-section-head">
              <div>
                <h2 class="card-title">选择要执行的网页</h2>
                <p class="card-subtitle">选择后在下方展开操作与常用配置；双击卡片可直接打开控制台。</p>
              </div>
            </div>
            <div class="home-site-grid" id="home-site-grid"></div>
          </section>

          <div id="home-flow" class="home-flow-stack"></div>

          <section class="card home-section">
            <div class="home-section-head">
              <div>
                <h2 class="card-title">模块任务</h2>
                <p class="card-subtitle">多个模块可同时运行；每个模块都能单独打开控制台窗口。</p>
              </div>
              <button class="btn btn-sm" data-action="refresh-tasks">刷新状态</button>
            </div>
            <div class="home-task-list" data-role="module-tasks"></div>
          </section>

          <section class="card home-section">
            <div class="home-section-head">
              <div>
                <h2 class="card-title">全局运行日志</h2>
                <p class="card-subtitle">实时聚合各模块与系统事件。</p>
              </div>
              <button class="btn btn-sm" data-action="logs">查看全部</button>
            </div>
            <ol class="home-log-list" data-role="logs" aria-live="polite"></ol>
          </section>
        </div>

        <aside class="home-col-side">
          <section class="card home-section">
            <div class="home-section-head">
              <div>
                <h2 class="card-title">当前状态</h2>
                <p class="card-subtitle">模块、扩展与大模型连接概览。</p>
              </div>
              <button class="btn btn-sm" data-action="refresh">刷新</button>
            </div>
            <div data-role="status"></div>
          </section>

          <section class="card home-section home-model-config">
            <div class="home-section-head">
              <div>
                <h2 class="card-title">模型配置</h2>
                <p class="card-subtitle">云端 API 与本地 Ollama 共用接口。</p>
              </div>
              <div class="flex gap-8">
                <button class="btn btn-sm" data-action="toggle-model-edit">修改</button>
                <button class="btn btn-sm" data-action="llm-models">本地模型</button>
              </div>
            </div>
            <div class="home-model-summary" data-role="model-summary"></div>
            <div class="home-model-body" data-role="model-body">
              <div class="home-model-grid">
                <div class="form-group">
                  <label class="form-label" for="home-llm-mode">连接方式</label>
                  <select class="input" id="home-llm-mode">
                    <option value="cloud">云端大模型</option>
                    <option value="ollama">本地 Ollama</option>
                  </select>
                </div>
                <div class="form-group" data-role="api-key-group">
                  <label class="form-label" for="home-llm-key">API Key</label>
                  <input class="input" id="home-llm-key" type="password" autocomplete="new-password" />
                </div>
                <div class="form-group">
                  <label class="form-label" for="home-llm-url">API 地址</label>
                  <input class="input" id="home-llm-url" type="url" autocomplete="url" />
                </div>
                <div class="form-group">
                  <label class="form-label" for="home-llm-model">模型名称</label>
                  <input class="input" id="home-llm-model" type="text" />
                </div>
                <div class="form-group home-thinking-group">
                  <label class="form-label">深度思考</label>
                  <label class="form-inline">
                    <input type="checkbox" id="home-llm-thinking" />
                    开启深度思考
                  </label>
                  <span class="form-help">DeepSeek 思考模式；默认关闭，会产生 reasoning token 并增加耗时。</span>
                </div>
              </div>
              <p class="form-help" data-role="model-help"></p>
              <div class="home-model-actions">
                <button class="btn btn-primary" data-action="save-model">保存配置</button>
                <button class="btn" data-action="test-model">保存并测试连接</button>
              </div>
            </div>
          </section>

          <section class="card home-section">
            <div class="home-section-head">
              <div>
                <h2 class="card-title">内存占用</h2>
                <p class="card-subtitle">仅统计本程序内 Python、Chromium 与已加载模型。</p>
              </div>
              <span class="badge primary" data-role="memory-total">0 B</span>
            </div>
            <div data-role="memory"></div>
          </section>

          <section class="card home-section home-usage-section">
            <div class="home-section-head">
              <div>
                <h2 class="card-title">Token 消耗</h2>
                <p class="card-subtitle">按模型 usage 统计；单价与限额在设置中调整。</p>
              </div>
              <button class="btn btn-sm" data-action="usage-settings">单价/限额</button>
            </div>
            <div data-role="usage"></div>
          </section>
        </aside>
      </div>`;

    const siteGrid = target.querySelector("#home-site-grid");
    const flow = target.querySelector("#home-flow");
    const statusRoot = target.querySelector('[data-role="status"]');
    const memoryRoot = target.querySelector('[data-role="memory"]');
    const memoryTotalBadge = target.querySelector('[data-role="memory-total"]');
    const usageRoot = target.querySelector('[data-role="usage"]');
    const logsRoot = target.querySelector('[data-role="logs"]');
    const tasksRoot = target.querySelector('[data-role="module-tasks"]');

    const voiceCtrl = window.HomeVoice.createController({
      flow,
      getValues: () => values,
      getVoiceSample: () => voiceSample,
      setVoiceSample: (next) => { voiceSample = next; },
    });

    function siteById(siteId) {
      return sites.find((item) => item.id === siteId) || null;
    }

    function siteModuleId(site) {
      return (site && (site.module_id || site.id)) || "";
    }

    function findModule(site) {
      const moduleId = siteModuleId(site);
      const modules = (home.modules && home.modules.items) || [];
      return modules.find((item) => item.id === moduleId) || null;
    }

    function needsTts(module) {
      if (!module) return false;
      const dependencies = []
        .concat(Array.isArray(module.requires) ? module.requires : [])
        .concat(Array.isArray(module.optional_requires) ? module.optional_requires : []);
      return dependencies.includes("media.tts");
    }

    const QUICK_SETTING_KEYS = [
      "auto_submit",
      "playback_rate",
      "keep_playback_rate",
      "mute_video",
      "keep_mouse_active",
      "play_video",
      "auto_next_chapter",
      "allow_short_answer",
      "auto_record_speaking",
      "stop_on_unknown",
      "web_fallback",
      "mastery_threshold",
      "click_interval_ms",
      "click_jitter_ms",
    ];

    function quickSection(site) {
      const section = sections.find((item) => item.id === siteModuleId(site));
      if (!section) return null;
      const fields = (section.fields || []).filter((item) =>
        QUICK_SETTING_KEYS.includes(item.key)
      );
      if (!fields.length) return null;
      fields.sort(
        (left, right) =>
          QUICK_SETTING_KEYS.indexOf(left.key) - QUICK_SETTING_KEYS.indexOf(right.key)
      );
      return {
        id: section.id,
        title: "常用配置",
        description: "直接在首页调整；完整选项仍在“更多配置”和设置页。",
        fields,
      };
    }

    function renderSites() {
      siteGrid.innerHTML = sites.length
        ? sites.map((site) => {
          const module = findModule(site);
          const state = (module && module.state) || {};
          const selected = site.id === selectedSiteId;
          const badges = [
            needsTts(module) ? '<span class="badge primary">语音合成</span>' : "",
            module && module.available === false ? '<span class="badge danger">缺少依赖</span>' : "",
          ].join("");
          return `
            <button type="button" class="home-site-card ${selected ? "is-selected" : ""}"
              data-site="${UI.escapeHtml(site.id)}" aria-pressed="${selected ? "true" : "false"}"
              title="单击选择，双击打开模块控制台">
              <span class="home-site-name">${UI.escapeHtml(site.name)}</span>
              <span class="home-site-desc">${UI.escapeHtml(site.description || "")}</span>
              <span class="home-site-meta">
                ${badges}
                <span class="home-site-state ${state.running ? "is-running" : ""}" data-site-state="${UI.escapeHtml(site.id)}">
                  ${UI.escapeHtml(module ? statusLabel(state) : "模块未加载")}
                </span>
              </span>
            </button>`;
        }).join("")
        : UI.empty("暂无可执行的网页");

      siteGrid.querySelectorAll("[data-site]").forEach((button) => {
        button.addEventListener("click", () => {
          const siteId = button.dataset.site;
          if (siteId === selectedSiteId) return;
          selectedSiteId = siteId;
          writeSelectedSite(siteId);
          renderSites();
          renderFlow();
        });
        button.addEventListener("dblclick", () => {
          const site = siteById(button.dataset.site);
          if (site) void openConsole(siteModuleId(site));
        });
      });
    }

    function renderStatusCards() {
      const bridge = home.bridge || {};
      const llm = home.llm || {};
      const mem = home.memory || {};
      const modules = (home.modules && home.modules.items) || [];
      const running = modules.filter((item) => item.state && item.state.running).length;
      const sig = JSON.stringify({
        b: Boolean(bridge.connected),
        s: bridge.server || "",
        lc: Boolean(llm.configured),
        lm: llm.provider_mode || "",
        lmod: llm.model || "",
        r: running,
        t: modules.length,
        m: mem.total_bytes || 0,
      });
      if (sig === lastStatusSig) return;
      lastStatusSig = sig;
      const mode = llm.provider_mode === "ollama" ? "本地 Ollama" : "云端大模型";
      statusRoot.innerHTML = `
        <div class="home-status-grid">
          <article class="home-status-card">
            <span class="home-status-label">自动化模块</span>
            <strong>${running} / ${modules.length}</strong>
            <span class="home-status-detail">正在运行 / 已加载</span>
          </article>
          <article class="home-status-card">
            <span class="home-status-label">浏览器扩展</span>
            <strong class="${bridge.connected ? "home-state-ok" : ""}">${bridge.connected ? "已连接" : "未连接"}</strong>
            <span class="home-status-detail">${UI.escapeHtml(bridge.server || "等待扩展连接")}</span>
          </article>
          <article class="home-status-card">
            <span class="home-status-label">大模型</span>
            <strong class="${llm.configured ? "home-state-ok" : "home-state-warn"}">${llm.configured ? "已配置" : "未配置"}</strong>
            <span class="home-status-detail">${UI.escapeHtml(`${mode} · ${llm.model || "未选择模型"}`)}</span>
          </article>
        </div>`;

      if (memoryTotalBadge) {
        memoryTotalBadge.textContent = UI.formatBytes(mem.total_bytes || 0);
      }
      if (memoryRoot) {
        const modelNames = (mem.model_names || []).join(", ");
        memoryRoot.innerHTML = `
          <div class="home-usage-grid">
            <div class="home-usage-main">
              <span class="home-usage-label">Python</span>
              <strong>${UI.escapeHtml(UI.formatBytes(mem.python_bytes || 0))}</strong>
              <span class="form-help">主进程与内置模型</span>
            </div>
            <div class="home-usage-main">
              <span class="home-usage-label">Chromium</span>
              <strong>${UI.escapeHtml(UI.formatBytes(mem.chromium_bytes || 0))}</strong>
              <span class="form-help">${mem.chromium_processes ? `${mem.chromium_processes} 个进程` : "未运行"}</span>
            </div>
            <div class="home-usage-main" title="${UI.escapeHtml(modelNames)}">
              <span class="home-usage-label">独立模型</span>
              <strong>${UI.escapeHtml(UI.formatBytes(mem.models_bytes || 0))}</strong>
              <span class="form-help">${UI.escapeHtml(modelNames || "Ollama / 显存")}</span>
            </div>
          </div>`;
      }
    }

    function renderLogs() {
      const recent = events.slice()
        .sort((a, b) => Number(b.seq || 0) - Number(a.seq || 0))
        .slice(0, 50);
      const sig = recent.length ? `${recent[0].seq}:${recent.length}` : "empty";
      if (sig === lastLogsSig) return;
      lastLogsSig = sig;
      logsRoot.innerHTML = recent.length ? recent.map((event) => {
        const level = ["error", "warn", "warning", "debug"].includes(event.level)
          ? event.level
          : "info";
        return `
          <li class="home-log-row">
            <time>${UI.escapeHtml(UI.formatDateTime(event.ts))}</time>
            <span class="home-log-level level-${UI.escapeHtml(level)}">${UI.escapeHtml(level.toUpperCase())}</span>
            <span class="home-log-source">${UI.escapeHtml(event.source || "core")}</span>
            <span class="home-log-message">${UI.escapeHtml(event.message || "")}</span>
          </li>`;
      }).join("") : '<li class="home-log-row"><span class="home-log-message">暂无运行日志</span></li>';
    }

    function renderTaskLogsHtml(moduleId) {
      const list = events
        .filter((e) => e.package === moduleId || e.source === moduleId)
        .slice(-12)
        .reverse();
      if (!list.length) {
        return '<div class="home-task-log-empty">暂无该模块日志</div>';
      }
      return list.map((e) => {
        const time = UI.formatTime(e.ts || e.time);
        const level = ["error", "warn", "warning", "debug"].includes(e.level) ? e.level : "info";
        return `
          <div class="home-task-log-row">
            <time>${UI.escapeHtml(time)}</time>
            <span class="home-log-level level-${UI.escapeHtml(level)}">${UI.escapeHtml(level.toUpperCase())}</span>
            <span class="home-task-log-msg">${UI.escapeHtml(e.message || "")}</span>
          </div>`;
      }).join("");
    }

    function updateExpandedTaskLogs() {
      if (!tasksRoot || !expandedTasks.size) return;
      expandedTasks.forEach((moduleId) => {
        const box = tasksRoot.querySelector(`[data-task-logbox="${CSS.escape(moduleId)}"]`);
        if (box) box.innerHTML = renderTaskLogsHtml(moduleId);
      });
    }

    function renderModuleTasks() {
      if (!tasksRoot) return;
      const modules = ((home.modules && home.modules.items) || []).filter(
        (item) => item.enabled !== false
      );
      const sig = JSON.stringify(modules.map((m) => [
        m.id,
        m.available !== false,
        Boolean(m.state && m.state.running),
        (m.state && m.state.state) || "",
        (m.state && m.state.message) || "",
      ]));
      if (sig === lastTasksSig) {
        updateExpandedTaskLogs();
        return;
      }
      lastTasksSig = sig;
      if (!modules.length) {
        tasksRoot.innerHTML = '<p class="form-help">没有已启用的自动化模块。</p>';
        return;
      }
      tasksRoot.innerHTML = modules.map((module) => {
        const state = module.state || {};
        const running = Boolean(state.running);
        const expanded = expandedTasks.has(module.id);
        const message = state.message || (module.available === false ? "缺少所需能力，请查看设置。" : "等待启动");
        return `
          <div class="home-task-item">
            <article class="home-task">
              <div class="home-task-main">
                <strong>${UI.escapeHtml(module.name || module.id)}</strong>
                <span class="home-task-state ${running ? "is-running" : ""}">${UI.escapeHtml(statusLabel(state))}</span>
              </div>
              <p class="home-task-message" title="${UI.escapeHtml(message)}">${UI.escapeHtml(message)}</p>
              <div class="home-task-actions">
                <button class="btn btn-sm ${running ? "" : "btn-primary"}" data-task-toggle="${UI.escapeHtml(module.id)}" data-running="${running ? "1" : "0"}" ${module.available === false && !running ? "disabled" : ""}>${running ? "停止" : "启动"}</button>
                <button class="btn btn-sm" data-task-console="${UI.escapeHtml(module.id)}">控制台</button>
                <button type="button" class="btn btn-sm btn-ghost home-task-expand ${expanded ? "is-open" : ""}" data-task-logs="${UI.escapeHtml(module.id)}" title="展开/收起模块日志" aria-expanded="${expanded ? "true" : "false"}">
                  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="m6 9 6 6 6-6"/></svg>
                </button>
              </div>
            </article>
            <div class="home-task-logbox" data-task-logbox="${UI.escapeHtml(module.id)}" ${expanded ? "" : "hidden"}>
              ${expanded ? renderTaskLogsHtml(module.id) : ""}
            </div>
          </div>`;
      }).join("");

      tasksRoot.querySelectorAll("[data-task-toggle]").forEach((button) => {
        button.addEventListener("click", async () => {
          const moduleId = button.dataset.taskToggle;
          const running = button.dataset.running === "1";
          button.disabled = true;
          try {
            await API.must(running ? "module_stop" : "module_start", moduleId);
            UI.toast(running ? "模块已停止" : "模块已启动", "success");
            await refreshHome();
          } catch (error) {
            UI.toast(error.message || "模块操作失败", "error", 6000);
            button.disabled = false;
          }
        });
      });
      tasksRoot.querySelectorAll("[data-task-console]").forEach((button) => {
        button.addEventListener("click", () => void openConsole(button.dataset.taskConsole));
      });
      tasksRoot.querySelectorAll("[data-task-logs]").forEach((button) => {
        button.addEventListener("click", () => {
          const id = button.dataset.taskLogs;
          const box = tasksRoot.querySelector(`[data-task-logbox="${CSS.escape(id)}"]`);
          const next = !expandedTasks.has(id);
          if (next) expandedTasks.add(id);
          else expandedTasks.delete(id);
          button.classList.toggle("is-open", next);
          button.setAttribute("aria-expanded", next ? "true" : "false");
          if (box) {
            box.hidden = !next;
            if (next) box.innerHTML = renderTaskLogsHtml(id);
          }
        });
      });
    }

    function updateSiteStates() {
      for (const site of sites) {
        const element = siteGrid.querySelector(`[data-site-state="${CSS.escape(site.id)}"]`);
        if (!element) continue;
        const module = findModule(site);
        const state = (module && module.state) || {};
        element.classList.toggle("is-running", Boolean(state.running));
        element.textContent = module ? statusLabel(state) : "模块未加载";
      }
      updateFlowState();
    }

    function updateFlowState() {
      const site = siteById(selectedSiteId);
      const module = findModule(site);
      const state = (module && module.state) || {};
      const status = flow.querySelector('[data-role="module-status"]');
      const start = flow.querySelector('[data-action="start"]');
      const stop = flow.querySelector('[data-action="stop"]');
      if (status) {
        status.innerHTML = module
          ? `<span class="badge ${statusClass(state)}">${UI.escapeHtml(statusLabel(state))}</span><span>${UI.escapeHtml(state.message || "")}</span>`
          : '<span class="badge danger">模块未加载</span><span>请到“应用与插件”确认对应模块已启用。</span>';
      }
      if (start) start.disabled = !module || module.available === false || Boolean(state.running);
      if (stop) stop.disabled = !module || !state.running;
    }

    function ttsField() {
      const section = sections.find((item) => item.id === "capabilities");
      return ((section && section.fields) || []).find((field) => field.key === "media.tts") || null;
    }

    function ttsProvider() {
      const field = ttsField();
      const saved = values.capabilities && values.capabilities["media.tts"];
      if (saved) return saved;
      if (field && field.default) return field.default;
      const first = field && field.options && field.options[0];
      return first ? first.value : "";
    }

    function ttsProviderLabel() {
      const provider = ttsProvider();
      const field = ttsField();
      const option = ((field && field.options) || []).find((item) => item.value === provider);
      return option ? (option.label || provider) : (provider || "未绑定");
    }

    function renderFlow() {
      voiceCtrl.stopRecording(false);
      voiceCtrl.resetRecorder();
      const site = siteById(selectedSiteId);
      if (!site) {
        flow.innerHTML = '<section class="card home-section"><p class="form-help">请选择要执行的网页。</p></section>';
        return;
      }
      const module = findModule(site);
      const state = (module && module.state) || {};
      const quick = quickSection(site);
      const clone = ttsProvider() === "tts_kokoclone";
      const ttsHtml = needsTts(module) ? `
        <section class="card home-section">
          <div class="home-section-head">
            <div>
              <h2 class="card-title">语音样本</h2>
              <p class="card-subtitle">${UI.escapeHtml(site.name)}需要语音合成；当前提供者：${UI.escapeHtml(ttsProviderLabel())}。</p>
            </div>
            <div class="home-flow-actions">
              <button class="btn btn-sm" data-action="models">模型下载</button>
              <button class="btn btn-sm btn-ghost" data-action="tts-settings">语音设置</button>
            </div>
          </div>
          ${clone ? `
          <div class="home-voice" data-role="voice-panel">
            <div class="home-voice-head">
              <strong>样本音频</strong>
              <span class="home-voice-current" data-role="voice-current"></span>
            </div>
            <p class="form-help">用于克隆音色：3–10 秒、单人、无背景音乐的清晰人声。可以直接上传音频，也可以朗读下面的示例。</p>
            <div class="home-voice-actions">
              <button class="btn btn-sm" data-action="voice-upload">上传音频文件</button>
              <button class="btn btn-sm" data-action="voice-record">朗读示例并录制</button>
              <button class="btn btn-sm btn-ghost" data-action="voice-clear">清除</button>
            </div>
            <div class="home-voice-recorder" data-role="recorder" hidden>
              <blockquote class="home-voice-script">${UI.escapeHtml(window.HomeVoice.RECORD_SCRIPT)}</blockquote>
              <div class="home-voice-recorder-row">
                <button class="btn btn-primary btn-sm" data-action="record-start">开始录音</button>
                <button class="btn btn-sm" data-action="record-stop" disabled>停止并保存</button>
                <span class="home-voice-timer" data-role="recorder-timer">00:00</span>
                <span class="form-help" data-role="recorder-status"></span>
              </div>
              <audio data-role="voice-preview" controls hidden></audio>
            </div>
          </div>` : `
          <p class="form-help">
            当前语音提供者不是克隆语音，样本音频暂不生效。请到“设置 → 能力绑定”选择 KokoClone 克隆语音。
          </p>`}
          <p class="form-help home-model-hint">
            模型下载：左侧“模型下载”页面可下载 Kokoro / Kanade 语音模型，也可拉取 Ollama 模型（推荐 qwen2.5vl:7b）。
          </p>
        </section>` : "";

      flow.innerHTML = `
        <section class="card home-section">
          <div class="home-flow-head">
            <div>
              <h2 class="card-title">${UI.escapeHtml(site.name)} 操作</h2>
              <p class="card-subtitle">${UI.escapeHtml((module && module.description) || site.description || "")}</p>
            </div>
            <div class="home-flow-actions">
              <button class="btn btn-primary" data-action="launch">打开 ${UI.escapeHtml(site.name)}</button>
              <button class="btn" data-action="start" ${!module || module.available === false || state.running ? "disabled" : ""}>启动模块</button>
              <button class="btn" data-action="stop" ${!module || !state.running ? "disabled" : ""}>停止</button>
              <button class="btn btn-sm btn-primary" data-action="console" ${module ? "" : "disabled"}>打开控制台</button>
              <button class="btn btn-sm" data-action="details" ${module ? "" : "disabled"}>模块详情</button>
              <button class="btn btn-sm btn-ghost" data-action="module-settings" ${module ? "" : "disabled"}>更多配置</button>
            </div>
          </div>
          <p class="home-flow-status" data-role="module-status"></p>
          ${quick
            ? '<div class="home-quick" data-role="quick-settings"></div>'
            : '<p class="form-help">该模块没有首页快捷配置；详细选项见“模块详情”或“设置”。</p>'}
        </section>
        ${ttsHtml}`;

      if (quick) {
        SettingsUI.renderSections(
          flow.querySelector('[data-role="quick-settings"]'),
          [quick],
          values,
          reloadValues
        );
      }

      updateFlowState();
      voiceCtrl.renderVoiceSample();
      bindFlow(site);
    }

    async function reloadValues() {
      try {
        const result = await API.must("get_settings_values");
        values = result.values || {};
      } catch (error) {
        UI.toast(error.message || "无法刷新设置", "error");
      }
    }

    async function openConsole(moduleId) {
      if (!moduleId) return;
      try {
        const result = await API.must("open_module_console", moduleId);
        UI.toast(result.focused ? "已切换到模块控制台" : "已打开模块控制台", "success");
      } catch (error) {
        UI.toast(error.message || "无法打开模块控制台", "error", 6000);
      }
    }

    function bindFlow(site) {
      flow.querySelector('[data-action="launch"]').addEventListener("click", async (event) => {
        const button = event.currentTarget;
        button.disabled = true;
        try {
          const result = await API.must("launch_supported_website", site.id);
          UI.toast(`已在 ${result.browser} 新窗口打开 ${result.site}`, "success");
        } catch (error) {
          UI.toast(error.message || "无法打开网页", "error", 6000);
        } finally {
          button.disabled = false;
        }
      });

      flow.querySelector('[data-action="start"]').addEventListener("click", async (event) => {
        event.currentTarget.disabled = true;
        try {
          await API.must("module_start", siteModuleId(site));
          UI.toast("模块已启动", "success");
          await refreshHome();
        } catch (error) {
          UI.toast(error.message || "无法启动模块", "error", 6000);
        } finally {
          updateFlowState();
        }
      });

      flow.querySelector('[data-action="stop"]').addEventListener("click", async (event) => {
        event.currentTarget.disabled = true;
        try {
          await API.must("module_stop", siteModuleId(site));
          UI.toast("模块已停止", "success");
          await refreshHome();
        } catch (error) {
          UI.toast(error.message || "无法停止模块", "error", 6000);
        } finally {
          updateFlowState();
        }
      });

      const consoleButton = flow.querySelector('[data-action="console"]');
      if (consoleButton) consoleButton.addEventListener("click", () => void openConsole(siteModuleId(site)));

      const details = flow.querySelector('[data-action="details"]');
      if (details) details.addEventListener("click", () => App.navigate("module", { id: siteModuleId(site) }));

      const moduleSettings = flow.querySelector('[data-action="module-settings"]');
      if (moduleSettings) {
        moduleSettings.addEventListener("click", () => App.navigate("settings", { section: siteModuleId(site) }));
      }

      const models = flow.querySelector('[data-action="models"]');
      if (models) models.addEventListener("click", () => App.navigate("models"));

      const ttsSettings = flow.querySelector('[data-action="tts-settings"]');
      if (ttsSettings) ttsSettings.addEventListener("click", () => App.navigate("settings", { section: "tts_kokoclone" }));

      voiceCtrl.bind();
    }

    async function refreshHome() {
      try {
        home = await API.must("get_home");
        const latestEvents = Array.isArray(home.events) ? home.events : [];
        if (latestEvents.length) {
          const bySeq = new Map(events.map((item) => [item.seq, item]));
          latestEvents.forEach((item) => bySeq.set(item.seq, item));
          events = Array.from(bySeq.values()).sort((a, b) => Number(a.seq || 0) - Number(b.seq || 0)).slice(-200);
          renderLogs();
        }
        updateSiteStates();
        renderModuleTasks();
        renderStatusCards();
        const usageSig = JSON.stringify(home.usage || {});
        if (usageSig !== lastUsageSig) {
          lastUsageSig = usageSig;
          window.HomeUsage.render(usageRoot, home.usage);
        }
      } catch (error) {
        console.warn("刷新首页状态失败", error);
      }
    }

    function onEvents(event) {
      const incoming = Array.isArray(event.detail) ? event.detail : [];
      const seqs = new Set(events.map((item) => item.seq));
      for (const item of incoming) {
        if (!seqs.has(item.seq)) events.push(item);
      }
      events = events.slice(-200);
      renderLogs();
      updateExpandedTaskLogs();
    }

    target.querySelector('[data-action="guide"]').addEventListener("click", () => App.navigate("guide"));
    target.querySelector('[data-action="usage-settings"]').addEventListener("click", () => App.navigate("settings", { section: "usage" }));
    const refreshTasks = target.querySelector('[data-action="refresh-tasks"]');
    if (refreshTasks) refreshTasks.addEventListener("click", () => void refreshHome());
    target.querySelector('[data-action="refresh"]').addEventListener("click", () => void refreshHome());
    target.querySelector('[data-action="logs"]').addEventListener("click", () => App.navigate("logs"));

    renderSites();
    renderModuleTasks();
    renderFlow();
    window.HomeModelCard.setup({ target, values, getHome: () => home, refreshHome });
    renderStatusCards();
    window.HomeUsage.render(usageRoot, home.usage);
    renderLogs();
    document.addEventListener("focs:events", onEvents);

    const timer = window.setInterval(async () => {
      if (destroyed || polling || document.hidden) return;
      polling = true;
      try {
        await refreshHome();
      } finally {
        polling = false;
      }
    }, 3000);

    return {
      destroy() {
        destroyed = true;
        window.clearInterval(timer);
        document.removeEventListener("focs:events", onEvents);
        voiceCtrl.destroy();
      },
    };
  }

  window.definePage("home", {
    async init(params, root) {
      const target = root.querySelector("#home-root") || root;
      target.innerHTML = '<div class="page-loading"><span class="spinner"></span> 正在读取首页…</div>';
      const v = App.assetVersion || "20261203-5";
      try {
        await Promise.all([
          App.loadScript(`pages/home/voice.js?v=${v}`),
          App.loadScript(`pages/home/model-card.js?v=${v}`),
          App.loadScript(`pages/home/usage.js?v=${v}`),
        ]);
        const [home, schema, settings, voice] = await Promise.all([
          API.must("get_home"),
          API.must("get_settings_schema"),
          API.must("get_settings_values"),
          API.must("get_voice_sample"),
        ]);
        return mount(
          target,
          home,
          schema.sections || [],
          settings.values || {},
          voice.sample || {}
        );
      } catch (error) {
        target.innerHTML = `<div class="card">${UI.empty(error.message || "无法读取首页", "!")}</div>`;
        return { destroy: () => {} };
      }
    },
  });
})();
