/**
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 */

(function () {
  "use strict";

  function formatBytes(value) {
    const bytes = Number(value || 0);
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    if (bytes < 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
    return `${(bytes / 1024 / 1024 / 1024).toFixed(2)} GB`;
  }

  const SOURCE_LABELS = { download: "用户下载", bundled: "内置", ollama: "Ollama" };

  function renderInstalled(container, data) {
    const models = (data && data.models) || [];
    const ollama = (data && data.ollama) || {};
    const total = Number((data && data.total_bytes) || 0);
    const scanDir = (data && data.models_dir) || "";
    let rows = "";
    if (!models.length) {
      rows = '<p class="form-help">未发现已安装的模型。下载完成后会自动刷新。</p>';
    } else {
      rows = `<div class="installed-list">${models.map((model) => {
        const missing = (model.files_missing || []).length;
        const status = model.complete
          ? '<span class="badge success">已安装</span>'
          : `<span class="badge warning">缺少 ${missing} 个文件</span>`;
        const source = SOURCE_LABELS[model.source] || model.source || "";
        const location = model.kind === "ollama" ? `Ollama · ${model.path}` : String(model.path || "");
        return `<div class="installed-item">
          <div class="installed-item-head">
            <strong>${UI.escapeHtml(model.name)}</strong>
            ${status}
          </div>
          <div class="form-help">${UI.escapeHtml(source)} · ${formatBytes(model.size_bytes)} · <span class="mono">${UI.escapeHtml(location)}</span></div>
        </div>`;
      }).join("")}</div>`;
    }
    const notes = [];
    if (scanDir) notes.push(`扫描目录：${scanDir}`);
    if (total) notes.push(`合计 ${formatBytes(total)}`);
    if (ollama.enabled && !ollama.ok) notes.push(`Ollama 未连接（${ollama.endpoint || ""}）`);
    container.innerHTML = `${rows}<p class="form-help mt-14">${UI.escapeHtml(notes.join(" · "))}</p>`;
  }

  function renderModels(root, models) {
    root.innerHTML = (models || []).map((model) => {
      const isOllama = model.kind === "ollama";
      const fileCount = (model.files || []).length;
      const techBody = isOllama
        ? `<div>Ollama 标签：<code>${UI.escapeHtml(model.ollama_tag)}</code></div>
           <div class="mt-8">由 Ollama 管理模型文件，无需手动设置目录。</div>`
        : `${(model.files || []).map((file) => `<div><code>${UI.escapeHtml(file)}</code></div>`).join("")}
           ${(model.repositories || []).length ? `<div class="model-repositories mt-8">${model.repositories.map((repo) => {
             const path = repo.split("/").map(encodeURIComponent).join("/");
             return `<a href="https://huggingface.co/${path}" target="_blank" rel="noopener noreferrer">${UI.escapeHtml(repo)}</a>`;
           }).join(" · ")}</div>` : ""}`;
      return `
      <article class="card model-card">
        <div class="model-card-body">
          <div class="card-head">
            <div>
              <div class="flex gap-8 items-center flex-wrap">
                <h2 class="card-title">${UI.escapeHtml(model.name)}</h2>
                <span class="badge ${isOllama ? "primary" : ""}">${isOllama ? "Ollama" : `${fileCount || 1} 个文件`}</span>
              </div>
              <p class="card-subtitle mb-0">${UI.escapeHtml(model.description)}</p>
            </div>
          </div>
          <details class="model-tech-details">
            <summary>查看文件与来源</summary>
            <div class="model-files">${techBody}</div>
          </details>
        </div>
        <div class="model-card-foot">
          <button class="btn btn-primary btn-sm model-download" data-model-id="${UI.escapeHtml(model.id)}" data-kind="${UI.escapeHtml(model.kind || "files")}" data-mirrors="${UI.escapeHtml((model.mirrors || ["auto"]).join(","))}">${isOllama ? "拉取到 Ollama" : "一键下载"}</button>
        </div>
      </article>`;
    }).join("");
  }

  function flashModelCard(root, modelId) {
    if (!modelId) return;
    const button = root.querySelector(`.model-download[data-model-id="${CSS.escape(modelId)}"]`);
    const card = button && button.closest(".model-card");
    if (!card) return;
    card.scrollIntoView({ behavior: "smooth", block: "center" });
    card.classList.remove("is-flash");
    // Restart the animation when the same card is targeted twice in a row.
    void card.offsetWidth;
    card.classList.add("is-flash");
    window.setTimeout(() => card.classList.remove("is-flash"), 1600);
  }

  function renderDownloadStatus(container, download, root) {
    if (!download || download.state === "idle") {
      container.hidden = true;
      container.innerHTML = "";
      root.querySelectorAll(".model-download").forEach((button) => {
        button.disabled = false;
        button.textContent = button.dataset.kind === "ollama" ? "拉取到 Ollama" : "下载";
      });
      return;
    }
    container.hidden = false;
    const busy = ["downloading", "cancelling"].includes(download.state);
    root.querySelectorAll(".model-download").forEach((button) => {
      const active = busy && button.dataset.modelId === download.model_id;
      button.disabled = busy;
      button.textContent = active
        ? (download.kind === "ollama" ? "拉取中…" : "下载中…")
        : (button.dataset.kind === "ollama" ? "拉取到 Ollama" : "下载");
    });
    const total = Number(download.current_total || 0);
    const current = Number(download.current_bytes || 0);
    const count = Number(download.file_count || 0);
    const completed = Number(download.completed_files || 0);
    const calculated = count
      ? Math.round((completed + (total ? Math.min(1, current / total) : 0)) * 100 / count)
      : Number(download.progress || 0);
    const progress = download.state === "completed" ? 100 : Math.min(100, calculated);
    let stateText = {
      downloading: "正在下载",
      cancelling: "正在取消…",
      completed: "下载完成",
      cancelled: "已取消",
      failed: "下载失败",
    }[download.state] || download.state;
    if (download.kind === "ollama") {
      stateText = {
        downloading: "正在拉取",
        cancelling: "正在取消…",
        completed: "拉取完成",
        cancelled: "已取消",
        failed: "拉取失败",
      }[download.state] || download.state;
    }
    const source = download.mirror_name
      ? `源：${download.mirror_name}${download.mirror_speed ? `（${formatBytes(download.mirror_speed)}/s）` : ""}`
      : "";
    const detail = busy
      ? `${completed + 1}/${count} · ${download.current_file || ""} · ${formatBytes(current)}${total ? ` / ${formatBytes(total)}` : ""}${source ? ` · ${source}` : ""}`
      : [download.error || download.target_dir || "", source].filter(Boolean).join(" · ");
    container.innerHTML = `
      <div class="model-status-head">
        <div>
          <strong>${UI.escapeHtml(download.name || "模型下载")}：${UI.escapeHtml(stateText)}</strong>
          <div class="form-help">${UI.escapeHtml(detail)}</div>
        </div>
        ${busy ? '<button class="btn btn-sm btn-danger" id="model-download-cancel">取消下载</button>' : ""}
      </div>
      <div class="model-progress-track" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${progress}">
        <span style="width:${progress}%"></span>
      </div>
      <div class="form-help">${progress}% · ${download.kind === "ollama" ? "模型位置：" : "保存位置："}${UI.escapeHtml(download.target_dir || "")}</div>`;
  }

  window.definePage("models", {
    async init(params, root) {
      const target = root.querySelector("#models-root") || root;
      target.innerHTML = '<div class="page-loading"><span class="spinner"></span> 正在读取模型列表…</div>';
      let timer = null;
      let polling = false;

      try {
        const result = await API.must("get_model_download_catalog");
        target.innerHTML = `
          <div class="page-header">
            <div>
              <h1 class="page-title">模型下载</h1>
              <p class="page-subtitle">本地语音、OCR 与 Ollama 模型统一管理，下载过程仅在本机完成。什么，你不使用模型，那玩不了了。</p>
            </div>
          </div>
          <section class="card model-target">
            <div class="model-toolbar-grid">
              <div class="form-row mb-0">
                <label class="form-label" for="model-target-dir">保存目录</label>
                <div class="input-with-button">
                  <input class="input" id="model-target-dir" value="${UI.escapeHtml(result.default_dir || "")}" />
                  <button class="btn btn-sm" id="model-pick-dir">选择…</button>
                </div>
              </div>
              <div class="form-row mb-0">
                <label class="form-label" for="model-mirror">下载源</label>
                <select class="select" id="model-mirror"></select>
              </div>
            </div>
            <p class="form-help mt-8 mb-0" id="model-mirror-help">自动模式会优先选择最快的镜像；已有文件会自动跳过。</p>
          </section>
          <div id="model-download-status" class="card model-download-status" hidden></div>
          <div id="model-list" class="grid grid-2 mt-14"></div>
          <section class="card model-installed mt-14">
            <div class="card-head">
              <div>
                <h2 class="card-title">已安装模型</h2>
                <p class="card-subtitle mb-0">这里能看到模型保存目录、内置模型和本地 Ollama。</p>
              </div>
              <button class="btn btn-sm" id="model-installed-refresh">重新扫描</button>
            </div>
            <div id="model-installed-body"></div>
          </section>`;

        const status = target.querySelector("#model-download-status");
        const mirrorSelect = target.querySelector("#model-mirror");
        mirrorSelect.innerHTML = (result.mirrors || []).map((item) => (
          `<option value="${UI.escapeHtml(item.id)}">${UI.escapeHtml(item.name)}</option>`
        )).join("");
        mirrorSelect.value = result.mirror || "auto";
        if (!mirrorSelect.value) mirrorSelect.value = "auto";
        mirrorSelect.addEventListener("change", async () => {
          try {
            await API.must("set_model_mirror", mirrorSelect.value);
          } catch (error) {
            UI.toast(error.message || "无法保存下载源", "error");
          }
        });
        const installedBody = target.querySelector("#model-installed-body");
        const installedButton = target.querySelector("#model-installed-refresh");
        let lastDownloadState = (result.download && result.download.state) || "idle";

        const refreshInstalled = async () => {
          if (!installedBody) return;
          installedButton.disabled = true;
          installedBody.innerHTML = '<p class="form-help"><span class="spinner"></span> 正在扫描…</p>';
          try {
            const dir = target.querySelector("#model-target-dir").value.trim();
            const data = await API.must("get_installed_models", dir);
            renderInstalled(installedBody, data);
          } catch (error) {
            installedBody.innerHTML = `<p class="form-help">${UI.escapeHtml(error.message || "无法读取已安装模型")}</p>`;
          } finally {
            installedButton.disabled = false;
          }
        };

        renderModels(target.querySelector("#model-list"), result.models || []);
        flashModelCard(target, params && params.highlight);
        renderDownloadStatus(status, result.download, target);
        installedButton.addEventListener("click", () => void refreshInstalled());
        target.querySelector("#model-target-dir").addEventListener("change", () => void refreshInstalled());
        void refreshInstalled();

        target.querySelector("#model-pick-dir").addEventListener("click", async () => {
          try {
            const selected = await API.must("choose_directory");
            if (selected.path) target.querySelector("#model-target-dir").value = selected.path;
          } catch (error) {
            UI.toast(error.message || "无法选择目录", "error");
          }
        });

        target.querySelectorAll(".model-download").forEach((button) => {
          button.addEventListener("click", async () => {
            button.disabled = true;
            try {
              const targetDir = target.querySelector("#model-target-dir").value.trim();
              const isOllama = button.dataset.kind === "ollama";
              if (!isOllama && !targetDir) {
                throw new Error("请选择模型保存目录");
              }
              let mirror = "auto";
              if (!isOllama && mirrorSelect.value !== "auto") {
                const supported = (button.dataset.mirrors || "auto").split(",");
                if (!supported.includes(mirrorSelect.value)) {
                  const label = mirrorSelect.options[mirrorSelect.selectedIndex]?.textContent || mirrorSelect.value;
                  throw new Error(`该模型没有「${label}」下载源`);
                }
                mirror = mirrorSelect.value;
              }
              const started = await API.must("start_model_download", button.dataset.modelId, targetDir, mirror);
              lastDownloadState = (started.download && started.download.state) || "downloading";
              renderDownloadStatus(status, started.download, target);
            } catch (error) {
              button.disabled = false;
              UI.toast(error.message || "无法开始下载", "error", 6000);
            }
          });
        });

        status.addEventListener("click", async (event) => {
          if (!event.target.closest("#model-download-cancel")) return;
          try {
            const cancelled = await API.must("cancel_model_download");
            renderDownloadStatus(status, cancelled.download, target);
          } catch (error) {
            UI.toast(error.message || "无法取消下载", "error");
          }
        });

        const refreshStatus = async () => {
          if (polling) return;
          polling = true;
          try {
            const latest = await API.call("get_model_download_status");
            if (latest && latest.ok) {
              const nextState = (latest.download && latest.download.state) || "";
              if (["completed", "cancelled", "failed"].includes(nextState) && nextState !== lastDownloadState) {
                void refreshInstalled();
              }
              lastDownloadState = nextState || lastDownloadState;
              renderDownloadStatus(status, latest.download, target);
            }
          } catch (error) {
            console.warn("读取模型下载状态失败", error);
          } finally {
            polling = false;
          }
        };
        timer = window.setInterval(() => void refreshStatus(), 500);
        return { destroy: () => { if (timer !== null) window.clearInterval(timer); } };
      } catch (error) {
        target.innerHTML = `<div class="card">${UI.empty(error.message || "无法读取模型列表", "!")}</div>`;
        return { destroy: () => { if (timer !== null) window.clearInterval(timer); } };
      }
    },
  });
})();
