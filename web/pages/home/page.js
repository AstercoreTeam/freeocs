/**
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 */

/* Home page: pick a website, press "开始", watch the run. */

(function () {
  "use strict";

  // The last opened site is stored by the backend (data/ui-state.json); the
  // home page keeps it in memory for the current render only.
  const uiState = { lastSite: "" };
  const LOG_ROWS = 6;

  function statusLabel(state) {
    if (state && state.running) return "运行中";
    if (state && state.state === "stopping") return "停止中";
    if (state && state.state === "waiting") return "等待操作";
    if (state && state.state === "error") return "错误";
    return "未运行";
  }

  function statusClass(state) {
    if (state && state.running) return "success";
    if (state && state.state === "stopping") return "warning";
    if (state && state.state === "waiting") return "warning";
    if (state && state.state === "error") return "danger";
    return "";
  }

  function siteBadge(module) {
    if (!module) return { text: "模块未加载", cls: "" };
    if (module.available === false) return { text: "缺少依赖", cls: "danger" };
    const state = module.state || {};
    return { text: statusLabel(state), cls: statusClass(state) };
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

  function mount(target, initialHome, sections, initialValues, initialVoiceSample, modelCatalog) {
    let home = initialHome;
    let values = initialValues;
    let voiceSample = initialVoiceSample;
    const catalogModels = new Map(
      (Array.isArray(modelCatalog) ? modelCatalog : []).map((model) => [model.id, model])
    );
    hydrateSelectedSite(initialHome);

    let selectedSiteId =
      new URLSearchParams(window.location.search).get("site") || readSelectedSite();
    let events = Array.isArray(home.events) ? home.events.slice() : [];
    let polling = false;
    let destroyed = false;
    let lastSetupSig = "";
    let lastRunSig = "";
    let lastLogsSig = "";
    let lastMemorySig = "";
    let lastUsageSig = "";
    let quickOpen = false;
    let voiceOpen = false;
    let modelCard = null;

    const sites = home.websites || [];
    if (!sites.some((site) => site.id === selectedSiteId)) selectedSiteId = "";

    target.innerHTML = `
      <div class="page-header">
        <div>
          <h1 class="page-title">首页</h1>
          <p class="page-subtitle">挑个想刷的网站点“开始”，剩下的交给专用浏览器自动搞定。</p>
        </div>
        <div class="home-page-actions">
          <button class="btn btn-sm" data-action="guide">操作指南</button>
        </div>
      </div>

      <div class="home-setup" id="home-setup" hidden></div>

      <section class="card home-step">
        <div class="home-step-head">
          <span class="home-step-num">1</span>
          <div class="home-step-title">
            <h2 class="card-title">选择网站</h2>
            <p class="card-subtitle">点一下选中网站，再点下面的“开始”；双击还能直接进控制台。</p>
          </div>
        </div>
        <div class="home-site-grid" id="home-site-grid"></div>
      </section>

      <div id="home-flow" class="home-flow-stack"></div>

      <section class="card home-step home-run">
        <div class="home-step-head">
          <div class="home-step-title">
            <h2 class="card-title">运行情况</h2>
            <p class="card-subtitle">正在跑的模块和最近动态都在这；想看全量记录可以去“日志”页。</p>
          </div>
          <button class="btn btn-sm btn-ghost" data-action="logs">全部日志</button>
        </div>
        <div class="home-run-grid">
          <div class="home-run-block">
            <div class="home-run-label">运行中的模块</div>
            <div class="home-run-list" data-role="running-modules"></div>
          </div>
          <div class="home-run-block">
            <div class="home-run-label">最近日志</div>
            <ol class="home-feed" data-role="logs" aria-live="polite"></ol>
          </div>
        </div>
      </section>

      <section class="card home-step home-model-config" id="home-model-card">
        <div class="home-step-head">
          <div class="home-step-title">
            <h2 class="card-title">模型配置</h2>
            <p class="card-subtitle">云端 API 和本地 Ollama 走同一套接口，配好一次就能一直用。</p>
          </div>
          <div class="flex gap-8">
            <button class="btn btn-sm" data-action="toggle-model-edit">修改</button>
            <button class="btn btn-sm btn-ghost" data-action="llm-models">本地模型</button>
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
            <div class="form-group" data-role="protocol-group">
              <label class="form-label" for="home-llm-protocol">接口协议</label>
              <select class="input" id="home-llm-protocol">
                <option value="auto">自动识别（OpenAI / Anthropic）</option>
                <option value="openai">OpenAI 兼容协议</option>
                <option value="anthropic">Anthropic 协议（Claude）</option>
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

      <details class="card home-extra" id="home-extra">
        <summary>系统信息 · 内存占用与 Token 消耗</summary>
        <div class="home-extra-grid">
          <section>
            <div class="home-run-label">
              内存占用 <span class="badge primary" data-role="memory-total">0 B</span>
            </div>
            <div data-role="memory"></div>
          </section>
          <section>
            <div class="home-run-label">
              Token 消耗
              <button class="btn btn-sm btn-ghost" data-action="usage-settings">单价/限额</button>
            </div>
            <div data-role="usage"></div>
          </section>
        </div>
      </details>`;

    const setupRoot = target.querySelector("#home-setup");
    const siteGrid = target.querySelector("#home-site-grid");
    const flow = target.querySelector("#home-flow");
    const runsRoot = target.querySelector('[data-role="running-modules"]');
    const logsRoot = target.querySelector('[data-role="logs"]');
    const memoryRoot = target.querySelector('[data-role="memory"]');
    const memoryTotalBadge = target.querySelector('[data-role="memory-total"]');
    const usageRoot = target.querySelector('[data-role="usage"]');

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

    // Local, downloadable models a capability needs, keyed by its active
    // provider.  Cloud providers (asr_openai / tts_openai / tts_system) need
    // nothing on disk, so they are simply absent here.
    const CAPABILITY_MODELS = {
      "media.asr": { asr_whisper: ["faster-whisper-base"] },
      "media.tts": { tts_kokoclone: ["kokoro-en", "kokoro-zh", "kanade", "vocoder"] },
    };

    function neededModels(module) {
      if (!module) return [];
      const requiredCaps = new Set(module.requires || []);
      const optionalCaps = new Set(module.optional_requires || []);
      const bindings = home.capabilities || {};
      const models = new Map();
      for (const capability of new Set([...requiredCaps, ...optionalCaps])) {
        const provider = bindings[capability] || "";
        const ids = (CAPABILITY_MODELS[capability] || {})[provider] || [];
        for (const id of ids) {
          const required = requiredCaps.has(capability);
          const existing = models.get(id);
          if (existing) {
            existing.required = existing.required || required;
            continue;
          }
          const meta = catalogModels.get(id) || {};
          models.set(id, { id, name: meta.name || id, required });
        }
      }
      return Array.from(models.values()).sort(
        (left, right) => Number(right.required) - Number(left.required)
      );
    }

    function needsHtml(module) {
      if (!module) return "";
      const models = neededModels(module);
      if (!models.length) {
        return '<p class="form-help home-needs-empty">这个网站只用云端大模型，不需要下载本地模型。</p>';
      }
      const chips = models.map((model) => `
        <button type="button" class="home-need ${model.required ? "is-required" : "is-optional"}"
          data-model-id="${UI.escapeHtml(model.id)}"
          title="打开“模型下载”并定位到 ${UI.escapeHtml(model.name)}">
          <span>${UI.escapeHtml(model.name)}</span>
          ${model.required ? "" : '<span class="home-need-tag">用到才需要</span>'}
        </button>`).join("");
      return `
        <div class="home-needs">
          <span class="home-needs-label">需要模型</span>
          <span class="home-needs-list">${chips}</span>
        </div>`;
    }

    // "需要模型" chips report whether the files are already on disk.
    const modelInstallCache = new Map();

    function paintNeedState(chip, status) {
      chip.querySelectorAll(".home-need-state").forEach((node) => node.remove());
      if (!status) return;
      const tag = document.createElement("span");
      tag.className = `home-need-state ${status.installed ? "is-ok" : "is-missing"}`;
      tag.textContent = status.installed ? "已安装" : "未安装";
      chip.appendChild(tag);
      chip.classList.toggle("is-installed", Boolean(status.installed));
      chip.classList.toggle("is-missing", !status.installed);
      const name = status.name || chip.dataset.modelId || "";
      chip.title = status.installed
        ? `${name} 已安装，点击查看`
        : `${name} 未安装，点击去下载`;
    }

    async function checkModelInstalled(chip, { force = false } = {}) {
      const modelId = chip.dataset.modelId;
      if (!modelId) return;
      const cached = !force && modelInstallCache.get(modelId);
      if (cached) {
        paintNeedState(chip, cached);
        return;
      }
      if (chip.dataset.checking === "1") return;
      chip.dataset.checking = "1";
      chip.classList.add("is-checking");
      try {
        const result = await API.call("check_model_installed", modelId);
        if (result && result.ok) {
          modelInstallCache.set(modelId, result);
          paintNeedState(chip, result);
        }
      } catch (error) {
        // Status hints are best effort; the chip still works as a link.
      } finally {
        chip.dataset.checking = "0";
        chip.classList.remove("is-checking");
      }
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
        description: "直接在首页调整；完整选项仍在控制台和设置页。",
        fields,
      };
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

    // -- setup checklist ---------------------------------------------------
    function renderSetup() {
      const llm = home.llm || {};
      const bridge = home.bridge || {};
      const failures = home.module_failures || [];
      const items = [];
      if (failures.length) {
        const names = failures.map((item) => item.name).join("、");
        const reason = String((failures.find((item) => item.error) || {}).error || "");
        const short = reason.length > 90 ? `${reason.slice(0, 90)}…` : reason;
        items.push({
          id: "failures",
          text: `${names} 加载失败${short ? `：${short}` : ""}`,
          label: "查看日志",
          level: "danger",
        });
      }
      if (!llm.configured) {
        items.push({
          id: "llm",
          text: "🤚token来！🖐️点击->去配置模型",
          label: "去配置",
          level: "warn",
        });
      }
      if (bridge.stale) {
        items.push({
          id: "stale",
          text: "浏览器插件版本过旧，抓取音频等新功能会失败，需要重新加载一次。",
          label: "处理方法",
          level: "warn",
        });
      }

      const sig = items.map((item) => item.id).join(",");
      setupRoot.hidden = !items.length;
      if (sig === lastSetupSig) return;
      lastSetupSig = sig;
      if (!items.length) {
        setupRoot.innerHTML = "";
        return;
      }
      setupRoot.innerHTML = items.map((item) => `
        <div class="home-setup-row">
          <span class="dot ${item.level === "danger" ? "bad" : "warn"}"></span>
          <span class="home-setup-text">${UI.escapeHtml(item.text)}</span>
          <button class="btn btn-sm" data-setup="${UI.escapeHtml(item.id)}">${UI.escapeHtml(item.label)}</button>
        </div>`).join("");
      setupRoot.querySelectorAll("[data-setup]").forEach((button) => {
        button.addEventListener("click", () => {
          const id = button.dataset.setup;
          if (id === "llm") {
            if (modelCard) modelCard.expand();
            const card = target.querySelector("#home-model-card");
            if (card) card.scrollIntoView({ behavior: "smooth", block: "center" });
          } else if (id === "stale") {
            App.navigate("guide");
          } else if (id === "failures") {
            App.navigate("logs");
          } else {
            App.navigate("apps");
          }
        });
      });
    }

    // -- website picker ----------------------------------------------------
    function renderSites() {
      if (!sites.length) {
        siteGrid.innerHTML = UI.empty("暂无可执行的网页，请先在“应用与插件”中启用模块。");
        return;
      }
      siteGrid.innerHTML = sites.map((site) => {
        const badge = siteBadge(findModule(site));
        const selected = site.id === selectedSiteId;
        return `
          <button type="button" class="home-site-chip ${selected ? "is-selected" : ""}"
            data-site="${UI.escapeHtml(site.id)}" aria-pressed="${selected ? "true" : "false"}"
            title="${UI.escapeHtml(site.description || "")}">
            <span class="home-site-name">${UI.escapeHtml(site.name)}</span>
            <span class="badge ${badge.cls}">${UI.escapeHtml(badge.text)}</span>
          </button>`;
      }).join("");
    }

    // Delegated on the container: selecting a site re-renders the chips, and a
    // per-button listener would break the second click of a double-click.
    siteGrid.addEventListener("click", (event) => {
      const chip = event.target.closest("[data-site]");
      if (!chip) return;
      const siteId = chip.dataset.site;
      if (siteId === selectedSiteId) return;
      selectedSiteId = siteId;
      writeSelectedSite(siteId);
      renderSites();
      renderFlow();
    });
    siteGrid.addEventListener("dblclick", (event) => {
      const chip = event.target.closest("[data-site]");
      if (!chip) return;
      const site = siteById(chip.dataset.site);
      if (site) void openConsole(siteModuleId(site));
    });

    function updateSiteStates() {
      for (const site of sites) {
        const button = siteGrid.querySelector(`[data-site="${CSS.escape(site.id)}"]`);
        if (!button) continue;
        const badge = button.querySelector(".badge");
        if (!badge) continue;
        const info = siteBadge(findModule(site));
        badge.textContent = info.text;
        badge.className = `badge ${info.cls}`;
      }
      updateFlowState();
    }

    // -- step 2: start -----------------------------------------------------
    function flowHint(module, state) {
      if (!module) return "模块没有加载，请到“应用与插件”确认它已启用。";
      if (module.available === false) {
        const missing = (module.missing || []).join("、") || "未知能力";
        return `缺少依赖：${missing}；请先在“应用与插件”中处理。`;
      }
      if (state.running && state.state === "waiting") {
        return "已启动，正在等待浏览器页面连接（浏览器窗口会自动打开）。";
      }
      if (state.state === "stopping") {
        return "正在停止…页面确认后就会显示“已停止”。";
      }
      if (state.running) return "运行中；可以最小化窗口，进度会显示在下面的“运行情况”里。";
      return "打开后请手动登录，然后打开对应的课程页面在开始。";
    }

    function updateFlowState() {
      const site = siteById(selectedSiteId);
      if (!site || !flow) return;
      const module = findModule(site);
      const state = (module && module.state) || {};
      const running = Boolean(state.running);
      const stopping = state.state === "stopping";
      const badge = flow.querySelector('[data-role="module-badge"]');
      const start = flow.querySelector('[data-action="start"]');
      const stop = flow.querySelector('[data-action="stop"]');
      const launch = flow.querySelector('[data-action="launch"]');
      const hint = flow.querySelector('[data-role="start-hint"]');
      if (badge) {
        const info = siteBadge(module);
        badge.textContent = info.text;
        badge.className = `badge ${info.cls}`;
      }
      if (start) {
        start.disabled = !module || module.available === false || running || stopping;
        start.textContent = stopping ? "停止中…" : (running ? "运行中…" : "开始");
      }
      if (stop) {
        stop.disabled = !module || (!running && !stopping) || stopping;
        stop.textContent = stopping ? "停止中…" : "停止";
      }
      if (launch) launch.hidden = !module || running || stopping;
      if (hint) hint.textContent = flowHint(module, state);
    }

    function voiceDetails() {
      if (ttsProvider() !== "tts_kokoclone") {
        return `
          <p class="form-help home-voice-note">
            当前语音提供者不是克隆语音（${UI.escapeHtml(ttsProviderLabel())}），样本音频暂不生效；
            可在“设置 → 能力绑定”切换为 KokoClone。
          </p>`;
      }
      return `
        <details class="home-more home-voice-details" data-role="voice-details">
          <summary>
            <span>语音样本（可选）</span>
            <span class="home-voice-current" data-role="voice-current"></span>
          </summary>
          <div class="home-more-body">
            <p class="form-help">用于克隆音色：3–10 秒、单人、无背景音乐的清晰人声；也可以直接上传音频。</p>
            <div class="home-voice-actions">
              <button class="btn btn-sm" data-action="voice-upload">上传音频</button>
              <button class="btn btn-sm" data-action="voice-record">朗读示例并录制</button>
              <button class="btn btn-sm btn-ghost" data-action="voice-clear">清除</button>
              <button class="btn btn-sm btn-ghost" data-action="models">模型下载</button>
              <button class="btn btn-sm btn-ghost" data-action="tts-settings">语音设置</button>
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
          </div>
        </details>`;
    }

    function renderFlow() {
      voiceCtrl.stopRecording(false);
      voiceCtrl.resetRecorder();
      const site = siteById(selectedSiteId);
      if (!site) {
        flow.innerHTML = `
          <section class="card home-step home-start">
            <div class="home-step-head">
              <span class="home-step-num">2</span>
              <div class="home-step-title">
                <h2 class="card-title">开始</h2>
                <p class="card-subtitle">先在上面挑个网站，这里就会冒出“开始”按钮啦。</p>
              </div>
            </div>
          </section>`;
        return;
      }
      const module = findModule(site);
      const quick = quickSection(site);
      flow.innerHTML = `
        <section class="card home-step home-start">
          <div class="home-step-head">
            <span class="home-step-num">2</span>
            <div class="home-step-title">
              <h2 class="card-title">开始 · ${UI.escapeHtml(site.name)}</h2>
              <p class="card-subtitle">${UI.escapeHtml((module && module.description) || site.description || "")}</p>
            </div>
            <span class="badge" data-role="module-badge"></span>
          </div>
          <div class="home-start-row">
            <button class="btn btn-primary home-start-btn" data-action="start">开始</button>
            <button class="btn" data-action="stop" disabled>停止</button>
            <button class="btn btn-sm btn-ghost" data-action="launch" title="只打开网站，不启动自动化">只打开网页</button>
          </div>
          <p class="home-start-hint" data-role="start-hint"></p>
          <div class="home-start-links">
            <button class="btn btn-sm" data-action="console" ${module ? "" : "disabled"}>打开控制台</button>
            <button class="btn btn-sm" data-action="details" ${module ? "" : "disabled"}>模块详情</button>
            <button class="btn btn-sm btn-ghost" data-action="module-settings" ${module ? "" : "disabled"}>更多设置</button>
          </div>
          ${needsHtml(module)}
          ${quick ? `
          <details class="home-more" data-role="quick-details">
            <summary>常用配置（${quick.fields.length} 项）</summary>
            <div class="home-more-body" data-role="quick-settings"></div>
          </details>` : ""}
          ${needsTts(module) ? voiceDetails() : ""}
        </section>`;

      const quickDetails = flow.querySelector('[data-role="quick-details"]');
      if (quickDetails) {
        quickDetails.open = quickOpen;
        quickDetails.addEventListener("toggle", () => { quickOpen = quickDetails.open; });
        if (quick) {
          SettingsUI.renderSections(
            flow.querySelector('[data-role="quick-settings"]'),
            [quick],
            values,
            reloadValues
          );
        }
      }
      const voiceBox = flow.querySelector('[data-role="voice-details"]');
      if (voiceBox) {
        voiceBox.open = voiceOpen;
        voiceBox.addEventListener("toggle", () => { voiceOpen = voiceBox.open; });
      }

      updateFlowState();
      voiceCtrl.renderVoiceSample();
      bindFlow(site);
    }

    async function reloadValues() {      try {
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
      const start = flow.querySelector('[data-action="start"]');
      if (start) {
        start.addEventListener("click", async () => {
          start.disabled = true;
          start.textContent = "正在启动…";
          try {
            const result = await API.must("start_site", site.id);
            UI.toast(result.message || "已开始", "success", 4000);
            await refreshHome();
          } catch (error) {
            UI.toast(error.message || "无法开始", "error", 7000);
          } finally {
            updateFlowState();
          }
        });
      }

      const stop = flow.querySelector('[data-action="stop"]');
      if (stop) {
        stop.addEventListener("click", async () => {
          stop.disabled = true;
          try {
            await API.must("module_stop", siteModuleId(site));
            UI.toast("正在停止…", "info");
            await refreshHome();
          } catch (error) {
            UI.toast(error.message || "无法停止模块", "error", 6000);
          } finally {
            updateFlowState();
          }
        });
      }

      const launch = flow.querySelector('[data-action="launch"]');
      if (launch) {
        launch.addEventListener("click", async () => {
          launch.disabled = true;
          try {
            const result = await API.must("launch_supported_website", site.id);
            UI.toast(`已在 ${result.browser} 新窗口打开 ${result.site}`, "success");
          } catch (error) {
            UI.toast(error.message || "无法打开网页", "error", 6000);
          } finally {
            launch.disabled = false;
          }
        });
      }

      const consoleButton = flow.querySelector('[data-action="console"]');
      if (consoleButton) consoleButton.addEventListener("click", () => void openConsole(siteModuleId(site)));

      // "需要模型" chips jump to the download page and pulse the matching card.
      const needChips = flow.querySelectorAll("[data-model-id]");
      needChips.forEach((chip) => {
        chip.addEventListener("click", () => {
          App.navigate("models", { highlight: chip.dataset.modelId });
        });
        if (chip.classList.contains("is-required")) {
          // Re-check on hover so a download made in another window shows up.
          chip.addEventListener("pointerenter", () => void checkModelInstalled(chip, { force: true }));
          chip.addEventListener("focus", () => void checkModelInstalled(chip, { force: true }));
        }
      });
      needChips.forEach((chip) => {
        if (chip.classList.contains("is-required")) void checkModelInstalled(chip);
      });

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

    // -- run overview ------------------------------------------------------
    function renderRuns() {
      const modules = ((home.modules && home.modules.items) || []).filter(
        (item) => item.enabled !== false
      );
      const running = modules.filter(
        (item) => item.state && (item.state.running || item.state.state === "stopping")
      );
      const sig = JSON.stringify(running.map((item) => [
        item.id,
        item.state.state,
        item.state.message,
      ]));
      if (sig === lastRunSig) return;
      lastRunSig = sig;

      if (!running.length) {
        runsRoot.innerHTML = '<p class="home-run-empty">当前没有运行中的模块。选一个网站点“开始”，这里会显示进度。</p>';
        return;
      }
      runsRoot.innerHTML = running.map((module) => {
        const state = module.state || {};
        const info = siteBadge(module);
        const stopping = state.state === "stopping";
        const message = state.message || (stopping ? "正在停止…" : "运行中");
        return `
          <div class="home-run-row">
            <span class="home-run-name">${UI.escapeHtml(module.name || module.id)}</span>
            <span class="badge ${info.cls}">${UI.escapeHtml(info.text)}</span>
            <span class="home-run-msg" title="${UI.escapeHtml(message)}">${UI.escapeHtml(message)}</span>
            <button class="btn btn-sm" data-run-stop="${UI.escapeHtml(module.id)}" ${stopping ? "disabled" : ""}>${stopping ? "停止中…" : "停止"}</button>
            <button class="btn btn-sm btn-ghost" data-run-console="${UI.escapeHtml(module.id)}">控制台</button>
          </div>`;
      }).join("");

      runsRoot.querySelectorAll("[data-run-stop]").forEach((button) => {
        button.addEventListener("click", async () => {
          button.disabled = true;
          try {
            await API.must("module_stop", button.dataset.runStop);
            UI.toast("正在停止…", "info");
            await refreshHome();
          } catch (error) {
            UI.toast(error.message || "无法停止模块", "error", 6000);
            button.disabled = false;
          }
        });
      });
      runsRoot.querySelectorAll("[data-run-console]").forEach((button) => {
        button.addEventListener("click", () => void openConsole(button.dataset.runConsole));
      });
    }

    function renderLogs() {
      const recent = events.slice()
        .sort((a, b) => Number(b.seq || 0) - Number(a.seq || 0))
        .slice(0, LOG_ROWS);
      const sig = recent.map((item) => item.seq).join(",");
      if (sig === lastLogsSig) return;
      lastLogsSig = sig;
      logsRoot.innerHTML = recent.length
        ? recent.map((event) => {
          const level = ["error", "warn", "warning", "debug"].includes(event.level)
            ? event.level
            : "info";
          return `
            <li class="home-feed-row">
              <time>${UI.escapeHtml(UI.formatTime(event.ts))}</time>
              <span class="home-feed-level level-${UI.escapeHtml(level)}">${UI.escapeHtml(level.toUpperCase())}</span>
              <span class="home-feed-msg" title="${UI.escapeHtml(event.source || "core")}">${UI.escapeHtml(event.message || "")}</span>
            </li>`;
        }).join("")
        : '<li class="home-feed-empty">暂无日志</li>';
    }

    function renderMemory() {
      const mem = home.memory || {};
      if (memoryTotalBadge) memoryTotalBadge.textContent = UI.formatBytes(mem.total_bytes || 0);
      if (!memoryRoot) return;
      const sig = JSON.stringify([
        mem.python_bytes || 0,
        mem.chromium_bytes || 0,
        mem.models_bytes || 0,
        mem.chromium_processes || 0,
        mem.model_names || [],
      ]);
      if (sig === lastMemorySig) return;
      lastMemorySig = sig;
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

    function renderUsage() {
      const sig = JSON.stringify(home.usage || {});
      if (sig === lastUsageSig) return;
      lastUsageSig = sig;
      window.HomeUsage.render(usageRoot, home.usage);
    }

    async function refreshHome() {
      try {
        home = await API.must("get_home");
        const latestEvents = Array.isArray(home.events) ? home.events : [];
        if (latestEvents.length) {
          const bySeq = new Map(events.map((item) => [item.seq, item]));
          latestEvents.forEach((item) => bySeq.set(item.seq, item));
          events = Array.from(bySeq.values())
            .sort((a, b) => Number(a.seq || 0) - Number(b.seq || 0))
            .slice(-200);
          renderLogs();
        }
        renderSetup();
        updateSiteStates();
        renderRuns();
        renderMemory();
        renderUsage();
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
    }

    target.querySelector('[data-action="guide"]').addEventListener("click", () => App.navigate("guide"));
    target.querySelector('[data-action="logs"]').addEventListener("click", () => App.navigate("logs"));
    target.querySelector('[data-action="usage-settings"]').addEventListener("click", () => App.navigate("settings", { section: "usage" }));

    renderSites();
    renderFlow();
    renderSetup();
    renderRuns();
    renderLogs();
    renderMemory();
    renderUsage();
    modelCard = window.HomeModelCard.setup({ target, values, getHome: () => home, refreshHome });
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
      const v = App.assetVersion || "20261205-2";
      try {
        await Promise.all([
          App.loadScript(`pages/home/voice.js?v=${v}`),
          App.loadScript(`pages/home/model-card.js?v=${v}`),
          App.loadScript(`pages/home/usage.js?v=${v}`),
        ]);
        const [home, schema, settings, voice, catalog] = await Promise.all([
          API.must("get_home"),
          API.must("get_settings_schema"),
          API.must("get_settings_values"),
          API.must("get_voice_sample"),
          API.call("get_model_download_catalog").catch(() => ({ models: [] })),
        ]);
        return mount(
          target,
          home,
          schema.sections || [],
          settings.values || {},
          voice.sample || {},
          (catalog && catalog.models) || []
        );
      } catch (error) {
        target.innerHTML = `<div class="card">${UI.empty(error.message || "无法读取首页", "!")}</div>`;
        return { destroy: () => {} };
      }
    },
  });
})();
