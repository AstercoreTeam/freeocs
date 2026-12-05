# 本地克隆语音（KokoClone）

使用 KokoClone（Kokoro TTS + Kanade 声音克隆 + Vocos 声码器）在本地离线合成本人声音。

## 两种运行方式

**内置模式（默认，打包版即用）**：torch / kokoro-onnx / kanade-tokenizer / vocos 随程序打包，
只需要准备模型文件，目录结构如下（`models/` 会在启动时自动查找）：

```text
models/
  kokoclone/model/kokoro.onnx               # 英文 Kokoro
  kokoclone/model/kokoro-v1.1-zh.onnx       # 中文 Kokoro
  kokoclone/model/config-v1.1-zh.json       # 中文 vocab 表（必需）
  kokoclone/voice/voices-v1.0.bin
  kokoclone/voice/voices-v1.1-zh.bin
  kanade/config.yaml
  kanade/model.safetensors
  vocoder/config.yaml                       # Vocos 声码器（必需）
  vocoder/pytorch_model.bin
  torch/hub/checkpoints/wavlm_base_plus.pth # WavLM 权重（必需，约 360 MB）
```

**外部模式**：选择一个已有 KokoClone 环境的 Python 与项目目录（开发机兼容用）。
在 设置 → 克隆语音 → 运行方式 里切换。

## 模型如何定位

1. 用户显式配置的路径（设置页四个文件 + Vocoder 目录）优先。
2. 否则按 `models/` 搜索：数据目录 `<data>/models`、包数据目录、程序目录（打包版为 exe 同级
   `models/`）、源码仓库根目录 `models/`。
3. **Vocoder 单独查找**：即使 Kokoro/Kanade 在一个目录、vocoder 在另一个目录也能组合使用。
4. 本地都没有 Vocoder 时，依次尝试：
   1) 软件包数据目录里的缓存 `<data>/package-data/tts_kokoclone/vocoder`；
   2) `HF_ENDPOINT`（若已设置）；
   3) Hugging Face 官方 → `hf-mirror.com` → `hf-mirror.net` 下载
      `charactr/vocos-mel-24khz` 的 `config.yaml` + `pytorch_model.bin`（约 54 MB）。
   全部失败时给出可操作的中文错误提示，而不是裸的 Hub 异常。
5. **WavLM 权重**同样会在所有模型根下查找 `torch/hub/checkpoints/wavlm_base_plus.pth`，
   找到后把该 `torch/` 设为 `TORCH_HOME`；否则 torchaudio 会从 `download.pytorch.org`
   下载约 360 MB（离线机器会报 `urlopen error`，现在会转成“请放到 models/torch/...”）。

## 中文 / 日文语音

`misaki` 的中文音素链依赖 `pypinyin`、`ordered-set`、`cn2an`、`jieba`（即 `misaki[zh]`）。
安装/打包时必须包含这些包，否则 `language=zh` 会报 `No module named ...`。
另外中文 Kokoro 需要 `config-v1.1-zh.json`（`hexgrad/Kokoro-82M-v1.1-zh` 的 `config.json`），
缺少时会 `KeyError('vocab')`；程序只接受真正含 `vocab` 表的配置文件。

## 合成方式

```text
llmFWL TTS 能力
  → 写请求 JSON（文本、语言、参考音频、输出路径）
  → 调用 KokoClone Python 的 core.cloner.KokoClone
  → 读取生成的 WAV（U 校园上传前再转 MP3）
```

参考音频只保存在本机；不会上传。首次合成会加载 Kanade（数十秒），之后使用内存缓存；
每合成 6 次会释放一次大缓存，避免长页面耗尽内存。

---

## License / 许可

Copyright (C) 2026 qincnd <qincnd@qq.com>, XueZicheng <xuezicheng842@outlook.com>, AstercoreTeam.

This project is licensed under the **GNU Affero General Public License v3.0 only** (`AGPL-3.0-only`).
See [https://spdx.org/licenses/AGPL-3.0-only.html](https://spdx.org/licenses/AGPL-3.0-only.html).
