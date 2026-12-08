/*
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 */

(function () {
  let selectedInfo = null;

  function render() {
    const root = document.getElementById("updates-root");
    if (!root) return;
    root.innerHTML = `
      <div class="page-header">
        <div>
          <h1 class="page-title">更新与安装</h1>
          <p class="page-subtitle">导入 .focpkg 插件/模块或 .zip OTA 更新包，自动识别类型，确认后再安装。</p>
        </div>
      </div>

      <section class="focs-card">
        <div class="card-header">
          <div>
            <h2 class="card-title">选择本地压缩包</h2>
            <p class="card-subtitle">支持插件包（.focpkg）与 OTA 更新包（.zip）。</p>
          </div>
          <button id="updates-pick-btn" class="btn btn-primary" type="button">选择文件</button>
        </div>
        <div id="updates-preview" class="focs-muted" style="margin-top: 12px;">
          尚未选择文件。
        </div>
      </section>
    `;

    document.getElementById("updates-pick-btn")?.addEventListener("click", handlePickFile);
  }

  async function handlePickFile() {
    const picked = await API.call("choose_file");
    if (!picked || !picked.ok || !picked.path) return;
    const preview = document.getElementById("updates-preview");
    if (preview) preview.textContent = "正在识别压缩包…";

    const info = await API.call("inspect_import_archive", picked.path);
    if (!info || !info.ok) {
      selectedInfo = null;
      if (preview) {
        preview.innerHTML = `<span style="color: var(--danger, #e5534b);">识别失败：${UI.escapeHtml((info && info.error) || "未知错误")}</span>`;
      }
      return;
    }

    selectedInfo = info;
    const typeLabel = info.archive_type === "ota" ? "OTA 更新包" : `插件/模块（${info.kind || "plugin"}）`;
    if (preview) {
      preview.innerHTML = `
        <div style="display: flex; flex-direction: column; gap: 8px;">
          <div><strong>识别类型：</strong>${UI.escapeHtml(typeLabel)}</div>
          <div><strong>名称：</strong>${UI.escapeHtml(info.name)}</div>
          <div><strong>版本：</strong>${UI.escapeHtml(info.version)}</div>
          ${info.description ? `<div><strong>说明：</strong>${UI.escapeHtml(info.description)}</div>` : ""}
          <div class="focs-muted"><strong>路径：</strong>${UI.escapeHtml(info.path)}</div>
          <div style="margin-top: 8px;">
            <button id="updates-install-btn" class="btn btn-primary" type="button">确认安装</button>
          </div>
        </div>
      `;
      document.getElementById("updates-install-btn")?.addEventListener("click", handleInstall);
    }
  }

  async function handleInstall() {
    if (!selectedInfo || !selectedInfo.path) return;
    const btn = document.getElementById("updates-install-btn");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "正在安装…";
    }
    const res = await API.call("install_import_archive", selectedInfo.path);
    const preview = document.getElementById("updates-preview");
    if (!res || !res.ok) {
      if (btn) {
        btn.disabled = false;
        btn.textContent = "确认安装";
      }
      UI.toast((res && res.error) || "安装失败", "error");
      return;
    }
    if (preview) {
      preview.innerHTML = `<span style="color: var(--success, #2da44e);">${UI.escapeHtml(res.message || "安装完成")}</span>`;
    }
    UI.toast(res.message || "安装完成", "success");
  }

  App.registerPage("updates", {
    init() {
      render();
    },
  });
})();
