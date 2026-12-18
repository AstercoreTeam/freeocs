/*
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 */

(function () {
  "use strict";

  const GROUP_META = {
    diagnostics: { title: "只读诊断", badge: "始终开放", cls: "primary" },
    modules: { title: "模块与插件操控", badge: "可控开关", cls: "success" },
    browser: { title: "浏览器桥接操控", badge: "可控开关", cls: "warning" },
  };

  let lastTestResult = null;
  let snippetOpen = false;
  let refreshTimer = null;

  async function copyText(text, label) {
    const value = String(text || "");
    if (!value) return;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(value);
      } else {
        throw new Error("no clipboard api");
      }
      UI.toast(`已复制${label || "内容"}`, "success");
    } catch (_) {
      try {
        const area = document.createElement("textarea");
        area.value = value;
        area.style.position = "fixed";
        area.style.opacity = "0";
        document.body.appendChild(area);
        area.select();
        document.execCommand("copy");
        document.body.removeChild(area);
        UI.toast(`已复制${label || "内容"}`, "success");
      } catch (err) {
        UI.toast(`复制失败：${err.message || err}`, "error");
      }
    }
  }

  function renderPromptSection(data) {
    const promptText = data.prompt || "";
    const httpSnippet = (data.snippets && data.snippets.http) || {};
    const stdioSnippet = (data.snippets && data.snippets.stdio) || {};
    const modeLabel = data.frozen ? "安装版模式" : "源码运行模式";
    const dirLabel = data.work_dir_label || (data.frozen ? "安装目录" : "源代码目录");

    return `
      <section class="card mcp-hero">
        <div class="card-head">
          <div>
            <h2 class="card-title">一句话链接 AI 工具</h2>
            <p class="card-subtitle">复制下方一句话发送给任意支持 MCP 的 AI 工具（如 Antigravity、Claude Code、Codex、DeepSeek Harness 等），即可自动完成接入并校验连接。</p>
          </div>
          <div class="flex gap-8 items-center flex-wrap">
            <span class="badge primary">${UI.escapeHtml(modeLabel)}</span>
            <span class="badge ${data.enabled ? "success" : "danger"}">${data.enabled ? "已就绪 · 127.0.0.1" : "服务已停用"}</span>
          </div>
        </div>

        <div class="mcp-prompt-box mt-8" id="mcp-one-liner">${UI.escapeHtml(promptText)}</div>

        <div class="mcp-prompt-actions">
          <button type="button" class="btn btn-primary" id="mcp-copy-prompt">复制这一句话</button>
          <button type="button" class="btn" id="mcp-copy-endpoint">复制 MCP 地址</button>
          <span class="text-sm muted">${data.require_auth ? "当前已启用 Token 鉴权（提示词已自动带入令牌）" : "当前本机免鉴权（最短提示词）"}</span>
        </div>

        <div class="mcp-endpoint-bar">
          <span class="badge primary">Streamable HTTP</span>
          <code class="mono mcp-endpoint-url">${UI.escapeHtml(data.endpoint || "")}</code>
          <span class="text-sm muted">MCP ${UI.escapeHtml(data.protocol_version || "2025-03-26")}</span>
        </div>

        <div class="mcp-endpoint-bar">
          <span class="badge">${UI.escapeHtml(dirLabel)}</span>
          <code class="mono mcp-endpoint-url">${UI.escapeHtml(data.work_dir || "")}</code>
        </div>

        <details class="mcp-snippet-details" id="mcp-snippet-details" ${snippetOpen ? "open" : ""}>
          <summary>手动配置片段（通用 Streamable HTTP / stdio 兼容桥接）</summary>
          ${httpSnippet.code ? `
            <div class="mcp-snippet-head">
              <strong class="text-sm">${UI.escapeHtml(httpSnippet.label || "Streamable HTTP")}</strong>
              <button type="button" class="btn btn-sm" data-copy-snippet="http">复制 HTTP 配置</button>
            </div>
            <pre class="mcp-code-block mono">${UI.escapeHtml(httpSnippet.code)}</pre>
            ${httpSnippet.note ? `<div class="form-help mt-8">${UI.escapeHtml(httpSnippet.note)}</div>` : ""}
          ` : ""}
          ${stdioSnippet.code ? `
            <div class="mcp-snippet-head">
              <strong class="text-sm">${UI.escapeHtml(stdioSnippet.label || "stdio 桥接")}</strong>
              <button type="button" class="btn btn-sm" data-copy-snippet="stdio">复制 stdio 配置</button>
            </div>
            <pre class="mcp-code-block mono">${UI.escapeHtml(stdioSnippet.code)}</pre>
            ${stdioSnippet.note ? `<div class="form-help mt-8">${UI.escapeHtml(stdioSnippet.note)}</div>` : ""}
          ` : ""}
        </details>
      </section>`;
  }

  function renderSettingsCard(data) {
    return `
      <section class="card">
        <div class="card-head">
          <div>
            <h3 class="card-title">服务开关与权限边界</h3>
            <p class="card-subtitle">仅监听本机回环地址（127.0.0.1），自动拒绝外部网页跨域请求，且不暴露模型 API Key 明文。</p>
          </div>
        </div>

        <div class="mcp-switch-list">
          <div class="mcp-switch-row">
            <div>
              <div class="form-label">启用本地 MCP 服务</div>
              <div class="form-help">关闭后 /mcp 接口立即返回 503，拒绝所有 AI 工具调用。</div>
            </div>
            <label class="switch">
              <input type="checkbox" data-mcp-toggle="enabled" ${data.enabled ? "checked" : ""}>
              <span></span>
            </label>
          </div>

          <div class="mcp-switch-row">
            <div>
              <div class="form-label">允许操控模块与插件</div>
              <div class="form-help">开放启停课程模块、调用模块动作、启停插件及打开课程网站。</div>
            </div>
            <label class="switch">
              <input type="checkbox" data-mcp-toggle="allow_module_control" ${data.allow_module_control ? "checked" : ""}>
              <span></span>
            </label>
          </div>

          <div class="mcp-switch-row">
            <div>
              <div class="form-label">允许操控浏览器桥接</div>
              <div class="form-help">开放读取浏览器标签页、当前页信息、切换/跳转标签页（不含任意 JS 执行）。</div>
            </div>
            <label class="switch">
              <input type="checkbox" data-mcp-toggle="allow_browser_control" ${data.allow_browser_control ? "checked" : ""}>
              <span></span>
            </label>
          </div>

          <div class="mcp-switch-row">
            <div>
              <div class="form-label">启用本机 Bearer Token 鉴权</div>
              <div class="form-help">默认免鉴权以保持一句话最短；多人共用本机时建议开启。</div>
            </div>
            <label class="switch">
              <input type="checkbox" data-mcp-toggle="require_auth" ${data.require_auth ? "checked" : ""}>
              <span></span>
            </label>
          </div>
        </div>

        ${data.require_auth ? `
          <div class="mcp-token-box">
            <span class="badge warning">Bearer Token</span>
            <code class="mono mcp-token-value">${UI.escapeHtml(data.auth_token || "未生成")}</code>
            <button type="button" class="btn btn-sm" id="mcp-copy-token">复制</button>
            <button type="button" class="btn btn-sm" id="mcp-rotate-token">重置令牌</button>
          </div>
        ` : ""}
      </section>`;
  }

  function renderStatusCard(data) {
    const sessions = data.sessions || [];
    const calls = data.recent_calls || [];
    const okCount = calls.filter((c) => c.ok).length;
    const errCount = calls.length - okCount;
    const testBanner = lastTestResult
      ? `<div class="mcp-test-banner ${lastTestResult.ok ? "ok" : "err"}">${UI.escapeHtml(lastTestResult.message || lastTestResult.error || "")}</div>`
      : "";

    return `
      <section class="card">
        <div class="card-head">
          <div>
            <h3 class="card-title">连接状态与在线自测</h3>
            <p class="card-subtitle">查看已握手的 AI 客户端会话，或一键模拟 MCP 协议握手验证接口可用。</p>
          </div>
          <button type="button" class="btn btn-primary btn-sm" id="mcp-run-test">在线自测</button>
        </div>

        <dl class="kv mt-8">
          <dt>运行状态</dt><dd>${data.enabled ? '<span class="badge success">监听中</span>' : '<span class="badge danger">已停用</span>'}</dd>
          <dt>开放工具数</dt><dd><strong>${(data.tools || []).length}</strong> / ${(data.all_tools || []).length} 个</dd>
          <dt>活跃会话</dt><dd>${sessions.length} 个</dd>
          <dt>最近调用</dt><dd>${calls.length} 次（成功 ${okCount} · 失败 ${errCount}）</dd>
        </dl>

        ${testBanner}

        <div class="mt-14">
          <div class="form-label">已连接会话</div>
          ${sessions.length ? `
            <div class="mcp-session-chips">
              ${sessions.map((s) => `
                <span class="badge primary" title="Session: ${UI.escapeHtml(s.session_id)} · 最近活跃: ${UI.escapeHtml(s.last_seen)}">
                  ${UI.escapeHtml(s.client_name)}${s.client_version ? ` v${UI.escapeHtml(s.client_version)}` : ""} · ${Number(s.calls || 0)} 次调用
                </span>`).join("")}
            </div>` : '<div class="form-help mt-8">暂无外部 AI 会话连接；把上方一句话发给 AI 工具后这里会实时显示。</div>'}
        </div>
      </section>`;
  }

  function renderToolsCard(data) {
    const enabledNames = new Set((data.tools || []).map((t) => t.name));
    const groups = { diagnostics: [], modules: [], browser: [] };
    for (const tool of data.all_tools || []) {
      if (groups[tool.group]) groups[tool.group].push(tool);
    }

    return `
      <section class="card">
        <div class="card-head">
          <div>
            <h3 class="card-title">已暴露的 MCP 工具（${(data.tools || []).length} 个可用）</h3>
            <p class="card-subtitle">AI 工具连接后会自动发现这些能力，并按需组合调用。</p>
          </div>
        </div>
        <div class="mcp-tool-groups">
          ${Object.entries(groups).map(([key, items]) => {
            const meta = GROUP_META[key] || { title: key, badge: "", cls: "" };
            const activeCount = items.filter((t) => enabledNames.has(t.name)).length;
            return `
              <div>
                <div class="mcp-tool-group-title">
                  <span>${UI.escapeHtml(meta.title)}</span>
                  <span class="badge ${activeCount ? meta.cls : ""}">${activeCount}/${items.length}</span>
                </div>
                <div class="mcp-tool-list">
                  ${items.map((tool) => {
                    const active = enabledNames.has(tool.name);
                    return `
                      <div class="mcp-tool-item ${active ? "" : "disabled"}">
                        <div class="mcp-tool-name mono">${UI.escapeHtml(tool.name)}</div>
                        <div class="mcp-tool-desc">${UI.escapeHtml(tool.description || tool.title)}</div>
                      </div>`;
                  }).join("")}
                </div>
              </div>`;
          }).join("")}
        </div>
      </section>`;
  }

  function renderCallsCard(data) {
    const calls = data.recent_calls || [];
    return `
      <section class="card">
        <div class="card-head">
          <div>
            <h3 class="card-title">最近 MCP 调用记录</h3>
            <p class="card-subtitle">实时审计外部 AI 工具对本软件发起的每一次操作。</p>
          </div>
          <div class="flex gap-8">
            <button type="button" class="btn btn-sm" id="mcp-refresh">刷新</button>
            <button type="button" class="btn btn-ghost btn-sm" id="mcp-clear-history" ${calls.length ? "" : "disabled"}>清空</button>
          </div>
        </div>
        ${calls.length ? `
          <div class="mcp-call-list">
            ${calls.slice(0, 40).map((item) => `
              <div class="mcp-call-row ${item.ok ? "" : "err"}">
                <div class="mcp-call-head">
                  <div class="flex items-center gap-8 flex-wrap">
                    <span class="badge ${item.ok ? "success" : "danger"}">${item.ok ? "成功" : "失败"}</span>
                    <code class="mono"><strong>${UI.escapeHtml(item.tool)}</strong></code>
                    <span class="text-sm muted">${UI.escapeHtml(item.client || "MCP")}</span>
                  </div>
                  <span class="text-sm muted">${UI.escapeHtml(UI.formatTime(item.ts))} · ${Number(item.duration_ms || 0)} ms</span>
                </div>
                ${item.arguments && item.arguments !== "{}" ? `<div class="mcp-call-args mono">参数：${UI.escapeHtml(item.arguments)}</div>` : ""}
                ${item.error ? `<div class="mcp-call-err">${UI.escapeHtml(item.error)}</div>` : ""}
              </div>`).join("")}
          </div>` : `<div class="mt-8">${UI.empty("还没有 AI 工具调用记录", "⚡")}</div>`}
      </section>`;
  }

  function render(root, data) {
    root.innerHTML = `
      <div class="page-header">
        <div>
          <h1 class="page-title">MCP 接入</h1>
          <p class="page-subtitle">让任意支持 MCP 的 AI 工具直连本软件，自动操控插件、排查日志与管理浏览器标签页。</p>
        </div>
        <div class="page-actions">
          <button type="button" class="btn btn-sm" id="mcp-head-refresh">刷新状态</button>
          <button type="button" class="btn btn-primary btn-sm" id="mcp-head-test">测试连接</button>
        </div>
      </div>

      ${renderPromptSection(data)}

      <div class="mcp-grid mt-14">
        ${renderSettingsCard(data)}
        ${renderStatusCard(data)}
      </div>

      <div class="mt-14">${renderToolsCard(data)}</div>
      <div class="mt-14">${renderCallsCard(data)}</div>
    `;

    bindEvents(root, data);
  }

  function bindEvents(root, data) {
    const details = root.querySelector("#mcp-snippet-details");
    if (details) {
      details.addEventListener("toggle", () => {
        snippetOpen = details.open;
      });
    }

    root.querySelector("#mcp-copy-prompt")?.addEventListener("click", () => {
      void copyText(data.prompt || "", "一句话接入指令");
    });

    root.querySelector("#mcp-copy-endpoint")?.addEventListener("click", () => {
      void copyText(data.endpoint || "", "MCP 地址");
    });

    root.querySelectorAll("[data-copy-snippet]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const kind = btn.dataset.copySnippet;
        const snippet = (data.snippets && data.snippets[kind]) || {};
        void copyText(snippet.code || "", kind === "stdio" ? "stdio 桥接配置" : "HTTP 配置");
      });
    });

    root.querySelectorAll("[data-mcp-toggle]").forEach((input) => {
      input.addEventListener("change", async () => {
        const key = input.dataset.mcpToggle;
        const value = Boolean(input.checked);
        input.disabled = true;
        try {
          const updated = await API.must("update_mcp_settings", { [key]: value });
          UI.toast("MCP 设置已更新", "success");
          render(root, updated);
        } catch (error) {
          input.checked = !value;
          UI.toast(error.message || "保存失败", "error");
        } finally {
          input.disabled = false;
        }
      });
    });

    root.querySelector("#mcp-copy-token")?.addEventListener("click", () => {
      void copyText(data.auth_token || "", "Bearer Token");
    });

    root.querySelector("#mcp-rotate-token")?.addEventListener("click", async () => {
      const ok = await UI.modal({
        title: "重置 MCP 令牌",
        message: "生成新令牌后，已连接的 AI 客户端需要更新为新令牌才能继续调用。",
        confirmText: "立即重置",
        danger: true,
      });
      if (!ok) return;
      try {
        const updated = await API.must("rotate_mcp_token");
        UI.toast("已生成新的 MCP 令牌", "success");
        render(root, updated);
      } catch (error) {
        UI.toast(error.message || "重置失败", "error");
      }
    });

    const runTest = async () => {
      try {
        const result = await API.must("test_mcp_server");
        lastTestResult = { ok: true, message: result.message };
        UI.toast(result.message || "MCP 自测通过", "success", 4500);
      } catch (error) {
        lastTestResult = { ok: false, error: error.message || "MCP 自测失败" };
        UI.toast(error.message || "MCP 自测失败", "error", 5000);
      }
      await loadAndRender(root, false);
    };

    root.querySelector("#mcp-run-test")?.addEventListener("click", runTest);
    root.querySelector("#mcp-head-test")?.addEventListener("click", runTest);
    root.querySelector("#mcp-refresh")?.addEventListener("click", () => void loadAndRender(root, false));
    root.querySelector("#mcp-head-refresh")?.addEventListener("click", () => void loadAndRender(root, false));

    root.querySelector("#mcp-clear-history")?.addEventListener("click", async () => {
      try {
        const updated = await API.must("clear_mcp_history");
        UI.toast("已清空 MCP 调用记录", "success");
        render(root, updated);
      } catch (error) {
        UI.toast(error.message || "清空失败", "error");
      }
    });
  }

  async function loadAndRender(root, showSpinner = true) {
    if (showSpinner) {
      root.innerHTML = '<div class="page-loading"><span class="spinner"></span> 正在加载 MCP 接入状态…</div>';
    }
    try {
      const data = await API.must("get_mcp_state");
      render(root, data);
    } catch (error) {
      root.innerHTML = `<div class="card">${UI.empty(error.message || "无法读取 MCP 状态", "!")}</div>`;
    }
  }

  window.definePage("mcp", {
    async init(_params, root) {
      const target = root.querySelector("#mcp-root") || root;
      lastTestResult = null;
      await loadAndRender(target, true);
      refreshTimer = window.setInterval(() => {
        if (document.hidden) return;
        const sel = window.getSelection ? String(window.getSelection() || "") : "";
        if (sel.trim()) return;
        void loadAndRender(target, false);
      }, 5000);
      return {
        destroy() {
          if (refreshTimer) {
            window.clearInterval(refreshTimer);
            refreshTimer = null;
          }
        },
      };
    },
  });
})();
