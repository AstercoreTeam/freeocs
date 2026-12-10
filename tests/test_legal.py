# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""许可协议：软件协议（中文）在前，开源协议（英文原文）在后。"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from freeocs import legal
from freeocs.api import UiApi

ROOT = Path(__file__).resolve().parent.parent


def _decode_rtf(source: str) -> str:
    """Decode the ASCII-only RTF subset produced by :func:`legal.installer_rtf`."""
    out: list[str] = []
    index = 0
    while index < len(source):
        char = source[index]
        if char == "\\":
            nxt = index + 1
            if nxt < len(source) and source[nxt] in "\\{}":
                out.append(source[nxt])
                index = nxt + 1
                continue
            if nxt < len(source) and source[nxt] == "u":
                cursor = nxt + 1
                sign = 1
                if source[cursor] == "-":
                    sign = -1
                    cursor += 1
                start = cursor
                while cursor < len(source) and source[cursor].isdigit():
                    cursor += 1
                code = sign * int(source[start:cursor])
                if code < 0:
                    code += 65536
                out.append(chr(code))
                if cursor < len(source) and source[cursor] == "?":
                    cursor += 1
                index = cursor
                continue
            cursor = nxt
            while cursor < len(source) and (
                source[cursor].isalnum() or source[cursor] in "-"
            ):
                cursor += 1
            word = source[nxt:cursor]
            if cursor < len(source) and source[cursor] == " ":
                cursor += 1
            if word in ("par", "line"):
                out.append("\n")
            elif word == "tab":
                out.append("\t")
            index = cursor
            continue
        if char in "{}":
            index += 1
            continue
        out.append(char)
        index += 1
    return "".join(out)


def _has_cjk(text: str) -> bool:
    return any("\u4e00" <= char <= "\u9fff" for char in text)


def test_software_agreement_is_chinese_and_comes_first() -> None:
    doc = legal.document()
    software = doc["software"]
    assert software["title"] == legal.AGREEMENT_TITLE
    assert "软件许可协议" in software["title"]
    assert _has_cjk(software["preamble"])
    assert len(software["sections"]) >= 4
    for section in software["sections"]:
        assert _has_cjk(section["heading"])
        assert section["paragraphs"]
        for paragraph in section["paragraphs"]:
            assert _has_cjk(paragraph)

    # 协议正文里不再把开源条款编进编号章节，开源协议单独成节。
    headings = [section["heading"] for section in software["sections"]]
    assert not any("开源协议" in heading for heading in headings)


def test_open_source_text_is_the_verbatim_english_license() -> None:
    open_source = legal.document()["open_source"]
    text = open_source["text"]
    assert open_source["spdx"] == "AGPL-3.0-only"
    assert "GNU AFFERO GENERAL PUBLIC LICENSE" in text
    assert "Version 3, 19 November 2007" in text
    # 「开源协议除外」：正文保持英文原文，不翻译。
    assert not _has_cjk(text)


def test_installer_text_lists_software_agreement_before_open_source() -> None:
    text = legal.installer_text()
    software_at = text.index(legal.AGREEMENT_TITLE)
    open_source_at = text.index("开源协议\n========")
    # 正文里 §一 提到过 AGPL 的全名，这里用小写匹配不到的全大写标题定位原文。
    license_text_at = text.index("GNU AFFERO GENERAL PUBLIC LICENSE")
    assert software_at < open_source_at
    assert open_source_at < license_text_at
    assert text.rstrip().endswith("XueZicheng <xuezicheng842@outlook.com>")


def test_installer_rtf_is_ascii_only_and_round_trips() -> None:
    rtf = legal.installer_rtf()
    assert all(ord(char) < 128 for char in rtf), "RTF 必须是纯 ASCII，中文用 \\uNNNN 转义"
    assert rtf.startswith("{\\rtf1")
    decoded = _decode_rtf(rtf)
    assert "软件许可协议" in decoded
    assert legal.AGREEMENT_SECTIONS[0]["heading"] in decoded
    assert legal.AGREEMENT_SECTIONS[0]["paragraphs"][0] in decoded
    assert "开源协议" in decoded
    assert "GNU AFFERO GENERAL PUBLIC LICENSE" in decoded
    assert "AGPL-3.0-only" in decoded
    assert decoded.index(legal.AGREEMENT_TITLE) < decoded.index("\n开源协议\n")


def test_write_installer_license_creates_the_rtf(tmp_path: Path) -> None:
    target = legal.write_installer_license(tmp_path / "legal")
    assert target.name == "llmFWL-license.rtf"
    assert target.read_text(encoding="ascii").startswith("{\\rtf1")


def test_api_exposes_the_license_document() -> None:
    result = UiApi(SimpleNamespace()).get_license_document()
    assert result["ok"] is True
    document = result["document"]
    assert document["software"]["title"] == legal.AGREEMENT_TITLE
    assert document["open_source"]["text"].strip().startswith("GNU AFFERO")


def test_settings_legal_section_is_rendered_by_the_shared_document() -> None:
    settings_js = (ROOT / "web" / "js" / "settings.js").read_text(encoding="utf-8")
    legal_js = (ROOT / "web" / "js" / "legal.js").read_text(encoding="utf-8")
    config = (ROOT / "freeocs" / "config.py").read_text(encoding="utf-8")
    assert '"custom": "legal"' in config
    assert 'section.custom === "legal"' in settings_js
    assert "LegalDoc.mount" in settings_js
    assert "get_license_document" in legal_js


def test_license_gate_mounts_the_shared_document() -> None:
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    app_js = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert 'id="license-doc-body"' in html
    assert 'src="js/legal.js' in html
    assert "LegalDoc.mount" in app_js
    # 旧的内联条款不再出现，正文只来自后端文档。
    assert "禁止将本程序拿去卖钱" not in html


def test_installer_license_page_is_generated_from_the_shared_source() -> None:
    script = (ROOT / "scripts" / "build_installer.py").read_text(encoding="utf-8")
    assert "LicenseFile=$LicenseFile" in script
    assert "write_installer_license" in script
    assert 'Path("build") / "legal"' in script
