# 17 · OTA 更新包

> 状态：v1.0.0 起提供。目标是用一个几 MB 的小包更新前端、模块和浏览器扩展，不重新下载模型 / Chromium / 冻结运行时。

## 1. 为什么是最小包

完整安装包约 1.6 GB，其中 99% 是模型和 Chromium。日常发布改的是：

- `web/` 前端页面；
- `packages/dist/*.focpkg` 模块包；
- `extension/dist/` 浏览器扩展。

这些加起来只有几 MB，所以 OTA 包只装这些内容。`models/`、`chromium/`、`_internal/`、`data/` 一律不允许出现在更新包里。

## 2. 包格式

OTA 包就是一个 zip：

```
ota.json
web/...
packages/dist/ucampus-0.13.20.focpkg
extension/dist/chromium/...
assets/...
```

`ota.json`：

```json
{
  "format": 1,
  "kind": "llmFWL-ota",
  "version": "1.0.0",
  "created_at": "2026-12-06T19:35:05+08:00",
  "min_app_version": "1.0.0",
  "notes": "本次更新说明",
  "files": [
    { "path": "web/index.html", "sha256": "<64 位十六进制>", "size": 1234 }
  ]
}
```

规则（`freeocs/ota.py` 实现）：

- `version` 必须是数字版本号（可带 `-beta` 后缀）；
- `min_app_version` 高于当前应用版本时拒绝安装；
- 路径必须是 POSIX 相对路径，禁止 `..`、绝对路径、盘符、反斜杠、符号链接；
- 只允许：`web/`、`packages/dist/`、`packages/src/`、`extension/dist/`、`assets/`；
  源码运行时额外允许 `freeocs/`、`main.py`（核心代码）；
- 每个文件必须带 `sha256` 和 `size`，解压后逐个校验；
- 单文件 ≤ 128 MB、总计 ≤ 512 MB、文件数 ≤ 5000。

## 3. 构建

```bash
# 最小内容包（推荐，安装版可直接用）
python scripts/build_ota.py

# 指定版本 / 说明 / 最低应用版本
python scripts/build_ota.py --version 1.0.1 --min-app-version 1.0.0 --notes "修复停止逻辑"

# 源码运行用：额外带上 freeocs/ 与 main.py
python scripts/build_ota.py --include-core

# 增量：只打包与旧 OTA 包内容不同的文件
python scripts/build_ota.py --diff dist/llmFWL-ota-1.0.0.zip
```

输出默认在 `dist/llmFWL-ota-<version>.zip`。`packages/dist` 只取每个模块的最新版本，不会把历史版本一起打进去。

`scripts/build_release.py` 默认在完整包之后自动生成 OTA（`--no-ota` 可跳过），所以一次发布同时得到：

- `dist/llmFWL/` 与 `dist/llmFWL.zip`：完整安装包；
- `dist/llmFWL-ota-<version>.zip`：小更新包。

## 4. 安装（界面）

入口：左侧导航 **更新与安装**（`#/updates`）。

页面分两块：

- **当前版本**：应用版本、运行方式（安装版/源码运行）、更新写入目录、上次更新、可用备份数、更新目录；
  按钮「回滚上次更新」「打开更新目录」「刷新状态」。备份被清理后「回滚」自动禁用。
- **导入本地包**：点「选择文件…」，支持 OTA 更新包（`ota.json`）与插件/模块包（`manifest.json`），
  由后端自动识别，前端不解压任何内容。

1. 选择文件后显示类型、版本、文件数/大小、说明、是否包含核心代码；
   不兼容（`min_app_version` 过高、安装版带核心代码、与内置包同名）会直接说明原因并禁用安装按钮。
2. 点「安装」并在确认框里确认：
   - 停止正在运行的模块；
   - OTA：校验并解压到 `<data>/updates/staging-*`，把将被覆盖的文件备份到
     `<data>/updates/backups/backup-*`，再逐个原子替换（`os.replace`）；
   - 插件/模块包：走 `PackageManager.install_zip`（校验、`<data>/packages/<id>/<version>/` 暂存、写 registry）；
   - 重新加载模块包、重新部署扩展、刷新主窗口与控制台窗口。
3. 安装后可点「回滚上次更新」恢复备份（保留最近 3 份备份）。

安装失败时会自动回滚已替换的文件，并保留原文件；OTA 的哈希校验在写入前完成，
被篡改的包不会覆盖任何文件。

插件包与其内置版本同名时会被拒绝：`PackageManager.discover()` 会忽略与内置包重名的外部包，
安装这样的包只会“成功”但没有效果，所以界面直接提示改用 OTA 更新包。

## 4.1 接口

| 接口 | 作用 |
| --- | --- |
| `get_update_state` | 版本、运行方式、上次更新、备份、`can_rollback`、更新目录 |
| `pick_update_package` | 过滤 `.zip` / `.otapkg` / `.focpkg` 的文件选择框 |
| `inspect_import_archive` | 识别压缩包类型并返回安装预览（不写入任何文件） |
| `inspect_update_package` | 同上，但只接受 OTA 包 |
| `install_import_archive` | 按识别结果走 OTA 或包安装，并重新加载 |
| `install_update_package` | `install_import_archive` 的 OTA 别名 |
| `rollback_update` | 恢复上次更新的备份 |
| `open_updates_dir` | 在文件管理器中打开 `<data>/updates` |

## 5. 安装版与源码运行的区别

| 运行方式 | 可更新内容 | 生效方式 |
| --- | --- | --- |
| 安装版（PyInstaller） | 前端、模块包、扩展 | 自动重新加载窗口与模块 |
| 源码运行（`python main.py`） | 上述内容 + `freeocs/`、`main.py` | 核心代码需重启应用 |

安装版拒绝包含 `freeocs/` 或 `main.py` 的包，并提示改用完整安装包：Python 代码已经打进 PyInstaller 的 PYZ，替换源文件不会生效。

## 6. 状态与目录

```
<data>/updates/
├── state.json          # 已安装版本、时间、备份名、历史
├── staging-*           # 安装临时目录（完成后删除）
└── backups/
    └── backup-YYYYmmdd-HHMMSS-xxxxxx/
        ├── backup.json
        └── <被覆盖的原始文件>
```

`get_update_state` 返回当前版本、运行方式、上次更新、可回滚状态与备份列表；界面据此渲染「软件更新」板块。

## 7. 安全边界

- 更新包是用户主动导入的本地文件，等同用户信任的代码；OTA 不做签名（与模块包一致）。
- 哈希校验只保证“文件与清单一致”，不保证来源可信。
- 任何路径穿越、符号链接、超大文件、未知目录都会被拒绝。
- 安装前会停止模块，避免边更新边运行。
