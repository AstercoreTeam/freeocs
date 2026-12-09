/**
 * Copyright 2026 AstercoreTeam
 * SPDX-License-Identifier: AGPL-3.0-only
 *
 * 主世界虚拟麦克风垫片（document_start 注入）。
 *
 * u校园的角色扮演组件在页面加载阶段就取走了 getUserMedia 的引用，页面脚本
 * 注入后再改 navigator.mediaDevices 已经来不及，所以这里在页面脚本之前把
 * getUserMedia / getUserMedia(legacy) / MediaRecorder / createMediaStreamSource
 * 全部包一层：只要 __ucaDubbingStream 存在，就一律返回注入的音频流。
 */
(() => {
  if (globalThis.__freeocsMicShim) return;
  globalThis.__freeocsMicShim = true;

  const state = { enabled: false };

  const ensureContext = () => {
    if (state.context) return state.context;
    const AC = globalThis.AudioContext || globalThis.webkitAudioContext;
    if (!AC) return null;
    try {
      state.context = new AC();
      globalThis.__ucaVirtualContext = state.context;
    } catch (error) {
      return null;
    }
    return state.context;
  };

  // 优先使用页面 agent 预先在“已运行”的 AudioContext 里建好的音轨池：
  // 垫片自己创建的上下文在无用户手势时是 suspended，灌进去的声音是静音。
  const nextStream = () => {
    const pool = globalThis.__ucaVirtualPool;
    if (Array.isArray(pool) && pool.length) {
      const destination = pool.shift();
      if (destination && destination.stream) {
        globalThis.__ucaVirtualDest = destination;
        globalThis.__ucaDubbingStream = destination.stream;
        return destination.stream;
      }
    }
    if (globalThis.__ucaDubbingStream) return globalThis.__ucaDubbingStream;
    const context = ensureContext();
    if (!context) return null;
    try {
      const destination = context.createMediaStreamDestination();
      globalThis.__ucaVirtualDest = destination;
      globalThis.__ucaDubbingStream = destination.stream;
      return destination.stream;
    } catch (error) {
      return null;
    }
  };

  const virtualStream = () => {
    if (!state.enabled) return null;
    return nextStream();
  };

  globalThis.__freeocsSetVirtualMic = (enabled) => {
    state.enabled = Boolean(enabled);
  };

  const stamp = () => {
    try {
      globalThis.__ucaMicStartedAt = Date.now();
    } catch (error) {
      // Ignore.
    }
  };

  // 原生弹窗会阻塞页面；在页面脚本之前接管，记录文本后直接返回。
  try {
    const notify = (message) => {
      try {
        globalThis.__freeocsLastDialog = String(message || "");
      } catch (error) {
        // Ignore.
      }
      return true;
    };
    globalThis.alert = notify;
    globalThis.confirm = () => true;
    globalThis.prompt = () => "";
  } catch (error) {
    // Ignore.
  }

  const wrapGUM = (original) =>
    function (...args) {
      const stream = virtualStream();
      if (stream) {
        stamp();
        return Promise.resolve(stream);
      }
      return original.apply(this, args);
    };

  try {
    if (navigator.mediaDevices) {
      const original = navigator.mediaDevices.getUserMedia;
      if (typeof original === "function") {
        navigator.mediaDevices.getUserMedia = wrapGUM(original.bind(navigator.mediaDevices));
      }
    }
    if (globalThis.MediaDevices && globalThis.MediaDevices.prototype) {
      const proto = globalThis.MediaDevices.prototype;
      const original = proto.getUserMedia;
      if (typeof original === "function" && !proto.__freeocsPatched) {
        proto.getUserMedia = wrapGUM(original);
        proto.__freeocsPatched = true;
      }
    }
  } catch (error) {
    // Ignore.
  }

  // 旧接口 getUserMedia(constraints, success, failure)
  try {
    const legacy =
      navigator.getUserMedia ||
      navigator.webkitGetUserMedia ||
      navigator.mozGetUserMedia;
    if (typeof legacy === "function") {
      const wrapped = function (constraints, success, failure) {
        const stream = virtualStream();
        if (stream) {
          try {
            if (success) success(stream);
          } catch (error) {
            // Ignore.
          }
          return;
        }
        return legacy.apply(navigator, arguments);
      };
      navigator.getUserMedia = wrapped;
      navigator.webkitGetUserMedia = wrapped;
    }
  } catch (error) {
    // Ignore.
  }

  try {
    const Original = globalThis.MediaRecorder;
    if (typeof Original === "function" && !Original.__freeocsPatched) {
      class Patched extends Original {
        constructor(stream, options) {
          const replacement = virtualStream();
          super(replacement || stream, options);
          if (replacement) stamp();
        }
      }
      Patched.__freeocsPatched = true;
      globalThis.MediaRecorder = Patched;
    }
  } catch (error) {
    // Ignore.
  }

  try {
    const AC = globalThis.AudioContext || globalThis.webkitAudioContext;
    if (AC && AC.prototype && typeof AC.prototype.createMediaStreamSource === "function") {
      const original = AC.prototype.createMediaStreamSource;
      AC.prototype.createMediaStreamSource = function (stream) {
        const replacement = virtualStream();
        return original.call(this, replacement || stream);
      };
    }
  } catch (error) {
    // Ignore.
  }
})();
