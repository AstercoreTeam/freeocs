/**
 * Copyright 2026 AstercoreTeam
 * Copyright 2026 qincnd <qincnd@qq.com>
 * Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
 * SPDX-License-Identifier: AGPL-3.0-only
 *
 * WE Learn page agent.
 *
 * The courseware ("et-*" custom elements) contract and the answer-data URL
 * layout are informed by WELearnHelper (SSmJaE, GPL-3.0): both projects are
 * copyleft and this file is distributed under AGPL-3.0-only.  Only the public
 * DOM/answer-file conventions were reused; the automation loop, safety rules
 * and model integration are llmFWL's own.
 */

(() => {
  "use strict";

  if (globalThis.__freeocs_welearn_loaded__) return;
  globalThis.__freeocs_welearn_loaded__ = true;
  try { document.documentElement.dataset.freeocsWelearn = "1"; } catch (_) {
    // Ignore diagnostic failures.
  }

  const PANEL_ID = "freeocs-welearn-panel";
  const STORE_PREFIX = "freeocs:welearn:";
  const CLIENT_KEY = "clientId";
  const ET_TAGS = [
    "et-tof",
    "et-blank",
    "et-select",
    "et-choice",
    "et-matching",
    "et-reference",
    "et-sort",
  ];
  const FILLABLE_TAGS = ["et-tof", "et-blank", "et-select", "et-choice"];
  const PANEL_SKIP = `#${PANEL_ID}`;

  let running = false;
  let halted = false;
  let stoppedByUser = false;
  let pollFailures = 0;
  const activeRequests = new Set();
  let lastSignature = "";
  let status = "正在连接 llmFWL…";
  let pageMode = "none";
  let metrics = { filled: 0, questionsAnswered: 0, errors: 0 };
  const logs = [];
  const answerDocCache = new Map();
  let allowGeneric = true;
  let aiPartGuard = false;
  let lastAdvanceHandled = false;
  // 这一页确实没有任何可作答控件（纯内容页）。run() 据此决定要不要把这页记进
  // “已处理”，否则从目录返回来时还会再进同一页，来回空转。
  let lastPageContentOnly = false;
  // 连续跳过“本次已处理过”的页面次数，防止在已完成页面之间空转。
  let skipStreak = 0;
  // 同一页已经有别的 frame 在填时，本实例先安静一会儿（见 run() 里的说明）。
  let passiveUntil = 0;
  // 已点过提交 / 已确认提交的页面签名，避免一遍流程里重复提交。
  const submitAttempts = new Set();
  // 面板开关（和 U校园 面板的“自动提交 / 直接生成”一样，改完即写入模块设置）。
  let settingsSnapshot = {};
  let autoSubmitEnabled = false;
  let directFillEnabled = false;

  // Panel state is owned by the module (package-data/welearn/agent-state.json);
  // localStorage is read once to migrate installs that still have the old keys.
  const store = {
    data: {},
    loaded: false,
    // 模块状态是否真的读到了：页面刚加载时扩展通道往往还没就绪，
    // 一次失败就当成空状态会让“已处理过”的记忆失效，所以在轮询成功后重试。
    ok: false,
    // 写入失败时（例如租约刚好被别的标签页拿走）留个标记，拿到租约后再补存一次。
    dirty: false,
    timer: null,
    async load() {
      for (let attempt = 0; attempt < 4; attempt += 1) {
        if (attempt) await wait(400 * attempt);
        try {
          const response = await request("storage-load", {}, 1);
          this.data = (response && response.data) || {};
          this.ok = true;
          break;
        } catch (_) {
          this.data = {};
        }
      }
      this.loaded = true;
      this.migrate();
      if (!this.get("clientId", "")) this.set("clientId", CLIENT_ID);
    },
    migrate() {
      const legacy = {};
      try {
        for (let index = 0; index < localStorage.length; index += 1) {
          const key = localStorage.key(index) || "";
          if (key.startsWith(STORE_PREFIX)) {
            legacy[key.slice(STORE_PREFIX.length)] = localStorage.getItem(key);
          }
        }
      } catch (_) {
        return;
      }
      if (!Object.keys(legacy).length) return;
      let changed = false;
      for (const [name, raw] of Object.entries(legacy)) {
        let value;
        try {
          value = JSON.parse(raw);
        } catch (_) {
          continue;
        }
        if (Object.prototype.hasOwnProperty.call(this.data, name)) continue;
        this.data[name] = value;
        changed = true;
      }
      if (changed) this.flush();
      try {
        for (const name of Object.keys(legacy)) localStorage.removeItem(STORE_PREFIX + name);
      } catch (_) {
        // ignore storage errors
      }
    },
    get(name, fallback) {
      return Object.prototype.hasOwnProperty.call(this.data, name) ? this.data[name] : fallback;
    },
    set(name, value) {
      if (value === null || value === undefined) delete this.data[name];
      else this.data[name] = value;
      this.flush();
    },
    flush() {
      if (this.timer) clearTimeout(this.timer);
      this.timer = setTimeout(() => this.save(), 400);
    },
    // 关键状态（已处理过、正在处理）要立刻落盘：紧接着页面就会“下节”跳走，
    // 400ms 的防抖定时器还没触发文档就卸载了，写完等于没写。
    commit() {
      if (this.timer) clearTimeout(this.timer);
      this.timer = null;
      return this.save();
    },
    async save() {
      this.timer = null;
      try {
        // 同一标签页里两个 frame 各自持有一份内存副本，谁后保存谁就把对方刚写的
        // “已处理过”覆盖掉，导致下次刷新又重做一遍。保存前先读回最新状态，把
        // handledPages / claimPages 这两张表按时间戳合并，再整体写回。
        let remote = {};
        try {
          const latest = await request("storage-load", {}, 1);
          remote = (latest && latest.data) || {};
        } catch (_) {
          remote = {};
        }
        const data = { ...remote, ...this.data };
        // 空对象代表本帧显式清空（用户重新点“开始”），不能被远端旧状态合并回来。
        const clearedHandled =
          Object.prototype.hasOwnProperty.call(this.data, HANDLED_KEY) &&
          Object.keys(this.data[HANDLED_KEY] || {}).length === 0;
        if (clearedHandled) {
          data.handledPages = {};
        } else {
          const mergedHandled = { ...(remote.handledPages || {}) };
          for (const [name, at] of Object.entries(this.data.handledPages || {})) {
            mergedHandled[name] = Math.max(Number(mergedHandled[name] || 0), Number(at || 0));
          }
          if (Object.keys(mergedHandled).length) data.handledPages = mergedHandled;
        }
        const clearedClaims =
          Object.prototype.hasOwnProperty.call(this.data, CLAIM_KEY) &&
          Object.keys(this.data[CLAIM_KEY] || {}).length === 0;
        if (clearedClaims) {
          data.claimPages = {};
        } else {
          const mergedClaims = { ...(remote.claimPages || {}) };
          for (const [name, claim] of Object.entries(this.data.claimPages || {})) {
            const current = mergedClaims[name];
            if (!current || Number(claim && claim.ts ? claim.ts : 0) > Number(current.ts || 0)) {
              mergedClaims[name] = claim;
            }
          }
          if (Object.keys(mergedClaims).length) data.claimPages = mergedClaims;
        }
        this.data = data;
        await request("storage-save", { data: this.data, agent_id: CLIENT_ID }, 1);
        this.dirty = false;
      } catch (error) {
        this.dirty = true;
        // 存不下来时“已处理过”的记忆会丢，下一次刷新会重做，所以要留痕。
        log(`页面状态保存失败：${error && error.message ? error.message : error}`, "warn");
      }
    },
  };

  const CLIENT_ID = `welearn-${Date.now()}-${Math.random().toString(36).slice(2)}`;

  // 平台每隔约半小时会把页面踢回课程主页，而播放器（InitSco）总会优先恢复
  // sessionStorage 里的 lastscoid，于是“进入下一个未完成任务”又被拉回上一节，
  // 同一节课被反复录音/提交（一节课攒了十几个“作品”）。这里记住已经处理过的
  // SCO，同一次“开始”里不再重复处理；重新点开始时才清空。
  const HANDLED_TTL = 6 * 60 * 60 * 1000;
  const HANDLED_KEY = "handledPages";

  function scoId(value) {
    const text = String(value || location.href || "");
    const match = /(m-\d+-\d+-\d+)/.exec(text);
    return match ? match[1] : "";
  }

  // 课件地址带 nocache 参数，刷新一次就变；用“SCO + 文件名”做页面标识，
  // 这样同一页重新加载还能认出来，而同一节课里的下一页不会。
  function pageKey() {
    const path = String(location.pathname || "").split("/").pop() || "";
    const sco = scoId();
    return sco || path ? `${sco}|${path}` : "";
  }

  function handledPages() {
    const raw = store.get(HANDLED_KEY, {});
    return raw && typeof raw === "object" && !Array.isArray(raw) ? raw : {};
  }

  function alreadyHandled(key) {
    if (!key) return false;
    const at = Number(handledPages()[key] || 0);
    return Boolean(at) && Date.now() - at < HANDLED_TTL;
  }

  function markHandled(key) {
    if (!key) return;
    const map = { ...handledPages(), [key]: Date.now() };
    // 只留最近 40 条，避免状态文件无限增长。
    const entries = Object.entries(map).sort((a, b) => Number(b[1]) - Number(a[1]));
    store.data[HANDLED_KEY] = Object.fromEntries(entries.slice(0, 40));
    void store.commit();
  }

  async function clearHandled() {
    let changed = false;
    if (Object.keys(handledPages()).length) {
      store.data[HANDLED_KEY] = {};
      changed = true;
    } else if (!Object.prototype.hasOwnProperty.call(store.data, HANDLED_KEY)) {
      store.data[HANDLED_KEY] = {};
      changed = true;
    }
    if (Object.keys(claims()).length || !Object.prototype.hasOwnProperty.call(store.data, CLAIM_KEY)) {
      store.data[CLAIM_KEY] = {};
      changed = true;
    }
    if (changed) await store.commit();
  }

  // 同一个标签页里常常有两个 Agent 实例（外层播放器 + 课件 iframe，或者课件自己
  // 再嵌一层）。两边都能拿到租约、都会把整页填一遍：模型被调用两次，提交也可能
  // 点两次。这里用一个“正在处理”的短锁把其中一边挡掉；锁存在模块状态里，跨源
  // 的两个 frame 也能看到。
  const CLAIM_KEY = "claimPages";
  const CLAIM_TTL = 90 * 1000;

  function claims() {
    const raw = store.get(CLAIM_KEY, {});
    return raw && typeof raw === "object" && !Array.isArray(raw) ? raw : {};
  }

  function clearClaims() {
    if (Object.keys(claims()).length) {
      store.data[CLAIM_KEY] = {};
      void store.commit();
    }
  }

  async function releasePage(key) {
    if (!key) return;
    const map = { ...claims() };
    if (map[key] && map[key].client === CLIENT_ID) {
      // 留一个“已释放”的墓碑而不是直接删掉：保存时会跟别的 frame 的副本合并，
      // 删掉的键会被对方那份旧副本原样带回来。
      map[key] = { client: "", ts: Date.now(), released: true };
      store.data[CLAIM_KEY] = map;
      void store.commit();
    }
  }

  async function claimPage(key) {
    if (!key) return true;
    try {
      const response = await request("storage-load", {}, 1);
      const data = (response && response.data) || {};
      const map = data[CLAIM_KEY] && typeof data[CLAIM_KEY] === "object" ? data[CLAIM_KEY] : {};
      const now = Date.now();
      const holder = map[key];
      if (
        holder &&
        !holder.released &&
        holder.client &&
        holder.client !== CLIENT_ID &&
        now - Number(holder.ts || 0) < CLAIM_TTL
      ) {
        return false;
      }
      const fresh = { ...map, [key]: { client: CLIENT_ID, ts: now } };
      for (const name of Object.keys(fresh)) {
        if (now - Number(fresh[name] && fresh[name].ts ? fresh[name].ts : 0) > CLAIM_TTL * 4) {
          delete fresh[name];
        }
      }
      store.data[CLAIM_KEY] = fresh;
      try {
        await request("storage-save", { data: store.data, agent_id: CLIENT_ID }, 1);
      } catch (_) {
        // 拿不到租约时存不下来，不阻塞本页处理。
      }
      // 两个实例可能同时读到“没人占用”再各写一次；等一拍再读，最后一个写入者
      // 才是真正拥有者，另一边主动退出，避免整页被填两遍。
      await wait(700);
      try {
        const confirm = await request("storage-load", {}, 1);
        const current =
          (confirm && confirm.data && confirm.data[CLAIM_KEY]) || {};
        const holderNow = current[key];
        if (holderNow && holderNow.client && holderNow.client !== CLIENT_ID) {
          return false;
        }
      } catch (_) {
        // 读不到就按自己持有处理。
      }
      return true;
    } catch (_) {
      return true;
    }
  }

  function scoHandled(sco) {
    if (!sco) return false;
    return Object.keys(handledPages()).some(
      (key) => key.startsWith(`${sco}|`) && alreadyHandled(key)
    );
  }

  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  async function waitFor(predicate, timeout = 5000, interval = 250) {
    const deadline = Date.now() + timeout;
    for (;;) {
      let value = null;
      try {
        value = predicate();
      } catch (_) {
        value = null;
      }
      if (value) return value;
      if (Date.now() >= deadline) return null;
      await wait(interval);
    }
  }
  const isTop = window.top === window.self;

  function visible(element) {
    if (!element) return false;
    if (element.closest && element.closest(PANEL_SKIP)) return false;
    return Boolean(element.offsetWidth || element.offsetHeight || element.getClientRects().length);
  }

  function textOf(element) {
    return String((element && element.textContent) || "").replace(/\s+/g, " ").trim();
  }

  // 模块只认 10 秒内轮询过的客户端。页面在转写音视频时常被浏览器降频，1.5 秒的
  // 轮询会变成几十秒一次，等它去要答案时租约已经过期，直接回“当前页面没有
  // WE Learn 自动化控制权”，这一页就白填了。所以每次要答案前先补一次心跳。
  let leaseBeat = 0;
  async function beatLease() {
    const now = Date.now();
    if (now - leaseBeat < 3000) return;
    leaseBeat = now;
    const page = detectPage();
    try {
      await __freeocs.request("/api/module/welearn/poll", {
        method: "POST",
        body: {
          client_id: CLIENT_ID,
          url: location.href,
          title: document.title,
          frame: isTop ? "top" : "child",
          mode: page.kind,
          has_content: ["catalog", "et", "ai", "exam", "generic"].includes(page.kind),
          running,
          status,
          completed: metrics.filled,
        },
      });
    } catch (_) {
      // 心跳失败不阻塞作答，后面的请求会给出真正的错误。
    }
  }

  async function request(path, body, attempts = 3) {
    if (path === "answer") await beatLease();
    let lastError = null;
    for (let attempt = 0; attempt < attempts; attempt += 1) {
      if (attempt) await wait(1200);
      const controller = new AbortController();
      activeRequests.add(controller);
      try {
        return await __freeocs.request(`/api/module/welearn/${path}`, {
          method: "POST",
          body: body || {},
          signal: controller.signal,
        });
      } catch (error) {
        if (controller.signal.aborted) throw new Error("已停止");
        lastError = error;
        const message = String(error && error.message ? error.message : error);
        if (!/message channel closed|Extension context invalidated|Failed to fetch|NetworkError|超时/i.test(message)) {
          break;
        }
      } finally {
        activeRequests.delete(controller);
      }
    }
    throw new Error(lastError && lastError.message ? lastError.message : String(lastError));
  }

  function abortActiveRequests() {
    for (const controller of activeRequests) {
      try {
        controller.abort();
      } catch (_) {
        // Already settled.
      }
    }
    activeRequests.clear();
  }

  function pausePageMedia() {
    for (const media of document.querySelectorAll("video, audio")) {
      try {
        media.pause();
      } catch (_) {
        // Detached media element.
      }
    }
  }

  /** Stop the in-page run immediately and tell the module (ack). */
  async function stopRun(reason = "已停止") {
    if (stoppedByUser) return;
    stoppedByUser = true;
    halted = true;
    abortActiveRequests();
    pausePageMedia();
    setStatus(reason, "waiting");
    try {
      await request("event", {
        agent_id: CLIENT_ID,
        type: "stopped",
        message: reason,
      });
    } catch (_) {
      // The module falls back to its own timeout.
    }
  }

  function log(message, level = "info") {
    const entry = {
      time: new Date().toLocaleTimeString(),
      message: String(message || ""),
      level,
    };
    logs.push(entry);
    logs.splice(0, Math.max(0, logs.length - 12));
    renderPanel();
    void request("event", {
      agent_id: CLIENT_ID,
      type: "log",
      level,
      is_error: level === "error",
      message: entry.message,
      page_url: location.href,
      page_title: document.title,
    }).catch(() => {});
  }

  function setStatus(message, level) {
    status = String(message || "");
    renderPanel();
    void request("event", {
      agent_id: CLIENT_ID,
      type: "status",
      status: {
        url: location.href,
        title: document.title,
        mode: pageMode,
        running: Boolean(level === "running"),
        status,
        metrics: {
          filled: metrics.filled,
          questionsAnswered: metrics.questionsAnswered,
          errors: metrics.errors,
        },
      },
    }).catch(() => {});
  }

  // -- page detection -----------------------------------------------------
  function hasEtControls() {
    for (const tag of ET_TAGS) {
      for (const element of document.querySelectorAll(tag)) {
        if (visible(element)) return true;
      }
    }
    return false;
  }

  function isCatalogPage() {
    return /\/student\/course_info\.aspx/i.test(location.pathname);
  }

  function isAiCourseware() {
    if (
      document.querySelector(
        ".normal_choice, .normal_filling, .subjective, .matching_subject, " +
          ".cmd_submit, .cmdbox, .exer_bg, .wordslist, .newwordsdetailpage, " +
          ".wordsdetailpage, " +
          // 新版课件（2026 AI 增强版）用 pagecontrol 承载整节内容，题型挂在
          // data-controltype 上；口语/写作页甚至没有可见的 cmd_submit。
          '[data-controltype="pagecontrol"], [data-controltype="page"], ' +
          // Reading Aloud 只有逐句录音控件，没有上面这些容器。
          'div[data-controltype="record"][data-script]'
      )
    ) {
      return true;
    }
    return Boolean(
      document.querySelector('input[type="text"]') &&
        document.querySelector(".exer_title, .direction, .part_title")
    );
  }

  function isShellPage() {
    if (window.top !== window.self) return false;
    return Boolean(
      document.querySelector(
        'iframe#contentFrame, iframe[src*="centercourseware.sflep.com"]'
      )
    );
  }

  function shouldShowPanel() {
    const page = detectPage();
    if (page.kind === "none" || page.kind === "solution") return false;
    // On StudyCourse.aspx the real exercise lives in the courseware iframe.
    // That frame owns the single floating panel; the shell stays clean.
    if (isShellPage() && page.kind !== "catalog") return false;
    return true;
  }

  function detectPage() {
    const host = location.hostname.toLowerCase();
    if (/^(centercourseware|course|wetest|welearn)\.sflep\.com$/.test(host)) {
      if (isCatalogPage()) return { kind: "catalog", label: "课程目录" };
      if (hasEtControls()) return { kind: "et", label: "课件练习" };
      if (isAiCourseware()) return { kind: "ai", label: "AI 课件" };
      if (document.querySelector(".itemDiv")) return { kind: "exam", label: "测试/作业" };
      if (document.querySelector("[data-solution]")) return { kind: "solution", label: "答案页" };
      if (genericGroups().length) return { kind: "generic", label: "网页题组" };
      return { kind: "none", label: "非练习页" };
    }
    return { kind: "none", label: "非 WE Learn 页面" };
  }

  function genericGroups() {
    if (!allowGeneric) return [];
    const inputs = [
      ...document.querySelectorAll('input[type="radio"], input[type="checkbox"]'),
    ].filter(visible);
    const groups = new Map();
    for (const input of inputs) {
      const name = input.name || `__${input.type}_${groups.size}`;
      if (!groups.has(name)) groups.set(name, []);
      groups.get(name).push(input);
    }
    const result = [];
    for (const list of groups.values()) {
      if (list.length < 2 || list.length > 12) continue;
      const container =
        list[0].closest(
          '.itemDiv, .question, .item, [class*="question"], [class*="item"], fieldset, li'
        ) || (list[0].parentElement && list[0].parentElement.parentElement);
      if (!container) continue;
      if (container.querySelector("et-choice, et-blank")) continue;
      const text = textOf(container);
      if (text.length < 12) continue;
      result.push({ element: container, inputs: list, text });
    }
    return result.slice(0, 60);
  }

  // -- answer data --------------------------------------------------------
  function courseDir() {
    const segment = location.pathname.split("/").filter(Boolean)[0] || "";
    try {
      return decodeURIComponent(segment);
    } catch (_) {
      return segment;
    }
  }

  function identifierFromUrl() {
    const hash = String(location.hash || "").replace(/^#/, "");
    const raw = hash || String(location.search || "").replace(/^\?/, "").split("&")[0] || "";
    if (!raw) return "";
    const head = raw.split("?")[0].replace(/^\/+/, "");
    if (!head || !/\d/.test(head)) return "";
    return `/${head}`;
  }

  async function fetchText(url) {
    const response = await fetch(url, { credentials: "include", cache: "no-store" });
    if (!response.ok) return "";
    return await response.text();
  }

  function parseEtAnswers(doc) {
    const byTag = {};
    for (const tag of ET_TAGS) {
      const items = [];
      for (const element of doc.querySelectorAll(tag)) {
        if (insideMobileOnly(element)) continue;
        const text = answerTextOf(element, tag);
        if (!text) continue;
        items.push({
          tag,
          text,
          count: element.querySelectorAll("li").length,
        });
      }
      if (items.length) byTag[tag] = items;
    }
    return byTag;
  }

  function insideMobileOnly(element) {
    let node = element;
    let webDepth = 0;
    for (let index = 0; index < 9 && node; index += 1, node = node.parentElement) {
      const tag = node.tagName;
      if (tag === "ET-MOBILE-ONLY") return true;
      if (tag === "ET-WEB-ONLY") webDepth += 1;
    }
    return webDepth > 1;
  }

  function answerTextOf(element, tag) {
    const key = element.getAttribute("key");
    if (tag === "et-blank") {
      const raw = String(element.textContent || "").split("|")[0].trim();
      return raw || (key || "").trim();
    }
    if (tag === "et-reference") return "";
    if (tag === "et-sort") return "";
    if (tag === "et-matching") return String(key || "").trim();
    return String(key || "").trim() || textOf(element.firstElementChild) || "";
  }

  async function officialAnswerDoc() {
    if (location.hostname.toLowerCase() !== "centercourseware.sflep.com") return null;
    const cacheKey = `${location.pathname}${location.hash}`;
    const cached = answerDocCache.get(cacheKey);
    if (cached !== undefined) return cached;
    const course = courseDir();
    if (!course) return null;
    const identifier = identifierFromUrl();
    const base = `https://centercourseware.sflep.com/${encodeURIComponent(course)}`;
    const candidates = [];
    if (identifier) candidates.push(`${base}/data${identifier}.html`);
    candidates.push(`${base}/data.html`);
    for (const url of candidates) {
      try {
        const text = await fetchText(url);
        if (!text || !/<et-(?:tof|blank|select|choice|matching|reference|sort)\b/i.test(text)) {
          continue;
        }
        const doc = new DOMParser().parseFromString(text, "text/html");
        const answers = parseEtAnswers(doc);
        if (Object.keys(answers).length) {
          answerDocCache.set(cacheKey, answers);
          return answers;
        }
      } catch (error) {
        console.warn("[llmFWL] answer data fetch failed", url, error);
      }
    }
    // Manifest based courseware stores the answer file per resource id.
    try {
      const manifest = await fetchText(`${base}/resource/manifest.xml`);
      if (manifest) {
        const xml = new DOMParser().parseFromString(manifest, "text/xml");
        const id = identifier.replace(/^\//, "");
        let node = null;
        if (id) node = xml.querySelector(`resource[identifier="${id}"] file`);
        if (!node) node = xml.querySelector("resource file");
        const href = node && node.getAttribute("href");
        if (href) {
          const text = await fetchText(`${base}/${href.replace(/^\/+/, "")}`);
          if (text) {
            const doc = new DOMParser().parseFromString(text, "text/html");
            const answers = parseEtAnswers(doc);
            if (Object.keys(answers).length) {
              answerDocCache.set(cacheKey, answers);
              return answers;
            }
          }
        }
      }
    } catch (error) {
      console.warn("[llmFWL] manifest lookup failed", error);
    }
    answerDocCache.set(cacheKey, null);
    return null;
  }

  // -- et-* filling -------------------------------------------------------
  function choiceOptions(element) {
    let options = [...element.querySelectorAll("li")].filter(visible);
    if (options.length) return options;
    options = [...element.querySelectorAll("span")].filter(
      (item) => visible(item) && !item.querySelector("span") && textOf(item)
    );
    return options;
  }

  function optionIndex(key, total) {
    const value = String(key || "").trim().replace(/[).、:：\s]+$/, "");
    if (/^(t|true|对|正确|yes)$/i.test(value)) return 0;
    if (/^(f|false|错|错误|no)$/i.test(value)) return 1;
    if (/^[A-Za-z]$/.test(value)) return value.toUpperCase().charCodeAt(0) - 65;
    const numeric = parseInt(value, 10);
    if (!Number.isNaN(numeric)) return Math.max(0, numeric - 1);
    return Number.isNaN(total) ? 0 : total;
  }

  function clickChoice(node) {
    if (!node) return false;
    node.scrollIntoView({ block: "center", behavior: "instant" });
    // The AI courseware binds delegated jQuery handlers; native .click() on a
    // child span does not always reach them, while jQuery.trigger does.
    try {
      if (window.jQuery) {
        window.jQuery(node).trigger("click");
        return true;
      }
    } catch (_) {
      // Fall through to native events.
    }
    try { node.click(); } catch (_) {
      // Fall through to synthetic pointer events.
    }
    for (const type of ["pointerdown", "mousedown", "mouseup"]) {
      try {
        node.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, view: window }));
      } catch (_) {
        // Ignore event failures.
      }
    }
    return true;
  }

  function fireInput(element) {
    for (const type of ["input", "keyup", "change", "blur"]) {
      try {
        element.dispatchEvent(new Event(type, { bubbles: true }));
      } catch (_) {
        // Ignore event failures.
      }
    }
    try {
      const ng = window.angular;
      if (ng) {
        const scope = ng.element(element).scope();
        if (scope && scope.$apply) scope.$apply();
      }
    } catch (_) {
      // Angular may not be present.
    }
  }

  async function fillChoice(element, text, pool, offset, count) {
    const local = choiceOptions(element);
    const options = local.length ? local : Array.isArray(pool) ? pool : [];
    if (!options.length) return false;
    const base = local.length ? 0 : Math.max(0, Number(offset) || 0);
    let changed = false;
    const keys = String(text || "").split(/[,，\s]+/).filter(Boolean);
    if (!keys.length) return false;
    for (const key of keys) {
      const width = Number(count) > 0 ? Number(count) : options.length;
      const index = optionIndex(key, width - 1);
      const target = options[base + index] || options[base];
      if (!target) continue;
      clickChoice(target);
      changed = true;
      await wait(120);
    }
    return changed;
  }

  async function fillTof(element, text) {
    const value = String(text || "").trim().toLowerCase();
    const controls = [...element.querySelectorAll("span.controls span")].filter(visible);
    const options = controls.length
      ? controls
      : [...element.querySelectorAll("span")].filter((item) => /^(t|f|true|false|对|错)$/i.test(textOf(item)));
    if (!options.length) return false;
    const truthy = ["t", "true", "1", "yes", "对", "正确"].includes(value);
    const index = truthy ? 0 : 1;
    clickChoice(options[index]);
    await wait(120);
    return true;
  }

  async function fillBlank(element, text) {
    const textarea = element.querySelector("textarea");
    if (textarea) {
      textarea.focus();
      textarea.value = String(text);
      fireInput(textarea);
      return true;
    }
    const input = element.querySelector('input[type="text"], input:not([type])');
    if (input) {
      input.focus();
      input.value = String(text);
      fireInput(input);
      return true;
    }
    const blank = element.querySelector("span.blank") || element.querySelector(".blank");
    if (!blank) return false;
    blank.textContent = String(text || "");
    fireInput(blank);
    return true;
  }

  async function fillSelect(element, text) {
    const select = element.querySelector("select");
    if (!select) return false;
    const key = String(text || "").trim();
    const candidates = [`choice${key}`, key, `choice${key.toUpperCase()}`, key.toUpperCase()];
    const option = [...select.options].find((item) =>
      candidates.includes(String(item.value)) || textOf(item) === key
    );
    if (option) select.value = option.value;
    else select.value = `choice${key}`;
    fireInput(select);
    return true;
  }

  async function fillEtAnswers(answers) {
    let filled = 0;
    for (const tag of FILLABLE_TAGS) {
      const list = answers[tag] || [];
      if (!list.length) continue;
      const live = [...document.querySelectorAll(tag)].filter(visible);
      if (!live.length) continue;
      const total = Math.min(list.length, live.length);
      if (list.length !== live.length) {
        log(`${tag} 标答 ${list.length} 项，页面 ${live.length} 项，按顺序对齐`, "warn");
      }
      // Some courseware renders the option list next to the custom element
      // instead of inside it; fall back to the page-wide list.
      const pool = tag === "et-choice" ? [...document.querySelectorAll("li")].filter(visible) : [];
      const inferred = tag === "et-choice" && live.length
        ? Math.floor(pool.length / live.length)
        : 0;
      let offset = 0;
      for (let index = 0; index < total; index += 1) {
        const element = live[index];
        const answer = list[index];
        const localOptions = tag === "et-choice" ? element.querySelectorAll("li").length : 0;
        let ok = false;
        try {
          if (tag === "et-choice") {
            ok = await fillChoice(
              element,
              answer.text,
              pool,
              offset,
              answer.count || inferred
            );
          } else if (tag === "et-tof") ok = await fillTof(element, answer.text);
          else if (tag === "et-blank") ok = await fillBlank(element, answer.text);
          else if (tag === "et-select") ok = await fillSelect(element, answer.text);
          else if (tag === "et-matching") ok = await fillEtMatching(element, answer.text);
        } catch (error) {
          metrics.errors += 1;
          log(`填写 ${tag} 第 ${index + 1} 题失败：${error.message || error}`, "error");
        }
        if (ok) {
          filled += 1;
          metrics.filled += 1;
        }
        if (tag === "et-choice" && !localOptions) {
          offset += answer.count || inferred || 0;
        }
        await wait(180);
      }
    }
    return filled;
  }

  async function fillEtMatching(element, key) {
    const circles = [...element.querySelectorAll("circle")].filter((circle) => {
      const rect = circle.getBoundingClientRect();
      return rect.width > 0 && rect.height > 0;
    });
    if (circles.length < 4) return false;
    const half = Math.floor(circles.length / 2);
    const left = circles.slice(0, half);
    const right = circles.slice(half);
    const pairs = String(key || "")
      .split(/[,;]/)
      .map((token) => /(\d+)\s*[-:]\s*(\d+)/.exec(token.trim()))
      .filter(Boolean)
      .map((match) => [Number(match[1]), Number(match[2])]);
    let dragged = false;
    for (const [leftIndex, rightIndex] of pairs) {
      const from = left[leftIndex - 1];
      const to = right[rightIndex - 1];
      if (!from || !to) continue;
      await virtualDrag(from, to);
      dragged = true;
    }
    return dragged;
  }

  function hasDataSolution() {
    return Boolean(document.querySelector("[data-solution]"));
  }

  async function runEt(settings) {
    setStatus("正在读取课程答案数据…", "running");
    let answers = null;
    if (settings.prefer_official_key !== false) answers = await officialAnswerDoc();
    if (answers) {
      const filled = await fillEtAnswers(answers);
      if (filled) {
        setStatus(`已按答案数据填写 ${filled} 题，请核对后手动提交。`, "waiting");
        log(`已填写 ${filled} 题（答案数据）`, "success");
        return;
      }
      log("答案数据存在，但页面没有匹配到可填写的控件", "warn");
    }
    if (hasDataSolution()) {
      log("检测到页面内嵌答案，但该题型暂不支持自动回填，请手动点击", "warn");
    }
    if (settings.generic_fallback === false) {
      setStatus("没有可用答案数据，已停止（可在设置中开启模型作答）。", "waiting");
      return;
    }
    const filled = await fillEtWithModel(settings);
    if (filled) setStatus(`已用模型填写 ${filled} 题，请核对后手动提交。`, "waiting");
    else setStatus("当前页面没有可处理的题目，或模型未能给出答案。", "waiting");
  }

  async function fillEtWithModel(settings) {
    const choices = [...document.querySelectorAll("et-choice")].filter(visible);
    let filled = 0;
    const limit = Math.max(1, Number(settings.max_questions) || 120);
    for (const element of choices.slice(0, limit)) {
      if (!running) break;
      const options = choiceOptions(element);
      if (options.length < 2) continue;
      const container = element.closest("p, li, .question, .itemDiv") || element.parentElement;
      const stem = textOf(container).slice(0, 4000);
      if (!stem) continue;
      const answer = await request("answer", {
        agent_id: CLIENT_ID,
        url: location.href,
        question: {
          type: "single",
          stem,
          options: options.map((item, index) => ({
            key: String.fromCharCode(65 + index),
            text: textOf(item).slice(0, 800),
          })),
        },
      });
      const key = (answer && answer.answers && answer.answers[0]) || "";
      if (key && await fillChoice(element, key)) {
        filled += 1;
        metrics.filled += 1;
        metrics.questionsAnswered += 1;
      }
      await wait(Math.max(120, Number(settings.fill_interval_ms) || 600));
    }
    return filled;
  }

  // -- test / assignment pages -------------------------------------------
  function examItems() {
    return [...document.querySelectorAll(".itemDiv")].filter(visible);
  }

  async function fillGeneric(settings) {
    const groups = genericGroups();
    if (!groups.length) return 0;
    let filled = 0;
    for (const group of groups) {
      if (!running) break;
      const multiple = group.inputs.some((input) => input.type === "checkbox");
      const options = group.inputs.map((input, index) => ({
        key: String.fromCharCode(65 + index),
        text: optionLabel(input, index),
      }));
      const answer = await request("answer", {
        agent_id: CLIENT_ID,
        url: location.href,
        question: {
          type: multiple ? "multiple" : "single",
          stem: stripOptionText(group.text, options.map((item) => item.text)).slice(0, 3000),
          options,
        },
      });
      const keys = (answer && answer.answers) || [];
      for (const key of keys) {
        const index = optionIndex(key, group.inputs.length - 1);
        if (group.inputs[index]) {
          clickChoice(group.inputs[index]);
          filled += 1;
        }
      }
      metrics.questionsAnswered += 1;
      await wait(Math.max(150, Number(settings.fill_interval_ms) || 600));
    }
    metrics.filled += filled;
    if (filled) {
      setStatus(`已填写 ${filled} 处，请核对后手动提交。`, "waiting");
      log(`网页题组已填写 ${filled} 处`, "success");
    } else {
      setStatus("模型没有给出可用答案，请手动核对。", "waiting");
    }
    return filled;
  }

  // -- course catalog -----------------------------------------------------
  function catalogTasks() {
    const tasks = [];
    for (const panel of document.querySelectorAll("div.panel.panel-default")) {
      const title = textOf(panel.querySelector(".panel-title"));
      if (!title || /^课程说明/.test(title)) continue;
      for (const item of panel.querySelectorAll('li[onclick*="StartSCO"]')) {
        const match = /StartSCO\('([^']+)'\)/.exec(item.getAttribute("onclick") || "");
        if (!match) continue;
        tasks.push({
          unit: title,
          sco: match[1],
          label: textOf(item),
          done: Boolean(item.querySelector("i.fa-check-circle-o, i.fa-check-circle")),
          element: item,
        });
      }
    }
    return tasks;
  }

  async function expandCatalog() {
    const panels = [...document.querySelectorAll("div.panel.panel-default")].filter(
      (panel) => !/^课程说明/.test(textOf(panel.querySelector(".panel-title")))
    );
    for (const panel of panels) {
      const body = panel.querySelector(".panel-collapse");
      if (body && !body.classList.contains("in")) {
        const head = panel.querySelector(".panel-title a");
        if (head) head.click();
        await wait(120);
      }
    }
    await wait(500);
  }

  async function runCatalog(settings) {
    let tasks = catalogTasks();
    if (!tasks.length) {
      await expandCatalog();
      tasks = catalogTasks();
    }
    if (!tasks.length) {
      setStatus("没有读到目录任务，请确认已登录并展开单元。", "waiting");
      return;
    }
    const pending = tasks.filter((task) => !task.done);
    if (!pending.length) {
      setStatus(`目录里 ${tasks.length} 个任务都已完成，没有需要进入的。`, "waiting");
      return;
    }
    const fresh = pending.filter((task) => !scoHandled(task.sco));
    if (!fresh.length) {
      setStatus(
        `剩下 ${pending.length} 个未完成任务本次都处理过了，没有需要再进的。重新点“开始”可重新处理。`,
        "waiting"
      );
      return;
    }
    if (fresh.length !== pending.length) {
      log(`跳过本次已处理过的 ${pending.length - fresh.length} 个任务`, "info");
    }
    const next = fresh[0];
    log(`目录：${tasks.length} 个任务，${pending.length} 个未完成`, "info");
    if (settings.auto_enter_task === false) {
      setStatus(`下一个未完成任务：${next.label}`, "waiting");
      return;
    }
    setStatus(`正在进入 ${next.unit} · ${next.label}`, "running");
    // 播放器的 InitSco 会优先恢复 lastscoid（上一次打开的那一节），不先清掉，
    // 点“开始学习”还会回到上一节课，这一节永远进不去。
    try {
      sessionStorage.removeItem("lastscoid");
    } catch (_) {
      // 忽略存储限制
    }
    next.element.scrollIntoView({ block: "center" });
    clickChoice(next.element);
    await wait(1500);
  }

  // -- AI-enhanced courseware --------------------------------------------
  function normalizeFillValue(value) {
    let text = String(value == null ? "" : value).trim();
    text = text.replace(/^[\s"'“”‘’]+|[\s"'“”‘’]+$/g, "");
    text = text.replace(/^\(?\d+[.)、]\s*/, "");
    text = text.replace(/[.,;:。，；：]+$/, "");
    return text.replace(/\s+/g, " ").trim();
  }

  function wordBankMap(text) {
    const items = String(text || "")
      .split(/[\n,，;；、/|]+/)
      .map((item) => item.replace(/^[\s"'“”‘’]+|[\s"'“”‘’]+$/g, "").trim())
      .filter((item) => item && item.length <= 60);
    return new Map(items.map((item) => [item.toLowerCase(), item]));
  }

  function textWithBlanks(container) {
    let output = "";
    let blanks = 0;
    const walk = (node) => {
      if (node.nodeType === 3) {
        output += node.nodeValue || "";
        return;
      }
      if (node.nodeType !== 1) return;
      const tag = node.tagName;
      if (tag === "SCRIPT" || tag === "STYLE" || tag === "NOSCRIPT") return;
      if (tag === "INPUT" && String(node.type || "").toLowerCase() === "text") {
        // Hidden inputs must not consume a blank number: the visible fields
        // list is what the answer array is mapped against.
        if (!visible(node)) return;
        blanks += 1;
        output += `【${blanks}】`;
        return;
      }
      if (tag === "TEXTAREA") {
        output += "【作答】";
        return;
      }
      for (const child of node.childNodes) walk(child);
    };
    walk(container);
    return output.replace(/[ \t]+/g, " ").replace(/\n{2,}/g, "\n").trim();
  }

  // 当前激活的课件页。新版课件一个 HTML 里同时带着课件的骨架页和特殊的
  // “操练/错题集/生词本”页，直接查 document 会扫到隐藏页面里的空结果面板
  // 和不可见控件；这里优先定位真正装题目的那个 page 节点。
  function activeCoursewareRoot() {
    const pages = [...document.querySelectorAll('[data-controltype="page"]')];
    for (const page of pages) {
      if (page.querySelector("article, section, .body, .part_title")) return page;
    }
    return document;
  }

  function submittedControl(element) {
    return Boolean(element && element.closest && element.closest("[data-submitted]"));
  }

  function coursewareQuestionControls() {
    const root = activeCoursewareRoot();
    return [
      ...root.querySelectorAll(
        '[data-controltype="choice"], [data-controltype="multichoice"], ' +
          '[data-controltype="filling"], [data-controltype="fillinglong"], ' +
          '[data-controltype="writing"], [data-controltype="improve"]'
      ),
    ];
  }

  function pageAlreadySubmitted() {
    const controls = coursewareQuestionControls();
    if (!controls.length) return false;
    return controls.every((element) => submittedControl(element));
  }

  // 新版课件把正确答案直接写在 DOM 里：
  //   filling / fillinglong: input|textarea[data-solution="..."]
  //   choice / multichoice: 正确选项的 <li> 带 data-solution 属性（值可能为空）
  // 填空题的多答案用 isblur 指定的分隔符（通常是 /）隔开，例如
  // "eighteen/18"、"uncomfortable/shocked"。任选一个即可判对，这里取第一个。
  function firstSolutionVariant(raw, wrapper) {
    let text = String(raw == null ? "" : raw).replace(/\s+/g, " ").trim();
    if (!text) return "";
    const separator =
      wrapper && wrapper.getAttribute ? wrapper.getAttribute("isblur") : "";
    if (separator && separator !== "." && text.includes(separator)) {
      const parts = text
        .split(separator)
        .map((part) => part.trim())
        .filter(Boolean);
      if (parts.length) text = parts[0];
    }
    return text;
  }

  function referenceText(element) {
    if (!element) return "";
    let text = String(element.innerText || element.textContent || "")
      .replace(/\u00a0/g, " ")
      .replace(/[•●▪]/g, " ")
      .replace(/\s+/g, " ")
      .trim();
    // 部分 Warming Up 题目的参考答案以 "(Answers may vary.)" 开头，
    // 后面才是示例答案；只剥掉这个标记，示例内容仍可作为答案填入。
    text = text.replace(/^\(\s*answers? may vary\.?\s*\)\s*/i, "").trim();
    return text;
  }

  function reflectionFallbackAnswer(taskText) {
    const task = String(taskText || "").toLowerCase();
    if (/yeh|chia-ying|classical chinese poetry/.test(task)) {
      if (/inspiration|devotion/.test(task)) {
        return "Yeh's devotion to classical Chinese poetry inspires me to value traditional culture and to pursue what I love with patience and perseverance.";
      }
      return "The part of Yeh's life story that touches me most is how she healed her pain with poetry and devoted herself to classical Chinese poetry.";
    }
    if (/safe water|water problem|water supplies/.test(task)) {
      return "The fact that so many people still lack access to safe water impresses me most. We should protect water sources, save water in daily life, and support better water facilities for communities in need.";
    }
    if (/put down your phone|key message.*song|music video/.test(task)) {
      return "The key message of the song is that we should put down our phones and pay more attention to people and things in the real world. I think we should spend less time on screens and enjoy real-life experiences.";
    }
    return "In my opinion, this question encourages us to reflect on the passage and connect it with our own life. The message is meaningful and worth putting into practice.";
  }

  function setNativeValue(element, value) {
    const text = String(value == null ? "" : value);
    try {
      const proto =
        element.tagName === "TEXTAREA"
          ? HTMLTextAreaElement.prototype
          : HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
      if (setter) setter.call(element, text);
      else element.value = text;
    } catch (_) {
      element.value = text;
    }
  }

  async function fillEmbeddedAnswers(settings) {
    const root = activeCoursewareRoot();
    let filled = 0;

    // 普通填空：直接使用 data-solution，不再让模型猜（多答案取第一个）。
    for (const field of [
      ...root.querySelectorAll('input[data-itemtype="input"][data-solution]'),
    ]) {
      if (!visible(field) || field.disabled || field.readOnly) continue;
      if (field.closest("[data-submitted], [data-choosebox]")) continue;
      const wrapper = field.closest(
        '[data-controltype="filling"], .normal_filling'
      );
      const answer = firstSolutionVariant(
        field.getAttribute("data-solution"),
        wrapper
      );
      if (!answer) continue;
      if (String(field.value || "").trim() !== answer) {
        field.focus();
        setNativeValue(field, answer);
        fireInput(field);
      }
      filled += 1;
    }

    // 长文本/翻译/问答：优先 data-solution；为空时取同题隐藏的参考答案
    // [data-itemtype=result]（如 Understanding the Text 的要点、Understanding
    // the Text 的段落匹配等）。只有 "(Answers may vary.)" 的开放题留给模型。
    for (const area of [
      ...root.querySelectorAll('textarea[data-itemtype="textarea"]'),
    ]) {
      const wrapper = area.closest('[data-controltype="fillinglong"]');
      if (!wrapper) continue;
      if (area.closest("[data-submitted], [data-choosebox]")) continue;
      if (!visible(area) || area.disabled || area.readOnly) continue;
      let answer = firstSolutionVariant(
        area.getAttribute("data-solution"),
        wrapper
      );
      if (!answer) {
        const result = wrapper.querySelector('[data-itemtype="result"]');
        answer = referenceText(result);
      }
      if (!answer) continue;
      if (String(area.value || "").trim() !== answer) {
        area.focus();
        setNativeValue(area, answer);
        fireInput(area);
      }
      filled += 1;
    }

    if (filled) {
      await wait(Math.max(150, Number(settings.fill_interval_ms) || 600));
    }
    return filled;
  }

  // 有些选择题（Self Test 的 News 题）带 class="withoutstem"：没有
  // [data-itemtype=stem]，题干放在选项前面的兄弟节点里（新闻原文 + 编号问题）。
  // 之前这类题被整组丢掉，提交时平台就报“还有 N 题未完成”。
  function precedingTextOf(element) {
    const parts = [];
    let node = element;
    while (node && node !== document.body) {
      let sibling = node.previousElementSibling;
      while (sibling) {
        parts.unshift(textOf(sibling));
        sibling = sibling.previousElementSibling;
      }
      node = node.parentElement;
      if (!node) break;
      if (node.matches && node.matches(".block_content, .white_frame, .unit_test_cell, section")) {
        break;
      }
    }
    return parts.filter(Boolean).join(" ").replace(/\s+/g, " ").trim();
  }

  function aiChoiceStem(element) {
    const direct = textOf(element.querySelector('[data-itemtype="stem"]'));
    if (direct) return direct;
    const sn = textOf(element.querySelector('[data-itemtype="sn"]'));
    const context = precedingTextOf(element);
    const text = [sn, context].filter(Boolean).join(" ");
    return text.slice(0, 3000);
  }

  function aiChoiceQuestions() {
    const root = activeCoursewareRoot();
    return [
      ...root.querySelectorAll(
        'div[data-controltype="choice"], div[data-controltype="multichoice"]'
      ),
    ]
      .filter((element) => visible(element) && !submittedControl(element))
      .map((element) => {
        const options = [...element.querySelectorAll('[data-itemtype="options"] > li')].filter(visible);
        const correct = options
          .map((option, index) => (option.hasAttribute("data-solution") ? index : -1))
          .filter((index) => index >= 0);
        const choices = options.map((option) =>
          // 选项文字自带 “A)” 前缀，去掉后再交给模型，避免出现 “A. A) xxx”。
          textOf(option).replace(/^[A-Za-z][.)、]\s*/, "")
        );
        return { element, stem: aiChoiceStem(element), options, choices, correct };
      })
      .filter((item) => (item.stem || item.correct.length) && item.choices.length >= 2);
  }

  function aiBlankGroups() {
    const root = activeCoursewareRoot();
    const inputs = [...root.querySelectorAll('input[type="text"]')].filter(
      (element) =>
        visible(element) &&
        !element.disabled &&
        !element.readOnly &&
        !submittedControl(element) &&
        !element.closest('div[data-controltype="choice"]') &&
        !element.closest("[data-choosebox]") &&
        !firstSolutionVariant(
          element.getAttribute("data-solution"),
          element.closest('[data-controltype="filling"], .normal_filling')
        )
    );
    const groups = new Map();
    for (const input of inputs) {
      const container =
        input.closest(".block_white, .white_frame, .subjective, .exer_bg, .normal_filling, form") ||
        input.parentElement;
      if (!container) continue;
      if (!groups.has(container)) groups.set(container, []);
      groups.get(container).push(input);
    }
    return [...groups.entries()]
      .map(([container, fields]) => ({
        container,
        fields,
        text: textWithBlanks(container),
        wordBank: textOf(container.querySelector(".normal_filling_glossary")),
      }))
      .filter(
        (group) =>
          group.fields.length &&
          group.text.length > 20 &&
          !group.container.querySelector("[data-submitted]")
      );
  }

  // ChooseBox / 选词备选卡：输入框只读，点 [data-itemtype=myresult] 弹出备选卡，
  // 再点对应的 li 才会把值写进框架里（直接改 input.value 不算作答）。
  function chooseBoxChooser(group) {
    const id = String(group.getAttribute("data-choosebox") || "");
    if (id) {
      const sheet = document.getElementById(id);
      if (sheet) return sheet;
    }
    return [...document.querySelectorAll(".AnswerSheet")].find(visible) || null;
  }

  function chooseBoxItems() {
    const items = [];
    for (const group of document.querySelectorAll("[data-choosebox]")) {
      if (!visible(group)) continue;
      for (const element of group.querySelectorAll("[data-controltype]")) {
        if (!visible(element) || element.hasAttribute("data-submitted")) continue;
        const field = element.querySelector("input[data-solution], textarea[data-solution]");
        if (!field) continue;
        const solution = String(field.getAttribute("data-solution") || "").trim();
        if (!solution) continue;
        const trigger = element.querySelector('[data-itemtype="myresult"]');
        if (!trigger) continue;
        items.push({
          group,
          element,
          field,
          solution,
          trigger,
          chooser: chooseBoxChooser(group),
        });
      }
    }
    return items;
  }

  function normalizeChoiceText(value) {
    return String(value || "")
      .replace(/^[A-Za-z][.)、]\s*/, "")
      .replace(/^\d+[.)、]\s*/, "")
      .trim();
  }

  async function answerChooseBoxes(settings) {
    const delay = Math.max(150, Number(settings.fill_interval_ms) || 600);
    let filled = 0;
    for (const item of chooseBoxItems()) {
      if (!running) break;
      const wanted = item.solution.toLowerCase();
      if (String(item.field.value || "").trim().toLowerCase() === wanted) continue;
      const chooser = item.chooser;
      if (!chooser) {
        log(`备选卡未找到：${item.solution}`, "warn");
        continue;
      }
      const index = String(item.field.getAttribute("data-index") || "");
      const showing = () =>
        visible(chooser) &&
        (!index || textOf(chooser.querySelector(".currentIndex")) === index);
      if (!showing()) {
        clickChoice(item.trigger);
        await waitFor(showing, 2500, 100);
        await wait(120);
      }
      const options = [...chooser.querySelectorAll(".ChooseSheet_cell li")].filter(visible);
      const target =
        options.find(
          (element) => normalizeChoiceText(textOf(element)).toLowerCase() === wanted
        ) || options.find((element) => textOf(element).toLowerCase().includes(wanted));
      if (!target) {
        log(`备选卡里找不到答案：${item.solution}`, "warn");
        continue;
      }
      clickChoice(target);
      await waitFor(
        () => String(item.field.value || "").trim().toLowerCase() === wanted,
        2000,
        100
      );
      if (String(item.field.value || "").trim().toLowerCase() === wanted) {
        filled += 1;
      } else {
        log(`备选卡写入未生效：${item.solution}`, "warn");
      }
      await wait(delay);
    }
    return filled;
  }

  const TRANSCRIPT_CACHE = new Map();

  function mediaSources() {
    const result = [];
    for (const element of document.querySelectorAll("video, audio")) {
      // 页尾的“回放我录的答案”容器（data-xcontainerreplayvideo / vvideo）里
      // 也有 <video>，但它不是题目素材，地址还常常 404；把它当成视频去转写
      // 只会白白等一遍并报“转写失败”。
      if (
        element.hasAttribute("data-xcontainerreplayvideo") ||
        element.hasAttribute("data-xcontainerreplayaudio") ||
        element.getAttribute("data-controltype") === "vvideo" ||
        element.closest("[data-xcontainer='video'], [data-xcontainer='audio'], .my_record_video_photo")
      ) {
        continue;
      }
      const source =
        element.currentSrc ||
        element.src ||
        (element.querySelector("source") && element.querySelector("source").src) ||
        "";
      if (!/^https?:/i.test(source)) continue;
      // UI sound effects: T/F feedback and the empty placeholder.
      if (/\/(t|f|empty)\.mp3(?:\?|$)/i.test(source)) continue;
      if (result.some((item) => item.url === source)) continue;
      result.push({ url: source, tag: element.tagName });
    }
    return result;
  }

  function shortUrl(url) {
    const text = String(url || "");
    return text.length > 110 ? `${text.slice(0, 110)}…` : text;
  }

  function mediaExtension(url, mime) {
    const match = /\.([a-z0-9]{2,5})(?:[?#]|$)/i.exec(String(url || ""));
    if (match) return `.${match[1].toLowerCase()}`;
    if (/mpeg|mp3/i.test(mime)) return ".mp3";
    if (/wav/i.test(mime)) return ".wav";
    if (/ogg|opus/i.test(mime)) return ".ogg";
    if (/mp4|m4a|aac/i.test(mime)) return ".m4a";
    if (/webm/i.test(mime)) return ".webm";
    return ".mp3";
  }

  function base64FromBuffer(buffer) {
    const bytes = new Uint8Array(buffer);
    let binary = "";
    const chunk = 0x8000;
    for (let index = 0; index < bytes.length; index += chunk) {
      binary += String.fromCharCode.apply(null, bytes.subarray(index, index + chunk));
    }
    return btoa(binary);
  }

  async function fetchMediaInPage(url) {
    // The courseware page may be same-origin with the media host; using the
    // page's own fetch keeps cookies and Referer, which the server download
    // lacks (the media endpoint otherwise answers 404).
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 8000);
    try {
      const response = await fetch(url, {
        credentials: "include",
        cache: "no-store",
        signal: controller.signal,
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.arrayBuffer();
      if (!data.byteLength) throw new Error("音频内容为空");
      return {
        base64: base64FromBuffer(data),
        mime: response.headers.get("content-type") || "",
      };
    } finally {
      clearTimeout(timer);
    }
  }

  async function fetchMediaViaBridge(url) {
    const media = await __freeocs.request("/api/media/fetch", {
      method: "POST",
      body: { url },
    });
    if (!media || !media.base64) throw new Error("扩展未返回音频");
    return media;
  }

  async function transcribeMediaSource(url) {
    if (TRANSCRIPT_CACHE.has(url)) return TRANSCRIPT_CACHE.get(url);
    const errors = [];
    for (const [label, loader] of [
      ["页面读取", fetchMediaInPage],
      ["扩展读取", fetchMediaViaBridge],
    ]) {
      if (!running) break;
      try {
        const media = await loader(url);
        const filename = `audio${mediaExtension(url, media.mime)}`;
        const response = await request(
          "transcribe",
          { audio_base64: media.base64, filename },
          1
        );
        const text = ((response && response.text) || "").trim();
        if (text) {
          TRANSCRIPT_CACHE.set(url, text);
          return text;
        }
      } catch (error) {
        errors.push(`${label}：${error.message || error}`);
      }
    }
    try {
      const response = await request("transcribe-url", { url, referer: location.href }, 1);
      const text = ((response && response.text) || "").trim();
      if (text) TRANSCRIPT_CACHE.set(url, text);
      return text;
    } catch (error) {
      errors.push(`服务器下载：${error.message || error}`);
      throw new Error(errors.join("；"));
    }
  }

  async function pageTranscript(settings) {
    if (settings.listening_asr === false) return "";
    if (settings.prefer_official_key === true && hasEtControls()) return "";
    const sources = mediaSources().slice(0, 2);
    if (!sources.length) return "";
    const parts = [];
    for (const source of sources) {
      if (!running) break;
      try {
        log(`正在转写${source.tag === "VIDEO" ? "视频" : "音频"}：${shortUrl(source.url)}`, "info");
        const text = await transcribeMediaSource(source.url);
        if (text) parts.push(text);
      } catch (error) {
        log(`转写失败：${error.message || error}`, "warn");
      }
    }
    return parts.join("\n").slice(0, 12000);
  }

  async function answerMatching() {
    const subjects = [...document.querySelectorAll(".matching_subject")].filter(visible);
    let filled = 0;
    for (const subject of subjects) {
      if (!running) break;
      if (subject.querySelector("[data-submitted]")) continue;
      const input = subject.querySelector('[data-itemtype="input"]');
      const solution = String(
        (input && (input.getAttribute("data-solution") || input.value)) || ""
      ).trim();
      const trigger = subject.querySelector('[data-itemtype="matching_click"]');
      if (!solution || !trigger) continue;
      clickChoice(trigger);
      await wait(220);
      const letter = [...document.querySelectorAll("h5, li, div, span")]
        .filter(
          (element) =>
            visible(element) &&
            textOf(element) === solution &&
            element.children.length <= 1
        )
        .pop();
      if (letter) {
        clickChoice(letter);
        filled += 1;
      }
      await wait(160);
    }
    return filled;
  }

  function dragEvents(element, type, x, y, buttons) {
    const Ctor = window.PointerEvent || MouseEvent;
    try {
      element.dispatchEvent(
        new Ctor(type, {
          bubbles: true,
          cancelable: true,
          composed: true,
          view: window,
          clientX: x,
          clientY: y,
          screenX: x,
          screenY: y,
          button: 0,
          buttons,
          pointerId: 1,
          pointerType: "mouse",
          isPrimary: true,
        })
      );
    } catch (_) {
      // Old engines may reject pointer construction.
    }
  }

  async function virtualDrag(from, to) {
    if (!from || !to) return false;
    from.scrollIntoView({ block: "center", inline: "center" });
    to.scrollIntoView({ block: "center", inline: "center" });
    const a = from.getBoundingClientRect();
    const b = to.getBoundingClientRect();
    const x1 = a.left + a.width / 2;
    const y1 = a.top + a.height / 2;
    const x2 = b.left + b.width / 2;
    const y2 = b.top + b.height / 2;
    const target = document.elementFromPoint(x1, y1) || from;
    dragEvents(target, "pointerover", x1, y1, 0);
    dragEvents(target, "pointerdown", x1, y1, 1);
    dragEvents(target, "mousedown", x1, y1, 1);
    const steps = 8;
    for (let index = 1; index <= steps; index += 1) {
      const x = x1 + ((x2 - x1) * index) / steps;
      const y = y1 + ((y2 - y1) * index) / steps;
      dragEvents(document, "pointermove", x, y, 1);
      dragEvents(document, "mousemove", x, y, 1);
      await wait(30);
    }
    const drop = document.elementFromPoint(x2, y2) || to;
    dragEvents(drop, "pointerup", x2, y2, 0);
    dragEvents(drop, "mouseup", x2, y2, 0);
    dragEvents(drop, "click", x2, y2, 0);
    await wait(200);
    return true;
  }

  // 作品列表（Speaking / 录音题每交一次就多一条）——用来判断“这一节已经交过了”。
  // 平台只允许交一次作业，重复录音只会多出几个 0 分的作品。
  // 列表末尾那条“录音n”是空模板（没有 data-audiofile），不能算一次提交。
  function existingSubmissions() {
    return [...document.querySelectorAll(".xcontainer_audio_item")].filter((element) => {
      const icon = element.querySelector("[data-audiofile]");
      if (icon && (icon.getAttribute("data-audiofile") || "").trim()) return true;
      return /^作品\s*\d/.test(textOf(element.querySelector(".my_audio_name")));
    }).length;
  }

  // 合成一段语音，返回可以直接喂给 MediaStreamDestination 的源。
  async function synthesize(settings, text) {
    const speech = await request("tts", {
      text,
      voice: settings.tts_voice || "",
      output_format: settings.tts_format || "mp3",
    });
    if (!speech || !speech.audio_base64) {
      log("语音合成没有返回音频。", "error");
      return null;
    }
    const binary = atob(speech.audio_base64);
    const bytes = new Uint8Array(binary.length);
    for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!AudioContextClass) {
      log("浏览器不支持 AudioContext，无法合成录音输入。", "error");
      return null;
    }
    const context = new AudioContextClass();
    let buffer;
    try {
      buffer = await context.decodeAudioData(bytes.buffer.slice(0));
    } catch (error) {
      log(`语音解码失败：${error.message || error}`, "error");
      return null;
    }
    return { context, buffer };
  }

  // 平台录音器跑在顶层页面（welearn.sflep.com/Script/recorder/recorder.js），
  // 用的是旧版 navigator.getUserMedia 回调接口，所以两层窗口都要换成合成音频流。
  function installVirtualMic(stream) {
    const targets = [window];
    try {
      if (window.top && window.top !== window) targets.push(window.top);
    } catch (_) {
      // 跨域时只能改本帧。
    }
    for (const target of targets) {
      try {
        const nav = target.navigator;
        const factory = function (constraints, onSuccess, onError) {
          try {
            if (typeof onSuccess === "function") onSuccess(stream);
          } catch (error) {
            if (typeof onError === "function") onError(error);
            return Promise.reject(error);
          }
          return Promise.resolve(stream);
        };
        nav.getUserMedia = factory;
        nav.webkitGetUserMedia = factory;
        nav.mozGetUserMedia = factory;
        if (nav.mediaDevices) nav.mediaDevices.getUserMedia = async () => stream;
      } catch (_) {
        // 只读环境忽略。
      }
    }
  }

  // 点一次录音 → 边播合成音频边录 → 再点一次结束。返回录音时长（秒）。
  async function recordWithSpeech(record, settings, text) {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      log("浏览器没有可用的麦克风接口。", "warn");
      return 0;
    }
    const speech = await synthesize(settings, text);
    if (!speech) return 0;
    const { context, buffer } = speech;
    const destination = context.createMediaStreamDestination();
    const source = context.createBufferSource();
    source.buffer = buffer;
    source.connect(destination);
    source.connect(context.destination);
    installVirtualMic(destination.stream);
    clickChoice(record);
    await wait(700);
    source.start();
    await wait(Math.min(60000, buffer.duration * 1000 + 400));
    try {
      source.stop();
    } catch (_) {
      // Already stopped.
    }
    await wait(300);
    clickChoice(record);
    await wait(1200);
    return buffer.duration;
  }

  // Reading Aloud：每句一个 data-controltype="record"，带 data-script 原文。
  function readingAloudItems() {
    return [...document.querySelectorAll('div[data-controltype="record"][data-script]')]
      .filter((element) => visible(element))
      .map((element) => ({
        element,
        script: (element.getAttribute("data-script") || "").replace(/\s+/g, " ").trim(),
      }))
      .filter((item) => item.script.length > 3);
  }

  function attemptsLeft(element) {
    const remain = textOf(element.querySelector('[data-item="remain"]'));
    const match = /(\d+)\s*\/\s*(\d+)/.exec(remain);
    if (!match) return true;
    return Number(match[1]) < Number(match[2]);
  }

  function sentenceScore(element) {
    const row = element.closest(".lrreading");
    const node = row && row.querySelector(".score span");
    const value = textOf(node);
    return /^\d+(\.\d+)?$/.test(value) ? value : "";
  }

  async function answerReadingAloud(settings) {
    if (settings.auto_speak === false) return 0;
    const items = readingAloudItems();
    if (!items.length) return 0;
    if (items.every((item) => item.element.hasAttribute("data-recorded"))) {
      log("这一节的朗读都已经录过了，不再重复录音", "warn");
      return 0;
    }
    if (/请在\s*WE\s*Learn\s*APP/i.test(document.body.innerText || "")) {
      log("该朗读题要求用 WE Learn APP 录音，网页端无法完成。", "warn");
      return 0;
    }
    const limit = Math.max(1, Number(settings.max_questions) || 120);
    let done = 0;
    let index = 0;
    for (const item of items.slice(0, limit)) {
      if (!running) break;
      index += 1;
      if (!document.contains(item.element)) continue;
      if (!attemptsLeft(item.element)) {
        log(`第 ${index} 句机会已用完，跳过`, "info");
        continue;
      }
      const already = item.element.hasAttribute("data-recorded");
      const duration = await recordWithSpeech(item.element, settings, item.script);
      if (!duration) {
        log(`第 ${index} 句录音失败，跳过`, "warn");
        continue;
      }
      // 这一版课件把讯飞评分整段注释掉了（adlcontrols_app.js 里 “讯飞单词评估”
      // 都是 /* */），录完只会置 data-recorded 并显示回放，不产生分数。
      const state = await waitFor(() => {
        const score = sentenceScore(item.element);
        if (score && score !== "0") return { score };
        if (item.element.hasAttribute("data-recorded")) return { recorded: true };
        return null;
      }, 12000);
      if (!state) {
        log(`第 ${index} 句录制后平台没有确认，请手动检查`, "warn");
        continue;
      }
      done += 1;
      const suffix = state.score ? `（得分 ${state.score}）` : "";
      log(
        `第 ${index} 句已录好并上传${suffix}${already && state.recorded ? "（覆盖了上次录音）" : ""}`,
        "success"
      );
      setStatus(`已朗读 ${done}/${items.length} 句…`, "running");
      await wait(600);
    }
    return done;
  }

  async function answerSpeaking(settings) {
    if (settings.auto_speak === false) return 0;
    const beforeSubmissions = existingSubmissions();
    if (beforeSubmissions > 0) {
      // 这一节已经有作品了：只允许交一次，不再录音。
      return 0;
    }
    const record =
      document.querySelector('[data-xbindclick="record"], .record_voice') ||
      [...document.querySelectorAll("button, a, span")].find(
        (element) => visible(element) && /录制语音|开始录音/.test(textOf(element))
      );
    if (!record || !visible(record)) return 0;
    if (/请在\s*WE\s*Learn\s*APP/i.test(document.body.innerText || "")) {
      log("该口语题要求用 WE Learn APP 录音，网页端无法完成。", "warn");
      return 0;
    }
    const material = textOf(document.querySelector(".white_frame, .block_white") ||
      document.body).slice(0, 4000);
    let text = "";
    try {
      const answer = await request("answer", {
        agent_id: CLIENT_ID,
        url: location.href,
        question: {
          type: "short",
          stem: `请根据下面的口语任务写一段可以直接朗读的英文口语答案：\n${material}`,
          subjective: true,
        },
      });
      text = ((answer && answer.answers && answer.answers[0]) || "").trim();
    } catch (error) {
      log(
        `口语模型作答失败，改用备用口语稿：${error && error.message ? error.message : error}`,
        "warn"
      );
    }
    if (!text) {
      text =
        "Hello everyone. I would like to share my thoughts on this topic. " +
        "In my opinion, we should learn from people who work hard and never give up. " +
        "They inspire us to face difficulties bravely and keep trying to achieve our goals. Thank you.";
    }
    if (!text) return 0;
    const duration = await recordWithSpeech(record, settings, text);
    if (!duration) return 0;
    log(`开始朗读口语答案（约 ${Math.round(duration)} 秒）`, "info");
    // 新版 Speaking 页录音后由 xcontainer 异步上传并追加作品条目；如果上传
    // 还没返回就点“下节”，作品会丢。只有页面确实带作品列表时才等它出现。
    const hasSubmissionList = Boolean(
      document.querySelector('[data-xcontainer="audio"], .my_audio_content')
    );
    if (hasSubmissionList) {
      const uploaded = await waitFor(
        () => (existingSubmissions() > beforeSubmissions ? true : null),
        20000,
        300
      );
      if (!uploaded) {
        log("口语录音已结束，但作品列表还没有出现新录音，请手动检查上传结果。", "warn");
      } else {
        log("口语录音已完成并上传。", "success");
      }
    } else {
      await wait(300);
      log("口语录音已完成，请核对是否上传成功。", "success");
    }
    return 1;
  }

  // 写作题：真实课件把 textarea 和 Submit 放在 .writting_pageBox 弹窗里，
  // 必须点 .writing_create / .writing_edit 才会显示。先打开编辑器，再让模型
  // 按题目要求写完整段落（不套用“主观题压缩到 120 词”的改写，否则会低于
  // no less than 120 words 的要求）。
  function writingSampleText(element) {
    const root = element.closest('li[data-controltype="page"]') || activeCoursewareRoot();
    const sample = root.querySelector(".samplePageBox .samplecon") ||
      document.querySelector(".samplePageBox .samplecon");
    if (!sample) return "";
    const clone = sample.cloneNode(true);
    clone.querySelectorAll("h1, h2, h3, h4, h5, .sampleclose").forEach((node) => node.remove());
    return referenceText(clone);
  }

  async function fillWriting(settings) {
    const root = activeCoursewareRoot();
    const writings = [...root.querySelectorAll('[data-controltype="writing"]')].filter(
      (element) => !submittedControl(element)
    );
    if (!writings.length) return 0;
    const pending = writings.filter((element) => {
      const area = element.querySelector('textarea[data-itemtype="textarea"]');
      return Boolean(area && !area.disabled && !area.readOnly);
    });
    if (!pending.length) return 0;
    const areasVisible = pending.some((element) => {
      const area = element.querySelector('textarea[data-itemtype="textarea"]');
      return Boolean(area && visible(area));
    });
    if (!areasVisible) {
      // 页面刚加载时 jQuery 的 ready 回调可能还没给 .writing_create 绑上
      // 点击处理器；第一次点击无效时稍等再点一次，不能就此跳过整页。
      log("打开写作编辑框", "info");
      for (let attempt = 0; attempt < 2; attempt += 1) {
        const opener =
          [...document.querySelectorAll(".writing_create, .writing_edit")].find(visible) ||
          document.querySelector(".writing_create, .writing_edit");
        if (!opener) break;
        clickChoice(opener);
        const opened = await waitFor(
          () =>
            pending.some((element) => {
              const area = element.querySelector('textarea[data-itemtype="textarea"]');
              return Boolean(area && visible(area));
            })
              ? true
              : null,
          attempt === 0 ? 1500 : 4000,
          150
        );
        if (opened) break;
        await wait(900);
      }
      await wait(250);
    }
    const delay = Math.max(150, Number(settings.fill_interval_ms) || 600);
    let filled = 0;
    let asked = 0;
    for (const element of pending) {
      if (!running) break;
      const area = element.querySelector('textarea[data-itemtype="textarea"]');
      if (!area || !visible(area) || area.disabled || area.readOnly) continue;
      if (String(area.value || "").trim()) {
        filled += 1;
        continue;
      }
      const instructions = String(element.getAttribute("data-question") || "").trim();
      const fallbackText = textOf(
        element.closest(".writting_pageBox, .common_writing, article, .white_frame") ||
          element
      );
      const task = instructions || fallbackText;
      if (!task) continue;
      const minWordsMatch = /no less than\s+(\d+)\s+words?/i.exec(task);
      const minWords = minWordsMatch ? Number(minWordsMatch[1]) : 0;
      const sample = writingSampleText(element);
      let text = sample;
      let words = text.split(/\s+/).filter(Boolean).length;
      if (text) {
        log(`写作题使用课件范文（约 ${words} 词）`, "info");
      }
      const baseStem = [
        "请直接输出一篇完整的英语作文正文（不要标题、不要解释、不要引号）。",
        task,
        minWords ? `字数不少于 ${minWords} 词。` : "",
      ]
        .filter(Boolean)
        .join("\n");
      if (!text) {
        for (let attempt = 0; attempt < 2; attempt += 1) {
          let answer = null;
          try {
            answer = await request("answer", {
              agent_id: CLIENT_ID,
              url: location.href,
              question: {
                type: "short",
                stem:
                  attempt === 0
                    ? baseStem
                    : `${baseStem}\n上次作答只有 ${words} 词，未达到字数要求，请扩写到 ${minWords} 词以上，保持内容完整。`,
                material: "",
                subjective: false,
              },
            });
          } catch (error) {
            log(
              `写作模型作答失败，改用备用内容：${error && error.message ? error.message : error}`,
              "warn"
            );
            break;
          }
          text = String((answer && answer.answers && answer.answers[0]) || "").trim();
          words = text.split(/\s+/).filter(Boolean).length;
          asked += 1;
          if (!text || !minWords || words >= minWords) break;
          log(`作文只有 ${words} 词，少于要求的 ${minWords} 词，重试一次`, "warn");
        }
      }
      if (!text) {
        text = reflectionFallbackAnswer(task);
        words = text.split(/\s+/).filter(Boolean).length;
      }
      if (!text) continue;
      area.focus();
      setNativeValue(area, text);
      fireInput(area);
      filled += 1;
      log(`写作题已填写（约 ${words} 词）`, "success");
      await wait(delay);
    }
    metrics.questionsAnswered += asked;
    return filled;
  }

  function partTabs() {
    const direct = [...document.querySelectorAll("ul.unit_test_titbox > li")].filter(
      (element) => /^Part\s+[IVX]+$/i.test(textOf(element)) && visible(element)
    );
    if (direct.length > 1) return direct;
    return [...document.querySelectorAll("li")].filter(
      (element) => /^Part\s+[IVX]+$/i.test(textOf(element)) && visible(element)
    );
  }

  async function fillAi(settings) {
    if (pageAlreadySubmitted()) {
      log("本页题目已经提交过，跳过作答并继续下一节", "info");
      setStatus("本页题目已经提交过，跳过。", "waiting");
      lastPageContentOnly = true;
      markHandled(pageKey());
      if (settings.auto_advance !== false) {
        if (await advanceNext(settings)) {
          setStatus("本页已提交，已进入下一节。", "waiting");
        } else {
          await backToCatalog(settings);
          setStatus("本页已提交，正在返回课程目录…", "waiting");
        }
      }
      lastAdvanceHandled = true;
      return;
    }
    if (!aiPartGuard) {
      const parts = partTabs();
      if (parts.length > 1) {
        aiPartGuard = true;
        let total = 0;
        try {
          for (let index = 0; index < parts.length; index += 1) {
            if (!running) break;
            // 课件的标签页可能在作答后重渲染，所以每一步都重新查找，不能
            // 拿着循环开始时的旧节点去点（旧节点已经不在文档里，点了没反应）。
            const tab = partTabs()[index];
            if (!tab) break;
            if (!tab.classList.contains("cur")) {
              clickChoice(tab.querySelector("a") || tab);
              await waitFor(() => {
                const current = partTabs()[index];
                return current && current.classList.contains("cur") ? current : null;
              }, 4000);
              await wait(350);
            }
            total += await fillAi(settings);
          }
        } finally {
          aiPartGuard = false;
        }
        if (total) {
          setStatus(`已填写 ${total} 处，请核对后手动提交。`, "waiting");
          log(`分部分填写完成：${total} 处`, "success");
        }
        return;
      }
    }
    const resultPanel = document.querySelector(".testresult");
    if (resultPanel && visible(resultPanel)) {
      const resultText = textOf(resultPanel);
      const total = Number(textOf(resultPanel.querySelector("#___examQuestionCount"))) || 0;
      // 其他页面（如“操练”）里也常有一个 0/0 的空结果面板，不能一看到
      // .testresult 就当成结果页，否则会跳过这一页剩下的题。
      if (total > 0 || /[1-9]\d*\s*\/\s*[1-9]\d*/.test(resultText)) {
        setStatus("当前页是结果页，不再改动答案。", "waiting");
        return;
      }
    }
    const submittedCount = existingSubmissions();
    if (submittedCount > 0) {
      // 平台只允许交一次：作品列表已经有内容就当作已提交，绝不再录一遍。
      const otherWork = Boolean(
        aiChoiceQuestions().length ||
          aiBlankGroups().length ||
          [...document.querySelectorAll("textarea")].some(visible) ||
          [...document.querySelectorAll(".matching_subject")].some(visible)
      );
      if (!otherWork) {
        log(`本节已有 ${submittedCount} 个作品，视为已提交，不再重复录音`, "warn");
        setStatus(`本节已提交过（${submittedCount} 个作品），不再重复提交。`, "waiting");
        // 这页确实没有新东西可做，记进“已处理”，避免目录反复送进来。
        lastPageContentOnly = true;
        markHandled(pageKey());
        if (settings.auto_advance !== false && (await advanceNext(settings))) {
          setStatus("本节已提交过，已进入下一节。", "waiting");
        } else if (settings.auto_advance !== false) {
          await backToCatalog(settings);
          setStatus("本节已提交过，正在返回课程目录…", "waiting");
        }
        // 这页就是没有新东西可做，避免 run() 再报“无法填写”。
        lastAdvanceHandled = true;
        return;
      }
    }
    if (!allowGeneric) {
      setStatus("已关闭模型作答，未填写 AI 课件。", "waiting");
      return;
    }
    function hasFillableQuestions() {
      const root = activeCoursewareRoot();
      const embeddedFields = [
        ...root.querySelectorAll(
          'input[data-itemtype="input"][data-solution], ' +
            'textarea[data-itemtype="textarea"][data-solution]'
        ),
      ].some(
        (field) =>
          visible(field) &&
          !field.closest("[data-submitted], [data-choosebox]") &&
          !field.closest('[data-controltype="writing"]')
      );
      const writing = [...root.querySelectorAll('[data-controltype="writing"]')].some(
        (element) => !submittedControl(element)
      );
      return Boolean(
        aiChoiceQuestions().length ||
          aiBlankGroups().length ||
          [...document.querySelectorAll("textarea")].some(visible) ||
          embeddedFields ||
          writing ||
          [...document.querySelectorAll(".matching_subject")].some(visible) ||
          chooseBoxItems().length ||
          [...document.querySelectorAll('[data-xbindclick="record"], .record_voice')].some(
            visible
          ) ||
          readingAloudItems().length
      );
    }

    if (!aiPartGuard && !hasFillableQuestions()) {
      // Word lists, reading pages and videos without questions have no
      // controls.  Give the courseware a moment to render, then skip the
      // page instead of reporting "no question".
      await wait(1500);
      if (!hasFillableQuestions()) {
        lastPageContentOnly = true;
        // 先记“已处理”再点“下节”：点完页面就卸载了，返回 run() 之后再记已经来不及。
        markHandled(pageKey());
        if (await advanceNext(settings)) {
          setStatus("当前页没有题目，已自动进入下一节。", "waiting");
          log("内容页，已自动进入下一节", "info");
        } else {
          setStatus("当前页没有题目，已跳过。", "waiting");
          log("内容页，没有需要填写的题目", "info");
        }
        lastAdvanceHandled = true;
        return;
      }
    }

    let filled = 0;
    let asked = 0;
    const limit = Math.max(1, Number(settings.max_questions) || 120);
    const delay = Math.max(150, Number(settings.fill_interval_ms) || 600);
    filled += await fillEmbeddedAnswers(settings);
    const needsTranscript = Boolean(
      aiChoiceQuestions().some((item) => !item.correct.length) ||
        aiBlankGroups().length ||
        [...document.querySelectorAll("textarea")].some(
          (area) =>
            visible(area) &&
            !area.closest(
              '[data-controltype="writing"], [data-choosebox], [data-submitted]'
            ) &&
            !String(area.value || "").trim()
        )
    );
    const transcript = needsTranscript ? await pageTranscript(settings) : "";

    const choiceCount = Math.min(aiChoiceQuestions().length, limit);
    for (let order = 0; order < choiceCount; order += 1) {
      if (!running) break;
      // The courseware may re-render the option list after every answer, so
      // fetch the current element instead of holding stale references.
      const item = aiChoiceQuestions()[order];
      if (!item) break;
      const multiple = /multichoice/i.test(item.element.getAttribute("data-controltype") || "");
      if (item.correct.length) {
        const current = aiChoiceQuestions()[order];
        if (current) {
          if (multiple) {
            current.options.forEach((option, index) => {
              const want = item.correct.includes(index);
              const selected = option.hasAttribute("data-choiced");
              if (want !== selected) {
                clickChoice(option);
              }
            });
          } else {
            const target = current.options[item.correct[0]];
            if (target && !target.hasAttribute("data-choiced")) {
              clickChoice(target);
            }
          }
          filled += 1;
        }
        await wait(delay);
        continue;
      }
      const judge =
        !multiple && item.choices.length === 2 && item.choices.every((text) => /^[TF]$/i.test(text.trim()));
      const options = item.choices.map((text, index) => ({
        key: String.fromCharCode(65 + index),
        text: text.slice(0, 800),
      }));
      const answer = await request("answer", {
        agent_id: CLIENT_ID,
        url: location.href,
        question: {
          type: multiple ? "multiple" : judge ? "judge" : "single",
          stem: item.stem.slice(0, 3000),
          options,
          material: transcript.slice(0, 12000),
        },
      });
      const keys = (answer && answer.answers) || [];
      const current = aiChoiceQuestions()[order];
      for (const key of keys) {
        const index = optionIndex(key, item.options.length - 1);
        const target = current && current.options[index];
        if (target) {
          clickChoice(target);
          filled += 1;
        }
      }
      asked += 1;
      await wait(delay);
    }

    for (const group of aiBlankGroups().slice(0, limit)) {
      if (!running) break;
      const material = [
        transcript ? `听力材料：\n${transcript}` : "",
        group.wordBank ? `词库（优先使用，必要时改变词形）：\n${group.wordBank}` : "",
      ]
        .filter(Boolean)
        .join("\n\n")
        .slice(0, 12000);
      const answer = await request("answer", {
        agent_id: CLIENT_ID,
        url: location.href,
        question: {
          type: "fill",
          stem: group.text.slice(0, 6000),
          blanks: group.fields.length,
          material,
        },
      });
      const raw = Array.isArray(answer && answer.answers) ? answer.answers : [];
      const values = raw.map(normalizeFillValue);
      // A short/long answer array cannot be aligned to the page blanks;
      // filling it would shift every subsequent word into the wrong blank.
      const direct = settings.fill_direct === true;
      if (values.length !== group.fields.length) {
        if (!direct) {
          log(
            `填空答案数量不匹配（模型 ${values.length} 个，页面 ${group.fields.length} 个），跳过本组`,
            "warn"
          );
          asked += 1;
          continue;
        }
        log(
          `填空答案数量不匹配（模型 ${values.length} 个，页面 ${group.fields.length} 个），按“直接填写”模式写入`,
          "warn"
        );
      }
      if (values.some((value) => !value)) {
        if (!direct) {
          log("填空答案有空值，跳过本组以免填错", "warn");
          asked += 1;
          continue;
        }
        log("填空答案有空值，按“直接填写”模式只写入非空答案", "warn");
      }
      const bank = wordBankMap(group.wordBank);
      const resolved = values.map((value) => {
        if (!bank.size) return value;
        const exact = bank.get(value.toLowerCase());
        if (exact) return exact;
        const stem = value.toLowerCase();
        const candidate = [...bank.entries()].find(
          ([key]) => key.startsWith(stem) || stem.startsWith(key)
        );
        return candidate ? candidate[1] : value;
      });
      group.fields.forEach((field, index) => {
        const value = resolved[index];
        if (!value) return;
        field.focus();
        field.value = value;
        fireInput(field);
        filled += 1;
      });
      asked += 1;
      await wait(delay);
    }

    filled += await answerChooseBoxes(settings);
    filled += await answerMatching();

    const areaGroups = new Map();
    for (const area of [...document.querySelectorAll("textarea")].filter(visible)) {
      if (area.closest("[data-choosebox]")) continue;
      if (area.closest('[data-controltype="writing"]')) continue;
      if (area.disabled || area.readOnly || submittedControl(area)) continue;
      if (String(area.value || "").trim()) continue;
      const container =
        area.closest(".subjective, .block_white, .white_frame, .exer_bg") || area.parentElement;
      if (!container) continue;
      if (!areaGroups.has(container)) areaGroups.set(container, []);
      areaGroups.get(container).push(area);
    }
    for (const [container, areas] of [...areaGroups.entries()].slice(0, limit)) {
      if (!running) break;
      if (container.querySelector("[data-submitted]")) continue;
      const pending = areas.filter((area) => !String(area.value || "").trim());
      if (!pending.length) continue;
      const isOpenEnded = (area) => {
        const wrapper = area.closest('[data-controltype="fillinglong"]');
        if (!wrapper) return false;
        const result = wrapper.querySelector('[data-itemtype="result"]');
        return Boolean(result && /answers?\s+may\s+vary/i.test(textOf(result)));
      };
      const hasOpenEnded = pending.some(isOpenEnded);
      const stem = textWithBlanks(container).slice(0, 6000);
      if (stem.length < 10 && !hasOpenEnded) continue;
      let values = [];
      if (stem.length >= 10) {
        try {
          const answer = await request("answer", {
            agent_id: CLIENT_ID,
            url: location.href,
            question: {
              type: "fill",
              stem,
              blanks: pending.length,
              material: [
                transcript,
                textOf(activeCoursewareRoot()).slice(0, 12000),
              ]
                .filter(Boolean)
                .join("\n\n")
                .slice(0, 12000),
              subjective: true,
            },
          });
          values = (answer && answer.answers) || [];
          asked += 1;
        } catch (error) {
          if (!hasOpenEnded) throw error;
          log(
            `开放题模型作答失败，改用备用回答：${error && error.message ? error.message : error}`,
            "warn"
          );
        }
      }
      pending.forEach((area, index) => {
        let value = values[index];
        if ((value === undefined || !String(value).trim()) && isOpenEnded(area)) {
          const wrapper = area.closest('[data-controltype="fillinglong"]');
          value = reflectionFallbackAnswer(textOf(wrapper.parentElement || wrapper));
        }
        if (value === undefined || !String(value).trim()) return;
        area.focus();
        setNativeValue(area, value);
        fireInput(area);
        filled += 1;
      });
      await wait(delay);
    }

    filled += await fillWriting(settings);
    filled += await answerSpeaking(settings);
    filled += await answerReadingAloud(settings);

    metrics.filled += filled;
    metrics.questionsAnswered += asked;
    if (filled) {
      setStatus(`已填写 ${filled} 处，请核对后手动提交。`, "waiting");
      log(`AI 课件已填写 ${filled} 处`, "success");
    } else {
      setStatus("没有找到可填写的题目，或模型没有给出答案。", "waiting");
    }
  }

  async function fillExam(settings) {
    const items = examItems();
    if (!items.length) {
      setStatus("未找到可处理的题目。", "waiting");
      return;
    }
    setStatus(`发现 ${items.length} 道题，正在请求模型作答…`, "running");
    let filled = 0;
    const limit = Math.max(1, Number(settings.max_questions) || 120);
    for (const item of items.slice(0, limit)) {
      if (!running) break;
      const inputs = [...item.querySelectorAll('input[type="radio"], input[type="checkbox"]')].filter(visible);
      const textareas = [...item.querySelectorAll("textarea")].filter(visible);
      const textInputs = [...item.querySelectorAll('input[type="text"]')].filter(visible);
      const text = textOf(item).slice(0, 5000);
      if (inputs.length) {
        const multiple = inputs.some((input) => input.type === "checkbox");
        const options = inputs.map((input, index) => ({
          key: String.fromCharCode(65 + index),
          text: optionLabel(input, index),
        }));
        const answer = await request("answer", {
          agent_id: CLIENT_ID,
          url: location.href,
          question: {
            type: multiple ? "multiple" : "single",
            stem: stripOptionText(text, options.map((item) => item.text)).slice(0, 3000),
            options,
          },
        });
        const keys = (answer && answer.answers) || [];
        for (const key of keys) {
          const index = optionIndex(key, inputs.length - 1);
          if (inputs[index]) {
            clickChoice(inputs[index]);
            filled += 1;
          }
        }
        metrics.questionsAnswered += 1;
      } else if (textareas.length || textInputs.length) {
        const answer = await request("answer", {
          agent_id: CLIENT_ID,
          url: location.href,
          question: { type: "short", stem: text.slice(0, 3000), subjective: true },
        });
        const value = (answer && answer.answers && answer.answers[0]) || "";
        const target = textareas[0] || textInputs[0];
        if (target && value) {
          target.focus();
          target.value = value;
          fireInput(target);
          filled += 1;
          metrics.questionsAnswered += 1;
        }
      }
      await wait(Math.max(150, Number(settings.fill_interval_ms) || 600));
    }
    metrics.filled += filled;
    if (filled) {
      setStatus(`已填写 ${filled} 处，请核对后手动提交。`, "waiting");
      log(`测试页已填写 ${filled} 处`, "success");
    } else {
      setStatus("模型没有给出可用答案，请手动核对。", "waiting");
    }
  }

  function optionLabel(input, index) {
    const label = input.closest("label") || (input.id && document.querySelector(`label[for="${input.id}"]`));
    if (label) return textOf(label).slice(0, 800);
    const parent = input.parentElement;
    return textOf(parent).replace(/^[A-Za-z][.、)]\s*/, "").slice(0, 800) ||
      `选项 ${String.fromCharCode(65 + index)}`;
  }

  function stripOptionText(text, options) {
    let result = text;
    for (const option of options) {
      if (option) result = result.split(option).join(" ");
    }
    return result.replace(/\s+/g, " ").trim();
  }

  // -- orchestration ------------------------------------------------------
  function signature() {
    return `${location.href}|${document.querySelectorAll("et-choice,et-blank,et-tof").length}`;
  }

  function submitControl() {
    // 课件真实的提交控件是 <a class="cmd cmd_submit" data-controltype="submit">，
    // 先把这类精确目标排在前面，避免误点搜索框/其它 input[type=submit]。
    const selectors = [
      'a.cmd_submit[data-controltype="submit"]',
      'a.cmd_submit',
      ".cmd.cmd_submit",
      '[data-controltype="submit"]',
      "#spSubmit",
      'input[type="submit"]',
      'button[type="submit"]',
      ".cmd_submit",
      '[data-role="submit"]',
      'button[class*="submit"], input[class*="submit"], a[class*="submit"]',
      'button[id*="submit"], a[id*="submit"]',
    ];
    for (const selector of selectors) {
      const element = [...document.querySelectorAll(selector)].find(
        (item) => visible(item) && !item.disabled
      );
      if (element) return element;
    }
    const labelled = [...document.querySelectorAll('button, a, input[type="button"], .cmd, [data-controltype]')]
      .find((element) => {
        if (!visible(element) || element.disabled) return false;
        return /^(提交|交卷|提交答案|提交作业|submit)$/i.test(textOf(element));
      });
    if (labelled) return labelled;
    // AI 课件把动作画成 <div>/<span>：只在确属叶子节点时接受，避免点到容器。
    return [...document.querySelectorAll("div, span, li")]
      .find(
        (element) =>
          element.children.length === 0 &&
          visible(element) &&
          /^(提交|交卷|提交答案|提交作业)$/.test(textOf(element))
      );
  }

  function confirmScopes() {
    const scopes = [...document.querySelectorAll(
      ".layui-layer, .layui-layer-btn, [role='dialog'], [class*='dialog'], [class*='confirm'], [class*='modal'], .cmdbox"
    )].filter(visible);
    return scopes.length ? scopes : [document.body];
  }

  function confirmControl(exclude) {
    for (const root of confirmScopes()) {
      if (!root) continue;
      const found = [...root.querySelectorAll('a, button, input[type="button"], [role="button"], .cmd')]
        .filter((element) => element !== exclude && visible(element) && !element.disabled)
        .find((element) =>
          /^(确定|确认|继续提交|确认提交|提交|继续|是|好|OK|Yes)$/i.test(textOf(element))
        );
      if (found) return found;
    }
    return null;
  }

  function submittedNow(button) {
    // 课件的提交回调会给控件加 data-submitted，并渲染一条 data-model="已提交…" 的记录；
    // 这两个信号比正文文字可靠。
    if (document.querySelector("[data-submitted]")) return true;
    // 注意 data-model 只是模板文本：写作页的 submitinfo 模板一直写着
    // “您已提交[SubmitCount]次”，但实际正文还是“尚未提交。”；必须看渲染后文字。
    if (
      [...document.querySelectorAll('[data-model*="已提交"]')].some(
        (element) =>
          visible(element) &&
          /已提交|提交成功|提交完成/.test(textOf(element))
      )
    ) {
      return true;
    }
    const text = String(document.body ? document.body.innerText : "");
    if (/已提交|提交成功|提交完成|你的答案已提交/.test(text)) return true;
    if (!button) return false;
    if (!document.contains(button)) return true;
    if (!visible(button) || button.disabled) return true;
    return /已提交|submitted|disabled/i.test(`${textOf(button)} ${String(button.className || "")}`);
  }

  function refusalDialog() {
    // 课件会先做 submitcheck：不满足条件时不弹确认框，而是直接提示
    // “还有 N 题未完成，请全部完成再提交！”。旧代码把它当成“已提交”。
    for (const root of confirmScopes()) {
      if (!root) continue;
      const text = textOf(root);
      if (!text || !/未完成|未作答|请全部完成|还有\s*\d+\s*题/.test(text)) continue;
      return { root, text: text.replace(/\s+/g, " ").slice(0, 80) };
    }
    return null;
  }

  function closeDialog(root) {
    if (!root) return false;
    const closer = [...root.querySelectorAll("a, button")]
      .filter((element) => visible(element))
      .find((element) => /^(取消|关闭|知道了|确定|OK)$/i.test(textOf(element)))
      || root.querySelector(".layui-layer-close");
    if (closer) clickChoice(closer);
    return Boolean(closer);
  }

  async function autoSubmit(settings) {
    if (!settings.auto_submit) return false;
    const current = signature();
    if (submitAttempts.has(`${current}|done`)) return true;
    const button = submitControl();
    if (!button) {
      log("自动提交已开启，但当前页没有找到提交按钮。", "warn");
      return false;
    }
    if (submitAttempts.has(`${current}|clicked`)) {
      // 同一页已经点过提交，不再重复点，只回报状态。
      return false;
    }
    submitAttempts.add(`${current}|clicked`);
    // 新版课件的提交控件带 data-controltype="submit"，提交后一定会加
    // data-submitted / 隐藏提交按钮；“严格”等这个信号，避免操作尚未结束就跳走。
    const strict = Boolean(
      (button.matches && button.matches('[data-controltype="submit"]')) ||
        activeCoursewareRoot().querySelector('[data-controltype="submit"]')
    );
    log("自动提交：点击提交按钮", "warn");
    clickChoice(button);
    // 点完之后可能弹确认框，也可能直接弹“还有 N 题未完成”的拒绝提示，
    // 或者页面直接出现“已提交”状态；在同一个轮询里一起盯，不再先干等
    // 6 秒确认框、再干等 5 秒拒绝提示。
    let confirmClicked = false;
    let fallbackSince = 0;
    const deadline = Date.now() + (strict ? 12000 : 3500);
    while (Date.now() < deadline) {
      await wait(150);
      const refusal = refusalDialog();
      if (refusal) {
        closeDialog(refusal.root);
        submitAttempts.add(`${current}|refused`);
        log(`平台拒绝提交：${refusal.text}`, "warn");
        setStatus(`提交被拒绝：${refusal.text}`, "waiting");
        return false;
      }
      if (submittedNow(button)) {
        submitAttempts.add(`${current}|done`);
        log("已自动提交", "success");
        return true;
      }
      if (!confirmClicked) {
        const confirm = confirmControl(button);
        if (confirm) {
          confirmClicked = true;
          log(`自动提交：点击确认“${textOf(confirm).slice(0, 8)}”`, "info");
          clickChoice(confirm);
          if (!strict) fallbackSince = Date.now();
          continue;
        }
      }
      if (!strict) {
        // 旧版/自造的普通页面没有 data-submitted 标记，点完且没有拒绝/确认
        // 弹窗后短暂等一下即视为已提交（与旧测试的 click 计数器约定一致）。
        if (!fallbackSince) fallbackSince = Date.now();
        if (Date.now() - fallbackSince > 700) {
          submitAttempts.add(`${current}|done`);
          log("已自动提交", "success");
          return true;
        }
      }
    }
    if (!strict && !refusalDialog()) {
      submitAttempts.add(`${current}|done`);
      log("已自动提交", "success");
      return true;
    }
    log("点了提交，但页面没有变成“已提交”状态：可能还有题没作答，或确认框没弹出来。", "warn");
    setStatus("自动提交可能没有生效，已停在当前页，请手动确认。", "waiting");
    return false;
  }

  async function advanceNext(settings) {
    if (settings.auto_advance === false) return false;
    let next = null;
    for (let attempt = 0; attempt < 12 && !next; attempt += 1) {
      await wait(attempt === 0 ? 1200 : 400);
      next =
        [...document.querySelectorAll(".nextcmd")].find(visible) ||
        [...document.querySelectorAll("div, a, span, button")].find(
          (element) =>
            visible(element) && /^(下节|下一节|Next)$/i.test(textOf(element))
        );
    }
    if (!next) {
      log("自动提交后没有找到“下节”按钮，停留在当前页。", "warn");
      return false;
    }
    log("进入下一节", "info");
    const before = `${location.href}|${pageKey()}`;
    clickChoice(next);
    const moved = await waitFor(
      () => (`${location.href}|${pageKey()}` !== before ? true : null),
      4000,
      250
    );
    const confirm = [...document.querySelectorAll("button, a, [role='button'], .layui-layer-btn a")]
      .filter((element) => visible(element))
      .find((element) => /^(确定|确认|是|好|OK|Yes)$/i.test(textOf(element)));
    if (confirm) {
      clickChoice(confirm);
      await wait(1000);
    }
    if (!moved) {
      // 点了“下节”页面没动（课件已经交过、底栏被隐藏、或这一节就是最后一页）。
      // 旧代码照样返回 true，整轮流程就停在原地；这里如实返回 false，让调用方
      // 回课程目录换下一个任务。
      log("点了“下节”，但页面没有变化", "warn");
      return false;
    }
    return true;
  }

  // “下节”走到底以后不会自己回目录，整轮任务就停在那里。这里点课件底栏的
  // “返回”（gobackcmd），让外层 StudyCourse 页回到课程目录，目录页再进入
  // 下一个未完成任务，这样“开始一次”才能一路做完整门课。
  // 课件地址里没有 cid（只有 m-1-1-xx），要从外层 StudyCourse 的 URL 取；
  // 在 iframe 里读不到父页面的地址（跨源），但 document.referrer 就是父页面。
  function courseId() {
    for (const value of [location.href, document.referrer || ""]) {
      const match = /[?&]cid=(\d+)/.exec(value);
      if (match) return match[1];
    }
    return "";
  }

  async function backToCatalog(settings) {
    if (settings && settings.auto_advance === false) return false;
    const before = location.href;
    // “返回”在底栏被隐藏时也要能点：它上面绑的是课件的返回逻辑，jQuery
    // trigger 对隐藏元素同样会触发。
    const back =
      [...document.querySelectorAll(".gobackcmd")].find(visible) ||
      document.querySelector(".gobackcmd") ||
      [...document.querySelectorAll("div, a, span, button")].find(
        (element) => visible(element) && /^(返回|回目录|课程目录|Back)$/i.test(textOf(element))
      );
    if (back) {
      log("回到课程目录，继续下一个未完成任务", "info");
      clickChoice(back);
      const moved = await waitFor(() => (location.href !== before ? true : null), 2500, 250);
      if (moved) return true;
      log("点了“返回”但没有离开当前页", "warn");
    }
    const cid = courseId();
    const target = cid
      ? `https://welearn.sflep.com/student/course_Info.aspx?cid=${cid}`
      : "";
    // iframe 里改 location 只能把目录页塞进这个 iframe，外层 StudyCourse 还停在
    // 旧地址；请模块用浏览器桥直接导航整个标签页。课件页自己不带 cid，读不到
    // 外层地址时让模块从浏览器标签页 URL 里找。
    log(cid ? "没有“返回”按钮，直接回到课程目录" : "读不到课程 cid，请模块按标签页地址回目录", "info");
    try {
      await request("navigate", cid ? { url: target } : { catalog: true }, 1);
    } catch (error) {
      log(`请求模块回目录失败：${error && error.message ? error.message : error}`, "warn");
      return false;
    }
    await wait(1500);
    return true;
  }

  async function run(settings) {
    // 面板开关改的是模块设置；轮询拿到的 settings 可能还是旧快照，这里以本地
    // 开关为准，避免面板勾上了、实际还在用旧值。
    settings = Object.assign({}, settings, {
      auto_submit: autoSubmitEnabled,
      fill_direct: directFillEnabled,
    });
    if (running) return;
    const page = detectPage();
    pageMode = page.kind;
    if (page.kind === "none" || page.kind === "solution") return;
    const current = signature();
    if (halted && current === lastSignature) return;
    const key = page.kind === "catalog" ? "" : pageKey();
    if (key && alreadyHandled(key)) {
      // 页面被平台踢回目录、又被播放器恢复成同一节之后重新加载：这一页
      // 本次已经做过，再来一遍就会多交一份作业，直接跳过。
      lastSignature = current;
      halted = true;
      setStatus(`本页本次已经处理过（${key}），跳过并继续下一节。`, "waiting");
      log("本页本次已经处理过，跳过，避免重复提交", "warn");
      // 以前这里直接 return，于是整轮流程停在“下节”链路上的某个已完成页面。
      // 现在继续往前推：先点“下节”，没有“下节”就回目录换下一个任务。
      skipStreak += 1;
      if (skipStreak > 8) {
        skipStreak = 0;
        setStatus("连续跳过多个已完成页面，已停在当前页。", "waiting");
        log("连续跳过多个已完成页面，暂停以免空转", "warn");
        return;
      }
      running = true;
      try {
        if (!(await advanceNext(settings))) await backToCatalog(settings);
      } catch (_) {
        await backToCatalog(settings);
      } finally {
        running = false;
      }
      return;
    }
    skipStreak = 0;
    lastSignature = current;
    halted = false;
    running = true;
    lastAdvanceHandled = false;
    lastPageContentOnly = false;
    const filledBefore = metrics.filled;
    log(`开始处理：${page.label}`, "info");
    try {
      if (page.kind !== "catalog" && key && !(await claimPage(key))) {
        // 另一个 frame 已经在填这一页，这里安静退出，避免重复调用模型/重复提交。
        // 同时进入一小段“静默期”：继续轮询会把租约从正在干活的那个 frame 抢走，
        // 那边再请求答案就会被判“没有控制权”，一页就白填了。
        passiveUntil = Date.now() + 60 * 1000;
        setStatus("这一页正在由另一个页面实例处理，跳过。", "waiting");
        log("这一页正被另一个页面实例处理，跳过重复作答", "info");
        return;
      }
      if (page.kind === "catalog") await runCatalog(settings);
      else if (page.kind === "et") await runEt(settings);
      else if (page.kind === "ai") await fillAi(settings);
      else if (page.kind === "exam") await fillExam(settings);
      else if (page.kind === "generic") await fillGeneric(settings);
      const filled = metrics.filled - filledBefore;
      // 内容页 / 已有作品的页面这轮没东西可做，也记进“已处理”，否则从目录
      // 返回来还会再进同一页来回空转。
      if (key && (filled > 0 || lastPageContentOnly)) markHandled(key);
      if (stoppedByUser) return;
      if (submitAttempts.has(`${current}|clicked`) && !submitAttempts.has(`${current}|done`)) {
        // 已经点过提交但没确认成功：不要在这种情况下跳下一节，否则答案白填。
        setStatus("提交结果还没确认，已停在当前页，请手动检查。", "waiting");
        return;
      }
      if (!lastAdvanceHandled && page.kind !== "catalog" && filled === 0) {
        if (await advanceNext(settings)) {
          setStatus("当前题无法填写，已跳到下一节。", "waiting");
          log("当前题无法填写，已跳到下一节", "warn");
        } else {
          setStatus("当前题无法填写，正在返回课程目录…", "waiting");
          log("当前题无法填写，且没有下一节，回目录继续", "warn");
          await backToCatalog(settings);
        }
        return;
      }
      if (stoppedByUser) return;
      if (filled > 0 && (await autoSubmit(settings))) {
        setStatus("已自动提交，准备进入下一节…", "waiting");
        if (await advanceNext(settings)) {
          setStatus("已自动提交并进入下一节。", "waiting");
        } else {
          // 最后一节没有“下节”：回目录，让目录页接着进入下一个未完成任务。
          setStatus("已自动提交，正在返回课程目录…", "waiting");
          await backToCatalog(settings);
        }
      } else if (filled > 0 && !submitControl()) {
        // 有题目但页面已经没有提交按钮：这一页之前已经交过了（例如重新点“开始”
        // 之后又走到它）。不能干停在这儿，继续往前推。
        setStatus("本页没有提交按钮（可能已提交过），继续下一节。", "waiting");
        log("本页没有提交按钮（可能已提交过），继续下一节", "info");
        if (!(await advanceNext(settings))) await backToCatalog(settings);
      }
    } catch (error) {
      if (stoppedByUser) return;
      metrics.errors += 1;
      let moved = false;
      try {
        moved = await advanceNext(settings);
      } catch (_) {
        moved = false;
      }
      if (moved) {
        setStatus("处理失败，已跳到下一节。", "waiting");
        log(`处理失败，已跳到下一节：${error.message || error}`, "warn");
      } else {
        setStatus(`处理失败：${error.message || error}`, "waiting");
        log(`处理失败：${error.message || error}`, "error");
      }
    } finally {
      running = false;
      halted = true;
      if (key) void releasePage(key);
    }
  }

  // -- panel --------------------------------------------------------------
  let panelCollapsed = store.get("panelCollapsed", false);

  function ensurePanel() {
    if (!shouldShowPanel()) return null;
    let host = document.getElementById(PANEL_ID);
    if (host) return host;
    host = document.createElement("div");
    host.id = PANEL_ID;
    host.innerHTML = `
      <div class="foc-head" data-role="head">
        <span class="foc-dot" data-role="dot"></span>
        <strong>llmFWL · WE Learn</strong>
        <button type="button" class="foc-collapse" data-role="collapse" title="折叠">—</button>
      </div>
      <div class="foc-body">
        <div class="foc-status" data-role="status">正在连接 llmFWL…</div>
        <div class="foc-metrics" data-role="metrics"></div>
        <div class="foc-logs" data-role="logs"></div>
        <div class="foc-actions">
          <button type="button" class="foc-start" data-role="start">开始</button>
          <button type="button" class="foc-stop" data-role="stop">停止</button>
        </div>
        <div class="foc-toggles">
          <label class="foc-auto"><input type="checkbox" data-role="auto-submit" /> 自动提交</label>
          <label class="foc-auto"><input type="checkbox" data-role="fill-direct" /> 直接生成</label>
        </div>
        <div class="foc-note">关闭“自动提交”时只回填答案、不点提交；开启后答完会直接提交。</div>
      </div>`;
    const style = document.createElement("style");
    style.id = `${PANEL_ID}-style`;
    style.textContent = `
      #${PANEL_ID}{all:initial;position:fixed;z-index:2147483647;right:14px;bottom:14px;width:300px;box-sizing:border-box;border:1px solid #cfd8e6;border-radius:12px;background:#fff;color:#172033;box-shadow:0 14px 40px rgba(20,35,70,.24);font:12px/1.45 system-ui,-apple-system,"Segoe UI","Noto Sans CJK SC",sans-serif;overflow:hidden;}
      #${PANEL_ID} *{box-sizing:border-box;}
      #${PANEL_ID} .foc-head{display:flex;align-items:center;gap:6px;padding:8px 10px;background:linear-gradient(180deg,#f7f9fd,#eef2f9);border-bottom:1px solid #e3e8f0;user-select:none;cursor:move;touch-action:none;}
      #${PANEL_ID} .foc-head strong{font-size:12px;white-space:nowrap;}
      #${PANEL_ID} .foc-dot{width:7px;height:7px;border-radius:50%;background:#98a2b3;flex:0 0 auto;}
      #${PANEL_ID} .foc-dot.on{background:#16a34a;}
      #${PANEL_ID} .foc-dot.wait{background:#d97706;}
      #${PANEL_ID} .foc-dot.bad{background:#dc2626;}
      #${PANEL_ID} .foc-collapse{margin-left:auto;border:0;background:transparent;color:#68748a;cursor:pointer;font-size:14px;line-height:1;padding:2px 4px;}
      #${PANEL_ID} .foc-body{padding:9px 10px 10px;max-height:calc(100vh - 96px);overflow-y:auto;}
      #${PANEL_ID}.collapsed .foc-body{display:none;}
      #${PANEL_ID} .foc-status{font-size:12px;color:#172033;min-height:18px;word-break:break-word;}
      #${PANEL_ID} .foc-metrics{margin-top:4px;color:#68748a;font-size:11px;}
      #${PANEL_ID} .foc-logs{margin-top:8px;max-height:120px;overflow:auto;display:grid;gap:3px;font-size:10px;}
      #${PANEL_ID} .foc-log-row{display:grid;grid-template-columns:52px minmax(0,1fr);gap:6px;color:#46536a;}
      #${PANEL_ID} .foc-log-time{color:#98a2b3;font-variant-numeric:tabular-nums;}
      #${PANEL_ID} .foc-log-message{overflow-wrap:anywhere;}
      #${PANEL_ID} .foc-log-row.error .foc-log-message{color:#dc2626;}
      #${PANEL_ID} .foc-log-row.success .foc-log-message{color:#15803d;}
      #${PANEL_ID} .foc-log-row.warn .foc-log-message{color:#b45309;}
      #${PANEL_ID} .foc-actions{display:flex;gap:6px;margin-top:8px;}
      #${PANEL_ID} button{font:inherit;border-radius:6px;cursor:pointer;padding:5px 9px;}
      #${PANEL_ID} .foc-start{border:1px solid #2f6fed;background:#2f6fed;color:#fff;}
      #${PANEL_ID} .foc-stop{border:1px solid #cfd8e6;background:#fff;color:#172033;}
      #${PANEL_ID} button:disabled{opacity:.45;cursor:not-allowed;}
      #${PANEL_ID} .foc-toggles{display:flex;flex-wrap:wrap;gap:2px 14px;margin-top:7px;}
      #${PANEL_ID} .foc-auto{display:inline-flex;align-items:center;gap:4px;font-size:11px;color:#334055;cursor:pointer;user-select:none;}
      #${PANEL_ID} .foc-auto input{width:13px;height:13px;margin:0;accent-color:#2f6fed;}
      #${PANEL_ID} .foc-note{margin-top:7px;color:#8a94a6;font-size:10px;line-height:1.4;}
      @media (prefers-color-scheme: dark){
        #${PANEL_ID}{background:#1a2130;color:#e7edf7;border-color:#3a4760;}
        #${PANEL_ID} .foc-head{background:#202838;border-color:#2b3548;}
        #${PANEL_ID} .foc-head strong,#${PANEL_ID} .foc-status{color:#e7edf7;}
        #${PANEL_ID} .foc-stop{background:#1a2130;color:#e7edf7;border-color:#3a4760;}
      }`;
    document.documentElement.appendChild(style);
    document.documentElement.appendChild(host);

    function clamp(value, min, max) {
      return Math.min(Math.max(value, min), Math.max(min, max));
    }

    function setPanelPosition(left, top) {
      const width = host.offsetWidth || 300;
      const height = host.offsetHeight || 200;
      host.style.left = `${clamp(left, 4, window.innerWidth - width - 4)}px`;
      host.style.top = `${clamp(top, 4, window.innerHeight - 40)}px`;
      host.style.right = "auto";
      host.style.bottom = "auto";
    }

    const savedPosition = store.get("panelPosition", null);
    if (
      savedPosition &&
      Number.isFinite(savedPosition.left) &&
      Number.isFinite(savedPosition.top)
    ) {
      setPanelPosition(savedPosition.left, savedPosition.top);
    }

    const head = host.querySelector('[data-role="head"]');
    let dragState = null;
    if (head) {
      head.addEventListener("pointerdown", (event) => {
        if (event.button !== 0 || event.target.closest("button")) return;
        const rect = host.getBoundingClientRect();
        dragState = {
          pointerId: event.pointerId,
          offsetX: event.clientX - rect.left,
          offsetY: event.clientY - rect.top,
        };
        setPanelPosition(rect.left, rect.top);
        try { head.setPointerCapture(event.pointerId); } catch (_) {}
        event.preventDefault();
      });
      head.addEventListener("pointermove", (event) => {
        if (!dragState || event.pointerId !== dragState.pointerId) return;
        setPanelPosition(
          event.clientX - dragState.offsetX,
          event.clientY - dragState.offsetY
        );
      });
      const finishDrag = (event) => {
        if (!dragState) return;
        if (event && event.pointerId !== dragState.pointerId) return;
        dragState = null;
        store.set("panelPosition", {
          left: Number.parseFloat(host.style.left) || 0,
          top: Number.parseFloat(host.style.top) || 0,
        });
      };
      head.addEventListener("pointerup", finishDrag);
      head.addEventListener("pointercancel", finishDrag);
      head.addEventListener("dblclick", (event) => {
        if (event.target.closest("button")) return;
        host.style.left = "";
        host.style.top = "";
        host.style.right = "14px";
        host.style.bottom = "14px";
        store.set("panelPosition", null);
      });
    }
    window.addEventListener("resize", () => {
      if (!host.style.left) return;
      setPanelPosition(
        Number.parseFloat(host.style.left) || 0,
        Number.parseFloat(host.style.top) || 0
      );
    });

    host.classList.toggle("collapsed", panelCollapsed);
    host.querySelector('[data-role="collapse"]').addEventListener("click", () => {
      panelCollapsed = !panelCollapsed;
      store.set("panelCollapsed", panelCollapsed);
      host.classList.toggle("collapsed", panelCollapsed);
    });
    const start = host.querySelector('[data-role="start"]');
    const stop = host.querySelector('[data-role="stop"]');
    start.addEventListener("click", async () => {
      start.disabled = true;
      halted = false;
      stoppedByUser = false;
      lastSignature = "";
      try {
        const result = await request("start", {});
        setStatus((result && result.message) || "已请求开始");
      } catch (error) {
        setStatus(`启动失败：${error.message || error}`, "bad");
      } finally {
        start.disabled = false;
      }
    });
    stop.addEventListener("click", async () => {
      stop.disabled = true;
      try {
        const result = await request("stop", {});
        await stopRun((result && result.message) || "已停止");
      } catch (error) {
        setStatus(`停止失败：${error.message || error}`, "bad");
      } finally {
        stop.disabled = false;
      }
    });
    const autoSubmit = host.querySelector('[data-role="auto-submit"]');
    if (autoSubmit) {
      autoSubmit.addEventListener("change", () => {
        const enabled = Boolean(autoSubmit.checked);
        autoSubmitEnabled = enabled;
        void request("set-option", { key: "auto_submit", value: enabled }, 1).catch((error) => {
          autoSubmitEnabled = !enabled;
          autoSubmit.checked = autoSubmitEnabled;
          log(`自动提交开关没有保存：${error.message || error}`, "error");
        });
        log(autoSubmitEnabled ? "已开启自动提交" : "已关闭自动提交", "warn");
      });
    }
    const directToggle = host.querySelector('[data-role="fill-direct"]');
    if (directToggle) {
      directToggle.addEventListener("change", () => {
        const enabled = Boolean(directToggle.checked);
        directFillEnabled = enabled;
        void request("set-option", { key: "fill_direct", value: enabled }, 1).catch((error) => {
          directFillEnabled = !enabled;
          directToggle.checked = directFillEnabled;
          log(`直接生成开关没有保存：${error.message || error}`, "error");
        });
        log(directFillEnabled ? "已开启直接生成" : "已关闭直接生成", "warn");
      });
    }
    renderPanel();
    return host;
  }

  function renderPanel() {
    const host = document.getElementById(PANEL_ID);
    if (!host) return;
    const dot = host.querySelector('[data-role="dot"]');
    const waiting = /提交|核对|停止/.test(status) && !running;
    dot.className = `foc-dot ${running ? "on" : waiting ? "wait" : ""}`;
    host.querySelector('[data-role="status"]').textContent = status;
    host.querySelector('[data-role="metrics"]').textContent =
      `已填写 ${metrics.filled} · 模型作答 ${metrics.questionsAnswered} · 错误 ${metrics.errors}`;
    const list = host.querySelector('[data-role="logs"]');
    list.replaceChildren();
    for (const entry of logs.slice(-8)) {
      const row = document.createElement("div");
      row.className = `foc-log-row ${entry.level || "info"}`;
      const time = document.createElement("span");
      time.className = "foc-log-time";
      time.textContent = entry.time;
      const message = document.createElement("span");
      message.className = "foc-log-message";
      message.textContent = entry.message;
      row.append(time, message);
      list.appendChild(row);
    }
    const start = host.querySelector('[data-role="start"]');
    const stop = host.querySelector('[data-role="stop"]');
    if (start) start.disabled = running;
    if (stop) stop.disabled = !running && !halted;
    const autoSubmitBox = host.querySelector('[data-role="auto-submit"]');
    if (autoSubmitBox) autoSubmitBox.checked = autoSubmitEnabled;
    const directBox = host.querySelector('[data-role="fill-direct"]');
    if (directBox) directBox.checked = directFillEnabled;
  }

  // -- poll loop ----------------------------------------------------------
  let polling = false;
  let lastRevision = null;

  async function pollController() {
    if (polling) return;
    // 静默期：本页已经有别的实例在填，别去抢租约。
    if (Date.now() < passiveUntil) return;
    polling = true;
    try {
      const page = detectPage();
      pageMode = page.kind;
      if (!document.getElementById(PANEL_ID) && shouldShowPanel()) ensurePanel();
      const response = await request("poll", {
        client_id: CLIENT_ID,
        url: location.href,
        title: document.title,
        frame: isTop ? "top" : "child",
        mode: page.kind,
        has_content: ["catalog", "et", "ai", "exam", "generic"].includes(page.kind),
        running,
        status,
        completed: metrics.filled,
      });
      if (!isTop) {
        // Child frames have no panel; keep their status fresh for the module.
      }
      if (response && typeof response.generic_fallback === "boolean") {
        allowGeneric = response.generic_fallback;
      }
      if (response && response.settings && typeof response.settings === "object") {
        settingsSnapshot = response.settings;
        autoSubmitEnabled = response.settings.auto_submit === true;
        directFillEnabled = response.settings.fill_direct === true;
        if (isTop) renderPanel();
      }
      if (response && typeof response.revision === "number") {
        // revision 只在开始/停止时递增：重新点“开始”才算新的一轮，清掉
        // “本页已处理过”的记忆；页面自己刷新不会改 revision。
        if (lastRevision !== null && response.active && response.revision > lastRevision) {
          await clearHandled();
          submitAttempts.clear();
          halted = false;
          lastSignature = "";
          stoppedByUser = false;
          passiveUntil = 0;
        }
        lastRevision = response.revision;
      }
      pollFailures = 0;
      if (!store.ok) {
        // 通道刚就绪：补读一次模块状态，否则“已处理过”的记忆会是空的。
        await store.load();
      } else if (store.dirty && response && response.lease) {
        // 上次写入被租约挡了，现在拿到租约了再存一次。
        await store.save();
      }
      if (response && response.desired_running) stoppedByUser = false;
      if (response && response.desired_running === false && running) {
        // The module asked us to stop (backend button, home page, ...).
        await stopRun("已停止");
      } else if (response && response.stopping && !running && !stoppedByUser) {
        await stopRun("已停止");
      }
      if (!running && /正在连接|等待 llmFWL/.test(status)) {
        status = response && response.active ? "已连接，等待页面任务" : "已连接，等待开始";
        renderPanel();
      }
      if (response && response.active && response.lease && !running && !stoppedByUser) {
        await run(response);
      }
    } catch (error) {
      pollFailures += 1;
      if (pollFailures >= 4 && running) {
        // The local service is gone (app closed/crashed); stop filling pages
        // nobody can control any more.
        await stopRun("已停止（本地服务已关闭）");
      }
      if (isTop) {
        status = "等待 llmFWL 连接…";
        renderPanel();
      }
    } finally {
      polling = false;
    }
  }

  async function boot() {
    await store.load();
    ensurePanel();
    if (!isTop) {
      try { document.documentElement.dataset.freeocsWelearnFrame = "1"; } catch (_) {}
    }
    void pollController();
    window.setInterval(pollController, 1500);
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) void pollController();
    });
    window.addEventListener("hashchange", () => {
      halted = false;
      answerDocCache.clear();
      void pollController();
    });
  }

  // 诊断入口：面板的“诊断/查题”按钮和排查脚本都从这里取，避免为了看一眼
  // 选择题/提交按钮长什么样而临时改代码。
  window.__WELEARN__ = {
    detectPage,
    submitControl,
    submittedNow,
    confirmControl,
    signature,
    state: () => ({ running, status, pageMode, metrics }),
    scoId,
    pageKey,
    pollOnce: () =>
      request("poll", {
        client_id: CLIENT_ID,
        url: location.href,
        title: document.title,
        frame: isTop ? "top" : "child",
        mode: detectPage().kind,
        has_content: ["catalog", "et", "ai", "exam", "generic"].includes(detectPage().kind),
        running,
        status,
        completed: metrics.filled,
      }).then((response) => ({
        active: response && response.active,
        lease: response && response.lease,
        revision: response && response.revision,
        status: response && response.status,
        message: response && response.settings ? "ok" : "no-settings",
      })),
    readingAloud: readingAloudItems,
    submittedCount: existingSubmissions,
    readSentence: async (index, options) => {
      const items = readingAloudItems();
      const item = items[Number(index) || 0];
      if (!item) return { ok: false, reason: "本页没有朗读句" };
      const settings = Object.assign(
        { auto_speak: true, tts_format: "mp3", tts_voice: "", max_questions: 120 },
        options || {}
      );
      const duration = await recordWithSpeech(item.element, settings, item.script);
      const score = duration ? await waitFor(() => sentenceScore(item.element), 15000) : "";
      return {
        ok: Boolean(duration),
        duration,
        score,
        script: item.script.slice(0, 60),
        remain: textOf(item.element.querySelector('[data-item="remain"]')),
      };
    },
    handled: () => ({
      pages: handledPages(),
      key: pageKey(),
      handled: alreadyHandled(pageKey()),
      loaded: store.loaded,
    }),
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => void boot(), { once: true });
  } else {
    void boot();
  }
})();
