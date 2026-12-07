# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Shared names and helpers for the Windows installer / offline packs."""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

APP_NAME = "llmFWL"
APP_ID = "{{8F1D3C7A-5B2E-4A6D-9C1F-7E3A2B6D4C90}}"

# Model directories shipped in dist/llmFWL/models.
ASR_MODELS = ("faster-whisper-base",)
# WavLM (models/torch) is a hard dependency of Kanade TTS, so it belongs to TTS.
TTS_MODELS = ("kokoclone", "kanade", "vocoder", "torch")
ALL_MODELS = ASR_MODELS + TTS_MODELS

# pack variant -> (kind, model dirs)
PACK_VARIANTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "models-asr-tts": ("models", ALL_MODELS),
    "models-asr": ("models", ASR_MODELS),
    "models-tts": ("models", TTS_MODELS),
    "chromium": ("chromium", ()),
}

# setup variant -> model dirs + whether the wizard offers component checkboxes /
# an offline-pack import page.
SETUP_VARIANTS: dict[str, dict[str, object]] = {
    "models-asr-tts": {"models": ALL_MODELS, "components": False, "pack_page": False},
    "models-asr": {"models": ASR_MODELS, "components": False, "pack_page": False},
    "models-tts": {"models": TTS_MODELS, "components": False, "pack_page": False},
    "models-select": {"models": ALL_MODELS, "components": True, "pack_page": False},
    "models-none": {"models": (), "components": False, "pack_page": True},
}

DEFAULT_SETUPS = ("models-asr-tts", "models-select", "models-none")

_VERSION_RE = re.compile(r"^\d+(?:\.\d+){0,3}(?:-[0-9A-Za-z.-]+)?$")


def normalize_version(version: str) -> str:
    value = str(version or "").strip()
    if not _VERSION_RE.fullmatch(value):
        raise ValueError(f"版本号必须形如 1.0.0 或 1.0.0-beta.1：{value!r}")
    return value


def artifact_stem(
    kind: str,
    version: str,
    variant: str | None = None,
    platform: str | None = None,
) -> str:
    """``llmFWL-<kind>-<version>[-<variant>][-<platform>]``."""
    parts = [APP_NAME, kind, normalize_version(version)]
    if variant:
        parts.append(variant)
    if platform:
        parts.append(platform)
    return "-".join(parts)


def numeric_version(version: str) -> str:
    """Inno Setup ``VersionInfoVersion`` requires four numeric parts."""
    base = normalize_version(version).split("-", 1)[0]
    numbers = [int(part) for part in base.split(".")[:4]]
    while len(numbers) < 4:
        numbers.append(0)
    return ".".join(str(part) for part in numbers[:4])


def expand_setups(values: list[str] | tuple[str, ...] | None) -> list[str]:
    requested = list(values or [])
    if not requested or "all" in requested:
        return list(DEFAULT_SETUPS)
    result: list[str] = []
    for item in requested:
        if item not in SETUP_VARIANTS:
            raise ValueError(f"未知安装包变体：{item}")
        if item not in result:
            result.append(item)
    return result


def expand_packs(values: list[str] | tuple[str, ...] | None) -> list[str]:
    requested = list(values or [])
    if not requested or "all" in requested:
        return list(PACK_VARIANTS)
    result: list[str] = []
    for item in requested:
        if item not in PACK_VARIANTS:
            raise ValueError(f"未知离线包变体：{item}")
        if item not in result:
            result.append(item)
    return result


def find_iscc() -> Path | None:
    configured = os.environ.get("ISCC", "").strip()
    candidates = [
        Path(configured) if configured else None,
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Inno Setup 7" / "ISCC.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Inno Setup 7"
        / "ISCC.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 7" / "ISCC.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Inno Setup 6"
        / "ISCC.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
    ]
    for candidate in candidates:
        if candidate and candidate.is_file():
            return candidate
    found = shutil.which("ISCC")
    return Path(found) if found else None


def find_7z() -> Path | None:
    configured = os.environ.get("SEVEN_ZIP", "").strip()
    candidates = [
        Path(configured) if configured else None,
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "7-Zip" / "7z.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "7-Zip" / "7z.exe",
    ]
    for candidate in candidates:
        if candidate and candidate.is_file():
            return candidate
    found = shutil.which("7z")
    return Path(found) if found else None
