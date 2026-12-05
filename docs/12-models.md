# 12 模型下载与配置

llmFWL 安装包只包含运行时依赖，默认**不包含模型权重**（构建时可用 `--models` 一并打入）。本文列出可选模型的下载地址、目录结构和设置页对应关系。

模型体积较大，请先确认磁盘空间。模型文件统一放在**数据目录**的 `models/`（默认 `%LOCALAPPDATA%\llmFWL\models`，
便携模式为 `data/models`）；模型不进入 git，也不要求放在程序安装目录。

> 不要把 `data/models` 或 `data/chromium` 做成指向 `dist/llmFWL/_internal/...` 的目录链接（junction）。
> 重新打包会先删除 `dist/llmFWL`，链接会失效，看起来就像模型或 Chromium“消失”了。
> 数据目录应保持为真实目录，和打包输出目录相互独立。

## 0. 应用内下载

打开左侧「模型下载」页面，选择文件模型和保存目录后开始下载。默认目录为 `<数据目录>/models/`；
可通过目录选择器或输入路径选择任意有写入权限的位置。Windows 和 Linux 都使用本机路径格式。
下载由 Python 后端流式完成，页面会显示进度，也可以取消。已存在的非空文件会跳过，未完成的临时文件会在失败或取消时清理。

**下载源**默认为「自动」：开始下载前，后端会对候选镜像的同一个文件发起 64 KB 的
`Range` 请求（并行、约 1–6 秒），按实测速度排序，优先使用最快的镜像；某个镜像失败时
自动换下一个。测速结果会显示在下载状态里，并缓存 10 分钟。
也可以在下拉框里固定某个镜像（例如只走魔搭 ModelScope）；选择会保存到
`<数据目录>/download-preferences.json`，下次启动继续生效。固定镜像失败时不会回退，
避免在不知情的情况下换源。

候选镜像包括 `huggingface.co`、`hf-mirror.com`、`hf-mirror.net`，以及 faster-whisper
的魔搭镜像；设置 `HF_ENDPOINT` 后只使用该自定义地址。Ollama 模型仍由 Ollama 自己拉取，
不使用这里的下载源。

模型下载页还提供 Ollama 模型拉取；Ollama 管理其模型存储位置，此操作不使用上方的保存目录。
请先安装并启动 Ollama，再拉取推荐模型 `qwen2.5vl:7b`。文件模型许可与 llmFWL 许可相互独立；
下载前请查看对应模型仓库的许可。云端大模型和本地 Ollama 的连接配置位于首页。

## 0.1 查看已安装模型

「模型下载」页面的「已安装模型」卡片会扫描三个来源：

1. 上方保存目录（默认 `<数据目录>/models/`）；
2. 打包时随程序分发的 `_internal/models/`（源码运行时为仓库下的 `models/`）；
3. 本机 Ollama（读取 `http://127.0.0.1:11434/api/tags`，可用 `OLLAMA_HOST` 覆盖）。

每条记录显示名称、是否完整、占用空间、来源和路径；只找到部分文件会标记为“不完整”
并提示缺少的文件数。下载进入完成、取消或失败状态后会自动重新扫描，也可以点「重新扫描」。

命令行等价操作：

```bash
python main.py --list-models
python main.py --list-models --models-dir /path/to/models
python main.py --list-models --json
```

`--list-models` 会先按与桌面程序相同的规则选择数据目录（默认用户目录，不可写时依次回退到
程序目录和临时目录），再输出表格；`--json` 适合脚本读取。

## 1. 模型一览

| 用途 | 模型/文件 | 来源 |
| --- | --- | --- |
| 本地语音转写 | faster-whisper-base | <https://huggingface.co/Systran/faster-whisper-base> |
| 英文 Kokoro | `kokoro.onnx` | <https://huggingface.co/PatnaikAshish/kokoclone/tree/main/model> |
| 英文 voices | `voices-v1.0.bin` | <https://huggingface.co/PatnaikAshish/kokoclone/tree/main/voice> |
| 中文 Kokoro | `kokoro-v1.1-zh.onnx` | <https://huggingface.co/PatnaikAshish/kokoclone/tree/main/model> |
| 中文 voices | `voices-v1.1-zh.bin` | <https://huggingface.co/PatnaikAshish/kokoclone/tree/main/voice> |
| Kanade 配置 | `config.yaml` | <https://huggingface.co/frothywater/kanade-12.5hz> |
| Kanade 权重 | `model.safetensors` | <https://huggingface.co/frothywater/kanade-12.5hz> |
| 本地视觉语言模型 | `qwen2.5vl:7b`（Ollama） | [Ollama 模型库](https://ollama.com/library/qwen2.5vl) |
| Vocoder（必需） | Vocos mel 24k（`config.yaml` + `pytorch_model.bin`） | <https://huggingface.co/charactr/vocos-mel-24khz> |
| WavLM 基础权重（TTS 必需） | `wavlm_base_plus.pth`（约 360 MB） | <https://download.pytorch.org/torchaudio/models/wavlm_base_plus.pth> |
| Kokoro 中文 vocab（必需） | `config-v1.1-zh.json` | <https://huggingface.co/hexgrad/Kokoro-82M-v1.1-zh> |

`tts_system` 使用系统语音，不需要下载模型。
`tts_openai`、`asr_openai`、`llm_openai` 使用云端 API，不需要本地模型。

## 2. 推荐目录

建议统一放在数据目录的 `models/`，例如：

```text
models/
├── faster-whisper-base/
│   ├── model.bin
│   ├── config.json
│   ├── tokenizer.json
│   └── vocabulary.txt
├── kokoclone/
│   ├── model/
│   │   ├── kokoro.onnx
│   │   ├── kokoro-v1.1-zh.onnx        # 中文
│   │   └── config-v1.1-zh.json        # 中文 vocab（必需）
│   └── voice/
│       ├── voices-v1.0.bin
│       └── voices-v1.1-zh.bin         # 中文
├── kanade/
│   ├── config.yaml
│   └── model.safetensors
├── vocoder/                           # KokoClone 合成必需
│   ├── config.yaml
│   └── pytorch_model.bin
└── torch/                             # WavLM（Kanade 必需）
    └── hub/
        └── checkpoints/
            └── wavlm_base_plus.pth
```

中文语音可使用：

```text
kokoclone/model/kokoro-v1.1-zh.onnx
kokoclone/model/config-v1.1-zh.json
kokoclone/voice/voices-v1.1-zh.bin
```

## 3. 下载 faster-whisper

应用内下载会将文件保存到 `<保存目录>/faster-whisper-base/`，可在「设置 → 本地语音转写 → 模型目录」选择该目录。

安装 Hugging Face CLI：

```bash
python -m pip install -U huggingface_hub
```

下载整个模型目录：

```bash
mkdir -p models/faster-whisper-base

hf download Systran/faster-whisper-base \
  --local-dir models/faster-whisper-base
```

确认：

```bash
ls models/faster-whisper-base/model.bin
```

设置：

```text
设置 → 本地语音转写 → 模型目录
```

选择 `models/faster-whisper-base`。

目录中必须有 `model.bin`。

## 4. 下载 Kokoro 与 voices

### 英文

```bash
mkdir -p models/kokoclone

hf download PatnaikAshish/kokoclone \
  model/kokoro.onnx \
  --local-dir models/kokoclone

hf download PatnaikAshish/kokoclone \
  voice/voices-v1.0.bin \
  --local-dir models/kokoclone
```

### 中文

```bash
hf download PatnaikAshish/kokoclone \
  model/kokoro-v1.1-zh.onnx \
  --local-dir models/kokoclone

hf download PatnaikAshish/kokoclone \
  voice/voices-v1.1-zh.bin \
  --local-dir models/kokoclone

hf download hexgrad/Kokoro-82M-v1.1-zh \
  config.json \
  --local-dir models/kokoclone

mv models/kokoclone/config.json models/kokoclone/model/config-v1.1-zh.json
```

中文/日文必须带 vocab 表：`kokoclone/model/config-v1.1-zh.json`（`hexgrad/Kokoro-82M-v1.1-zh`
的 `config.json`）。Kokoclone 导出里的 `model/config.json` 不含 `vocab`，直接选它会 `KeyError('vocab')`。
程序只会自动使用真正含 `vocab` 的配置文件。

设置：

```text
设置 → 克隆语音（KokoClone）
  Kokoro ONNX 模型   → models/kokoclone/model/kokoro.onnx
  Kokoro voices 文件 → models/kokoclone/voice/voices-v1.0.bin
```

中文时选择中文模型和中文 voices，并把语言设为 `zh`。

## 5. 下载 Kanade

```bash
mkdir -p models/kanade

hf download frothywater/kanade-12.5hz \
  config.yaml \
  --local-dir models/kanade

hf download frothywater/kanade-12.5hz \
  model.safetensors \
  --local-dir models/kanade
```

设置：

```text
设置 → 克隆语音（KokoClone）
  Kanade config.yaml      → models/kanade/config.yaml
  Kanade model.safetensors → models/kanade/model.safetensors
```

## 6. Vocoder

KokoClone 先把文本合成 mel 频谱，再由 Vocos 声码器还原成人声，所以 `models/vocoder/`
下的两个文件是**必需**的：

```bash
mkdir -p models/vocoder
hf download charactr/vocos-mel-24khz config.yaml --local-dir models/vocoder
hf download charactr/vocos-mel-24khz pytorch_model.bin --local-dir models/vocoder
```

打包发布时请把该目录一起放进 `models/`；`--no-models` 构建不会包含它，干净机器上首次
合成会退化为联网下载。程序里的查找顺序是：

1. 「Vocoder 模型目录」设置项；
2. 任一模型根目录下的 `vocoder/`（数据目录、包数据目录、程序目录 `models/`、仓库 `models/`）；
3. 已下载缓存 `<数据目录>/package-data/tts_kokoclone/vocoder`；
4. `HF_ENDPOINT`（若设置）→ `huggingface.co` → `hf-mirror.com` → `hf-mirror.net`。

全部失败时会提示把 `config.yaml` 和 `pytorch_model.bin` 放到 `models/vocoder/`，不再抛裸的
Hub 异常。

### WavLM 权重（语音合成必需）

Kanade 的 SSL 特征使用 `torchaudio.pipelines.WAVLM_BASE_PLUS`，首次加载会从
`download.pytorch.org` 下载约 360 MB 的 `wavlm_base_plus.pth`；国内网络常见
`urlopen error [WinError 10054]`，表现为“第 1 句语音合成失败”。

```bash
mkdir -p models/torch/hub/checkpoints
curl -L -o models/torch/hub/checkpoints/wavlm_base_plus.pth \
  https://download.pytorch.org/torchaudio/models/wavlm_base_plus.pth
```

程序会自动把任一模型根下的 `torch/hub/checkpoints/wavlm_base_plus.pth` 设为
`TORCH_HOME`；缺失且下载失败时会提示把文件放到该目录，而不是让页面请求挂到超时。

## 7. 直接 URL 下载

如果 `hf` 命令不可用，可以使用 `curl`：

```bash
mkdir -p models/faster-whisper-base
curl -L -o models/faster-whisper-base/model.bin \
  https://huggingface.co/Systran/faster-whisper-base/resolve/main/model.bin

mkdir -p models/kokoclone/model
curl -L -o models/kokoclone/model/kokoro.onnx \
  https://huggingface.co/PatnaikAshish/kokoclone/resolve/main/model/kokoro.onnx

mkdir -p models/kokoclone/voice
curl -L -o models/kokoclone/voice/voices-v1.0.bin \
  https://huggingface.co/PatnaikAshish/kokoclone/resolve/main/voice/voices-v1.0.bin

mkdir -p models/kanade
curl -L -o models/kanade/config.yaml \
  https://huggingface.co/frothywater/kanade-12.5hz/resolve/main/config.yaml

curl -L -o models/kanade/model.safetensors \
  https://huggingface.co/frothywater/kanade-12.5hz/resolve/main/model.safetensors
```

## 8. 网络与镜像

如果 Hugging Face 访问不稳定，可以设置镜像：

```bash
export HF_ENDPOINT=https://hf-mirror.net
```

应用内下载默认依次尝试 `huggingface.co` → `hf-mirror.com` → `hf-mirror.net`，
也可以用 `HF_ENDPOINT` 指定其中一个。

### 8.1 国内可用地址

| 模型 | 推荐地址 | 说明 |
| --- | --- | --- |
| faster-whisper-base | `https://www.modelscope.cn/models/Systran/faster-whisper-base/resolve/master/<文件名>` | 魔搭（ModelScope）镜像，文件与 HF 一致，实测约 1.3 MB/s |
| faster-whisper-base（备用） | `https://www.modelscope.cn/models/pengzhendong/faster-whisper-base/resolve/master/<文件名>` | 另一份魔搭镜像 |
| Kokoro 英文 | `https://hf-mirror.net/PatnaikAshish/kokoclone/resolve/main/model/kokoro.onnx` | 直连文件，支持 Range/断点续传 |
| Kokoro voices | `https://hf-mirror.net/PatnaikAshish/kokoclone/resolve/main/voice/voices-v1.0.bin` | 同上 |
| Kokoro 中文 | `https://hf-mirror.net/PatnaikAshish/kokoclone/resolve/main/model/kokoro-v1.1-zh.onnx` | 同上 |
| Kokoro 中文 voices | `https://hf-mirror.net/PatnaikAshish/kokoclone/resolve/main/voice/voices-v1.1-zh.bin` | 同上 |
| Kanade 配置 | `https://hf-mirror.net/frothywater/kanade-12.5hz/resolve/main/config.yaml` | 小文件 |
| Kanade 权重 | `https://hf-mirror.net/frothywater/kanade-12.5hz/resolve/main/model.safetensors` | 约 458 MB，建议用支持续传的下载器 |
| Qwen2.5-VL 7B（GGUF） | `https://www.modelscope.cn/models/unsloth/Qwen2.5-VL-7B-Instruct-GGUF` | 魔搭，含 Q4_K_M 与 mmproj |

`hf-mirror.net` 与 `hf-mirror.com` 都代理 Hugging Face，前者直接返回文件（HTTP 200），
后者对部分仓库会 302 到 Xet 存储；两者都支持 `Range`，可断点续传。

补充：魔搭 `onnx-community/Kokoro-82M-v1.1-zh-ONNX` 中的 `onnx/model_quantized.onnx`
与 KokoClone 的 `kokoro-v1.1-zh.onnx` SHA256 完全一致（`a39469be…f973d8`），可下载后改名使用：
`https://www.modelscope.cn/models/onnx-community/Kokoro-82M-v1.1-zh-ONNX/resolve/master/onnx/model_quantized.onnx`。
对应的 `voices-v1.1-zh.bin` 是打包后的 zip（内含 `.npy`），魔搭只提供拆分的单语音文件，
因此 voices 仍建议从 `hf-mirror.net` 下载。

### 8.2 Ollama 模型

Ollama 官方源在国内通常可用：

```bash
ollama pull qwen2.5vl:7b
```

如果卡在 `pulling manifest`，改用魔搭托管的 GGUF（Ollama ≥ 0.3.12，视觉模型 ≥ 0.4.0）：

```bash
ollama run modelscope.cn/unsloth/Qwen2.5-VL-7B-Instruct-GGUF:Q4_K_M
```

魔搭会自动带上 `mmproj` 投影文件。拉取后在 `ollama list` 里确认模型名，
再到 llmFWL「首页 → 大模型配置」把模型名改成对应值即可；若想保持 `qwen2.5vl:7b` 这个名字，
也可以下载 GGUF 和 `mmproj-F16.gguf` 后用 `ollama create` 自建。

### 8.3 手动放置

下载完成后按第 2 节的目录结构放到 `<数据目录>/models/` 即可，应用内下载会跳过已存在的非空文件。
可在「模型下载 → 已安装模型」或 `python main.py --list-models` 中确认是否识别。

首次下载可能较慢；Kanade 权重体积较大。

## 9. 参考音频

克隆语音还需要一段参考音频，不需要下载：

- 3–10 秒
- 单人说话
- 无背景音乐或明显噪声
- WAV / MP3 均可

设置：

```text
设置 → 克隆语音（KokoClone）→ 参考音频（用于克隆）
```

## 10. 模型与许可

模型文件不随 llmFWL 分发，使用前请阅读对应模型仓库的许可条款：

- faster-whisper：Systran/faster-whisper-base
- Kokoro：hexgrad/Kokoro-82M 及 KokoClone 模型仓库
- Kanade：frothywater/kanade-12.5hz
- Vocos：charactr/vocos-mel-24khz

模型许可与 llmFWL 的 AGPL-3.0-only 许可相互独立。
