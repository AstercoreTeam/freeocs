# 14 首次启动引导

首次启动（或还没有完成初始化）时，FreeOCS 会在许可协议之后显示初始化向导。
向导只做三件事：确认系统、选择要准备的组件、按顺序下载。

## 1. 触发条件

初始化状态保存在 `<数据目录>/onboarding.json`。文件不存在或
`completed` 不为 `true` 时，`get_bootstrap` 返回 `onboarding.required = true`，
前端在协议页之后显示向导。

- 首次启动（已有 `settings.json` 之前）会写入一个未完成标记，所以中途退出后再次启动仍会显示。
- 已有用户升级到带向导的版本时不会看到向导；如果数据目录里连 `settings.json` 都没有，
  则按新用户处理。
- 点击「以后再说」也会写入完成标记，避免每次启动都弹出；之后可在
  「模型下载」和「操作指南」里补装。
- 想重新体验：在「操作指南 → 首次启动引导」点击「重新运行初始化向导」，
  或调用 UI API `reset_onboarding`（它会写入未完成标记，下次启动重新显示）。

## 2. 页面内容

1. **系统检测**：显示 `platform.system()` / `release`，并标记是否为 Windows。
2. **内置 Chromium（开发版）**：Windows 默认勾选；其他平台可选但不默认勾选。
   已安装时显示「已安装，无需重复下载」并禁用。
3. **语音转文字模型**（faster-whisper base，约 140 MB），备注「英语课程需要使用」。
4. **文字转语音模型**（Kokoro 英文 + 中文，约 290 MB），备注「英语课程需要使用」。
5. **大语言模型配置**：组件下载完成后进入下一页，检测本机 Ollama（是否安装、是否运行）
   以及是否已保存 DeepSeek API Key，提供「本地 Ollama / DeepSeek API」二选一，
   也可以点「稍后设置」跳过。保存后可在首页修改或测试连接。

已经安装的模型会根据目录扫描结果显示为「已安装」并禁用勾选。

## 3. 下载流程

选择「开始初始化」后，前端按下面的顺序逐项调用现有 API：

1. `start_chromium_download` → 轮询 `get_chromium_download_status`
2. `start_model_download("faster-whisper-base", ...)` → 轮询状态
3. `start_model_download("kokoro-en", ...)` → 轮询状态
4. `start_model_download("kokoro-zh", ...)` → 轮询状态
5. 显示大模型配置页；保存时调用 `save_settings("llm", ...)`，跳过则不修改配置

模型下载使用下载源「自动」，即先测速再选镜像。组件全部结束后才进入大模型配置页；
保存或跳过后写入 `onboarding.json`，显示完成摘要。失败的项目不会阻塞其他项目，
可在「模型下载」页重试。

## 4. 接口

- `get_onboarding()`：返回是否必需、系统信息、Chromium/模型安装状态和默认勾选。
- `complete_onboarding(choices)`：写入完成标记，`choices` 可包含
  `chromium`、`asr`、`tts`、`llm`（`ollama` / `cloud` / `skip`）、`skipped`。
- `reset_onboarding()`：删除标记，下次启动重新显示。
