# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Dual-mode (light/dark) theme pack management and local installation."""

from __future__ import annotations

import base64
import json
import mimetypes
import re
import shutil
import zipfile
from copy import deepcopy
from pathlib import Path
from typing import Any

_VALID_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_VALID_VAR_RE = re.compile(r"^--[a-zA-Z0-9_-]{1,64}$")
_MAX_ZIP_FILES = 64
_MAX_THEME_PACK_BYTES = 1 * 1024 * 1024
_MAX_ZIP_BYTES = _MAX_THEME_PACK_BYTES
_MAX_IMAGE_BYTES = _MAX_THEME_PACK_BYTES
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}


def _svg_data_uri(svg: str) -> str:
    encoded = base64.b64encode(svg.strip().encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "-", value.strip().lower()).strip("-_")
    if not slug or not slug[0].isalnum():
        slug = f"theme-{slug}" if slug else "custom-theme"
    return slug[:64]


def _sanitize_vars(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    cleaned: dict[str, str] = {}
    for key, val in raw.items():
        name = str(key or "").strip()
        if not _VALID_VAR_RE.match(name):
            continue
        if isinstance(val, (str, int, float)):
            text = str(val).strip()
            if text and len(text) <= 512:
                cleaned[name] = text
    return cleaned


def _resolve_image_ref(ref: str, base_dir: Path | None) -> str:
    value = str(ref or "").strip()
    if not value:
        return ""
    if value.startswith(("data:image/", "http://", "https://")):
        return value
    if base_dir is None:
        return ""
    candidate = (base_dir / value).resolve()
    try:
        candidate.relative_to(base_dir.resolve())
    except ValueError:
        return ""
    if not candidate.is_file() or candidate.suffix.lower() not in _IMAGE_EXTS:
        return ""
    if candidate.stat().st_size > _MAX_IMAGE_BYTES:
        raise ValueError(f"背景图片过大（单个主题包总体积不可超过 1 MB）：{candidate.name}")
    mime, _ = mimetypes.guess_type(candidate.name)
    if not mime:
        mime = "image/png"
    encoded = base64.b64encode(candidate.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _normalize_mode_block(
    raw: Any, *, base_dir: Path | None = None
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {"vars": {}, "css": "", "background_image": ""}
    return {
        "vars": _sanitize_vars(raw.get("vars")),
        "css": str(raw.get("css") or ""),
        "background_image": _resolve_image_ref(
            str(raw.get("background_image") or ""), base_dir
        ),
    }


def _normalize_theme_payload(
    raw: dict[str, Any],
    *,
    fallback_id: str = "",
    fallback_name: str = "",
    builtin: bool = False,
    base_dir: Path | None = None,
) -> dict[str, Any]:
    raw_id = str(raw.get("id") or fallback_id or "").strip().lower()
    theme_id = raw_id if _VALID_ID_RE.match(raw_id) else _slugify(raw_id or fallback_name)
    name = str(raw.get("name") or fallback_name or theme_id).strip()[:80]
    description = str(raw.get("description") or "").strip()[:240]
    author = str(raw.get("author") or "").strip()[:80]
    version = str(raw.get("version") or "1.0.0").strip()[:32]

    shared_vars = _sanitize_vars(raw.get("vars"))
    shared_css = str(raw.get("css") or "")
    shared_bg = _resolve_image_ref(str(raw.get("background_image") or ""), base_dir)

    modes_raw = raw.get("modes") if isinstance(raw.get("modes"), dict) else {}
    light_block = _normalize_mode_block(modes_raw.get("light"), base_dir=base_dir)
    dark_block = _normalize_mode_block(modes_raw.get("dark"), base_dir=base_dir)

    for block in (light_block, dark_block):
        if shared_vars:
            merged = dict(shared_vars)
            merged.update(block["vars"])
            block["vars"] = merged
        if shared_css and block["css"]:
            block["css"] = f"{shared_css}\n{block['css']}"
        elif shared_css:
            block["css"] = shared_css
        if not block["background_image"] and shared_bg:
            block["background_image"] = shared_bg

    gacha_only = bool(raw.get("gacha_only", False))
    rarity_raw = str(raw.get("rarity") or "").strip().lower()
    rarity = rarity_raw if rarity_raw in ("rare", "epic", "legendary") else ("rare" if gacha_only else "")

    payload: dict[str, Any] = {
        "id": theme_id,
        "name": name,
        "description": description,
        "author": author,
        "version": version,
        "builtin": builtin,
        "modes": {
            "light": light_block,
            "dark": dark_block,
        },
    }
    if gacha_only:
        payload["gacha_only"] = True
        payload["rarity"] = rarity
    return payload


BUILTIN_THEMES: list[dict[str, Any]] = [
    {
        "id": "default",
        "name": "默认极光",
        "description": "浅色清新青灰磨砂，深色极光紫黑曜石。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "modes": {
            "light": {"vars": {}, "css": "", "background_image": ""},
            "dark": {"vars": {}, "css": "", "background_image": ""},
        },
    },
    {
        "id": "sakura",
        "name": "樱花绯语",
        "description": "浅色柔粉宣纸，深色夜樱绯紫玻璃。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#fdf4f6",
                    "--bg-soft": "#f9e7ec",
                    "--surface": "#ffffff",
                    "--surface-2": "rgba(255, 248, 250, 0.88)",
                    "--surface-glass": "rgba(255, 255, 255, 0.80)",
                    "--surface-elevated": "rgba(255, 250, 252, 0.86)",
                    "--primary": "#db2777",
                    "--primary-hover": "#be185d",
                    "--primary-soft": "rgba(219, 39, 119, 0.12)",
                    "--primary-text": "#be185d",
                    "--primary-gradient": "linear-gradient(135deg, #f472b6 0%, #db2777 100%)",
                    "--primary-glow": "0 2px 10px rgba(219, 39, 119, 0.24), inset 0 1px 0 rgba(255, 255, 255, 0.3)",
                    "--focus-ring": "rgba(219, 39, 119, 0.20)",
                    "--nav-active-border": "rgba(219, 39, 119, 0.26)",
                    "--ambient-glow": "radial-gradient(680px 320px at 18% -60px, rgba(244, 114, 182, 0.16), transparent 70%), radial-gradient(620px 300px at 86% -40px, rgba(251, 113, 133, 0.10), transparent 70%)",
                },
                "css": "",
                "background_image": "",
            },
            "dark": {
                "vars": {
                    "--bg": "#120911",
                    "--bg-soft": "#1b0e19",
                    "--surface": "#21121f",
                    "--surface-2": "rgba(38, 20, 36, 0.76)",
                    "--surface-glass": "rgba(33, 18, 31, 0.78)",
                    "--surface-elevated": "rgba(29, 15, 27, 0.84)",
                    "--primary": "#f472b6",
                    "--primary-hover": "#ec4899",
                    "--primary-soft": "rgba(244, 114, 182, 0.18)",
                    "--primary-text": "#f9a8d4",
                    "--primary-gradient": "linear-gradient(135deg, #f472b6 0%, #db2777 100%)",
                    "--primary-glow": "0 2px 14px rgba(244, 114, 182, 0.35), inset 0 1px 0 rgba(255, 255, 255, 0.22)",
                    "--focus-ring": "rgba(244, 114, 182, 0.26)",
                    "--nav-active-border": "rgba(244, 114, 182, 0.36)",
                    "--ambient-glow": "radial-gradient(680px 320px at 20% -70px, rgba(244, 114, 182, 0.20), transparent 70%), radial-gradient(580px 280px at 85% -40px, rgba(192, 132, 252, 0.12), transparent 70%)",
                },
                "css": "",
                "background_image": "",
            },
        },
    },
    {
        "id": "forest",
        "name": "松林琥珀",
        "description": "浅色象牙松林翠绿，深色深林苔绿配暖金。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#f2f5f1",
                    "--bg-soft": "#e6ede4",
                    "--surface": "#ffffff",
                    "--surface-2": "rgba(246, 250, 245, 0.88)",
                    "--surface-glass": "rgba(255, 255, 255, 0.80)",
                    "--surface-elevated": "rgba(250, 253, 249, 0.86)",
                    "--primary": "#15803d",
                    "--primary-hover": "#166534",
                    "--primary-soft": "rgba(21, 128, 61, 0.12)",
                    "--primary-text": "#166534",
                    "--primary-gradient": "linear-gradient(135deg, #22c55e 0%, #15803d 100%)",
                    "--primary-glow": "0 2px 10px rgba(21, 128, 61, 0.24), inset 0 1px 0 rgba(255, 255, 255, 0.28)",
                    "--focus-ring": "rgba(21, 128, 61, 0.20)",
                    "--nav-active-border": "rgba(21, 128, 61, 0.26)",
                    "--ambient-glow": "radial-gradient(680px 320px at 18% -60px, rgba(34, 197, 94, 0.12), transparent 70%), radial-gradient(620px 300px at 86% -40px, rgba(234, 179, 8, 0.08), transparent 70%)",
                },
                "css": "",
                "background_image": "",
            },
            "dark": {
                "vars": {
                    "--bg": "#08100c",
                    "--bg-soft": "#0e1a14",
                    "--surface": "#122119",
                    "--surface-2": "rgba(20, 38, 29, 0.76)",
                    "--surface-glass": "rgba(18, 33, 25, 0.78)",
                    "--surface-elevated": "rgba(15, 28, 21, 0.84)",
                    "--primary": "#34d399",
                    "--primary-hover": "#10b981",
                    "--primary-soft": "rgba(52, 211, 153, 0.16)",
                    "--primary-text": "#6ee7b7",
                    "--primary-gradient": "linear-gradient(135deg, #34d399 0%, #059669 100%)",
                    "--primary-glow": "0 2px 14px rgba(52, 211, 153, 0.32), inset 0 1px 0 rgba(255, 255, 255, 0.22)",
                    "--focus-ring": "rgba(52, 211, 153, 0.26)",
                    "--nav-active-border": "rgba(52, 211, 153, 0.34)",
                    "--ambient-glow": "radial-gradient(680px 320px at 20% -70px, rgba(52, 211, 153, 0.16), transparent 70%), radial-gradient(580px 280px at 85% -40px, rgba(251, 191, 36, 0.08), transparent 70%)",
                },
                "css": "",
                "background_image": "",
            },
        },
    },
    {
        "id": "ocean",
        "name": "海盐晴空",
        "description": "浅色晴空蔚蓝，深色深海群青夜航。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#eff6ff",
                    "--bg-soft": "#e0efff",
                    "--surface": "#ffffff",
                    "--surface-2": "rgba(244, 249, 255, 0.88)",
                    "--surface-glass": "rgba(255, 255, 255, 0.80)",
                    "--surface-elevated": "rgba(248, 251, 255, 0.86)",
                    "--primary": "#0284c7",
                    "--primary-hover": "#0369a1",
                    "--primary-soft": "rgba(2, 132, 199, 0.12)",
                    "--primary-text": "#0369a1",
                    "--primary-gradient": "linear-gradient(135deg, #38bdf8 0%, #0284c7 100%)",
                    "--primary-glow": "0 2px 10px rgba(2, 132, 199, 0.24), inset 0 1px 0 rgba(255, 255, 255, 0.28)",
                    "--focus-ring": "rgba(2, 132, 199, 0.20)",
                    "--nav-active-border": "rgba(2, 132, 199, 0.26)",
                    "--ambient-glow": "radial-gradient(680px 320px at 18% -60px, rgba(56, 189, 248, 0.16), transparent 70%), radial-gradient(620px 300px at 86% -40px, rgba(99, 102, 241, 0.08), transparent 70%)",
                },
                "css": "",
                "background_image": "",
            },
            "dark": {
                "vars": {
                    "--bg": "#060d18",
                    "--bg-soft": "#0c172a",
                    "--surface": "#101e36",
                    "--surface-2": "rgba(18, 34, 60, 0.76)",
                    "--surface-glass": "rgba(16, 30, 54, 0.78)",
                    "--surface-elevated": "rgba(12, 24, 44, 0.84)",
                    "--primary": "#38bdf8",
                    "--primary-hover": "#0ea5e9",
                    "--primary-soft": "rgba(56, 189, 248, 0.18)",
                    "--primary-text": "#7dd3fc",
                    "--primary-gradient": "linear-gradient(135deg, #38bdf8 0%, #0284c7 100%)",
                    "--primary-glow": "0 2px 14px rgba(56, 189, 248, 0.34), inset 0 1px 0 rgba(255, 255, 255, 0.22)",
                    "--focus-ring": "rgba(56, 189, 248, 0.26)",
                    "--nav-active-border": "rgba(56, 189, 248, 0.36)",
                    "--ambient-glow": "radial-gradient(680px 320px at 20% -70px, rgba(56, 189, 248, 0.18), transparent 70%), radial-gradient(580px 280px at 85% -40px, rgba(59, 130, 246, 0.12), transparent 70%)",
                },
                "css": "",
                "background_image": "",
            },
        },
    },
    {
        "id": "sunset",
        "name": "日落余晖",
        "description": "浅色暖橙奶油，深色暮光赤陶炭黑。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#fdf6ef",
                    "--bg-soft": "#f7eadc",
                    "--surface": "#ffffff",
                    "--surface-2": "rgba(255, 250, 245, 0.88)",
                    "--surface-glass": "rgba(255, 255, 255, 0.80)",
                    "--surface-elevated": "rgba(255, 251, 247, 0.86)",
                    "--primary": "#ea580c",
                    "--primary-hover": "#c2410c",
                    "--primary-soft": "rgba(234, 88, 12, 0.12)",
                    "--primary-text": "#c2410c",
                    "--primary-gradient": "linear-gradient(135deg, #fb923c 0%, #ea580c 100%)",
                    "--primary-glow": "0 2px 10px rgba(234, 88, 12, 0.24), inset 0 1px 0 rgba(255, 255, 255, 0.28)",
                    "--focus-ring": "rgba(234, 88, 12, 0.20)",
                    "--nav-active-border": "rgba(234, 88, 12, 0.26)",
                    "--ambient-glow": "radial-gradient(680px 320px at 18% -60px, rgba(251, 146, 60, 0.15), transparent 70%), radial-gradient(620px 300px at 86% -40px, rgba(244, 63, 94, 0.08), transparent 70%)",
                },
                "css": "",
                "background_image": "",
            },
            "dark": {
                "vars": {
                    "--bg": "#140c08",
                    "--bg-soft": "#1f130d",
                    "--surface": "#261811",
                    "--surface-2": "rgba(44, 27, 19, 0.76)",
                    "--surface-glass": "rgba(38, 24, 17, 0.78)",
                    "--surface-elevated": "rgba(33, 20, 14, 0.84)",
                    "--primary": "#fb923c",
                    "--primary-hover": "#f97316",
                    "--primary-soft": "rgba(251, 146, 60, 0.18)",
                    "--primary-text": "#fdba74",
                    "--primary-gradient": "linear-gradient(135deg, #fb923c 0%, #ea580c 100%)",
                    "--primary-glow": "0 2px 14px rgba(251, 146, 60, 0.34), inset 0 1px 0 rgba(255, 255, 255, 0.22)",
                    "--focus-ring": "rgba(251, 146, 60, 0.26)",
                    "--nav-active-border": "rgba(251, 146, 60, 0.36)",
                    "--ambient-glow": "radial-gradient(680px 320px at 20% -70px, rgba(251, 146, 60, 0.18), transparent 70%), radial-gradient(580px 280px at 85% -40px, rgba(244, 63, 94, 0.10), transparent 70%)",
                },
                "css": "",
                "background_image": "",
            },
        },
    },
]

_BUILTIN_MAP: dict[str, dict[str, Any]] = {t["id"]: t for t in BUILTIN_THEMES}

_GOLD_SHIMMER_CSS = (
    ".card {\n"
    "  border-color: color-mix(in srgb, var(--primary) 34%, var(--border)) !important;\n"
    "  box-shadow: var(--shadow-sm), inset 0 1px 0 color-mix(in srgb, var(--primary) 30%, transparent) !important;\n"
    "}\n"
    ".focs-header {\n"
    "  border-bottom-color: color-mix(in srgb, var(--primary) 32%, var(--border)) !important;\n"
    "}\n"
    "@keyframes focs-legendary-sheen {\n"
    "  0%, 100% { box-shadow: 0 0 0 1px color-mix(in srgb, var(--primary) 30%, transparent), var(--shadow-sm); }\n"
    "  50% { box-shadow: 0 0 18px color-mix(in srgb, var(--primary) 26%, transparent), var(--shadow-sm); }\n"
    "}\n"
    ".nav-item.active {\n"
    "  animation: focs-legendary-sheen 3.6s ease-in-out infinite;\n"
    "}\n"
    "@media (prefers-reduced-motion: reduce) {\n"
    "  .nav-item.active { animation: none !important; }\n"
    "}"
)

_BA_SHAPE_CSS = (
    _GOLD_SHIMMER_CSS
    + "\n"
    ".btn:not(.btn-icon) {\n"
    "  border-radius: 3px !important;\n"
    "  clip-path: polygon(10px 0, 100% 0, calc(100% - 10px) 100%, 0 100%);\n"
    "  padding-inline: 16px;\n"
    "  letter-spacing: 0.02em;\n"
    "}\n"
    ".nav-item.active, .themes-tab-btn.active {\n"
    "  border-radius: 3px !important;\n"
    "  clip-path: polygon(8px 0, 100% 0, calc(100% - 8px) 100%, 0 100%);\n"
    "}\n"
    ".card {\n"
    "  border-top: 2px solid color-mix(in srgb, var(--primary) 55%, transparent) !important;\n"
    "}"
)

_HSR_SHAPE_CSS = (
    _GOLD_SHIMMER_CSS
    + "\n"
    ".btn:not(.btn-icon) {\n"
    "  border-radius: 2px !important;\n"
    "  clip-path: polygon(8px 0, calc(100% - 8px) 0, 100% 8px, 100% calc(100% - 8px), calc(100% - 8px) 100%, 8px 100%, 0 calc(100% - 8px), 0 8px);\n"
    "  padding-inline: 15px;\n"
    "}\n"
    ".themes-tab-btn.active {\n"
    "  border-radius: 2px !important;\n"
    "  clip-path: polygon(7px 0, calc(100% - 7px) 0, 100% 7px, 100% calc(100% - 7px), calc(100% - 7px) 100%, 7px 100%, 0 calc(100% - 7px), 0 7px);\n"
    "}"
)

_GENSHIN_SHAPE_CSS = (
    _GOLD_SHIMMER_CSS
    + "\n"
    ".btn:not(.btn-icon) {\n"
    "  border-radius: 999px !important;\n"
    "  box-shadow: inset 0 0 0 1.5px color-mix(in srgb, var(--primary) 38%, transparent);\n"
    "  padding-inline: 16px;\n"
    "}\n"
    ".themes-tab-btn.active {\n"
    "  border-radius: 999px !important;\n"
    "}"
)

_RHODES_SHAPE_CSS = (
    ".btn:not(.btn-icon) {\n"
    "  border-radius: 2px !important;\n"
    "  clip-path: polygon(0 0, calc(100% - 7px) 0, 100% 7px, 100% 100%, 7px 100%, 0 calc(100% - 7px));\n"
    "  padding-inline: 14px;\n"
    "}\n"
    ".card {\n"
    "  border-left: 3px solid color-mix(in srgb, var(--primary) 65%, transparent) !important;\n"
    "}"
)

_ZZZ_SHAPE_CSS = (
    ".btn:not(.btn-icon) {\n"
    "  border-radius: 4px !important;\n"
    "  border-width: 2px !important;\n"
    "  font-weight: 700;\n"
    "  clip-path: polygon(6px 0, 100% 0, calc(100% - 6px) 100%, 0 100%);\n"
    "  padding-inline: 15px;\n"
    "}"
)

_TUI_SHAPE_CSS = (
    _GOLD_SHIMMER_CSS
    + "\n"
    "body, button, input, select, textarea {\n"
    "  font-family: \"JetBrains Mono\", \"Cascadia Code\", Consolas, \"Noto Sans Mono CJK SC\", monospace !important;\n"
    "}\n"
    ".card, .theme-card, .btn, .nav-item, .themes-subnav, .themes-tab-btn, .gacha-stat, .input {\n"
    "  border-radius: 0 !important;\n"
    "}\n"
    ".card, .theme-card {\n"
    "  border-style: dashed !important;\n"
    "}\n"
    ".btn:not(.btn-icon) {\n"
    "  border: 1.5px solid color-mix(in srgb, var(--primary) 65%, var(--border)) !important;\n"
    "}\n"
    ".nav-item.active .nav-text::before {\n"
    "  content: \"> \";\n"
    "  font-weight: 700;\n"
    "}"
)

_CYBER_SHAPE_CSS = (
    _GOLD_SHIMMER_CSS
    + "\n"
    ".btn:not(.btn-icon) {\n"
    "  border-radius: 0 !important;\n"
    "  font-weight: 750;\n"
    "  letter-spacing: 0.04em;\n"
    "  clip-path: polygon(0 0, calc(100% - 11px) 0, 100% 11px, 100% 100%, 11px 100%, 0 calc(100% - 11px));\n"
    "  padding-inline: 16px;\n"
    "}\n"
    ".nav-item.active, .themes-tab-btn.active {\n"
    "  border-radius: 0 !important;\n"
    "  clip-path: polygon(0 0, calc(100% - 9px) 0, 100% 9px, 100% 100%, 9px 100%, 0 calc(100% - 9px));\n"
    "}\n"
    ".card {\n"
    "  border-radius: 2px !important;\n"
    "  border-top: 3px solid var(--primary) !important;\n"
    "}"
)

_PIXEL_SHAPE_CSS = (
    ".card, .theme-card, .btn, .nav-item, .themes-tab-btn, .gacha-stat {\n"
    "  border-radius: 0 !important;\n"
    "}\n"
    ".btn:not(.btn-icon) {\n"
    "  border: 2px solid var(--border-strong) !important;\n"
    "  box-shadow: 3px 3px 0 var(--border-strong) !important;\n"
    "}\n"
    ".btn:not(.btn-icon):active {\n"
    "  transform: translate(2px, 2px);\n"
    "  box-shadow: 1px 1px 0 var(--border-strong) !important;\n"
    "}\n"
    ".card, .theme-card {\n"
    "  border: 2px solid var(--border-strong) !important;\n"
    "  box-shadow: 4px 4px 0 var(--border) !important;\n"
    "}"
)

_BG_TUI_LIGHT = _svg_data_uri(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 720">'
    '<defs><pattern id="scan" width="8" height="8" patternUnits="userSpaceOnUse">'
    '<line x1="0" y1="0" x2="8" y2="0" stroke="#15803d" stroke-opacity="0.06" stroke-width="1"/></pattern></defs>'
    '<rect width="1200" height="720" fill="#f3f7f2"/>'
    '<rect width="1200" height="720" fill="url(#scan)"/>'
    '<rect x="28" y="28" width="1144" height="664" fill="none" stroke="#15803d" stroke-opacity="0.16" stroke-width="1.5" stroke-dasharray="8 6"/>'
    '</svg>'
)

_BG_TUI_DARK = _svg_data_uri(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 720">'
    '<defs><pattern id="scan" width="8" height="6" patternUnits="userSpaceOnUse">'
    '<line x1="0" y1="0" x2="8" y2="0" stroke="#22c55e" stroke-opacity="0.09" stroke-width="1"/></pattern></defs>'
    '<rect width="1200" height="720" fill="#050a06"/>'
    '<rect width="1200" height="720" fill="url(#scan)"/>'
    '<rect x="28" y="28" width="1144" height="664" fill="none" stroke="#4ade80" stroke-opacity="0.22" stroke-width="1.5" stroke-dasharray="8 6"/>'
    '</svg>'
)

_BG_CYBER_LIGHT = _svg_data_uri(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 720">'
    '<rect width="1200" height="720" fill="#f8f6e8"/>'
    '<polygon points="840,0 1200,0 1080,720 720,720" fill="#eab308" fill-opacity="0.11"/>'
    '<line x1="0" y1="540" x2="1200" y2="540" stroke="#0891b2" stroke-opacity="0.18" stroke-width="1.5"/>'
    '<line x1="0" y1="600" x2="1200" y2="600" stroke="#e11d48" stroke-opacity="0.14" stroke-width="1"/>'
    '<polygon points="60,640 240,640 260,660 60,660" fill="#e11d48" fill-opacity="0.14"/>'
    '</svg>'
)

_BG_CYBER_DARK = _svg_data_uri(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 720">'
    '<rect width="1200" height="720" fill="#0a090d"/>'
    '<polygon points="840,0 1200,0 1080,720 720,720" fill="#fcee0a" fill-opacity="0.06"/>'
    '<line x1="0" y1="520" x2="1200" y2="520" stroke="#00f0ff" stroke-opacity="0.20" stroke-width="1.5"/>'
    '<line x1="0" y1="590" x2="1200" y2="590" stroke="#ff003c" stroke-opacity="0.18" stroke-width="1"/>'
    '<polygon points="60,640 260,640 280,662 60,662" fill="#fcee0a" fill-opacity="0.18"/>'
    '</svg>'
)

_SP_GLITCH_CSS = (
    _GOLD_SHIMMER_CSS
    + "\n"
    ".page-title, .card-title, .focs-brand-text strong, .nav-text {\n"
    "  text-shadow: -2.5px 0 rgba(0, 240, 255, 0.88), 2.5px 0 rgba(255, 0, 85, 0.88);\n"
    "}\n"
    "@keyframes focs-sp-glitch-jitter {\n"
    "  0%, 76%, 100% { transform: none; filter: none; }\n"
    "  77% { transform: translate(5px, -2px) skewX(3.5deg); filter: hue-rotate(35deg) contrast(1.18); }\n"
    "  79% { transform: translate(-6px, 2px) skewX(-4deg); filter: invert(0.08) hue-rotate(-40deg); }\n"
    "  81% { transform: translate(3px, 1px) skewX(1.5deg); filter: none; }\n"
    "  89% { transform: none; }\n"
    "  90% { transform: translate(-4px, -1px) skewX(-2.5deg); filter: saturate(1.8); }\n"
    "  92% { transform: none; filter: none; }\n"
    "}\n"
    "@keyframes focs-sp-header-glitch {\n"
    "  0%, 88%, 100% { transform: none; }\n"
    "  89% { transform: translateX(4px) skewX(2deg); }\n"
    "  91% { transform: translateX(-5px) skewX(-2deg); }\n"
    "  93% { transform: none; }\n"
    "}\n"
    ".card, .theme-card {\n"
    "  animation: focs-sp-glitch-jitter 2.6s steps(1, end) infinite;\n"
    "  box-shadow: -3px 0 0 rgba(0, 240, 255, 0.42), 3px 0 0 rgba(255, 0, 85, 0.42), var(--shadow-sm) !important;\n"
    "}\n"
    ".card:nth-of-type(even), .theme-card:nth-of-type(even) {\n"
    "  animation-delay: -1.1s;\n"
    "}\n"
    ".focs-header, .focs-nav {\n"
    "  animation: focs-sp-header-glitch 3.8s steps(1, end) infinite;\n"
    "}\n"
    "@media (prefers-reduced-motion: reduce) {\n"
    "  .card, .theme-card, .focs-header, .focs-nav { animation: none !important; }\n"
    "}"
)

_SP_SKETCH_CSS = (
    "body, button, input, select, textarea {\n"
    "  font-family: \"KaiTi\", \"STKaiti\", \"Comic Sans MS\", \"FangSong\", cursive !important;\n"
    "}\n"
    "@keyframes focs-sp-boil {\n"
    "  0% { transform: rotate(var(--sk-rot, -3deg)) translate(0px, 0px) skewX(var(--sk-skew, -1deg)); }\n"
    "  25% { transform: rotate(calc(var(--sk-rot, -3deg) + 1.1deg)) translate(1.6px, -1.2px) skewX(calc(var(--sk-skew, -1deg) + 1deg)); }\n"
    "  50% { transform: rotate(calc(var(--sk-rot, -3deg) - 1.0deg)) translate(-1.4px, 1.4px) skewX(calc(var(--sk-skew, -1deg) - 0.8deg)); }\n"
    "  75% { transform: rotate(calc(var(--sk-rot, -3deg) + 0.8deg)) translate(1px, 1px) skewX(var(--sk-skew, -1deg)); }\n"
    "  100% { transform: rotate(var(--sk-rot, -3deg)) translate(0px, 0px) skewX(var(--sk-skew, -1deg)); }\n"
    "}\n"
    ".focs-header, .focs-nav {\n"
    "  background: transparent !important;\n"
    "  backdrop-filter: none !important;\n"
    "  border-style: dashed !important;\n"
    "  border-width: 2px !important;\n"
    "}\n"
    ".card, .theme-card, .gacha-stat, .themes-subnav {\n"
    "  --sk-rot: -2.8deg;\n"
    "  --sk-skew: -1.4deg;\n"
    "  background: var(--surface) !important;\n"
    "  border: 2.5px solid var(--text) !important;\n"
    "  outline: 1.5px dashed color-mix(in srgb, var(--primary) 65%, var(--text)) !important;\n"
    "  outline-offset: 3px;\n"
    "  border-radius: 26px 5px 30px 7px / 7px 30px 5px 26px !important;\n"
    "  box-shadow: 7px 7px 0 color-mix(in srgb, var(--text) 18%, transparent) !important;\n"
    "  animation: focs-sp-boil 0.48s steps(1, end) infinite;\n"
    "}\n"
    ".card:nth-of-type(even), .theme-card:nth-of-type(even), .gacha-stat:nth-of-type(even) {\n"
    "  --sk-rot: 3.1deg;\n"
    "  --sk-skew: 1.6deg;\n"
    "  animation-delay: -0.18s;\n"
    "}\n"
    ".theme-card:nth-of-type(3n) {\n"
    "  --sk-rot: -3.9deg;\n"
    "  --sk-skew: -2deg;\n"
    "}\n"
    ".btn:not(.btn-icon):not(.sp-rescue-btn) {\n"
    "  --sk-rot: -3.5deg;\n"
    "  --sk-skew: -2deg;\n"
    "  background: transparent !important;\n"
    "  color: var(--text) !important;\n"
    "  border: 2.2px solid var(--text) !important;\n"
    "  outline: 1.5px dashed var(--primary) !important;\n"
    "  outline-offset: 2px;\n"
    "  border-radius: 18px 3px 20px 4px / 4px 20px 3px 18px !important;\n"
    "  box-shadow: 4px 4px 0 var(--primary) !important;\n"
    "  animation: focs-sp-boil 0.42s steps(1, end) infinite;\n"
    "}\n"
    ".btn:not(.btn-icon):not(.sp-rescue-btn):nth-of-type(even) {\n"
    "  --sk-rot: 3.8deg;\n"
    "  --sk-skew: 2.2deg;\n"
    "}\n"
    ".page-title, .card-title {\n"
    "  text-decoration: underline wavy color-mix(in srgb, var(--primary) 75%, transparent);\n"
    "  text-underline-offset: 4px;\n"
    "}\n"
    ".nav-item {\n"
    "  transform: rotate(-2.4deg);\n"
    "  border: 1.5px dashed transparent;\n"
    "}\n"
    ".nav-item:nth-of-type(even) {\n"
    "  transform: rotate(2.6deg);\n"
    "}\n"
    ".nav-item.active {\n"
    "  border: 2px solid var(--text) !important;\n"
    "  border-radius: 16px 4px 18px 5px / 5px 18px 4px 16px !important;\n"
    "}\n"
    "@media (prefers-reduced-motion: reduce) {\n"
    "  .card, .theme-card, .gacha-stat, .themes-subnav, .btn { animation: none !important; }\n"
    "}"
)

_SP_RUNAWAY_CSS = (
    _GOLD_SHIMMER_CSS
    + "\n"
    "html[data-theme-pack=\"sp-runaway-ui\"]:not([data-sp-paused=\"true\"]) .focs-main {\n"
    "  overflow: visible;\n"
    "}\n"
    "html[data-theme-pack=\"sp-runaway-ui\"] .focs-main .card,\n"
    "html[data-theme-pack=\"sp-runaway-ui\"] .focs-main .theme-card,\n"
    "html[data-theme-pack=\"sp-runaway-ui\"] .focs-main .gacha-stat,\n"
    "html[data-theme-pack=\"sp-runaway-ui\"] .focs-main .btn:not(.sp-rescue-btn) {\n"
    "  will-change: transform;\n"
    "}"
)

_SP_BSOD_CSS = (
    "body, button, input, select, textarea {\n"
    "  font-family: \"Segoe UI\", \"Microsoft YaHei\", Consolas, sans-serif !important;\n"
    "}\n"
    ".focs-header, .focs-nav, .focs-footer {\n"
    "  background: transparent !important;\n"
    "  backdrop-filter: none !important;\n"
    "  border-color: rgba(255, 255, 255, 0.22) !important;\n"
    "}\n"
    ".card, .theme-card, .gacha-stat, .themes-subnav {\n"
    "  background: rgba(0, 66, 122, 0.38) !important;\n"
    "  border: 1px solid rgba(255, 255, 255, 0.28) !important;\n"
    "  border-radius: 0 !important;\n"
    "  box-shadow: none !important;\n"
    "}\n"
    ".btn:not(.btn-icon) {\n"
    "  border-radius: 0 !important;\n"
    "  background: transparent !important;\n"
    "  color: #ffffff !important;\n"
    "  border: 1.5px solid rgba(255, 255, 255, 0.72) !important;\n"
    "  box-shadow: none !important;\n"
    "}\n"
    ".btn:not(.btn-icon):hover {\n"
    "  background: rgba(255, 255, 255, 0.16) !important;\n"
    "}"
)

_BG_GLITCH_LIGHT = _svg_data_uri(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 720">'
    '<rect width="1200" height="720" fill="#f6f7fb"/>'
    '<rect x="0" y="130" width="1200" height="12" fill="#06b6d4" fill-opacity="0.10"/>'
    '<rect x="180" y="136" width="540" height="8" fill="#f43f5e" fill-opacity="0.12"/>'
    '<rect x="0" y="470" width="1200" height="9" fill="#a855f7" fill-opacity="0.10"/>'
    '<rect x="640" y="476" width="460" height="7" fill="#06b6d4" fill-opacity="0.14"/>'
    '<text x="860" y="190" font-family="monospace" font-size="24" fill="#f43f5e" fill-opacity="0.18">ERR_GPU_GLITCH_0x5P</text>'
    '</svg>'
)

_BG_GLITCH_DARK = _svg_data_uri(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 720">'
    '<rect width="1200" height="720" fill="#09070f"/>'
    '<rect x="0" y="130" width="1200" height="12" fill="#00f0ff" fill-opacity="0.10"/>'
    '<rect x="180" y="136" width="540" height="8" fill="#ff0055" fill-opacity="0.14"/>'
    '<rect x="0" y="470" width="1200" height="9" fill="#c084fc" fill-opacity="0.11"/>'
    '<rect x="640" y="476" width="460" height="7" fill="#00f0ff" fill-opacity="0.14"/>'
    '<text x="840" y="190" font-family="monospace" font-size="24" fill="#ff0055" fill-opacity="0.24">ERR_GPU_GLITCH_0x5P</text>'
    '</svg>'
)

_BG_SKETCH_LIGHT = _svg_data_uri(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 720">'
    '<defs><pattern id="grid" width="32" height="32" patternUnits="userSpaceOnUse">'
    '<path d="M 32 0 L 0 0 0 32" fill="none" stroke="#60a5fa" stroke-opacity="0.18" stroke-width="1"/></pattern></defs>'
    '<rect width="1200" height="720" fill="#fffdf5"/>'
    '<rect width="1200" height="720" fill="url(#grid)"/>'
    '<line x1="92" y1="0" x2="92" y2="720" stroke="#f87171" stroke-opacity="0.30" stroke-width="2"/>'
    '</svg>'
)

_BG_SKETCH_DARK = _svg_data_uri(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 720">'
    '<defs><pattern id="grid" width="32" height="32" patternUnits="userSpaceOnUse">'
    '<path d="M 32 0 L 0 0 0 32" fill="none" stroke="#94a3b8" stroke-opacity="0.14" stroke-width="1"/></pattern></defs>'
    '<rect width="1200" height="720" fill="#131c18"/>'
    '<rect width="1200" height="720" fill="url(#grid)"/>'
    '<line x1="92" y1="0" x2="92" y2="720" stroke="#fbbf24" stroke-opacity="0.22" stroke-width="2"/>'
    '</svg>'
)

_BG_RUNAWAY_LIGHT = _svg_data_uri(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 720">'
    '<rect width="1200" height="720" fill="#fff9f2"/>'
    '<path d="M120 560 Q 340 200 620 420 T 1080 180" fill="none" stroke="#f97316" stroke-opacity="0.20" stroke-width="3" stroke-dasharray="10 10"/>'
    '<circle cx="1080" cy="180" r="14" fill="#f97316" fill-opacity="0.24"/>'
    '<circle cx="620" cy="420" r="9" fill="#ec4899" fill-opacity="0.22"/>'
    '</svg>'
)

_BG_RUNAWAY_DARK = _svg_data_uri(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 720">'
    '<rect width="1200" height="720" fill="#120a14"/>'
    '<path d="M120 560 Q 340 200 620 420 T 1080 180" fill="none" stroke="#fb923c" stroke-opacity="0.24" stroke-width="3" stroke-dasharray="10 10"/>'
    '<circle cx="1080" cy="180" r="14" fill="#fb923c" fill-opacity="0.30"/>'
    '<circle cx="620" cy="420" r="9" fill="#f472b6" fill-opacity="0.28"/>'
    '</svg>'
)

_BG_BSOD_LIGHT = _svg_data_uri(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 720">'
    '<rect width="1200" height="720" fill="#e6f2ff"/>'
    '<text x="860" y="290" font-family="Segoe UI, sans-serif" font-size="180" font-weight="300" fill="#0078d7" fill-opacity="0.14">:(</text>'
    '<text x="790" y="360" font-family="monospace" font-size="18" fill="#0078d7" fill-opacity="0.22">STOP_CODE: WATER_LESSON_OVERFLOW</text>'
    '</svg>'
)

_BG_BSOD_DARK = _svg_data_uri(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 720">'
    '<rect width="1200" height="720" fill="#005a9e"/>'
    '<text x="860" y="290" font-family="Segoe UI, sans-serif" font-size="180" font-weight="300" fill="#ffffff" fill-opacity="0.16">:(</text>'
    '<text x="790" y="360" font-family="monospace" font-size="18" fill="#ffffff" fill-opacity="0.24">STOP_CODE: WATER_LESSON_OVERFLOW</text>'
    '</svg>'
)

_BG_BA_LIGHT = _svg_data_uri(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 720">'
    '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
    '<stop offset="0%" stop-color="#e0f2fe"/><stop offset="100%" stop-color="#f8fbff"/></linearGradient></defs>'
    '<rect width="1200" height="720" fill="url(#g)"/>'
    '<polygon points="820,0 1200,0 1040,720 660,720" fill="#128afa" fill-opacity="0.06"/>'
    '<polygon points="980,0 1200,0 1120,720 900,720" fill="#38bdf8" fill-opacity="0.08"/>'
    '<circle cx="960" cy="180" r="128" fill="none" stroke="#128afa" stroke-opacity="0.18" stroke-width="3"/>'
    '<circle cx="960" cy="180" r="102" fill="none" stroke="#38bdf8" stroke-opacity="0.22" stroke-width="1.5" stroke-dasharray="12 8"/>'
    '<line x1="80" y1="620" x2="420" y2="620" stroke="#128afa" stroke-opacity="0.16" stroke-width="2"/>'
    '<polygon points="90,590 220,590 205,610 75,610" fill="#128afa" fill-opacity="0.10"/>'
    '</svg>'
)

_BG_BA_DARK = _svg_data_uri(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 720">'
    '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
    '<stop offset="0%" stop-color="#060b16"/><stop offset="100%" stop-color="#0d172c"/></linearGradient></defs>'
    '<rect width="1200" height="720" fill="url(#g)"/>'
    '<polygon points="810,0 1200,0 1040,720 650,720" fill="#38bdf8" fill-opacity="0.06"/>'
    '<polygon points="980,0 1200,0 1120,720 900,720" fill="#a855f7" fill-opacity="0.07"/>'
    '<circle cx="960" cy="180" r="132" fill="none" stroke="#60a5fa" stroke-opacity="0.26" stroke-width="2.5"/>'
    '<circle cx="960" cy="180" r="104" fill="none" stroke="#c084fc" stroke-opacity="0.24" stroke-width="1.5" stroke-dasharray="10 8"/>'
    '<polygon points="90,590 230,590 214,610 74,610" fill="#38bdf8" fill-opacity="0.14"/>'
    '</svg>'
)

_BG_HSR_LIGHT = _svg_data_uri(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 720">'
    '<rect width="1200" height="720" fill="#f3f5fa"/>'
    '<ellipse cx="620" cy="390" rx="540" ry="210" transform="rotate(-14 620 390)" fill="none" stroke="#b47d17" stroke-opacity="0.18" stroke-width="2"/>'
    '<ellipse cx="620" cy="390" rx="430" ry="155" transform="rotate(-14 620 390)" fill="none" stroke="#3b82f6" stroke-opacity="0.15" stroke-width="1.5" stroke-dasharray="8 8"/>'
    '<circle cx="980" cy="230" r="7" fill="#eab308" fill-opacity="0.45"/>'
    '<circle cx="240" cy="510" r="5" fill="#6366f1" fill-opacity="0.40"/>'
    '</svg>'
)

_BG_HSR_DARK = _svg_data_uri(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 720">'
    '<rect width="1200" height="720" fill="#08090f"/>'
    '<ellipse cx="620" cy="390" rx="540" ry="210" transform="rotate(-14 620 390)" fill="none" stroke="#e5b85c" stroke-opacity="0.24" stroke-width="2"/>'
    '<ellipse cx="620" cy="390" rx="430" ry="155" transform="rotate(-14 620 390)" fill="none" stroke="#60a5fa" stroke-opacity="0.22" stroke-width="1.5" stroke-dasharray="8 8"/>'
    '<circle cx="980" cy="230" r="8" fill="#facc15" fill-opacity="0.58"/>'
    '<circle cx="240" cy="510" r="6" fill="#818cf8" fill-opacity="0.52"/>'
    '<circle cx="780" cy="140" r="3" fill="#ffffff" fill-opacity="0.55"/>'
    '<circle cx="320" cy="180" r="2.5" fill="#ffffff" fill-opacity="0.45"/>'
    '</svg>'
)

_BG_GENSHIN_LIGHT = _svg_data_uri(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 720">'
    '<rect width="1200" height="720" fill="#f9f6ee"/>'
    '<circle cx="950" cy="200" r="165" fill="none" stroke="#c78d24" stroke-opacity="0.16" stroke-width="1.8"/>'
    '<circle cx="950" cy="200" r="130" fill="none" stroke="#2dd4bf" stroke-opacity="0.18" stroke-width="1.2" stroke-dasharray="6 6"/>'
    '<path d="M950 75 L968 182 L1075 200 L968 218 L950 325 L932 218 L825 200 L932 182 Z" fill="#c78d24" fill-opacity="0.09"/>'
    '</svg>'
)

_BG_GENSHIN_DARK = _svg_data_uri(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 720">'
    '<rect width="1200" height="720" fill="#0b0e1a"/>'
    '<circle cx="950" cy="200" r="168" fill="none" stroke="#f3c669" stroke-opacity="0.22" stroke-width="1.8"/>'
    '<circle cx="950" cy="200" r="132" fill="none" stroke="#5eead4" stroke-opacity="0.20" stroke-width="1.2" stroke-dasharray="6 6"/>'
    '<path d="M950 75 L968 182 L1075 200 L968 218 L950 325 L932 218 L825 200 L932 182 Z" fill="#f3c669" fill-opacity="0.14"/>'
    '</svg>'
)

_BG_GOLD_LIGHT = _svg_data_uri(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 720">'
    '<rect width="1200" height="720" fill="#fdfaf1"/>'
    '<path d="M960 60 L982 188 L1110 210 L982 232 L960 360 L938 232 L810 210 L938 188 Z" fill="#eab308" fill-opacity="0.11"/>'
    '<circle cx="960" cy="210" r="150" fill="none" stroke="#ca8a04" stroke-opacity="0.14" stroke-width="1.5"/>'
    '</svg>'
)

_BG_GOLD_DARK = _svg_data_uri(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 720">'
    '<rect width="1200" height="720" fill="#0b0905"/>'
    '<path d="M960 60 L982 188 L1110 210 L982 232 L960 360 L938 232 L810 210 L938 188 Z" fill="#fbbf24" fill-opacity="0.15"/>'
    '<circle cx="960" cy="210" r="154" fill="none" stroke="#fbbf24" stroke-opacity="0.22" stroke-width="1.5"/>'
    '</svg>'
)

_BG_PRISM_LIGHT = _svg_data_uri(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 720">'
    '<rect width="1200" height="720" fill="#f6f5ff"/>'
    '<polygon points="940,80 1090,320 790,320" fill="none" stroke="#6366f1" stroke-opacity="0.16" stroke-width="2"/>'
    '<polygon points="940,120 1055,305 825,305" fill="#f472b6" fill-opacity="0.06"/>'
    '<line x1="720" y1="260" x2="1160" y2="160" stroke="#38bdf8" stroke-opacity="0.18" stroke-width="2"/>'
    '</svg>'
)

_BG_PRISM_DARK = _svg_data_uri(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 720">'
    '<rect width="1200" height="720" fill="#070713"/>'
    '<polygon points="940,80 1090,320 790,320" fill="none" stroke="#a5b4fc" stroke-opacity="0.24" stroke-width="2"/>'
    '<polygon points="940,120 1055,305 825,305" fill="#f472b6" fill-opacity="0.10"/>'
    '<line x1="720" y1="260" x2="1160" y2="160" stroke="#38bdf8" stroke-opacity="0.24" stroke-width="2"/>'
    '</svg>'
)

GACHA_THEMES: list[dict[str, Any]] = [
    # ---- 蓝色品质（rare）：精选双模式配色 ----
    {
        "id": "mint-soda",
        "name": "薄荷汽水",
        "description": "气泡薄荷绿与深夜青柠双模式，清爽提神。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "rare",
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#ecfdf7",
                    "--bg-soft": "#d7f8ec",
                    "--surface": "#ffffff",
                    "--surface-2": "rgba(240, 253, 248, 0.88)",
                    "--surface-glass": "rgba(255, 255, 255, 0.82)",
                    "--surface-elevated": "rgba(244, 254, 250, 0.88)",
                    "--primary": "#059669",
                    "--primary-hover": "#047857",
                    "--primary-soft": "rgba(5, 150, 105, 0.13)",
                    "--primary-text": "#047857",
                    "--primary-gradient": "linear-gradient(135deg, #34d399 0%, #059669 100%)",
                    "--focus-ring": "rgba(5, 150, 105, 0.22)",
                    "--nav-active-border": "rgba(5, 150, 105, 0.28)",
                },
                "css": "",
                "background_image": "",
            },
            "dark": {
                "vars": {
                    "--bg": "#06120f",
                    "--bg-soft": "#0c201b",
                    "--surface": "#102922",
                    "--surface-2": "rgba(18, 46, 38, 0.78)",
                    "--surface-glass": "rgba(16, 41, 34, 0.78)",
                    "--surface-elevated": "rgba(12, 33, 28, 0.85)",
                    "--primary": "#2dd4bf",
                    "--primary-hover": "#14b8a6",
                    "--primary-soft": "rgba(45, 212, 191, 0.18)",
                    "--primary-text": "#5eead4",
                    "--primary-gradient": "linear-gradient(135deg, #2dd4bf 0%, #0d9488 100%)",
                    "--focus-ring": "rgba(45, 212, 191, 0.28)",
                    "--nav-active-border": "rgba(45, 212, 191, 0.36)",
                },
                "css": "",
                "background_image": "",
            },
        },
    },
    {
        "id": "lavender-mist",
        "name": "薰衣草雾",
        "description": "浅色柔雾淡紫，深色静谧暮紫。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "rare",
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#f5f3ff",
                    "--bg-soft": "#ede9fe",
                    "--surface": "#ffffff",
                    "--surface-2": "rgba(248, 246, 255, 0.88)",
                    "--surface-glass": "rgba(255, 255, 255, 0.82)",
                    "--surface-elevated": "rgba(250, 249, 255, 0.88)",
                    "--primary": "#7c3aed",
                    "--primary-hover": "#6d28d9",
                    "--primary-soft": "rgba(124, 58, 237, 0.12)",
                    "--primary-text": "#6d28d9",
                    "--primary-gradient": "linear-gradient(135deg, #a78bfa 0%, #7c3aed 100%)",
                    "--focus-ring": "rgba(124, 58, 237, 0.20)",
                    "--nav-active-border": "rgba(124, 58, 237, 0.28)",
                },
                "css": "",
                "background_image": "",
            },
            "dark": {
                "vars": {
                    "--bg": "#0e0a1a",
                    "--bg-soft": "#17112b",
                    "--surface": "#1e1638",
                    "--surface-2": "rgba(34, 25, 62, 0.78)",
                    "--surface-glass": "rgba(30, 22, 56, 0.78)",
                    "--surface-elevated": "rgba(24, 18, 45, 0.85)",
                    "--primary": "#c084fc",
                    "--primary-hover": "#a855f7",
                    "--primary-soft": "rgba(192, 132, 252, 0.18)",
                    "--primary-text": "#e9d5ff",
                    "--primary-gradient": "linear-gradient(135deg, #c084fc 0%, #7c3aed 100%)",
                    "--focus-ring": "rgba(192, 132, 252, 0.28)",
                    "--nav-active-border": "rgba(192, 132, 252, 0.36)",
                },
                "css": "",
                "background_image": "",
            },
        },
    },
    {
        "id": "amber-latte",
        "name": "焦糖拿铁",
        "description": "浅色燕麦奶咖，深色深焙摩卡，久看不刺眼。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "rare",
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#faf6f0",
                    "--bg-soft": "#f1e8dc",
                    "--surface": "#fffdf9",
                    "--surface-2": "rgba(252, 248, 241, 0.90)",
                    "--surface-glass": "rgba(255, 253, 249, 0.84)",
                    "--surface-elevated": "rgba(253, 250, 244, 0.88)",
                    "--primary": "#b45309",
                    "--primary-hover": "#92400e",
                    "--primary-soft": "rgba(180, 83, 9, 0.12)",
                    "--primary-text": "#92400e",
                    "--primary-gradient": "linear-gradient(135deg, #f59e0b 0%, #b45309 100%)",
                    "--focus-ring": "rgba(180, 83, 9, 0.20)",
                    "--nav-active-border": "rgba(180, 83, 9, 0.28)",
                },
                "css": "",
                "background_image": "",
            },
            "dark": {
                "vars": {
                    "--bg": "#120e0a",
                    "--bg-soft": "#1d1610",
                    "--surface": "#261d15",
                    "--surface-2": "rgba(44, 34, 24, 0.78)",
                    "--surface-glass": "rgba(38, 29, 21, 0.80)",
                    "--surface-elevated": "rgba(31, 24, 17, 0.86)",
                    "--primary": "#f59e0b",
                    "--primary-hover": "#d97706",
                    "--primary-soft": "rgba(245, 158, 11, 0.18)",
                    "--primary-text": "#fcd34d",
                    "--primary-gradient": "linear-gradient(135deg, #fbbf24 0%, #b45309 100%)",
                    "--focus-ring": "rgba(245, 158, 11, 0.28)",
                    "--nav-active-border": "rgba(245, 158, 11, 0.36)",
                },
                "css": "",
                "background_image": "",
            },
        },
    },
    {
        "id": "slate-ink",
        "name": "青墨书卷",
        "description": "浅色宣纸淡墨，深色深夜青砚，沉稳专注。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "rare",
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#f1f5f9",
                    "--bg-soft": "#e2e8f0",
                    "--surface": "#ffffff",
                    "--surface-2": "rgba(248, 250, 252, 0.90)",
                    "--surface-glass": "rgba(255, 255, 255, 0.84)",
                    "--surface-elevated": "rgba(248, 250, 252, 0.88)",
                    "--primary": "#334155",
                    "--primary-hover": "#1e293b",
                    "--primary-soft": "rgba(51, 65, 85, 0.12)",
                    "--primary-text": "#1e293b",
                    "--primary-gradient": "linear-gradient(135deg, #475569 0%, #1e293b 100%)",
                    "--focus-ring": "rgba(51, 65, 85, 0.20)",
                    "--nav-active-border": "rgba(51, 65, 85, 0.28)",
                },
                "css": "",
                "background_image": "",
            },
            "dark": {
                "vars": {
                    "--bg": "#0b0f14",
                    "--bg-soft": "#131a22",
                    "--surface": "#1a232e",
                    "--surface-2": "rgba(30, 41, 54, 0.78)",
                    "--surface-glass": "rgba(26, 35, 46, 0.80)",
                    "--surface-elevated": "rgba(21, 29, 38, 0.86)",
                    "--primary": "#94a3b8",
                    "--primary-hover": "#cbd5e1",
                    "--primary-soft": "rgba(148, 163, 184, 0.18)",
                    "--primary-text": "#e2e8f0",
                    "--primary-gradient": "linear-gradient(135deg, #94a3b8 0%, #475569 100%)",
                    "--focus-ring": "rgba(148, 163, 184, 0.28)",
                    "--nav-active-border": "rgba(148, 163, 184, 0.36)",
                },
                "css": "",
                "background_image": "",
            },
        },
    },
    # ---- 紫色品质（epic）：多色氛围渐变 ----
    {
        "id": "cyber-neon",
        "name": "赛博霓虹",
        "description": "电光青与品红双色渐变，浅色未来感，深色夜城霓虹。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "epic",
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#f3f4ff",
                    "--bg-soft": "#e7e8ff",
                    "--surface": "#ffffff",
                    "--surface-2": "rgba(248, 247, 255, 0.88)",
                    "--surface-glass": "rgba(255, 255, 255, 0.78)",
                    "--surface-elevated": "rgba(250, 248, 255, 0.86)",
                    "--primary": "#c026d3",
                    "--primary-hover": "#a21caf",
                    "--primary-soft": "rgba(192, 38, 211, 0.14)",
                    "--primary-text": "#a21caf",
                    "--primary-gradient": "linear-gradient(135deg, #06b6d4 0%, #c026d3 100%)",
                    "--primary-glow": "0 3px 14px rgba(192, 38, 211, 0.28)",
                    "--focus-ring": "rgba(192, 38, 211, 0.24)",
                    "--nav-active-border": "rgba(192, 38, 211, 0.34)",
                    "--ambient-glow": "radial-gradient(640px 300px at 15% -40px, rgba(6, 182, 212, 0.18), transparent 70%), radial-gradient(640px 300px at 88% -40px, rgba(192, 38, 211, 0.18), transparent 70%)",
                },
                "css": "",
                "background_image": "",
            },
            "dark": {
                "vars": {
                    "--bg": "#090614",
                    "--bg-soft": "#120c26",
                    "--surface": "#181033",
                    "--surface-2": "rgba(28, 19, 58, 0.78)",
                    "--surface-glass": "rgba(24, 16, 51, 0.76)",
                    "--surface-elevated": "rgba(20, 13, 43, 0.84)",
                    "--primary": "#e879f9",
                    "--primary-hover": "#d946ef",
                    "--primary-soft": "rgba(232, 121, 249, 0.18)",
                    "--primary-text": "#f5d0fe",
                    "--primary-gradient": "linear-gradient(135deg, #22d3ee 0%, #e879f9 100%)",
                    "--primary-glow": "0 3px 18px rgba(232, 121, 249, 0.40)",
                    "--focus-ring": "rgba(232, 121, 249, 0.30)",
                    "--nav-active-border": "rgba(34, 211, 238, 0.42)",
                    "--ambient-glow": "radial-gradient(680px 340px at 15% -50px, rgba(34, 211, 238, 0.22), transparent 70%), radial-gradient(680px 340px at 88% -50px, rgba(232, 121, 249, 0.24), transparent 70%)",
                },
                "css": "",
                "background_image": "",
            },
        },
    },
    {
        "id": "aurora-borealis",
        "name": "北极极光",
        "description": "冰川极光青紫渐变，浅色通透，深色极夜光幕。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "epic",
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#eef8f9",
                    "--bg-soft": "#dff1f5",
                    "--surface": "#ffffff",
                    "--surface-2": "rgba(242, 251, 253, 0.88)",
                    "--surface-glass": "rgba(255, 255, 255, 0.80)",
                    "--surface-elevated": "rgba(246, 252, 254, 0.86)",
                    "--primary": "#0891b2",
                    "--primary-hover": "#0e7490",
                    "--primary-soft": "rgba(8, 145, 178, 0.14)",
                    "--primary-text": "#0e7490",
                    "--primary-gradient": "linear-gradient(135deg, #10b981 0%, #0891b2 55%, #6366f1 100%)",
                    "--primary-glow": "0 3px 14px rgba(8, 145, 178, 0.28)",
                    "--focus-ring": "rgba(8, 145, 178, 0.22)",
                    "--nav-active-border": "rgba(8, 145, 178, 0.34)",
                    "--ambient-glow": "radial-gradient(680px 320px at 20% -50px, rgba(16, 185, 129, 0.16), transparent 70%), radial-gradient(640px 320px at 84% -50px, rgba(99, 102, 241, 0.16), transparent 70%)",
                },
                "css": "",
                "background_image": "",
            },
            "dark": {
                "vars": {
                    "--bg": "#050d14",
                    "--bg-soft": "#0a1926",
                    "--surface": "#0f2233",
                    "--surface-2": "rgba(18, 41, 61, 0.78)",
                    "--surface-glass": "rgba(15, 34, 51, 0.78)",
                    "--surface-elevated": "rgba(11, 27, 41, 0.84)",
                    "--primary": "#2dd4bf",
                    "--primary-hover": "#14b8a6",
                    "--primary-soft": "rgba(45, 212, 191, 0.18)",
                    "--primary-text": "#99f6e4",
                    "--primary-gradient": "linear-gradient(135deg, #34d399 0%, #22d3ee 55%, #818cf8 100%)",
                    "--primary-glow": "0 3px 18px rgba(34, 211, 238, 0.36)",
                    "--focus-ring": "rgba(45, 212, 191, 0.28)",
                    "--nav-active-border": "rgba(45, 212, 191, 0.40)",
                    "--ambient-glow": "radial-gradient(700px 340px at 18% -60px, rgba(52, 211, 153, 0.22), transparent 70%), radial-gradient(660px 320px at 84% -50px, rgba(129, 140, 248, 0.22), transparent 70%)",
                },
                "css": "",
                "background_image": "",
            },
        },
    },
    {
        "id": "velvet-berry",
        "name": "丝绒浆果",
        "description": "玫瑰紫红丝绒渐变，浅色优雅，深色醇厚暮光。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "epic",
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#fdf2f8",
                    "--bg-soft": "#fce7f3",
                    "--surface": "#ffffff",
                    "--surface-2": "rgba(255, 245, 250, 0.88)",
                    "--surface-glass": "rgba(255, 255, 255, 0.80)",
                    "--surface-elevated": "rgba(255, 247, 251, 0.86)",
                    "--primary": "#9333ea",
                    "--primary-hover": "#7e22ce",
                    "--primary-soft": "rgba(147, 51, 234, 0.13)",
                    "--primary-text": "#7e22ce",
                    "--primary-gradient": "linear-gradient(135deg, #ec4899 0%, #9333ea 100%)",
                    "--primary-glow": "0 3px 14px rgba(147, 51, 234, 0.26)",
                    "--focus-ring": "rgba(147, 51, 234, 0.22)",
                    "--nav-active-border": "rgba(147, 51, 234, 0.34)",
                    "--ambient-glow": "radial-gradient(660px 320px at 18% -50px, rgba(236, 72, 153, 0.16), transparent 70%), radial-gradient(640px 300px at 86% -40px, rgba(147, 51, 234, 0.14), transparent 70%)",
                },
                "css": "",
                "background_image": "",
            },
            "dark": {
                "vars": {
                    "--bg": "#140812",
                    "--bg-soft": "#210e1e",
                    "--surface": "#2a1326",
                    "--surface-2": "rgba(48, 22, 43, 0.78)",
                    "--surface-glass": "rgba(42, 19, 38, 0.78)",
                    "--surface-elevated": "rgba(35, 16, 32, 0.85)",
                    "--primary": "#f472b6",
                    "--primary-hover": "#ec4899",
                    "--primary-soft": "rgba(244, 114, 182, 0.18)",
                    "--primary-text": "#fbcfe8",
                    "--primary-gradient": "linear-gradient(135deg, #f472b6 0%, #a855f7 100%)",
                    "--primary-glow": "0 3px 18px rgba(244, 114, 182, 0.36)",
                    "--focus-ring": "rgba(244, 114, 182, 0.28)",
                    "--nav-active-border": "rgba(244, 114, 182, 0.40)",
                    "--ambient-glow": "radial-gradient(680px 340px at 20% -60px, rgba(244, 114, 182, 0.22), transparent 70%), radial-gradient(640px 320px at 84% -50px, rgba(168, 85, 247, 0.20), transparent 70%)",
                },
                "css": "",
                "background_image": "",
            },
        },
    },
    # ---- 金色品质（legendary）：传说级微光特效 + 专属金框 ----
    {
        "id": "celestial-gold",
        "name": "星穹曜金",
        "description": "传说级鎏金主题：浅色白玉流金，深色黑曜星辰，带微光金框动效。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "legendary",
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#fdfaf1",
                    "--bg-soft": "#f7eed6",
                    "--surface": "#fffef9",
                    "--surface-2": "rgba(255, 252, 240, 0.90)",
                    "--surface-glass": "rgba(255, 253, 245, 0.84)",
                    "--surface-elevated": "rgba(255, 252, 242, 0.90)",
                    "--primary": "#ca8a04",
                    "--primary-hover": "#a16207",
                    "--primary-soft": "rgba(202, 138, 4, 0.15)",
                    "--primary-text": "#92400e",
                    "--primary-gradient": "linear-gradient(135deg, #facc15 0%, #d97706 55%, #b45309 100%)",
                    "--primary-glow": "0 4px 18px rgba(202, 138, 4, 0.34), inset 0 1px 0 rgba(255, 255, 255, 0.45)",
                    "--focus-ring": "rgba(202, 138, 4, 0.28)",
                    "--nav-active-border": "rgba(202, 138, 4, 0.45)",
                    "--ambient-glow": "radial-gradient(720px 340px at 18% -60px, rgba(250, 204, 21, 0.22), transparent 70%), radial-gradient(640px 320px at 86% -40px, rgba(245, 158, 11, 0.16), transparent 70%)",
                },
                "css": _GOLD_SHIMMER_CSS,
                "background_image": _BG_GOLD_LIGHT,
            },
            "dark": {
                "vars": {
                    "--bg": "#0b0905",
                    "--bg-soft": "#161108",
                    "--surface": "#1c160b",
                    "--surface-2": "rgba(36, 28, 14, 0.80)",
                    "--surface-glass": "rgba(28, 22, 11, 0.82)",
                    "--surface-elevated": "rgba(23, 18, 9, 0.88)",
                    "--primary": "#fbbf24",
                    "--primary-hover": "#f59e0b",
                    "--primary-soft": "rgba(251, 191, 36, 0.20)",
                    "--primary-text": "#fde68a",
                    "--primary-gradient": "linear-gradient(135deg, #fde047 0%, #f59e0b 55%, #b45309 100%)",
                    "--primary-glow": "0 4px 20px rgba(251, 191, 36, 0.42), inset 0 1px 0 rgba(255, 255, 255, 0.28)",
                    "--focus-ring": "rgba(251, 191, 36, 0.34)",
                    "--nav-active-border": "rgba(251, 191, 36, 0.50)",
                    "--ambient-glow": "radial-gradient(720px 340px at 20% -60px, rgba(251, 191, 36, 0.24), transparent 70%), radial-gradient(640px 320px at 86% -40px, rgba(217, 119, 6, 0.18), transparent 70%)",
                },
                "css": _GOLD_SHIMMER_CSS,
                "background_image": _BG_GOLD_DARK,
            },
        },
    },
    {
        "id": "astral-prism",
        "name": "星界棱镜",
        "description": "传说级幻彩棱镜主题：浅色水晶虹光，深空星云流彩，带星辉呼吸边框。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "legendary",
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#f6f5ff",
                    "--bg-soft": "#eceafe",
                    "--surface": "#ffffff",
                    "--surface-2": "rgba(250, 249, 255, 0.90)",
                    "--surface-glass": "rgba(255, 255, 255, 0.82)",
                    "--surface-elevated": "rgba(252, 251, 255, 0.88)",
                    "--primary": "#6366f1",
                    "--primary-hover": "#4f46e5",
                    "--primary-soft": "rgba(99, 102, 241, 0.15)",
                    "--primary-text": "#4338ca",
                    "--primary-gradient": "linear-gradient(135deg, #38bdf8 0%, #818cf8 48%, #f472b6 100%)",
                    "--primary-glow": "0 4px 18px rgba(99, 102, 241, 0.32), inset 0 1px 0 rgba(255, 255, 255, 0.42)",
                    "--focus-ring": "rgba(99, 102, 241, 0.26)",
                    "--nav-active-border": "rgba(99, 102, 241, 0.42)",
                    "--ambient-glow": "radial-gradient(680px 320px at 14% -50px, rgba(56, 189, 248, 0.20), transparent 70%), radial-gradient(640px 320px at 50% -60px, rgba(129, 140, 248, 0.16), transparent 70%), radial-gradient(640px 320px at 88% -40px, rgba(244, 114, 182, 0.18), transparent 70%)",
                },
                "css": _GOLD_SHIMMER_CSS,
                "background_image": _BG_PRISM_LIGHT,
            },
            "dark": {
                "vars": {
                    "--bg": "#070713",
                    "--bg-soft": "#0e0e24",
                    "--surface": "#141430",
                    "--surface-2": "rgba(24, 24, 58, 0.80)",
                    "--surface-glass": "rgba(20, 20, 48, 0.80)",
                    "--surface-elevated": "rgba(16, 16, 39, 0.86)",
                    "--primary": "#a5b4fc",
                    "--primary-hover": "#818cf8",
                    "--primary-soft": "rgba(165, 180, 252, 0.20)",
                    "--primary-text": "#e0e7ff",
                    "--primary-gradient": "linear-gradient(135deg, #38bdf8 0%, #a78bfa 50%, #f472b6 100%)",
                    "--primary-glow": "0 4px 20px rgba(129, 140, 248, 0.42), inset 0 1px 0 rgba(255, 255, 255, 0.26)",
                    "--focus-ring": "rgba(165, 180, 252, 0.34)",
                    "--nav-active-border": "rgba(165, 180, 252, 0.48)",
                    "--ambient-glow": "radial-gradient(700px 340px at 15% -60px, rgba(56, 189, 248, 0.24), transparent 70%), radial-gradient(680px 340px at 52% -60px, rgba(167, 139, 250, 0.22), transparent 70%), radial-gradient(660px 320px at 88% -50px, rgba(244, 114, 182, 0.22), transparent 70%)",
                },
                "css": _GOLD_SHIMMER_CSS,
                "background_image": _BG_PRISM_DARK,
            },
        },
    },
    # ---- 新增二次元灵感 · 蓝色品质（rare）----
    {
        "id": "abydos-sky",
        "name": "阿拜多斯·晴空",
        "description": "BA 风格沙海晴空：浅色澄澈天蓝配暖沙，深色沙漠星夜青蓝。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "rare",
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#f0f9ff",
                    "--bg-soft": "#e0f2fe",
                    "--surface": "#ffffff",
                    "--surface-2": "rgba(245, 251, 255, 0.90)",
                    "--surface-glass": "rgba(255, 255, 255, 0.84)",
                    "--surface-elevated": "rgba(248, 252, 255, 0.88)",
                    "--primary": "#0284c7",
                    "--primary-hover": "#0369a1",
                    "--primary-soft": "rgba(2, 132, 199, 0.13)",
                    "--primary-text": "#0369a1",
                    "--primary-gradient": "linear-gradient(135deg, #38bdf8 0%, #0ea5e9 65%, #f59e0b 100%)",
                    "--focus-ring": "rgba(14, 165, 233, 0.22)",
                    "--nav-active-border": "rgba(14, 165, 233, 0.30)",
                },
                "css": "",
                "background_image": "",
            },
            "dark": {
                "vars": {
                    "--bg": "#06111c",
                    "--bg-soft": "#0c1e30",
                    "--surface": "#10273e",
                    "--surface-2": "rgba(20, 44, 70, 0.78)",
                    "--surface-glass": "rgba(16, 39, 62, 0.80)",
                    "--surface-elevated": "rgba(12, 31, 50, 0.86)",
                    "--primary": "#38bdf8",
                    "--primary-hover": "#0ea5e9",
                    "--primary-soft": "rgba(56, 189, 248, 0.18)",
                    "--primary-text": "#bae6fd",
                    "--primary-gradient": "linear-gradient(135deg, #38bdf8 0%, #0284c7 70%, #fbbf24 100%)",
                    "--focus-ring": "rgba(56, 189, 248, 0.28)",
                    "--nav-active-border": "rgba(56, 189, 248, 0.38)",
                },
                "css": "",
                "background_image": "",
            },
        },
    },
    {
        "id": "liyue-autumn",
        "name": "璃月·琥珀秋山",
        "description": "原神璃月灵感：浅色银杏暖金与素绢，深色岩港暮色与琉璃琥珀。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "rare",
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#fbf7ee",
                    "--bg-soft": "#f3ead6",
                    "--surface": "#fffdf8",
                    "--surface-2": "rgba(253, 249, 239, 0.90)",
                    "--surface-glass": "rgba(255, 253, 248, 0.84)",
                    "--surface-elevated": "rgba(253, 250, 242, 0.88)",
                    "--primary": "#c27803",
                    "--primary-hover": "#9a5b02",
                    "--primary-soft": "rgba(194, 120, 3, 0.13)",
                    "--primary-text": "#92400e",
                    "--primary-gradient": "linear-gradient(135deg, #f59e0b 0%, #b45309 100%)",
                    "--focus-ring": "rgba(194, 120, 3, 0.22)",
                    "--nav-active-border": "rgba(194, 120, 3, 0.30)",
                },
                "css": "",
                "background_image": "",
            },
            "dark": {
                "vars": {
                    "--bg": "#120d07",
                    "--bg-soft": "#1e160c",
                    "--surface": "#271d10",
                    "--surface-2": "rgba(46, 34, 18, 0.78)",
                    "--surface-glass": "rgba(39, 29, 16, 0.80)",
                    "--surface-elevated": "rgba(31, 23, 13, 0.86)",
                    "--primary": "#f59e0b",
                    "--primary-hover": "#d97706",
                    "--primary-soft": "rgba(245, 158, 11, 0.18)",
                    "--primary-text": "#fde68a",
                    "--primary-gradient": "linear-gradient(135deg, #fbbf24 0%, #c27803 100%)",
                    "--focus-ring": "rgba(245, 158, 11, 0.28)",
                    "--nav-active-border": "rgba(245, 158, 11, 0.38)",
                },
                "css": "",
                "background_image": "",
            },
        },
    },
    {
        "id": "xianzhou-jade",
        "name": "仙舟·玉兆青瓷",
        "description": "崩铁仙舟灵感：浅色天青瓷玉白，深色太卜司墨玉青翠。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "rare",
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#eef7f5",
                    "--bg-soft": "#dceee9",
                    "--surface": "#ffffff",
                    "--surface-2": "rgba(242, 250, 248, 0.90)",
                    "--surface-glass": "rgba(255, 255, 255, 0.84)",
                    "--surface-elevated": "rgba(246, 252, 250, 0.88)",
                    "--primary": "#0f766e",
                    "--primary-hover": "#115e59",
                    "--primary-soft": "rgba(15, 118, 110, 0.13)",
                    "--primary-text": "#115e59",
                    "--primary-gradient": "linear-gradient(135deg, #2dd4bf 0%, #0f766e 100%)",
                    "--focus-ring": "rgba(15, 118, 110, 0.22)",
                    "--nav-active-border": "rgba(15, 118, 110, 0.30)",
                },
                "css": "",
                "background_image": "",
            },
            "dark": {
                "vars": {
                    "--bg": "#051110",
                    "--bg-soft": "#0a1e1c",
                    "--surface": "#0f2926",
                    "--surface-2": "rgba(18, 48, 44, 0.78)",
                    "--surface-glass": "rgba(15, 41, 38, 0.80)",
                    "--surface-elevated": "rgba(11, 32, 30, 0.86)",
                    "--primary": "#2dd4bf",
                    "--primary-hover": "#14b8a6",
                    "--primary-soft": "rgba(45, 212, 191, 0.18)",
                    "--primary-text": "#99f6e4",
                    "--primary-gradient": "linear-gradient(135deg, #5eead4 0%, #0d9488 100%)",
                    "--focus-ring": "rgba(45, 212, 191, 0.28)",
                    "--nav-active-border": "rgba(45, 212, 191, 0.38)",
                },
                "css": "",
                "background_image": "",
            },
        },
    },
    # ---- 新增二次元灵感 · 紫色品质（epic）----
    {
        "id": "penacony-dream",
        "name": "匹诺康尼·梦境",
        "description": "崩铁梦境爵士风格：浅色香槟金粉绮梦，深色午夜霓虹紫金。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "epic",
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#faf3f9",
                    "--bg-soft": "#f3e3f2",
                    "--surface": "#ffffff",
                    "--surface-2": "rgba(253, 247, 252, 0.90)",
                    "--surface-glass": "rgba(255, 255, 255, 0.80)",
                    "--surface-elevated": "rgba(254, 249, 253, 0.88)",
                    "--primary": "#a21caf",
                    "--primary-hover": "#86198f",
                    "--primary-soft": "rgba(162, 28, 175, 0.13)",
                    "--primary-text": "#86198f",
                    "--primary-gradient": "linear-gradient(135deg, #f59e0b 0%, #ec4899 52%, #9333ea 100%)",
                    "--primary-glow": "0 3px 16px rgba(162, 28, 175, 0.28)",
                    "--focus-ring": "rgba(162, 28, 175, 0.22)",
                    "--nav-active-border": "rgba(162, 28, 175, 0.36)",
                    "--ambient-glow": "radial-gradient(660px 320px at 16% -50px, rgba(245, 158, 11, 0.18), transparent 70%), radial-gradient(660px 320px at 86% -40px, rgba(168, 85, 247, 0.18), transparent 70%)",
                },
                "css": "",
                "background_image": "",
            },
            "dark": {
                "vars": {
                    "--bg": "#0e0818",
                    "--bg-soft": "#190f2b",
                    "--surface": "#211438",
                    "--surface-2": "rgba(38, 22, 66, 0.78)",
                    "--surface-glass": "rgba(33, 20, 56, 0.78)",
                    "--surface-elevated": "rgba(27, 16, 46, 0.85)",
                    "--primary": "#e879f9",
                    "--primary-hover": "#d946ef",
                    "--primary-soft": "rgba(232, 121, 249, 0.18)",
                    "--primary-text": "#f5d0fe",
                    "--primary-gradient": "linear-gradient(135deg, #fbbf24 0%, #f472b6 50%, #a855f7 100%)",
                    "--primary-glow": "0 3px 18px rgba(232, 121, 249, 0.38)",
                    "--focus-ring": "rgba(232, 121, 249, 0.30)",
                    "--nav-active-border": "rgba(251, 191, 36, 0.40)",
                    "--ambient-glow": "radial-gradient(700px 340px at 16% -60px, rgba(251, 191, 36, 0.20), transparent 70%), radial-gradient(680px 340px at 86% -50px, rgba(232, 121, 249, 0.24), transparent 70%)",
                },
                "css": "",
                "background_image": "",
            },
        },
    },
    {
        "id": "rhodes-terminal",
        "name": "罗德岛·终端",
        "description": "工业战术终端风格：浅色冷灰工程界面，深色炭黑荧光青蓝与警戒橙。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "epic",
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#edf1f4",
                    "--bg-soft": "#dfe6ec",
                    "--surface": "#fafcfd",
                    "--surface-2": "rgba(244, 248, 250, 0.90)",
                    "--surface-glass": "rgba(250, 252, 253, 0.84)",
                    "--surface-elevated": "rgba(246, 249, 251, 0.88)",
                    "--primary": "#0284c7",
                    "--primary-hover": "#0369a1",
                    "--primary-soft": "rgba(2, 132, 199, 0.14)",
                    "--primary-text": "#0369a1",
                    "--primary-gradient": "linear-gradient(135deg, #06b6d4 0%, #0284c7 70%, #0f172a 100%)",
                    "--primary-glow": "0 3px 14px rgba(2, 132, 199, 0.26)",
                    "--focus-ring": "rgba(2, 132, 199, 0.24)",
                    "--nav-active-border": "rgba(6, 182, 212, 0.36)",
                    "--ambient-glow": "radial-gradient(640px 280px at 18% -50px, rgba(6, 182, 212, 0.15), transparent 70%), radial-gradient(560px 260px at 86% -40px, rgba(249, 115, 22, 0.10), transparent 70%)",
                },
                "css": _RHODES_SHAPE_CSS,
                "background_image": "",
            },
            "dark": {
                "vars": {
                    "--bg": "#0b0d10",
                    "--bg-soft": "#14181e",
                    "--surface": "#1a1f27",
                    "--surface-2": "rgba(31, 37, 46, 0.82)",
                    "--surface-glass": "rgba(26, 31, 39, 0.82)",
                    "--surface-elevated": "rgba(21, 26, 33, 0.88)",
                    "--primary": "#22d3ee",
                    "--primary-hover": "#06b6d4",
                    "--primary-soft": "rgba(34, 211, 238, 0.18)",
                    "--primary-text": "#a5f3fc",
                    "--primary-gradient": "linear-gradient(135deg, #22d3ee 0%, #0284c7 72%, #f97316 100%)",
                    "--primary-glow": "0 3px 16px rgba(34, 211, 238, 0.34)",
                    "--focus-ring": "rgba(34, 211, 238, 0.30)",
                    "--nav-active-border": "rgba(34, 211, 238, 0.42)",
                    "--ambient-glow": "radial-gradient(680px 300px at 18% -60px, rgba(34, 211, 238, 0.18), transparent 70%), radial-gradient(600px 280px at 86% -40px, rgba(249, 115, 22, 0.14), transparent 70%)",
                },
                "css": _RHODES_SHAPE_CSS,
                "background_image": "",
            },
        },
    },
    {
        "id": "new-eridu-street",
        "name": "新艾利都·潮酷",
        "description": "绳网街头潮酷风格：浅色涂鸦白灰配荧光酸绿，深色暗街霓虹高能撞色。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "epic",
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#f4f6f0",
                    "--bg-soft": "#e8ede0",
                    "--surface": "#ffffff",
                    "--surface-2": "rgba(249, 251, 245, 0.90)",
                    "--surface-glass": "rgba(255, 255, 255, 0.84)",
                    "--surface-elevated": "rgba(250, 252, 247, 0.88)",
                    "--primary": "#65a30d",
                    "--primary-hover": "#4d7c0f",
                    "--primary-soft": "rgba(101, 163, 13, 0.14)",
                    "--primary-text": "#3f6212",
                    "--primary-gradient": "linear-gradient(135deg, #84cc16 0%, #65a30d 55%, #ea580c 100%)",
                    "--primary-glow": "0 3px 14px rgba(101, 163, 13, 0.28)",
                    "--focus-ring": "rgba(101, 163, 13, 0.24)",
                    "--nav-active-border": "rgba(101, 163, 13, 0.36)",
                    "--ambient-glow": "radial-gradient(660px 300px at 18% -50px, rgba(132, 204, 22, 0.18), transparent 70%), radial-gradient(600px 280px at 86% -40px, rgba(249, 115, 22, 0.14), transparent 70%)",
                },
                "css": _ZZZ_SHAPE_CSS,
                "background_image": "",
            },
            "dark": {
                "vars": {
                    "--bg": "#0b0d09",
                    "--bg-soft": "#141810",
                    "--surface": "#1b2116",
                    "--surface-2": "rgba(33, 40, 27, 0.80)",
                    "--surface-glass": "rgba(27, 33, 22, 0.82)",
                    "--surface-elevated": "rgba(22, 27, 18, 0.88)",
                    "--primary": "#a3e635",
                    "--primary-hover": "#84cc16",
                    "--primary-soft": "rgba(163, 230, 53, 0.18)",
                    "--primary-text": "#d9f99d",
                    "--primary-gradient": "linear-gradient(135deg, #bef264 0%, #84cc16 55%, #fb923c 100%)",
                    "--primary-glow": "0 3px 18px rgba(163, 230, 53, 0.34)",
                    "--focus-ring": "rgba(163, 230, 53, 0.30)",
                    "--nav-active-border": "rgba(163, 230, 53, 0.42)",
                    "--ambient-glow": "radial-gradient(680px 320px at 16% -60px, rgba(163, 230, 53, 0.20), transparent 70%), radial-gradient(620px 300px at 86% -40px, rgba(251, 146, 60, 0.18), transparent 70%)",
                },
                "css": _ZZZ_SHAPE_CSS,
                "background_image": "",
            },
        },
    },
    # ---- 新增二次元灵感 · 金色品质（legendary）----
    {
        "id": "kivotos-schale",
        "name": "基沃托斯·夏莱",
        "description": "Blue Archive 传说主题：平行四边形斜切按钮，浅色阿罗娜天蓝 / 深色普拉娜星蓝光环背景。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "legendary",
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#edf6ff",
                    "--bg-soft": "#dceeff",
                    "--surface": "#ffffff",
                    "--surface-2": "rgba(244, 250, 255, 0.90)",
                    "--surface-glass": "rgba(255, 255, 255, 0.84)",
                    "--surface-elevated": "rgba(248, 252, 255, 0.90)",
                    "--primary": "#128afa",
                    "--primary-hover": "#0b6fd4",
                    "--primary-soft": "rgba(18, 138, 250, 0.14)",
                    "--primary-text": "#0b6fd4",
                    "--primary-gradient": "linear-gradient(135deg, #38bdf8 0%, #128afa 55%, #3b82f6 100%)",
                    "--primary-glow": "0 4px 18px rgba(18, 138, 250, 0.34), inset 0 1px 0 rgba(255, 255, 255, 0.48)",
                    "--focus-ring": "rgba(18, 138, 250, 0.26)",
                    "--nav-active-border": "rgba(18, 138, 250, 0.45)",
                    "--ambient-glow": "radial-gradient(720px 340px at 15% -55px, rgba(56, 189, 248, 0.24), transparent 70%), radial-gradient(640px 300px at 88% -45px, rgba(18, 138, 250, 0.18), transparent 70%)",
                },
                "css": _BA_SHAPE_CSS,
                "background_image": _BG_BA_LIGHT,
            },
            "dark": {
                "vars": {
                    "--bg": "#060b16",
                    "--bg-soft": "#0c1528",
                    "--surface": "#111d36",
                    "--surface-2": "rgba(20, 35, 66, 0.80)",
                    "--surface-glass": "rgba(17, 29, 54, 0.82)",
                    "--surface-elevated": "rgba(13, 23, 44, 0.88)",
                    "--primary": "#60a5fa",
                    "--primary-hover": "#3b82f6",
                    "--primary-soft": "rgba(96, 165, 250, 0.20)",
                    "--primary-text": "#dbeafe",
                    "--primary-gradient": "linear-gradient(135deg, #38bdf8 0%, #60a5fa 52%, #a855f7 100%)",
                    "--primary-glow": "0 4px 20px rgba(96, 165, 250, 0.42), inset 0 1px 0 rgba(255, 255, 255, 0.28)",
                    "--focus-ring": "rgba(96, 165, 250, 0.34)",
                    "--nav-active-border": "rgba(56, 189, 248, 0.50)",
                    "--ambient-glow": "radial-gradient(720px 340px at 18% -60px, rgba(56, 189, 248, 0.24), transparent 70%), radial-gradient(660px 320px at 86% -45px, rgba(168, 85, 247, 0.22), transparent 70%)",
                },
                "css": _BA_SHAPE_CSS,
                "background_image": _BG_BA_DARK,
            },
        },
    },
    {
        "id": "astral-express",
        "name": "星穹列车·星轨",
        "description": "崩坏：星穹铁道传说主题：八边形星轨切角按钮，浅色银白鎏金 / 深色深空黑金星轨背景。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "legendary",
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#f3f5fa",
                    "--bg-soft": "#e6eaf5",
                    "--surface": "#ffffff",
                    "--surface-2": "rgba(248, 250, 255, 0.90)",
                    "--surface-glass": "rgba(255, 255, 255, 0.84)",
                    "--surface-elevated": "rgba(249, 250, 255, 0.90)",
                    "--primary": "#b47d17",
                    "--primary-hover": "#92620f",
                    "--primary-soft": "rgba(180, 125, 23, 0.14)",
                    "--primary-text": "#854d0e",
                    "--primary-gradient": "linear-gradient(135deg, #3b82f6 0%, #6366f1 42%, #eab308 100%)",
                    "--primary-glow": "0 4px 18px rgba(180, 125, 23, 0.30), inset 0 1px 0 rgba(255, 255, 255, 0.45)",
                    "--focus-ring": "rgba(180, 125, 23, 0.26)",
                    "--nav-active-border": "rgba(180, 125, 23, 0.44)",
                    "--ambient-glow": "radial-gradient(720px 340px at 16% -60px, rgba(59, 130, 246, 0.18), transparent 70%), radial-gradient(660px 320px at 86% -45px, rgba(234, 179, 8, 0.20), transparent 70%)",
                },
                "css": _HSR_SHAPE_CSS,
                "background_image": _BG_HSR_LIGHT,
            },
            "dark": {
                "vars": {
                    "--bg": "#08090f",
                    "--bg-soft": "#111320",
                    "--surface": "#171a2b",
                    "--surface-2": "rgba(28, 32, 52, 0.82)",
                    "--surface-glass": "rgba(23, 26, 43, 0.82)",
                    "--surface-elevated": "rgba(19, 22, 36, 0.88)",
                    "--primary": "#e5b85c",
                    "--primary-hover": "#d4a243",
                    "--primary-soft": "rgba(229, 184, 92, 0.20)",
                    "--primary-text": "#fef08a",
                    "--primary-gradient": "linear-gradient(135deg, #60a5fa 0%, #818cf8 42%, #facc15 100%)",
                    "--primary-glow": "0 4px 20px rgba(229, 184, 92, 0.42), inset 0 1px 0 rgba(255, 255, 255, 0.26)",
                    "--focus-ring": "rgba(229, 184, 92, 0.34)",
                    "--nav-active-border": "rgba(229, 184, 92, 0.50)",
                    "--ambient-glow": "radial-gradient(740px 350px at 18% -60px, rgba(96, 165, 250, 0.22), transparent 70%), radial-gradient(680px 320px at 86% -45px, rgba(250, 204, 21, 0.22), transparent 70%)",
                },
                "css": _HSR_SHAPE_CSS,
                "background_image": _BG_HSR_DARK,
            },
        },
    },
    {
        "id": "teyvat-dawn",
        "name": "提瓦特·晨曦",
        "description": "原神传说主题：胶囊鎏金双线按钮，浅色羊皮卷暖白 / 深色渊月星辰罗盘背景。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "legendary",
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#f9f6ee",
                    "--bg-soft": "#efe8d8",
                    "--surface": "#fffdf8",
                    "--surface-2": "rgba(253, 250, 241, 0.90)",
                    "--surface-glass": "rgba(255, 253, 248, 0.85)",
                    "--surface-elevated": "rgba(252, 249, 240, 0.90)",
                    "--primary": "#c78d24",
                    "--primary-hover": "#a67118",
                    "--primary-soft": "rgba(199, 141, 36, 0.15)",
                    "--primary-text": "#925e0e",
                    "--primary-gradient": "linear-gradient(135deg, #2dd4bf 0%, #eab308 58%, #d97706 100%)",
                    "--primary-glow": "0 4px 18px rgba(199, 141, 36, 0.32), inset 0 1px 0 rgba(255, 255, 255, 0.45)",
                    "--focus-ring": "rgba(199, 141, 36, 0.26)",
                    "--nav-active-border": "rgba(199, 141, 36, 0.45)",
                    "--ambient-glow": "radial-gradient(720px 340px at 16% -55px, rgba(45, 212, 191, 0.18), transparent 70%), radial-gradient(660px 320px at 86% -45px, rgba(234, 179, 8, 0.22), transparent 70%)",
                },
                "css": _GENSHIN_SHAPE_CSS,
                "background_image": _BG_GENSHIN_LIGHT,
            },
            "dark": {
                "vars": {
                    "--bg": "#0b0e1a",
                    "--bg-soft": "#13192e",
                    "--surface": "#1a223d",
                    "--surface-2": "rgba(31, 41, 74, 0.82)",
                    "--surface-glass": "rgba(26, 34, 61, 0.82)",
                    "--surface-elevated": "rgba(21, 28, 50, 0.88)",
                    "--primary": "#f3c669",
                    "--primary-hover": "#e0ae4d",
                    "--primary-soft": "rgba(243, 198, 105, 0.20)",
                    "--primary-text": "#fef3c7",
                    "--primary-gradient": "linear-gradient(135deg, #5eead4 0%, #f3c669 56%, #d97706 100%)",
                    "--primary-glow": "0 4px 20px rgba(243, 198, 105, 0.42), inset 0 1px 0 rgba(255, 255, 255, 0.28)",
                    "--focus-ring": "rgba(243, 198, 105, 0.34)",
                    "--nav-active-border": "rgba(243, 198, 105, 0.50)",
                    "--ambient-glow": "radial-gradient(740px 350px at 18% -60px, rgba(94, 234, 212, 0.18), transparent 70%), radial-gradient(680px 330px at 86% -45px, rgba(243, 198, 105, 0.24), transparent 70%)",
                },
                "css": _GENSHIN_SHAPE_CSS,
                "background_image": _BG_GENSHIN_DARK,
            },
        },
    },
    # ---- 新增经典设计/极客风格 · 蓝色品质（rare）----
    {
        "id": "gruvbox-retro",
        "name": "Gruvbox·暖棕",
        "description": "经典极客护眼配色：浅色复古米黄暖橙，深色炭棕琥珀。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "rare",
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#fbf1c7",
                    "--bg-soft": "#ebdbb2",
                    "--surface": "#f9f5d7",
                    "--surface-2": "rgba(242, 229, 188, 0.88)",
                    "--surface-glass": "rgba(249, 245, 215, 0.86)",
                    "--surface-elevated": "rgba(251, 241, 199, 0.90)",
                    "--text": "#3c3836",
                    "--text-soft": "#504945",
                    "--muted": "#7c6f64",
                    "--primary": "#d65d0e",
                    "--primary-hover": "#af3a03",
                    "--primary-soft": "rgba(214, 93, 14, 0.14)",
                    "--primary-text": "#af3a03",
                    "--primary-gradient": "linear-gradient(135deg, #d79921 0%, #d65d0e 100%)",
                    "--focus-ring": "rgba(214, 93, 14, 0.24)",
                    "--nav-active-border": "rgba(214, 93, 14, 0.34)",
                },
                "css": "",
                "background_image": "",
            },
            "dark": {
                "vars": {
                    "--bg": "#1d2021",
                    "--bg-soft": "#282828",
                    "--surface": "#32302f",
                    "--surface-2": "rgba(60, 56, 54, 0.82)",
                    "--surface-glass": "rgba(50, 48, 47, 0.84)",
                    "--surface-elevated": "rgba(40, 40, 40, 0.90)",
                    "--text": "#ebdbb2",
                    "--text-soft": "#d5c4a1",
                    "--muted": "#a89984",
                    "--primary": "#fe8019",
                    "--primary-hover": "#d65d0e",
                    "--primary-soft": "rgba(254, 128, 25, 0.18)",
                    "--primary-text": "#fabd2f",
                    "--primary-gradient": "linear-gradient(135deg, #fabd2f 0%, #fe8019 100%)",
                    "--focus-ring": "rgba(254, 128, 25, 0.28)",
                    "--nav-active-border": "rgba(250, 189, 47, 0.40)",
                },
                "css": "",
                "background_image": "",
            },
        },
    },
    {
        "id": "catppuccin-pastel",
        "name": "Catppuccin·马卡龙",
        "description": "柔和编辑器美学：浅色 Latte 清甜淡紫蓝，深色 Mocha 丝绒薰衣草。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "rare",
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#eff1f5",
                    "--bg-soft": "#e6e9ef",
                    "--surface": "#ffffff",
                    "--surface-2": "rgba(239, 241, 245, 0.90)",
                    "--surface-glass": "rgba(255, 255, 255, 0.84)",
                    "--surface-elevated": "rgba(245, 247, 251, 0.90)",
                    "--text": "#4c4f69",
                    "--text-soft": "#5c5f77",
                    "--muted": "#6c6f85",
                    "--primary": "#8839ef",
                    "--primary-hover": "#722ed1",
                    "--primary-soft": "rgba(136, 57, 239, 0.12)",
                    "--primary-text": "#722ed1",
                    "--primary-gradient": "linear-gradient(135deg, #ea76cb 0%, #8839ef 55%, #1e66f5 100%)",
                    "--focus-ring": "rgba(136, 57, 239, 0.22)",
                    "--nav-active-border": "rgba(136, 57, 239, 0.30)",
                },
                "css": "",
                "background_image": "",
            },
            "dark": {
                "vars": {
                    "--bg": "#1e1e2e",
                    "--bg-soft": "#181825",
                    "--surface": "#24273a",
                    "--surface-2": "rgba(49, 50, 68, 0.80)",
                    "--surface-glass": "rgba(36, 39, 58, 0.82)",
                    "--surface-elevated": "rgba(30, 30, 46, 0.88)",
                    "--text": "#cdd6f4",
                    "--text-soft": "#bac2de",
                    "--muted": "#9399b2",
                    "--primary": "#cba6f7",
                    "--primary-hover": "#b4befe",
                    "--primary-soft": "rgba(203, 166, 247, 0.18)",
                    "--primary-text": "#f5c2e7",
                    "--primary-gradient": "linear-gradient(135deg, #f5c2e7 0%, #cba6f7 55%, #89b4fa 100%)",
                    "--focus-ring": "rgba(203, 166, 247, 0.28)",
                    "--nav-active-border": "rgba(203, 166, 247, 0.40)",
                },
                "css": "",
                "background_image": "",
            },
        },
    },
    # ---- 新增经典设计/极客风格 · 紫色品质（epic）----
    {
        "id": "vaporwave-84",
        "name": "蒸汽波·1984",
        "description": "复古合成波霓虹落日：浅色粉青晚霞，深色 1984 午夜磁带霓虹。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "epic",
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#fdf2fa",
                    "--bg-soft": "#f7e1f4",
                    "--surface": "#ffffff",
                    "--surface-2": "rgba(255, 245, 253, 0.88)",
                    "--surface-glass": "rgba(255, 255, 255, 0.80)",
                    "--surface-elevated": "rgba(254, 247, 253, 0.88)",
                    "--primary": "#db2777",
                    "--primary-hover": "#be185d",
                    "--primary-soft": "rgba(219, 39, 119, 0.14)",
                    "--primary-text": "#be185d",
                    "--primary-gradient": "linear-gradient(135deg, #06b6d4 0%, #ec4899 55%, #f59e0b 100%)",
                    "--primary-glow": "0 3px 16px rgba(236, 72, 153, 0.28)",
                    "--focus-ring": "rgba(219, 39, 119, 0.24)",
                    "--nav-active-border": "rgba(6, 182, 212, 0.38)",
                    "--ambient-glow": "radial-gradient(680px 320px at 16% -50px, rgba(6, 182, 212, 0.20), transparent 70%), radial-gradient(660px 320px at 86% -45px, rgba(236, 72, 153, 0.20), transparent 70%)",
                },
                "css": "",
                "background_image": "",
            },
            "dark": {
                "vars": {
                    "--bg": "#12071f",
                    "--bg-soft": "#1d0d33",
                    "--surface": "#251140",
                    "--surface-2": "rgba(44, 20, 74, 0.80)",
                    "--surface-glass": "rgba(37, 17, 64, 0.80)",
                    "--surface-elevated": "rgba(29, 13, 51, 0.86)",
                    "--primary": "#ff71ce",
                    "--primary-hover": "#f43f5e",
                    "--primary-soft": "rgba(255, 113, 206, 0.20)",
                    "--primary-text": "#01cdfe",
                    "--primary-gradient": "linear-gradient(135deg, #01cdfe 0%, #ff71ce 55%, #ffb86c 100%)",
                    "--primary-glow": "0 3px 18px rgba(255, 113, 206, 0.42)",
                    "--focus-ring": "rgba(255, 113, 206, 0.30)",
                    "--nav-active-border": "rgba(1, 205, 254, 0.45)",
                    "--ambient-glow": "radial-gradient(700px 340px at 18% -60px, rgba(1, 205, 254, 0.24), transparent 70%), radial-gradient(680px 340px at 86% -50px, rgba(255, 113, 206, 0.26), transparent 70%)",
                },
                "css": "",
                "background_image": "",
            },
        },
    },
    {
        "id": "retro-pixel",
        "name": "复古像素·8-Bit",
        "description": "硬边像素与阶梯投影：浅色掌机暖灰豆绿，深色复古街机靛紫亮金。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "epic",
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#e8eed8",
                    "--bg-soft": "#d7e2be",
                    "--surface": "#f4f7ea",
                    "--surface-2": "rgba(235, 241, 218, 0.92)",
                    "--surface-glass": "rgba(244, 247, 234, 0.94)",
                    "--surface-elevated": "rgba(240, 245, 226, 0.96)",
                    "--text": "#1f2e1d",
                    "--text-soft": "#3a5036",
                    "--muted": "#587054",
                    "--primary": "#2f6f3e",
                    "--primary-hover": "#21522c",
                    "--primary-soft": "rgba(47, 111, 62, 0.16)",
                    "--primary-text": "#21522c",
                    "--primary-gradient": "linear-gradient(180deg, #4b8f5a 0%, #2f6f3e 100%)",
                    "--focus-ring": "rgba(47, 111, 62, 0.28)",
                    "--nav-active-border": "rgba(47, 111, 62, 0.45)",
                },
                "css": _PIXEL_SHAPE_CSS,
                "background_image": "",
            },
            "dark": {
                "vars": {
                    "--bg": "#100c1c",
                    "--bg-soft": "#1a142d",
                    "--surface": "#221a3b",
                    "--surface-2": "rgba(42, 32, 72, 0.90)",
                    "--surface-glass": "rgba(34, 26, 59, 0.92)",
                    "--surface-elevated": "rgba(26, 20, 45, 0.95)",
                    "--primary": "#facc15",
                    "--primary-hover": "#eab308",
                    "--primary-soft": "rgba(250, 204, 21, 0.18)",
                    "--primary-text": "#fde047",
                    "--primary-gradient": "linear-gradient(180deg, #facc15 0%, #ea580c 100%)",
                    "--focus-ring": "rgba(250, 204, 21, 0.30)",
                    "--nav-active-border": "rgba(250, 204, 21, 0.50)",
                },
                "css": _PIXEL_SHAPE_CSS,
                "background_image": "",
            },
        },
    },
    # ---- 新增经典设计/极客风格 · 金色品质（legendary）----
    {
        "id": "terminal-tui",
        "name": "终端·TUI 命令行",
        "description": "极客命令行传说主题：全局等宽字体、虚线方框与 > 指示符，带复古扫描线背景。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "legendary",
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#f3f7f2",
                    "--bg-soft": "#e5efe3",
                    "--surface": "#fbfdfb",
                    "--surface-2": "rgba(242, 248, 241, 0.92)",
                    "--surface-glass": "rgba(251, 253, 251, 0.88)",
                    "--surface-elevated": "rgba(245, 250, 244, 0.92)",
                    "--text": "#0d2614",
                    "--text-soft": "#244c30",
                    "--muted": "#4b7056",
                    "--primary": "#15803d",
                    "--primary-hover": "#166534",
                    "--primary-soft": "rgba(21, 128, 61, 0.14)",
                    "--primary-text": "#166534",
                    "--primary-gradient": "linear-gradient(135deg, #22c55e 0%, #15803d 100%)",
                    "--primary-glow": "0 2px 12px rgba(21, 128, 61, 0.28)",
                    "--focus-ring": "rgba(21, 128, 61, 0.28)",
                    "--nav-active-border": "rgba(21, 128, 61, 0.55)",
                },
                "css": _TUI_SHAPE_CSS,
                "background_image": _BG_TUI_LIGHT,
            },
            "dark": {
                "vars": {
                    "--bg": "#050a06",
                    "--bg-soft": "#0a140c",
                    "--surface": "#0d1a10",
                    "--surface-2": "rgba(16, 33, 20, 0.86)",
                    "--surface-glass": "rgba(13, 26, 16, 0.86)",
                    "--surface-elevated": "rgba(9, 19, 11, 0.92)",
                    "--text": "#d1fae5",
                    "--text-soft": "#86efac",
                    "--muted": "#4ade80",
                    "--primary": "#22c55e",
                    "--primary-hover": "#4ade80",
                    "--primary-soft": "rgba(34, 197, 94, 0.20)",
                    "--primary-text": "#4ade80",
                    "--primary-gradient": "linear-gradient(135deg, #4ade80 0%, #16a34a 100%)",
                    "--primary-glow": "0 0 18px rgba(34, 197, 94, 0.42)",
                    "--focus-ring": "rgba(74, 222, 128, 0.36)",
                    "--nav-active-border": "rgba(74, 222, 128, 0.58)",
                },
                "css": _TUI_SHAPE_CSS,
                "background_image": _BG_TUI_DARK,
            },
        },
    },
    {
        "id": "cyberpunk-2077",
        "name": "赛博朋克·夜之城",
        "description": "赛博朋克传说主题：机甲切角按钮与警示顶条，高能赛博黄 + 霓虹青红双模式。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "legendary",
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#f8f6e8",
                    "--bg-soft": "#ede9cf",
                    "--surface": "#fffef6",
                    "--surface-2": "rgba(252, 249, 232, 0.90)",
                    "--surface-glass": "rgba(255, 254, 246, 0.86)",
                    "--surface-elevated": "rgba(250, 247, 230, 0.92)",
                    "--text": "#18181b",
                    "--text-soft": "#3f3f46",
                    "--muted": "#71717a",
                    "--primary": "#ca8a04",
                    "--primary-hover": "#a16207",
                    "--primary-soft": "rgba(234, 179, 8, 0.18)",
                    "--primary-text": "#854d0e",
                    "--primary-gradient": "linear-gradient(135deg, #eab308 0%, #e11d48 58%, #0891b2 100%)",
                    "--primary-glow": "0 4px 18px rgba(234, 179, 8, 0.34)",
                    "--focus-ring": "rgba(234, 179, 8, 0.30)",
                    "--nav-active-border": "rgba(225, 29, 72, 0.45)",
                    "--ambient-glow": "radial-gradient(680px 320px at 16% -50px, rgba(234, 179, 8, 0.22), transparent 70%), radial-gradient(640px 300px at 86% -45px, rgba(8, 145, 178, 0.18), transparent 70%)",
                },
                "css": _CYBER_SHAPE_CSS,
                "background_image": _BG_CYBER_LIGHT,
            },
            "dark": {
                "vars": {
                    "--bg": "#0a090d",
                    "--bg-soft": "#14121b",
                    "--surface": "#1a1724",
                    "--surface-2": "rgba(33, 29, 46, 0.84)",
                    "--surface-glass": "rgba(26, 23, 36, 0.84)",
                    "--surface-elevated": "rgba(20, 18, 27, 0.90)",
                    "--text": "#fafafa",
                    "--text-soft": "#d4d4d8",
                    "--muted": "#a1a1aa",
                    "--primary": "#fcee0a",
                    "--primary-hover": "#eab308",
                    "--primary-soft": "rgba(252, 238, 10, 0.20)",
                    "--primary-text": "#00f0ff",
                    "--primary-gradient": "linear-gradient(135deg, #fcee0a 0%, #ff003c 55%, #00f0ff 100%)",
                    "--primary-glow": "0 4px 20px rgba(252, 238, 10, 0.42)",
                    "--focus-ring": "rgba(0, 240, 255, 0.34)",
                    "--nav-active-border": "rgba(252, 238, 10, 0.58)",
                    "--ambient-glow": "radial-gradient(720px 340px at 18% -60px, rgba(252, 238, 10, 0.20), transparent 70%), radial-gradient(680px 320px at 86% -45px, rgba(0, 240, 255, 0.22), transparent 70%)",
                },
                "css": _CYBER_SHAPE_CSS,
                "background_image": _BG_CYBER_DARK,
            },
        },
    },
    # ---- SP 特殊金色主题（均为金色品质，带 SP 角标）----
    {
        "id": "sp-glitch-collapse",
        "name": "系统崩坏 · 0xDEAD",
        "description": "图形管线异常：RGB 通道分离，帧缓冲持续撕裂与随机错位。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "legendary",
        "sp": True,
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#f6f7fb",
                    "--bg-soft": "#ebedf5",
                    "--surface": "#ffffff",
                    "--surface-2": "rgba(250, 250, 255, 0.90)",
                    "--surface-glass": "rgba(255, 255, 255, 0.84)",
                    "--surface-elevated": "rgba(252, 252, 255, 0.90)",
                    "--primary": "#e11d48",
                    "--primary-hover": "#be123c",
                    "--primary-soft": "rgba(225, 29, 72, 0.14)",
                    "--primary-text": "#be123c",
                    "--primary-gradient": "linear-gradient(135deg, #06b6d4 0%, #e11d48 55%, #9333ea 100%)",
                    "--focus-ring": "rgba(225, 29, 72, 0.28)",
                    "--nav-active-border": "rgba(6, 182, 212, 0.48)",
                },
                "css": _SP_GLITCH_CSS,
                "background_image": _BG_GLITCH_LIGHT,
            },
            "dark": {
                "vars": {
                    "--bg": "#09070f",
                    "--bg-soft": "#130f1f",
                    "--surface": "#191329",
                    "--surface-2": "rgba(31, 23, 52, 0.84)",
                    "--surface-glass": "rgba(25, 19, 41, 0.84)",
                    "--surface-elevated": "rgba(19, 15, 31, 0.90)",
                    "--primary": "#ff0055",
                    "--primary-hover": "#e11d48",
                    "--primary-soft": "rgba(255, 0, 85, 0.20)",
                    "--primary-text": "#00f0ff",
                    "--primary-gradient": "linear-gradient(135deg, #00f0ff 0%, #ff0055 55%, #c084fc 100%)",
                    "--focus-ring": "rgba(0, 240, 255, 0.34)",
                    "--nav-active-border": "rgba(255, 0, 85, 0.55)",
                },
                "css": _SP_GLITCH_CSS,
                "background_image": _BG_GLITCH_DARK,
            },
        },
    },
    {
        "id": "sp-sketch-notebook",
        "name": "草稿本 · 未完稿",
        "description": "页面尚未定稿：所有组件大幅错落歪斜，线条处于持续手绘沸腾状态。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "legendary",
        "sp": True,
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#fffdf5",
                    "--bg-soft": "#f5f0dc",
                    "--surface": "#ffffff",
                    "--surface-2": "rgba(255, 253, 245, 0.90)",
                    "--surface-glass": "rgba(255, 255, 255, 0.86)",
                    "--surface-elevated": "rgba(255, 253, 245, 0.92)",
                    "--text": "#1e293b",
                    "--primary": "#2563eb",
                    "--primary-hover": "#1d4ed8",
                    "--primary-soft": "rgba(37, 99, 235, 0.14)",
                    "--primary-text": "#1d4ed8",
                    "--primary-gradient": "linear-gradient(135deg, #3b82f6 0%, #ef4444 100%)",
                    "--focus-ring": "rgba(37, 99, 235, 0.24)",
                    "--nav-active-border": "rgba(37, 99, 235, 0.45)",
                },
                "css": _SP_SKETCH_CSS,
                "background_image": _BG_SKETCH_LIGHT,
            },
            "dark": {
                "vars": {
                    "--bg": "#131c18",
                    "--bg-soft": "#1b2822",
                    "--surface": "#203029",
                    "--surface-2": "rgba(37, 56, 48, 0.84)",
                    "--surface-glass": "rgba(32, 48, 41, 0.86)",
                    "--surface-elevated": "rgba(27, 40, 34, 0.92)",
                    "--text": "#f1f5f9",
                    "--primary": "#fbbf24",
                    "--primary-hover": "#f59e0b",
                    "--primary-soft": "rgba(251, 191, 36, 0.20)",
                    "--primary-text": "#fde68a",
                    "--primary-gradient": "linear-gradient(135deg, #fde047 0%, #38bdf8 100%)",
                    "--focus-ring": "rgba(251, 191, 36, 0.32)",
                    "--nav-active-border": "rgba(251, 191, 36, 0.48)",
                },
                "css": _SP_SKETCH_CSS,
                "background_image": _BG_SKETCH_DARK,
            },
        },
    },
    {
        "id": "sp-runaway-ui",
        "name": "失重 · 协议失效",
        "description": "布局引擎已失去重力约束，页面内所有子模块正在自由漂移与逃逸。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "legendary",
        "sp": True,
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#fff9f2",
                    "--bg-soft": "#ffedd5",
                    "--surface": "#ffffff",
                    "--surface-2": "rgba(255, 250, 245, 0.90)",
                    "--surface-glass": "rgba(255, 255, 255, 0.84)",
                    "--surface-elevated": "rgba(255, 251, 247, 0.90)",
                    "--primary": "#f97316",
                    "--primary-hover": "#ea580c",
                    "--primary-soft": "rgba(249, 115, 22, 0.15)",
                    "--primary-text": "#c2410c",
                    "--primary-gradient": "linear-gradient(135deg, #fb923c 0%, #ec4899 100%)",
                    "--focus-ring": "rgba(249, 115, 22, 0.26)",
                    "--nav-active-border": "rgba(249, 115, 22, 0.45)",
                },
                "css": _SP_RUNAWAY_CSS,
                "background_image": _BG_RUNAWAY_LIGHT,
            },
            "dark": {
                "vars": {
                    "--bg": "#120a14",
                    "--bg-soft": "#1f1224",
                    "--surface": "#27162e",
                    "--surface-2": "rgba(48, 27, 56, 0.82)",
                    "--surface-glass": "rgba(39, 22, 46, 0.84)",
                    "--surface-elevated": "rgba(31, 18, 36, 0.90)",
                    "--primary": "#fb923c",
                    "--primary-hover": "#f97316",
                    "--primary-soft": "rgba(251, 146, 60, 0.20)",
                    "--primary-text": "#fed7aa",
                    "--primary-gradient": "linear-gradient(135deg, #fb923c 0%, #f472b6 100%)",
                    "--focus-ring": "rgba(251, 146, 60, 0.34)",
                    "--nav-active-border": "rgba(251, 146, 60, 0.50)",
                },
                "css": _SP_RUNAWAY_CSS,
                "background_image": _BG_RUNAWAY_DARK,
            },
        },
    },
    {
        "id": "sp-bsod-panic",
        "name": "致命异常 · BSOD",
        "description": "你的设备遇到问题，需要重新启动。我们只收集某些错误信息（99%）。",
        "author": "AstercoreTeam",
        "version": "1.0.0",
        "builtin": True,
        "gacha_only": True,
        "rarity": "legendary",
        "sp": True,
        "modes": {
            "light": {
                "vars": {
                    "--bg": "#0078d7",
                    "--bg-soft": "#006cbe",
                    "--surface": "#006cbe",
                    "--surface-2": "rgba(0, 90, 158, 0.82)",
                    "--surface-glass": "rgba(0, 108, 190, 0.80)",
                    "--surface-elevated": "rgba(0, 95, 168, 0.88)",
                    "--border": "rgba(255, 255, 255, 0.24)",
                    "--border-strong": "rgba(255, 255, 255, 0.45)",
                    "--text": "#ffffff",
                    "--text-soft": "#e0f2fe",
                    "--muted": "#bae6fd",
                    "--primary": "#ffffff",
                    "--primary-hover": "#e0f2fe",
                    "--primary-soft": "rgba(255, 255, 255, 0.18)",
                    "--primary-text": "#ffffff",
                    "--primary-gradient": "linear-gradient(135deg, #38bdf8 0%, #0284c7 100%)",
                    "--focus-ring": "rgba(255, 255, 255, 0.40)",
                    "--nav-active-border": "rgba(255, 255, 255, 0.70)",
                },
                "css": _SP_BSOD_CSS,
                "background_image": _BG_BSOD_DARK,
            },
            "dark": {
                "vars": {
                    "--bg": "#005a9e",
                    "--bg-soft": "#004c87",
                    "--surface": "#005291",
                    "--surface-2": "rgba(0, 68, 122, 0.86)",
                    "--surface-glass": "rgba(0, 82, 145, 0.84)",
                    "--surface-elevated": "rgba(0, 66, 118, 0.92)",
                    "--border": "rgba(255, 255, 255, 0.22)",
                    "--border-strong": "rgba(255, 255, 255, 0.42)",
                    "--text": "#ffffff",
                    "--text-soft": "#e0f2fe",
                    "--muted": "#bae6fd",
                    "--primary": "#ffffff",
                    "--primary-hover": "#e0f2fe",
                    "--primary-soft": "rgba(255, 255, 255, 0.20)",
                    "--primary-text": "#ffffff",
                    "--primary-gradient": "linear-gradient(135deg, #38bdf8 0%, #0284c7 100%)",
                    "--focus-ring": "rgba(255, 255, 255, 0.40)",
                    "--nav-active-border": "rgba(255, 255, 255, 0.65)",
                },
                "css": _SP_BSOD_CSS,
                "background_image": _BG_BSOD_DARK,
            },
        },
    },
]

_GACHA_MAP: dict[str, dict[str, Any]] = {t["id"]: t for t in GACHA_THEMES}
_PROTECTED_IDS: set[str] = set(_BUILTIN_MAP) | set(_GACHA_MAP)


class ThemeManager:
    """Manages built-in and user-installed dual-mode themes."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def _user_theme_path(self, theme_id: str) -> Path:
        return self.root / f"{theme_id}.json"

    def _load_user_themes(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        if not self.root.is_dir():
            return items
        for path in sorted(self.root.glob("*.json")):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    continue
                theme = _normalize_theme_payload(
                    raw,
                    fallback_id=path.stem,
                    fallback_name=path.stem,
                    builtin=False,
                )
                if theme["id"] in _PROTECTED_IDS:
                    continue
                items.append(theme)
            except (OSError, json.JSONDecodeError, ValueError):
                continue
        return items

    def list_themes(self, *, include_gacha: bool = False) -> list[dict[str, Any]]:
        base = [deepcopy(item) for item in BUILTIN_THEMES]
        if include_gacha:
            base.extend(deepcopy(item) for item in GACHA_THEMES)
        user_themes = self._load_user_themes()
        if not include_gacha:
            user_themes = [item for item in user_themes if not item.get("gacha_only")]
        return base + user_themes

    def gacha_pool(self) -> list[dict[str, Any]]:
        custom_gacha = [item for item in self._load_user_themes() if item.get("gacha_only")]
        return [deepcopy(item) for item in GACHA_THEMES] + custom_gacha

    def is_gacha_theme(self, theme_id: str) -> bool:
        target = str(theme_id or "").strip().lower()
        if target in _GACHA_MAP:
            return True
        return any(
            item["id"] == target and bool(item.get("gacha_only"))
            for item in self._load_user_themes()
        )

    def get_theme(self, theme_id: str) -> dict[str, Any]:
        target = str(theme_id or "default").strip().lower() or "default"
        if target in _BUILTIN_MAP:
            return deepcopy(_BUILTIN_MAP[target])
        if target in _GACHA_MAP:
            return deepcopy(_GACHA_MAP[target])
        for item in self._load_user_themes():
            if item["id"] == target:
                return item
        return deepcopy(_BUILTIN_MAP["default"])

    def install_from_file(
        self,
        file_path: Path | str,
        *,
        gacha_only: bool = False,
        rarity: str = "",
    ) -> dict[str, Any]:
        path = Path(file_path)
        if not path.is_file():
            raise FileNotFoundError(f"主题文件不存在：{path}")
        if path.stat().st_size > _MAX_THEME_PACK_BYTES:
            raise ValueError("主题包体积超过 1 MB 上限，请压缩背景图或精简资源后再导入")
        suffix = path.suffix.lower()
        if suffix == ".json":
            theme = self._install_json(path)
        elif suffix == ".css":
            theme = self._install_css(path)
        elif suffix == ".zip":
            theme = self._install_zip(path)
        else:
            raise ValueError("仅支持 .json、.css 或 .zip 格式的主题文件")

        if gacha_only:
            norm_rarity = str(rarity or "").strip().lower()
            if norm_rarity not in ("rare", "epic", "legendary"):
                norm_rarity = "rare"
            theme["gacha_only"] = True
            theme["rarity"] = norm_rarity
        else:
            theme.pop("gacha_only", None)
            theme.pop("rarity", None)

        if theme["id"] in _PROTECTED_IDS:
            theme["id"] = f"custom-{theme['id']}"
        serialized = json.dumps(theme, ensure_ascii=False, indent=2)
        if len(serialized.encode("utf-8")) > _MAX_THEME_PACK_BYTES:
            raise ValueError("打包后的主题总体积超过 1 MB 上限，请减小背景图或样式体积")
        out_path = self._user_theme_path(theme["id"])
        out_path.write_text(serialized, encoding="utf-8")
        return theme

    def _install_json(self, path: Path) -> dict[str, Any]:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"主题 JSON 解析失败：{exc}") from exc
        if not isinstance(raw, dict):
            raise ValueError("主题 JSON 顶层必须是对象")
        return _normalize_theme_payload(
            raw,
            fallback_id=path.stem,
            fallback_name=path.stem,
            builtin=False,
            base_dir=path.parent,
        )

    def _install_css(self, path: Path) -> dict[str, Any]:
        css_text = path.read_text(encoding="utf-8")
        if not css_text.strip():
            raise ValueError("CSS 主题文件为空")
        return _normalize_theme_payload(
            {
                "id": _slugify(path.stem),
                "name": path.stem,
                "description": f"从 {path.name} 导入的自定义 CSS 主题",
                "css": css_text,
            },
            fallback_id=path.stem,
            fallback_name=path.stem,
            builtin=False,
        )

    def _install_zip(self, path: Path) -> dict[str, Any]:
        extract_dir = self.root / f"_tmp_{_slugify(path.stem)}"
        if extract_dir.exists():
            shutil.rmtree(extract_dir, ignore_errors=True)
        extract_dir.mkdir(parents=True, exist_ok=True)
        try:
            with zipfile.ZipFile(path, "r") as zf:
                infos = zf.infolist()
                if len(infos) > _MAX_ZIP_FILES:
                    raise ValueError("主题压缩包内文件数量过多")
                total_size = sum(max(0, info.file_size) for info in infos)
                if total_size > _MAX_ZIP_BYTES:
                    raise ValueError("主题压缩包解压体积超过 1 MB 限制")
                for info in infos:
                    if info.is_dir():
                        continue
                    rel = Path(info.filename)
                    if rel.is_absolute() or ".." in rel.parts:
                        raise ValueError(f"主题压缩包包含不安全路径：{info.filename}")
                    dest = (extract_dir / rel).resolve()
                    dest.relative_to(extract_dir.resolve())
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info, "r") as src, dest.open("wb") as dst:
                        shutil.copyfileobj(src, dst)

            manifest_path = self._find_first(extract_dir, ("theme.json", "manifest.json"))
            raw: dict[str, Any] = {}
            if manifest_path is not None:
                raw = json.loads(manifest_path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    raise ValueError("主题清单 JSON 顶层必须是对象")
                base_dir = manifest_path.parent
            else:
                base_dir = extract_dir

            css_shared = self._read_optional_text(base_dir / "theme.css")
            css_light = self._read_optional_text(base_dir / "light.css")
            css_dark = self._read_optional_text(base_dir / "dark.css")

            if not manifest_path and not any((css_shared, css_light, css_dark)):
                any_css = sorted(extract_dir.rglob("*.css"))
                if not any_css:
                    raise ValueError("压缩包中未找到 theme.json、manifest.json 或 .css 文件")
                css_shared = any_css[0].read_text(encoding="utf-8")

            if css_shared and not raw.get("css"):
                raw["css"] = css_shared
            modes = raw.setdefault("modes", {})
            if isinstance(modes, dict):
                if css_light:
                    light = modes.setdefault("light", {})
                    if isinstance(light, dict) and not light.get("css"):
                        light["css"] = css_light
                if css_dark:
                    dark = modes.setdefault("dark", {})
                    if isinstance(dark, dict) and not dark.get("css"):
                        dark["css"] = css_dark

            return _normalize_theme_payload(
                raw,
                fallback_id=path.stem,
                fallback_name=path.stem,
                builtin=False,
                base_dir=base_dir,
            )
        finally:
            shutil.rmtree(extract_dir, ignore_errors=True)

    @staticmethod
    def _find_first(root: Path, names: tuple[str, ...]) -> Path | None:
        for name in names:
            direct = root / name
            if direct.is_file():
                return direct
        for name in names:
            matches = sorted(root.rglob(name))
            if matches:
                return matches[0]
        return None

    @staticmethod
    def _read_optional_text(path: Path) -> str:
        if path.is_file():
            return path.read_text(encoding="utf-8")
        return ""

    def delete_theme(self, theme_id: str) -> bool:
        target = str(theme_id or "").strip().lower()
        if not target or target in _PROTECTED_IDS:
            raise ValueError("内置主题不可删除")
        path = self._user_theme_path(target)
        if not path.is_file():
            return False
        path.unlink()
        return True
