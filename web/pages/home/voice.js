/**
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 */

/* Home page voice sample recorder and upload controller. */
(function () {
  "use strict";

  const MAX_RECORD_SECONDS = 30;
  const RECORD_SCRIPT = "The morning sun is warm, and a gentle breeze moves through the green trees.";

  function formatBytes(value) {
    const bytes = Number(value || 0);
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  }

  function encodeBase64(buffer) {
    const bytes = new Uint8Array(buffer);
    let binary = "";
    const chunk = 0x8000;
    for (let index = 0; index < bytes.length; index += chunk) {
      binary += String.fromCharCode.apply(null, bytes.subarray(index, index + chunk));
    }
    return window.btoa(binary);
  }

  function extensionForMime(mime) {
    const value = String(mime || "").toLowerCase();
    if (value.includes("webm")) return "webm";
    if (value.includes("ogg")) return "ogg";
    if (value.includes("mp4") || value.includes("m4a") || value.includes("aac")) return "m4a";
    if (value.includes("wav")) return "wav";
    return "webm";
  }

  function createController({ flow, getValues, getVoiceSample, setVoiceSample }) {
    let mediaRecorder = null;
    let mediaStream = null;
    let recordChunks = [];
    let recordTimer = 0;
    let recordStartedAt = 0;
    let recordIntent = { save: false };
    let previewUrl = "";

    function renderVoiceSample() {
      const element = flow.querySelector('[data-role="voice-current"]');
      if (!element) return;
      const voiceSample = getVoiceSample();
      if (voiceSample && voiceSample.exists) {
        element.innerHTML = `
          <span class="badge success">已设置</span>
          <span class="home-voice-name">${UI.escapeHtml(voiceSample.name || "")}</span>
          <span class="form-help">${UI.escapeHtml(formatBytes(voiceSample.size))}</span>`;
        element.title = voiceSample.path || "";
      } else if (voiceSample && voiceSample.path) {
        element.innerHTML = `<span class="badge warning">文件不存在</span><span class="form-help">${UI.escapeHtml(voiceSample.path)}</span>`;
        element.title = voiceSample.path;
      } else {
        element.innerHTML = '<span class="badge">未设置</span>';
        element.title = "";
      }
    }

    function setRecorderStatus(text) {
      const element = flow.querySelector('[data-role="recorder-status"]');
      if (element) element.textContent = text || "";
    }

    function updateRecorderTimer() {
      const element = flow.querySelector('[data-role="recorder-timer"]');
      if (!element) return;
      const seconds = Math.max(0, Math.floor((Date.now() - recordStartedAt) / 1000));
      element.textContent = `00:${String(seconds).padStart(2, "0")}`;
    }

    function stopMediaStream() {
      if (mediaStream) {
        mediaStream.getTracks().forEach((track) => track.stop());
        mediaStream = null;
      }
    }

    function resetRecorder() {
      if (recordTimer) {
        window.clearInterval(recordTimer);
        recordTimer = 0;
      }
      recordIntent = { save: false };
      stopMediaStream();
      mediaRecorder = null;
      recordChunks = [];
    }

    async function finishRecording(chunks, mimeType, intent) {
      resetRecorder();
      const start = flow.querySelector('[data-action="record-start"]');
      const stop = flow.querySelector('[data-action="record-stop"]');
      if (start) start.disabled = false;
      if (stop) stop.disabled = true;
      if (!intent.save) {
        setRecorderStatus("");
        return;
      }
      const blob = new Blob(chunks, { type: mimeType || "audio/webm" });
      if (!blob.size) {
        setRecorderStatus("没有录到声音，请重试。");
        return;
      }
      setRecorderStatus(`正在保存 ${formatBytes(blob.size)}…`);
      try {
        const base64 = encodeBase64(await blob.arrayBuffer());
        const result = await API.must("save_voice_sample", extensionForMime(mimeType), base64);
        const nextSample = result.sample || {};
        setVoiceSample(nextSample);
        const values = getValues();
        values.tts_kokoclone = Object.assign({}, values.tts_kokoclone, {
          reference_audio: nextSample.path || "",
        });
        renderVoiceSample();
        if (previewUrl) URL.revokeObjectURL(previewUrl);
        previewUrl = URL.createObjectURL(blob);
        const audio = flow.querySelector('[data-role="voice-preview"]');
        if (audio) {
          audio.src = previewUrl;
          audio.hidden = false;
        }
        setRecorderStatus("已保存，可试听或重新录制。");
        UI.toast("参考音频已保存", "success");
      } catch (error) {
        setRecorderStatus(error.message || "保存录音失败");
        UI.toast(error.message || "保存录音失败", "error", 6000);
      }
    }

    function stopRecording(save) {
      if (!mediaRecorder) return;
      recordIntent = { save };
      try {
        mediaRecorder.stop();
      } catch (error) {
        resetRecorder();
      }
    }

    async function startRecording() {
      if (mediaRecorder) return;
      if (
        !navigator.mediaDevices ||
        typeof navigator.mediaDevices.getUserMedia !== "function" ||
        typeof window.MediaRecorder !== "function"
      ) {
        UI.toast("当前浏览器不支持录音，请改用上传音频文件", "error", 6000);
        return;
      }
      const start = flow.querySelector('[data-action="record-start"]');
      const stop = flow.querySelector('[data-action="record-stop"]');
      try {
        mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      } catch (error) {
        UI.toast("无法使用麦克风：" + (error.message || error), "error", 6000);
        return;
      }
      const candidates = [
        "audio/webm;codecs=opus",
        "audio/webm",
        "audio/mp4",
        "audio/ogg;codecs=opus",
      ];
      const mimeType = candidates.find((type) =>
        typeof window.MediaRecorder.isTypeSupported === "function" &&
        window.MediaRecorder.isTypeSupported(type)
      ) || "";
      try {
        const recorder = mimeType
          ? new window.MediaRecorder(mediaStream, { mimeType })
          : new window.MediaRecorder(mediaStream);
        mediaRecorder = recorder;
        recordChunks = [];
        recorder.addEventListener("dataavailable", (event) => {
          if (event.data && event.data.size) recordChunks.push(event.data);
        });
        recorder.addEventListener("stop", () => {
          void finishRecording(recordChunks.slice(), recorder.mimeType || mimeType, recordIntent);
        });
        recorder.start();
      } catch (error) {
        resetRecorder();
        UI.toast("无法开始录音：" + (error.message || error), "error", 6000);
        return;
      }
      recordStartedAt = Date.now();
      updateRecorderTimer();
      setRecorderStatus("正在录音，请朗读上面的示例。");
      if (start) start.disabled = true;
      if (stop) stop.disabled = false;
      recordTimer = window.setInterval(() => {
        updateRecorderTimer();
        if (Date.now() - recordStartedAt >= MAX_RECORD_SECONDS * 1000) {
          setRecorderStatus("已达到最长录音时间，正在保存…");
          stopRecording(true);
        }
      }, 500);
    }

    function bind() {
      const upload = flow.querySelector('[data-action="voice-upload"]');
      if (upload) {
        upload.addEventListener("click", async () => {
          upload.disabled = true;
          try {
            const result = await API.must("import_voice_sample");
            if (result.cancelled) return;
            const nextSample = result.sample || {};
            setVoiceSample(nextSample);
            const values = getValues();
            values.tts_kokoclone = Object.assign({}, values.tts_kokoclone, {
              reference_audio: nextSample.path || "",
            });
            renderVoiceSample();
            UI.toast("参考音频已导入", "success");
          } catch (error) {
            UI.toast(error.message || "无法导入音频", "error", 6000);
          } finally {
            upload.disabled = false;
          }
        });
      }

      const recordToggle = flow.querySelector('[data-action="voice-record"]');
      const recorderPanel = flow.querySelector('[data-role="recorder"]');
      if (recordToggle && recorderPanel) {
        recordToggle.addEventListener("click", () => {
          recorderPanel.hidden = false;
          const start = recorderPanel.querySelector('[data-action="record-start"]');
          if (start) start.focus();
        });
      }

      const recordStart = flow.querySelector('[data-action="record-start"]');
      if (recordStart) recordStart.addEventListener("click", () => void startRecording());
      const recordStop = flow.querySelector('[data-action="record-stop"]');
      if (recordStop) recordStop.addEventListener("click", () => stopRecording(true));

      const clear = flow.querySelector('[data-action="voice-clear"]');
      if (clear) {
        clear.addEventListener("click", async () => {
          const confirmed = await UI.modal({
            title: "清除参考音频",
            message: "清除后克隆语音将无法使用，直到重新上传或录制。",
            confirmText: "清除",
            danger: true,
          });
          if (!confirmed) return;
          try {
            const result = await API.must("clear_voice_sample");
            setVoiceSample(result.sample || {});
            const values = getValues();
            values.tts_kokoclone = Object.assign({}, values.tts_kokoclone, { reference_audio: "" });
            renderVoiceSample();
            UI.toast("已清除参考音频", "success");
          } catch (error) {
            UI.toast(error.message || "无法清除参考音频", "error");
          }
        });
      }
    }

    function destroy() {
      stopRecording(false);
      resetRecorder();
      if (previewUrl) URL.revokeObjectURL(previewUrl);
      previewUrl = "";
    }

    return { renderVoiceSample, bind, stopRecording, resetRecorder, destroy };
  }

  window.HomeVoice = {
    RECORD_SCRIPT,
    createController,
  };
})();
