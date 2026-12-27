# 学习通模块

学习通（超星）通过浏览器扩展连接已登录的网页，由页面 Agent 自动播放课程视频、处理视频弹题，并识别章节测验/作业/考试题目交给 llmFWL 配置的文本模型作答。

## 使用前

1. 安装 llmFWL 浏览器扩展（设置 → 操作指南 → 浏览器扩展），并使用该浏览器登录学习通。
2. 配置全局文本模型（设置 → 大模型）。
3. 打开学习通课程页，在“应用与插件”中启动“学习通”，或直接点页面右下角的悬浮面板“开始”。

## 支持页面

- 新版课程页：`mooc2-ans.chaoxing.com/mooc2-ans/mycourse/stu?...`
- 旧版章节学习页：`mooc1.chaoxing.com/mycourse/studentstudy?...`（含同源 `knowledge/cards` 与视频 iframe）
- 视频播放页：`.../ananas/modules/video/index.html?...`
- 章节测验/作业/考试：`.../work/...`、`.../exam/...`

## 行为

- 课程目录：扫描同源 iframe 里的 `div.chapter_item[id^="cur"]`（章节列表异步加载在 `studentcourse`），识别 `.icon_yiwanc` 完成标记，打开第一个未完成章节。
- 章节任务点：mooc2 新版章节学习页用顶部 `#prev_tab li#dctN` 标签切换本章的任务点（每个标签加载 `knowledge/cards?num=N-1`）。Agent 读取当前任务点卡片 `.ans-attach-ct` 的状态：卡片带 `ans-job-finished`，或 `.ans-job-icon` 的 `aria-label="任务点已完成"` 时直接跳过该任务点——不点播放、不触发视频加载、不重复答题或浏览文档；未完成的任务点才执行播放/浏览/答题。跳过或处理完当前任务点后点下一个任务点标签，直到本章所有任务点都完成或处理过。
- 章节推进：本章任务点全部处理完后，优先从右侧目录 `.posCatalog_select` 里找下一个没有 `.icon_Completed` 的未完成章节并直接点击（自动跳过已完成章节，本轮处理过的章节记在 sessionStorage，随模块 `revision` 重置，防止来回跳）；目录不存在或点击后页面无变化时退回点击 `#prevNextFocusNext`（mooc2 的“下一节”，`PCount.next`）。已提交的答案查看页只跳过、不停止。点“下一节”遇到“当前章节还有任务点未完成，是否去完成？”弹窗（`.jobFinishTip`）时继续选择“下一节”。
- 作业/测验：点击 `li[onclick="addChoice"]`；若合成点击被忽略，直接把答案写入隐藏字段 `#answer<qid>` 并标记选中。
- 提交确认：学习通的确认框是 `.popDiv.Marking`（提示 / 确认提交？ / 提交 / 取消），只在弹窗内部点“提交”；提交成功后通过作业 iframe 的 `selectWorkQuestionYiPiYue` / “本次成绩” / “已完成” 判断结果，确认后再继续下一节。
- 空答案保护：模型返回空响应时后端最多重试一次；页面 Agent 回填后会重新核对每道题是否真的选中选项或填入内容。只要还有未填写/无法识别/回填失败的题目，就停止并提示“答题未完成，已阻止提交”，**不会点击提交或确认按钮**；遇到 HTTP 401/403 等模型认证或配置错误时还会立即停止，不再逐题重复请求。
- 视频：静音播放（可设置），按设定倍速；播放中反复检查弹题。
- 线路切换：遇到“视频因格式不支持或者服务器或网络的问题无法加载 / 您可以尝试其他线路”时，自动依次尝试“公网1 / 公网2 / 线路N”中未尝试的线路，全部试过一轮后重置再试一轮；只有所有可用线路都无法恢复时才进入刷新重试。
- 刷新重播：全部线路失败后自动刷新页面并重新播放同一个视频。首次失败立即刷新；刷新后的重试只重新播放并检查结果，不再重复全线路切换；仍失败时每次等待 10 秒再刷新下一次，最多刷新重播 10 次。重试状态保存在 `sessionStorage` 并绑定模块 revision、任务点和视频序号，刷新后会自动切回上次失败的任务点继续重播；中途恢复并播放完成、检测到任务点已完成或手动停止时会清除重试状态。第 10 次仍失败时发出 `stopped` 事件并暂停整个自动化进程，不会继续切换任务点或下一节，面板显示“已暂停进程”。
- 编解码：llmFWL 默认内置 Thorium 138（Chromium 分支，带 H.264/AAC）；如果换回标准 Chromium 快照，学习通 MP4 视频会提示安装 Flash。修改 UA 不会补编解码器。
- 视频弹题：读取 `.ans-videoquiz` 题干和 `.ans-videoquiz-opt` 选项，交给模型作答，再点 `a.ans-videoquiz-submit`；无法作答时尝试“跳过”，否则暂停等待人工。
- 测验/作业/考试：按 `.TiMu` 识别单选、多选、判断、填空、简答；逐题作答。
- 题目识别：默认截取题目区域（`captureVisibleTab` + 按元素位置裁剪、2× 放大）交给本地 OCR（`media.ocr` / RapidOCR），把识别出的干净文字发给模型。学习通的 `font-cxsecret` 只在“做题页”把真字替换成生僻字，截图是字体渲染后的真实文字，因此 OCR 能绕开反爬。OCR 不可用或识别不完整时自动回退 DOM 文本。
- 字体反爬：关闭 `ocr_questions` 时，仍使用内置的少量 `font-cxsecret` 替换字表还原；未收录的替换字会保留生僻字，答题准确率会下降。
- 鼠标离开保护：拦截播放器的 `mouseout` 暂停，并在播放期间定时派发合成鼠标事件；鼠标移出页面不会暂停视频。
- 答案查看页（`selectWorkQuestionYiPiYue` 或含 `.newAnswerBx`）不会重复作答。
- 页面跳转页（`/mycourse/transfer`）会等待，不会误判为“不支持”。
- 安全：默认不提交；答完停在提交页。开启 `auto_submit` 后才会点击提交和确认。
- 自动提交安全闸：即使开启 `auto_submit`，提交前也会检查本页所有题目是否已有有效答案；模型报错、返回空内容、未回填成功或题型不支持时一律停在当前页，不提交半成品/空白答卷。提交前检查不通过时状态为“答题未完成，已阻止提交”，后端同时停止本轮运行。

## 已验证

- 用保存下来的真实课程页 `studentcourse` 验证：146 个章节，正确识别 `1.1` 已完成、`1.2` 待完成。
- 用保存下来的真实作业页验证：3 道题（1 单选 + 2 判断），题干字体解码、选项字母/文本、题型识别均正确。
- 用 video.js + `.ans-videoquiz` 模板验证：播放到结束、弹题选中、提交并关闭。
- 同源 iframe 内的题目可被顶层页面识别并作答。

## 设置

- `play_video`：自动播放视频。
- `mute_video`：播放时静音（默认开启，避免浏览器自动播放拦截）。
- `keep_mouse_active`：鼠标离开页面时保持播放（默认开启；拦截播放器的 mouseout 暂停）。
- `playback_rate`：视频倍速，0.5–4×，默认 1×。
- `keep_playback_rate`：强制保持倍速（默认开启），播放器把倍速改回 1× 时会自动恢复。
- `auto_next_chapter`：完成一节后尝试进入下一节。
- `auto_submit`：自动提交（默认关闭）。
- `ocr_questions`：题目截图 OCR 识别（默认开启）。关闭后只用 DOM 文本，遇到未解码的 `font-cxsecret` 替换字会明显降低准确率。
- `allow_short_answer`：是否处理主观题。
- `max_questions_per_page`：单页最多处理题数。
- `answer_timeout` / `answer_temperature`：模型超时与温度。
- `click_interval_ms` / `click_jitter_ms`：点击节奏。

## 已知限制

- 依赖浏览器扩展和已登录页面；学习通改版会导致选择器失效。
- 任务点是否已完成按学习通页面自己的标记判断（`.ans-attach-ct.ans-job-finished`、`.ans-job-icon[aria-label="任务点已完成"]`、目录 `.icon_Completed`）；页面显示已完成后服务端是否最终计入仍以学习通为准。
- 同一章的任务点切换依赖 mooc2 的 `#prev_tab li#dctN`（`changeDisplayContent`）与 `knowledge/cards?num=N-1`；旧版页面没有这些标签时退回逐页处理并点“下一节”。
- 视频进度由学习通服务端记录，播放到结束不等于一定计入有效时长；倍速过高可能不计入。
- 弹题结构随播放器版本变化；无法识别时会暂停，等待人工处理。
- 连线、排序、口语等复杂题型暂不自动作答；会停在提交前。
- 视频与题目页面必须能通过同源 iframe 访问；跨域播放器需要单独适配。
- `mooc2-ans.chaoxing.com/.../mycourse/stu` 的章节列表在 `studentcourse` iframe 中，该 iframe 不设置 `document.domain`，而外层页面设置了 `document.domain=chaoxing.com`，顶层 Agent 无法读取。请直接在任意章节学习页（`/mycourse/studentstudy?...`）点“开始”，不要在课程首页启动。
- 字体反爬：默认用截图 OCR 规避；关闭 `ocr_questions` 时只内置少量替换字，准确率会下降。
- 截图 OCR 依赖浏览器窗口可见（`captureVisibleTab` 只能截当前活动标签页）；浏览器最小化或目标标签页不在前台时会退回 DOM 文本。

## 测试

```bash
.venv/Scripts/python.exe -m pytest tests/test_chaoxing.py -q
.venv/Scripts/python.exe scripts/smoke_chaoxing_nav.py         # 需要 data/chromium/thorium.exe
.venv/Scripts/python.exe scripts/smoke_chaoxing_taskpoints.py  # 需要 data/chromium/thorium.exe
.venv/Scripts/python.exe scripts/smoke_chaoxing_no_blank_submit.py  # 401/空答案/部分失败均不提交
.venv/Scripts/python.exe scripts/smoke_chaoxing_video_refresh.py   # 线路全失败后刷新重播，10 次仍失败暂停
```

`smoke_chaoxing_nav.py` 用 mock 章节页验证：已提交作业页跳过作答后仍会点“下一节”，并连续推进到下一章。

`smoke_chaoxing_taskpoints.py` 用 mock 的 mooc2 章节页验证（Playwright 无头 Thorium）：已完成的视频任务点被跳过且不触发播放、切到第 2 个未完成任务点作答并自动提交、通过目录跳过已完成章节并继续到下一个未完成章节，全部处理完报“所有章节都已完成”。

`smoke_chaoxing_no_blank_submit.py` 用 mock 题目页验证自动提交安全闸：模型 401 时批量请求只发 1 次且不再逐题重试；模型返回空答案或只返回部分答案时，未填写的题目会阻止提交，`auto_submit=true` 下也不会点击提交/确认。

`smoke_chaoxing_video_refresh.py` 用 mock 的 mooc2 双任务点章节页验证视频刷新重试：所有线路都失败时刷新页面并切回上次失败的任务点重播；连续失败时每次等待 10 秒（共 10 次刷新重播），第 10 次仍失败后发出 `stopped` 并清空重试状态；另验证中途第 3 次刷新恢复可播放时会清除重试状态并继续完成。

## 答题流程（截图 OCR + 分批）

1. 先数题：`questionRoots()` 统计本页题目数量；
2. 逐题截图：滚到题目可见位置，用扩展截图按元素区域裁剪（`captureElement`）；
3. 逐题 OCR：截图放大后送 `media.ocr`，用 `parse_ocr_question` 还原题干/选项/题型（DOM 是混淆字体，只作兜底）；
4. 分批请求模型：每批不超过 `max_questions_per_batch`（默认 6）道题，一次调用返回整批答案；
   - 题目日志：`question_log`（设置 → 学习通，**默认关闭**）开启后，OCR 原文与答案按天写入
     `package-data/chaoxing/question-log/YYYY-MM-DD.jsonl`，一行一条 `{"kind":"ocr"|"answer", ...}`；
5. 逐题回填：按批回填，超过 6 题的留在下一批，依次推进；批请求失败时回到逐题请求。

## 跳过视频 / 跳过答题

在模块控制台（控制台 → 设置）里勾选，配置写入模块设置：

- **跳过视频**：遇到视频任务点不播放，直接进入下一项（任务点可能不计入完成度）；
- **跳过答题**：遇到章节测验/作业不答题，直接进入下一项（成绩可能受影响）。
