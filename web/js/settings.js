/**
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 */

/* Schema-driven settings renderer. */
(function () {
  "use strict";

  const GROUP_LABELS = {
    core: "框架设置",
    capability: "能力绑定",
    plugin: "插件设置",
    module: "模块设置",
  };

  function fieldId(sectionId, key) {
    return `field-${sectionId}-${key.replace(/[^a-zA-Z0-9_-]/g, "-")}`;
  }

  function sectionValues(values, section) {
    if (section.id === "capabilities") {
      const result = Object.assign({}, values.capabilities || {});
      for (const field of section.fields || []) {
        if (result[field.key] == null && field.default != null) result[field.key] = field.default;
      }
      return result;
    }
    return Object.assign({}, values[section.id] || {});
  }

  function renderField(section, field, current, hasValue) {
    const id = fieldId(section.id, field.key);
    const label = UI.escapeHtml(field.label || field.key);
    const required = field.required ? '<span class="required">*</span>' : "";
    const help = field.help ? `<div class="form-help">${UI.escapeHtml(field.help)}</div>` : "";
    let control = "";

    if (field.type === "info") {
      return `<div class="form-row"><div class="form-help">${UI.escapeHtml(field.label || "")}</div></div>`;
    }

    if (field.type === "boolean") {
      return `
        <div class="form-row">
          <div class="checkbox-row">
            <div>
              <div class="form-label"><label for="${id}">${label}${required}</label></div>
              ${help}
            </div>
            <label class="switch">
              <input type="checkbox" id="${id}" data-key="${UI.escapeHtml(field.key)}" ${current ? "checked" : ""}>
              <span></span>
            </label>
          </div>
        </div>`;
    }

    if (field.type === "select") {
      const options = (field.options || []).map((option) => {
        const value = String(option.value == null ? "" : option.value);
        const selected = String(current == null ? "" : current) === value ? "selected" : "";
        return `<option value="${UI.escapeHtml(value)}" ${selected}>${UI.escapeHtml(option.label || value)}</option>`;
      }).join("");
      control = `<select class="select" id="${id}" data-key="${UI.escapeHtml(field.key)}">${options}</select>`;
      return `<div class="form-row"><label class="form-label" for="${id}">${label}${required}</label>${control}${help}</div>`;
    }

    if (field.type === "textarea") {
      control = `<textarea class="textarea" id="${id}" data-key="${UI.escapeHtml(field.key)}" rows="${field.rows || 4}" placeholder="${UI.escapeHtml(field.placeholder || "")}">${UI.escapeHtml(current || "")}</textarea>`;
      return `<div class="form-row"><label class="form-label" for="${id}">${label}${required}</label>${control}${help}</div>`;
    }

    if (field.type === "password") {
      const configured = Boolean(hasValue);
      control = `
        <input class="input" id="${id}" data-key="${UI.escapeHtml(field.key)}" type="password"
          autocomplete="new-password" placeholder="${UI.escapeHtml(configured ? "已配置，留空保留原值" : (field.placeholder || "未配置"))}">
        <div class="form-inline mt-8">
          <span class="password-state">${configured ? "已配置" : "未配置"}</span>
          ${configured ? `<label class="form-inline text-sm"><input type="checkbox" data-clear-key="${UI.escapeHtml(field.key)}"> 保存时清除</label>` : ""}
        </div>`;
      return `<div class="form-row"><label class="form-label" for="${id}">${label}${required}</label>${control}${help}</div>`;
    }

    if (field.type === "path") {
      control = `
        <div class="input-with-button">
          <input class="input" id="${id}" data-key="${UI.escapeHtml(field.key)}" value="${UI.escapeHtml(current || "")}" placeholder="${UI.escapeHtml(field.placeholder || "")}">
          <button class="btn btn-sm" type="button" data-choose-path="${UI.escapeHtml(field.key)}" data-path-mode="${field.mode || "dir"}">选择…</button>
        </div>`;
      return `<div class="form-row"><label class="form-label" for="${id}">${label}${required}</label>${control}${help}</div>`;
    }

    const type = field.type === "number" || field.type === "integer" ? "number" : "text";
    const step = field.step != null ? `step="${field.step}"` : (field.type === "integer" ? 'step="1"' : "");
    const min = field.min != null ? `min="${field.min}"` : "";
    const max = field.max != null ? `max="${field.max}"` : "";
    control = `<input class="input" id="${id}" data-key="${UI.escapeHtml(field.key)}" type="${type}" ${step} ${min} ${max} value="${UI.escapeHtml(current == null ? "" : current)}" placeholder="${UI.escapeHtml(field.placeholder || "")}">`;
    return `<div class="form-row"><label class="form-label" for="${id}">${label}${required}</label>${control}${help}</div>`;
  }

  function renderSection(section, values) {
    const currentValues = sectionValues(values, section);
    const hasValueMap = currentValues.__has_value || {};
    const fields = (section.fields || []).map((field) =>
      renderField(section, field, currentValues[field.key], hasValueMap[field.key])
    ).join("");
    return `
      <section class="card" id="settings-section-${UI.escapeHtml(section.id)}" data-section="${UI.escapeHtml(section.id)}">
        <div class="card-head">
          <div>
            <h3 class="card-title">${UI.escapeHtml(section.title || section.id)}</h3>
            ${section.description ? `<div class="card-subtitle">${UI.escapeHtml(section.description)}</div>` : ""}
          </div>
          <div class="flex gap-8">
            <button class="btn btn-sm" data-reset-section>恢复默认</button>
            <button class="btn btn-primary btn-sm" data-save-section>保存</button>
          </div>
        </div>
        <div class="form-section">${fields || '<div class="muted">暂无设置项</div>'}</div>
      </section>`;
  }

  async function saveSection(sectionEl, section) {
    const sectionId = section.id;
    const values = {};
    sectionEl.querySelectorAll("[data-key]").forEach((input) => {
      const key = input.dataset.key;
      if (input.type === "checkbox" && input.closest(".switch")) {
        values[key] = Boolean(input.checked);
      } else if (input.type === "checkbox") {
        return;
      } else if (input.type === "number") {
        values[key] = input.value === "" ? null : Number(input.value);
      } else {
        values[key] = input.value;
      }
    });
    sectionEl.querySelectorAll("[data-clear-key]").forEach((checkbox) => {
      if (checkbox.checked) values[checkbox.dataset.clearKey] = null;
    });
    const buttons = sectionEl.querySelectorAll("button");
    buttons.forEach((button) => { button.disabled = true; });
    try {
      await API.must("save_settings", sectionId, values);
      UI.toast("设置已保存", "success");
      return true;
    } catch (error) {
      UI.toast(error.message || "保存失败", "error", 5000);
      return false;
    } finally {
      buttons.forEach((button) => { button.disabled = false; });
    }
  }

  async function choosePath(input, mode, key) {
    try {
      const result = mode === "file" ? await API.must("choose_file") : await API.must("choose_directory");
      if (result.cancelled) return;
      if (result.path) {
        input.value = result.path;
        input.dataset.key = key;
      }
    } catch (error) {
      UI.toast(error.message || "无法选择路径", "error");
    }
  }

  function bindSection(sectionEl, section, reload) {
    sectionEl.querySelector("[data-save-section]").addEventListener("click", async () => {
      const ok = await saveSection(sectionEl, section);
      if (ok && reload) await reload();
    });
    sectionEl.querySelector("[data-reset-section]").addEventListener("click", async () => {
      const ok = await UI.modal({
        title: "恢复默认",
        message: `确定把“${section.title || section.id}”恢复为默认值吗？`,
        confirmText: "恢复",
        danger: true,
      });
      if (!ok) return;
      try {
        await API.must("reset_settings", section.id);
        UI.toast("已恢复默认值", "success");
        if (reload) await reload();
      } catch (error) {
        UI.toast(error.message || "恢复失败", "error");
      }
    });
    sectionEl.querySelectorAll("[data-choose-path]").forEach((button) => {
      const key = button.dataset.choosePath;
      const mode = button.dataset.pathMode;
      const input = sectionEl.querySelector(`[data-key="${CSS.escape(key)}"]`);
      button.addEventListener("click", () => choosePath(input, mode, key));
    });
  }

  function groupSections(sections) {
    const groups = new Map();
    for (const section of sections) {
      const group = section.group || "core";
      if (!groups.has(group)) groups.set(group, []);
      groups.get(group).push(section);
    }
    const order = ["core", "capability", "plugin", "module"];
    return order.filter((key) => groups.has(key)).map((key) => ({ key, label: GROUP_LABELS[key] || key, sections: groups.get(key) }));
  }

  function renderLegalPanel(panel, section, values) {
    const legal = (values && values.legal) || {};
    const accepted = Boolean(legal.accepted);
    const acceptedAt = legal.accepted_at ? String(legal.accepted_at) : "";
    const state = accepted
      ? UI.badge(acceptedAt ? `已同意 · ${acceptedAt}` : "已同意", "success")
      : UI.badge("尚未同意", "warning");
    panel.innerHTML = `
      <section class="card" id="settings-section-legal" data-section="legal">
        <div class="card-head">
          <div>
            <h3 class="card-title">${UI.escapeHtml(section.title || "许可协议")}</h3>
            <div class="card-subtitle">软件许可协议在前，开源协议在后；与首次启动弹窗、安装包许可页是同一份文本。</div>
          </div>
          <div class="legal-state">${state}</div>
        </div>
        <div class="legal-panel-body" data-legal-body></div>
      </section>`;

    const body = panel.querySelector("[data-legal-body]");
    if (!window.LegalDoc) {
      body.innerHTML = UI.empty("协议组件未加载，请重新打开设置页", "!");
      return;
    }
    void window.LegalDoc.mount(body, { title: true });
  }

  async function renderStoragePanel(panel, onConfigCleared) {
    panel.innerHTML = `
      <div class="card" id="settings-section-storage">
        <div class="card-head">
          <div>
            <h3 class="card-title">数据清理</h3>
            <div class="card-subtitle">快速查看并清理安装目录与数据目录中的日志、模型和缓存文件。</div>
          </div>
          <button class="btn btn-sm" type="button" data-storage-refresh>重新统计</button>
        </div>
        <div data-storage-body>
          <div class="page-loading"><span class="spinner"></span> 正在统计磁盘占用…</div>
        </div>
      </div>`;

    const body = panel.querySelector("[data-storage-body]");
    const refreshBtn = panel.querySelector("[data-storage-refresh]");

    async function loadUsage(preserveSelection) {
      const checkedBefore = new Set(
        Array.from(body.querySelectorAll('input[name="storage-cat"]:checked')).map((el) => el.value)
      );
      refreshBtn.disabled = true;
      try {
        const res = await API.must("get_storage_usage");
        const categories = res.categories || [];
        body.innerHTML = `
          <div class="storage-meta">
            <div><span class="muted">数据目录：</span><code class="mono">${UI.escapeHtml(res.data_dir || "")}</code></div>
            <div><span class="muted">安装目录：</span><code class="mono">${UI.escapeHtml(res.install_dir || "")}</code></div>
            <div><span class="muted">总计占用：</span><strong>${UI.escapeHtml(UI.formatBytes(res.total_bytes || 0))}</strong></div>
          </div>
          <div class="storage-list">
            ${categories.map((cat) => {
              const checked = preserveSelection ? checkedBefore.has(cat.id) : Boolean(cat.default_checked);
              return `
                <label class="storage-row">
                  <input type="checkbox" name="storage-cat" value="${UI.escapeHtml(cat.id)}" ${checked ? "checked" : ""}>
                  <div class="storage-row-main">
                    <div class="storage-row-title">
                      <strong>${UI.escapeHtml(cat.label)}</strong>
                      <span class="badge">${UI.escapeHtml(UI.formatBytes(cat.size_bytes || 0))} · ${Number(cat.file_count || 0)} 个文件</span>
                    </div>
                    <div class="form-help">${UI.escapeHtml(cat.description || "")}</div>
                    <div class="storage-paths mono">${UI.escapeHtml((cat.paths || []).join(" | "))}</div>
                  </div>
                </label>`;
            }).join("")}
          </div>
          <div class="form-actions">
            <button class="btn btn-danger" type="button" data-storage-clean>清理选中项</button>
            <button class="btn" type="button" data-storage-safe>仅选日志</button>
          </div>`;

        body.querySelector("[data-storage-safe]").addEventListener("click", () => {
          // 浏览器与缓存会清掉登录状态，只能手动勾选，这里只帮选日志。
          body.querySelectorAll('input[name="storage-cat"]').forEach((input) => {
            input.checked = input.value === "logs";
          });
        });

        body.querySelector("[data-storage-clean]").addEventListener("click", async () => {
          const selected = Array.from(body.querySelectorAll('input[name="storage-cat"]:checked')).map((el) => el.value);
          if (!selected.length) {
            UI.toast("请先勾选要清理的数据类型", "warn");
            return;
          }
          const selectedCats = categories.filter((c) => selected.includes(c.id));
          const totalSelectedBytes = selectedCats.reduce((sum, c) => sum + Number(c.size_bytes || 0), 0);
          const labels = selectedCats.map((c) => `• ${c.label}（${UI.formatBytes(c.size_bytes || 0)}）`).join("\n");
          const ok = await UI.modal({
            title: "确认清理数据",
            subtitle: `预计释放约 ${UI.formatBytes(totalSelectedBytes)}，删除后无法恢复`,
            message: `${labels}\n\n正在运行或占用的日志文件将自动跳过或清空内容。`,
            confirmText: "立即清理",
            cancelText: "取消",
            danger: true,
          });
          if (!ok) return;

          const cleanBtn = body.querySelector("[data-storage-clean]");
          cleanBtn.disabled = true;
          cleanBtn.textContent = "清理中…";
          try {
            const cleaned = await API.must("clean_storage", selected);
            const skippedNote = cleaned.skipped_files ? `（跳过 ${cleaned.skipped_files} 个占用文件）` : "";
            UI.toast(`已释放 ${UI.formatBytes(cleaned.freed_bytes || 0)}，清理 ${cleaned.deleted_files || 0} 个文件${skippedNote}`, "success", 4500);
            if (selected.includes("config")) {
              UI.toast("配置文件已重置，部分状态将在刷新或重启后生效", "warn", 5000);
              if (typeof onConfigCleared === "function") {
                await onConfigCleared();
                return;
              }
            }
            await loadUsage(true);
          } catch (error) {
            UI.toast(error.message || "清理失败", "error");
            cleanBtn.disabled = false;
            cleanBtn.textContent = "清理选中项";
          }
        });
      } catch (error) {
        body.innerHTML = UI.empty(error.message || "无法读取存储统计", "!");
      } finally {
        refreshBtn.disabled = false;
      }
    }

    refreshBtn.addEventListener("click", () => void loadUsage(true));
    await loadUsage(false);
    void renderJunkPanel(panel);
  }

  /* 垃圾清理：扫描缓存与临时文件，逐项勾选后清理。 */
  async function renderJunkPanel(panel) {
    const card = document.createElement("div");
    card.className = "card";
    card.id = "settings-junk-card";
    card.innerHTML = `
      <div class="card-head">
        <div>
          <h3 class="card-title">垃圾清理</h3>
          <div class="card-subtitle">扫描缓存与临时文件；不会动登录状态、书签、设置和模型。</div>
        </div>
        <button class="btn btn-sm" type="button" data-junk-rescan>重新扫描</button>
      </div>
      <div data-junk-body>
        <div class="page-loading"><span class="spinner"></span> 正在扫描缓存文件…</div>
      </div>`;
    panel.appendChild(card);

    const body = card.querySelector("[data-junk-body]");
    const rescanBtn = card.querySelector("[data-junk-rescan]");

    async function load(preserveSelection) {
      const before = new Set(
        Array.from(body.querySelectorAll('input[name="junk-item"]:checked')).map((el) => el.value)
      );
      rescanBtn.disabled = true;
      try {
        const res = await API.must("scan_junk_files");
        const items = (res.items || []).filter((item) => item.available);
        if (!items.length) {
          body.innerHTML = UI.empty("没有发现可清理的缓存文件", "✓");
          return;
        }
        body.innerHTML = `
          <div class="storage-meta">
            <div><span class="muted">合计：</span><strong>${UI.formatBytes(res.total_bytes || 0)}</strong>
              · ${Number(res.total_files || 0)} 个文件</div>
            <div><span class="muted">扫描时间：</span>${UI.escapeHtml(res.scanned_at || "")}</div>
          </div>
          <div class="storage-list">
            ${items.map((item) => {
              const checked = preserveSelection ? before.has(item.id) : Boolean(item.default_checked);
              const allPaths = item.paths || [];
              const shownPaths = allPaths.slice(0, 2);
              const hidden = Math.max(0, allPaths.length - shownPaths.length);
              const pathLines = shownPaths.map((value) => UI.escapeHtml(value)).join("<br>");
              const pathText = `${pathLines}${
                hidden ? `<br><span class="muted">…共 ${allPaths.length} 处</span>` : ""
              }`;
              return `
                <label class="storage-row">
                  <input type="checkbox" name="junk-item" value="${UI.escapeHtml(item.id)}" ${checked ? "checked" : ""}>
                  <div class="storage-row-main">
                    <div class="storage-row-title">
                      <strong>${UI.escapeHtml(item.label)}</strong>
                      <span class="badge">${UI.formatBytes(item.size_bytes || 0)} · ${Number(item.file_count || 0)} 个文件</span>
                    </div>
                    <div class="form-help">${UI.escapeHtml(item.description || "")}</div>
                    <div class="storage-paths mono" title="${UI.escapeHtml(allPaths.join("\n"))}">${pathText}</div>
                  </div>
                </label>`;
            }).join("")}
          </div>
          <div class="form-actions">
            <button class="btn btn-danger" type="button" data-junk-clean>清理选中项</button>
            <button class="btn" type="button" data-junk-default>恢复默认勾选</button>
          </div>`;

        body.querySelector("[data-junk-default]").addEventListener("click", () => {
          body.querySelectorAll('input[name="junk-item"]').forEach((input) => {
            const item = items.find((entry) => entry.id === input.value);
            input.checked = Boolean(item && item.default_checked);
          });
        });

        body.querySelector("[data-junk-clean]").addEventListener("click", async () => {
          const selected = Array.from(
            body.querySelectorAll('input[name="junk-item"]:checked')
          ).map((el) => el.value);
          if (!selected.length) {
            UI.toast("请先勾选要清理的项目", "warn");
            return;
          }
          const chosen = items.filter((item) => selected.includes(item.id));
          const total = chosen.reduce((sum, item) => sum + Number(item.size_bytes || 0), 0);
          const labels = chosen.map((item) => `• ${item.label}（${UI.formatBytes(item.size_bytes || 0)}）`).join("\n");
          const ok = await UI.modal({
            title: "确认清理垃圾文件",
            subtitle: `预计释放约 ${UI.formatBytes(total)}`,
            message: `${labels}\n\n浏览器正在运行时，被占用的缓存文件会自动跳过；登录状态、书签与设置不受影响。`,
            confirmText: "立即清理",
            cancelText: "取消",
            danger: true,
          });
          if (!ok) return;

          const cleanBtn = body.querySelector("[data-junk-clean]");
          cleanBtn.disabled = true;
          cleanBtn.textContent = "清理中…";
          try {
            const cleaned = await API.must("clean_junk_files", selected);
            const skippedNote = cleaned.skipped_files ? `（跳过 ${cleaned.skipped_files} 个占用文件）` : "";
            UI.toast(
              `已释放 ${UI.formatBytes(cleaned.freed_bytes || 0)}，清理 ${cleaned.deleted_files || 0} 个文件${skippedNote}`,
              "success",
              4500
            );
            await load(false);
          } catch (error) {
            UI.toast(error.message || "清理失败", "error");
            cleanBtn.disabled = false;
            cleanBtn.textContent = "清理选中项";
          }
        });
      } catch (error) {
        body.innerHTML = UI.empty(error.message || "扫描缓存文件失败", "!");
      } finally {
        rescanBtn.disabled = false;
      }
    }

    rescanBtn.addEventListener("click", () => void load(true));
    await load(false);
  }

  function render(container, sections, values, reload, initialSectionId) {
    const list = (sections || []).slice();
    if (!list.some((s) => s.id === "storage")) {
      list.push({ id: "storage", title: "数据清理", group: "core", custom: "storage" });
    }
    const groups = groupSections(list);
    const allSections = groups.flatMap((g) => g.sections);
    if (!allSections.length) {
      container.innerHTML = `<div class="card">${UI.empty("没有可配置项")}</div>`;
      return;
    }

    let activeId = initialSectionId && allSections.some((s) => s.id === initialSectionId)
      ? initialSectionId
      : allSections[0].id;

    const nav = groups.map((group) => `
      <div class="settings-nav-group">
        <div class="nav-section">${UI.escapeHtml(group.label)}</div>
        ${group.sections.map((section) => `
          <button type="button" class="nav-item settings-nav-item ${section.id === activeId ? "active" : ""}" data-goto="${UI.escapeHtml(section.id)}">
            <span class="nav-text">${UI.escapeHtml(section.title || section.id)}</span>
          </button>`).join("")}
      </div>
    `).join("");

    container.innerHTML = `
      <div class="settings-layout">
        <aside class="card settings-sidebar" aria-label="设置分类">${nav}</aside>
        <div class="settings-content" data-role="settings-panel"></div>
      </div>`;

    const panel = container.querySelector('[data-role="settings-panel"]');
    const navItems = container.querySelectorAll("[data-goto]");

    function selectSection(sectionId) {
      const section = allSections.find((s) => s.id === sectionId) || allSections[0];
      activeId = section.id;
      navItems.forEach((item) => {
        item.classList.toggle("active", item.dataset.goto === activeId);
      });
      if (section.custom === "storage") {
        void renderStoragePanel(panel, () => reload("storage"));
        return;
      }
      if (section.custom === "legal") {
        renderLegalPanel(panel, section, values || {});
        return;
      }
      panel.innerHTML = renderSection(section, values || {});
      const sectionEl = panel.querySelector(`#settings-section-${CSS.escape(section.id)}`);
      if (sectionEl) bindSection(sectionEl, section, () => reload(activeId));
    }

    navItems.forEach((item) => {
      item.addEventListener("click", () => selectSection(item.dataset.goto));
    });

    selectSection(activeId);
  }

  function renderSections(container, sections, values, reload) {
    const list = sections || [];
    container.innerHTML = list.length
      ? list.map((section) => renderSection(section, values || {})).join("")
      : UI.empty("没有可配置项");
    for (const section of list) {
      const sectionEl = container.querySelector(`#settings-section-${CSS.escape(section.id)}`);
      if (sectionEl) bindSection(sectionEl, section, reload);
    }
  }

  window.SettingsUI = { render, renderSections };
})();
