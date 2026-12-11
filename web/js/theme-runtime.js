/**
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 */

/* Shared runtime for dual-mode (light/dark) theme packs and SP visual effects. */
(function () {
  "use strict";

  const STYLE_ID = "focs-theme-pack-style";
  const RESCUE_ID = "focs-sp-rescue-dock";
  const BSOD_LAYER_ID = "focs-sp-bsod-layer";
  const GLITCH_LAYER_ID = "focs-sp-glitch-layer";
  const SKETCH_LAYER_ID = "focs-sp-sketch-layer";
  const VALID_MODES = ["light", "dark", "system"];
  const state = {
    mode: "light",
    pack: null,
  };

  let mediaQuery = null;
  let mediaBound = false;
  let hasRenderedOnce = false;
  let transitionTimer = 0;

  // SP zero-gravity physics state
  let spPaused = false;
  let bsodPeek = false;
  let rafId = 0;
  let pointerBound = false;
  let pointerX = -9999;
  let pointerY = -9999;
  const bodies = new WeakMap();
  const activeNodes = new Set();

  // SP BSOD progress timer
  let bsodTimer = 0;

  function reducedMotion() {
    return Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }

  function triggerSmoothTransition() {
    if (!hasRenderedOnce || reducedMotion()) return;
    const root = document.documentElement;
    root.classList.add("theme-transitioning");
    window.clearTimeout(transitionTimer);
    transitionTimer = window.setTimeout(() => {
      root.classList.remove("theme-transitioning");
    }, 320);
  }

  function clearRunawayTransforms() {
    activeNodes.forEach((el) => {
      el.style.transform = "";
    });
    activeNodes.clear();
  }

  function stopRunawayEngine() {
    if (rafId) {
      window.cancelAnimationFrame(rafId);
      rafId = 0;
    }
    clearRunawayTransforms();
  }

  function onPointerMove(event) {
    pointerX = event.clientX;
    pointerY = event.clientY;
  }

  function ensureBody(el) {
    let b = bodies.get(el);
    if (!b) {
      const isBtn = el.classList.contains("btn");
      const speed = isBtn ? 1.55 : 0.95;
      b = {
        x: (Math.random() - 0.5) * 40,
        y: (Math.random() - 0.5) * 28,
        r: (Math.random() - 0.5) * 6,
        vx: (Math.random() < 0.5 ? -1 : 1) * (0.55 + Math.random() * speed),
        vy: (Math.random() < 0.5 ? -1 : 1) * (0.45 + Math.random() * speed),
        vr: (Math.random() - 0.5) * (isBtn ? 0.42 : 0.18),
        maxX: isBtn ? 145 : 105,
        maxY: isBtn ? 105 : 72,
        maxR: isBtn ? 22 : 10,
      };
      bodies.set(el, b);
    }
    return b;
  }

  function stepRunaway() {
    if (document.documentElement.dataset.themePack !== "sp-runaway-ui" || spPaused || reducedMotion()) {
      rafId = 0;
      return;
    }
    const selector =
      ".focs-main .card, .focs-main .theme-card, .focs-main .gacha-stat, .focs-main .btn:not(.sp-rescue-btn)";
    const nodes = document.querySelectorAll(selector);
    nodes.forEach((el) => {
      if (el.closest && el.closest(`#${RESCUE_ID}`)) return;
      activeNodes.add(el);
      const b = ensureBody(el);

      // Repel away from cursor when pointer gets close
      if (pointerX > -9000) {
        const rect = el.getBoundingClientRect();
        const cx = rect.left + rect.width / 2;
        const cy = rect.top + rect.height / 2;
        const dx = cx - pointerX;
        const dy = cy - pointerY;
        const dist = Math.hypot(dx, dy);
        const radius = el.classList.contains("btn") ? 130 : 150;
        if (dist > 1 && dist < radius) {
          const push = ((radius - dist) / radius) * (el.classList.contains("btn") ? 3.2 : 1.4);
          b.vx += (dx / dist) * push;
          b.vy += (dy / dist) * push;
        }
      }

      // Gentle speed damping so motion stays lively without teleporting
      const maxSpeed = el.classList.contains("btn") ? 6.5 : 3.2;
      const spd = Math.hypot(b.vx, b.vy);
      if (spd > maxSpeed) {
        b.vx = (b.vx / spd) * maxSpeed;
        b.vy = (b.vy / spd) * maxSpeed;
      } else if (spd > 1.8) {
        b.vx *= 0.985;
        b.vy *= 0.985;
      }

      b.x += b.vx;
      b.y += b.vy;
      b.r += b.vr;

      if (b.x > b.maxX || b.x < -b.maxX) {
        b.x = Math.max(-b.maxX, Math.min(b.maxX, b.x));
        b.vx = -b.vx;
      }
      if (b.y > b.maxY || b.y < -b.maxY) {
        b.y = Math.max(-b.maxY, Math.min(b.maxY, b.y));
        b.vy = -b.vy;
      }
      if (b.r > b.maxR || b.r < -b.maxR) {
        b.r = Math.max(-b.maxR, Math.min(b.maxR, b.r));
        b.vr = -b.vr;
      }

      el.style.transform = `translate3d(${b.x.toFixed(1)}px, ${b.y.toFixed(1)}px, 0) rotate(${b.r.toFixed(1)}deg)`;
    });

    rafId = window.requestAnimationFrame(stepRunaway);
  }

  function startRunawayEngine() {
    if (!pointerBound) {
      window.addEventListener("pointermove", onPointerMove, { passive: true });
      pointerBound = true;
    }
    if (!rafId && !spPaused && !reducedMotion()) {
      rafId = window.requestAnimationFrame(stepRunaway);
    }
  }

  function syncBsodLayer(active) {
    let layer = document.getElementById(BSOD_LAYER_ID);
    window.clearInterval(bsodTimer);
    bsodTimer = 0;
    if (!active) {
      bsodPeek = false;
      if (layer) layer.remove();
      return;
    }
    if (!layer && document.body) {
      layer = document.createElement("div");
      layer.id = BSOD_LAYER_ID;
      layer.className = "sp-bsod-layer";
      layer.innerHTML = `
        <div class="sp-bsod-inner">
          <div class="sp-bsod-face">:(</div>
          <div class="sp-bsod-text">你的电脑遇到问题，需要重新启动。我们只收集某些错误信息，然后为你重新启动。</div>
          <div class="sp-bsod-pct">已完成 <span id="sp-bsod-num">0</span>%</div>
          <div class="sp-bsod-foot">
            <svg class="sp-bsod-qr" viewBox="0 0 64 64" width="92" height="92" shape-rendering="crispEdges">
              <rect width="64" height="64" fill="#ffffff"/>
              <path fill="#0078d7" d="M6 6h18v18H6zm4 4v10h10V10zm3 3h4v4h-4zM40 6h18v18H40zm4 4v10h10V10zm3 3h4v4h-4zM6 40h18v18H6zm4 4v10h10V44zm3 3h4v4h-4zM28 8h4v4h-4zm4 6h4v6h-4zm-4 10h6v4h-6zm10 4h6v4h-6zm10 0h8v4h-8zM8 28h6v4H8zm10 0h8v6h-8zm12 6h6v6h-6zm10 2h4v8h-4zm8 4h8v4h-8zM28 44h6v4h-6zm10 4h6v8h-6zm12-2h6v10h-6zM28 52h8v4h-8z"/>
            </svg>
            <div class="sp-bsod-details">
              <div>有关此问题的详细信息和可能的解决方法，请访问 https://www.windows.com/stopcode</div>
              <div style="margin-top:10px;">如果致电支持人员，请向他们提供以下信息：</div>
              <div class="sp-bsod-code">终止代码: CRITICAL_PROCESS_WATER_LESSON</div>
              <div class="sp-bsod-code">失败的操作: freeocs_study.sys</div>
            </div>
          </div>
        </div>
      `;
      document.body.appendChild(layer);
    }
    if (layer) {
      layer.classList.toggle("is-peek", bsodPeek);
    }
    const stages = [0, 12, 27, 43, 61, 78, 89, 96, 99, 99, "99.4", "99.9", "99.99"];
    let step = 0;
    bsodTimer = window.setInterval(() => {
      const el = document.getElementById("sp-bsod-num");
      if (!el) return;
      if (step < stages.length - 1) step += 1;
      el.textContent = String(stages[step]);
    }, 750);
  }

  function syncSketchLayer(active) {
    let layer = document.getElementById(SKETCH_LAYER_ID);
    if (!active) {
      if (layer) layer.remove();
      return;
    }
    if (!layer && document.body) {
      layer = document.createElement("div");
      layer.id = SKETCH_LAYER_ID;
      layer.className = "sp-sketch-layer";
      layer.innerHTML = `
        <div class="sp-sketch-note note-1">← 按钮还没对齐!!</div>
        <div class="sp-sketch-note note-2">TODO: 这里画个圆角?</div>
        <div class="sp-sketch-note note-3">先这样吧 ✎</div>
      `;
      document.body.appendChild(layer);
    }
  }

  function syncGlitchLayer(active) {
    let layer = document.getElementById(GLITCH_LAYER_ID);
    if (!active) {
      if (layer) layer.remove();
      return;
    }
    if (!layer && document.body) {
      layer = document.createElement("div");
      layer.id = GLITCH_LAYER_ID;
      layer.className = "sp-glitch-layer";
      layer.innerHTML = '<div class="sp-glitch-bar"></div><div class="sp-glitch-bar bar-2"></div>';
      document.body.appendChild(layer);
    }
  }

  async function restoreDefaultTheme() {
    try {
      if (window.API && typeof window.API.must === "function") {
        const res = await window.API.must("set_theme_pack", "default");
        if (window.App && typeof window.App.applyTheme === "function") {
          window.App.applyTheme(state.mode, res.theme);
        } else {
          apply(state.mode, res.theme);
        }
        if (window.UI && typeof window.UI.toast === "function") {
          window.UI.toast("已恢复默认主题", "success");
        }
      } else {
        apply(state.mode, { id: "default", modes: { light: {}, dark: {} } });
      }
    } catch (err) {
      if (window.UI && typeof window.UI.toast === "function") {
        window.UI.toast((err && err.message) || "恢复失败", "error");
      }
    }
  }

  function syncSpEffects(packId) {
    const isSp = typeof packId === "string" && packId.startsWith("sp-");
    const isRunaway = packId === "sp-runaway-ui";

    if (isRunaway) {
      startRunawayEngine();
    } else {
      spPaused = false;
      delete document.documentElement.dataset.spPaused;
      stopRunawayEngine();
    }

    syncBsodLayer(packId === "sp-bsod-panic");
    syncGlitchLayer(packId === "sp-glitch-collapse");
    syncSketchLayer(packId === "sp-sketch-notebook");

    let dock = document.getElementById(RESCUE_ID);
    if (!isSp) {
      if (dock) dock.remove();
      return;
    }

    if (dock && dock.dataset.forPack !== packId) {
      dock.remove();
      dock = null;
    }

    if (!dock && document.body) {
      const isBsod = packId === "sp-bsod-panic";
      dock = document.createElement("div");
      dock.id = RESCUE_ID;
      dock.className = "sp-rescue-dock";
      dock.dataset.forPack = packId;
      dock.innerHTML = `
        ${isRunaway ? '<button type="button" class="btn btn-sm sp-rescue-btn" id="sp-toggle-pause">冻结布局</button>' : ""}
        ${isBsod ? '<button type="button" class="btn btn-sm sp-rescue-btn" id="sp-toggle-bsod">穿透操作</button>' : ""}
        <button type="button" class="btn btn-primary btn-sm sp-rescue-btn" id="sp-restore-default">恢复默认</button>
      `;
      document.body.appendChild(dock);

      dock.querySelector("#sp-toggle-pause")?.addEventListener("click", (e) => {
        spPaused = !spPaused;
        document.documentElement.dataset.spPaused = spPaused ? "true" : "false";
        if (spPaused) {
          stopRunawayEngine();
        } else {
          startRunawayEngine();
        }
        e.currentTarget.textContent = spPaused ? "恢复漂移" : "冻结布局";
      });

      dock.querySelector("#sp-toggle-bsod")?.addEventListener("click", (e) => {
        bsodPeek = !bsodPeek;
        const bsodEl = document.getElementById(BSOD_LAYER_ID);
        if (bsodEl) bsodEl.classList.toggle("is-peek", bsodPeek);
        e.currentTarget.textContent = bsodPeek ? "显示蓝屏" : "穿透操作";
      });

      dock.querySelector("#sp-restore-default")?.addEventListener("click", () => {
        void restoreDefaultTheme();
      });
    }
  }

  function effectiveMode(mode) {
    if (mode === "dark") return "dark";
    if (mode === "system") {
      return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches
        ? "dark"
        : "light";
    }
    return "light";
  }

  function varsToDecls(vars) {
    if (!vars || typeof vars !== "object") return "";
    return Object.entries(vars)
      .filter(([key, val]) => /^--[a-zA-Z0-9_-]{1,64}$/.test(key) && val != null && String(val).trim() !== "")
      .map(([key, val]) => `  ${key}: ${String(val).trim()};`)
      .join("\n");
  }

  function escapeCssUrl(url) {
    return String(url || "").replace(/["\\]/g, "\\$&");
  }

  function buildStylesheet(mode, pack) {
    if (!pack || typeof pack !== "object") return "";
    const modes = pack.modes || {};
    const light = modes.light || {};
    const dark = modes.dark || {};
    const eff = effectiveMode(mode);
    const activeBlock = eff === "dark" ? dark : light;

    const parts = [];
    const lightDecls = varsToDecls(light.vars);
    const darkDecls = varsToDecls(dark.vars);

    if (lightDecls) {
      parts.push(`:root {\n${lightDecls}\n}`);
    }
    if (darkDecls) {
      parts.push(`html[data-theme="dark"] {\n${darkDecls}\n}`);
      parts.push(`@media (prefers-color-scheme: dark) {\n  html[data-theme="system"] {\n${darkDecls}\n  }\n}`);
    }

    const bgImage = String(activeBlock.background_image || "").trim();
    if (bgImage) {
      const isVectorArt = bgImage.startsWith("data:image/svg+xml");
      const alpha = isVectorArt ? 0.14 : 0.72;
      const overlay = eff === "dark" ? `rgba(8, 10, 16, ${alpha})` : `rgba(255, 255, 255, ${alpha})`;
      parts.push(
        `body {\n` +
        `  background-image: linear-gradient(${overlay}, ${overlay}), url("${escapeCssUrl(bgImage)}");\n` +
        `  background-size: cover;\n` +
        `  background-position: center;\n` +
        `  background-attachment: fixed;\n` +
        `}`
      );
    }

    const customCss = String(activeBlock.css || "").trim();
    if (customCss) {
      parts.push(customCss);
    }

    return parts.join("\n\n");
  }

  function render() {
    const mode = VALID_MODES.includes(state.mode) ? state.mode : "light";
    const packId = (state.pack && state.pack.id) || "default";
    triggerSmoothTransition();
    document.documentElement.dataset.theme = mode;
    document.documentElement.dataset.themePack = packId;
    syncSpEffects(packId);

    let styleEl = document.getElementById(STYLE_ID);
    const cssText = buildStylesheet(mode, state.pack);
    if (!cssText) {
      if (styleEl) styleEl.remove();
      hasRenderedOnce = true;
      return;
    }
    if (!styleEl) {
      styleEl = document.createElement("style");
      styleEl.id = STYLE_ID;
      document.head.appendChild(styleEl);
    }
    styleEl.textContent = cssText;
    hasRenderedOnce = true;
  }

  function ensureMediaListener() {
    if (mediaBound || !window.matchMedia) return;
    mediaQuery = window.matchMedia("(prefers-color-scheme: dark)");
    const handler = () => {
      if (state.mode === "system") render();
    };
    if (typeof mediaQuery.addEventListener === "function") {
      mediaQuery.addEventListener("change", handler);
    } else if (typeof mediaQuery.addListener === "function") {
      mediaQuery.addListener(handler);
    }
    mediaBound = true;
  }

  function apply(mode, pack) {
    if (mode !== undefined && mode !== null) {
      state.mode = VALID_MODES.includes(mode) ? mode : "light";
    }
    if (pack !== undefined) {
      state.pack = pack || null;
    }
    ensureMediaListener();
    render();
  }

  window.ThemeRuntime = {
    apply,
    setMode(mode) {
      apply(mode, state.pack);
    },
    setPack(pack) {
      apply(state.mode, pack);
    },
    effectiveMode() {
      return effectiveMode(state.mode);
    },
    getState() {
      return { mode: state.mode, pack: state.pack };
    },
  };
})();
