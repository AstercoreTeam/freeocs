# 18 · Windows 安装包与离线包

> v1.0.0 起使用 Inno Setup 7 生成单 exe 安装包，并按“模型档位”拆分安装包与离线包。

## 1. 命名规则

```
llmFWL-<kind>-<version>[-<variant>][-<platform>].<ext>
```

| 段 | 取值 | 说明 |
| --- | --- | --- |
| `kind` | `setup` / `pack` / `portable` / `ota` | 安装包 / 离线包 / 便携包 / 增量包 |
| `version` | `1.0.0`、`1.0.0-beta.1`、`1.0.0-rc.1` | SemVer，预发布后缀直接放在版本里 |
| `variant` | `models-asr-tts` / `models-asr` / `models-tts` / `models-select` / `models-none` / `chromium` | 装了什么 |
| `platform` | `win-x64` | 只用于便携包 |

约定：全小写 kebab-case；`llmFWL` 大小写固定；文件名不放日期/中文/空格。

## 2. 产物

### 安装包

| 文件名 | 内容 | 大小（约） |
| --- | --- | --- |
| `llmFWL-setup-<版本>-models-asr-tts.exe` | 核心 + Chromium + 全部模型 | 1.37 GB |
| `llmFWL-setup-<版本>-models-select.exe` | 同上，向导按 ASR / TTS 勾选 | 1.37 GB |
| `llmFWL-setup-<版本>-models-none.exe` | 核心 + Chromium，无模型；向导可导入离线包 | 451 MB |
| `llmFWL-setup-<版本>-models-asr.exe` | 核心 + Chromium + ASR | 574 MB |
| `llmFWL-setup-<版本>-models-tts.exe` | 核心 + Chromium + TTS | 1.27 GB |

### 离线包

| 文件名 | 内容 | 大小（约） |
| --- | --- | --- |
| `llmFWL-pack-<版本>-models-asr-tts.7z` | 总模型包 | 947 MB |
| `llmFWL-pack-<版本>-models-asr.7z` | faster-whisper base | 123 MB |
| `llmFWL-pack-<版本>-models-tts.7z` | Kokoro + Kanade + Vocos + WavLM | 821 MB |
| `llmFWL-pack-<版本>-chromium.7z` | 内置浏览器 | 177 MB |

### 便携包 / OTA

| 文件名 | 说明 |
| --- | --- |
| `llmFWL-portable-<版本>-win-x64.zip` | 免安装版 |
| `llmFWL-ota-<版本>.zip` | 小更新包，见 [17-ota-update.md](17-ota-update.md) |

## 3. 模型档位

| 档位 | 包含 | 大小 |
| --- | --- | --- |
| `asr` | `faster-whisper-base` | 141 MB |
| `tts` | `kokoclone`（Kokoro 英/中）+ `kanade` + `vocoder` + `torch`（WavLM） | 1.16 GB |
| `asr-tts` | 以上全部 | 1.30 GB |

本地没有独立的评测模型（朗读/角色扮演评分由网站完成）；WavLM 是 Kanade TTS 的硬依赖，归在 `tts`。

## 4. 安装包行为

- 按用户安装到 `%LOCALAPPDATA%\Programs\llmFWL`（`PrivilegesRequired=lowest`），数据仍在 `%LOCALAPPDATA%\llmFWL`。
- 升级使用同一 `AppId` 覆盖安装，保留用户数据；卸载默认保留 `%LOCALAPPDATA%\llmFWL`。
- 安装前用 `taskkill` 关闭正在运行的 `llmFWL.exe`。
- `models-select`：向导第 3 页勾选 ASR / TTS，不勾选的模型不复制到磁盘。
- `models-none`：向导“离线模型包”页自动检测安装包同目录的 `llmFWL-pack-<版本>-models-*.7z`，也可「浏览…」选择；跳过则安装后在应用内下载。
- 安装后从 `{app}\models`、`{app}\chromium` 读取模型和浏览器（程序会自动识别）。

## 5. 构建

```powershell
# 完整发布：应用 + 便携包 + OTA + 3 个安装包 + 4 个离线包
python scripts/build_release.py

# 只出完整安装包（模型全内置）
python scripts/build_release.py --setup models-asr-tts

# 只出最小安装包 + 全部离线包
python scripts/build_release.py --setup models-none --pack all

# 复用已有 dist/llmFWL，单独构建安装包/离线包
python scripts/build_installer.py --setup models-asr-tts --setup models-select --setup models-none --pack all

# 只构建离线包
python scripts/build_packs.py --pack all

# 预发布版本
python scripts/build_release.py --version 1.0.0-beta.1 --setup models-none
```

`--setup all` 等价于 `models-asr-tts`、`models-select`、`models-none`；`--pack all` 等价于 4 个离线包。

## 6. 环境要求

- Inno Setup 7（`ISCC.exe`，默认 `C:\Program Files\Inno Setup 7\ISCC.exe`；也可设置 `ISCC` 环境变量）。
- 7-Zip（构建离线包；默认 `C:\Program Files\7-Zip\7z.exe`，可设置 `SEVEN_ZIP`）。
- 安装包构建需要约 2 倍产物大小的临时空间；完整安装包压缩约需 20–60 分钟（取决于 CPU）。

## 7. 已知限制

- 单 exe 安装包上限约 4 GB（Inno 6.5.2 起）；超过请分卷或拆离线包。
- 未签名的安装器会触发 SmartScreen“未知发布者”。
- 装到 `Program Files`（所有用户）会让 OTA 写 `_internal` 需要管理员；建议保持按用户安装。
- 安装包只支持 Windows x64。
