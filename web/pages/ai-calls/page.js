/**
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 */

/* Local AI call audit trail: prompt, response, usage and latency. */
(function () {
  "use strict";

  function renderCall(call, selected) {
    const usage = (call.response && call.response.usage) || {};
    const ok = call.ok !== false;
    return `<button class="ai-call-row ${selected ? "is-selected" : ""}" data-seq="${UI.escapeHtml(String(call.ts || ""))}">
      <span class="ai-call-time">${UI.escapeHtml(UI.formatDateTime(call.ts))}</span>
      <span class="badge ${ok ? "success" : "danger"}">${ok ? "OK" : "ERR"}</span>
      <span class="ai-call-source">${UI.escapeHtml(call.source || "unknown")}</span>
      <span class="ai-call-model">${UI.escapeHtml(call.model || "—")}</span>
      <span class="ai-call-num">${Number(usage.total_tokens || 0)} tok</span>
      <span class="ai-call-num">${Number(call.latency_ms || 0)} ms</span>
    </button>`;
  }

  function safeJson(value) {
    try { return JSON.stringify(value, null, 2); }
    catch (_) { return String(value); }
  }

  function detailHtml(call) {
    const req = call.request || {};
    const res = call.response || {};
    return `<div class="ai-call-detail">
      <div class="ai-call-meta">
        <span>${UI.escapeHtml(call.ts || "")}</span>
        <span>${UI.escapeHtml(call.source || "")}</span>
        <span>${UI.escapeHtml(call.model || "")}</span>
        <span>${Number(call.latency_ms || 0)} ms</span>
      </div>
      <h3>请求消息</h3>
      <pre>${UI.escapeHtml(safeJson(req.messages))}</pre>
      <h3>请求参数</h3>
      <pre>${UI.escapeHtml(safeJson(req.options))}</pre>
      <h3>响应</h3>
      <pre>${UI.escapeHtml(safeJson(res))}</pre>
      ${call.error ? `<h3>错误</h3><pre class="ai-call-error">${UI.escapeHtml(String(call.error))}</pre>` : ""}
    </div>`;
  }

  window.definePage("ai-calls", {
    async init(params, root) {
      const target = root.querySelector("#ai-calls-root") || root;
      target.innerHTML = '<div class="page-loading"><span class="spinner"></span> 正在读取 AI 调用记录…</div>';
      let calls = [];
      let selected = "";
      let timer = null;
      let polling = false;
      let lastSignature = "";

      target.innerHTML = `
        <div class="page-header">
          <div>
            <h1 class="page-title">AI 调用</h1>
            <p class="page-subtitle">每次大模型调用的请求、响应、Token 用量与耗时，仅保存在本机。</p>
          </div>
          <div class="page-actions">
            <button class="btn btn-sm" id="ai-calls-refresh">刷新</button>
            <button class="btn btn-sm" id="ai-calls-open">打开记录目录</button>
          </div>
        </div>
        <div class="ai-call-stats" id="ai-call-stats"></div>
        <div class="ai-call-layout">
          <div class="card ai-call-list-card">
            <div class="ai-call-list-head">
              <strong>最近调用</strong>
              <span class="form-help" id="ai-call-count"></span>
            </div>
            <div id="ai-call-list"></div>
          </div>
          <div class="card ai-call-detail-card" id="ai-call-detail">
            ${UI.empty("选择一条记录查看完整请求和响应", "◈")}
          </div>
        </div>
        <div class="card update-card" data-role="update-card">
          <div class="update-head">
            <div>
              <h2 class="card-title">软件更新</h2>
              <p class="card-subtitle">导入最小 OTA 更新包（前端 / 模块 / 扩展），安装后自动重新加载。</p>
            </div>
            <span class="badge" data-role="update-version">—</span>
          </div>
          <div class="update-state" data-role="update-state"></div>
          <div class="update-package" data-role="update-package" hidden></div>
          <div class="update-actions">
            <button class="btn btn-sm btn-primary" data-role="update-import">导入 OTA 更新包…</button>
            <button class="btn btn-sm" data-role="update-rollback" hidden>回滚上次更新</button>
            <button class="btn btn-sm btn-ghost" data-role="update-open">打开更新目录</button>
          </div>
          <p class="form-help" data-role="update-hint"></p>
        </div>`;

      const statsEl = target.querySelector("#ai-call-stats");
      const listEl = target.querySelector("#ai-call-list");
      const detailEl = target.querySelector("#ai-call-detail");
      const countEl = target.querySelector("#ai-call-count");

      async function load() {
        if (polling) return;
        polling = true;
        try {
          const result = await API.must("get_ai_calls", 500);
          calls = result.calls || [];
          const signature = calls.map((call) => `${call.ts}|${call.ok}|${call.model}`).join("\n");
          if (signature === lastSignature) {
            return;
          }
          lastSignature = signature;
          const listScroll = listEl.scrollTop;
          const detailScroll = detailEl.scrollTop;
          const windowScroll = window.scrollY;
          const stats = result.stats || {};
          statsEl.innerHTML = `
            <div class="ai-call-stat"><span>记录数</span><strong>${Number(stats.calls || 0)}</strong></div>
            <div class="ai-call-stat"><span>错误</span><strong>${Number(stats.errors || 0)}</strong></div>
            <div class="ai-call-stat"><span>平均耗时</span><strong>${Number(stats.avg_latency_ms || 0)} ms</strong></div>
            <div class="ai-call-stat ai-call-folder"><span>目录</span><code>${UI.escapeHtml(stats.folder || "")}</code></div>`;
          countEl.textContent = `${calls.length} 条`;
          listEl.innerHTML = calls.length
            ? calls.map((call) => renderCall(call, call.ts === selected)).join("")
            : UI.empty("还没有 AI 调用记录", "◈");
          listEl.querySelectorAll(".ai-call-row").forEach((row) => {
            row.addEventListener("click", () => {
              selected = row.dataset.seq || "";
              const call = calls.find((item) => item.ts === selected);
              if (!call) return;
              detailEl.innerHTML = detailHtml(call);
              listEl.querySelectorAll(".ai-call-row").forEach((item) =>
                item.classList.toggle("is-selected", item === row));
            });
          });
          if (selected) {
            const call = calls.find((item) => item.ts === selected);
            if (call) detailEl.innerHTML = detailHtml(call);
          }
          const restoreScroll = () => {
            listEl.scrollTop = listScroll;
            detailEl.scrollTop = detailScroll;
            window.scrollTo({ top: windowScroll, left: 0, behavior: "auto" });
          };
          // Restore after the browser has laid out the rebuilt list.
          window.requestAnimationFrame(() => {
            restoreScroll();
            window.requestAnimationFrame(restoreScroll);
          });
        } catch (error) {
          listEl.innerHTML = UI.empty(error.message || "读取 AI 调用记录失败", "!");
        } finally {
          polling = false;
        }
      }

      target.querySelector("#ai-calls-refresh").addEventListener("click", () => void load());
      target.querySelector("#ai-calls-open").addEventListener("click", async () => {
        try { await API.must("open_ai_calls"); }
        catch (error) { UI.toast(error.message || "无法打开目录", "error"); }
      });

      // -- software update ------------------------------------------------
      const updateVersionEl = target.querySelector('[data-role="update-version"]');
      const updateStateEl = target.querySelector('[data-role="update-state"]');
      const updatePackageEl = target.querySelector('[data-role="update-package"]');
      const updateHintEl = target.querySelector('[data-role="update-hint"]');
      const updateImportEl = target.querySelector('[data-role="update-import"]');
      const updateRollbackEl = target.querySelector('[data-role="update-rollback"]');
      const updateOpenEl = target.querySelector('[data-role="update-open"]');
      const importLabel = updateImportEl.textContent;
      let updateState = {};
      let pendingPackage = null;
      let updateBusy = false;

      function setUpdateBusy(busy, label) {
        updateBusy = busy;
        [updateImportEl, updateRollbackEl].forEach((button) => {
          if (button) button.disabled = busy;
        });
        updateImportEl.textContent = busy ? (label || "正在处理…") : importLabel;
      }

      function renderUpdateState() {
        const state = updateState || {};
        updateVersionEl.textContent = `v${state.version || "?"}`;
        const installed = state.installed || null;
        const rows = [
          `<div class="update-row"><span>当前版本</span><strong>v${UI.escapeHtml(state.version || "?")}</strong></div>`,
          `<div class="update-row"><span>运行方式</span><strong>${state.frozen ? "安装版" : "源码运行"}</strong></div>`,
        ];
        rows.push(
          installed
            ? `<div class="update-row"><span>上次更新</span><strong>v${UI.escapeHtml(installed.version || "?")} · ${UI.escapeHtml(UI.formatDateTime(installed.at || ""))} · ${Number(installed.files || 0)} 个文件</strong></div>`
            : `<div class="update-row"><span>上次更新</span><strong class="muted">尚未通过 OTA 更新</strong></div>`
        );
        updateStateEl.innerHTML = rows.join("");
        updateRollbackEl.hidden = !state.can_rollback;
        updateHintEl.textContent = state.frozen
          ? "安装版只接受前端 / 模块 / 扩展的更新；Python 核心代码请使用完整安装包。安装前会先停止正在运行的模块。"
          : "源码运行还可以更新 freeocs/ 与 main.py；核心更新后需要重启应用。";
      }

      function renderPackage(info) {
        const pkg = info || {};
        if (!pkg.path) {
          updatePackageEl.hidden = true;
          return;
        }
        const badges = [
          `${Number(pkg.files || 0)} 个文件`,
          UI.formatBytes(Number(pkg.size || 0)),
        ];
        if (pkg.same_version) badges.push("与当前版本相同");
        if (pkg.core_files) badges.push(`${pkg.core_files} 个核心文件`);
        updatePackageEl.innerHTML = `
          <div class="update-pkg-head">
            <strong>v${UI.escapeHtml(pkg.version || "?")}</strong>
            ${badges.map((text) => `<span class="badge">${UI.escapeHtml(text)}</span>`).join("")}
          </div>
          <p class="form-help">${UI.escapeHtml(pkg.path)}</p>
          ${pkg.notes ? `<p class="update-notes">${UI.escapeHtml(pkg.notes)}</p>` : ""}
          <div class="update-pkg-actions">
            <button class="btn btn-sm btn-primary" data-role="update-install">安装并重新加载</button>
            <button class="btn btn-sm btn-ghost" data-role="update-cancel">取消</button>
          </div>`;
        updatePackageEl.hidden = false;
      }

      async function loadUpdateState() {
        try {
          const result = await API.must("get_update_state");
          updateState = result || {};
          renderUpdateState();
        } catch (error) {
          updateStateEl.innerHTML = `<p class="form-help">读取更新状态失败：${UI.escapeHtml(error.message || "")}</p>`;
        }
      }

      updateImportEl.addEventListener("click", async () => {
        if (updateBusy) return;
        try {
          const picked = await API.must("pick_update_package");
          if (picked.cancelled) return;
          setUpdateBusy(true, "正在检查更新包…");
          const result = await API.must("inspect_update_package", picked.path);
          pendingPackage = result.package || null;
          renderPackage(pendingPackage);
        } catch (error) {
          UI.toast(error.message || "无法读取更新包", "error", 8000);
        } finally {
          setUpdateBusy(false);
        }
      });

      updatePackageEl.addEventListener("click", async (event) => {
        const install = event.target.closest('[data-role="update-install"]');
        const cancel = event.target.closest('[data-role="update-cancel"]');
        if (cancel) {
          pendingPackage = null;
          updatePackageEl.hidden = true;
          return;
        }
        if (!install || updateBusy || !pendingPackage) return;
        install.disabled = true;
        install.textContent = "正在安装…";
        try {
          const result = await API.must("install_update_package", pendingPackage.path);
          updatePackageEl.innerHTML = `<p class="update-done">已应用 v${UI.escapeHtml(result.version || "?")}（${Number(result.files || 0)} 个文件），正在重新加载…</p>`;
          UI.toast(`已更新到 v${result.version}，正在重新加载…`, "success", 6000);
          await loadUpdateState();
        } catch (error) {
          install.disabled = false;
          install.textContent = "安装并重新加载";
          UI.toast(error.message || "安装失败", "error", 9000);
        }
      });

      updateRollbackEl.addEventListener("click", async () => {
        if (updateBusy) return;
        const confirmed = await UI.modal({
          title: "回滚更新",
          message: "将恢复上次更新前的文件，然后重新加载界面。继续吗？",
          confirmText: "回滚",
          danger: true,
        });
        if (!confirmed) return;
        setUpdateBusy(true, "正在回滚…");
        try {
          const result = await API.must("rollback_update");
          UI.toast(`已回滚 v${result.version}，正在重新加载…`, "success", 6000);
          await loadUpdateState();
        } catch (error) {
          UI.toast(error.message || "回滚失败", "error", 9000);
        } finally {
          setUpdateBusy(false);
        }
      });

      updateOpenEl.addEventListener("click", async () => {
        try { await API.must("open_updates_dir"); }
        catch (error) { UI.toast(error.message || "无法打开更新目录", "error"); }
      });

      await load();
      await loadUpdateState();
      timer = window.setInterval(() => {
        if (document.hidden) return;
        // Do not rebuild the list while the user is reading/scrolled down.
        // This is what caused the page to jump back to the top every poll.
        if (window.scrollY > 2 || listEl.scrollTop > 2 || detailEl.scrollTop > 2) return;
        void load();
      }, 2500);
      return { destroy: () => window.clearInterval(timer) };
    },
  });
})();
