# llmFWL

<p align="center">
  <img src="web/assets/onboarding-hero.jpg" alt="老实刷课，很枯燥吧" width="30%" height="auto">
</p>

本地优先、插件化的学习助手桌面应用。pywebview 界面，网页应用通过浏览器扩展中继。

> 设计文档见 [`docs/README.md`](docs/README.md)。

llmFWL 
llm Fuck Water Lesson!

## 当前状态

- 框架：zip 插件/模块、能力注册、设置页、操作指南、日志、事件
- 浏览器扩展：Chromium MV3 + Firefox，页面 Agent 注入、DOM 操作、模块 API 代理
- 内置插件：LLM、选择题、TTS、ASR、OCR
- 内置模块：**U校园（网页）**、**WE Learn（网页）**、**智慧树（网页）**、**学习通（网页）**、**OneClass 一课英语（网页）**
- 内置浏览器：**Thorium 138.0.7204.303**（Chromium 分支，带 H.264/AAC，项目：https://github.com/Alex313031/Thorium-Win）
- 安全：默认关闭自动提交；U校园、智慧树与学习通面板可显式开启

## 快速开始（开发）

以下命令都必须在**仓库根目录**（包含 `main.py` 的目录）执行。若当前在 `docs/` 等子目录，先 `cd` 回根目录：

```powershell
cd <仓库目录>
```

Linux：

```bash
uv venv --python /usr/bin/python3.12 .venv
export UV_CACHE_DIR="$PWD/.uv-cache"
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/python scripts/build_packages.py
.venv/bin/python scripts/build_extension.py
FREEOCS_PACKAGES=dist .venv/bin/python main.py --dev
```

Linux 需要 `gir1.2-webkit2-4.1`、`gir1.2-gtk-3.0`；`pywebview[gtk]` 会安装 PyGObject。
Wayland 下若窗口异常，可尝试 `GDK_BACKEND=x11`。

Windows（PowerShell）：

```powershell
cd <仓库目录>
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe scripts\build_packages.py
.\.venv\Scripts\python.exe scripts\build_extension.py
$env:FREEOCS_PACKAGES = "dist"
.\.venv\Scripts\python.exe main.py --dev
```

如果 `python main.py` 报错找不到文件，通常是当前目录不在仓库根目录；如果 `python` 指向 Microsoft Store 的 Python，请改用上面的 `.\.venv\Scripts\python.exe`。

如果 Python 无法写入系统临时目录，`tempfile` 会回退到当前项目根目录，从而产生 `pip-*`、`tmp*`、`pytest-of-*`、`torchinductor_execution` 等临时目录。可先指向项目内临时目录：

```powershell
$env:TEMP = "$PWD\.tmp"
$env:TMP = $env:TEMP
```

这些目录都可以安全删除；`.gitignore` 已覆盖常见临时目录名。

首次准备内置浏览器（自动测速后从最快镜像下载 Thorium，带 H.264/AAC）：

```powershell
.\.venv\Scripts\python.exe main.py --download-thorium
```

也可以手动指定镜像：`--thorium-mirror <url>`；默认安装到 `data/chromium`。

Windows 桌面运行需要 WebView2 Runtime（Windows 10/11 通常已安装）。

如果使用 Microsoft Store 版 Python，写入 `%APPDATA%` / `%LOCALAPPDATA%` 可能被系统拒绝。
程序启动时会探测数据目录，不需要任何固定路径：

1. 默认使用系统用户目录（Windows 为 `%LOCALAPPDATA%\llmFWL`）；
2. 不可写时回退到**程序所在目录**的 `data/`（源码运行时就是仓库下的 `data/`，打包后是 exe 旁边）；
3. 仍然不可写时回退到系统临时目录下的 `llmFWL/data`。

日志跟随数据目录；也可用 `python main.py --portable` 直接强制第 2 种。

## 使用流程

0. 首次启动：完成许可协议后，初始化向导会检测系统是否为 Windows，并询问是否下载内置 Chromium、语音转文字和文字转语音模型（后两项标注「英语课程需要使用」）；下载完成后进入大语言模型配置，可检测本机 Ollama、填写 DeepSeek API Key，也可以跳过。之后可在对应页面补装或修改。
1. 首页 → 大模型配置：选择云端 API 或本地 Ollama，保存并测试连接；本地推荐 `qwen2.5vl:7b`。
2. 操作指南 → 浏览器扩展：加载 `~/llmFWL/extensions/chromium`（或 Firefox 临时加载 manifest.json）。
3. 打开 U校园 目录页，在页面右下角的可拖动悬浮控制器点“开始”，会自动扫描未完成任务并进入。
4. WE Learn：在「支持网站」打开 [WE Learn](https://welearn.sflep.com/) 并登录，进入练习页后点右下角悬浮窗的“开始”。模块优先读取课件自带的答案数据回填选择、判断、填空与下拉题，停在提交前；没有答案数据时按设置交给模型作答。
5. 模型下载：下载 Kokoro / Kanade 语音模型，或在同一页面拉取 Ollama 模型；页面顶部的「已安装模型」会列出当前可用模型和体积。下载源默认「自动」，开始前会对候选镜像测速并优先使用最快的，也可以固定某个镜像；默认语音提供者为 KokoClone。
6. 首页是总控台：通用配置（大模型、KokoClone 音色样本、Token、全局运行日志）都在首页；下方“模块任务”可分别开始/停止多个模块，点“控制台”会为每个模块打开独立的 pywebview 子窗口，里面放该模块的专属设置、小日志和自动提交开关。
7. 默认在提交/交卷/发布前停止；WE Learn 可在面板、控制台或首页快捷配置勾选“自动提交”，勾选后会直接提交且不再确认。
8. 单元信息弹窗会自动关闭，视频不支持时会记录警告并继续。
9. 无法识别的题型会保存页面并尝试 AI 操作网页兜底；页面保存在 `<数据目录>/package-data/ucampus/unsupported_pages/`。

## 目录

- `freeocs/`：框架核心
- `web/`：pywebview 前端
- `packages/src/`：内置插件与模块源码
- `extension/`：浏览器扩展
- `docs/`：设计文档
- `tests/`：测试

## 分发包说明

完整打包版包含本地 ASR、OCR、系统 TTS、克隆语音所需的 Python 运行时依赖
（faster-whisper、PyAV、CTranslate2、RapidOCR、ONNX Runtime、pyttsx3、
Kokoro/Kanade、PyTorch CPU、ffmpeg 等）。单步 `build_app.py` 默认**不包含模型权重**；
一键 `build_release.py` 默认会带上本地模型和 Chromium，适合离线分发。
也可以给 `build_app.py` 加 `--models` 或 `--chromium` 手动指定。
构建完成后会自动裁剪重复源码、未使用的 cv2/jieba/PIL/espeak 文件和 scipy/tkinter
（详见 [docs/08-development.md](docs/08-development.md) 的“构建体积”一节）。

模型下载与目录说明见 [docs/12-models.md](docs/12-models.md)。模型仍由用户在设置中选择：

- faster-whisper 模型目录
- Kokoro ONNX / voices（中文另需 `config-v1.1-zh.json`）
- Kanade config.yaml / model.safetensors
- Vocoder（`models/vocoder/`，缺失时程序会尝试国内 HF 镜像下载）
- WavLM 权重（`models/torch/hub/checkpoints/wavlm_base_plus.pth`，约 360 MB，缺失会从
  `download.pytorch.org` 下载；离线机器请随包携带）
- 大模型 API 或本地模型配置
- RapidOCR 自带的轻量 OCR 模型随依赖包存在

单步构建时可以用 `--models` 把已下载的模型一起打进 `_internal/models`（默认不打）；
运行 `python main.py --list-models` 可以查看当前安装情况。

完整包解压后约 2–3 GB，压缩包约 1–1.5 GB；如果只需要云端能力，可以加
`--slim` 构建精简包，或直接使用源码版。

## 构建

终端 TUI 打包（推荐）：双击根目录的 `build.bat`，或运行：

```powershell
.venv\Scripts\python.exe scripts\build_tui.py
```

用 **↑/↓** 移动，**←/→ 或空格** 切换，**Enter** 确认，**q** 退出。
默认不勾选「单文件 exe」，而是生成“源代码 + exe”目录包：

```text
dist/llmFWL/
  llmFWL.exe
  source/            # main.py、freeocs/、web/、packages/、scripts/ 等源码
  _internal/         # 依赖与 models/
```

菜单顶部先选“打包预设”（←/→ 切换），再按需微调：

| 预设 | 内容 |
| --- | --- |
| 全量发布 | 内置包 + 扩展 + OTA + 应用 + 全部模型 + Chromium + 便携 zip + 安装包/离线包 |
| 仅 OTA 更新包 | 重建内置包 + 扩展，只生成 `dist/llmFWL-ota-<版本>.zip`，不构建应用 |
| 仅桌面应用 | 内置包 + 扩展 + OTA + 应用 + 模型 + 便携 zip，不生成安装包/离线包 |
| 精简应用 | 无模型、无 Chromium 的桌面应用，仍生成便携 zip |
| 仅内置包 | 只生成 `packages/dist/*.focpkg` |
| 自定义 | 保持原来的逐项开关；改动任意开关后自动切回“自定义” |

也可以在命令行直接选预设或只打 OTA：

```powershell
.venv\Scripts\python.exe scripts\build_tui.py --preset ota
.venv\Scripts\python.exe scripts\build_release.py --only-ota
.venv\Scripts\python.exe scripts\build_release.py --only-packages
```

同时生成 `dist\llmFWL.zip`。Chromium 默认不打包，需要时在 TUI 里勾选。
单文件 exe 仍可作为可选项；勾选后 Chromium/zip 会自动禁用。

GUI 打包入口已移除，只保留 TUI。TUI 最终调用 `build_release.py`；打包开始时会自动清理 `pip-*`、`tmp*`、`pytest-of-*`、`torchinductor_execution` 等残留目录，完成后输出 zip 路径及可点击链接：

```text
[release] ZIP 链接：file:///E:/project/freeocs/dist/llmFWL.zip
```

发布目录中的 exe 由 PyInstaller 从 `main.py` 生成；`source/` 是同一份可编辑源码，方便查看和修改。常用选项：

```powershell
# 不打包模型 / Chromium
.venv\Scripts\python.exe scripts\build_release.py --no-models --no-chromium

# 指定模型目录（可重复）、Chromium 和输出目录
.venv\Scripts\python.exe scripts\build_release.py `
  --models E:\models --models D:\voice-models `
  --chromium E:\chromium --output-dir E:\release
```

也可以单独执行各步骤：

```bash
.venv/bin/python scripts/build_packages.py      # 内置包 zip
.venv/bin/python scripts/build_extension.py    # 扩展目录 + zip
.venv/bin/python scripts/build_app.py --tar     # PyInstaller onedir + tar.gz
```

Windows 上使用 `.venv\Scripts\python.exe scripts\build_app.py --windows` 构建 onedir 应用；
加 `--zip` 额外生成 `dist\llmFWL.zip`。

### Chromium（可选，国内镜像）

自动加载扩展需要设备上有 Chromium 内核浏览器。启动器按下面的顺序选择：

1. 已下载/随包的内置 Chromium（`data/chromium` 或 `tools/chromium`）；
2. 系统 **Edge**；
3. 系统 **Chrome**；
4. Brave / Chromium。

内置 Chromium 可以直接在界面下载：**操作指南 → 浏览器扩展 → 内置 Chromium（开发版）→ 下载**，
按钮会显示百分比进度；也可以走命令行：

```powershell
# 默认取最新 dev 快照；也可指定版本
python main.py --download-chromium
python main.py --download-chromium --chromium-revision 1710741

# 指定并发数（默认 4，范围 1-8）
python main.py --download-chromium --chromium-workers 6

# 已经用其他方式下好 zip 时，直接离线安装
python main.py --download-chromium --chromium-zip D:\chrome-win.zip
```

- 默认装到数据目录的 `chromium/`（`--chromium-dir` 可改）；启动时浏览器启动器会优先使用它，
  也可以设置环境变量 `FREEOCS_CHROMIUM_DIR` 指向解压目录。
- 下载源优先 **npmmirror**（中国大陆可访问），失败再回退 Google 存储。
- 支持**多线程分块**（8 MB 一块，默认 4 并发）和**断点续传**：中断后会复用 `*.partNNNN` 分块，
  也可以在 `FREEOCS_CHROMIUM_WORKERS` 里设并发数；服务器不支持 Range 时自动退回单流下载。
- Chromium 官方没有真正的“单文件 exe”版本，快照是免安装便携目录（`chrome-win\chrome.exe`
  加同目录 DLL）；程序直接启动这个 exe，不写注册表、不安装。
- 快照 zip 约 360 MB，解压后约 1 GB；下载目录已在 `.gitignore` 中，不会随代码同步。
- 如果内置 Chromium 启动后立即退出（`chrome-win\debug.log` 里出现 `sandbox.cc` 或
  `SingletonLock` 权限错误），启动器会自动改试系统 Edge → Chrome，不会卡住；这是当前
  Windows 会话/安全软件对它启动子进程和命名管道的限制，不是下载包损坏。
  遇到这种情况可以删除 `data/chromium` 重下别的 `--chromium-revision`，或直接用系统浏览器。

打包时把 Chromium 一起带上：

```powershell
python scripts\build_app.py --windows --chromium <数据目录>\chromium --zip
```

### 查看已安装模型

「模型下载」页面会扫描保存目录、随包内置的模型和本地 Ollama，显示名称、状态、体积和路径。
也可以在命令行查看：

```powershell
python main.py --list-models
python main.py --list-models --models-dir D:\models --json
```

“不完整”表示只找到了部分文件（例如 Kanade 只有 `config.yaml` 而缺少
`model.safetensors`），补齐后重新扫描即可。

## 测试

```bash
.venv/bin/python -m pytest -q
.venv/bin/ruff check freeocs packages/src tests scripts
.venv/bin/python scripts/smoke_ui.py            # 需要图形环境
PLAYWRIGHT_BROWSERS_PATH=$PWD/.playwright \
  FREEOCS_PACKAGES=dist .venv/bin/python scripts/e2e_ucampus.py
```

## 致谢

本项目的开发离不开以下优秀开源项目和社区的贡献，在此我们表示由衷的感谢。

| 项目 | 用途 | 开源协议 |
| :--- | :--- | :--- |
| pywebview | 桌面窗口与 Python/JS 桥 | BSD-3-Clause |
| GTK / WebKitGTK | Linux 桌面渲染 | LGPL-2.1-or-later |
| PyGObject | GTK 的 Python 绑定 | LGPL-2.1-or-later |
| layui | 前端基础样式与组件 | MIT |
| httpx | HTTP 客户端 | BSD-3-Clause |
| Ruff | Python lint / format | MIT |
| pytest | 测试框架 | MIT |
| PyInstaller | 桌面打包 | GPL-2.0-or-later WITH Bootloader-exception |
| Playwright | 浏览器端到端测试 | Apache-2.0 |
| faster-whisper | 本地语音转写 | MIT |
| PyAV | 音视频容器解码 | BSD-3-Clause |
| FFmpeg | 音视频转码/标准化 | LGPL-2.1-or-later 或 GPL-2.0-or-later（取决于构建） |
| RapidOCR | 本地 OCR | Apache-2.0 |
| ONNX Runtime | OCR/模型推理运行时 | MIT |
| Pillow | 图像处理 | HPND |
| NumPy | 数值计算 | BSD-3-Clause |
| pyttsx3 | 系统语音合成 | MPL-2.0 |
| KokoClone / Kokoro / Kanade | 本地克隆语音引擎 | Apache-2.0 |
| PyTorch | 克隆语音推理运行时 | BSD-3-Clause |

感谢以上项目及其贡献者。各依赖的完整许可文本请查看对应上游项目。

---

## License / 许可

Copyright (C) 2026 qincnd <qincnd@qq.com>, XueZicheng <xuezicheng842@outlook.com>, AstercoreTeam.

This project is licensed under the **GNU Affero General Public License v3.0 only** (`AGPL-3.0-only`).
See [https://spdx.org/licenses/AGPL-3.0-only.html](https://spdx.org/licenses/AGPL-3.0-only.html).


## 贡献

欢迎提交 Issue 和 Pull Request。请参阅[CONTRIBUTING.md](CONTRIBUTING.md)、[ToDo文档](ToDo.md)

## 联系方式
---

作者

qincnd <qincnd@qq.com>

Xue Zicheng <xuezicheng842@outlook.com>

---
