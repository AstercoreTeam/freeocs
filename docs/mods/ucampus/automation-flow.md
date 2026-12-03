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
  play()
  → 等待 ended
  → 记录完成
  → 切下一个子模块
无题内容：
  → 短暂等待
  → 切下一个子模块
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

## 11. 排序题

当前不自动拖拽：

```text
模型输出顺序
  → 面板显示顺序
  → 等待用户手动拖拽
  → 用户提交后（待实现）自动进入下一模块
```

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

覆盖：面板启动、目标标签页、选择题、阅读填空、弹窗关闭、视频不支持跳过、不自动提交；保存页面回归验证还包括朗读评分、音频上传和登录页。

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
