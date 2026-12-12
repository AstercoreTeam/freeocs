# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Platform-specific application paths.

All mutable state lives outside the source tree by default.  ``--portable``
switches the data root to ``<repo>/data`` so the app can run from a USB stick.
"""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from . import APP_NAME


def repo_root() -> Path:
    """Return the source checkout root (parent of the ``freeocs`` package)."""
    return Path(__file__).resolve().parent.parent


def app_root() -> Path:
    """Directory the app runs from: executable dir when frozen, repo otherwise."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return repo_root()


def _xdg(env: str, fallback: str) -> Path:
    value = os.environ.get(env, "").strip()
    return Path(value) if value else Path.home() / fallback


@dataclass(slots=True)
class AppPaths:
    repo: Path
    config_dir: Path
    data_dir: Path
    cache_dir: Path
    log_dir: Path
    packages_dir: Path
    builtin_cache_dir: Path
    package_data_dir: Path
    models_dir: Path
    audio_dir: Path
    extension_dir: Path
    web_dir: Path
    packages_src_dir: Path
    packages_dist_dir: Path
    extension_dist_dir: Path
    portable: bool = False

    @property
    def settings_file(self) -> Path:
        return self.config_dir / "settings.json"

    @property
    def registry_file(self) -> Path:
        return self.packages_dir / "registry.json"

    @property
    def log_file(self) -> Path:
        return self.log_dir / "llmFWL.log"

    @property
    def default_model_download_dir(self) -> Path:
        return self.data_dir / "models"

    def ensure(self) -> AppPaths:
        for path in (
            self.config_dir,
            self.data_dir,
            self.cache_dir,
            self.log_dir,
            self.packages_dir,
            self.builtin_cache_dir,
            self.package_data_dir,
            self.models_dir,
            self.audio_dir,
            self.extension_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)
        self._migrate_legacy_windows_config()
        return self

    def _migrate_legacy_windows_config(self) -> None:
        if self.portable or sys.platform != "win32" or self.settings_file.exists():
            return
        roaming = os.environ.get("APPDATA", "").strip()
        if not roaming:
            return
        legacy = Path(roaming) / APP_NAME / "settings.json"
        if legacy.is_file():
            try:
                shutil.copy2(legacy, self.settings_file)
            except OSError:
                pass

    def package_data(self, package_id: str) -> Path:
        path = self.package_data_dir / package_id
        path.mkdir(parents=True, exist_ok=True)
        return path


def ensure_writable(paths: AppPaths) -> bool:
    """Return True when the data/packages directories accept a test write.

    Microsoft Store (MSIX) Python can deny writes under the user profile even
    when ``mkdir`` appears to succeed, so probe with a real file.
    """
    probe = paths.data_dir / ".freeocs-write-test"
    try:
        paths.data_dir.mkdir(parents=True, exist_ok=True)
        paths.packages_dir.mkdir(parents=True, exist_ok=True)
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        try:
            probe.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def _resolve_models_dir(default_dir: Path, custom_dir: Path | str | None = None) -> Path:
    """Resolve models_dir: FREEOCS_MODELS_DIR env > custom_dir > default_dir."""
    env_val = os.environ.get("FREEOCS_MODELS_DIR", "").strip()
    if env_val:
        return Path(env_val).expanduser().resolve()
    if custom_dir is not None and str(custom_dir).strip():
        return Path(custom_dir).expanduser().resolve()
    return default_dir


def build_paths(
    *,
    portable: bool = False,
    repo: Path | None = None,
    portable_root: Path | None = None,
    models_dir: Path | str | None = None,
) -> AppPaths:
    root = (repo or repo_root()).resolve()
    install_root = Path(portable_root).resolve() if portable_root else (
        root if repo is not None else app_root()
    )
    resolved_models_dir = _resolve_models_dir(install_root / "models", models_dir)
    if portable:
        base = portable_root or (repo if repo is not None else app_root())
        data_root = Path(base).resolve() / "data"
        ota_root = data_root / "ota-root"
        return AppPaths(
            repo=root,
            config_dir=data_root / "config",
            data_dir=data_root,
            cache_dir=data_root / "cache",
            log_dir=data_root / "logs",
            packages_dir=data_root / "packages",
            builtin_cache_dir=data_root / "builtin",
            package_data_dir=data_root / "package-data",
            models_dir=resolved_models_dir,
            audio_dir=data_root / "audio",
            extension_dir=data_root / "extension",
            web_dir=ota_root / "web" if (ota_root / "web").is_dir() else root / "web",
            packages_src_dir=root / "packages" / "src",
            packages_dist_dir=(
                ota_root / "packages" / "dist"
                if (ota_root / "packages" / "dist").is_dir()
                else root / "packages" / "dist"
            ),
            extension_dist_dir=(
                ota_root / "extension" / "dist"
                if (ota_root / "extension" / "dist").is_dir()
                else root / "extension" / "dist"
            ),
            portable=True,
        )

    if sys.platform == "win32":
        data = (
            Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
            / APP_NAME
        )
        config = data / "config"
        cache = data / "cache"
        public_extension_dir = data / "extensions"
    elif sys.platform == "darwin":
        base = Path.home() / "Library"
        config = base / "Application Support" / APP_NAME
        data = base / "Application Support" / APP_NAME
        cache = base / "Caches" / APP_NAME
        # Keep the extension outside XDG hidden directories: snap-packaged Firefox
        # cannot read hidden paths such as ~/.local/share via its home interface.
        public_extension_dir = Path.home() / "llmFWL" / "extensions"
    else:
        config = _xdg("XDG_CONFIG_HOME", ".config") / APP_NAME
        data = _xdg("XDG_DATA_HOME", ".local/share") / APP_NAME
        cache = _xdg("XDG_CACHE_HOME", ".cache") / APP_NAME
        public_extension_dir = Path.home() / "llmFWL" / "extensions"

    ota_root = data / "ota-root"
    return AppPaths(
        repo=root,
        config_dir=config,
        data_dir=data,
        cache_dir=cache,
        log_dir=data / "logs",
        packages_dir=data / "packages",
        builtin_cache_dir=data / "builtin",
        package_data_dir=data / "package-data",
        models_dir=resolved_models_dir,
        audio_dir=data / "audio",
        extension_dir=public_extension_dir,
        web_dir=ota_root / "web" if (ota_root / "web").is_dir() else root / "web",
        packages_src_dir=root / "packages" / "src",
        packages_dist_dir=(
            ota_root / "packages" / "dist"
            if (ota_root / "packages" / "dist").is_dir()
            else root / "packages" / "dist"
        ),
        extension_dist_dir=(
            ota_root / "extension" / "dist"
            if (ota_root / "extension" / "dist").is_dir()
            else root / "extension" / "dist"
        ),
        portable=False,
    )
