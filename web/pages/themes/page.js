/*
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 */

(function () {
  "use strict";

  const SVG = {
    palette: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="13.5" cy="6.5" r=".7" fill="currentColor"/><circle cx="17.5" cy="10.5" r=".7" fill="currentColor"/><circle cx="8.5" cy="7.5" r=".7" fill="currentColor"/><circle cx="6.5" cy="12.5" r=".7" fill="currentColor"/><path d="M12 2a10 10 0 1 0 1.65 19.86c.92-.15 1.35-1.15.86-1.94a1.65 1.65 0 0 1 1.4-2.52H18a4 4 0 0 0 4-4c0-6.08-4.48-11.4-10-11.4Z"/></svg>',
    sparkle: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="m12 3 2.2 6.2L20.5 11.5l-6.3 2.3L12 20l-2.2-6.2L3.5 11.5l6.3-2.3L12 3Z"/></svg>',
    stardust: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 15.1 8.3 22 9.3 17 14.1 18.2 21 12 17.7 5.8 21 7 14.1 2 9.3 8.9 8.3 12 2"/></svg>',
    ticket: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M3 9a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v1.5a2 2 0 0 0 0 3V15a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-1.5a2 2 0 0 0 0-3V9Z"/><path d="M13 7v10"/></svg>',
    crown: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="m3 17 2-10 5 4 2-6 2 6 5-4 2 10H3Z"/><path d="M4 20h16"/></svg>',
    upload: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>',
    lock: '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>',
    starMini: '<svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor"><polygon points="12 2 15.1 8.3 22 9.3 17 14.1 18.2 21 12 17.7 5.8 21 7 14.1 2 9.3 8.9 8.3 12 2"/></svg>',
    sun: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4M2 12h2m16 0h2M4.9 19.1l1.4-1.4m11.4-11.4 1.4-1.4"/></svg>',
    moon: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8Z"/></svg>',
    monitor: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8m-4-4v4"/></svg>',
    burstStar: '<svg width="78" height="78" viewBox="0 0 24 24" fill="currentColor"><path d="m12 1.5 2.7 7.8 7.8 2.7-7.8 2.7L12 22.5l-2.7-7.8-7.8-2.7 7.8-2.7L12 1.5Z"/></svg>',
  };

  const RARITY_ORDER = { legendary: 0, epic: 1, rare: 2, "": 3 };
  const VALID_TABS = ["owned", "gacha", "exchange"];

  let state = {
    tab: "owned",
    themes: [],
    activeId: "default",
    mode: "light",
    gacha: null,
    lastDrops: [],
    busy: false,
    filterRarity: "all", // all | legendary | epic | rare | sp
    filterOwned: "all",  // all | unlocked | locked
    searchQuery: "",
  };

  function host() {
    return document.getElementById("themes-root") || document.getElementById("page-content");
  }

  function prefersReducedMotion() {
    return Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }

  function rarityBadge(rarity, label) {
    if (!rarity) return "";
    const text = label || { rare: "蓝色品质", epic: "紫色品质", legendary: "金色品质" }[rarity] || rarity;
    return `<span class="badge badge-rarity-${UI.escapeHtml(rarity)}">${SVG.starMini}${UI.escapeHtml(text)}</span>`;
  }

  function previewPaneHtml(label, modeVars, fallbackBg, fallbackSurface, fallbackPrimary, fallbackText, bgImage) {
    const vars = modeVars || {};
    const bg = vars["--bg"] || fallbackBg;
    const surface = vars["--surface"] || fallbackSurface;
    const primary = vars["--primary-gradient"] || vars["--primary"] || fallbackPrimary;
    const text = vars["--text"] || fallbackText;
    const bgStyle = bgImage
      ? `background-image: linear-gradient(rgba(0,0,0,0.18), rgba(0,0,0,0.18)), url('${UI.escapeHtml(bgImage)}');`
      : `background: ${UI.escapeHtml(bg)};`;
    return `
      <div class="theme-preview-pane" style="${bgStyle} color: ${UI.escapeHtml(text)};">
        <span class="theme-preview-tag">${UI.escapeHtml(label)}</span>
        <div class="theme-preview-bar">
          <span class="theme-preview-dot" style="background: ${UI.escapeHtml(primary)};"></span>
          <span class="theme-preview-pill" style="background: ${UI.escapeHtml(surface)};"></span>
        </div>
      </div>
    `;
  }

  function sortByRarity(list) {
    return list.slice().sort((a, b) => {
      if (Boolean(a.sp) !== Boolean(b.sp)) return a.sp ? -1 : 1;
      const ra = RARITY_ORDER[a.rarity || ""] ?? 3;
      const rb = RARITY_ORDER[b.rarity || ""] ?? 3;
      if (ra !== rb) return ra - rb;
      return String(a.name || a.id).localeCompare(String(b.name || b.id), "zh-CN");
    });
  }

  function applyFilters(list, { allowOwnedFilter = false } = {}) {
    const q = String(state.searchQuery || "").trim().toLowerCase();
    return list.filter((t) => {
      if (state.filterRarity === "sp") {
        if (!t.sp) return false;
      } else if (state.filterRarity !== "all") {
        if ((t.rarity || "") !== state.filterRarity) return false;
      }
      if (allowOwnedFilter) {
        const unlocked = t.unlocked !== false;
        if (state.filterOwned === "unlocked" && !unlocked) return false;
        if (state.filterOwned === "locked" && unlocked) return false;
      }
      if (q) {
        const hay = `${t.name || ""} ${t.description || ""} ${t.id || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }

  function renderFilterBar(sourceList, { allowOwnedFilter = false } = {}) {
    const counts = {
      all: sourceList.length,
      sp: sourceList.filter((t) => Boolean(t.sp)).length,
      legendary: sourceList.filter((t) => t.rarity === "legendary").length,
      epic: sourceList.filter((t) => t.rarity === "epic").length,
      rare: sourceList.filter((t) => t.rarity === "rare").length,
    };
    const chips = [
      { id: "all", label: `全部 (${counts.all})`, cls: "" },
      { id: "sp", label: `SP (${counts.sp})`, cls: "chip-sp" },
      { id: "legendary", label: `金色 (${counts.legendary})`, cls: "chip-legendary" },
      { id: "epic", label: `紫色 (${counts.epic})`, cls: "chip-epic" },
      { id: "rare", label: `蓝色 (${counts.rare})`, cls: "chip-rare" },
    ];
    const ownedHtml = allowOwnedFilter
      ? `
        <div class="themes-filter-chips">
          ${[
            { id: "all", label: "全部状态" },
            { id: "unlocked", label: "已拥有" },
            { id: "locked", label: "未解锁" },
          ]
            .map(
              (o) =>
                `<button type="button" class="themes-chip ${state.filterOwned === o.id ? "active" : ""}" data-filter-owned="${o.id}">${o.label}</button>`
            )
            .join("")}
        </div>`
      : "";

    return `
      <div class="themes-filter-bar">
        <div class="themes-filter-chips">
          ${chips
            .map(
              (c) =>
                `<button type="button" class="themes-chip ${c.cls} ${state.filterRarity === c.id ? "active" : ""}" data-filter-rarity="${c.id}">${c.label}</button>`
            )
            .join("")}
        </div>
        <div class="themes-filter-right">
          ${ownedHtml}
          <input type="search" class="input themes-search" id="themes-search-input" placeholder="搜索主题名…" value="${UI.escapeHtml(state.searchQuery)}" />
        </div>
      </div>
    `;
  }

  function renderSubnav() {
    const g = state.gacha || {};
    const ownedCount = state.themes.filter((t) => !t.gacha_only || t.unlocked !== false).length;
    const availDraws = Number(g.available_draws || 0);
    const stardust = Number(g.stardust || 0);

    const tabs = [
      { id: "owned", label: "我的主题", icon: SVG.palette, pill: String(ownedCount) },
      { id: "gacha", label: "主题抽卡", icon: SVG.sparkle, pill: `${availDraws} 抽` },
      { id: "exchange", label: "星尘兑换", icon: SVG.stardust, pill: `${stardust}` },
    ];

    return `
      <nav class="themes-subnav" aria-label="主题子页面">
        ${tabs
          .map(
            (t) => `
          <button type="button" class="themes-tab-btn ${state.tab === t.id ? "active" : ""}" data-tab="${t.id}">
            ${t.icon}
            <span>${t.label}</span>
            <span class="themes-tab-pill">${UI.escapeHtml(t.pill)}</span>
          </button>`
          )
          .join("")}
      </nav>
    `;
  }

  function renderThemeCard(theme, options = {}) {
    const isActive = theme.id === state.activeId;
    const isGacha = Boolean(theme.gacha_only);
    const unlocked = theme.unlocked !== false;
    const rarity = theme.rarity || "";
    const modes = theme.modes || {};
    const light = modes.light || {};
    const dark = modes.dark || {};
    const stardust = Number((state.gacha && state.gacha.stardust) || 0);
    const cost = Number(theme.exchange_cost || 0);

    const lightPreview = previewPaneHtml("浅色", light.vars, "#eef3f3", "#ffffff", "#0d9488", "#0f172a", light.background_image);
    const darkPreview = previewPaneHtml("深色", dark.vars, "#080a10", "#131826", "#8b5cf6", "#f1f5f9", dark.background_image);

    const badges = [];
    if (isActive && unlocked) badges.push('<span class="badge ok">当前使用</span>');
    if (isGacha) {
      badges.push(rarityBadge(rarity, theme.rarity_label));
      if (!unlocked) {
        badges.push(`<span class="badge btn-with-svg">${SVG.lock}未解锁</span>`);
      } else if (Number(theme.owned_count || 0) > 1) {
        badges.push(`<span class="badge">×${Number(theme.owned_count)}</span>`);
      }
      if (!theme.builtin) badges.push('<span class="badge">本地入池</span>');
    } else {
      badges.push(theme.builtin ? '<span class="badge">基础内置</span>' : '<span class="badge">本地安装</span>');
    }

    const metaParts = [];
    if (theme.author) metaParts.push(`作者：${theme.author}`);
    if (theme.version) metaParts.push(`v${theme.version}`);

    let actionsHtml = "";
    if (options.mode === "exchange") {
      const canBuy = stardust >= cost && cost > 0;
      actionsHtml = `
        <button class="btn ${canBuy ? "btn-primary" : ""} btn-sm btn-apply btn-with-svg" type="button" data-action="exchange" data-id="${UI.escapeHtml(theme.id)}" ${!canBuy || state.busy ? "disabled" : ""}>
          ${SVG.stardust}
          <span>${canBuy ? `手动兑换（${cost} 星尘）` : `需 ${cost} 星尘（差 ${Math.max(0, cost - stardust)}）`}</span>
        </button>
      `;
    } else if (options.mode === "pool-preview") {
      actionsHtml = unlocked
        ? `<button class="btn ${isActive ? "" : "btn-primary"} btn-sm btn-apply" type="button" data-action="apply" data-id="${UI.escapeHtml(theme.id)}" ${isActive ? "disabled" : ""}>${isActive ? "已启用" : "已解锁 · 应用"}</button>`
        : `<button class="btn btn-ghost btn-sm btn-apply" type="button" data-go-tab="exchange">前往星尘兑换（${cost} 星尘）</button>`;
      if (!theme.builtin) {
        actionsHtml += `<button class="btn btn-ghost btn-sm" type="button" data-action="delete" data-id="${UI.escapeHtml(theme.id)}">移除</button>`;
      }
    } else {
      actionsHtml = `
        <button class="btn ${isActive ? "" : "btn-primary"} btn-sm btn-apply" type="button" data-action="apply" data-id="${UI.escapeHtml(theme.id)}" ${isActive ? "disabled" : ""}>
          ${isActive ? "已启用" : "应用主题"}
        </button>
        ${theme.builtin ? "" : `<button class="btn btn-ghost btn-sm" type="button" data-action="delete" data-id="${UI.escapeHtml(theme.id)}">卸载</button>`}
      `;
    }

    const rarityCls = rarity ? `rarity-${UI.escapeHtml(rarity)}` : "";
    const spCorner = theme.sp ? '<span class="theme-sp-corner">SP</span>' : "";
    return `
      <article class="theme-card ${rarityCls} ${unlocked ? "" : "locked"} ${isActive && unlocked ? "active" : ""}" data-theme-id="${UI.escapeHtml(theme.id)}">
        ${spCorner}
        <div class="theme-preview-split">
          ${lightPreview}
          ${darkPreview}
        </div>
        <div class="theme-card-head">
          <h3 class="theme-card-title">${UI.escapeHtml(theme.name || theme.id)}</h3>
          <div style="display:flex;flex-wrap:wrap;gap:4px;justify-content:flex-end;">${badges.join("")}</div>
        </div>
        <p class="theme-card-desc">${UI.escapeHtml(theme.description || "双模式主题包")}</p>
        <div class="theme-card-meta">${UI.escapeHtml(metaParts.join(" · ") || theme.id)}</div>
        <div class="theme-card-actions">${actionsHtml}</div>
      </article>
    `;
  }

  function renderOwnedTab() {
    const modeOptions = [
      { id: "light", label: "浅色", icon: SVG.sun },
      { id: "dark", label: "深色", icon: SVG.moon },
      { id: "system", label: "跟随系统", icon: SVG.monitor },
    ];
    const modeBtns = modeOptions
      .map(
        (m) =>
          `<button type="button" class="themes-mode-btn ${state.mode === m.id ? "active" : ""}" data-mode="${m.id}">${m.icon}<span>${m.label}</span></button>`
      )
      .join("");

    const unlockedGachaAll = sortByRarity(state.themes.filter((t) => t.gacha_only && t.unlocked !== false));
    const unlockedGacha = applyFilters(unlockedGachaAll);
    const regularAll = state.themes.filter((t) => !t.gacha_only);
    const regular = state.searchQuery.trim()
      ? regularAll.filter((t) =>
          `${t.name || ""} ${t.description || ""} ${t.id || ""}`
            .toLowerCase()
            .includes(state.searchQuery.trim().toLowerCase())
        )
      : regularAll;

    return `
      <section class="card">
        <div class="themes-toolbar">
          <div>
            <h2 class="card-title">外观模式与本地主题导入</h2>
            <p class="card-subtitle">支持导入 <code>.json</code> / <code>.css</code> / <code>.zip</code> 主题包（单包上限 1 MB），导入时可选择「直接使用」或「加入抽卡池」。</p>
          </div>
          <div style="display:flex;flex-wrap:wrap;align-items:center;gap:10px;">
            <div class="themes-mode-group" role="group" aria-label="明暗模式">${modeBtns}</div>
            <button id="themes-install-btn" class="btn btn-primary btn-sm btn-with-svg" type="button" ${state.busy ? "disabled" : ""}>
              ${SVG.upload}<span>安装本地主题…</span>
            </button>
          </div>
        </div>
      </section>

      ${unlockedGachaAll.length ? renderFilterBar(unlockedGachaAll, { allowOwnedFilter: false }) : ""}

      ${
        unlockedGachaAll.length
          ? `
        <div class="themes-section-head">
          <h2 class="themes-section-title">已解锁的限定主题（${unlockedGacha.length} / ${unlockedGachaAll.length}）</h2>
          <p class="themes-section-sub">支持按 SP / 金色 / 紫色 / 蓝色筛选，点击即可切换</p>
        </div>
        ${
          unlockedGacha.length
            ? `<section class="themes-grid">${unlockedGacha.map((t) => renderThemeCard(t)).join("")}</section>`
            : `<section class="card" style="margin-top:10px;">${UI.empty("当前筛选条件下没有匹配的已解锁限定主题", "∅")}</section>`
        }`
          : `
        <div class="themes-section-head">
          <h2 class="themes-section-title">已解锁的限定主题（0）</h2>
          <p class="themes-section-sub">还没有抽到限定主题，去「主题抽卡」试试手气吧</p>
        </div>`
      }

      <div class="themes-section-head">
        <h2 class="themes-section-title">基础内置与本地主题（${regular.length}）</h2>
        <p class="themes-section-sub">每套均适配浅色与深色模式，自动同步到模块控制台</p>
      </div>
      <section class="themes-grid">
        ${regular.map((t) => renderThemeCard(t)).join("")}
      </section>
    `;
  }

  function renderGachaTab() {
    const g = state.gacha || {};
    const avail = Number(g.available_draws || 0);
    const totalTokens = Number(g.total_tokens || 0);
    const perDraw = Number(g.tokens_per_draw || 1000);
    const inCur = Number(g.tokens_in_current || 0);
    const toNext = Number(g.tokens_to_next_draw || perDraw);
    const tokenPct = Math.min(100, Math.round((inCur / perDraw) * 100));
    const pity = Number(g.pity_gold || 0);
    const pityMax = Number(g.pity_gold_max || 90);
    const pityPct = Math.min(100, Math.round((pity / pityMax) * 100));
    const stardust = Number(g.stardust || 0);
    const unlockedCount = Array.isArray(g.unlocked) ? g.unlocked.length : 0;
    const poolSize = Number(g.pool_size || 0);

    let resultsHtml = "";
    if (state.lastDrops.length) {
      const dropsHtml = state.lastDrops
        .map(
          (drop, idx) => `
          <div class="gacha-drop rarity-${UI.escapeHtml(drop.rarity)}" style="animation-delay:${idx * 45}ms">
            ${drop.sp ? '<span class="theme-sp-corner">SP</span>' : ""}
            <div style="display:flex;align-items:center;justify-content:space-between;gap:4px;">
              ${rarityBadge(drop.rarity, drop.rarity_label)}
              ${drop.is_new ? '<span class="badge ok">NEW</span>' : `<span class="badge">+${Number(drop.stardust_gained || 0)} 星尘</span>`}
            </div>
            <div class="gacha-drop-title">${UI.escapeHtml(drop.name)}</div>
            <div class="gacha-drop-meta">${drop.is_new ? "已归入「我的主题」" : "重复获取，已转为星尘"}</div>
            <button class="btn btn-ghost btn-sm" type="button" data-action="apply" data-id="${UI.escapeHtml(drop.id)}" style="margin-top:auto;">立即应用</button>
          </div>`
        )
        .join("");

      resultsHtml = `
        <div class="gacha-results">
          <div class="gacha-results-head">
            <strong style="font-size:13.5px;">本次祈愿结果（${state.lastDrops.length} 抽）</strong>
            <button class="btn btn-ghost btn-sm" type="button" id="gacha-clear-results">收起</button>
          </div>
          <div class="gacha-results-grid">${dropsHtml}</div>
        </div>
      `;
    }

    const poolThemesAll = sortByRarity(state.themes.filter((t) => t.gacha_only));
    const poolThemes = applyFilters(poolThemesAll, { allowOwnedFilter: true });

    return `
      <section class="card gacha-card">
        <div class="gacha-head">
          <div>
            <h2 class="card-title">主题祈愿池</h2>
            <p class="card-subtitle">脚本每调用 <strong>${perDraw} Token</strong> 自动获 1 次抽卡机会，抽取蓝 / 紫 / 金三档双模式限定主题。</p>
          </div>
          <div class="gacha-actions">
            <button id="gacha-draw-1" class="btn btn-primary btn-sm btn-with-svg" type="button" ${state.busy || avail < 1 ? "disabled" : ""}>
              ${SVG.sparkle}<span>祈愿一次</span>
            </button>
            <button id="gacha-draw-10" class="btn btn-gacha-ten btn-sm btn-with-svg" type="button" ${state.busy || avail < 10 ? "disabled" : ""}>
              ${SVG.crown}<span>祈愿十次</span>
            </button>
          </div>
        </div>

        <div class="gacha-stats">
          <div class="gacha-stat">
            <div class="gacha-stat-label">${SVG.ticket}<span>可用抽卡次数</span></div>
            <div class="gacha-stat-val">${avail}</div>
            <div class="gacha-stat-sub">累计 ${totalTokens} Token（再耗 ${toNext} 得 1 抽）</div>
            <div class="gacha-progress"><span style="width:${tokenPct}%"></span></div>
          </div>
          <div class="gacha-stat">
            <div class="gacha-stat-label">${SVG.crown}<span>金色品质大保底</span></div>
            <div class="gacha-stat-val">${pity} / ${pityMax}</div>
            <div class="gacha-stat-sub">第 ${pityMax} 抽必出金色传说主题</div>
            <div class="gacha-progress"><span style="width:${pityPct}%"></span></div>
          </div>
          <div class="gacha-stat">
            <div class="gacha-stat-label">${SVG.stardust}<span>星尘余额</span></div>
            <div class="gacha-stat-val">${stardust}</div>
            <div class="gacha-stat-sub">重复转化：蓝 +1 / 紫 +5 / 金 +20</div>
          </div>
          <div class="gacha-stat">
            <div class="gacha-stat-label">${SVG.palette}<span>卡池收集进度</span></div>
            <div class="gacha-stat-val">${unlockedCount} / ${poolSize}</div>
            <div class="gacha-stat-sub">已抽到的主题会自动出现在「我的主题」</div>
          </div>
        </div>

        <p class="gacha-rules">
          基础概率：金色品质 0.6% · 紫色品质 9.4% · 蓝色品质 90%｜十连保底至少 1 紫｜90 抽大保底必出金。
        </p>
        ${resultsHtml}
      </section>

      <div class="themes-section-head">
        <h2 class="themes-section-title">当前卡池内容预览（${poolThemes.length} / ${poolThemesAll.length}）</h2>
        <p class="themes-section-sub">可按 SP / 品质等级 / 已拥有状态筛选</p>
      </div>
      ${renderFilterBar(poolThemesAll, { allowOwnedFilter: true })}
      ${
        poolThemes.length
          ? `<section class="themes-grid">${poolThemes.map((t) => renderThemeCard(t, { mode: "pool-preview" })).join("")}</section>`
          : `<section class="card" style="margin-top:10px;">${UI.empty("当前筛选条件下没有匹配的卡池主题", "∅")}</section>`
      }
    `;
  }

  function renderExchangeTab() {
    const g = state.gacha || {};
    const stardust = Number(g.stardust || 0);
    const lockedAll = sortByRarity(state.themes.filter((t) => t.gacha_only && t.unlocked === false));
    const locked = applyFilters(lockedAll);

    return `
      <section class="card exchange-banner">
        <div>
          <h2 class="card-title">星尘手动兑换商店</h2>
          <p class="card-subtitle">重复抽中已拥有主题会自动累积星尘（蓝 +1 / 紫 +5 / 金 +20），在此手动挑选心仪的未解锁主题直接兑换。</p>
        </div>
        <div class="exchange-dust-pill">
          ${SVG.stardust}
          <span>当前星尘：${stardust}</span>
        </div>
      </section>

      ${
        lockedAll.length
          ? `
        <div class="themes-section-head">
          <h2 class="themes-section-title">可兑换的未解锁主题（${locked.length} / ${lockedAll.length}）</h2>
          <p class="themes-section-sub">蓝色 10 星尘 · 紫色 40 星尘 · 金色 120 星尘</p>
        </div>
        ${renderFilterBar(lockedAll, { allowOwnedFilter: false })}
        ${
          locked.length
            ? `<section class="themes-grid">${locked.map((t) => renderThemeCard(t, { mode: "exchange" })).join("")}</section>`
            : `<section class="card" style="margin-top:10px;">${UI.empty("当前筛选条件下没有可兑换的主题", "∅")}</section>`
        }`
          : `
        <section class="card" style="margin-top:14px;">
          ${UI.empty("全部限定主题均已解锁收集完成！你也可以在「我的主题」中导入本地主题并加入卡池。", "★")}
        </section>`
      }
    `;
  }

  function render() {
    const root = host();
    if (!root) return;

    let bodyHtml = "";
    if (state.tab === "gacha") {
      bodyHtml = renderGachaTab();
    } else if (state.tab === "exchange") {
      bodyHtml = renderExchangeTab();
    } else {
      bodyHtml = renderOwnedTab();
    }

    root.innerHTML = `
      <div class="page-header">
        <div>
          <h1 class="page-title">主题</h1>
          <p class="page-subtitle">管理已拥有的双模式主题、消耗脚本 Token 值祈愿抽卡，或用星尘手动兑换限定主题。</p>
        </div>
      </div>
      ${renderSubnav()}
      <div class="themes-tab-panel">${bodyHtml}</div>
    `;

    root.querySelectorAll("[data-tab]").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });
    root.querySelectorAll("[data-go-tab]").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.goTab));
    });
    root.querySelectorAll("[data-mode]").forEach((btn) => {
      btn.addEventListener("click", () => void switchMode(btn.dataset.mode));
    });
    document.getElementById("themes-install-btn")?.addEventListener("click", () => void handleInstall());
    document.getElementById("gacha-draw-1")?.addEventListener("click", () => void handleDraw(1));
    document.getElementById("gacha-draw-10")?.addEventListener("click", () => void handleDraw(10));
    document.getElementById("gacha-clear-results")?.addEventListener("click", () => {
      state.lastDrops = [];
      render();
    });
    root.querySelectorAll("[data-filter-rarity]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.filterRarity = btn.dataset.filterRarity || "all";
        render();
      });
    });
    root.querySelectorAll("[data-filter-owned]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.filterOwned = btn.dataset.filterOwned || "all";
        render();
      });
    });
    const searchInput = document.getElementById("themes-search-input");
    if (searchInput) {
      searchInput.addEventListener("input", () => {
        const pos = searchInput.selectionStart;
        state.searchQuery = searchInput.value;
        render();
        const nextInput = document.getElementById("themes-search-input");
        if (nextInput) {
          nextInput.focus();
          if (typeof pos === "number") nextInput.setSelectionRange(pos, pos);
        }
      });
    }
    root.querySelectorAll('[data-action="apply"]').forEach((btn) => {
      btn.addEventListener("click", () => void applyPack(btn.dataset.id));
    });
    root.querySelectorAll('[data-action="exchange"]').forEach((btn) => {
      btn.addEventListener("click", () => void handleExchange(btn.dataset.id));
    });
    root.querySelectorAll('[data-action="delete"]').forEach((btn) => {
      btn.addEventListener("click", () => void removePack(btn.dataset.id));
    });
  }

  function switchTab(tab) {
    const next = VALID_TABS.includes(tab) ? tab : "owned";
    if (state.tab === next) return;
    state.tab = next;
    const targetHash = next === "owned" ? "#/themes" : `#/themes/${next}`;
    if (location.hash !== targetHash) {
      history.replaceState(null, "", targetHash);
    }
    render();
  }

  function playWishAnimation(drops) {
    if (prefersReducedMotion()) return Promise.resolve();
    const highest = drops.some((d) => d.rarity === "legendary")
      ? "legendary"
      : drops.some((d) => d.rarity === "epic")
        ? "epic"
        : "rare";
    const caption = {
      legendary: "金光破晓 · 传说主题降临！",
      epic: "紫芒星陨 · 紫色品质降临！",
      rare: "星光汇聚 · 正在揭晓主题…",
    }[highest];

    const particleOffsets = [
      ["-135px", "-95px"], ["135px", "-90px"], ["-155px", "20px"], ["155px", "25px"],
      ["-95px", "125px"], ["100px", "120px"], ["0px", "-150px"], ["10px", "145px"],
    ];
    const particlesHtml = particleOffsets
      .map(([px, py]) => `<span class="gacha-particle" style="--px:${px};--py:${py};"></span>`)
      .join("");

    return new Promise((resolve) => {
      const overlay = document.createElement("div");
      overlay.className = `gacha-anim-overlay tier-${highest}`;
      overlay.innerHTML = `
        <div class="gacha-sky-stars"></div>
        <div class="gacha-meteor"></div>
        <div class="gacha-meteor sub-1"></div>
        <div class="gacha-meteor sub-2"></div>
        <div class="gacha-beam"></div>
        ${highest === "legendary" ? '<div class="gacha-gold-flash"></div>' : ""}
        <div class="gacha-burst-ring"></div>
        ${highest === "legendary" ? '<div class="gacha-burst-ring ring-2"></div>' : ""}
        <div class="gacha-particles">${particlesHtml}</div>
        <div class="gacha-burst-star">${SVG.burstStar}</div>
        <div class="gacha-anim-caption">${caption}</div>
        <button type="button" class="btn btn-ghost btn-sm gacha-skip-btn" id="gacha-skip-anim">跳过动画</button>
      `;
      document.body.appendChild(overlay);

      let done = false;
      const finish = () => {
        if (done) return;
        done = true;
        window.clearTimeout(timer);
        overlay.remove();
        resolve();
      };
      const timer = window.setTimeout(finish, highest === "legendary" ? 1850 : 1550);
      overlay.querySelector("#gacha-skip-anim")?.addEventListener("click", finish);
      overlay.addEventListener("click", (e) => {
        if (e.target === overlay) finish();
      });
    });
  }

  function promptInstallDestination(filePath) {
    const fileName = String(filePath || "").split(/[\\/]/).pop() || filePath;
    return new Promise((resolve) => {
      const overlay = document.createElement("div");
      overlay.className = "theme-install-overlay";
      overlay.innerHTML = `
        <div class="theme-install-dialog" role="dialog" aria-modal="true">
          <h3 class="card-title" style="margin:0 0 4px;">安装本地主题</h3>
          <p class="card-subtitle" style="margin:0;">已选择文件：<code>${UI.escapeHtml(fileName)}</code></p>
          <div class="theme-install-options">
            <label class="theme-install-opt">
              <input type="radio" name="install-dest" value="direct" checked />
              <div>
                <strong>直接使用</strong>
                <div class="form-help" style="margin:2px 0 0;">立即放入「我的主题」并启用，无需抽卡解锁。</div>
              </div>
            </label>
            <label class="theme-install-opt">
              <input type="radio" name="install-dest" value="gacha" />
              <div style="flex:1;">
                <strong>加入抽卡池</strong>
                <div class="form-help" style="margin:2px 0 0;">作为限定主题加入「主题抽卡」与「星尘兑换」，抽中或兑换后解锁。</div>
                <div class="theme-install-rarity" id="install-rarity-box" style="display:none;">
                  <label><input type="radio" name="install-rarity" value="rare" checked /> 蓝色品质</label>
                  <label><input type="radio" name="install-rarity" value="epic" /> 紫色品质</label>
                  <label><input type="radio" name="install-rarity" value="legendary" /> 金色品质</label>
                </div>
              </div>
            </label>
          </div>
          <div class="theme-install-actions">
            <button type="button" class="btn btn-sm" id="install-cancel">取消</button>
            <button type="button" class="btn btn-primary btn-sm" id="install-confirm">确认安装</button>
          </div>
        </div>
      `;
      document.body.appendChild(overlay);

      const rarityBox = overlay.querySelector("#install-rarity-box");
      overlay.querySelectorAll('input[name="install-dest"]').forEach((radio) => {
        radio.addEventListener("change", () => {
          const isGacha = overlay.querySelector('input[name="install-dest"]:checked')?.value === "gacha";
          if (rarityBox) rarityBox.style.display = isGacha ? "flex" : "none";
        });
      });

      const close = (result) => {
        overlay.remove();
        resolve(result);
      };
      overlay.querySelector("#install-cancel")?.addEventListener("click", () => close(null));
      overlay.addEventListener("click", (e) => {
        if (e.target === overlay) close(null);
      });
      overlay.querySelector("#install-confirm")?.addEventListener("click", () => {
        const dest = overlay.querySelector('input[name="install-dest"]:checked')?.value || "direct";
        const rarity = overlay.querySelector('input[name="install-rarity"]:checked')?.value || "rare";
        close({ gachaOnly: dest === "gacha", rarity });
      });
    });
  }

  async function loadThemes() {
    const res = await API.must("list_themes");
    state.themes = Array.isArray(res.themes) ? res.themes : [];
    state.activeId = res.active_id || "default";
    state.mode = res.mode || "light";
    state.gacha = res.gacha || null;
    render();
  }

  async function switchMode(mode) {
    if (!mode || state.busy) return;
    state.mode = mode;
    if (window.App && typeof window.App.applyTheme === "function") {
      window.App.applyTheme(mode);
    }
    render();
    try {
      await API.must("save_settings", "ui", { theme: mode });
    } catch (error) {
      UI.toast(error.message || "保存明暗模式失败", "error");
    }
  }

  async function handleDraw(count) {
    if (state.busy) return;
    state.busy = true;
    render();
    try {
      const res = await API.must("draw_theme_gacha", count);
      const drops = Array.isArray(res.results) ? res.results : [];
      await playWishAnimation(drops);
      state.lastDrops = drops;
      state.gacha = res.gacha || state.gacha;
      const goldCount = drops.filter((d) => d.rarity === "legendary").length;
      const epicCount = drops.filter((d) => d.rarity === "epic").length;
      if (goldCount > 0) {
        UI.toast(`出金啦！抽中 ${goldCount} 套金色传说主题！`, "success");
      } else if (epicCount > 0) {
        UI.toast(`抽中 ${epicCount} 套紫色品质主题！`, "success");
      } else {
        UI.toast(`祈愿完成（${drops.length} 抽）`, "success");
      }
      await loadThemes();
    } catch (error) {
      UI.toast(error.message || "抽卡失败", "error");
    } finally {
      state.busy = false;
      render();
    }
  }

  async function handleExchange(themeId) {
    if (!themeId || state.busy) return;
    const target = state.themes.find((t) => t.id === themeId);
    const cost = Number((target && target.exchange_cost) || 0);
    const confirmed = await UI.modal({
      title: "确认星尘兑换",
      message: `确定消耗 ${cost} 星尘兑换主题「${(target && target.name) || themeId}」吗？兑换后将自动归入「我的主题」。`,
      confirmText: "确认兑换",
      cancelText: "取消",
    });
    if (!confirmed) return;

    state.busy = true;
    render();
    try {
      const res = await API.must("exchange_theme_gacha", themeId);
      const name = (res.theme && res.theme.name) || themeId;
      UI.toast(`已用星尘兑换主题「${name}」，可在「我的主题」中启用`, "success");
      await loadThemes();
    } catch (error) {
      UI.toast(error.message || "星尘兑换失败", "error");
    } finally {
      state.busy = false;
      render();
    }
  }

  async function applyPack(themeId) {
    if (!themeId || state.busy) return;
    state.busy = true;
    try {
      const res = await API.must("set_theme_pack", themeId);
      state.activeId = res.active_id || themeId;
      if (window.App && typeof window.App.applyTheme === "function") {
        window.App.applyTheme(state.mode, res.theme);
      }
      UI.toast(`已应用主题「${(res.theme && res.theme.name) || themeId}」`, "success");
      render();
    } catch (error) {
      UI.toast(error.message || "应用主题失败", "error");
    } finally {
      state.busy = false;
    }
  }

  async function handleInstall() {
    if (state.busy) return;
    state.busy = true;
    render();
    try {
      const picked = await API.must("pick_theme_file");
      if (picked.cancelled || !picked.path) return;
      const choice = await promptInstallDestination(picked.path);
      if (!choice) return;
      const installed = await API.must("install_theme", picked.path, choice.gachaOnly, choice.rarity);
      const theme = installed.theme;
      await loadThemes();
      if (choice.gachaOnly) {
        UI.toast(`主题「${(theme && theme.name) || ""}」已加入抽卡池`, "success");
        switchTab("gacha");
      } else if (theme && theme.id) {
        await applyPack(theme.id);
      } else {
        UI.toast("主题安装成功", "success");
      }
    } catch (error) {
      UI.toast(error.message || "安装主题失败", "error");
    } finally {
      state.busy = false;
      render();
    }
  }

  async function removePack(themeId) {
    if (!themeId || state.busy) return;
    const confirmed = await UI.modal({
      title: "卸载主题",
      message: `确定要卸载本地主题「${themeId}」吗？如果正在使用，将自动恢复为默认主题。`,
      confirmText: "卸载",
      cancelText: "取消",
    });
    if (!confirmed) return;
    state.busy = true;
    try {
      const res = await API.must("delete_theme", themeId);
      state.activeId = res.active_id || "default";
      if (window.App && typeof window.App.applyTheme === "function" && res.active_theme) {
        window.App.applyTheme(state.mode, res.active_theme);
      }
      await loadThemes();
      UI.toast("主题已卸载", "success");
    } catch (error) {
      UI.toast(error.message || "卸载主题失败", "error");
    } finally {
      state.busy = false;
      render();
    }
  }

  window.definePage("themes", {
    async init(params) {
      const requestedTab = params && params.tab;
      state.tab = VALID_TABS.includes(requestedTab) ? requestedTab : "owned";
      state.lastDrops = [];
      await loadThemes();
      return {
        destroy() {
          state.busy = false;
        },
      };
    },
  });
})();
