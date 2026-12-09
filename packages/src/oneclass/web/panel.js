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
    if (state && state.state === "waiting") return "等待确认";
    if (state && state.state === "error") return "错误";
    return "未运行";
  }

  window.FreeOCS.registerPanel("oneclass_console", {
    mount(el, ctx) {
      this.el = el;
      this.ctx = ctx;
      this.state = ctx.getState() || {};
      el.innerHTML = `
        <div class="oc-panel">
          <div class="flex items-center justify-between flex-wrap gap-8">
            <div class="flex items-center gap-8">
              <span class="badge" data-role="status">未运行</span>
              <span class="text-sm muted" data-role="connection">未连接 OneClass 页面</span>
            </div>
            <div class="flex gap-8">
              <button class="btn btn-primary btn-sm" data-role="start">开始</button>
              <button class="btn btn-sm" data-role="stop">停止</button>
              <button class="btn btn-sm" data-role="next">下一个</button>
            </div>
          </div>

          <div class="oc-message mt-8" data-role="message">等待 OneClass 页面</div>

          <label class="oc-toggle mt-8">
            <input type="checkbox" data-role="auto-submit" />
            <span>自动提交（默认关闭：只填答案，停在“完成”前）</span>
          </label>
          <label class="oc-toggle mt-8">
            <input type="checkbox" data-role="auto-advance" />
            <span>提交后自动进入下一题</span>
          </label>

          <div class="stats-row mt-8" data-role="stats"></div>

          <dl class="kv mt-8">
            <dt>页面</dt><dd data-role="page">—</dd>
            <dt>模式</dt><dd data-role="mode">—</dd>
            <dt>练习</dt><dd data-role="exercise">—</dd>
            <dt>题型</dt><dd data-role="type">—</dd>
            <dt>答案</dt><dd data-role="answer">—</dd>
            <dt>范围</dt><dd data-role="policy">—</dd>
          </dl>

          <div class="oc-safety mt-8" data-role="safety"></div>

          <details class="mt-8">
            <summary>使用说明</summary>
            <ol class="oc-help">
              <li>先在“支持网站”打开 OneClass 并登录，进入“精讲”计划页。</li>
              <li>点本面板的“开始”，页面右下角会同步出现悬浮控制器。</li>
              <li>模块按周读取计划，自动进入未完成的练习并填入答案。</li>
              <li>听力优先使用页面自带的听力原文；没有原文时才下载音频转写。</li>
              <li>默认停在“完成”按钮前，请核对答案后自己点击提交；提交后自动进入下一题。</li>
            </ol>
          </details>
        </div>`;

      this.$ = (role) => el.querySelector(`[data-role="${role}"]`);
      this.$("start").addEventListener("click", () => this.invoke("start"));
      this.$("stop").addEventListener("click", () => this.invoke("stop"));
      this.$("next").addEventListener("click", () => this.invoke("next"));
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
      this.$("auto-advance").addEventListener("change", async (event) => {
        const value = Boolean(event.currentTarget.checked);
        try {
          await this.ctx.invoke("set-auto-advance", { value });
          this.ctx.toast(value ? "提交后自动进入下一题" : "提交后不再自动继续", "success");
        } catch (error) {
          event.currentTarget.checked = !value;
          this.ctx.toast(error.message || "无法保存自动继续设置", "error");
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
      this.$("message").textContent = this.state.message || "等待 OneClass 页面";
      this.$("connection").textContent = extra.connected
        ? `已连接：${extra.page_title || extra.page_mode || "OneClass 网页"}`
        : "未连接 OneClass 页面";
      this.$("page").textContent = extra.page_url || "—";
      this.$("mode").textContent = extra.page_mode || "—";
      this.$("exercise").textContent = extra.exercise_title || "—";
      this.$("type").textContent = extra.question_type || "—";
      this.$("answer").textContent = extra.last_answer || "—";
      const policy =
        extra.week_policy === "all"
          ? "从第 1 周开始"
          : extra.week_policy === "next_incomplete"
            ? "当前周完成后继续"
            : "只做当前周";
      this.$("policy").textContent = `${policy} · 每次最多 ${extra.max_exercises || 12} 题`;
      const stats = this.state.stats || {};
      const labels = {
        exercises: "完成练习",
        filled: "填写",
        submitted: "提交",
        errors: "错误",
      };
      this.$("stats").innerHTML =
        Object.entries(stats)
          .map(
            ([key, value]) =>
              `<span>${this.ctx.escape(labels[key] || key)} <b>${this.ctx.escape(value)}</b></span>`
          )
          .join("") || '<span class="muted">暂无统计</span>';
      this.$("auto-submit").checked = Boolean(extra.auto_submit);
      this.$("auto-advance").checked = Boolean(extra.auto_advance);
      this.$("safety").textContent = extra.auto_submit
        ? "自动提交已开启：答完后会直接点击“完成”并确认，请确认风险。"
        : "自动提交已关闭：只回填答案，停在“完成”按钮前等待你核对。";
      this.$("start").disabled = Boolean(this.state.running);
      this.$("stop").disabled = !this.state.running;
      this.$("next").disabled = !this.state.running;
    },

    unmount() {
      this.el = null;
      this.ctx = null;
    },
  });
})();
