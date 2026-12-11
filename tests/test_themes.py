# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Tests for dual-mode theme pack management and API integration."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from freeocs.api import NAV
from freeocs.themes import BUILTIN_THEMES, GACHA_THEMES, ThemeManager


def test_builtin_themes_have_both_modes(tmp_path: Path) -> None:
    manager = ThemeManager(tmp_path / "themes")
    themes = manager.list_themes()
    ids = [item["id"] for item in themes]
    assert ids == [t["id"] for t in BUILTIN_THEMES]
    for item in themes:
        assert item["builtin"] is True
        assert "light" in item["modes"]
        assert "dark" in item["modes"]


def test_install_json_theme_and_sanitize_vars(tmp_path: Path) -> None:
    manager = ThemeManager(tmp_path / "themes")
    src = tmp_path / "mint.json"
    src.write_text(
        json.dumps(
            {
                "id": "mint-leaf",
                "name": "薄荷清风",
                "modes": {
                    "light": {"vars": {"--primary": "#10b981", "bad-key": "red"}},
                    "dark": {"vars": {"--primary": "#34d399"}},
                },
            }
        ),
        encoding="utf-8",
    )
    installed = manager.install_from_file(src)
    assert installed["id"] == "mint-leaf"
    assert installed["modes"]["light"]["vars"] == {"--primary": "#10b981"}
    assert installed["modes"]["dark"]["vars"] == {"--primary": "#34d399"}
    assert manager.get_theme("mint-leaf")["name"] == "薄荷清风"


def test_install_css_theme(tmp_path: Path) -> None:
    manager = ThemeManager(tmp_path / "themes")
    src = tmp_path / "NeonStyle.css"
    src.write_text(":root { --primary: #e11d48; }", encoding="utf-8")
    installed = manager.install_from_file(src)
    assert installed["id"] == "neonstyle"
    assert "--primary: #e11d48" in installed["modes"]["light"]["css"]
    assert "--primary: #e11d48" in installed["modes"]["dark"]["css"]


def test_install_zip_theme_with_assets_and_reject_traversal(tmp_path: Path) -> None:
    manager = ThemeManager(tmp_path / "themes")
    pkg = tmp_path / "starlight.zip"
    with zipfile.ZipFile(pkg, "w") as zf:
        zf.writestr(
            "theme.json",
            json.dumps(
                {
                    "id": "starlight",
                    "name": "星光",
                    "background_image": "bg.png",
                }
            ),
        )
        zf.writestr("light.css", "body { letter-spacing: 0.2px; }")
        zf.writestr("dark.css", "body { letter-spacing: 0.4px; }")
        zf.writestr("bg.png", b"\x89PNG\r\n\x1a\n")

    installed = manager.install_from_file(pkg)
    assert installed["id"] == "starlight"
    assert installed["modes"]["light"]["background_image"].startswith("data:image/png;base64,")
    assert "0.2px" in installed["modes"]["light"]["css"]
    assert "0.4px" in installed["modes"]["dark"]["css"]

    bad_pkg = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad_pkg, "w") as zf:
        zf.writestr("../evil.txt", "nope")
    with pytest.raises(ValueError, match="不安全路径"):
        manager.install_from_file(bad_pkg)


def test_delete_theme_rules(tmp_path: Path) -> None:
    manager = ThemeManager(tmp_path / "themes")
    with pytest.raises(ValueError, match="内置主题"):
        manager.delete_theme("default")

    css = tmp_path / "temp.css"
    css.write_text("body {}", encoding="utf-8")
    installed = manager.install_from_file(css)
    assert manager.delete_theme(installed["id"]) is True
    assert manager.delete_theme(installed["id"]) is False


def test_nav_places_themes_below_updates() -> None:
    ids = [item["id"] for item in NAV]
    assert "updates" in ids
    assert "themes" in ids
    assert ids.index("themes") == ids.index("updates") + 1


def test_legendary_themes_have_svg_backgrounds_shapes_and_under_1mb() -> None:
    legendary = [t for t in GACHA_THEMES if t.get("rarity") == "legendary"]
    assert len(legendary) >= 5
    for theme in legendary:
        raw_bytes = len(json.dumps(theme, ensure_ascii=False).encode("utf-8"))
        assert raw_bytes <= 1024 * 1024
        assert theme["modes"]["light"]["background_image"].startswith("data:image/svg+xml;base64,")
        assert theme["modes"]["dark"]["background_image"].startswith("data:image/svg+xml;base64,")
    ba = next(t for t in legendary if t["id"] == "kivotos-schale")
    assert "clip-path: polygon(" in ba["modes"]["light"]["css"]


def test_install_rejects_theme_over_1mb(tmp_path: Path) -> None:
    manager = ThemeManager(tmp_path / "themes")
    oversized = tmp_path / "huge.css"
    oversized.write_text("/* " + ("a" * (1024 * 1024 + 64)) + " */", encoding="utf-8")
    with pytest.raises(ValueError, match="1 MB"):
        manager.install_from_file(oversized)
