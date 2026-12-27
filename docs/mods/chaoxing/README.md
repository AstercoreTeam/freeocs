# 学习通（超星）实现

学习通模块通过 llmFWL 浏览器扩展运行：页面 Agent 负责读取页面、播放视频、处理弹题和回填答案；Python 模块负责页面租约、跨子域状态与模型调用。

## 文件地图

```text
packages/src/chaoxing/
  manifest.json             模块声明、域名、页面 Agent、设置
  backend/module.py         租约、Agent 事件、模型作答、跨页状态
  web/page-agent.js         页面识别、视频/弹题、题目抽取与回填
  web/panel.js / panel.css  llmFWL 应用内状态面板
```

## 页面层级

### 新版课程页

`mooc2-ans.chaoxing.com/mooc2-ans/mycourse/stu?courseid=...&clazzid=...`

- 左侧为课程导航，右侧为章节列表；章节列表异步加载到同源 iframe（`/mooc2-ans/mycourse/studentcourse`）。
- Agent 会递归扫描同源 document（`allDocs()`），所以能从顶层读取 iframe 中的章节；刚打开时 iframe 可能还没加载完，会等待最多约 10 秒。
- 每个章节是 `div.chapter_item[id^="cur"]`，`onclick="toOld(courseId, chapterId, clazzId, 0)"`，点击后由 `toOld` 跳到 `mooc1` 的 `studentstudy`。
- 章节号在 `.catalog_sbar`（如 `1.2`），标题在 `title` 属性或 `.catalog_name`。
- 已完成章节带 `.catalog_state.icon_yiwanc`，提示文本“已完成”；未完成章节带 `.catalog_jindu` 和 `.knowledgeJobCount`。
- Agent 按 DOM 顺序取第一个未完成章节点击，不依赖具体课程 ID。

### 章节学习页

`mooc1.chaoxing.com/mycourse/studentstudy?chapterId=...`

- 顶层页面通过同源 `iframe#iframe` 加载 `knowledge/cards`。
- 任务卡、视频播放器通常位于更深一层的同源 iframe（`ananas/modules/video/index.html`）。
- 作业/测验链路为：`studentstudy` → `knowledge/cards` → `ananas/modules/work/index.html` → `work/doHomeWorkNew`。
- Agent 从顶层递归收集同源 document（默认 3 层），因此可以直接操作嵌套 iframe 中的 `video` 和题目。
- 底部 `#prevNextFocusNext`（文本“下一节”）用于推进章节。

### 作业/考试页

`.../work/doHomeWorkNew`、`.../exam/test/...`

- 题目容器：`.TiMu.newTiMu`（外层可能还有 `.singleQuesId`）。
- 题干：`.Zy_TItle`；题型在 `span.newZy_TItle` 中，形如 `【单选题】`、`【判断题】`、`【多选题】`。
- 选项：`ul.Zy_ulTop > li`；字母在 `span.num_option`（多选为 `num_option_dx`），选项文本在 `a.fl.after`。
- 选中态：`check_answer` / `check_answer_dx` 加在 `span.num_option` 上；隐藏的 `input#answer<qid>` 保存提交值。
- 点击目标优先选带 `onclick="addChoice(this)"` 的 `li`（点内部 `<a>` 可能被页面拦截）；如果点击后仍未选中，直接把选项 `data` 写入 `#answer<qid>` 并补上选中 class，保证能继续答题。
- 答案查看页判定：URL 含 `selectWorkQuestionYiPiYue`，或存在 `.newAnswerBx` 且没有可点击的 `li[onclick]`；命中后跳过，避免改已提交答案。
- 填空：容器内可见的 `input[type=text]`、`textarea`；主观题常为 UEditor iframe。
- 判断题没有字母时，Agent 按“对/错”两项映射为 A/B。

### 视频播放器与弹题

`ananas/modules/video/index.html`

- 使用 video.js 7.2.2，播放器会生成标准 `<video>` 元素，Agent 直接查找 `video`。
- **编解码限制**：llmFWL 默认内置 **Thorium 138**（带 H.264/AAC）。如果手动换回标准 Chromium 快照，`canPlayType` 对 H.264/AAC 都为空，学习通 MP4 视频会退回“请安装 Flash”；Flash 在 Chromium 157 已无法安装，改 UA 也不会补编解码器。
- 倍速：设置项 `playback_rate` 默认 **4×**（允许的最高倍速），支持 0.5–4×；`keep_playback_rate` 开启时，会覆盖 `video.playbackRate` 属性并每 2 秒校验，播放器改回别的倍速会被恢复。过高倍速可能不被学习通计入有效时长，可自行调低。
- 视频弹题容器为 `.ans-videoquiz`，选项为 `li.ans-videoquiz-opt`，内部是 `input[type=radio|checkbox]`，文本形如 `A、1260`。
- 提交按钮为 `a.ans-videoquiz-submit`（`#videoquiz-submitting`），初始 `display:none`，选中选项后才显示。
- 提交后可能出现“继续学习”按钮；Agent 会优先点它再恢复播放。
- **仅自动播放视频**：设置项 `video_only` 开启后，只播放视频，跳过章节测验/作业/考试（不答题、不自动提交）；视频弹题仍会处理，否则视频会卡住。
- 点“下一节”时学习通会弹「当前章节还有任务点未完成，是否去完成？」（去学习 / 下一节），Agent 自动选“下一节”继续，不会卡在这个提示上。
- **同页多视频**：一个章节页里常有多个视频任务点（多个 `iframe.ans-insertvideo-online`）。Agent 会遍历本页所有 `<video>`，先把对应 iframe 滚进视口；拿不到时长时点一下封面播放按钮触发懒加载（不用 `video.load()` 反复重置），再逐个播放；不会播完第一个就点“下一节”。
- **不重复播放已完成视频**：播放前检查 `video.ended` / 接近结尾 / 播放器上的“已看完·已完成”，并在 `localStorage.foc-cx-played-videos` 记录本机完整播放过的视频地址；命中任一条件直接跳过，换任务点或重启应用后也不会重播。
- **线路全失败后的刷新重试**：切换线路在一个 `switchVideoLine()` 调用内依次试完所有可用线路（一轮后再重置试一轮）；全部失败才刷新页面。刷新后自动回到同一任务点并重播同一个视频：首次失败立即刷新；刷新后的重试只重播并检查结果（不再重复全线路切换），仍无法播放时先等待 10 秒（`VIDEO_REFRESH_INTERVAL_MS = 10000`）再刷新下一次，最多刷新重播 10 次（`VIDEO_REFRESH_MAX_RETRIES = 10`）。重试状态放在 `sessionStorage["foc-cx-video-refresh-retry"]`，记录模块 revision、章节、任务点、视频序号和 video 地址；刷新后由后端 `desired_running` + 同一 revision 自动续跑并切回目标任务点。中途恢复播放并完成会清除状态；第 10 次仍失败会发出 `stopped`（消息含“刷新重试 10 次仍无法播放，已暂停进程”），后端随即停止本轮自动化，不会继续切任务点或下一节。

### 文档/PPT 任务点

`ananas/modules/pdf/index.html`（PPT 也走这个 PDF 阅读器）

- 文档任务点的外层 iframe 是 `iframe.insertdoc-online-pdf`，内部是 `#docContainer > #panView`，真正的阅读器里有 `span.pageNum`（每页一个）。
- 自动浏览：找到含 `span.pageNum` 且可纵向滚动的文档，按视口高度约 0.8 倍逐步 `scrollTop` 到底，每步 0.5 秒，同时派发 `scroll`/`wheel` 事件，让平台把翻页进度记上。
- 浏览完成（滑到底）后把文档地址记入 `localStorage["foc-cx-viewed-docs"]`（保留最近 300 条），之后再遇到同一份文档直接跳过，不会重复刷。
- 设置项 `auto_view_document`（默认开）可关闭自动浏览。

### 鼠标离开检测

播放器在 `videojs-ext` 中监听 `mouseout`：

```js
document.addEventListener('mouseout', (event) => {
  if (!event.relatedTarget) {
    player.pause();
  }
});
```

鼠标移出浏览器窗口时 `relatedTarget` 为空，因此会暂停。Agent 的处理：

- 在捕获阶段拦截 `mouseout` / `mouseleave`（`relatedTarget` 为空时），阻止播放器收到该事件。
- 播放期间包装 `HTMLMediaElement.prototype.pause`：只要不是弹题导致的暂停，就忽略该次暂停。
- 每 4 秒向播放器派发合成 `mousemove` / `mouseover`，兼容“鼠标静止超时”类检测。
- 停止任务时恢复原始 `pause`，并主动暂停视频。

设置项 `keep_mouse_active` 默认开启，可关闭。

### 字体反爬

- 题干和选项常带 `.font-cxsecret`，内嵌 `@font-face` 字体。DOM 文本是生僻替换字（如“共呣国”），必须按字体映射还原。
- 当前内置 18 个常见替换字的映射（面/和/里/土/平/积/界/国/卫/不/放/们/的/上/领/家/世/多）。
- 遇到未知替换字会原样保留；新增字形时应在 `page-agent.js` 的 `SECRET_MAP` 中补充。

## 自动化流程

```text
启动
  ├─ 课程页：扫章节 → 打开首个未完成章节
  ├─ 章节页：循环
  │    ├─ 弹题 → 模型作答 → 提交/跳过
  │    ├─ 题目 → 逐题作答 → 停在提交前
  │    ├─ 视频 → 播放到结束 → 下一节/下一任务
  │    └─ 无内容 → 结束
  ├─ 视频页：播放 + 弹题
  └─ 作业/考试页：逐题作答 → 停在提交前
```

## 租约与多标签页

- 模块同一时刻只允许一个学习通标签页持有控制权。
- 新版课程页通过 `toOld` 在**同一标签页**跳到章节页，按 tab ID 续接租约。
- 如果站点改为在新标签页打开章节内容，后端也允许章节/视频/题目页接管控制权。

## 安全边界

- 默认 `auto_submit=false`：答完题只回填，不点提交。
- `auto_submit=true` 才会点击“提交/交卷”和“确定/确认”。
- 自动提交前有安全闸：页面 Agent 会重新审核本页所有可见题目（选项是否选中、填空是否逐空有值、是否仍有无法识别的题）。模型返回空答案、请求失败、回填校验失败或存在未答题时，一律停止本轮并提示“答题未完成，已阻止提交”，不点击提交/确认按钮，也不会跳到下一节。
- 模型返回空响应时，后端单题/批量接口各最多重试 1 次；若仍为空则返回明确错误，不产生任何答案。客户端遇到 HTTP 401/403（例如 API Key 无效）立即停止，不再逐题重试刷请求。
- 视频弹题无法作答时优先“跳过”，没有跳过按钮就暂停并提示人工处理。
- 视频所有线路都失败时，只允许刷新页面重播且最多 10 次；刷新重试状态在视频播放完成、任务点已完成、手动停止、换轮 revision 或 60 分钟过期后清除。第 10 次仍无法播放就停止整个自动化进程，不会跳过该视频继续下一节。
- 不绕过验证码、登录或风控。

## 已知限制

- 学习通改版会改变 class 与页面层级；优先用文本和结构兜底，但仍可能失效。
- 视频有效时长由服务端判定，播放到结束不保证计入；不建议高倍速。
- 连线、排序、口语、文件上传等题型未适配，会停在提交前。
- 跨域播放器（非同源 iframe）无法从顶层访问，需要单独页面 Agent。

## 验证

```bash
.venv/Scripts/python.exe -m pytest tests/test_chaoxing.py -q
.venv/Scripts/python.exe scripts/smoke_chaoxing_no_blank_submit.py
.venv/Scripts/python.exe scripts/smoke_chaoxing_video_refresh.py
```

页面 Agent 另用无头 Chromium + 仿真页面验证了：课程章节扫描、单选/填空回填、同源 iframe 题目、视频播放和弹题提交；`smoke_chaoxing_no_blank_submit.py` 覆盖模型 401、空答案、部分答案三种场景，确认不会在未填写时提交；`smoke_chaoxing_video_refresh.py` 覆盖线路全部失败后刷新重播 10 次才暂停、以及中途刷新恢复播放后清除重试状态的场景。
