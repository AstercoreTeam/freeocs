# 19 OneClass

OneClass（`stu.oneclass.cn`）精讲计划模块。本文记录实际页面结构、状态机与安全边界。

## 1. 页面结构

| 路径 | 作用 | 关键数据 |
| --- | --- | --- |
| `/plan/index` | 精讲计划页 | 内联脚本 `var weekList = [...]`，含每周题目 id、`type`、`typename`、`isfinish`、`times`、`answertotal` |
| `/plan/exercise?id=<id>&week=<n>` | 练习页 | 全局 `info`（`type`、`id`、`parse` 听力原文、`topic` 词数限制、`audioFile`） |
| `/plan/analysis?id=<id>&week=<n>` | 提交后的解析页 | 自动继续的跳板 |
| `/plan/explain?id=<id>` | 精听页 | 逐句高亮原文，不做自动作答 |

练习页是服务端渲染 + jQuery，不是 SPA。提交按钮调用页面自己的 `submit()`，随后跳转
`/plan/analysis`。

## 2. 题型矩阵

`info.type` 是题型的事实来源；页面改版时优先看它，不要只看 DOM。

| type | 题型 | 页面控件 | 作答方式 |
| --- | --- | --- | --- |
| 4 | 选词填空 | 下拉版：`.under_line .blank_select`；拖拽版：`.under_line` 拖拽槽 + `#dropzone .fill_options[data-word]` | 有下拉时写 `select.value` 并触发 `change`（`submit()` 读的就是它）；没有下拉时用**虚拟鼠标**把词条拖进空位 |
| 6 | 段落匹配 | 左栏 `.question_options.match[data-option]`，右栏 `.question_list li .question_letter` | 把段落字母写入 `.question_letter` |
| 15 | 作文 | `#answertext` | 生成短文，遵守 `info.topic.minWordCount/maxWordCount` |
| 16 | 翻译 | `#answertext` | 中译英 |
| 18 | 阅读理解 | 左栏文章 + 右栏 `.question_list li.detailItem` 单选 | 点选 `input[type=radio][value=A/B/C/D]` |
| 19/30/31/32 | 听力（新闻/长对话/篇章/演讲） | `.question_options.detailItem` 单选 + `#questionAudio` | 优先用 `info.sentencejson` 的完整听力原文（末尾含小题），缺失时回退 `info.parse`；均无原文时再下载音频转写 |

### 2.1 选词填空的两种页面

同一道 type 4 有两种渲染，用「空位里有没有 `select`」区分：

- **下拉版**（当前线上）：`.under_line` 里是 `<select class="blank_select">`，页面自己的 `submit()`
  读的是 `select.value`。写入方式：设值 + 派发 `change`，页面会加 `blank_filled`。
- **拖拽版**（部分构建/改版后）：空位是空 `div`，词条在 `#dropzone` 里是 jQuery UI 的
  `draggable`，空位是 `droppable`，`submit()` 读 `.under_line .txt`。直接改 DOM 不会触发
  页面的 `drop` 回调，所以这里用虚拟鼠标：`mousedown(词条) → document.mousemove × N →
  mouseup(空位)`，参考 U校园模块的 `dragSortable`。

虚拟鼠标的两个坑（都已处理）：

- jQuery UI 读 `event.pageX/pageY` 和 `event.which`，`MouseEvent` 构造器不会填这三个，
  必须用 `Object.defineProperty` 补上，否则拖动跑到左上角、永远命中不了 droppable。
- 拖动阈值：`mousedown` 后要先走一小步（> `distance`）才会进入 dragging。

拖不进去时退回直接写 `.txt`（`submit()` 读 DOM，仍然能提交），并在日志里记一条“拖动失败”。

注意：同一个练习页可能**先渲染下拉、再切成拖拽槽**（页面初始化有异步），所以读取题目时
两种空位都要认（`.blank_select` 或 `.under_line`），不能只判断下拉——否则会出现
「没有读到选词填空的空位或词库」。


## 3. 状态机

```text
计划页
  └─ 选下一题（weekList + 跳过已提交 + 跳过本次手动“下一个”）
       └─ 当前周没有未完成 → auto_next_week → 切到下一个未锁定的周 → 重新选题
            └─ 进入 /plan/exercise
                 ├─ 有 sessionStorage 缓存 → 直接恢复填写
                 ├─ 否则提取 task → 模型 /answer → 填控件
                 ├─ 发送 filled 事件（模块转“等待确认”）
                 └─ 默认停住，不点“完成”
                      └─ 用户提交 → /plan/analysis
                           └─ auto_advance 打开 → 回计划页 → 下一题
```

- 模块按标签页租约保证同一时刻只有一个页面 Agent 作答；页面刷新/跳转后新 Agent
  在 2 秒后接管。
- `sessionStorage` 缓存本次填写的答案，刷新页面不重复调用模型。
- “下一个”会把当前练习 id 加入本次会话的跳过列表，避免计划页再次选中同一题。

### 3.1 自动跳转下一周

计划页的周次是**单页切换**：`#weekbtns a[data-week="0..11"]` 调 `changeWeek(index)`，
只重渲染 `#questionTbody`，URL 不变；`weekList` 里 12 周的数据一次给全。

- 当前周没有未完成的练习时，`auto_next_week`（默认开）会按周次顺序找下一个
  `isLock !== 1` 且还有未完成题目的周，调 `changeWeek` 切过去，再重新选题继续。
- 切周只在页面上发生，随后照常 `navigateTo` 进入该周的练习（URL 带 `week=<n>`），
  所以从练习页回到计划页时周次不会丢。
- 跳过的周（`isLock === 1`，还没到解锁时间）不会碰；全部周都做完才真正停下。
- 关掉 `auto_next_week` 就恢复旧行为：做完当前周就停，提示“当前周已完成”。

### 3.2 不限题数

没有“每次最多 N 题”的上限：一次运行会一直做下去，直到

- 所有未锁定的周都没有未完成练习（agent 发 `finished`），
- 或者你点「停止」。

想中途收手就点停止；想只做一部分，用「下一个」手动控制节奏即可。

## 4. 安全边界

- 默认 `auto_submit=false`：只填答案，不点击“完成”，不调用页面 `submit()`。
- 只有用户显式开启自动提交，才点击“完成”并确认 layui 弹窗。
- 未提交离开练习页会丢失作答，这是 OneClass 自身的行为；模块会在面板提示。
- 不处理 `/exam`、`/question` 等考试/真题页。
- 页面 URL 必须在 `oneclass.cn` 白名单内；音频转写只接受 OneClass 存储域名。

## 5. 已知限制

- 首次作答正确率计入成绩；模型答案不保证正确，必须人工核对。
- 听力原文缺失且未安装 `media.asr` 时，只能靠选项猜测，准确率低。
- 作文若模型两次都超出词数限制，本次会报错跳过，不会强行填入超限内容。
- 页面改版后选择器可能失效；模块会记录“没有读到题目”并停下，不会乱点。

## 6. 开发入口

- `packages/src/oneclass/manifest.json`：manifest、设置项、Agent/面板声明。
- `packages/src/oneclass/backend/module.py`：租约、计划状态、提示词、作答校验、转写。
- `packages/src/oneclass/web/page-agent.js`：页面识别、题目提取、填充、悬浮窗、轮询。
- `packages/src/oneclass/web/panel.js`：应用内控制台面板。
- 测试：`tests/test_oneclass.py`。
