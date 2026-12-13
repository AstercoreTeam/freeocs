# U校园自动化流程

## 1. 当前状态机

```text
idle
  │ start（应用面板 / 页面面板 / Agent 请求）
  ▼
running
  │ 页面 Agent 轮询，拿到 lease 和 start
  ▼
识别页面
  ├─ 提交/交卷/发布/评分 → 自动提交开关开启时提交，否则 waiting
  ├─ roleplay/dubbing   → waiting（手动）
  ├─ 有题目             → 请求模型 → 回填 → 下一题/停止
  ├─ 有视频             → 播放/转写 → 下一子模块
  ├─ 讨论区             → 填入 → waiting（手动发布）
  └─ 未知               → 保存页面 → AI 兜底 / waiting
  ▼
waiting
  │ 用户手动提交
  ▼
（待实现）自动进入下一模块
```

## 2. 启动与目标标签页

### 应用内开始

1. Python 模块 `start()`。
2. 查询所有窗口的活动 U校园 标签页。
3. `bridge.set_target(tab_id)`。
4. 页面 Agent 的 poll 请求带 `X-FreeOCS-Tab-Id`。
5. 服务端注入 `__tab_id`。
6. 只有目标标签页拿到 lease 和 `start` 指令。

### 页面面板开始/接管

1. 面板调用 `/api/module/ucampus/start`。
2. 请求头带当前 `tab.id`。
3. 模块把当前标签页设为目标。
4. 其他 U校园 标签页显示“不是当前控制页”。

## 3. 页面处理顺序

当前 `processQuestion()` 的顺序：

```text
关闭“我知道了”类弹窗
  → 检查提交确认弹窗
  → 讨论区
  → 检测题型
  → 视频/音频转写
  → 识别控件
  → 请求模型
  → 回填/点击
  → 安全导航（下一题/下一步）
  → 没有安全导航则等待手动提交
```

注意：

- 不再因为页面上存在“提交”按钮就提前停止。
- 先答题，最后停在提交前。
- `clickPageAction()` 只点击“下一题/下一步/继续”等安全按钮，不点击提交。

## 4. 提交后自动续跑（已实现，e2e 验证）

目标：

```text
用户点击“提交”
  → 页面切换
  → Agent 自动开始新页面
  → 如果当前章节所有模块完成
      → 自动进入下一章
```

实现要点：

1. 捕获用户对提交按钮的点击（capture 阶段监听）。
2. 记录提交前 URL / 当前 Section / 当前 Tab。
3. 等待 URL、Section、Tab 或题目内容发生变化。
4. 页面稳定 2 秒后自动调用模块 `start`。
5. 不自动点击提交本身。

不能在“用户只是查看页面”时自动重启；必须由提交点击触发。

当前实现：

- 捕获 capture 阶段的提交/发布点击
- 记录提交前页面签名
- 等待 URL、Section、Tab、题目或提交状态变化
- 页面稳定后调用模块 start，自动开始新页面
- e2e 已覆盖“用户提交 → 第二页自动作答 → 停在第二次提交前”

## 5. 模块/章节推进（计划实现）

页面层级见 [page-structure.md](page-structure.md)。

目标顺序：

```text
当前 Section
  ├─ 当前一级 Tab
  │   ├─ 当前二级 Tab
  │   │   ├─ 视频：播放到结束
  │   │   ├─ 无题内容：视为完成
  │   │   └─ 题目：答完，等待提交
  │   └─ 下一个二级 Tab
  └─ 下一个一级 Tab
→ 右侧目录下一个 Section
→ 当前 Module 完成
→ 下一个 Module / 章节
```

优先级：

1. 未答题目
2. 当前页“下一题/下一步”
3. 同 Section 的下一子 Tab
4. 同 Section 的下一一级 Tab
5. 右侧目录下一 Section
6. 下一章节

## 6. 无题视频/内容模块

代表：

- `基本概念 → Mini-lecture`（视频 6:43）
- `Viewing → Viewing`（视频 1:59）
- `Language focus → Vocabulary learning`（Word bank，无题）

策略：

```text
视频：
  等待播放器挂载（最长 15s，U校园 路由切换后播放器会晚几秒出现）
  → play()
  → 等待 ended（每 15s 检查进度，停滞则点播放/重播，4 次后放弃）
  → 记录完成
  → 切下一个子模块
无题内容：
  → 视频页（当前激活 Tab 是 Mini-lecture/Viewing）等播放器 15s
  → 其它内容页只等 3s（避免每个小节白等 15s）
  → 没有可作答控件（如 Quote / Unit introduction / Cultural reading）按内容页继续，不弹兼容性报告
```

限制：

- 视频编码不支持时只能记录警告并继续。
- 是否加速播放待确认；U校园可能统计观看时长。
- 长视频播放期间不能误点提交。

## 7. 多题一页

同一页多个 `.question-common-abs-choice`：

```text
循环：
  找第一个未答组
  → 请求模型（带文章/音频/视频上下文）
  → 点击选项
  → 标记该组已答
直到没有未答组
  → 停在提交前
```

原生 radio / checkbox 多组按 name 分组识别并逐组作答。

多空填空题：

```text
读取 .comp-abs-input 等输入框数量 → blank_count
  → 模型按行返回答案
  → 数量不符时在 Python 侧重试一次并强调空数
  → 仍不符：停止并提示实际空数，不猜测
```

## 8. 朗读评分与角色扮演

启用设置 `auto_record_speaking`（默认开启）时：

```text
.button-record 朗读项
  → 逐句合成语音（media.tts）
  → 覆盖 getUserMedia 为合成音频流
  → 点击开始/停止录音
  → 读取评分并记录
  → 停在提交前
```

角色扮演（Start role-play）按角色合成整段回答后同样模拟麦克风录制；平均分低于 75 时停止。

页面只提供麦克风、没有上传控件时不伪造真实录音以外的内容；声音来自语音合成。

## 9. 登录页与重复页面

- 登录页 / 门户页（`sso.unipus.cn`、`ucloud.unipus.cn/portal`、密码框 + 登录文案）：
  停止并提示先登录，不写入“未识别题目”。
- 同一页面允许最多 3 次重试（音视频加载、控件延迟渲染）；仍无变化才记录并停止。

## 10. 失败与兜底

- 未知题型：保存 HTML、文本、交互元素快照到
  `package-data/ucampus/unsupported_pages/`
- 调用模型生成最多 6 个 `click / set_value / select` 动作
- 过滤提交/交卷/发布按钮
- 执行后只走安全导航
- 失败则停在当前页并提示；不会因为模块仍在运行而自动重试同一页面

## 10.9 题面为空时回退到 Directions（2026-12-05）

语音练习的选择题（如 Pronunciation → Oral practice 3）把题目写在
`.layout-direction-container .abs-direction` 里，而 `.ques-title` 是空节点，
旧逻辑拿不到题干就报“无法从页面提取当前题目文本”并停止。

现在 `.ques-title` 为空时回退到 Directions 文本；同时把
`.question-common-abs-choice.multipleChoice` 识别为多选（之前只认 checkbox 和多选文案）。

## 10.95 完成后优先切下一个头部任务（2026-12-05）

新视听说教程的头部任务条是 `.pc-header-tasks-row > .pc-task`（Functions |
Everyday English | Skill and guide | Pronunciation …），当前任务带
`pc-header-task-activity`。之前做完一个任务（例如 Functions 里的 Unit file
Self-check）会先命中侧边目录跳转，跳到 “Opening the show” 这种页面。

现在 `nextSectionTab()` 在侧边目录之前先调用 `nextHeaderTask()`：如果当前任务
不是最后一个，就切到下一个头部任务（例如 Functions → Everyday English）；
最后一个任务才退回目录/下一单元。

## 10.96 新版角色扮演识别（2026-12-05）

新视听说教程的 Oral practice 角色扮演是 `.question-role-play`：
「Step 1. Choose a role」列出 `.role-list .role`（Mark / Kate / Janet），
选完才出现开始按钮。旧检测只认正文里的 `Start role-play`，而这一版写的是
“start your role-play”，于是整页被当成“无题目”跳过。

现在 `answerControls` 只要看到 `.question-role-play` / `.role-play-wrapper` /
`.role-list-wrapper` 就返回 `roleplay`；`answerRoleplay` 支持从角色卡片里
选一个（默认最后一个）并点击 Start/开始按钮，再进入原来的录音流程。

## 10.97 角色扮演录音交互加固（2026-12-05）

新版角色扮演第二步的结构：`.role-reply` → `Step 2. Start role-play` →
`.control-box` 里有播放示范音轨的 `.audio-control-trumpet`、麦克风
`.record-seat`，真正录音的 `.ucomp-recorder` 默认带 `disabled`。

- 麦克风与其他页面一样是录音按钮：React 的 click 挂在图标内部的 `svg/path` 上，点外层 `.record-seat` 的 div 不会触发，必须点内部的 svg 节点
- 点完最多重试 12 次（每次 0.6s），直到 `.ucomp-recorder` 不再是 `disabled`
- 停止录音后轮询最多 15s 读评分；读不到会打印页面文本片段方便定位
- 合成语音前先记一条日志，避免首次加载 TTS 模型（约 1 分钟）被误认为卡死

## 11. 排序题

**不自动拖拽**（用户明确要求）：只把正确顺序和对应关系显示在面板里，由用户手动拖。

```text
模型输出顺序
  → 面板显示顺序（含“N. xxx → A”对照）
  → 等待用户手动拖拽
  → 用户提交后（待实现）自动进入下一模块
```

视频页上的匹配题也一样：页面同时有 `<video>` 和 `.sortable-list-wrapper` 时，按匹配题处理（不再当成“纯视频”跳过），但仍然只给答案、不拖拽。

## 12. 测试

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m ruff check freeocs main.py packages/src tests scripts
```

U校园 E2E：

```bash
PLAYWRIGHT_BROWSERS_PATH=$PWD/.playwright \
FREEOCS_PACKAGES=dist DISPLAY=:0 \
.venv/bin/python scripts/e2e_ucampus.py
```

页面级回归（无需扩展/真实站点，直接加载 `page-agent.js` 到本地夹具页）：

```bash
.venv\\Scripts\\python.exe scripts/e2e_ucampus_pages.py
```

覆盖：Mini-lecture 播放器晚挂载仍能识别并播放、播放被暂停后自动恢复、播放完自动切到 Practice、已提交 Practice 页每个 Tab 只点一次（防连点卡死）、无作答控件的阅读页静默跳过、`video_rate` 倍速生效、面板启动、目标标签页、选择题、阅读填空、弹窗关闭、视频不支持跳过、不自动提交；保存页面回归验证还包括朗读评分、音频上传和登录页。自评表（`/self-eval` 夹具）单独覆盖：三个维度都被点成最高档、日志出现“自评已打分”、计入“已处理 1 题”。

实机逐板块排查（浏览器开着 `--remote-debugging-port=9333` 时）：

```bash
# 在真实课程页上按板块名跳转 + 点“重答本页”，记录状态与日志尾
.venv\\Scripts\\python.exe scripts/probe_ucampus_sections.py "Share with the class" --task "Self-evaluation"
# 任意 JS 探针（probe-*.js），输出 UTF-8 JSON
.venv\\Scripts\\python.exe scripts/cdp_eval.py data/tmp/probe-fields.js --url ucontent --out data/tmp/out.json
```

## 13. 答题小结与悬浮控制器

Practice 最后一题的底部按钮通常不再是“下一题”，而是“查看答题小结”。页面 Agent 的规则：

```text
检测到可见的“查看答题小结 / 答题小结”按钮
  → 不再请求模型、不再填答案
  → 记录“跳过当前题目”
  → 直接点击进入答题小结
  → 小结页继续沿用“继续学习 / 下一子模块”的导航逻辑
```

同一页面只会跳过并点击一次，避免页面未切换时反复点击；如果页面没有变化，下一轮会重新按普通题目处理或安全停止。

页面右上/右下角的 U校园控制器是**可拖动悬浮窗**：

- 按住标题栏拖动，位置按站点保存在 `localStorage`（`freeocs:ucampus:panelPosition`）；
- 双击标题栏恢复默认右下角位置；
- 窗口尺寸变化时自动限制在可视区域内；
- 折叠状态、自动提交开关同样会持久化；
- 拖动过程中不会触发页面文本选择或点击穿透。

控制器只在顶层页面注入；iframe 内的页面不会重复显示。

### 13.1 手动“重答本页”

面板按钮顺序：`开始 | 停止 | 重答本页 | 生成兼容性报告`。`重答本页` 用于“这页已经提交过、但仍想重做”的场景：

```text
点击“重答本页”
  → 若自动学习正在运行：提示先停止
  → 设置 manualAnswerMode（本次只作用于当前页）
  → 若页面有“重新作答/再次作答/重做”按钮，先点它并等待 1.5s
  → 循环调用 processQuestion()，每次处理一道题
      · 同一下拉/选项组重复出现（填不进去）→ 停止，避免死循环
      · 页面自己发生跳转 → 立即停止（本功能不跟跳转）
  → 自动提交关闭：填完停在“已填完，等待手动提交”
  → 自动提交开启：填完按既有自动提交逻辑提交
  → 结束时不触发整门课的自动续跑（manualStop = true）
```

跳过逻辑的例外：`alreadySubmittedPage()` 的两处早退和“本页选择题已全部作答”分支在 `manualAnswerMode` 下不再直接返回；若页面所有题都已有答案且没有“重新作答”按钮，会提示先重置或清空。

实机验证（Module 5 Unit 9 Practice 6，22 个下拉框、已提交）：点一次按钮 → `手动重答当前页面` → `下拉选项已加载（22 个下拉框）` → `同页 22 道下拉题合并为一次 AI 调用` → `已批量填入 22 道下拉题` → `已填完，等待手动提交`（自动提交关闭时）。

### 13.2 “直接生成”开关（绕过缺失上下文）

讨论题/视频理解题常引用了视频内容，模型拿不到转写时会返回 `{"error":"缺少视频内容，无法确定…"}`，模块据此报 `AI 缺少上下文，拒绝猜测` 并停页。面板在“自动提交”旁边提供“直接生成”开关：

```text
勾选“直接生成”
  → POST /api/module/ucampus/set-option {key:"direct_answer"}（写进模块设置，跨标签页/刷新都保留）
  → 页面在 /api/answer 请求里带 direct: true
  → 模块把 prompt 末尾那条“材料不足就返回 error”整条替换成“材料不足也要作答”
    （口语题额外要求自拟主题，写 80-100 词）
  → 若模型仍返回 error，再用更硬系统提示重试一次
  → 仍失败才抛错（保留页面）
```

关键点：

- **以模块设置为准**：`_answer()` 里 `direct = payload.direct or settings.direct_answer`，页面版本旧、或某个调用点漏传 `direct` 时也照样生效。
- **prompt 级替换，而不是追加**：只在 context 末尾追加一句“可以直接作答”，前面的 `绝对不要猜测；请返回 {"error":…}` 仍然生效，模型会照最后进它眼的强规则返回 error——这正是 v0.13.21 及以前“勾了直接生成也不管用”的原因。
- **面板开关真的能存**：`modulePath()` 之前只映射 `/api/answer`、`/api/automation/*`，`/set-option`、`/storage-save`、`/storage-load` 这类裸路径原样发出，被扩展以“只允许访问模块接口”拒掉，`.catch(() => {})` 又吞掉了错误。结果是复选框只是画了个勾，设置没写进去，而下一轮 poll 推回的旧设置又把内存里的 `directAnswerEnabled` 改回 false。现在裸路径统一补 `/api/module/ucampus` 前缀，保存失败会在执行日志里报错并回滚勾选。
- 设置每次 poll 都会回推，`applyAgentSettings()` 会同步面板复选框，不会再出现“看起来勾着、实际没开”。

回归：`tests/test_ucampus_module.py` 覆盖“direct 时 refusal 会重试并成功”“未开启 direct 时 refusal 直接报错”“设置里开了 direct_answer、payload 不带 direct 也一样重试”；`tests/test_ucampus_prompts.py` 校验 direct 时 prompt 不含“绝对不要猜测”且含“不要返回 error”。

### 13.3 口语对话补全（Oral practice：选句填空 + 逐句跟读）

Unit 4 Everyday English 的 `Oral practice 2` 是这个题型：

```text
Directions: Complete the short conversations using the sentences in the box,
then record the lines with missing words.
词库：kind of / sound / you tell me / in that way / Go on
1. A: You know, I've never seen you get stressed out by anything!
   B: Yes, I'm rather happy-go-lucky. I'm a lot like my mom ___[0]___ .   ▶ 🎤 92
2. A: Would you say you're an outgoing person?
   B: Well, ___[0]___ !                                                  ▶ 🎤 0
```

DOM 与平台实现（`question-common-*.js` 的 `AbsDialogFollow`）：

| 结构 | 说明 |
| --- | --- |
| `.dialog-follow-question-wrapper` | 一道对话；内部每个 `.role-wrapper` 是一行 |
| `.role-wrapper > .score-wrapper` | 该行最终分，录音结束前 `visibility:hidden` |
| `.question-reply-content > .sentence-result-score-detail` | 准确度/流利度/完整度明细 |
| `.fe-scoop > .comp-abs-input > input[readonly]` | 空位。**练习状态下 `readOnly` 且 `value` 永远为空**，只有 review 才显示答案 |
| `.ucomp-recorder > .record-icon.button-record` | 麦克风；圆环 `circle[stroke-dasharray]` 的 `stroke-dashoffset` 表示进度 |

关键结论：

- **空位不用填**：`renderScoop` 在非 review 分支渲染的是 `readOnly` 空输入，页面上没有拖拽/下拉入口，平台也不校验它。
- **打分只认 `rule.text`**：`getRecordConfig()` 取 `props.rule.text[e]` 作为这句的评分原文（`EN_SENT_REC`）。页面上露出来的文字是缺词的（`Well, !`），照它录音完整度直接 0。
- `rule` 挂在 React fiber 的 `memoizedProps` 上，从 `.button-record` 的 `__reactFiber$*` 往上走即可拿到；**不能**用 `props.type === "dialog-follow"` 过滤（真实组件没有这个 prop，v0.13.22 及以前因此永远取不到原文）。
- 角色序号 = `.role-wrapper` 在该 `.dialog-follow-question-wrapper` 内的下标，对应 `rule.text[index]`。

Agent 现在的做法：

```text
answerControls() → 有 .button-record 且没有“可填的”输入框 → type: "dubbing"
  （strongBlankFields 会跳过 readOnly 的 scoop，所以不会误判成填空题）
每条 item 取 .role-wrapper（分数在它上面），index = 行序号
answerDubbing() → dialogFollowReference(item) → rule.text[index]
  → 日志“第 N 句按题目原文朗读：Well, you tell me!”
  → 语音合成 → 模拟麦克风录音 → 读 .score-wrapper / .sentence-result-score-detail
  → 低于 60 分补录
  → 全部 ≥60 且开了“自动提交”时点整页“提交”（之前只点“下一题”，录音分数在、页却没交）
```

实机验证（Unit 4 Everyday English / Oral practice 2，2026-12-13 18:00）：

```text
18:00:55 第 2 句按题目原文朗读：Well, you tell me!
18:00:55 第 4 句按题目原文朗读：Go on. In what way?
18:01:10 第 2 句录制完成，准确度：81 流利度：90 完整度：75
18:01:20 开始录制第 4 句：Go on. In what way?
```

同一个空位在修复前是 `准确度 7 / 流利度 38 / 完整度 0`（念的是页面上缺词的 `Well, !`）。

回归：`scripts/e2e_ucampus_pages.py` 的 `oral-practice-dialog-follow`（fixture 用假的 `__reactFiber$` 挂 `rule.text`，断言送进 `/tts` 的是 `Well, you tell me!` 而不是 `Well, !`，分数过线后自动点“提交”）；`tests/test_ucampus_module.py::test_page_agent_reads_dialog_follow_full_sentence` 锁住关键代码路径。

## 14. 控件晚挂载与“通解”边界

U校园的部分 Practice 页面会先渲染题目外壳，再异步填充下拉选项。典型 DOM 是：

```html
<span class="fe-scoop">
  <span class="scoop-select-wrapper">
    <div style="visibility: hidden">...选项...</div>
    <span class="ant-dropdown-trigger user-answer empty">
      <div class="user-answer-text">点击选择</div>
    </span>
  </span>
</span>
```

如果 Agent 在选项填充前扫描，会看到 `scoop-select-wrapper` 但读不到选项。旧逻辑要求“至少两个选项”才认这个下拉，于是整页被判定为 `unsupported`。现在的处理：

1. 先保留只有 trigger、暂时没有选项的 `.scoop-select-wrapper`，不再整页丢弃；
2. 页面出现 `.fe-scoop`、`.question-common-abs-choice` 等题目外壳但控件未就绪时，最多等待约 7 秒重新识别；
3. 下拉题在请求模型前调用 `hydrateDropdowns()`，等待隐藏选项列表填好；必要时点开 trigger 从 portal 读取可见选项，再关闭；
4. 如果选项始终没有出现，停止并提示“下拉选项尚未加载完成”，而不是把该页当无题页跳过；
5. `isContentOnlyPage()` 只有在页面没有题目外壳时才允许按内容页继续。

这解决了“先挂壳、后填数据”这一类页面，但不存在适用于所有页面的单一选择器：

- 不同 U校园题型/版本仍可能使用完全不同的 DOM；
- 纯 Canvas、图片题、跨域 iframe 或需要真实鼠标轨迹的交互无法靠 DOM 规则覆盖；
- 完全未知的页面仍应使用面板的“生成兼容性报告”，由模型基于保存的 HTML 和可交互元素给出适配建议，而不是自动猜测点击。

因此这里采用的是“通用加载/安全规则 + 已知题型适配”，不是无条件的全页面通解。

## 15. 页面覆盖率监控

页面 Agent 现在会把每次页面观察写入 JSONL，而不是只把结果留在面板日志里：

```text
<数据目录>/package-data/ucampus/coverage/YYYY-MM-DD.jsonl
```

每次记录包含：

- `phase`：`observed` / `enter` / `leave`；
- `step_key`：用于把同一页面的进入、离开事件归并；
- `task`、`practice`、`url`、`title`；
- `question`、`question_type`、`classification`；
- `status`：`answered` / `skipped` / `unsupported` / `error` / `stopped` / `incomplete` / `content` / `video`；
- `answered`、`duration_ms`、`reason`、`error`；
- 音频数量、视频/提交按钮/题目外壳等信号。

两层采样保证“尽量每个页面都被看到”：

1. `processQuestion()` 外包一层监控：进入页面记 `enter`，返回或异常记 `leave`，因此跳过/停止也有结果；
2. `pollController()` 每次轮询做 `observed` 采样，页面 key 变化时记录，因此即使某页没有进入 `processQuestion()`（例如导航目标或空内容页）也能留下痕迹。

配套脚本：

```bash
# 默认读取 data/package-data/ucampus/coverage
python scripts/monitor_ucampus.py

# 持续刷新
python scripts/monitor_ucampus.py --follow

# 生成 Markdown 报告 + JSON
python scripts/monitor_ucampus.py --report coverage-report.md
python scripts/monitor_ucampus.py --json
```

如果当前运行的是旧版模块后端，尚未加载 `/coverage` 接口，可以先用**外部实时监控**，它通过运行中的 `/call` 桥轮询页面，不需要重启应用：

```bash
python scripts/monitor_ucampus_live.py --interval 1.5
```

脚本会把每次页面切换写成 `coverage/live-YYYY-MM-DD.jsonl`，并标记 `answered / skipped / error / incomplete`。它和页面内埋点互补：页面内埋点能抓到快速跳转，外部轮询不需要重启即可先跑起来。

汇总会区分“已作答 / 已跳过 / 未识别停止 / 出错中止 / 进入后未完成”，并列出需要关注的页面、题目和原因。`skipped`、`unsupported`、`error`、`stopped` 以及进入后没有 `leave` 的 `incomplete` 页面会被标为关注项。

## 16. 视频页晚挂载与“卡死”回归（2026-12-03）

真实课程（`大学英语语音与文化教程`）逐单元推进时暴露了两个问题：

1. **Mini-lecture 被判成“无题目页面”**：从课程目录点进节点后，U校园先渲染 Tab 外壳，播放器要晚几秒才挂载；旧逻辑在播放器出现前就判定 `unsupported` 并结束。
2. **Tab 连点导致渲染器 100% CPU**：Practice/已提交页面在“点击后没检测到激活态”时会每 500ms 重复点击同一个 Tab（最多 24 次），而 U校园每次点击都会整页重挂题目组件，最终标签页无响应。

修复：

```text
goto 后：
  waitForQuestionReady()
  → 若不是题目页且 looksLikeVideoPage()
  → waitForVisibleVideo(15s)          # 只等当前激活 Tab 是视频页时才等
内容页（isContentOnlyPage）：
  先找视频；当前激活 Tab 是视频页才等 15s，其它内容页只等 3s
  → 没有可作答控件（Quote / Unit introduction / Cultural reading）按内容页继续
播放：
  play() → 等待 ended
  → 每 15s 检查 currentTime，停滞则点 .vjs-big-play-button / 重播
  → 连续 4 次仍停滞才判定失败
导航：
  pendingNavigation 在 processQuestionInner 入口立即消费（早退分支不再残留）
  → 同一 step_key + 同一目标 120s 内只点一次
  → 仍无变化则改跳目录下一节，再不行就停止并提示
  → 同一 step_key 访问超过 6 次直接停止
```

结果（实机监控）：

- 351s / 561s Mini-lecture 正常播放完并自动切到 Practice；
- 播放器中途自行暂停时，15s 后自动恢复播放（`视频播放停滞，尝试继续播放`）；
- 已提交 Practice 页每个 Tab 只点一次，页面保持可交互（CPU 平稳）；
- 讨论页可自动生成评论并发布，发布后提交握手自动续跑下一模块。

页面级回归测试：`scripts/e2e_ucampus_pages.py`（本地夹具 + 打桩 `__freeocs`，不依赖扩展和真实站点）。

## 16.9 填空页优先于录音控件（2026-12-05）

U校园的部分练习页会在同一页里同时渲染「填空输入框」和录音按钮（`.button-record` / `.record-icon`）。旧逻辑只要看到录音按钮就判成 `dubbing`（朗读），于是把填空题当成朗读题去录音评分。

现在检测到录音按钮时，会先在全页（含 shadow DOM / 同源 iframe）统计 `.comp-abs-input input`、`.question-inputbox-input`、`.fe-scoop input`；只要有填空框，就放弃 `dubbing`，交给后面的填空检测处理，并记录日志「检测到填空输入框，按填空处理（忽略同页的录音控件）」。

## 17. 听写（字母格）按格数修正（2026-12-03）

听写题每个单词给出若干字母格，音频转写经常比格数长（ASR 把 `high` 听成 `higher`、把 `mare` 听成 `mayor`）。旧逻辑只要“格数不够”就跳过，导致每页总有 1–2 个词需要手动补。

现在的候选顺序：

```text
1. 音频 URL 里的单词（通常就是原词）
2. ASR 转写出的第一个单词
3. 若字母数 > 格数：
   a. 去掉 er/est/ing/ed/ly/s/e 后缀后正好等于格数 → 直接用
      （higher - er = high）
   b. 否则请求模型：“录音听起来像 X，只有 N 个字母格，给出最可能的 N 字母单词”
      （mayor → mare）
4. 若修正后仍长于格数：按格数截断，填入前 N 个字母并记一条 warn，
   不再跳过该词（2026-12-05 移除“字母格不足即放弃”的限制）
```

实机验证（Module 8 听写页）：10 个词全部填入，日志 `听写 9 按字母格修正：HIGHER → HIGH`、`听写 5 → Mare`，最终 `听写已完成` 后自动提交并继续下一节。

## 18. 视听说教程（nsce_3_vls）整册适配（2026-12-03）

`新标准大学英语（第三版）视听说教程1` 的课程页结构与之前的读写教程不同，按章节把 24 类板块过了一遍，补了三种硬件差异。

### 18.1 自评表（Self-evaluation）自动打分

`Share with the class` / `Give your talk` / `Create your radio show` 下都带一个 Self-evaluation 标签页，评分控件是纯 `span` 的 0–4 档滑条（0 = Improvement required，4 = Excellent），既不是 `input[type=radio]` 也没有 `data-controltype`，旧版本只会报“本页没有可作答内容”。

识别与处理：

```text
.evaluation-slider-reply-component-wrapper_option   ← 每个评分维度一行
  └─ [class*='option_content_wrapper'] > span(0..4)  ← 档位
     点击最高档（数值最大的一档），逐行重查（React 会重建该行）
     全部行都已是最档时跳过，直接点“提交”
```

日志：`自评已打分 N 项（全部选择最高档）`，随后的提交走常规 `clickPageAction()`（自动提交关闭时停在提交前）。

### 18.2 “仅支持 App 端”题型

`Act it out > AI dialogue` 在网页端只有一句“该题型暂不支持pc端，请在app端查看”，没有任何控件。旧逻辑把它当无题目页面，等 3–15 秒再翻页；现在直接识别这段说明：

```text
该题型仅支持 App 端，网页无法完成，已跳过此页
```

返回 `content`，不再触发视频等待或兼容性报告。

### 18.3 视频不重复播放

video-js 播完（`ended`）会把 `currentTime` 拨回 0，下一轮检测又把播放器当成“没播过的视频”重播；这本书的 Mini-lecture / Speaking guide 单条 3–5 分钟，重播一次就白等一轮。

现在按 `location.hash + video.currentSrc` 记住已播完的视频（30 分钟内有效），再次遇到时日志记 `该视频本页已播放完成，跳过重复播放` 并立即继续。

### 18.4 其他板块的实测结论

| 板块 | 控件 | 处理 |
| --- | --- | --- |
| Learning objectives / Situation / Overview | 只有正文（页面里的 `contenteditable` 是“笔记”栏） | 按内容页跳过 |
| Speaking guide / Passage / Interview | 教学视频，无题目 | 播放到结束再走 |
| Plan your presentation / interview / talk / video / radio show | 单个 `textarea[placeholder="请输入答案..."]` | 当填空题交给模型，填完提交 |
| Pronunciation（8 个 Oral practice） | 跟读录音 | 走语音合成录音流程 |
| Unit test | 音频 + 客观题 | 走听力转写 + 客观题流程 |

页面级回归新增 `self-evaluation-scored` 场景（本地夹具 `/self-eval`），断言三个维度都被打成 4 且日志出现“自评已打分”。

### 18.5 纯数字填空答案被“去编号”吃掉（0.13.15 修复）

`Conversation 1` 的住宿登记表只有 3 个空：`Family name` / `First name` / `Room number`，模型答 `Lee / Janet / 5`，页面却报：

```text
失败：自动答题已停止：模型返回 2 个填空答案，页面有 3 个空，已停止并保留页面。
```

原因不在模型：两端都有“去掉行首编号”的正则

```text
^\s*(?:[\[(（]?\d{1,3}[\]）)]?[.)、:：-]?|[-*•])\s*
```

它会把单独一行 `5` 整体匹配掉（`\d{1,3}` 后面全是可选），清洗后变空串，再被 `filter(Boolean)` 丢掉，3 个答案只剩 2 个。

Python（`prompts.py::_clean_blank`）和页面 Agent（`normalizeBlankValues`）都改成“只有剥离后还有内容才采纳”，否则保留原值：

```text
"5"           -> "5"           （保留，不再变空）
"1. apple"    -> "apple"       （编号照常剥离）
"1. 5"        -> "5"
```

回归：`tests/test_ucampus_prompts.py::test_parse_blanks_keeps_numeric_answers`、页面级 `numeric-blank-answers`（夹具 `/blank-numbers`，断言三个输入框填成 `Lee / Janet / 5` 且没有 mismatch 日志）。
