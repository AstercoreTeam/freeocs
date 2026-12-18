/**
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 */

/* First-run setup: detect the system, then optionally fetch Chromium/models. */
(function () {
  "use strict";

  let info = null;
  let finish = null;
  let running = false;

  function gate() {
    return document.getElementById("onboarding-gate");
  }

  function escapeHtml(value) {
    return UI.escapeHtml(value);
  }

  function sleep(ms) {
    return new Promise((resolve) => window.setTimeout(resolve, ms));
  }

  const STEPS = ["准备组件", "下载", "大模型", "完成"];

  function stepper(active) {
    return `<ol class="onboarding-steps">${STEPS.map((label, index) => {
      const state = index < active ? "done" : index === active ? "active" : "";
      return `<li class="onboarding-step ${state}">
        <span class="onboarding-step-index">${index < active ? "✓" : index + 1}</span>
        <span class="onboarding-step-label">${escapeHtml(label)}</span>
      </li>`;
    }).join("")}</ol>`;
  }

  function heroBanner() {
    return `
      <figure class="brand-hero onboarding-hero">
        <img src="assets/onboarding-hero.jpg" alt="">
      </figure>`;
  }

  function card(options) {
    const withHero = options.hero !== false;
    return `
      <div class="onboarding-card${options.className ? ` ${options.className}` : ""}" role="dialog" aria-modal="true" aria-labelledby="onboarding-title">
        ${withHero ? heroBanner() : ""}
        <div class="onboarding-inner">
          ${stepper(options.step || 0)}
          <div class="onboarding-head">
            <div>
              <h2 id="onboarding-title">${options.title}</h2>
              <p class="onboarding-sub">${options.subtitle}</p>
            </div>
            ${options.badge ? `<div class="onboarding-platform">${options.badge}</div>` : ""}
          </div>
          ${options.body || ""}
          ${options.footer ? `<div class="onboarding-actions">${options.footer}</div>` : ""}
          ${options.footnote ? `<p class="onboarding-footnote">${options.footnote}</p>` : ""}
        </div>
      </div>`;
  }

  function platformLabel() {
    const name = info.system || info.platform || "未知";
    return info.release ? `${name} ${info.release}` : name;
  }

  function optionRow(id, title, description, checked, installed, disabled, note, sizeMb) {
    const locked = installed || disabled;
    let hint = description;
    if (installed) hint = "已安装，无需重复下载。";
    else if (disabled) hint = "当前平台不支持自动安装。";
    return `
      <label class="onboarding-option${locked ? " disabled" : ""}">
        <input type="checkbox" id="onboarding-${id}" data-size="${Number(sizeMb) || 0}" ${checked && !locked ? "checked" : ""} ${locked ? "disabled" : ""}>
        <span class="onboarding-option-body">
          <span class="onboarding-option-title">
            <strong>${escapeHtml(title)}</strong>
          </span>
          <span class="onboarding-hint">${escapeHtml(hint)}</span>
          ${note ? `<span class="onboarding-note">${escapeHtml(note)}</span>` : ""}
        </span>
      </label>`;
  }

  function bindSummary() {
    const summary = gate().querySelector("#onboarding-summary");
    const boxes = gate().querySelectorAll(".onboarding-options input[type=checkbox]");
    if (!summary || !boxes.length) return;
    const update = () => {
      let count = 0;
      let total = 0;
      boxes.forEach((box) => {
        if (!box.checked) return;
        count += 1;
        total += Number(box.dataset.size || 0);
      });
      if (!count) {
        summary.textContent = "未选择组件，将直接进入大模型配置。";
        return;
      }
      const size = total >= 1024 ? `${(total / 1024).toFixed(1)} GB` : `${total} MB`;
      summary.textContent = `已选 ${count} 项 · 约 ${size}`;
    };
    boxes.forEach((box) => box.addEventListener("change", update));
    update();
  }

  function renderOptions() {
    const chromium = info.chromium || {};
    const models = info.models || {};
    const defaults = info.defaults || {};
    const asr = models.asr || {};
    const tts = models.tts || {};
    const systemBadge = info.is_windows
      ? '<span class="badge success">Windows</span>'
      : '<span class="badge warning">非 Windows</span>';
    const chromiumDescription = chromium.installed
      ? ""
      : "下载后优先用于自动加载浏览器扩展，无需安装；未下载时会使用系统 Edge / Chrome。";
    const ttsName = tts.name || "文字转语音（Kokoro 英文 + 中文）";
    gate().innerHTML = card({
      step: 0,
      badge: systemBadge,
      title: "欢迎使用 llmFWL",
      subtitle: "三步就能跑起来：准备组件、配置大模型、开始使用。每一步都可以跳过，之后在「模型下载」和「操作指南」里随时补。",
      body: `
        <div class="onboarding-system">
          <div class="onboarding-system-row"><span>系统</span><strong>${escapeHtml(platformLabel())}</strong></div>
          <div class="onboarding-system-row"><span>数据目录</span><code class="mono">${escapeHtml(info.data_dir || "")}</code></div>
          ${info.is_windows ? "" : '<div class="onboarding-system-row"><span>提示</span><span>内置 Chromium 在非 Windows 上也能使用，本引导默认选项主要面向 Windows。</span></div>'}
        </div>
        <div class="onboarding-section-head">
          <h3>准备组件</h3>
          <p id="onboarding-summary"></p>
        </div>
        <div class="onboarding-options">
          ${optionRow(
            "chromium",
            "下载内置 Chromium（开发版）",
            chromiumDescription,
            Boolean(defaults.chromium),
            Boolean(chromium.installed),
            chromium.supported === false,
            "",
            360
          )}
          ${optionRow(
            "asr",
            asr.name || "语音转文字（faster-whisper base）",
            "约 140 MB。下载后用于把课程音频转成文字。",
            Boolean(defaults.asr),
            Boolean(asr.installed),
            false,
            "英语课程需要使用",
            140
          )}
          ${optionRow(
            "tts",
            ttsName,
            "约 290 MB。下载后用于朗读和克隆语音。",
            Boolean(defaults.tts),
            Boolean(tts.installed),
            false,
            "英语课程需要使用",
            290
          )}
        </div>`,
      footer: `
        <button class="btn" id="onboarding-skip" type="button">以后再说</button>
        <button class="btn btn-primary" id="onboarding-start" type="button">开始初始化</button>`,
      footnote: "下载会从国内可访问的镜像自动选择较快的源，过程中可以关闭窗口，已完成的文件会保留。",
    });

    bindSummary();
    document.getElementById("onboarding-skip").addEventListener("click", () => void skip());
    document.getElementById("onboarding-start").addEventListener("click", () => void start());
  }

  async function skip() {
    if (running) return;
    running = true;
    try {
      await API.must("complete_onboarding", { skipped: true });
      close();
      if (finish) finish();
    } catch (error) {
      running = false;
      UI.toast(error.message || "无法保存引导状态", "error");
    }
  }

  function renderProgress(tasks) {
    gate().innerHTML = card({
      step: 1,
      title: "正在准备组件",
      subtitle: "下载会从镜像自动选源。已完成或失败的项目都会保留文件，之后可以在「模型下载」里续传。",
      body: `
        <div class="onboarding-system">
          <div class="onboarding-system-row"><span>系统</span><strong>${escapeHtml(platformLabel())}</strong></div>
          <div class="onboarding-system-row"><span>保存位置</span><code class="mono">${escapeHtml(info.default_model_dir || info.data_dir || "")}</code></div>
        </div>
        <div class="onboarding-overall">
          <div class="onboarding-overall-head"><strong>总体进度</strong><span id="onboarding-overall-text">0 / ${tasks.length}</span></div>
          <div class="onboarding-progress-track"><span id="onboarding-overall-bar" style="width:0%"></span></div>
        </div>
        <div class="onboarding-task-list">
          ${tasks.map((task) => `
            <div class="onboarding-task" data-task="${escapeHtml(task.key)}">
              <div class="onboarding-task-head">
                <strong>${escapeHtml(task.label)}</strong>
                <span class="onboarding-task-state">等待中</span>
              </div>
              <div class="onboarding-progress-track"><span style="width:0%"></span></div>
              <div class="onboarding-task-detail form-help"></div>
            </div>`).join("")}
        </div>`,
      footer: `<span class="onboarding-wait form-help">下载期间请勿关闭应用。</span>`,
    });
  }

  function updateOverall() {
    const rows = gate().querySelectorAll(".onboarding-task");
    if (!rows.length) return;
    let done = 0;
    rows.forEach((row) => {
      if (row.classList.contains("done")) done += 1;
    });
    const bar = document.getElementById("onboarding-overall-bar");
    const text = document.getElementById("onboarding-overall-text");
    if (bar) bar.style.width = `${Math.round((done / rows.length) * 100)}%`;
    if (text) text.textContent = `${done} / ${rows.length}`;
  }

  function updateTask(key, percent, state, detail) {
    const row = gate().querySelector(`.onboarding-task[data-task="${key}"]`);
    if (!row) return;
    const pct = Math.max(0, Math.min(100, Math.round(Number(percent) || 0)));
    const bar = row.querySelector(".onboarding-progress-track span");
    if (bar) bar.style.width = `${state === "done" ? 100 : pct}%`;
    row.classList.toggle("done", state === "done");
    row.classList.toggle("failed", state === "failed");
    row.classList.toggle("running", state === "running");
    const stateEl = row.querySelector(".onboarding-task-state");
    if (stateEl) {
      stateEl.textContent = {
        waiting: "等待中",
        running: "下载中",
        done: "已完成",
        failed: "失败",
        skipped: "已跳过",
      }[state] || state;
    }
    const detailEl = row.querySelector(".onboarding-task-detail");
    if (detailEl) detailEl.textContent = detail || "";
    updateOverall();
  }

  async function runChromium(taskKey) {
    updateTask(taskKey, 0, "running", "正在获取版本信息…");
    try {
      await API.must("start_chromium_download");
    } catch (error) {
      updateTask(taskKey, 0, "failed", error.message || "无法开始下载");
      return false;
    }
    const deadline = Date.now() + 30 * 60 * 1000;
    while (Date.now() < deadline) {
      await sleep(600);
      try {
        const result = await API.call("get_chromium_download_status");
        const download = (result && result.download) || {};
        if (download.state === "downloading") {
          const percent = Number(download.percent || 0);
          const bytes = Number(download.downloaded || 0);
          const total = Number(download.total || 0);
          updateTask(
            taskKey,
            percent,
            "running",
            total ? `${percent}% · ${UI.formatBytes(bytes)} / ${UI.formatBytes(total)}` : `${percent}%`
          );
        } else if (download.state === "completed") {
          updateTask(taskKey, 100, "done", download.path || "已完成");
          return true;
        } else if (download.state === "failed") {
          updateTask(taskKey, 0, "failed", download.error || "下载失败");
          return false;
        } else if (download.state === "idle") {
          updateTask(taskKey, 0, "failed", "下载未启动");
          return false;
        }
      } catch (error) {
        updateTask(taskKey, 0, "failed", error.message || "读取下载状态失败");
        return false;
      }
    }
    updateTask(taskKey, 0, "failed", "下载超时");
    return false;
  }

  async function runModel(taskKey, modelId) {
    updateTask(taskKey, 0, "running", "正在选择下载源…");
    try {
      await API.must("start_model_download", modelId, info.default_model_dir || "", "auto");
    } catch (error) {
      updateTask(taskKey, 0, "failed", error.message || "无法开始下载");
      return false;
    }
    const deadline = Date.now() + 120 * 60 * 1000;
    while (Date.now() < deadline) {
      await sleep(600);
      try {
        const result = await API.call("get_model_download_status");
        const download = (result && result.download) || {};
        if (download.state === "downloading" || download.state === "cancelling") {
          const percent = Number(download.progress || 0);
          const bytes = Number(download.current_bytes || 0);
          const total = Number(download.current_total || 0);
          const source = download.mirror_name ? ` · ${download.mirror_name}` : "";
          updateTask(
            taskKey,
            percent,
            "running",
            `${percent}% · ${download.current_file || ""}${total ? ` · ${UI.formatBytes(bytes)} / ${UI.formatBytes(total)}` : ""}${source}`
          );
        } else if (download.state === "completed") {
          updateTask(taskKey, 100, "done", download.target_dir || "已完成");
          return true;
        } else if (download.state === "failed") {
          updateTask(taskKey, 0, "failed", download.error || "下载失败");
          return false;
        } else if (download.state === "cancelled") {
          updateTask(taskKey, 0, "failed", "下载已取消");
          return false;
        } else if (download.state === "idle") {
          updateTask(taskKey, 0, "failed", "下载未启动");
          return false;
        }
      } catch (error) {
        updateTask(taskKey, 0, "failed", error.message || "读取下载状态失败");
        return false;
      }
    }
    updateTask(taskKey, 0, "failed", "下载超时");
    return false;
  }

  function renderDone(results, skipped, llmLabel) {
    const rows = results.map((item) => `
      <div class="onboarding-result ${item.ok ? "ok" : "bad"}">
        <strong>${item.ok ? "✓" : "!"}</strong>
        <span>${escapeHtml(item.label)}</span>
        <span class="form-help">${escapeHtml(item.detail || "")}</span>
      </div>`).join("");
    const llmRow = llmLabel
      ? `<div class="onboarding-result ${llmLabel === "稍后设置" ? "bad" : "ok"}">
          <strong>${llmLabel === "稍后设置" ? "!" : "✓"}</strong>
          <span>大语言模型</span>
          <span class="form-help">${escapeHtml(llmLabel)}</span>
        </div>`
      : "";
    gate().innerHTML = card({
      step: 3,
      badge: `<span class="badge ${info.is_windows ? "success" : "warning"}">${escapeHtml(platformLabel())}</span>`,
      title: skipped ? "已跳过初始化" : "初始化完成",
      subtitle: skipped
        ? "之后可以在「模型下载」和「操作指南」里随时准备这些组件。"
        : "可以进入 llmFWL 了；失败的项目可以在「模型下载」里重试，大模型配置可在首页修改。",
      body: `
        <div class="onboarding-results">${rows}${llmRow || (!rows ? '<p class="form-help">没有选择需要下载的组件。</p>' : "")}</div>
        <div class="onboarding-section-head"><h3>接下来</h3></div>
        <ol class="onboarding-next">
          <li>打开内置浏览器，登录学习通 / U校园 / 智慧树。</li>
          <li>回到首页选择要执行的网页，展开常用配置后再启动模块。</li>
          <li>需要排错时看「操作指南」和「日志」，也可以在这里重新运行引导。</li>
        </ol>`,
      footer: `<button class="btn btn-primary" id="onboarding-enter" type="button">进入 llmFWL</button>`,
    });
    document.getElementById("onboarding-enter").addEventListener("click", () => {
      close();
      if (finish) finish();
    });
  }

  function llmStatusBadge(llm) {
    const ollama = (llm && llm.ollama) || {};
    if (ollama.running) return '<span class="badge success">Ollama 正在运行</span>';
    if (ollama.installed) return '<span class="badge warning">Ollama 已安装，未启动</span>';
    return '<span class="badge">未检测到 Ollama</span>';
  }

  function renderLlmPanel(mode, llm, hasKey) {
    const panel = gate().querySelector("#onboarding-llm-panel");
    if (!panel) return;
    const ollama = llm.ollama || {};
    const deepseek = llm.deepseek || {};
    if (mode === "ollama") {
      const endpoint = String(ollama.endpoint || "http://127.0.0.1:11434").replace(/\/+$/, "");
      const baseUrl = llm.provider_mode === "ollama" && llm.base_url
        ? llm.base_url
        : `${endpoint}/v1`;
      const model = llm.provider_mode === "ollama" && llm.model
        ? llm.model
        : "qwen2.5vl:7b";
      const status = ollama.running
        ? `服务正在运行，检测到 ${(ollama.models || []).length} 个本地模型。`
        : ollama.installed
          ? "已安装 Ollama，但服务尚未启动；可以先运行 `ollama serve`，或保存后稍后再用。"
          : "未检测到 Ollama。可以先去官网安装，或点「稍后设置」。";
      panel.innerHTML = `
        <div class="onboarding-llm-note">
          <div>${escapeHtml(status)}</div>
          ${ollama.installed ? "" : '<button class="btn btn-sm" type="button" data-open-external="https://ollama.com/download">打开 Ollama 下载页</button>'}
        </div>
        <div class="form-group">
          <label class="form-label" for="onboarding-llm-base">服务地址</label>
          <input class="input" id="onboarding-llm-base" value="${escapeHtml(baseUrl)}">
        </div>
        <div class="form-group">
          <label class="form-label" for="onboarding-llm-model">模型名称</label>
          <input class="input" id="onboarding-llm-model" value="${escapeHtml(model)}">
          <div class="form-help">推荐 qwen2.5vl:7b；需要先在本机拉取该模型。</div>
        </div>`;
    } else {
      const baseUrl = llm.provider_mode === "cloud" && llm.base_url
        ? llm.base_url
        : (deepseek.base_url || "https://api.deepseek.com");
      const model = llm.provider_mode === "cloud" && llm.model
        ? llm.model
        : (deepseek.model || "deepseek-flash");
      const protocol = ["auto", "openai", "anthropic"].includes(llm.api_protocol)
        ? llm.api_protocol
        : "auto";
      panel.innerHTML = `
        <div class="onboarding-llm-note">
          <div>支持任意 OpenAI 或 Anthropic 协议地址（默认填 DeepSeek，也可替换为 Claude/中转站地址）。</div>
          <button class="btn btn-sm" type="button" data-open-external="${escapeHtml(deepseek.api_key_url || "https://platform.deepseek.com/api_keys")}">获取 DeepSeek API Key</button>
        </div>
        <div class="form-group">
          <label class="form-label" for="onboarding-llm-protocol">接口协议</label>
          <select class="input" id="onboarding-llm-protocol">
            <option value="auto" ${protocol === "auto" ? "selected" : ""}>自动识别（OpenAI / Anthropic）</option>
            <option value="openai" ${protocol === "openai" ? "selected" : ""}>OpenAI 兼容协议</option>
            <option value="anthropic" ${protocol === "anthropic" ? "selected" : ""}>Anthropic 协议（Claude）</option>
          </select>
        </div>
        <div class="form-group">
          <label class="form-label" for="onboarding-llm-base">API 地址</label>
          <input class="input" id="onboarding-llm-base" value="${escapeHtml(baseUrl)}">
        </div>
        <div class="form-group">
          <label class="form-label" for="onboarding-llm-model">模型名称</label>
          <input class="input" id="onboarding-llm-model" value="${escapeHtml(model)}">
        </div>
        <div class="form-group">
          <label class="form-label" for="onboarding-llm-key">API Key</label>
          <input class="input" id="onboarding-llm-key" type="password" autocomplete="off" placeholder="${hasKey ? "已配置；留空保留现有 Key" : "sk-..."}">
          ${hasKey ? '<div class="form-help">已保存过 Key；留空不会覆盖。</div>' : ""}
        </div>`;
    }
    panel.querySelectorAll("[data-open-external]").forEach((button) => {
      button.addEventListener("click", async () => {
        try {
          await API.must("open_external", button.dataset.openExternal);
        } catch (error) {
          UI.toast(error.message || "无法打开链接", "error");
        }
      });
    });
  }

  function renderLlmStep(results, selected) {
    const llm = info.llm || {};
    const ollama = llm.ollama || {};
    const hasKey = Boolean(llm.has_api_key);
    const initialMode = llm.provider_mode === "ollama"
      ? "ollama"
      : (hasKey ? "cloud" : (llm.recommended === "ollama" ? "ollama" : "cloud"));
    gate().innerHTML = card({
      step: 2,
      badge: llmStatusBadge(llm),
      title: "配置大语言模型",
      subtitle: "最后一步：选择模型来源。保存后可在首页随时修改，也可以暂时跳过。",
      body: `
        <div class="onboarding-llm-status">
          <div><strong>Ollama</strong> ${llmStatusBadge(llm)}</div>
          <div><strong>DeepSeek API</strong> ${hasKey ? '<span class="badge success">已配置 Key</span>' : '<span class="badge warning">未配置 Key</span>'}</div>
        </div>
        <div class="onboarding-llm-modes">
          <label class="onboarding-mode">
            <input type="radio" name="onboarding-llm" value="ollama" ${initialMode === "ollama" ? "checked" : ""}>
            <span><strong>本地 Ollama</strong><small>免费、离线；需要本机安装并启动 Ollama。</small></span>
          </label>
          <label class="onboarding-mode">
            <input type="radio" name="onboarding-llm" value="cloud" ${initialMode === "cloud" ? "checked" : ""}>
            <span><strong>DeepSeek API</strong><small>填写 API Key 即可使用，适合不想本地部署的用户。</small></span>
          </label>
        </div>
        <div id="onboarding-llm-panel"></div>`,
      footer: `
        <button class="btn" id="onboarding-llm-skip" type="button">稍后设置</button>
        <button class="btn btn-primary" id="onboarding-llm-save" type="button">保存并继续</button>`,
      footnote: "保存后可在「首页 → 模型配置」测试连接。Ollama 服务未启动时会保存配置但暂不可用。",
    });
    const radios = gate().querySelectorAll('input[name="onboarding-llm"]');
    const refreshPanel = () => {
      const mode = gate().querySelector('input[name="onboarding-llm"]:checked')?.value || "cloud";
      renderLlmPanel(mode, llm, hasKey);
    };
    radios.forEach((radio) => radio.addEventListener("change", refreshPanel));
    refreshPanel();

    let saving = false;
    const save = async () => {
      if (saving) return;
      saving = true;
      const saveButton = document.getElementById("onboarding-llm-save");
      saveButton.disabled = true;
      try {
        const mode = gate().querySelector('input[name="onboarding-llm"]:checked')?.value || "cloud";
        const baseUrl = (document.getElementById("onboarding-llm-base")?.value || "").trim();
        const model = (document.getElementById("onboarding-llm-model")?.value || "").trim();
        const values = { provider_mode: mode };
        if (mode === "ollama") {
          values.api_protocol = "openai";
          values.base_url = baseUrl || "http://localhost:11434/v1";
          values.model = model || "qwen2.5vl:7b";
          values.api_key = null;
        } else {
          const key = (document.getElementById("onboarding-llm-key")?.value || "").trim();
          const protocol = document.getElementById("onboarding-llm-protocol")?.value || "auto";
          if (!key && !hasKey) throw new Error("请填写 API Key，或点「稍后设置」");
          values.api_protocol = protocol;
          values.base_url = baseUrl || llm.deepseek?.base_url || "https://api.deepseek.com";
          values.model = model || llm.deepseek?.model || "deepseek-flash";
          if (key) values.api_key = key;
        }
        await API.must("save_settings", "llm", values);
        await API.must("complete_onboarding", { ...selected, llm: mode, skipped: false });
        renderDone(results, false, mode === "ollama" ? "本地 Ollama" : "DeepSeek API");
      } catch (error) {
        UI.toast(error.message || "无法保存大模型配置", "error", 6000);
      } finally {
        saving = false;
        if (saveButton) saveButton.disabled = false;
      }
    };
    document.getElementById("onboarding-llm-save").addEventListener("click", () => void save());
    document.getElementById("onboarding-llm-skip").addEventListener("click", async () => {
      try {
        await API.must("complete_onboarding", { ...selected, llm: "skip", skipped: false });
        renderDone(results, false, "稍后设置");
      } catch (error) {
        UI.toast(error.message || "无法保存引导状态", "error");
      }
    });
  }

  async function start() {
    if (running) return;
    running = true;
    const selected = {
      chromium: Boolean(document.getElementById("onboarding-chromium")?.checked),
      asr: Boolean(document.getElementById("onboarding-asr")?.checked),
      tts: Boolean(document.getElementById("onboarding-tts")?.checked),
    };
    const tasks = [];
    if (selected.chromium) tasks.push({ key: "chromium", label: "内置 Chromium（开发版）" });
    if (selected.asr) tasks.push({ key: "asr", label: "语音转文字模型" });
    if (selected.tts) {
      tasks.push({ key: "tts-en", label: "文字转语音：Kokoro 英文" });
      tasks.push({ key: "tts-zh", label: "文字转语音：Kokoro 中文" });
    }
    if (!tasks.length) {
      running = false;
      renderLlmStep([], selected);
      return;
    }
    renderProgress(tasks);
    const results = [];
    if (selected.chromium) {
      const ok = await runChromium("chromium");
      results.push({ ok, label: "内置 Chromium（开发版）", detail: ok ? "已安装" : "未完成" });
    }
    if (selected.asr) {
      const ok = await runModel("asr", "faster-whisper-base");
      results.push({ ok, label: "语音转文字模型", detail: ok ? "已安装" : "未完成" });
    }
    if (selected.tts) {
      const en = await runModel("tts-en", "kokoro-en");
      results.push({ ok: en, label: "文字转语音：Kokoro 英文", detail: en ? "已安装" : "未完成" });
      const zh = await runModel("tts-zh", "kokoro-zh");
      results.push({ ok: zh, label: "文字转语音：Kokoro 中文", detail: zh ? "已安装" : "未完成" });
    }
    running = false;
    renderLlmStep(results, selected);
  }

  async function show(callback) {
    running = false;
    finish = callback || null;
    const element = gate();
    if (!element) {
      if (finish) finish();
      return;
    }
    element.hidden = false;
    element.innerHTML = '<div class="onboarding-card"><div class="onboarding-loading page-loading"><span class="spinner"></span> 正在读取系统信息…</div></div>';
    try {
      const result = await API.must("get_onboarding");
      if (!result.required) {
        close();
        if (finish) finish();
        return;
      }
      info = result;
      renderOptions();
    } catch (error) {
      element.innerHTML = `
        <div class="onboarding-card" role="dialog" aria-modal="true">
          <div class="onboarding-inner">
            <h2>无法初始化</h2>
            <p class="onboarding-sub">${escapeHtml(error.message || "无法读取系统信息")}</p>
            <div class="onboarding-actions">
              <button class="btn" id="onboarding-retry" type="button">重试</button>
              <button class="btn btn-primary" id="onboarding-skip-error" type="button">跳过</button>
            </div>
          </div>
        </div>`;
      document.getElementById("onboarding-retry").addEventListener("click", () => void show(finish));
      document.getElementById("onboarding-skip-error").addEventListener("click", () => void skip());
    }
  }

  function close() {
    const element = gate();
    if (element) {
      element.hidden = true;
      element.innerHTML = "";
    }
  }

  window.Onboarding = { show };
})();
