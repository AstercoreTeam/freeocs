# 学习通模块

学习通（超星）通过浏览器扩展连接已登录的网页，由页面 Agent 自动播放课程视频、处理视频弹题，并识别章节测验/作业/考试题目交给 FreeOCS 配置的文本模型作答。

## 使用前

1. 安装 FreeOCS 浏览器扩展（设置 → 操作指南 → 浏览器扩展），并使用该浏览器登录学习通。
2. 配置全局文本模型（设置 → 大模型）。
3. 打开学习通课程页，在“应用与插件”中启动“学习通”，或直接点页面右下角的悬浮面板“开始”。

## 支持页面

- 新版课程页：`mooc2-ans.chaoxing.com/mooc2-ans/mycourse/stu?...`
- 旧版章节学习页：`mooc1.chaoxing.com/mycourse/studentstudy?...`（含同源 `knowledge/cards` 与视频 iframe）
- 视频播放页：`.../ananas/modules/video/index.html?...`
- 章节测验/作业/考试：`.../work/...`、`.../exam/...`

## 行为

- 课程目录：扫描同源 iframe 里的 `div.chapter_item[id^="cur"]`（章节列表异步加载在 `studentcourse`），识别 `.icon_yiwanc` 完成标记，打开第一个未完成章节。
- 章节学习：在同源 iframe 中查找视频并播放到结束；处理视频弹题；遇到题目进入答题。
- 作业/测验：点击 `li[onclick="addChoice"]`；若合成点击被忽略，直接把答案写入隐藏字段 `#answer<qid>` 并标记选中。
- 视频：静音播放（可设置），按设定倍速；播放中反复检查弹题。
- 编解码：FreeOCS 默认内置 Thorium 138（Chromium 分支，带 H.264/AAC）；如果换回标准 Chromium 快照，学习通 MP4 视频会提示安装 Flash。修改 UA 不会补编解码器。
- 视频弹题：读取 `.ans-videoquiz` 题干和 `.ans-videoquiz-opt` 选项，交给模型作答，再点 `a.ans-videoquiz-submit`；无法作答时尝试“跳过”，否则暂停等待人工。
- 测验/作业/考试：按 `.TiMu` 识别单选、多选、判断、填空、简答；逐题作答。
- 字体反爬：自动还原 `font-cxsecret` 的常见替换字（如“共呣国”→“共和国”）。
- 鼠标离开保护：拦截播放器的 `mouseout` 暂停，并在播放期间定时派发合成鼠标事件；鼠标移出页面不会暂停视频。
- 答案查看页（`selectWorkQuestionYiPiYue` 或含 `.newAnswerBx`）不会重复作答。
- 页面跳转页（`/mycourse/transfer`）会等待，不会误判为“不支持”。
- 安全：默认不提交；答完停在提交页。开启 `auto_submit` 后才会点击提交和确认。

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
- `allow_short_answer`：是否处理主观题。
- `max_questions_per_page`：单页最多处理题数。
- `answer_timeout` / `answer_temperature`：模型超时与温度。
- `click_interval_ms` / `click_jitter_ms`：点击节奏。

## 已知限制

- 依赖浏览器扩展和已登录页面；学习通改版会导致选择器失效。
- 视频进度由学习通服务端记录，播放到结束不等于一定计入有效时长；倍速过高可能不计入。
- 弹题结构随播放器版本变化；无法识别时会暂停，等待人工处理。
- 连线、排序、口语等复杂题型暂不自动作答；会停在提交前。
- 视频与题目页面必须能通过同源 iframe 访问；跨域播放器需要单独适配。

## 测试

```bash
.venv/Scripts/python.exe -m pytest tests/test_chaoxing.py -q
```

测试使用 fake 浏览器桥和 fake LLM，不需要真实学习通账号。
