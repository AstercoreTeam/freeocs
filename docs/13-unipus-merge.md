# 13 · UnipusAI-Helper 合并记录

> 状态：进行中（第一批已落地）
>
> 目标：把 [UnipusAI-Helper](https://github.com/YSJohnson/UnipusAI-Helper) 的 U校园
> 题型实战经验并入 FreeOCS 的 `ucampus` 模块，**以 FreeOCS 架构为主**，取两者并集。

## 1. 为什么可以合并

| 项 | FreeOCS | UnipusAI-Helper |
| --- | --- | --- |
| 协议 | AGPL-3.0-only | AGPL-3.0-only |
| 架构 | 浏览器扩展 + 页面 Agent + Python 模块 | Selenium + PySide6/QML |
| 平台 | 跨平台，Linux 优先 | Windows 优先，macOS 有启动脚本 |

两者协议兼容。移植时保留对方版权与 AGPL 声明；Selenium、QML 工作台和
Driver 管理**不**引入，只移植题型契约、DOM 选择器和提示词。

来源与引用格式：`UnipusAI-Helper`（YSJohnson，AGPL-3.0-only），
本仓库 `NOTICE` 与相关源码头部均有声明。

## 2. 已合并（v0.6.0）

| FreeOCS 题型 | 来源类型 | 页面识别 | 答案格式 |
| --- | --- | --- | --- |
| `banked` 选词填空 | `BANKED_CLOZE` | `.fe-scoop` 输入 + `.banked-options` / `.option-wrapper .option(-placeholder)` 词库 | 按空序每行一词，允许词形变化 |
| `paragraph` 段落信息匹配 | `PARAGRAPH_MATCH` | `.question-common-abs-textmatch .input-wrapper input.textbox` + `.layout-material-container ol > li` | 每行一个段落字母，可重复 |
| `matching-letters` 人物/陈述匹配 | `MATCHING` | `.fe-scoop` 输入 + Directions 中 `match the people / fill ... with A-F` | 每行一个人物字母 |
| `vocabulary` 词汇题 | `VOCABULARY_TEST` | `.question-common-abs-choice` 的题干是单个英文词且选项含中文，或题干含中文且选项是英文 | 单个选项字母 |
| `selfcheck` Self-check / Checklist | `SELF_CHECK` / `CHECKLIST` | `tbody tr.ant-table-row` + `.content-text` + `td:nth-child(2) .anticon`，页面含 “Got it” | 无需模型，点击未勾选项 |
| `flashcard` 单词闪卡 | `VOCABULARY_FLASHCARD` | `.vocContainer` / `.vocActions` 等容器，且没有选择题控件 | 无需模型，自动翻页 |
| `vocab-cards` 词汇跟读 | `VOCABULARY_READ_ALOUD` | `.vocabulary-wrapper` + `.progressBar .ratio` + `.button-record` | 复用语音合成 + 模拟麦克风，逐卡录音并翻页 |
| `publish-stop` / `publish-fill` ipublish | `PUBLISH_*` | `ucontent.unipus.cn/_ipublishpc_default/pc.html`，或帧内出现 `[data-ipublish-question-group-type]` | 顶层等待内容帧接管；内容帧回填选择/判断/填空/下拉/问答/连线/排序/录音题组后停止，不提交 |
| 纯音频页播放 | `AUDIO` | 可见 `<audio>` 且带播放器容器 / controls，页面无题目 | 播放到自然结束再继续 |

实现位置：

- 页面识别与回填：[`packages/src/ucampus/web/page-agent.js`](../packages/src/ucampus/web/page-agent.js)
  （`wordBankItems`、`paragraphMatchControls`、`letterMatchingControls`、`bankedClozeControls`、
  `vocabularyQuestion`、`selfCheckControls`/`applySelfCheck`）。
- 提示词与答案解析：[`packages/src/ucampus/backend/prompts.py`](../packages/src/ucampus/backend/prompts.py)
  （`banked` / `paragraph` / `matching-letters` / `vocabulary`）。
- 重试与行数校验：[`packages/src/ucampus/backend/module.py`](../packages/src/ucampus/backend/module.py)
  （`_BLANK_ANSWER_TYPES`）。

行为约定：

- 词库整体交给模型，不截断；空位数量与模型行数不一致会停止并保留页面。
- 段落匹配允许同一段落复用于多条陈述。
- 字母类答案统一大写，每空一个字母。
- 词汇题只在“单词/释义”形态下识别，普通选择题不会被误判。
- Self-check 每轮重新查询行元素，避免 React 重渲染后的失效句柄；已勾选项跳过。
- 仍然遵守 FreeOCS 安全模式：只回填，不点击提交/发布。

## 3. 后续可选（非本次范围）

| 优先级 | 内容 | 来源 | 说明 |
| --- | --- | --- | --- |
| P2 | 讨论区增强 | `DISCUSSION_BOARD` | 已有 `discussion`；补防重复发布与 React 受控输入 |
| P3 | 帧级中继 + 发布页上传/AI 口语 | `PUBLISH_*` | 文件上传与 AI 口语题组在两边都属人工；题组边界/交卷控制需要 `frameId` 级协议 |

## 4. 不合并或暂缓的部分

- Selenium / EdgeDriver / msedgedriver 与浏览器启动逻辑。
- PySide6 / QML 工作台。
- 自动提交、按题组自动交卷（与 FreeOCS 默认安全策略冲突）。
- 其配置存储方式；统一使用 FreeOCS 的 `settings.json` 与设置页 schema。

### 4.1 ipublish 的处理范围

ipublish 的任务内容在 `ipub.unipus.cn` 的跨域 iframe 里，子帧的页面 Agent 是独立客户端。
模块现在按客户端记录最近上报的 URL：

1. 顶层 shell（`ucontent.unipus.cn/_ipublishpc_default/pc.html`）轮询时，最多等 3 秒，
   把租约优先交给 `ipub.unipus.cn` 内容帧；
2. 内容帧拿到 `start` 后，处理 **单选 / 多选 / 判断 / 填空 / 下拉 / 问答（翻译/写作）/ 连线 / 排序 / 录音** 题组：
   逐题请求模型、回填选项、输入框、下拉项、文本域、React Flow 连线、`data-optionid` 排序或语音合成录音，
   然后停在提交前等待人工核对；
3. 上传题组、AI 口语题组仍留给人工（与 UnipusAI-Helper 的处理一致，它们本身也标记为 manual）；
4. 如果内容帧 3 秒内没有出现，租约回落到 shell，走原来的“安全停止”。

**没有做**：帧级 DOM 中继（`tabs.sendMessage` 仍不带 `frameId`），所以发布页不启用
AI 网页兜底；也没有自动提交/按题组交卷。真正可靠的题组边界与交卷控制，
需要把中继协议升级为帧级后再做。
