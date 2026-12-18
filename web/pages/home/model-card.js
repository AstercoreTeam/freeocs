/**
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 */

/* Home page LLM model configuration card. */
(function () {
  "use strict";

  const OLLAMA_URL = "http://localhost:11434/v1";
  const OLLAMA_MODEL = "qwen2.5vl:7b";

  function setup({ target, values, getHome, refreshHome }) {
    const llm = values.llm || {};
    let hasKey = Boolean(llm.__has_value && llm.__has_value.api_key);
    const currentMode = llm.provider_mode === "ollama" ? "ollama" : "cloud";
    const profiles = {
      cloud: {
        baseUrl: currentMode === "cloud" ? (llm.base_url || "https://api.deepseek.com") : "https://api.deepseek.com",
        model: currentMode === "cloud" ? (llm.model || "deepseek-flash") : "deepseek-flash",
      },
      ollama: {
        baseUrl: currentMode === "ollama" ? (llm.base_url || OLLAMA_URL) : OLLAMA_URL,
        model: currentMode === "ollama" ? (llm.model || OLLAMA_MODEL) : OLLAMA_MODEL,
      },
    };
    let activeMode = currentMode;
    let busy = false;

    const modeInput = target.querySelector("#home-llm-mode");
    const protocolInput = target.querySelector("#home-llm-protocol");
    const protocolGroup = target.querySelector('[data-role="protocol-group"]');
    const keyInput = target.querySelector("#home-llm-key");
    const keyGroup = target.querySelector('[data-role="api-key-group"]');
    const urlInput = target.querySelector("#home-llm-url");
    const modelInput = target.querySelector("#home-llm-model");
    const thinkingInput = target.querySelector("#home-llm-thinking");
    const modelHelp = target.querySelector('[data-role="model-help"]');
    const saveButton = target.querySelector('[data-action="save-model"]');
    const testButton = target.querySelector('[data-action="test-model"]');
    const modelSummary = target.querySelector('[data-role="model-summary"]');
    const modelBody = target.querySelector('[data-role="model-body"]');
    const toggleEditButton = target.querySelector('[data-action="toggle-model-edit"]');

    let modelExpanded = !((getHome().llm || {}).configured);

    function renderModelCollapse() {
      const curLlm = getHome().llm || {};
      const isConfigured = Boolean(curLlm.configured);
      const modeLabel = modeInput.value === "ollama" ? "本地 Ollama" : "云端大模型";
      const modelName = modelInput.value.trim() || curLlm.model || "未选择模型";
      if (modelBody) modelBody.hidden = !modelExpanded;
      if (toggleEditButton) toggleEditButton.textContent = modelExpanded ? "收起" : "修改";
      if (modelSummary) {
        modelSummary.hidden = modelExpanded;
        modelSummary.innerHTML = `
          <span class="dot ${isConfigured ? "ok" : "warn"}"></span>
          <span class="home-model-summary-text">${UI.escapeHtml(modeLabel)} · <strong>${UI.escapeHtml(modelName)}</strong></span>`;
      }
    }

    if (toggleEditButton) {
      toggleEditButton.addEventListener("click", () => {
        modelExpanded = !modelExpanded;
        renderModelCollapse();
      });
    }

    function renderMode() {
      const ollama = modeInput.value === "ollama";
      keyGroup.hidden = ollama;
      if (protocolGroup) protocolGroup.hidden = ollama;
      keyInput.placeholder = hasKey ? "已配置；留空可保留现有 Key" : "云端服务 API Key";
      modelHelp.textContent = ollama
        ? `请先启动 Ollama。推荐模型：${OLLAMA_MODEL}；点击“本地模型”可拉取。`
        : "支持任意 OpenAI（/chat/completions）或 Anthropic（/v1/messages）兼容地址，按需选择协议或保持自动识别。";
    }

    modeInput.value = currentMode;
    if (protocolInput) {
      const proto = String(llm.api_protocol || "auto").toLowerCase();
      protocolInput.value = ["auto", "openai", "anthropic"].includes(proto) ? proto : "auto";
    }
    urlInput.value = profiles[currentMode].baseUrl;
    modelInput.value = profiles[currentMode].model;
    thinkingInput.checked = llm.deep_thinking === true;
    renderMode();
    renderModelCollapse();

    modeInput.addEventListener("change", () => {
      profiles[activeMode] = { baseUrl: urlInput.value, model: modelInput.value };
      activeMode = modeInput.value;
      urlInput.value = profiles[activeMode].baseUrl;
      modelInput.value = profiles[activeMode].model;
      renderMode();
    });

    target.querySelector('[data-action="llm-models"]').addEventListener("click", () => App.navigate("models"));

    async function saveModel(test) {
      if (busy) return;
      busy = true;
      saveButton.disabled = true;
      testButton.disabled = true;
      const originalLabel = testButton.textContent;
      if (test) testButton.textContent = "测试中…";
      try {
        const saveValues = {
          provider_mode: modeInput.value,
          api_protocol: modeInput.value === "ollama"
            ? "openai"
            : (protocolInput ? protocolInput.value : "auto"),
          base_url: urlInput.value.trim(),
          model: modelInput.value.trim(),
          deep_thinking: Boolean(thinkingInput.checked),
          api_key: modeInput.value === "ollama" ? null : keyInput.value,
        };
        await API.must("save_settings", "llm", saveValues);
        hasKey = modeInput.value !== "ollama" && (hasKey || Boolean(saveValues.api_key));
        keyInput.value = "";
        renderMode();
        await App.reloadBootstrap();
        if (test) {
          const result = await API.must("test_llm");
          UI.toast(`连接成功：${result.model || modelInput.value}（${result.latency_ms || 0} ms）`, "success");
        } else {
          UI.toast("大模型配置已保存", "success");
        }
        await refreshHome();
        renderModelCollapse();
      } catch (error) {
        UI.toast(error.message || "大模型操作失败", "error", 6000);
      } finally {
        busy = false;
        saveButton.disabled = false;
        testButton.disabled = false;
        testButton.textContent = originalLabel;
      }
    }

    saveButton.addEventListener("click", () => void saveModel(false));
    testButton.addEventListener("click", () => void saveModel(true));

    // The home page's setup checklist jumps here when no model is configured.
    return {
      expand() {
        modelExpanded = true;
        renderModelCollapse();
        if (keyInput) keyInput.focus({ preventScroll: true });
      },
      collapse() {
        modelExpanded = false;
        renderModelCollapse();
      },
    };
  }

  window.HomeModelCard = { setup };
})();
