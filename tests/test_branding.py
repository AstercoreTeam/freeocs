# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

from pathlib import Path

from freeocs import APP_NAME

ROOT = Path(__file__).resolve().parent.parent


def test_app_name_is_branded() -> None:
    assert APP_NAME == "llmFWL"


def test_logo_assets_exist() -> None:
    logo = ROOT / "assets" / "logo.png"
    web_logo = ROOT / "web" / "assets" / "logo.png"
    favicon = ROOT / "web" / "favicon.ico"
    exe_icon = ROOT / "assets" / "app.ico"
    for path in (logo, web_logo, favicon, exe_icon):
        assert path.is_file(), path
        assert path.stat().st_size > 0


def test_logo_is_a_square_png_and_ico_has_windows_sizes() -> None:
    from PIL import Image

    with Image.open(ROOT / "assets" / "logo.png") as image:
        assert image.format == "PNG"
        assert image.size == (512, 512)

    with Image.open(ROOT / "assets" / "app.ico") as icon:
        sizes = icon.info.get("sizes", set())
    for size in (16, 32, 48, 256):
        assert (size, size) in sizes


def test_index_html_uses_the_logo_and_brand() -> None:
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert "assets/logo.png" in html
    assert "favicon.ico" in html
    assert "<title>llmFWL - 学习助手</title>" in html


def test_build_adds_the_windows_icon() -> None:
    source = (ROOT / "scripts" / "build_app.py").read_text(encoding="utf-8")
    assert 'ROOT / "assets" / "app.ico"' in source
    assert '"--icon"' in source


def test_license_gate_shows_the_art_before_the_agreement() -> None:
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    gate = html.index('id="license-gate"')
    art = html.index('class="license-art"')
    terms = html.index('id="license-doc"')
    assert gate < art < terms
    assert 'src="assets/onboarding-hero.jpg"' in html


def test_user_agreement_page_has_the_required_sections() -> None:
    from freeocs import legal

    headings = [item["heading"] for item in legal.AGREEMENT_SECTIONS]
    assert headings, "软件许可协议必须有正文"
    text = "\n".join(
        [legal.AGREEMENT_PREAMBLE]
        + [paragraph for item in legal.AGREEMENT_SECTIONS for paragraph in item["paragraphs"]]
    )
    for keyword in ("荒废学业", "卖钱", "校规校纪", "免责"):
        assert keyword in text, keyword

    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert 'id="license-open-doc"' in html
    assert 'id="license-doc-agree"' in html
    assert "AGPL-3.0-only" in html.lower() or "AGPL-3.0-only" in legal.OPEN_SOURCE_SPDX


def test_license_document_controls_are_wired() -> None:
    script = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    for token in (
        "license-open-doc",
        "license-doc-close",
        "license-doc-back",
        "license-doc-agree",
        "show-doc",
    ):
        assert token in script, token
