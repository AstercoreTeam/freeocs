# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Model downloads, Chromium download, and voice sample endpoints for UiApi."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import voice_samples


class MediaApiMixin:
    """Mixin providing model, Chromium, and voice-sample methods."""

    def get_model_download_catalog(self) -> dict[str, Any]:
        try:
            manager = self.app.model_downloads
            models = manager.catalog()
            for item in models:
                item["mirrors"] = manager.model_mirror_ids(item["id"])
            return self._ok(
                models=models,
                default_dir=str(manager.default_dir),
                download=manager.status(),
                mirrors=manager.mirror_options(),
                mirror=manager.mirror_preference,
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def check_model_installed(self, model_id: str) -> dict[str, Any]:
        """Report whether a catalog model's files already exist on disk.

        The home page uses this to label its "需要模型" chips.  Packaged builds
        ship models next to the executable (``models/`` and
        ``_internal/models``), so those roots count as installed too — not just
        the download directory.
        """
        try:
            from .model_inventory import bundled_model_roots

            manager = self.app.model_downloads
            wanted = str(model_id or "").strip()
            entry = next(
                (item for item in manager.catalog() if item["id"] == wanted), None
            )
            if entry is None:
                raise ValueError(f"未知模型：{wanted or '（空）'}")
            roots = [Path(manager.default_dir)]
            try:
                roots.extend(bundled_model_roots())
            except Exception:  # noqa: BLE001 - bundling is optional
                pass
            files = [str(item) for item in entry.get("files", [])]

            missing: list[str] = []
            located = ""
            for name in files:
                found = False
                for root in roots:
                    candidate = root / name
                    try:
                        if candidate.is_file() and candidate.stat().st_size > 0:
                            if not located:
                                located = str(root)
                            found = True
                            break
                    except OSError:
                        continue
                if not found:
                    missing.append(name)
            return self._ok(
                model_id=entry["id"],
                name=entry["name"],
                kind=entry.get("kind", "files"),
                installed=not missing and bool(files),
                missing=missing,
                file_count=len(files),
                directory=located or str(roots[0]),
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def start_model_download(
        self, model_id: str, target_dir: str, mirror: str = ""
    ) -> dict[str, Any]:
        try:
            return self._ok(
                download=self.app.model_downloads.start(
                    str(model_id), str(target_dir), str(mirror or "")
                )
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def set_model_mirror(self, mirror: str) -> dict[str, Any]:
        try:
            selected = self.app.model_downloads.set_mirror(str(mirror))
            return self._ok(mirror=selected)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def get_model_download_status(self) -> dict[str, Any]:
        try:
            return self._ok(download=self.app.model_downloads.status())
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def cancel_model_download(self) -> dict[str, Any]:
        try:
            return self._ok(download=self.app.model_downloads.cancel())
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def get_installed_models(self, target_dir: str = "") -> dict[str, Any]:
        try:
            from .model_inventory import describe_installations, resolve_model_dir

            manager = self.app.model_downloads
            root = resolve_model_dir(str(target_dir or ""), manager.default_dir)
            report = describe_installations(root)
            report["models_dir"] = str(root)
            return self._ok(**report)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    # -- Chromium (dev snapshot for automatic extension loading) -----------
    def start_chromium_download(self, revision: Any = None) -> dict[str, Any]:
        try:
            value: int | None = None
            if str(revision or "").strip():
                value = int(str(revision).strip())
            return self._ok(download=self.app.chromium.start(value))
        except (TypeError, ValueError) as exc:
            return self._fail(exc, "BAD_REVISION")
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def get_chromium_download_status(self) -> dict[str, Any]:
        try:
            return self._ok(download=self.app.chromium.status())
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    # -- voice samples -----------------------------------------------------
    def _voice_sample(self) -> dict[str, object]:
        values = self.app.settings.package_values("tts_kokoclone")
        return voice_samples.describe_sample(values.get("reference_audio", ""))

    def _voice_sample_root(self) -> Path:
        return self.app.paths.data_dir / "voice-samples"

    def _store_voice_sample(self, path: Path) -> dict[str, Any]:
        saved = self.save_settings("tts_kokoclone", {"reference_audio": str(path)})
        if not saved.get("ok"):
            return saved
        return self._ok(sample=voice_samples.describe_sample(path))

    def get_voice_sample(self) -> dict[str, Any]:
        try:
            return self._ok(sample=self._voice_sample())
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def import_voice_sample(self) -> dict[str, Any]:
        try:
            import webview

            chosen = self._choose(
                webview.OPEN_DIALOG,
                file_types=(
                    "音频文件 (*.wav;*.mp3;*.m4a;*.ogg;*.webm;*.flac)",
                    "所有文件 (*.*)",
                ),
            )
            if chosen.get("cancelled"):
                return self._ok(cancelled=True, sample=self._voice_sample())
            path = voice_samples.import_voice_sample(
                str(chosen["path"]),
                self._voice_sample_root(),
            )
            return self._store_voice_sample(path)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def save_voice_sample(self, extension: str, data_base64: str) -> dict[str, Any]:
        try:
            data = voice_samples.decode_base64(str(data_base64 or ""))
            path = voice_samples.save_voice_sample(
                data,
                str(extension or ""),
                self._voice_sample_root(),
            )
            return self._store_voice_sample(path)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def clear_voice_sample(self) -> dict[str, Any]:
        try:
            saved = self.save_settings("tts_kokoclone", {"reference_audio": ""})
            if not saved.get("ok"):
                return saved
            return self._ok(sample=voice_samples.describe_sample(""))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)
