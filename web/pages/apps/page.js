/**
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 */

(function () {
  "use strict";

  function moduleCard(pkg, module) {
    const state = (module && module.state) || {};
    const status = UI.packageStatusBadge(pkg);
    const platform = pkg.platform === "web" ? "网页" : (pkg.platform === "android" ? "手机" : "通用");
    const missing = pkg.missing || [];
    const icon = pkg.icon
      ? `<div class="module-icon" style="background:transparent;overflow:hidden;"><img src="${UI.escapeHtml(pkg.icon)}" alt="" style="width:100%;height:100%;object-fit:cover;"></div>`
      : `<div class="module-icon">${UI.escapeHtml((pkg.name || "?").slice(0, 1))}</div>`;
    const isRunning = Boolean(state.running);
    const showStatusBadge = status.cls !== "success" && status.cls !== "primary";
    return `
      <div class="card apps-module-card" data-package="${UI.escapeHtml(pkg.id)}">
        <div class="card-head">
          <div class="flex gap-14 items-center">
            ${icon}
            <div class="apps-module-info">
              <div class="flex gap-8 items-center flex-wrap">
                <strong class="apps-module-name">${UI.escapeHtml(pkg.name)}</strong>
                <span class="badge primary">${platform}</span>
                ${isRunning ? '<span class="badge success">运行中</span>' : ""}
                ${showStatusBadge ? `<span class="badge ${status.cls}">${UI.escapeHtml(status.text)}</span>` : ""}
              </div>
              <div class="list-sub">${UI.escapeHtml(pkg.description || "")}</div>
            </div>
          </div>
          <label class="switch" title="${pkg.enabled ? "禁用" : "启用"}">
            <input type="checkbox" data-enable="${UI.escapeHtml(pkg.id)}" ${pkg.enabled ? "checked" : ""}>
            <span></span>
          </label>
        </div>
        ${missing.length ? `<div class="apps-alert">缺少依赖：${UI.escapeHtml(missing.join(", "))}</div>` : ""}
        ${pkg.load_error ? `<div class="apps-alert">${UI.escapeHtml(pkg.load_error)}</div>` : ""}
        <div class="apps-card-foot">
          <div class="flex gap-8">
            <button class="btn btn-primary btn-sm" data-open="${UI.escapeHtml(pkg.id)}" ${pkg.enabled && module && module.available ? "" : "disabled"}>打开</button>
            <button class="btn btn-sm" data-open-settings="${UI.escapeHtml(pkg.id)}">设置</button>
          </div>
          <span class="text-sm muted">v${UI.escapeHtml(pkg.version)}${pkg.builtin ? " · 内置" : ""}</span>
        </div>
      </div>`;
  }

  function pluginRow(pkg) {
    const status = UI.packageStatusBadge(pkg);
    const provides = Object.keys(pkg.provides || {}).map((cap) =>
      `<span class="badge primary">${UI.escapeHtml(cap)}</span>`
    ).join(" ");
    return `
      <div class="list-row" data-package="${UI.escapeHtml(pkg.id)}">
        <div class="list-main">
          <div class="flex gap-8 items-center flex-wrap">
            <strong>${UI.escapeHtml(pkg.name)}</strong>
            <span class="badge ${status.cls}">${UI.escapeHtml(status.text)}</span>
            <span class="text-sm muted">v${UI.escapeHtml(pkg.version)}</span>
          </div>
          <div class="list-sub">${UI.escapeHtml(pkg.description || "")}</div>
          <div class="mt-8">${provides || '<span class="muted">未声明能力</span>'}</div>
          ${(pkg.dependencies || []).length ? `<div class="form-help">依赖：${UI.escapeHtml(pkg.dependencies.join(", "))}</div>` : ""}
        </div>
        <div class="flex gap-8 items-center">
          <button class="btn btn-sm" data-plugin-settings="${UI.escapeHtml(pkg.id)}">设置</button>
          <label class="switch" title="${pkg.enabled ? "禁用" : "启用"}">
            <input type="checkbox" data-enable="${UI.escapeHtml(pkg.id)}" ${pkg.enabled ? "checked" : ""}>
            <span></span>
          </label>
        </div>
      </div>`;
  }

  async function loadData() {
    const [packagesResult, modulesResult] = await Promise.all([
      API.must("list_packages"),
      API.must("list_modules"),
    ]);
    return {
      packages: packagesResult.packages || [],
      modules: modulesResult.modules || [],
    };
  }

  let activeTab = "modules";

  function render(root, data) {
    const modules = data.packages.filter((pkg) => pkg.type !== "plugin");
    const plugins = data.packages.filter((pkg) => pkg.type === "plugin");
    const moduleMap = new Map(data.modules.map((module) => [module.id, module]));
    root.innerHTML = `
      <div class="page-header">
        <div>
          <h1 class="page-title">应用与插件</h1>
          <p class="page-subtitle">开启需要的学习平台模块，点击“打开”即可进入对应控制台。</p>
        </div>
        <div class="page-actions">
          <button class="btn btn-sm" id="apps-refresh">刷新</button>
          <button class="btn btn-primary btn-sm" id="apps-install">安装包…</button>
        </div>
      </div>

      <div class="tabs" id="apps-tabs">
        <button class="tab ${activeTab === "modules" ? "active" : ""}" data-tab="modules">学习模块 <span class="badge">${modules.length}</span></button>
        <button class="tab ${activeTab === "plugins" ? "active" : ""}" data-tab="plugins">能力插件 <span class="badge">${plugins.length}</span></button>
      </div>

      <div class="tab-panel ${activeTab === "modules" ? "active" : ""}" data-panel="modules">
        ${modules.length
          ? `<div class="grid grid-2">${modules.map((pkg) => moduleCard(pkg, moduleMap.get(pkg.id))).join("")}</div>`
          : `<div class="card">${UI.empty("尚未安装学习模块。点击右上角“安装包…”导入模块。", "▦")}</div>`}
      </div>

      <div class="tab-panel ${activeTab === "plugins" ? "active" : ""}" data-panel="plugins">
        <div class="card">
          <div class="card-head">
            <div>
              <h3 class="card-title">能力插件</h3>
              <div class="card-subtitle">为模块提供大模型、语音、OCR 等底层能力；一般无需手动调整。</div>
            </div>
          </div>
          ${plugins.length ? `<div class="simple-list">${plugins.map(pluginRow).join("")}</div>` : UI.empty("尚未安装插件。", "◇")}
        </div>

        <details class="card apps-install-details mt-14">
          <summary>第三方包安装说明（.focpkg / .zip）</summary>
          <p class="form-help mt-8">
            从右上角“安装包…”选择 <code>.focpkg</code> 或 <code>.zip</code>。安装前会校验 manifest、路径与依赖；
            安装或更新后需要重启应用生效。请只安装可信来源的包。
          </p>
        </details>
      </div>`;

    root.querySelectorAll("#apps-tabs .tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        activeTab = tab.dataset.tab;
        root.querySelectorAll("#apps-tabs .tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === activeTab));
        root.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.dataset.panel === activeTab));
      });
    });

    root.querySelectorAll("[data-enable]").forEach((input) => {
      input.addEventListener("change", async () => {
        const id = input.dataset.enable;
        const enabled = input.checked;
        try {
          const result = await API.must("set_package_enabled", id, enabled);
          UI.toast(result.needs_restart ? "已保存，重启应用后生效" : "已更新", "success");
          await reload(root);
        } catch (error) {
          UI.toast(error.message || "更新失败", "error");
          input.checked = !enabled;
        }
      });
    });
    root.querySelectorAll("[data-open]").forEach((button) => {
      button.addEventListener("click", () => App.navigate("module", { id: button.dataset.open }));
    });
    root.querySelectorAll("[data-open-settings], [data-plugin-settings]").forEach((button) => {
      button.addEventListener("click", () => App.navigate("settings", { section: button.dataset.openSettings || button.dataset.pluginSettings }));
    });
    root.querySelector("#apps-refresh").addEventListener("click", () => reload(root));
    root.querySelector("#apps-install").addEventListener("click", () => install(root));
  }

  async function reload(root) {
    try {
      const data = await loadData();
      render(root, data);
      await App.reloadBootstrap();
    } catch (error) {
      UI.toast(error.message || "刷新失败", "error");
    }
  }

  async function install(root) {
    try {
      const picked = await API.must("install_package_dialog");
      if (picked.cancelled) return;
      const inspect = await API.must("inspect_package", picked.path);
      const info = inspect.package || {};
      const deps = info.dependencies || [];
      const message = [
        `包：${info.name || ""} ${info.version || ""}`,
        `类型：${info.type || ""}`,
        `提供能力：${(info.provides && Object.keys(info.provides).join(", ")) || "无"}`,
        `需要能力：${(info.requires || []).join(", ") || "无"}`,
        deps.length ? `\nPython 依赖（安装时会尝试安装）：\n${deps.join("\n")}` : "",
        "\n第三方包会在本机执行代码，请确认来源可信。安装/更新后需要重启应用。",
      ].join("\n");
      const ok = await UI.modal({
        title: "安装包",
        message,
        confirmText: "安装",
        danger: deps.length > 0,
      });
      if (!ok) return;
      const result = await API.must("install_package", picked.path, deps.length > 0);
      UI.toast(`已安装 ${result.package ? result.package.name : ""}，重启后生效`, "success", 5000);
      await reload(root);
    } catch (error) {
      UI.toast(error.message || "安装失败", "error", 6000);
    }
  }

  window.definePage("apps", {
    async init(params, root) {
      const target = root.querySelector("#apps-root") || root;
      target.innerHTML = '<div class="page-loading"><span class="spinner"></span> 正在加载包…</div>';
      try {
        const data = await loadData();
        render(target, data);
      } catch (error) {
        target.innerHTML = `<div class="card">${UI.empty(error.message || "无法读取包列表", "!")}</div>`;
      }
      return { destroy: () => {} };
    },
  });
})();
