/**
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 */

/* Shared runtime for dual-mode (light/dark) theme packs across main shell and console windows. */
(function () {
  "use strict";

  const STYLE_ID = "focs-theme-pack-style";
  const VALID_MODES = ["light", "dark", "system"];
  const state = {
    mode: "light",
    pack: null,
  };

  let mediaQuery = null;
  let mediaBound = false;
  let hasRenderedOnce = false;
  let transitionTimer = 0;

  function triggerSmoothTransition() {
    if (!hasRenderedOnce) return;
    if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const root = document.documentElement;
    root.classList.add("theme-transitioning");
    window.clearTimeout(transitionTimer);
    transitionTimer = window.setTimeout(() => {
      root.classList.remove("theme-transitioning");
    }, 320);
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
    triggerSmoothTransition();
    document.documentElement.dataset.theme = mode;
    document.documentElement.dataset.themePack = (state.pack && state.pack.id) || "default";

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
