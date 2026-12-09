/*
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 */

(function () {
  "use strict";

  let preview = null;
  let busy = false;

  function host() {
    return document.getElementById("updates-root") || document.getElementById("page-content");
  }

  function badge(text, cls) {
    return `<span class="badge ${cls || ""}">${UI.escapeHtml(text)}</span>`;
  }

  // rows: [label, value, mono?]
  function facts(rows) {
    const body = rows
      .filter((row) => row && row[1] !== undefined && row[1] !== "")
      .map(([label, value, mono]) => {
        const text = mono
          ? `<span class="mono">${UI.escapeHtml(value)}</span>`
          : UI.escapeHtml(value);
        return `<dt>${UI.escapeHtml(label)}</dt><dd>${text}</dd>`;
      })
      .join("");
    return `<dl class="kv updates-facts">${body}</dl>`;
  }

  // -- state card ---------------------------------------------------------
  function stateCard(state) {
    const installed = state.installed || null;
    const backups = (state.backups || []).length;
    const mode = state.frozen ? badge("安装版", "primary") : badge("源码运行", "success");
    const core = state.can_core ? badge("可更新核心代码", "warning") : "";
    const lastUpdate = installed
      ? `${installed.version || ""} · ${UI.formatDateTime(installed.at)}` +
        (installed.core ? " · 含核心代码" : "")
      : "无";
    return `
      <div class="card-head">
        <div>
          <h2 class="card-title">当前版本</h2>
          <p class="card-subtitle">${state.frozen
            ? "安装版会保留核心程序，只更新前端、模块包与浏览器扩展。"
            : "源码运行可以连 freeocs/ 与 main.py 一起更新，更新后请重启。"}</p>
        </div>
        <div class="updates-mode">${mode}${core}</div>
      </div>
      ${facts([
        ["当前版本", state.version || ""],
        ["更新写入目录", state.app_root || "", true],
        ["上次更新", lastUpdate, true],
        ["可用备份", backups ? `${backups} 份` : "无"],
        ["更新目录", state.updates_dir || "", true],
      ])}
      <div class="updates-actions">
        <button id="updates-rollback" class="btn btn-sm" type="button" ${state.can_rollback ? "" : "disabled"}>回滚上次更新</button>
        <button id="updates-open-dir" class="btn btn-ghost btn-sm" type="button">打开更新目录</button>
        <button id="updates-refresh" class="btn btn-ghost btn-sm" type="button">刷新状态</button>
      </div>
      ${installed && !state.can_rollback
        ? '<p class="form-help mt-8">上次更新的备份已被清理，无法回滚。</p>'
        : ""}
    `;
  }

  async function loadState() {
    const card = document.getElementById("updates-state");
    if (!card) return;
    const result = await API.call("get_update_state");
    if (!result || !result.ok) {
      card.innerHTML = `<p class="updates-error">读取更新状态失败：${UI.escapeHtml((result && result.error) || "未知错误")}</p>`;
      return;
    }
    card.innerHTML = stateCard(result);
    document.getElementById("updates-rollback")?.addEventListener("click", handleRollback);
    document.getElementById("updates-open-dir")?.addEventListener("click", handleOpenDir);
    document.getElementById("updates-refresh")?.addEventListener("click", () => loadState());
  }

  // -- preview ------------------------------------------------------------
  function previewBody(info) {
    if (info.archive_type === "ota") {
      const core = Number(info.core_files || 0);
      return facts([
        ["类型", "OTA 更新包"],
        ["版本", info.version || ""],
        ["文件数", `${info.files || 0} 个${core ? ` · 其中 ${core} 个核心代码` : ""}`],
        ["包大小", UI.formatBytes(info.size || 0)],
        ["解压后", UI.formatBytes(info.unpacked_size || 0)],
        ["最低应用版本", info.min_app_version || "不限"],
        ["创建时间", info.created_at || ""],
        ["说明", info.notes || ""],
        ["路径", info.path || "", true],
      ]);
    }
    return facts([
      ["类型", info.type === "module" ? "模块包" : info.type === "bundle" ? "整合包" : "插件包"],
      ["名称", info.name || ""],
      ["版本", info.version || ""],
      ["包 ID", info.id || ""],
      ["需要能力", (info.requires || []).join(", ") || "无"],
      ["提供能力", (info.provides || []).join(", ") || "无"],
      ["文件大小", UI.formatBytes(info.size || 0)],
      ["说明", info.description || ""],
      ["路径", info.path || "", true],
    ]);
  }

  function previewExtras(info) {
    const parts = [];
    if (info.archive_type === "package" && (info.dependencies || []).length) {
      parts.push(`
        <div class="updates-deps">
          <input type="checkbox" id="updates-deps">
          <label for="updates-deps">同时安装 Python 依赖（会执行 pip，耗时较长，且运行第三方代码）</label>
        </div>
        <p class="form-help">${(info.dependencies || []).map((dep) => `<code>${UI.escapeHtml(dep)}</code>`).join(" · ")}</p>
      `);
    }
    if (!info.compatible) {
      parts.push(`<p class="updates-error">无法安装：${UI.escapeHtml(info.compatible_error || "与当前版本不兼容")}</p>`);
    } else if (info.same_version) {
      parts.push('<p class="form-help">与当前应用版本相同，将覆盖安装。</p>');
    }
    if (info.archive_type === "ota" && Number(info.core_files || 0) > 0) {
      parts.push('<p class="form-help">包含 Python 核心代码，安装后必须重启应用才会生效。</p>');
    }
    return parts.join("");
  }

  function renderPreview(result) {
    const box = document.getElementById("updates-preview");
    if (!box) return;
    if (!result || !result.ok) {
      preview = null;
      box.innerHTML = `<p class="updates-error">识别失败：${UI.escapeHtml((result && result.error) || "未知错误")}</p>`;
      return;
    }
    preview = result;
    const label = result.archive_type === "ota"
      ? "确认安装更新包"
      : `安装${result.type === "module" ? "模块" : "插件"}`;
    box.innerHTML = `
      <div class="updates-preview-head">
        <strong>${UI.escapeHtml(result.name || "")}</strong>
        ${badge(result.archive_type === "ota" ? "OTA 更新包" : "插件/模块包", "primary")}
        ${result.compatible ? badge("可安装", "success") : badge("不兼容", "danger")}
      </div>
      ${previewBody(result)}
      ${previewExtras(result)}
      <div class="updates-actions">
        <button id="updates-install" class="btn btn-primary btn-sm" type="button" ${result.compatible ? "" : "disabled"}>${UI.escapeHtml(label)}</button>
        <button id="updates-clear" class="btn btn-ghost btn-sm" type="button">重新选择</button>
      </div>
    `;
    document.getElementById("updates-install")?.addEventListener("click", handleInstall);
    document.getElementById("updates-clear")?.addEventListener("click", handlePick);
  }

  // -- actions ------------------------------------------------------------
  async function handlePick() {
    if (busy) return;
    const picked = await API.call("pick_update_package");
    if (!picked || !picked.ok) {
      UI.toast((picked && picked.error) || "无法选择文件", "error");
      return;
    }
    if (picked.cancelled || !picked.path) return;
    const box = document.getElementById("updates-preview");
    if (box) box.innerHTML = '<p class="form-help">正在识别压缩包…</p>';
    const info = await API.call("inspect_import_archive", picked.path);
    renderPreview(info);
  }

  async function handleInstall() {
    if (!preview || !preview.ok || busy) return;
    const depsBox = document.getElementById("updates-deps");
    const withDeps = Boolean(depsBox && depsBox.checked);
    const rows = preview.archive_type === "ota"
      ? [
          `更新包：v${preview.version}`,
          `文件数：${preview.files} 个`,
          preview.core_files ? "包含核心代码，安装后需要重启应用。" : "",
          preview.notes ? `说明：${preview.notes}` : "",
        ]
      : [
          `插件/模块：${preview.name} ${preview.version}`,
          withDeps ? "将尝试安装 Python 依赖。" : "",
          (preview.dependencies || []).length ? "安装依赖会执行第三方构建脚本。" : "",
        ];
    const ok = await UI.modal({
      title: preview.archive_type === "ota" ? "安装更新包" : "安装插件/模块",
      message: [
        ...rows.filter(Boolean),
        "",
        preview.archive_type === "ota"
          ? "安装前会备份将被覆盖的文件；安装失败会自动恢复。"
          : "安装时会校验包结构并写入数据目录，失败不会留下半个包。",
      ].join("\n"),
      confirmText: "安装",
      danger: Boolean(withDeps || (preview.archive_type === "ota" && preview.core_files)),
    });
    if (!ok) return;

    const button = document.getElementById("updates-install");
    busy = true;
    if (button) {
      button.disabled = true;
      button.textContent = "正在安装…";
    }
    const result = await API.call("install_import_archive", preview.path, withDeps);
    if (!result || !result.ok) {
      busy = false;
      // Re-render so the button label and checkbox state go back to normal.
      renderPreview(preview);
      UI.toast((result && result.error) || "安装失败", "error", 6000);
      return;
    }
    busy = false;
    preview = null;
    UI.toast(result.message || "安装完成", "success", 6000);
    const box = document.getElementById("updates-preview");
    if (box) {
      box.innerHTML = `
        <p class="updates-ok">${UI.escapeHtml(result.message || "安装完成")}</p>
        <p class="form-help">正在重新加载界面…若没有自动刷新，请手动重启应用。</p>
      `;
    }
    loadState();
  }

  async function handleRollback() {
    if (busy) return;
    const ok = await UI.modal({
      title: "回滚上次更新",
      message: [
        "将把上次更新覆盖的文件恢复为更新前的版本，并删除更新新增的文件。",
        "回滚后不会自动重新安装更新包。",
      ].join("\n"),
      confirmText: "回滚",
      danger: true,
    });
    if (!ok) return;
    busy = true;
    const result = await API.call("rollback_update");
    busy = false;
    if (!result || !result.ok) {
      UI.toast((result && result.error) || "回滚失败", "error", 6000);
      return;
    }
    UI.toast(result.message || "已回滚", "success", 5000);
    loadState();
  }

  async function handleOpenDir() {
    const result = await API.call("open_updates_dir");
    if (!result || !result.ok) {
      UI.toast((result && result.error) || "无法打开更新目录", "error");
    }
  }

  // -- page ---------------------------------------------------------------
  window.definePage("updates", {
    async init(params, root) {
      const target = host() || root;
      target.innerHTML = `
        <div class="page-header">
          <div>
            <h1 class="page-title">更新与安装</h1>
            <p class="page-subtitle">导入 OTA 更新包或插件/模块包，确认后安装；安装前会校验并备份。</p>
          </div>
        </div>

        <section class="card" id="updates-state">
          <p class="form-help">正在读取更新状态…</p>
        </section>

        <section class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">导入本地包</h2>
              <p class="card-subtitle">OTA 更新包（含 ota.json）与插件/模块包（含 manifest.json）会自动识别。</p>
            </div>
            <button id="updates-pick" class="btn btn-primary btn-sm" type="button">选择文件…</button>
          </div>
          <div id="updates-preview">
            <p class="form-help">尚未选择文件。</p>
          </div>
        </section>
      `;
      document.getElementById("updates-pick")?.addEventListener("click", handlePick);
      await loadState();
      return { destroy() { preview = null; busy = false; } };
    },
  });
})();
