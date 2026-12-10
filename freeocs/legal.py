# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""许可协议文档的唯一来源。

三处展示共用这一份文本：

* 首次启动的协议弹窗（``web/index.html`` + ``web/js/legal.js``）
* 「设置 → 许可协议」（同上，渲染进设置页）
* 安装包的许可页（``scripts/build_installer.py`` 编译前生成 RTF）

软件许可协议用中文撰写；开源协议部分保留 AGPL-3.0-only 的英文原文，
不做翻译，避免译文与原文产生歧义。
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from .paths import app_root, repo_root

AGREEMENT_TITLE = "llmFWL 软件许可协议"
AGREEMENT_VERSION = "2026-12"
AGREEMENT_LEAD = "2026-12 版 · 安装、运行或使用本程序即表示你已阅读并同意本协议"

AGREEMENT_PREAMBLE = (
    "本协议是你与 llmFWL 的作者及贡献者（以下称“本项目团队”）之间就本程序的使用所达成的约定。"
    "安装、运行或以其他方式使用本程序，即表示你已阅读、理解并同意本协议全部条款；"
    "如不同意，请停止使用并卸载本程序。"
)

#: 软件许可协议正文（中文）。顺序即展示顺序。
AGREEMENT_SECTIONS: tuple[dict[str, Any], ...] = (
    {
        "heading": "一、协议范围",
        "paragraphs": (
            "本协议适用于 llmFWL 桌面程序、内置浏览器组件、浏览器扩展、内置模块与插件，"
            "以及随附的模型、文档和更新包。",
            "本程序以 GNU Affero General Public License v3.0 only（AGPL-3.0-only）开源发布。"
            "本协议只约定使用行为与免责事项，不削减、也不替代该开源许可授予你的任何权利；"
            "两者表述不一致时，以开源许可为准，详见下文「开源协议」。",
        ),
    },
    {
        "heading": "二、许可的授予",
        "paragraphs": (
            "在遵守本协议的前提下，本项目团队授予你个人、非独占、不可转让的许可，"
            "用于本人在线课程的学习辅助，例如播放课程视频、整理笔记、听写与练习等重复性操作。",
            "你可以自由复制、修改和再分发本程序，但必须遵守 AGPL-3.0-only：分发时提供完整的对应源代码、"
            "保留原有版权声明，并以相同许可发布修改版。",
            "本程序免费提供，本项目团队不因本协议向你收取任何费用。",
        ),
    },
    {
        "heading": "三、使用限制",
        "paragraphs": (
            "禁止用于荒废学业：本程序是学习辅助工具，用来减少播放、听写、刷题这类重复操作。"
            "请保证你仍在正常参与课程学习，不得用本程序替考、代刷学分，"
            "也不得以其他方式规避学校要求的实质性学习过程。",
            "禁止将本程序拿去卖钱：任何人不得将本程序或其修改版作为付费商品出售、捆绑销售，"
            "或以「代刷服务」等名义收费；也不得删除版权声明后冒充原创发布。",
            "不得用于替代他人完成学业任务，不得把本程序用于考试、测评等需要本人独立完成的场景。",
            "不得利用本程序从事违反法律法规、违反所在学校规定，或违反课程平台服务条款的行为。",
        ),
    },
    {
        "heading": "四、你的责任",
        "paragraphs": (
            "遵守你所在高校的校规校纪：各高校对在线课程、作业和考试的规定并不相同。"
            "使用前请自行确认学校的具体要求，包括是否允许使用自动化工具、是否允许代刷、"
            "作业与考试的提交规范等。本程序不构成任何合规承诺。",
            "保管好你的账号与凭证：课程平台账号、密码、API Key 等由你自行保管，"
            "本程序只在本机保存你填写的配置，不会上传到本项目团队的服务器。",
            "因使用或无法使用本程序导致的成绩、学分、学籍、账号封禁、作业提交异常等后果，由你自行承担。",
        ),
    },
    {
        "heading": "五、免责声明",
        "paragraphs": (
            "本程序按「现状」提供，不附带任何明示或默示的担保，"
            "包括但不限于适销性、特定用途适用性和不侵权的担保。",
            "课程网站随时可能改版、增加验证或调整接口，自动化流程可能失效。"
            "本项目团队不承诺本程序始终可用，也不承诺任何操作一定成功；"
            "自动提交等高风险操作默认关闭，需要你主动开启。",
            "在法律允许的最大范围内，本项目团队不对因使用或无法使用本程序造成的任何直接、间接、"
            "附带、特殊或后果性损失承担责任，包括数据丢失、设备损坏、账号处罚和学业损失。",
        ),
    },
    {
        "heading": "六、协议变更与终止",
        "paragraphs": (
            "本项目团队可能随版本更新调整本协议，更新后的文本随新版本发布并在程序内展示；"
            "更新后继续使用本程序，视为你接受修订后的协议。",
            "你违反本协议时，本协议授予你的许可自动终止，你应停止使用并删除本程序的所有副本。"
            "开源许可赋予你的权利不因本协议终止而消灭，但仍须遵守 AGPL-3.0-only。",
            "本协议未约定的事项，适用中华人民共和国法律。",
        ),
    },
)

OPEN_SOURCE_TITLE = "GNU Affero General Public License v3.0 only"
OPEN_SOURCE_SPDX = "AGPL-3.0-only"
OPEN_SOURCE_URL = "https://spdx.org/licenses/AGPL-3.0-only.html"
OPEN_SOURCE_INTRO = (
    "本程序以 AGPL-3.0-only 发布。许可证正文保留英文原文，未作翻译："
    "译文可能与原文含义不一致，以英文原文为准，中文说明仅供理解。"
    "你可以自由使用、修改和再分发，但分发时必须提供完整源码并保留相同许可。"
)
OPEN_SOURCE_NOTICE = "部分代码与题型知识移植自下列项目，合并后的作品同样以 AGPL-3.0-only 分发："
OPEN_SOURCE_CREDITS: tuple[dict[str, str], ...] = (
    {
        "name": "UnipusAI-Helper",
        "url": "https://github.com/YSJohnson/UnipusAI-Helper",
        "spdx": "AGPL-3.0-only",
        "note": "U校园题型契约、DOM 选择器与提示词写法。",
    },
    {
        "name": "WELearnHelper",
        "url": "https://github.com/SSmJaE/WELearn",
        "spdx": "GPL-3.0-only",
        "note": "WE Learn 课件 et-* 答案结构与答案数据地址的约定。",
    },
)

COPYRIGHT = (
    "Copyright 2026 AstercoreTeam\n"
    "qincnd <qincnd@qq.com>\n"
    "XueZicheng <xuezicheng842@outlook.com>"
)

_LICENSE_NAMES = ("LICENSE", "LICENSE.txt", "LICENSE.md")


def _candidates() -> list[Path]:
    roots: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        roots.append(Path(meipass))
    try:
        roots.append(app_root())
    except Exception:  # noqa: BLE001 - 路径解析失败时退回源码目录
        pass
    try:
        roots.append(repo_root())
    except Exception:  # noqa: BLE001
        pass
    candidates: list[Path] = []
    for root in roots:
        for name in _LICENSE_NAMES:
            candidates.append(root / name)
        candidates.append(root / "_internal" / _LICENSE_NAMES[0])
    return candidates


def license_path() -> Path | None:
    """Return the bundled ``LICENSE`` file, or ``None`` when it is missing."""
    for candidate in _candidates():
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def open_source_text() -> str:
    """Return the verbatim AGPL-3.0-only text (English, untranslated)."""
    path = license_path()
    if path is None:
        return (
            "LICENSE 文件缺失，无法在程序内展示许可证原文。"
            f"请访问 {OPEN_SOURCE_URL} 查看 AGPL-3.0-only 全文。"
        )
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return f"无法读取 LICENSE 文件，请访问 {OPEN_SOURCE_URL} 查看全文。"
    return text.replace("\r\n", "\n").strip("\n")


def software_document() -> dict[str, Any]:
    return {
        "title": AGREEMENT_TITLE,
        "version": AGREEMENT_VERSION,
        "lead": AGREEMENT_LEAD,
        "preamble": AGREEMENT_PREAMBLE,
        "sections": [
            {"heading": item["heading"], "paragraphs": list(item["paragraphs"])}
            for item in AGREEMENT_SECTIONS
        ],
    }


def open_source_document() -> dict[str, Any]:
    return {
        "title": OPEN_SOURCE_TITLE,
        "spdx": OPEN_SOURCE_SPDX,
        "url": OPEN_SOURCE_URL,
        "intro": OPEN_SOURCE_INTRO,
        "notice": OPEN_SOURCE_NOTICE,
        "credits": [dict(item) for item in OPEN_SOURCE_CREDITS],
        "license_file": str(license_path() or ""),
        "text": open_source_text(),
    }


def document() -> dict[str, Any]:
    """Everything the frontend needs, software agreement first."""
    return {
        "software": software_document(),
        "open_source": open_source_document(),
        "copyright": COPYRIGHT,
    }


def installer_text() -> str:
    """Plain-text license page: software agreement first, AGPL text after it."""
    parts: list[str] = [AGREEMENT_TITLE, AGREEMENT_LEAD, "", AGREEMENT_PREAMBLE, ""]
    for item in AGREEMENT_SECTIONS:
        parts.append(item["heading"])
        parts.extend(item["paragraphs"])
        parts.append("")
    parts.extend(
        [
            "开源协议",
            "=" * 8,
            OPEN_SOURCE_INTRO,
            f"{OPEN_SOURCE_TITLE}（{OPEN_SOURCE_SPDX}）",
            OPEN_SOURCE_URL,
            "",
            OPEN_SOURCE_NOTICE,
        ]
    )
    for item in OPEN_SOURCE_CREDITS:
        parts.append(f"  {item['name']}（{item['spdx']}）{item['url']}")
        parts.append(f"    {item['note']}")
    parts.extend(["", "-" * 72, "", open_source_text(), "", COPYRIGHT, ""])
    return "\n".join(parts)


def _rtf_escape(text: str) -> str:
    """Encode text as pure-ASCII RTF (CJK via ``\\uNNNN?`` escapes)."""
    chunks: list[str] = []
    for char in text:
        if char == "\\":
            chunks.append("\\\\")
        elif char in "{}":
            chunks.append("\\" + char)
        elif char == "\n":
            chunks.append("\\par\n")
        elif char == "\t":
            chunks.append("\\tab ")
        elif ord(char) < 128:
            chunks.append(char)
        else:
            code = ord(char)
            if code > 0xFFFF:
                code -= 0x10000
                for unit in (0xD800 + (code >> 10), 0xDC00 + (code & 0x3FF)):
                    chunks.append(f"\\u{unit - 65536 if unit > 32767 else unit}?")
            else:
                chunks.append(f"\\u{code - 65536 if code > 32767 else code}?")
    return "".join(chunks)


def installer_rtf() -> str:
    """Inno Setup ``LicenseFile`` content: reflowed RTF, ASCII-only."""
    body: list[str] = []
    body.append(f"{{\\fs28\\b {_rtf_escape(AGREEMENT_TITLE)}\\b0\\par}}")
    body.append(f"{{\\fs18\\cf2 {_rtf_escape(AGREEMENT_LEAD)}\\cf0\\par}}")
    body.append("\\par")
    body.append(f"{_rtf_escape(AGREEMENT_PREAMBLE)}\\par")

    for item in AGREEMENT_SECTIONS:
        body.append("\\par")
        body.append(f"{{\\fs22\\b {_rtf_escape(item['heading'])}\\b0\\par}}")
        for paragraph in item["paragraphs"]:
            body.append(f"{_rtf_escape(paragraph)}\\par")

    body.append("\\par")
    body.append("\\pard\\brdrb\\brdrs\\brdrw10\\brsp20\\par")
    body.append(f"{{\\fs26\\b {_rtf_escape('开源协议')}\\b0\\par}}")
    body.append(f"{_rtf_escape(OPEN_SOURCE_INTRO)}\\par")
    body.append("\\par")
    body.append(
        f"{{\\fs22\\b {_rtf_escape(OPEN_SOURCE_TITLE)}\\b0\\par}}"
    )
    body.append(f"{_rtf_escape(OPEN_SOURCE_SPDX + ' · ' + OPEN_SOURCE_URL)}\\par")
    body.append("\\par")
    body.append(f"{_rtf_escape(OPEN_SOURCE_NOTICE)}\\par")
    # 逐条列出移植来源，保持与界面一致。
    for item in OPEN_SOURCE_CREDITS:
        body.append(
            f"{_rtf_escape('· ' + item['name'] + '（' + item['spdx'] + '） ' + item['note'])}"
        )
        body.append(f"{{\\cf2 {_rtf_escape(item['url'])}\\cf0\\par}}")
    body.append("\\par")
    body.append("\\pard\\brdrb\\brdrs\\brdrw10\\brsp20\\par")
    body.append(f"{{\\fs18\\cf2 {_rtf_escape('以下为许可证英文原文，未作翻译。')}\\cf0\\par}}")
    body.append("\\par")
    for line in open_source_text().split("\n"):
        body.append(f"{_rtf_escape(line)}\\par")
    body.append("\\par")
    body.append(f"{{\\fs18\\cf2 {_rtf_escape(COPYRIGHT.replace(chr(10), ' / '))}\\cf0\\par}}")
    inner = "\n".join(body)
    return (
        "{\\rtf1\\ansi\\ansicpg936\\deff0\n"
        "{\\fonttbl{\\f0\\fnil\\fcharset134 Microsoft YaHei;}}\n"
        "{\\colortbl;\\red0\\green0\\blue0;\\red110\\green110\\blue110;}\n"
        "\\f0\\fs20\n"
        f"{inner}\n"
        "}"
    )


def write_installer_license(directory: Path) -> Path:
    """Write ``llmFWL-license.rtf`` for Inno Setup and return its path."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / "llmFWL-license.rtf"
    target.write_text(installer_rtf(), encoding="ascii")
    return target
