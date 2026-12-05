/**
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 */

(function () {
  "use strict";

  function statusClass(state) {
    if (state && state.running) return "success";
    if (state && state.state === "waiting") return "warning";
    if (state && state.state === "error") return "danger";
    return "";
  }

  function statusText(state) {
    if (state && state.running) return "运行中";
    if (state && state.state === "waiting") return "等待人工确认";
    if (state && state.state === "error") return "错误";
    return "未运行";
  }

  window.FreeOCS.registerPanel("welearn_console", {
    mount(el, ctx) {
      this.el = el;
      this.ctx = ctx;
      this.state = ctx.getState() || {};
      el.innerHTML = `
        <div class="wl-panel">
          <div class="flex items-center justify-between flex-wrap gap-8">
            <div class="flex items-center gap-8">
              <span class="badge" data-role="status">未运行</span>
              <span class="text-sm muted" data-role="connection">未连接 WE Learn 页面</span>
            </div>
            <div class="flex gap-8">
              <button class="btn btn-primary btn-sm" data-role="start">开始</button>
              <button class="btn btn-sm" data-role="stop">停止</button>
            </div>
          </div>

          <div class="wl-message mt-8" data-role="message">等待 WE Learn 页面</div>
          <label class="wl-auto mt-8">
            <input type="checkbox" data-role="auto-submit" />
            <span>自动提交（答完直接提交，不再确认）</span>
          </label>
          <label class="wl-auto mt-8">
            <input type="checkbox" data-role="fill-direct" />
            <span>填空答案不完整时直接填写（默认跳过）</span>
          </label>
          <div class="stats-row mt-8" data-role="stats"></div>
          <dl class="kv mt-8">
            <dt>页面</dt><dd data-role="page">—</dd>
            <dt>模式</dt><dd data-role="mode">—</dd>
            <dt>题型</dt><dd data-role="type">—</dd>
            <dt>题干</dt><dd data-role="question">—</dd>
            <dt>最后操作</dt><dd data-role="clicked">—</dd>
          </dl>
          <div class="wl-safety mt-8" data-role="safety"></div>
          <details class="mt-8">
            <summary>使用说明</summary>
            <ol class="wl-help">
              <li>先在“支持网站”里打开 WE Learn 并登录。</li>
              <li>进入练习或测试页，点本面板的开始，页面右下角也会出现悬浮窗。</li>
              <li>模块只回填答案，不会点击提交；请自己核对后提交。</li>
              <li>没有答案数据的课程会按设置交给模型作答，听力题不保证正确。</li>
            </ol>
          </details>
        </div>`;

      this.$ = (role) => el.querySelector(`[data-role="${role}"]`);
      this.$("start").addEventListener("click", () => this.invoke("start"));
      this.$("stop").addEventListener("click", () => this.invoke("stop"));
      this.$("auto-submit").addEventListener("change", async (event) => {
        const value = Boolean(event.currentTarget.checked);
        try {
          await this.ctx.invoke("set-auto-submit", { value });
          this.ctx.toast(value ? "已开启自动提交" : "已关闭自动提交", "success");
        } catch (error) {
          event.currentTarget.checked = !value;
          this.ctx.toast(error.message || "无法保存自动提交设置", "error");
        }
      });
      this.$("fill-direct").addEventListener("change", async (event) => {
        const value = Boolean(event.currentTarget.checked);
        try {
          await this.ctx.invoke("set-fill-direct", { value });
          this.ctx.toast(
            value ? "填空答案不完整时也会直接填写" : "填空答案不完整时跳过",
            "success"
          );
        } catch (error) {
          event.currentTarget.checked = !value;
          this.ctx.toast(error.message || "无法保存填空设置", "error");
        }
      });
      ctx.onState((state) => this.update(state));
      this.update(this.state);
    },

    async invoke(action) {
      try {
        const result = await this.ctx.invoke(action, {});
        this.ctx.toast(
          (result && result.message) || "操作完成",
          result && result.ok === false ? "error" : "success"
        );
      } catch (error) {
        this.ctx.toast(error.message || "操作失败", "error");
      }
    },

    update(state) {
      if (!this.el) return;
      this.state = state || {};
      const extra = this.state.extra || {};
      const badge = this.$("status");
      badge.className = `badge ${statusClass(this.state)}`;
      badge.textContent = statusText(this.state);
      this.$("message").textContent = this.state.message || "等待 WE Learn 页面";
      this.$("connection").textContent = extra.connected
        ? `已连接：${extra.page_title || extra.page_mode || "WE Learn 网页"}`
        : "未连接 WE Learn 页面";
      this.$("page").textContent = extra.page_url || "—";
      this.$("mode").textContent = extra.page_mode || "—";
      this.$("type").textContent = extra.question_type || "—";
      this.$("question").textContent = extra.question || "—";
      this.$("clicked").textContent = extra.last_click
        ? extra.last_click.label || "—"
        : extra.last_answer
          ? `答案：${extra.last_answer}`
          : "—";
      const stats = this.state.stats || {};
      this.$("stats").innerHTML =
        Object.entries(stats)
          .map(([key, value]) => `<span>${this.ctx.escape(key)} <b>${this.ctx.escape(value)}</b></span>`)
          .join("") || '<span class="muted">暂无统计</span>';
      this.$("auto-submit").checked = Boolean(extra.auto_submit);
      this.$("fill-direct").checked = Boolean(extra.fill_direct);
      this.$("safety").textContent = extra.auto_submit
        ? "自动提交已开启：答完后会直接点击提交，请确认风险。"
        : "自动提交已关闭：只回填答案，停在提交页等待人工核对。";
      this.$("start").disabled = Boolean(this.state.running);
      this.$("stop").disabled = !this.state.running;
    },

    unmount() {
      this.el = null;
      this.ctx = null;
    },
  });
})();
