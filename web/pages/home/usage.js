/**
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 */

/* Home page token usage card renderer. */
(function () {
  "use strict";

  function render(container, usage) {
    if (!container) return;
    const u = usage || {};
    const limit = Number(u.monthly_limit || 0);
    const used = Number(u.month_cost || 0);
    const remaining = Number(u.remaining || 0);
    const progress = limit > 0 ? Math.min(100, Math.max(0, (used / limit) * 100)) : 0;
    const prices = [
      ["命中", u.cache_hit_price_per_million || 0],
      ["未命中", u.cache_miss_price_per_million || 0],
      ["输出", u.output_price_per_million || 0],
    ];
    container.innerHTML = `
      <div class="home-usage-grid">
        <div class="home-usage-main">
          <span class="home-usage-label">本月 Token</span>
          <strong>${Number(u.month_tokens || 0).toLocaleString()}</strong>
          <span class="form-help">${Number(u.month_calls || 0)} 次调用</span>
        </div>
        <div class="home-usage-main">
          <span class="home-usage-label">本月消费</span>
          <strong>¥${used.toFixed(3)}</strong>
          <span class="form-help">累计 ¥${Number(u.total_cost || 0).toFixed(3)}</span>
        </div>
        <div class="home-usage-main">
          <span class="home-usage-label">月度限额</span>
          <strong>${limit > 0 ? `¥${limit.toFixed(2)}` : "未设置"}</strong>
          <span class="form-help">${limit > 0 ? `剩余 ¥${remaining.toFixed(2)}` : "达到限额后阻止新调用"}</span>
        </div>
        <div class="home-usage-prices">
          ${prices.map(([label, value]) =>
            `<span>${label} <b>¥${Number(value).toFixed(4)}</b>/百万</span>`
          ).join("")}
        </div>
      </div>
      <div class="home-usage-progress" title="${limit > 0 ? `${progress.toFixed(1)}%` : "未设置限额"}">
        <span style="width:${progress}%"></span>
      </div>`;
  }

  window.HomeUsage = { render };
})();
