# 15 · WE Learn 模块

> 状态：v0.3.10（目录、课件、听力转写、口语合成、Reading Aloud 逐句朗读、匹配、自动提交、主观题改写、填空题对齐校验与直接填写开关、AI 课件提交按钮兼容、同页不重复提交、录音作业只交一次、备选卡选词、无题干选择题、跳过已完成页面继续推进、双 frame 去重；新版 pagecontrol 课件的内嵌答案直填、写作题范文与编辑弹窗、已提交页识别、提交成功判定修复与重新开始清除记忆；悬浮窗自动提交/直接生成开关与回放录音隐藏视频过滤）
>
> 模块包：[`packages/src/welearn`](../packages/src/welearn)（`id: welearn`）

## 1. 目标与边界

WE Learn（外教社随行课堂）目前有两代课件：经典 `et-*` 自定义元素课件，以及
AI 增强版（`centercourseware…/…AI/unit_01/main6.html`，普通 HTML + `data-controltype`）。
模块做的事情：

1. 课程目录页（`course_info.aspx`）展开单元，进入第一个未完成任务；
2. 识别当前页是 AI 课件、经典课件、测试/作业，还是普通页面；
3. 经典课件优先读取课件自带的答案数据文件，按题型顺序回填；
4. AI 课件按选择题、填空、问答、匹配题分组处理；
5. 听力题用与 U校园 相同的 faster-whisper 转写视频/音频，转写文本作为答题材料；
6. 口语题用 KokoClone 合成语音并替换麦克风输入，驱动网页录音控件；
7. 默认停在提交前；只有用户显式开启自动提交后，才点击提交按钮和确认框。

不在范围内：手机 APP 专属题目（页面出现二维码/“请在 APP 完成录音”）、
排序题、口语自动评分、绕过平台限制。

## 2. 接入方式

与 U校园、智慧树一致：浏览器扩展 + 本地中继 + 页面 Agent。

| 项 | 值 |
| --- | --- |
| manifest `platform` | `web` |
| `requires` | `llm.chat`、`web.bridge` |
| `optional_requires` | `media.asr`（听力转写）、`media.tts`（口语合成） |
| 页面匹配 | `welearn.sflep.com`、`course.sflep.com`、`wetest.sflep.com`、`centercourseware.sflep.com` |
| 面板 | `welearn_console`（模块详情页） |
| 设置节 | `welearn` |

课件本身在 `centercourseware.sflep.com` 的 iframe 里，所以页面 Agent 会在子帧单独注入。
模块按 `client_id` 和 `has_content` 分配租约：有题目的内容帧优先于外层门户页。

模块侧新增 `navigate` 接口（`web.navigate`）：课件 iframe 跨源，点不到外层
`StudyCourse.aspx` 的导航，回目录和绑定目标标签页都交给模块来导航整个标签页。
`freeocs/app.py` 之前构造 `PackageManager` 时没传 `web=self.web`，导致所有模块的
`ctx.web` 都是 `None`，`_choose_target_tab()` 一直返回空、`navigate` 也报“浏览器未连接”，
现在补上了。

### 2.1 面板开关（自动提交 / 直接生成）

WE Learn 悬浮窗加了两个和 U校园 一样的勾选框，改完立即写入模块设置：

| 开关 | 作用 | 设置键 |
| --- | --- | --- |
| 自动提交 | 答完自动点提交（含确认框）；关闭时只回填、不点提交 | `auto_submit` |
| 直接生成 | 填空答案数量对不上/有空值时也照写（可能错位）；默认关闭 | `fill_direct` |

页面通过模块方法 `set-option` 写设置，`poll` 返回的 `settings` 会同步回勾选状态；
`run()` 以面板开关为准，避免面板勾上了却还在用旧快照。

## 3. 页面识别

`web/page-agent.js :: detectPage()`：

| 条件 | 模式 | 处理 |
| --- | --- | --- |
| `/student/course_info.aspx` | `catalog` | 展开单元，进入第一个未完成任务 |
| 存在可见的 `et-*` 元素 | `et` | 读取答案数据并回填 |
| 课件含 `.normal_choice` / `.normal_filling` / `.subjective` | `ai` | AI 增强版课件，用模型回填 |
| 课件含 `div[data-controltype="record"][data-script]` | `ai` | Reading Aloud，逐句朗读（见 §10.1） |
| 存在 `.itemDiv` | `exam` | 用模型逐题作答 |
| 存在按 `name` 分组的单选/多选 | `generic` | 用模型逐组作答 |
| 存在 `[data-solution]` | `solution` | 暂不自动回填 |
| 其他 sflep 页面 | `none` | 只上报状态 |

## 4. 课程目录（`course_info.aspx`）

目录页是 Bootstrap 面板 + Vue 渲染：

```html
<div class="panel panel-default">
  <div class="panel-title"><a>B1U1 The Pursuit of Dreams</a></div>
  <div class="panel-collapse">
    <ul class="stu_testlist">
      <li class="stu_testlist_2" onclick="javascript:StartSCO('m-1-1-1');">
        <i class="fa fa-circle"></i> Theme Exploration
      </li>
    </ul>
  </div>
</div>
```

- 未完成：`i.fa-circle`；已完成：`i.fa-check-circle-o`。
- 任务只出现在展开的面板里，所以点“开始”后先展开所有单元面板（`expandCatalog()`）。
- 取第一个未完成 `li`，`click()` 触发 `StartSCO` 跳到
  `/student/StudyCourse.aspx?cid=…&classid=…&sco=<scoid>`。
- 设置 `auto_enter_task` 关闭时只提示下一个任务，不跳转。

## 5. AI 增强版课件

新版（`…AI/unit_01/main6.html?m-1-1-6`）不使用 `et-*`，而是普通 HTML：

| 控件 | 结构 | 回填 |
| --- | --- | --- |
| 选择题/判断题 | `div[data-controltype="choice"|"multichoice"]`，`[data-itemtype="stem"]` + `[data-itemtype="options"] > li` | `jQuery(li).trigger('click')`，每题重新查询，避免重渲染后句柄失效 |
| 选择题（无题干） | 同上但带 `class="withoutstem"`，没有 `[data-itemtype="stem"]`，题干在选项前面的兄弟节点里（新闻原文 + 编号问题） | 题干取 `[data-itemtype="sn"]` + 该元素之前的兄弟文本（`precedingTextOf()`），其它同正常选择题 |
| 填空题 | `.normal_filling` 内的 `input[type="text"]` | 按容器取带 `【n】` 标记的文本（隐藏输入不计号），请求 `fill`，逐空写入并触发事件；答案数量与空数不一致、或出现空值时整组跳过，避免错位；有词库时优先映射回词库原词 |
| 备选卡选词 | `[data-choosebox]` 里的 `[data-controltype=filling]`：`input[readonly][data-solution]` + `[data-itemtype="myresult"]` | 点 `myresult` 弹出 `#<choosebox>` 备选卡，再点文字匹配的 `.ChooseSheet_cell li`；直接写 `input.value` 不算作答，见 §11.3 |
| 问答/翻译/写作 | `.subjective` 内的 `textarea` | 同一容器合并成一次 `fill` 请求，按答案数组依次写入 |

没有可填写控件的页面（单词表、阅读页、无题视频）会自动点“下节”跳过；有题目但模型没有给出答案、或处理出错时，也会跳到下一节，不再停在当前页。

“下节”走到最后一节、或整轮流程遇到已完成的页面时，会点课件底栏的“返回”（`gobackcmd`，
隐藏时也会用 `jQuery.trigger` 点一次）回到课程目录，由目录页接着进入下一个未完成任务；
没有“返回”时直接跳到 `course_Info.aspx?cid=…`。`cid` 从 `location.href` 或
`document.referrer`（外层 `StudyCourse.aspx` 的地址）里取——课件页自己的 URL 只有
`m-1-1-xx`，取不到 `cid` 时会拼出不带 `cid` 的 `course_info.aspx`，那个页面是坏的。
这样点一次“开始”可以从头一路做完，不用每次手动回目录。

`advanceNext()` 点完“下节”会等 `location.href|pageKey()` 真的变化；4 秒没变化就如实
返回 `false`，调用方转去回目录——否则课件已经把“下节”隐藏了（例如刚交过的卷子），
旧代码照样返回“成功”，整轮流程停在原地。

`.testresult` 的判断只认真的出了结果页（`#___examQuestionCount` 大于 0，或文本里有
`n/m` 形式的正确率）。AI 课件里“操练”等页面也带一个 0/0 的空 `.testresult`，按旧逻辑
会被当成结果页整页跳过。

悬浮窗可拖动标题栏移动，位置由后端 `package-data/welearn/agent-state.json` 保存（`panelPosition`）；双击标题栏复位。

`data-restoremodel="first"` 的题默认选中第一项，回填前不依赖该状态；点击前会重新读取
`data-choiced`，只点目标选项。

课件自身会把作答存到 `localStorage`（键形如
`<uid>_<bookid>_<sco>_<questionid>`），刷新后可恢复；Agent 只写不提交。

### 5.1 2026 AI 增强版 pagecontrol 课件（新版结构）

`2026` 版 AI 增强版课件仍加载 `centercourseware.sflep.com/…AI/unit_01/mainN.html`，但 DOM 和
旧版 `.normal_choice` / `.normal_filling` 不同：一个 `pagecontrol` 里按 `li[data-controltype="page"]`
存放当前节内容，题型用 `data-controltype` 标注，正确答案通常直接嵌在 DOM 中：

| 控件 | 结构与答案来源 | 回填方式 |
| --- | --- | --- |
| `filling` | `div[data-controltype="filling"]` 内 `input[data-itemtype="input"][data-solution]`；多答案以 `isblur` 分隔符（通常是 `/`）分开 | 取第一个答案候选直接写入，触发 `focus/input/keyup/change/blur/blur`；不调用模型。`ChooseBox` 内的选词填空仍走 §11.3 点击备选卡 |
| `fillinglong` | `div[data-controltype="fillinglong"]` 内 `textarea[data-itemtype="textarea"]`；无 `data-solution` 时同题 `[data-itemtype="result"]` 常含参考答案/要点 | 先用 `data-solution`，否则取同题隐藏 `result` 文本（去掉 `•` 和 `(Answers may vary.)` 前缀）；只剩 `(Answers may vary.)` 的开放题在模型不可用时用贴合题意的兜底回答 |
| `choice` / `multichoice` | `div[data-controltype="choice"|"multichoice"]`，正确选项的 `<li>` 带 `data-solution` 属性（值可能为空串） | 读取带 `data-solution` 的选项下标直接点击正确项；单选若已选对不重复点，多选按当前 `data-choiced` 与目标集合的差量点击；无正确标记时才回退模型 |
| `writing` | `div[data-controltype="writing"]` 的 `textarea` 和提交按钮在 `.writting_pageBox` 弹窗里，初始隐藏；题目要求放 `data-question`；页面 `.samplePageBox .samplecon` 带课件范文 | 先点 `.writing_create` / `.writing_edit` 打开编辑器（jQuery ready 未绑定时会重试一次），优先用范文填满字数，否则请求模型作文（不足 `no less than N words` 时重试一次）；模型失败不中断整页 |
| 已提交页 | `li[data-controltype="page"]` 内的题型控件都带 `data-submitted`；`input[type=text][data-solution]` 本身不能区分（提交页会加 `readonly` 且无 `data-submitted` 也可由提交状态判断；选词卡除外） | `pageAlreadySubmitted()` 为真时不再调用模型、不再点提交，直接标记已处理并进入下一节 |

本章节不依赖模型的两类关键修复：

- **提交成功判定**：旧 `submittedNow()` 把所有 `[data-model*="已提交"]` 元素都当成已提交，但写作页
  `submitinfo` 的 `data-model` 模板本来就含“您已提交[SubmitCount]次”，导致刚点 Submit 还没确认
  就误判成功并跳走，习作其实没交上。现在只认渲染后的实际文本（仍是“尚未提交。”就继续等确认框），
  并在同一个轮询里同时检测确认框、拒绝提示和 `data-submitted`；点击确认后等待真实提交状态，
  不再先固定等 5~6 秒。
- **重新开始清除记忆**：`store.save()` 合并两个 frame 的 `handledPages` 时会用远端旧值把本地清空
  又盖回来，且 `clearHandled()` 不等待保存。现在显式清空（`{}`）优先覆盖远端并等待
  `store.commit()`，确保重新点“开始”后此前误标/需重试的页面会重新进入。

实测：新版课程 218 个任务中，`filling` / `fillinglong` / `choice` / `multichoice` / 写作 / 选择卡
题型均由页面内嵌答案直接完成；`m-1-1-33 Self Test 1` 自动提交首次正确率 100%；`m-1-3-34
Self Test 2` 的 4 道选择 + 10 个选词卡 + 10 个匹配题全部完成并自动提交；`m-1-4-1` 开放题在
模型不可用时由兜底回答完成；`m-1-1-26` 写作自动打开编辑器填写 134 词范文并提交成功。

## 6. 答案数据

课件答案数据是课件包里的静态 HTML，节点形如：

```html
<et-choice key="B"> ... </et-choice>
<et-blank>answer|备用答案</et-blank>
<et-tof key="T"> ... </et-tof>
```

地址按以下顺序尝试（均在 `centercourseware.sflep.com`，与课件同源）：

1. `https://centercourseware.sflep.com/<课程目录>/data/<hash 标识>.html`
   （hash 形如 `#/1/1-1-1`，取 `#` 后到 `?` 前的一段）；
2. `https://centercourseware.sflep.com/<课程目录>/data.html`；
3. `resource/manifest.xml`：按 `identifier` 找到 `file` 的 `href`，再取该文件。

解析时按题型分组，跳过 `et-mobile-only` 里的移动端副本（桌面端网页只渲染网页副本）。
回填时按同题型的可见元素顺序对齐；数量不一致会记录警告，仍按顺序填较少的数量，
不会盲填到别的题目上。

## 7. 回填契约

| 题型 | 页面控件 | 回填方式 |
| --- | --- | --- |
| `et-choice` | `li` 或直接子 `span` | 按 key（字母或数字）点击对应选项；多选逐个点击 |
| `et-tof` | `span.controls span`（T/F 两个） | 按 key 点击第 1/2 个 |
| `et-blank` | `span.blank` 或 `textarea` | 写入文本并触发 `input/keyup/change/blur`，尝试 `angular.$apply` |
| `et-select` | `select` | 设值为 `choice<key>`，找不到时按选项文本匹配 |

每次填写之间等待设置里的「填写间隔」，避免 Angular 还没完成渲染就操作下一个控件。

填空题还有一个独立开关 **`fill_direct`（默认关闭）**：模型返回的答案数量与空数不一致、或含空值时，
默认跳过该组以免错位；勾选后按顺序尽量写入（可能错位），适合“宁可贵在填满”的场景。

## 8. 模型路径

- 练习页没有答案数据、且设置允许时：逐题把最近的题干容器文字和选项交给
  `llm.chat`，只回填选择题；填空题保持原样，避免把上下文猜错。
- 测试/作业页（`.itemDiv`）：单选/多选按 `input` 分组，题干取整题文字并去掉选项文本，
  填空取 `textarea` / `input[type=text]`。
- 新版网页题组（`generic`）：按 `name` 分组，容器需匹配 `.question` / `.item` / `fieldset`
  等语义节点且文字足够长；没有明确容器或只有单个选项的组会跳过，避免误点页面其他控件。
- 模型返回值必须是 `{"answers":["..."]}`；首次格式错误会重试一次。

模型只负责给答案，点击和填写仍由页面 Agent 在浏览器里完成。

### 主观题改写

问答、简答、翻译、写作、口语稿默认不照抄标答/原文：

- 用学生自己的话改写，保留关键点；
- 过长的答案主动压缩，英文最多 120 词、中文最多 180 字（可调）；
- 允许少量不影响理解的小瑕疵，但不故意写错、不改变原意；
- 选择题、填空题等客观题仍按标准答案回填。

设置项 `subjective_rewrite`（默认开）、`subjective_max_words`（默认 120）。

### 自动提交

- 专属设置 `auto_submit`，默认关闭；面板、控制台、首页快捷配置都能勾选。
- 打开后，Agent 在回填/录音/匹配完成后直接点击提交按钮
  （`#spSubmit`、`input[type=submit]`、`.cmd_submit` 或文字“提交/交卷”），
  出现二次确认框会自动点“确定/确认/是”。
- 关闭时保持停在提交前，不替用户提交。
- 勾选后没有二次确认，提交前请确认页面内容。
- 新增 `auto_advance`（默认开）：提交成功后等待结果，自动点击课件里的“下节”
  （`.nextcmd`），继续下一个任务；没有“下节”时停留在当前页。

## 9. 听力转写

与 U校园 共用 `media.asr`（faster-whisper）：

1. `mediaSources()` 收集可见的 `<video>` / `<audio>` 的 http(s) 地址，并忽略
   “回放录音”容器（`data-xcontainerreplayvideo` / `data-xcontainerreplayaudio` 等）
   里的隐藏视频和音频，避免对无效回放地址做无谓转写；
2. 过滤 UI 音效 `t.mp3`、`f.mp3`、`empty.mp3`，最多转写 2 个来源；
3. 依次尝试三种取音频方式（任一成功即转写）：
   - **页面内 fetch**（`credentials: include`，8 秒超时）：保留页面 Cookie 与 Referer；
   - **扩展后台 fetch**（`/api/media/fetch`，30 秒超时）：由 MV3 service worker 带 Cookie
     跨站读取，绕过页面的 CORS 限制；
   - **服务器下载**（`/api/module/welearn/transcribe-url`，带 `Referer`）：兼容公开 CDN 地址；
4. 三者都失败时，错误会汇总成“页面读取：…；扩展读取：…；服务器下载：…”写进模块日志；
   服务器返回 404 时会提示“可能需要登录、链接已过期，或该资源只能在页面内播放”；
5. 结果按 URL 缓存（页面内 `TRANSCRIPT_CACHE` + 模块内 20 条缓存）；
6. 转写文本作为 `material` 附加到填空/选择/问答请求里；
7. 扩展必须是最新版本：Chromium 会缓存未打包扩展的 service worker，升级后**只重启浏览器仍会跑旧代码**，
   表现为“扩展读取：本地服务请求失败”。应用启动时会比对 `data/extension/chromium/manifest.json`
   的版本，版本变化时自动把 `<profile>/Default/Service Worker` 改名清掉；
   若浏览器正在运行、目录被占用，日志会提示“扩展已更新…关闭浏览器后重新打开即可生效”，
   界面在扩展版本与部署版本不一致时提示“请在 chrome://extensions 点重新加载”。
   日志里的“正在转写视频：<地址>”可用于核对 404 的媒体地址是否真的失效。

真实验证：B1U1 `Viewing & Listening` 的 `u1-1-movie.mp4`（122 秒）转写出 1846 字符，
耗时约 36 秒；`t.mp3` 这类音效返回空文本属正常。

## 10. 口语合成

复用 `media.tts`（默认 KokoClone）：

1. 找到网页录音控件（`[data-xbindclick="record"]`、`.record_voice` 或“录制语音”按钮）；
2. 页面上出现“请在 WE Learn APP 完成录音”时直接跳过并记录限制（AI 增强版口语页属于此类）；
3. 请求模型生成一段可直接朗读的英文答案；
4. 调 `/api/module/welearn/tts` 合成 MP3（KokoClone WAV 会经 ffmpeg 转 MP3）；
5. 用 `AudioContext.createMediaStreamDestination()` 生成 MediaStream，
   临时替换 `navigator.mediaDevices.getUserMedia`；
6. 点击录音 → 播放合成音频 → 再点一次结束，录音控件会正常拿到波形并上传。

该流程只对“网页可录音”的题目有效；要求 APP 录音的页面无法在浏览器里完成。

### 10.1 Reading Aloud（逐句朗读）

`Reading & Interacting > Reading Aloud` 是另一种录音题：一句一个
`div[data-controltype="record"][data-script]`，总共 6 句，每句允许 3 次。

- `data-script` 就是这一句原文，直接交给 TTS 合成，不需要问模型写稿；
- 点一次开始录 → 播完合成音频 → 再点一次结束，平台上传后给控件加 `data-recorded`；
- 这一版课件把讯飞评分整段注释掉了（`adlcontrols_app.js` 里“讯飞单词评估”都在
  `/* */` 里），所以录完只会置 `data-recorded` 并显示回放，**不会出分**，`0/3`
  是历史遗留的计数器、不会变。Agent 以 `data-recorded` 作为成功信号，不再等分数。

两个踩过的坑：

1. 这个录音器不在课件 iframe 里，而是顶层页面的 `Script/recorder/recorder.js`
   （`InitRecord`/`StopRecord`/`StartSCO` 都在 `window.top`），所以只改 iframe 的
   `navigator.mediaDevices.getUserMedia` 没用——它走的是旧版回调接口
   `navigator.getUserMedia(constraints, success, fail)`。现在两层窗口都替换，
   并且同时覆盖 `mediaDevices.getUserMedia`。
2. 实测录音确实上传成功（`/app/record.aspx` 的 FormData 里是一个 20+ KB 的
   `13446104_4395_m-1-1-5_0.mp3`），但控制台那句 `MP3 data size 269` 很小，
   别被它误导——那是收尾 flush 的另一条消息。

## 11. 匹配题

### 11.1 AI 课件（点击匹配）

`Self Test` 的匹配题结构：

```html
<div class="matching_subject" data-id="d_9_1">
  <span data-itemtype="matching_click">?</span>
  <span class="unittestresult"><input data-itemtype="input" data-solution="G" hidden></span>
  <span data-itemtype="sn">1.</span><span>题干…</span>
</div>
```

- 标答直接在隐藏 input 的 `data-solution` 上，不需要模型；
- 点“?”弹出 A–I 的 `<h5>`，点对应字母即写入；
- 多部分试卷（Part I/II/III）先逐个点击 `li` 标签切换，再处理当前部分；
- 实测 `m-1-1-34` 的 10 个匹配项全部写入成功。

### 11.2 连线题（虚拟鼠标）

- 经典 `et-matching` 的 SVG 圆圈分左右两列，答案键形如 `1-2,2-5`；
- `virtualDrag(from, to)` 依次派发 `pointerdown → mousemove(8 段) → pointerup/click`，
  坐标取元素中心，并用 `elementFromPoint` 找到实际接收事件的节点；
- 拖拽只操作页面控件，不涉及提交。

真实连线页面尚未在本课程中出现；实现基于 U校园 已验证的同类 SVG 交互。

### 11.3 备选卡选词（ChooseBox / `data-choosebox`）

`Self Test 1` 的 `Information Matching` 属于这一类：输入框是只读的，真正的作答要
“点开备选卡 → 点一个选项”，由课件的 `choosebox.js` 把值写进控件。

```html
<div class="ChooseBox block_content p" data-choosebox="choosebox1">
  <div data-controltype="filling" data-id="u1_33_a_15">
    <input type="text" data-itemtype="input" data-solution="Para.5" readonly data-alwaysreadonly>
    <div data-itemtype="myresult"><span class="click_here_style">click here</span></div>
  </div>
</div>
...
<div class="AnswerSheet" id="choosebox1">
  <div class="AnswerSheet_BtnBox"><span class="currentIndex">1</span>/6</div>
  <ul class="ChooseSheet_cell"><li><span>Para.1</span></li>…<li><span>Para.7</span></li></ul>
</div>
```

- `choosebox.js` 只给 `[data-itemtype=myresult]` 绑了 `click` 处理器（`fn_showChooseBox`）；
  点 `input`、点整行、点 `span.click_here_style` 都不会弹出备选卡——那几个节点上没有监听器；
- 弹出后 `.currentIndex` 是这一题的 `data-index`，点 `.ChooseSheet_cell li` 才会写入，
  并且会做“同名选项被其它空占用就清空”的去重；
- 所以 `answerChooseBoxes()` 的步骤是：点 `myresult` → 等备选卡可见且 `currentIndex`
  对上 → 按 `data-solution` 找 `li` → 点击 → 回读 `input.value` 确认真的写进去了；
- 直接 `input.value = x` 会看着“填上了”，但课件不认，提交时照样算未完成（之前
  `m-1-1-33` 就是卡在“还有 6 题未完成”）。
- 这类控件也不再交给普通填空题流程处理，否则会被当成“填空没答案”跳过一次。

## 12. 安全约定

- 不点击提交、交卷、发布、评分提交、结束等按钮。
- 目录页“进入未完成任务”只做导航，不代替提交；可在设置 `auto_enter_task` 关闭。
- 用户点“下一题”后，Agent 检测到 URL/题量变化会重新回填。
- 同一页面只回填一次；重复轮询不会重复点击。
- 页面 Agent 只在 `*.sflep.com` 上运行，模块接口拒绝其他来源。

### 12.1 平台的“离开页面”与重复提交

平台会自己把页面踢走，这不是 Agent 发起的导航：

- `StudyCourse.aspx` 里 `CheckActive()` 每分钟查一次，**30 分钟没有真实鼠标移动**
  就 `alert('检测到已经30分钟没有进行学习，将返回课程主页')` 并跳回 `course_info.aspx`；
- 单节课还有 `timelimitsec = 1800` 的计时上限，用满后 `endcaltime = true`；
- 播放器的 `InitSco()` **只认 `sessionStorage.lastscoid`**，URL 上的 `sco=` 参数被忽略。

三条叠加会造成死循环：目录点“开始学习”进的是未完成任务（比如 `m-1-1-5` Reading Aloud），
但播放器把它换回上次那节（`m-1-1-36` Speaking），Agent 看到 Speaking 页又从零做一遍，
口语题再合成一次语音、再录一次、再交一个“作品”；半小时后再被踢，再重来一遍。
真机上这一循环让 Speaking 一节攒了 19 个“作品”。

现在的处理：

- 目录跳转前清掉 `sessionStorage.lastscoid`，让播放器按 `sco=` 打开真正要进的那节；
- 页面 Agent 记住已处理过的页面（`handledPages`，键是 `sco|文件名`，忽略 `nocache`），
  同一次运行里重复加载同一页只记一行“本页本次已经处理过，跳过”，不再回填、不再录音；
- 记忆保存在模块状态文件里，跨标签页/刷新有效；**重新点“开始”**（`revision` 递增）
  才会清空，所以想重做某节时点一次开始即可；
- 目录里本次已处理过的任务会跳过，继续往后找未完成的。

顺带修掉一个老问题：页面状态存取一直没生效——`/storage-load`、`/storage-save` 多写了一个
斜杠，请求变成 `/api/module/welearn//storage-load`，服务端当成空方法名直接报“未知接口”，
于是悬浮窗位置、`clientId`、这份“已处理过”的记忆都存不下来。现在路径正确，加载失败时
还会在轮询成功后补读一次（页面刚加载时扩展通道往往还没就绪）。

### 12.2 一节课只交一次

“本页本次已经处理过”是**按页面签名记忆**的，重新点“开始”会清空，所以用户多点几次开始，
Speaking 这种录音题还是会一次次交新作品（真机上攒到 20 个）。录音类作业平台本来就只允许
交一次，所以再加一道基于页面实际结果的判断：

- Speaking/录音题：作品列表 `.xcontainer_audio_item` 里只要有真实条目（`data-audiofile`
  非空，或名字是“作品 N”）就算已提交，Agent 只记一行
  `本节已有 N 个作品，视为已提交，不再重复录音`，不再合成、不再录音；
  列表末尾那条空模板“录音n”是课件自己渲染的占位，不计入。
- Reading Aloud：每句的 `data-recorded` 都在就跳过，不再重录。
- 这条判断不依赖“开始/停止”，**任何情况下都不会重复提交**；想重录就在页面里点作品右侧的
  垃圾桶把旧作品删掉，列表空了 Agent 才会再录。

视频/照片标签页的作品列表还没有做同样的判断（Agent 目前只会产生录音作品）。

### 12.3 跳过已完成的页面后继续走

“本页本次已经处理过”以前是**直接 return**，于是“下节”链路一旦走到本次已完成的页面
（例如刚交过的 `m-1-1-33`），整轮流程就停在那里，面板显示“跳过”，不会再动。现在改成：

- 先尝试点“下节”继续往前；
- 没有“下节”就回课程目录（`gobackcmd` / `course_Info.aspx?cid=…`），由目录页挑下一个
  未完成任务；
- 连续跳过 8 个页面后暂停，避免在已完成页面之间空转。

纯内容页（单词表、阅读页、无题视频）和“已有作品、视为已提交”的页面也会记进
“已处理”，否则从目录返回来会再进同一页，来回空转。

### 12.4 同一页的两个 Agent 实例

真机上同一个标签页里常常有两个页面 Agent 同时在线（外层播放器 + 课件 iframe，或者课件
自己再嵌一层）。两边都能拿到模块租约、也都会把整页填一遍：模型被调用两次，提交可能被
点两次。现在加了一道跨 frame 的短锁：

- `run()` 开工前用 `claimPages`（存在模块状态文件里，跨源 frame 也能读到）登记
  `页面 key → client_id`；发现别的 `client_id` 在 90 秒内已经登记过，就安静退出；
- 登记后再等 700ms 重读一次状态，只有最后一个写入者继续，另一边退出；
- 退出的那一边进入 60 秒“静默期”，这期间不再轮询——否则它会把租约从正在干活的那个
  frame 抢走，那边请求答案时被判“当前页面没有 WE Learn 自动化控制权”，一页就白填了。

模块侧也放宽了一条：`storage-save` 不再要求请求方必须是当前租约持有者，只校验标签页
归属。页面状态（已处理过哪些页面、悬浮窗位置）是两个 frame 共享的，保存稍晚到达不该
被丢弃——之前日志里的“页面状态保存失败：当前页面没有 WE Learn 自动化控制权”就是这条。

状态文件是整份覆盖写的，两个 frame 各有一份内存副本，谁后保存谁就会把对方刚写的
“已处理过”冲掉（下次刷新又重做一遍）。`store.save()` 因此改成：先 `storage-load`
读回最新内容，把 `handledPages` / `claimPages` 按时间戳合并，再整份写回。

`request("answer")` 前会先补一次 `poll` 心跳（`beatLease()`，3 秒内不重复）。模块只认
10 秒内轮询过的客户端，而页面在转写音视频时容易被打断降频，等它去要答案时租约已经
过期，直接回“当前页面没有 WE Learn 自动化控制权”，一页就白填了。

## 13. 已知限制

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| 页面要求用 APP 扫码 | 官方限制，题目只在 APP 内渲染 | 无法处理 |
| 排序题不填 | 需要专用拖拽库 | 手动完成 |
| APP 专属口语 | 页面明确要求 APP 录音 | 无法处理 |
| 经典课件答案数据 404 | 课程不在可解析范围内 | 模型只处理选择题 |
| 听力题答案不准 | 模型拿不到音频 | 建议保留答案数据路径 |
| 回填后没有触发保存 | 个别控件未响应合成事件 | 手动点一下输入框再切题 |

已验证的真实页面：AI 增强版 B1U1 的填空（8 空）、判断/选择（5 题）、问答（5 空）
均可回填，课件会把这些作答存到 `localStorage` 作为草稿，但不会提交。
`Self Test 1 (Unit-based)`（`m-1-1-33`）五个部分全部回填并自动提交，首次正确率 94%；
其中 Vocabulary Quiz、Translation 走普通填空/主观题，Information Matching 走 §11.3
的备选卡。`Self Test 2 (CET-oriented)`（`m-1-1-34`）的 News 选择题带
`class="withoutstem"`，题干要从兄弟节点取（见 §5）。
2026 版 pagecontrol 课件见 §5.1；它把正确答案直接放在 DOM 中，因此绝大多数页面无需模型即可
完成。新版本课件如果改了 `et-*` 或 `data-controltype` 结构，需要同步更新选择器。

## 14. 来源

`et-*` 题型布局与答案数据地址约定参考
[WELearnHelper](https://github.com/SSmJaE/WELearn)（SSmJaE，GPL-3.0-only）。
GPL-3.0-only 与 AGPL-3.0-only 可以合并（GPLv3 §13 / AGPLv3 §13），合并结果按
AGPL-3.0-only 分发。页面 Agent、自动化循环和模型接入为 llmFWL 自身实现。
