# 08 开发、运行、构建与测试

## 1. 开发环境

### 1.1 已验证环境

| 项 | 值 |
| --- | --- |
| 系统 | Ubuntu 26.04 LTS |
| 桌面 | KDE Plasma，Wayland |
| Python（系统） | 3.14.4 |
| pywebview 运行时 | GTK 3 + WebKit2GTK 4.1（已安装） |
| uv | 0.10.0（已安装） |
| 浏览器 | Firefox（已安装）；Chrome/Edge 需自行安装 |
| 项目目录 | 本仓库根目录 |

**Python 版本策略**：项目固定 **Python 3.12**。系统 3.14 对 `faster-whisper`、`torch`、`onnxruntime` 等可选依赖兼容性不足；用 uv 管理独立解释器，不污染系统。

```bash
uv python install 3.12
uv venv --python 3.12
source .venv/bin/activate
uv pip install -e ".[dev]"
```

### 1.2 系统依赖（Linux）

```bash
sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1 \
  ffmpeg espeak-ng
```

- `gir1.2-webkit2-4.1`：pywebview GTK 后端。
- `ffmpeg`：音频格式转换（TTS/ASR 可选）。
- `espeak-ng`：`pyttsx3` 在 Linux 上的语音引擎。

Windows：

- WebView2 Runtime（Windows 10/11 通常已装；否则安装 Evergreen Runtime）。
- SAPI5 提供系统 TTS。

Windows 开发环境（PowerShell）：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe scripts\build_packages.py
.\.venv\Scripts\python.exe scripts\build_extension.py
$env:FREEOCS_PACKAGES = "source"
.\.venv\Scripts\python.exe main.py --dev
```

## 2. 依赖划分

`pyproject.toml` 目标结构：

```toml
[project]
name = "freeocs"
requires-python = ">=3.12,<3.13"
dependencies = [
  "pywebview>=5,<6",
  "httpx>=0.27,<1",
]

[project.optional-dependencies]
asr = ["faster-whisper>=1.2,<2", "av>=15,<16"]
ocr = ["rapidocr-onnxruntime>=1.4", "pillow>=10"]
tts = ["pyttsx3>=2.90,<3", "edge-tts>=6.1"]
dev = ["pytest>=8", "pytest-timeout>=2", "ruff>=0.6", "pyinstaller>=6.6"]
all = ["freeocs[asr,ocr,tts]"]
```

原则：

- **核心保持轻量**：没有 numpy/torch/onnxruntime 也能启动 UI、管理包、看日志。
- 重依赖通过插件声明 + 安装时确认，或开发时 `pip install -e ".[all]"`。
- 内置插件包 manifest 的 `dependencies` 与 extra 保持一致，避免“开发能跑、用户装不上”。
- 不在主程序 import 可选库；插件内部惰性 import，缺失时给可读错误。

## 3. 运行

```bash
# 开发模式：直接加载 packages/src
FREEOCS_PACKAGES=source uv run python main.py --dev

# 普通模式：加载 packages/dist 中已构建的包
uv run python main.py

# 指定端口 / 便携模式
uv run python main.py --port 8765 --portable
```

启动后：

1. 窗口出现，首页显示状态。
2. 扩展未安装时，指南页给出步骤。
3. 设置页配置大模型。
4. “应用”页启用模块。

调试：

- `--debug`：日志级别 debug，保留更多诊断信息（不记录密钥）。
- `FREEOCS_LOG_LEVEL=debug`。
- 本地 HTTP 服务可用 `curl http://127.0.0.1:8765/health` 检查。
- 页面 Agent 调试：浏览器 DevTools → Console 查看 `[llmFWL]` 日志（content script 日志在页面 Console 的扩展上下文）。

## 4. 目录与路径

开发时：

```text
<repo>/web/                    前端
<repo>/packages/src/           内置包源码
<repo>/packages/dist/          构建产物
<repo>/extension/dist/         扩展构建产物
<repo>/.venv/                  虚拟环境（gitignore）
```

运行时：

```text
~/.config/llmFWL/settings.json
~/.local/share/llmFWL/
  ├── packages/                外部包
  ├── builtin/                 内置包缓存（发布模式）
  ├── package-data/<id>/       模块运行数据
  ├── models/                  ASR/OCR 模型
  ├── audio/                   TTS 输出
  ├── logs/                    llmFWL.log, ucampus.log, unrecognized.log
  └── extension/{chromium,firefox}/   # 实际使用 ~/llmFWL/extensions/
```

`--portable` 时改为可执行文件旁的 `data/`。

## 5. 构建

### 5.1 构建内置包

```bash
uv run python scripts/build_packages.py            # 全部
uv run python scripts/build_packages.py ucampus    # 单个
```

输出：`packages/dist/<id>-<version>.focpkg`。

脚本必须：

- 校验 manifest（复用框架校验器）。
- 排除 `__pycache__`、`*.pyc`、`.venv`、测试、临时文件。
- 保持 zip 内路径使用 `/`。
- 打印 SHA256 和大小。
- 失败时非零退出。

### 5.2 构建扩展

```bash
uv run python scripts/build_extension.py
```

输出：

```text
extension/dist/
├── chromium/                  # 可直接“加载已解压”
├── firefox/                   # 临时载入 manifest.json
├── llmFWL-bridge-chromium-<version>.zip
└── llmFWL-bridge-firefox-<version>.zip
```

- 复制 `extension/shared/*`。
- 复制对应 manifest。
- 版本号从 manifest 读取并注入注册信息。
- 应用启动时把 `dist/<browser>` 复制到 `~/llmFWL/extensions/<browser>`（避免 snap Firefox 无法读取隐藏目录）。

### 5.3 构建应用

打包入口使用终端 TUI（GUI 入口已移除）：

```powershell
.venv\Scripts\python.exe scripts\build_tui.py
# 或双击 build.bat
```

操作：**↑/↓** 移动，**←/→ 或空格** 切换，**Enter** 确认，**q** 退出。
默认生成“源代码 + exe”目录包：`dist/llmFWL/llmFWL.exe`、`dist/llmFWL/source/` 和 `dist/llmFWL/_internal/models/`，并生成 zip；Chromium 默认不打包，需要时再勾选。
「单文件 exe」是可选项；勾选后 Chromium/zip 会自动禁用，输出 `dist/llmFWL.exe`。

菜单顶部先选“打包预设”（←/→ 切换），改动任意开关会自动回到“自定义”：

| 预设 | 内容 |
| --- | --- |
| 全量发布 | 内置包 + 扩展 + OTA + 应用 + 全部模型 + Chromium + 便携 zip + 安装包/离线包 |
| 仅 OTA 更新包 | 重建内置包 + 扩展，只生成 `dist/llmFWL-ota-<版本>.zip`，不构建应用 |
| 仅桌面应用 | 内置包 + 扩展 + OTA + 应用 + 模型 + 便携 zip，不生成安装包/离线包 |
| 精简应用 | 无模型、无 Chromium 的桌面应用，仍生成便携 zip |
| 仅内置包 | 只生成 `packages/dist/*.focpkg` |
| 自定义 | 保持逐项开关；修改后自动切回此预设 |

```powershell
.venv\Scripts\python.exe scripts\build_tui.py --preset ota
.venv\Scripts\python.exe scripts\build_release.py --only-ota
.venv\Scripts\python.exe scripts\build_release.py --only-packages
```

TUI 打包开始时会自动清理 `pip-*`、`tmp*`、`pytest-of-*`、`torchinductor_execution` 和 `build/freeocs-*` 残留目录，完成后输出 zip 路径及 `file:///...` 链接。

构建前会检查输出目录：如果 `dist/llmFWL` 里的 llmFWL 或内置 Chromium 仍在运行，会先结束这些进程
（只结束可执行文件位于该目录下的进程），再让 PyInstaller 清理旧产物；若仍有文件被外部程序占用，
会输出“构建目录仍被占用”的可读错误，而不是裸的 `PermissionError: chrome.dll`。

> **核心包必须整包收集。** 内置包在运行时才从 `.focpkg` 导入，包里的
> `from freeocs.agent_state import AgentStateStore` 这类语句入口点（`main.py`）根本看不到，
> PyInstaller 的静态分析不会带上。`scripts/build_app.py` 因此固定加了
> `--collect-submodules=freeocs`；漏掉时症状是打包版所有依赖 `freeocs.agent_state` 的模块
> 加载失败（日志：`ModuleNotFoundError: No module named 'freeocs.agent_state'`），首页显示
> “模块未加载”。新增“只有内置包才用到的核心模块”时不需要再改打包脚本。

命令行源代码 + exe 目录包：

```powershell
.venv\Scripts\python.exe scripts\build_release.py --no-chromium
```

自测用「常驻控制台」包（打开 exe 后保留一个终端窗口，日志直接打印在里面，ffmpeg/ASR/TTS 等子进程复用该控制台、不再闪窗）：

```powershell
.venv\Scripts\python.exe scripts\build_release.py --console --no-models --no-chromium
```

也可以只给 PyInstaller 加开关：

```powershell
.venv\Scripts\python.exe scripts\build_app.py --console --no-clean
```

窗口版（默认 `--windowed`）下，`main.py` 仍会把所有子进程的 `creationflags` 补上 `CREATE_NO_WINDOW`，所以即使没有控制台也不会再看到黑框闪烁；控制台版只是额外提供一个常驻终端查看日志。

命令行单文件 exe（可选）：

```powershell
.venv\Scripts\python.exe scripts\build_release.py --onefile --no-chromium --no-zip
```

命令行完整目录包（Windows 上会一并打包 Chromium 和本地模型，并生成 zip）：

```powershell
.venv\Scripts\python.exe scripts\build_release.py
```

默认合并 `models/` 与 `data/models/`；也可以只打包指定模型：

```powershell
.venv\Scripts\python.exe scripts\build_release.py `
  --model-id faster-whisper-base --model-id kokoro-en --model-id kokoro-zh --model-id kanade
```

不需要离线模型或 Chromium 时：

```powershell
.venv\Scripts\python.exe scripts\build_release.py --no-models --no-chromium
```

`build_release.py` 会同时生成最小 OTA 更新包 `dist/llmFWL-ota-<版本>.zip`
（前端 + 模块包 + 扩展，几 MB）；`--no-ota` 可跳过。安装包与离线包的命名、
变体和构建见 [18-packaging.md](18-packaging.md)：

```powershell
.venv\Scripts\python.exe scripts\build_installer.py --setup models-none --pack all
```

分步构建：

```bash
uv run python scripts/build_app.py --linux
uv run python scripts/build_app.py --windows   # 在 Windows 上执行
uv run python scripts/build_app.py --windows --zip
```

目标参数必须与当前构建主机一致；PyInstaller 不做跨平台构建。

**推荐 onedir**：

```bash
pyinstaller --noconfirm --clean --windowed \
  --name llmFWL \
  --add-data "web:web" \
  --add-data "packages/dist:packages/dist" \
  --add-data "extension/dist:extension/dist" \
  main.py
```

原因：

- pywebview 需要动态库/资源；onefile 解压慢、杀软误报多、调试困难。
- onedir 便于替换包、更新扩展、查看日志。
- 最终安装器（Debian 包/AppImage、Windows Inno Setup）可以包装 onedir。

onefile 可选，但需验证：

- GTK/WebKit 资源是否完整。
- 首次启动解压时间。
- 杀毒软件误报。
- 模型不打包；首次使用下载到数据目录。

打包包含：

- `web/`（前端 + layui）。
- `packages/dist/*.focpkg`（内置包）。
- `extension/dist/`（扩展）。
- 图标、License、README。
- 不包含：`.git`、测试、模型、`~/.config`。

Linux 交付：

- `llmFWL-linux-x86_64.tar.gz`（onedir）。
- `.desktop` 文件、图标。
- 后续：AppImage / .deb。

Windows 交付：

- `llmFWL-windows-x64.zip` 或 Inno Setup 安装器。
- 处理 `_MEIPASS` 路径、中文路径、WebView2 检测。

### 5.4 构建体积（自动裁剪）

`scripts/build_app.py::trim_runtime` 在 PyInstaller 完成后删除运行时用不到的文件，
默认行为如下（`_internal/` 内）：

| 裁剪项 | 说明 |
| --- | --- |
| 重复 `.py` 源码 | PyInstaller 已把模块编进 `PYZ-00.pyz`，`--collect-all` 又复制了一份 `.py`。构建时读取 PYZ 模块表，只删“确认已在 PYZ 中”的文件（torch/numpy/jieba/onnxruntime/huggingface_hub/PIL），约 79 MB |
| `*.pyi`、`numpy/**/tests` | 类型存根与 numpy 自测，约 5.8 MB |
| `cv2/opencv_videoio_ffmpeg*.dll` | OCR 只处理静态图片，不需要视频 IO，约 39 MB |
| `jieba/lac_small`、`jieba/analyse/idf.txt` | 未使用的 LAC 模型与关键词 IDF，约 16 MB |
| `PIL/_avif*.pyd` | 不需要 AVIF 解码，约 7.5 MB |
| espeak 非支持语言 `*_dict` | 仅保留 en/cmn/ja/fr/hi/it/pt/es，约 10 MB |
| `scipy`、`hf_xet`、tcl/tk、`tools/` | 分别由 vocos 垫片替代、下载可退化、改用 Win32 弹窗、ADB 功能已移除 |

配套代码改动：

- `packages/src/tts_kokoclone/backend/vocos_compat.py` 用 5 行 numpy 实现
  `scipy.signal.cosine`（vocos 唯一用到的 scipy 接口），构建时排除 scipy。
- `main.py::_show_fatal` 改用 Win32 `MessageBoxW`，构建时排除 tkinter。
- 旧版 `.focpkg` 仅保留每个包的最新版本。

构建日志会打印 `[trim] 已删除 N 个冗余文件、M 个旧版包归档`；若 PYZ 表读取失败，
重复 `.py` 的裁剪会自动跳过（不会影响构建产物正确性）。

### 5.5 版本号

- 单一来源：`freeocs/__init__.py` 的 `__version__`。
- `pyproject.toml` 可动态读取；包 manifest 有自己的版本。
- UI 关于页显示应用版本、Python 版本、平台、数据目录。

## 6. 测试

### 6.1 单元测试

| 文件 | 覆盖 |
| --- | --- |
| `test_packages.py` | manifest 校验、路径安全、zip 大小/条目限制、版本比较、安装回滚 |
| `test_capabilities.py` | 提供/依赖解析、多提供者绑定、缺失能力、禁用回退 |
| `test_settings.py` | 默认值、类型归一化、密码保留/清除、迁移、原子写 |
| `test_modules.py` | 生命周期、状态 schema、动作、面板元数据、线程停止 |
| `test_browser_bridge.py` | 长轮询、结果回传、超时、Origin/头部校验、Agent 下发、租约 |
| `test_ucampus_prompts.py` | 提示词构造、JSON/填空/匹配解析 |
| `test_wisdomtree.py` | 浏览器桥接、模型答案、租约与状态存储 |
| `test_chaoxing.py` | 学习通页面桥接、租约切换、答案解析与状态存储 |
| `test_welearn.py` | WE Learn 租约、答案解析、ASR/TTS 接口、主观题改写提示词、自动提交设置 |
| `test_paths.py` | Linux/Windows 路径、portable 模式 |

### 6.2 集成测试

- **本地 HTTP 服务**：模拟扩展客户端（长轮询、结果回传），验证模块端点与租约。
- **假 LLM**：实现 `LLMProvider`，返回固定答案/工具调用序列。
- **假扩展**：不启动浏览器，直接向 `/extension/result` 回传。
- **包安装**：用临时目录构建/安装 zip，验证加载与禁用。

### 6.3 端到端测试（开发者）

`scripts/e2e_ucampus.py` 使用 Playwright Chromium 加载真实扩展，路由一个本地 U校园 fixture，配合 mock LLM，验证：

- 扩展注册/长轮询；
- 页面 Agent 注入（无 eval）；
- 开始 → 读题 → 作答 → 下一题；
- 到提交页停止，提交按钮点击次数为 0。

```bash
PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright" \
FREEOCS_PACKAGES=dist DISPLAY=:0 \
.venv/bin/python scripts/e2e_ucampus.py
```

`scripts/e2e_welearn.py` 用本地 fixture 验证 WE Learn 页面 Agent（不访问真实课程）：

- 经典 `et-*` 课件选择/判断/填空/下拉回填；
- AI 课件选择、填空、匹配题；
- 单词/阅读内容页自动“下节”跳过，带视频页面不误跳；
- 自动提交、确认弹窗“是”、提交后进入下一节；
- 听力视频转写材料注入、KokoClone 口语录音、悬浮窗拖动、模块控制台页面。

```bash
.venv/bin/python scripts/e2e_welearn.py
```

### 6.4 手动测试

- Chrome/Edge/Firefox 扩展安装、连接、DOM 操作、Agent 注入。
- U校园：课程详情、目录、Practice、各题型、提交页、讨论页、视频、听力。
- 智慧树：浏览器扩展连接、课程/题目页面识别、答案填入、提交设置与跨子域导航。
- 设置：密码保留、路径选择、能力绑定、端口冲突。
- 打包产物：干净机器/新用户配置目录启动。

### 6.4 质量门禁

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest -q
```

- 不引入未使用依赖。
- 新增模块必须有单元测试或明确的手动测试记录。
- 所有提交按钮路径必须有“不点击”的测试用例。

## 7. 日志与诊断

- 文件：`<data>/logs/llmFWL.log`，滚动 5×2 MB。
- 模块日志：`<data>/logs/<module>.log`（可选）。
- 无法识别：`<data>/logs/unrecognized.log`（JSON lines）。
- 安装日志：`<data>/logs/install.log`。
- UI：日志页 + 模块详情页。
- 脱敏：`api_key`、`password`、`token`、`authorization`、`cookie`、`secret`。
- 崩溃：捕获主线程/模块线程异常；写出 traceback；UI 显示“查看日志”。

## 8. 代码规范

- Python 3.12，类型注解；公共 API 用 `dataclass`/`Protocol`。
- 模块边界：`sdk.py` 只放类型/协议/上下文接口；实现放 `capabilities.py`/`modules.py`/`transports/`。
- 不在 `freeocs/` 内 import 任何具体内置包。
- 前端无构建步骤：原生 ES2020 + layui；避免引入 npm/Vite。
- JS 使用 `const/let`、`async/await`；模块面板使用 IIFE/块作用域，避免全局污染。
- CSS 使用变量；不覆盖 layui 全局样式过多。
- 注释解释“为什么”，不重复代码。
- 提交信息：`feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `build:`。

## 9. 里程碑

| 阶段 | 交付 | 验收 |
| --- | --- | --- |
| M0 文档 | `docs/` 设计基线 | 评审通过 |
| M1 框架 | 启动窗口、导航、设置、包管理、能力注册、事件 | 能安装/加载 demo 包；设置持久化 |
| M2 浏览器中继 | 本地服务、扩展 MV3/Firefox、指南页、DOM 操作 | Chrome/Firefox 能连接并执行 DOM 方法 |
| M3 U校园 | 页面 Agent + Python 模块 + 面板 + 设置 | 验收清单 2.16 |
| M4 智慧树 | 浏览器页面 Agent + Python 模块 + 面板 | 验收清单 3.11 |
| M5 打包 | 内置包 zip、扩展 dist、PyInstaller、tar.gz | 干净环境可启动 |

每个阶段结束更新 `docs/` 与 README。

## 10. 风险与应对

| 风险 | 影响 | 应对 |
| --- | --- | --- |
| Python 3.12 依赖体积大（torch/onnxruntime） | 安装包大、打包难 | 核心不带；按需安装；优先 faster-whisper/rapidocr 的轻量 CPU 版本 |
| 页面 CSP 阻止 localhost 脚本 | Agent 注入失败 | 已改为无 eval 的 bundle 注入；如目标站点 CSP 禁止，需扩展内打包 Agent 或 userScripts 回退 |
| 网站改版 | 模块失效 | 选择器集中；失败即停；保留 raw 调试；快速迭代 |
| 模型不稳定性 | 答案错/格式错 | 严格解析；不匹配不点击；低温度；可换模型 |
| 误提交 | 用户数据损失 | 硬编码安全模式；测试覆盖；代码审查 |
| Windows 兼容 | 路径/窗口问题 | CI/手动矩阵；路径全用 pathlib；打包测试 |
| pywebview Wayland 问题 | 窗口/输入异常 | 验证 GTK 后端；必要时 `GDK_BACKEND=x11` 作为已知 workaround 写入 FAQ |

## 11. 完成定义（v1）

- [ ] `uv run python main.py` 在 Linux 上打开窗口，无控制台异常。
- [ ] 设置页可配置大模型并测试连接；配置持久化；密钥不回显。
- [ ] 插件/模块以 zip 安装、启用、禁用；缺失能力有提示。
- [ ] 浏览器扩展（Chrome/Edge + Firefox）可安装并连接；指南页步骤可完成。
- [ ] U校园模块通过 2.16 验收。
- [ ] 智慧树网页模块通过 3.11 验收。
- [ ] 默认不自动提交/交卷/发布；配置了显式自动提交的流程有测试覆盖。
- [ ] `pytest` 通过；`ruff` 通过。
- [ ] `build_packages.py`、`build_extension.py`、`build_app.py` 可复现构建。
- [ ] 打包产物在干净配置目录下可启动。

## 12. 常用命令速查

```bash
# 环境
uv venv --python 3.12
uv pip install -e ".[dev]"

# 运行（源码包）
FREEOCS_PACKAGES=source uv run python main.py --dev

# 测试/检查
uv run pytest -q
uv run ruff check .

# 构建
uv run python scripts/build_packages.py
uv run python scripts/build_extension.py
uv run python scripts/build_app.py --linux

# 调试本地服务
curl -s http://127.0.0.1:8765/health
curl -s -X POST http://127.0.0.1:8765/call \
  -H 'Content-Type: application/json' \
  -d '{"method":"getPageInfo","args":[]}'

# 清理运行数据（谨慎）
rm -rf ~/.local/share/llmFWL ~/.config/llmFWL
```
