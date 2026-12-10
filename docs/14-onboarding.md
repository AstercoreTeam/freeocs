# 14 首次启动引导

首次启动的顺序是：许可协议 → 初始化向导 → 主界面。

- 许可协议单独一页，进入前会先展示一张横幅图，正文只有一句欢迎语和协议入口。
- 初始化向导只有三件事：确认系统、选择要准备的组件、按顺序下载。
- 只有勾选「我已阅读并同意《软件许可协议》」后，「同意并继续」才可用。

## 1. 软件许可协议与开源协议

顺序固定：**软件许可协议（中文）在最上面，开源协议（英文原文）其后**。

- 软件许可协议：一、协议范围 · 二、许可的授予 · 三、使用限制 · 四、你的责任 · 五、免责声明 · 六、协议变更与终止，全部中文。
- 开源协议：先是中文说明与移植来源（UnipusAI-Helper / WELearnHelper），再是
  GNU Affero General Public License v3.0 only（AGPL-3.0-only）的英文原文，默认折叠在
  「展开…英文原文」里，**不翻译**。

三处展示共用同一份文本，唯一来源是 `freeocs/legal.py`：

| 位置 | 读取方式 |
| --- | --- |
| 首次启动弹窗 | `web/js/legal.js` 调用 `get_license_document`，渲染进 `#license-doc-body` |
| 设置 → 许可协议 | 同一个 `LegalDoc.mount()`，渲染进设置页卡片，并显示「已同意 · 时间」 |
| 安装包许可页 | `scripts/build_installer.py` 编译前调用 `write_installer_license()` 生成 `build/legal/llmFWL-license.rtf`（RTF，中文用 `\uNNNN` 转义） |

改协议文案只改 `freeocs/legal.py`。开源协议正文直接读取仓库根的 `LICENSE` 文件，不保留副本。

## 2. 触发条件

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

## 3. 页面内容

向导为单页卡片，顶部是步骤条（准备组件 → 下载 → 大模型 → 完成）：

1. **系统检测**：显示 `platform.system()` / `release`，并标记是否为 Windows。
2. **内置 Chromium（开发版）**：Windows 默认勾选；其他平台可选但不默认勾选。
   已安装时显示「已安装，无需重复下载」并禁用。
3. **语音转文字模型**（faster-whisper base，约 140 MB），备注「英语课程需要使用」。
4. **文字转语音模型**（Kokoro 英文 + 中文，约 290 MB），备注「英语课程需要使用」。
5. **大语言模型配置**：组件下载完成后进入下一页，检测本机 Ollama（是否安装、是否运行）
   以及是否已保存 DeepSeek API Key，提供「本地 Ollama / DeepSeek API」二选一，
   也可以点「稍后设置」跳过。保存后可在首页修改或测试连接。

勾选组件时，右上方会实时显示「已选 N 项 · 约 X MB」。
已经安装的模型会根据目录扫描结果显示为「已安装」并禁用勾选。

## 4. 下载流程

选择「开始初始化」后，前端按下面的顺序逐项调用现有 API：

1. `start_chromium_download` → 轮询 `get_chromium_download_status`
2. `start_model_download("faster-whisper-base", ...)` → 轮询状态
3. `start_model_download("kokoro-en", ...)` → 轮询状态
4. `start_model_download("kokoro-zh", ...)` → 轮询状态
5. 显示大模型配置页；保存时调用 `save_settings("llm", ...)`，跳过则不修改配置

模型下载使用下载源「自动」，即先测速再选镜像。组件全部结束后才进入大模型配置页；
保存或跳过后写入 `onboarding.json`，显示完成摘要。失败的项目不会阻塞其他项目，
可在「模型下载」页重试。

## 5. 接口

- `get_onboarding()`：返回是否必需、系统信息、Chromium/模型安装状态和默认勾选。
- `complete_onboarding(choices)`：写入完成标记，`choices` 可包含
  `chromium`、`asr`、`tts`、`llm`（`ollama` / `cloud` / `skip`）、`skipped`。
- `reset_onboarding()`：删除标记，下次启动重新显示。
