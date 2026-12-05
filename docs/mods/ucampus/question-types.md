# U校园题型与上下文

## 1. 题型矩阵

状态说明：✅ 已实现；⚠️ 有条件/有限制；🧭 源码在改；❌ 未支持。

| 题型 | 页面特征 | 当前行为 | 状态 |
| --- | --- | --- | --- |
| 单选（组件选项） | `.question-common-abs-choice` + `.option` | 逐组请求模型并点击选项 | ✅ |
| 单选（原生 radio） | `input[type=radio]` 单组 | 按选项文本匹配并点击 | ✅ |
| 单选（原生 radio 多组） | 同页多个 radio name | 按组识别，逐组作答 | ✅ 源码 |
| 多选（组件 checkbox） | `.option` 内含 checkbox / 页面提示多选 | 按组识别，输出多个字母并逐项点击 | ✅ 源码 |
| 多选（原生 checkbox） | 同页 checkbox 组 | 按组识别，输出多个字母并逐项点击 | ✅ 源码 |
| 判断 | radio / 选项组 | 同单选 | ✅ |
| 下拉选择 | `.scoop-select-wrapper` | 展开下拉并选文本 | ✅ |
| 单空填空 | 一个输入框 | 写入一个答案 | ✅ |
| 多空填空 | 多个输入框 | 按空顺序写入 | ✅ |
| 隐藏填空组件 | `.comp-abs-input > input`，input 本身不可见 | 已按可见外层容器识别 | ✅ 源码 |
| 问答题 | 多个 textarea | 每个框单独请求模型并填入 | ✅ |
| 排序/匹配 | `.sortable-list-wrapper` + `.sequence-reply-view-item-text` | 只显示正确顺序，不自动拖拽 | 🧭 源码 |
| 听力选择 | 音频 + 多道选择题 | 先转写音频，再把转写+题目给模型 | ⚠️ 依赖 ASR |
| 视频+题目 | `<video>` + 选择题/填空/问答题（如 “Watch the video again and correct the false statements”） | 先转写音轨并把原文作为材料，再按题型作答；转写失败则停止，不凭题干猜答案 | ⚠️ 依赖 ASR |
| 纯视频 | 只有 `<video>` | 播放到结束，再进入下一子模块 | ⚠️ 依赖编解码 |
| 口语上传 | `input[type=file]` + Speaking task / 录音上传 | 生成 TTS 音频写入上传框，停在提交前 | ✅ 依赖 TTS |
| 讨论区（course-v2） | `.ds-discussion-recordList` + `.ds-discussion-bottom` 里的 `textarea`（占位符“说点什么…”）与 `.btns-submit` 下的「发 布」按钮 | 取题干生成英文回答写入编辑器；按钮在输入后才可点，所以会等它启用；默认不点发布，开启自动提交时点「发 布」 | ⚠️ 发布后公开，建议保持手动 |
| 朗读评分/dubbing | `.button-record` / `.record-icon`；单词朗读页可能是 `.dialog-follow-question-wrapper > .question-reply-content` | 逐句 TTS → 模拟麦克风 → 录音并读分，停在提交前 | ✅ 依赖 TTS |
| 角色扮演/roleplay | `.question-role-play`；Step 1 `.role-list .role`，Step 2 `.role-reply` + `.record-seat svg` | 自动选角色；逐句按 `.list-item-review.active` 同步配音，每句用独立麦克风流，逐段读分，停在提交前 | ✅ 依赖 TTS |
| Word bank/纯内容 | 无输入、无题目 | 无题内容页返回 content，自动切下一个 Tab | ✅ 源码 |
| 自评表（Self-evaluation） | `.evaluation-slider-reply-component-wrapper_option` + 0–4 档 `span` | 每个维度点最高档，再走正常提交 | ✅ |
| 仅 App 端题型 | 正文“该题型暂不支持pc端，请在app端查看”（如 AI dialogue） | 记“仅支持 App 端，已跳过”，不再当成无题目页空等 | ✅ |
| 登录页/门户页 | 密码框 / sso / portal | 提示先登录后停止 | ✅ |
| 视频源不可用 | `.video-js` 存在但无 `<video>` 源 | 按内容页跳过，不记录未识别 | ✅ |
| 一活动多小题 | 底部「上一题 / 下一题」，同一子标签内切换小题（如 Pronunciation › Oral practice 1：先朗读，再选重音变化的单词） | 小题做完点「下一题」继续留在本活动，做满后再提交并切子标签；只认「下一题/下一小题」这类，不会误点「下一步/下一节」 | ✅ 源码 |
| 其它未知题型 | 无匹配控件 | 保存页面 + AI 网页兜底 | ✅ 源码 |

## 2. 模型上下文规则

**不能只发题干和选项。**

### 2.1 阅读题

必须附：

- 文章正文
- Directions
- 题干
- 选项

实现：页面 Agent 的 `pageContextForModel()` 从 `main` / `.question-wrap` 等容器提取正文，去掉题目、选项、目录、导航、评论和面板，作为 `/api/answer` 的 `context`。

### 2.2 听力题

必须附：

- 音频转写文本
- 题目和选项
- 多题页面要带当前页所有题目（逐题调用时，至少每道题都带同一份转写）

实现：`questionForModel` 追加 `[听力原文]`，并同时把转写放入 `context`。

### 2.3 视频题

先提取视频音轨并转写；只有拿到视频文本后才请求答案。

必须附：

- 视频音轨转写
- 题干和选项
- 视频相关 Directions

实现：`transcribeVideoAudio()` 后：

- `questionForModel` 追加 `[视频内容转写]`
- `/api/answer` 的 `context` 再带一份 `[视频内容转写]`
- 如果视频音轨无法下载/转写，停在当前页，不根据题干和选项猜答案

### 2.4 多题一页

同一页有多道选择题时：

- 逐组作答
- 每组都携带同一份文章/音频/视频上下文
- 不能只用“当前题干 + 当前选项”覆盖掉阅读材料

### 2.5 填空/排序

- 填空：附文章正文和摘要上下文
- 排序：附文章正文，让模型按文章顺序输出字母序列

## 3. 排序题的当前策略

排序组件对合成鼠标事件不稳定，自动拖拽会打乱页面顺序。

当前源码策略：

```text
模型给出顺序
  → 面板/日志显示“正确答案：C → A → D → F → B → E”
  → 不自动拖拽
  → 等用户手动拖拽后提交
```

优点：不会破坏页面状态。缺点：不是完全自动。

## 4. 安全边界

以下操作永远不自动执行：

- 提交
- 交卷
- 发布讨论
- 评分提交
- 结束/完成课程

讨论区只填内容；口语只写上传框；排序只显示答案；roleplay/dubbing 使用合成语音录制，并在提交前停止。

## 5. 已知问题

1. 原生 radio 多组仍可能走 AI 兜底，未做批量结构化作答。
2. 多题一页时，部分页面的题目组选择器不是 `.question-common-abs-choice`，需要按实际模板补。
3. 听力/视频题依赖 ASR；打包版未内置 `faster-whisper`。
4. 视频编解码不支持时只能跳过，不能真正“看完”。
5. 排序自动拖拽已关闭，后续如果恢复，需要独立适配器与录制回放测试。
6. role-play 的录音依赖页面自己的逐句录音器；浏览器必须带 `--autoplay-policy=no-user-gesture-required` 启动（启动器已内置），否则 `AudioContext` 处于 suspended，录到的全是静音、得分为 0。
7. role-play 的录音器在每段结束时会把“麦克风流”的音轨 stop 掉，所以每一句都必须换一条新的 `MediaStream`（页面 Agent 已按句重建），共用一条流会导致第二句起录音启动超时。
8. 页面把角色选中后，第 2 页偶尔是空白（对话数据没渲染）；此时 Agent 会记一条告警并跳过该题，不会中断整轮。
