/**
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 */

/* Shared renderer for 《软件许可协议》 + 《开源协议》。

   首次启动弹窗（index.html）和「设置 → 许可协议」都调用 LegalDoc.mount()，
   文本由后端 freeocs/legal.py 提供，安装包许可页也用同一份内容生成。 */
(function () {
  "use strict";

  let cached = null;
  let pending = null;

  async function load(force) {
    if (cached && !force) return cached;
    if (!pending) {
      pending = API.must("get_license_document")
        .then((result) => {
          cached = (result && result.document) || {};
          return cached;
        })
        .finally(() => {
          pending = null;
        });
    }
    return pending;
  }

  function esc(value) {
    return UI.escapeHtml(value == null ? "" : String(value));
  }

  function paragraphs(items) {
    return (items || []).map((text) => `<p>${esc(text)}</p>`).join("");
  }

  function softwareHtml(software, options) {
    const doc = software || {};
    const head = options && options.title
      ? `<header class="legal-head">
          <h2 class="legal-title">${esc(doc.title || "软件许可协议")}</h2>
          <p class="license-doc-sub">${esc(doc.lead || doc.version || "")}</p>
        </header>`
      : "";
    const preamble = doc.preamble ? `<p class="legal-preamble">${esc(doc.preamble)}</p>` : "";
    const sections = (doc.sections || []).map((section) => `
      <section class="legal-section">
        <h3>${esc(section.heading)}</h3>
        ${paragraphs(section.paragraphs)}
      </section>`).join("");
    return `${head}${preamble}${sections}`;
  }

  function openSourceHtml(open) {
    const doc = open || {};
    const credits = (doc.credits || []).map((item) => `
      <li class="legal-credit">
        <div class="legal-credit-head">
          <strong>${esc(item.name)}</strong>
          <span class="legal-tag">${esc(item.spdx)}</span>
        </div>
        <div class="legal-credit-note">${esc(item.note)}
          <a href="${esc(item.url)}" target="_blank" rel="noreferrer">${esc(item.url)}</a></div>
      </li>`).join("");
    const text = doc.text || "";
    const lines = text ? text.split("\n").length : 0;
    return `
      <section class="legal-section legal-open-source">
        <h3>开源协议</h3>
        <p>${esc(doc.intro)}</p>
        <p class="legal-license-name">
          <strong>${esc(doc.title)}</strong>
          <span class="legal-tag">${esc(doc.spdx)}</span>
          <a href="${esc(doc.url)}" target="_blank" rel="noreferrer">${esc(doc.url)}</a>
        </p>
        ${credits ? `<p>${esc(doc.notice)}</p><ul class="legal-credits">${credits}</ul>` : ""}
        <details class="legal-details">
          <summary>展开 ${esc(doc.title)} 英文原文（共 ${lines} 行）</summary>
          <pre class="legal-text">${esc(text)}</pre>
        </details>
      </section>`;
  }

  function render(doc, options) {
    const data = doc || {};
    return `<article class="legal-doc">
      ${softwareHtml(data.software, options)}
      ${openSourceHtml(data.open_source)}
      ${data.copyright ? `<footer class="legal-copyright">${esc(data.copyright).replace(/\n/g, "<br>")}</footer>` : ""}
    </article>`;
  }

  async function mount(container, options) {
    if (!container) return null;
    container.innerHTML = '<div class="page-loading"><span class="spinner"></span> 正在读取协议…</div>';
    try {
      const doc = await load();
      container.innerHTML = render(doc, options || {});
      return doc;
    } catch (error) {
      const message = (error && error.message) || "未知错误";
      container.innerHTML = `<div class="legal-error">无法读取协议文本：${esc(message)}</div>`;
      return null;
    }
  }

  window.LegalDoc = { load, render, mount };
})();
