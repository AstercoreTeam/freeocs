# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Local KokoClone TTS provider.

KokoClone keeps torch / Kokoro / Kanade in a separate environment.  llmFWL only
passes text, the reference voice sample and an output path to that environment,
so the main application stays lightweight.
"""

from __future__ import annotations

import gc
import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any
from urllib.error import URLError

from freeocs.sdk import AudioResult, PackageContext, ProviderError

from .vocos_compat import ensure_scipy_signal

logger = logging.getLogger("freeocs.tts_kokoclone")

# Vocos vocoder weights: KokoClone synthesizes a mel spectrogram and Vocos turns
# it back into audio.  Without them `kanade_tokenizer.load_vocoder` downloads
# from huggingface.co on the first synthesis, which fails on offline machines.
VOCOS_REPO = "charactr/vocos-mel-24khz"
VOCOS_FILES = ("config.yaml", "pytorch_model.bin")
HF_ENDPOINTS = ("https://huggingface.co", "https://hf-mirror.com", "https://hf-mirror.net")


def _hf_endpoints() -> tuple[str, ...]:
    """HF endpoints to try, honouring an explicit ``HF_ENDPOINT``."""
    configured = os.environ.get("HF_ENDPOINT", "").strip()
    if configured:
        return (configured,)
    return HF_ENDPOINTS



class KokoCloneTTS:
    def __init__(self, api: PackageContext) -> None:
        self.api = api
        self._cloner = None
        self._cloner_key: tuple[str, ...] = ()
        self._synth_count = 0

    def _settings(self) -> dict[str, Any]:
        get = self.api.settings.get
        return {
            "engine": str(get("engine", "internal") or "internal").strip().lower(),
            "project_dir": str(get("project_dir", "") or "").strip(),
            "python_path": str(get("python_path", "") or "").strip(),
            "reference_audio": str(get("reference_audio", "") or "").strip(),
            "kokoro_model": str(get("kokoro_model", "") or "").strip(),
            "voices_file": str(get("voices_file", "") or "").strip(),
            "kanade_config": str(get("kanade_config", "") or "").strip(),
            "kanade_weights": str(get("kanade_weights", "") or "").strip(),
            "vocoder_dir": str(get("vocoder_dir", "") or "").strip(),
            "vocab_config": str(get("vocab_config", "") or "").strip(),
            "language": str(get("language", "en") or "en").strip().lower(),
            "max_chars": int(get("max_chars", 0) or 0),
            "timeout": float(get("timeout", 600) or 600),
            "torch_home": "",
        }

    def _python(self, settings: dict[str, Any], project: Path) -> str:
        configured = settings["python_path"]
        if configured:
            return configured
        candidates = [
            project / ".venv" / "bin" / "python",
            project / ".venv" / "Scripts" / "python.exe",
        ]
        for candidate in candidates:
            # The bundled KokoClone checkout may contain a Windows-only venv;
            # never try to execute its python.exe on Linux.
            if candidate.name.lower() == "python.exe" and sys.platform != "win32":
                continue
            if candidate.is_file():
                return str(candidate)
        return sys.executable

    @staticmethod
    def _kokoro_files(root: Path, language: str | None = None) -> tuple[Path, Path, Path] | None:
        """Support the downloaded layout and the KokoClone checkout layout."""
        en = (
            root / "kokoclone" / "model" / "kokoro.onnx",
            root / "kokoclone" / "voice" / "voices-v1.0.bin",
            root / "kokoclone" / "model" / "config.json",
        )
        zh = (
            root / "kokoclone" / "model" / "kokoro-v1.1-zh.onnx",
            root / "kokoclone" / "voice" / "voices-v1.1-zh.bin",
            root / "kokoclone" / "model" / "config-v1.1-zh.json",
        )
        legacy = (
            root / "kokoro" / "kokoro.onnx",
            root / "kokoro" / "voices-v1.0.bin",
            root / "kokoro" / "config.json",
        )
        if language in {"zh", "ja"}:
            candidates = (zh, en, legacy)
        else:
            candidates = (en, zh, legacy)
        for model, voices, vocab in candidates:
            if model.is_file() and voices.is_file():
                return model, voices, vocab if vocab.is_file() else Path()
        return None

    @staticmethod
    def _has_vocab(path: Path) -> bool:
        """True when *path* is a Kokoro config that actually carries a vocab."""
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return isinstance(data, dict) and "vocab" in data

    def _model_roots(self) -> list[Path]:
        """Candidate model roots, most specific first.

        ``api.data_dir`` is the package data dir (<data>/package-data/<id>); the
        model downloader writes to the global <data>/models.  Packaged builds
        keep their models next to the executable (``models/``), and an editable
        checkout keeps them in ``<repo>/models``.
        """
        package_data = Path(self.api.data_dir)
        global_data = package_data.parent.parent
        candidates: list[Path] = [global_data / "models", package_data / "models"]
        here = Path(__file__).resolve()
        for parent in here.parents:
            candidates.append(parent / "models")
        # Resolve relative to the program entry (main.py / frozen executable),
        # never the current working directory.
        entry = Path(sys.argv[0]).resolve() if sys.argv else None
        if entry is not None and entry.name != "main.py" and not getattr(sys, "frozen", False):
            entry = None
        if entry is not None:
            candidates.append(entry.parent / "models")
        executable = Path(sys.executable).resolve()
        candidates.extend(
            [executable.parent / "models", executable.parent / "_internal" / "models"]
        )
        roots: list[Path] = []
        seen: set[Path] = set()
        for candidate in candidates:
            try:
                resolved = candidate.resolve()
            except OSError:
                continue
            if resolved in seen:
                continue
            seen.add(resolved)
            roots.append(resolved)
        return roots

    def _models_root(self) -> Path | None:
        for candidate in self._model_roots():
            if (
                self._kokoro_files(candidate) is not None
                and (candidate / "kanade" / "config.yaml").is_file()
                and (candidate / "kanade" / "model.safetensors").is_file()
            ):
                return candidate
        return None

    def _vocoder_root(self) -> Path | None:
        """Locate a bundled Vocos vocoder directory (``<models>/vocoder``)."""
        for candidate in self._model_roots():
            directory = candidate / "vocoder"
            if all((directory / name).is_file() for name in VOCOS_FILES):
                return directory
        return None

    def _apply_local_model_defaults(
        self, settings: dict[str, Any], language: str | None = None
    ) -> None:
        # External mode deliberately uses the selected external project.
        if settings.get("engine") == "external":
            return
        lang = str(language or settings.get("language") or "en").strip().lower() or "en"
        root = self._models_root()
        if root is not None:
            kokoro = self._kokoro_files(root, lang)
            defaults: dict[str, Path] = {
                "kanade_config": root / "kanade" / "config.yaml",
                "kanade_weights": root / "kanade" / "model.safetensors",
            }
            if kokoro is not None:
                defaults["kokoro_model"] = kokoro[0]
                defaults["voices_file"] = kokoro[1]
                # Only a real vocab table is usable; model/config.json in the
                # Kokoro export carries no `vocab` key and would make
                # kokoro_onnx raise KeyError('vocab').
                if kokoro[2].is_file() and self._has_vocab(kokoro[2]):
                    defaults["vocab_config"] = kokoro[2]
            for key, path in defaults.items():
                if not settings[key] and path.is_file():
                    settings[key] = str(path)
        # WavLM (Kanade's SSL features) may live in another root too; without
        # it torchaudio downloads ~360 MB from download.pytorch.org at runtime,
        # which fails on offline machines.
        if not settings["torch_home"]:
            for candidate in self._model_roots():
                torch_root = candidate / "torch"
                if (torch_root / "hub" / "checkpoints" / "wavlm_base_plus.pth").is_file():
                    settings["torch_home"] = str(torch_root)
                    break
        # The vocoder may live in a different root than Kokoro/Kanade (for
        # example the dev checkout ships <repo>/models while downloads go to
        # <data>/models), so look it up independently.
        if not settings["vocoder_dir"]:
            vocoder = self._vocoder_root()
            if vocoder is not None:
                settings["vocoder_dir"] = str(vocoder)

    def _cache_path(self, text: str, settings: dict[str, Any], lang: str) -> Path | None:
        try:
            payload = json.dumps(
                {
                    "text": text,
                    "lang": lang,
                    "engine": settings.get("engine"),
                    "model": settings.get("kokoro_model"),
                    "voices": settings.get("voices_file"),
                    "kanade_config": settings.get("kanade_config"),
                    "kanade_weights": settings.get("kanade_weights"),
                    "reference": settings.get("reference_audio"),
                },
                ensure_ascii=False,
                sort_keys=True,
            )
        except (TypeError, ValueError):
            return None
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:40]
        return self.api.data_dir / "tts" / "cache" / f"{digest}.wav"

    def _store_cache(self, cache_path: Path | None, result: AudioResult) -> AudioResult:
        if cache_path is None or not result.data:
            return result
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = cache_path.with_suffix(".tmp")
            temporary.write_bytes(result.data)
            os.replace(temporary, cache_path)
        except OSError:
            pass
        return result

    def _ensure_wav(self, reference: Path) -> Path:
        """KokoClone's loaders only understand wav/flac; convert webm/m4a first."""
        if reference.suffix.lower() in {".wav", ".flac"}:
            return reference
        cache_dir = self.api.data_dir / "tts"
        cache_dir.mkdir(parents=True, exist_ok=True)
        cached = cache_dir / f"reference-{reference.stem}.wav"
        if cached.is_file() and cached.stat().st_mtime >= reference.stat().st_mtime:
            return cached
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            try:
                import imageio_ffmpeg

                ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
            except Exception as exc:  # noqa: BLE001
                raise ProviderError(
                    "参考音频不是 WAV，且找不到 ffmpeg 进行转换",
                    provider="tts_kokoclone",
                ) from exc
        completed = subprocess.run(
            [
                ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(reference), "-vn", "-ac", "1", "-ar", "24000", str(cached),
            ],
            capture_output=True,
            timeout=120,
            check=False,
        )
        if not cached.is_file() or cached.stat().st_size <= 44:
            detail = (completed.stderr or b"").decode("utf-8", "replace")[-300:]
            raise ProviderError(
                f"参考音频转换失败：{detail or reference}",
                provider="tts_kokoclone",
            )
        return cached

    def synthesize(
        self,
        text: str,
        *,
        voice: str | None = None,
        language: str | None = None,
        output_format: str = "wav",
    ) -> AudioResult:
        text = (text or "").strip()
        if not text:
            raise ProviderError("TTS 文本为空", provider="tts_kokoclone")
        settings = self._settings()
        # Defaults follow the requested language so a Chinese sentence is read
        # by the Chinese Kokoro model even when the stored language is "en".
        self._apply_local_model_defaults(settings, language)
        if settings["engine"] != "external":
            model_path = Path(str(settings["kokoro_model"] or ""))
            if not model_path.is_file():
                raise ProviderError(
                    "未找到 Kokoro 模型：请先在“模型下载”页下载 kokoro-en 或 kokoro-zh",
                    provider="tts_kokoclone",
                )
            requested = str(language or settings["language"] or "en")
            if requested not in {"zh", "ja"} and "zh" in model_path.name:
                raise ProviderError(
                    "当前只有中文 Kokoro 模型，英文语音请先下载 kokoro-en",
                    provider="tts_kokoclone",
                )
        max_chars = settings["max_chars"]
        if max_chars > 0 and len(text) > max_chars:
            raise ProviderError(
                f"TTS 文本超过单次合成上限（{max_chars} 字符）；可在插件设置中调整或设为 0 取消限制。",
                provider="tts_kokoclone",
            )
        reference = (
            Path(settings["reference_audio"]).expanduser() if settings["reference_audio"] else None
        )
        if reference is None or not reference.is_file():
            # Samples are taken from the MOSS-TTS-Nano examples.
            sample_name = "reference_zh_1.wav" if (language or settings["language"]) == "zh" else "reference_en_2.wav"
            bundled = Path(__file__).resolve().parent / "assets" / sample_name
            if bundled.is_file():
                reference = bundled
        if reference is None or not reference.is_file():
            raise ProviderError(
                "未配置用于克隆的参考音频；请到设置 → 克隆语音选择一段 3-10 秒人声。",
                provider="tts_kokoclone",
            )
        reference = self._ensure_wav(reference)
        lang = (language or settings["language"] or "en").lower()
        cache_path = self._cache_path(text, settings, lang)
        if cache_path is not None and cache_path.is_file() and cache_path.stat().st_size > 44:
            self.api.log("info", "TTS 命中缓存，跳过重新合成")
            return AudioResult(data=cache_path.read_bytes(), mime="audio/wav", ext="wav")
        if lang not in {"en", "zh", "ja", "fr", "hi", "it", "pt", "es"}:
            lang = "en"

        model_keys = ["kokoro_model", "voices_file", "kanade_config", "kanade_weights"]
        selected_models = [key for key in model_keys if settings[key]]
        if selected_models and len(selected_models) != len(model_keys):
            raise ProviderError(
                "选择本地模型时，请同时选择 Kokoro ONNX、voices、Kanade config 和 Kanade 权重四个文件。",
                provider="tts_kokoclone",
            )
        for key in selected_models:
            if not Path(settings[key]).expanduser().is_file():
                raise ProviderError(f"模型文件不存在：{settings[key]}", provider="tts_kokoclone")
        if settings["vocoder_dir"] and not Path(settings["vocoder_dir"]).expanduser().is_dir():
            raise ProviderError(
                f"Vocoder 目录不存在：{settings['vocoder_dir']}", provider="tts_kokoclone"
            )

        output_dir = self.api.data_dir / "tts"
        output_dir.mkdir(parents=True, exist_ok=True)
        token = uuid.uuid4().hex
        output_path = output_dir / f"kokoclone-{token}.wav"

        if selected_models and settings["engine"] != "external":
            return self._store_cache(
                cache_path,
                self._synthesize_internal(text, settings, reference, lang, output_path),
            )

        project = Path(settings["project_dir"]).expanduser() if settings["project_dir"] else None
        if project is None or not project.is_dir():
            raise ProviderError(
                "未找到 models/kokoro 与 models/kanade；请把模型放到程序目录的 models/ 下，或显式配置外部 KokoClone。",
                provider="tts_kokoclone",
            )
        if not (project / "core" / "cloner.py").is_file():
            raise ProviderError(
                f"KokoClone 目录无效（缺少 core/cloner.py）：{project}",
                provider="tts_kokoclone",
            )
        python = self._python(settings, project)
        if not Path(python).is_file():
            raise ProviderError(f"KokoClone Python 不存在：{python}", provider="tts_kokoclone")
        request_path = output_dir / f"kokoclone-{token}.json"
        request_path.write_text(
            json.dumps(
                {
                    "text": text,
                    "lang": lang,
                    "reference_audio": str(reference),
                    "output_path": str(output_path),
                    "use_external_models": bool(selected_models),
                    "kokoro_model": settings["kokoro_model"],
                    "voices_file": settings["voices_file"],
                    "kanade_config": settings["kanade_config"],
                    "kanade_weights": settings["kanade_weights"],
                    "vocoder_dir": settings["vocoder_dir"],
                    "vocab_config": settings["vocab_config"],
                    "project_dir": str(project),
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        runner = (
            "import json,os,sys\n"
            "from core.cloner import KokoClone\n"
            "request=json.load(open(sys.argv[1], encoding='utf-8'))\n"
            "if request.get('use_external_models'):\n"
            "    import torch\n"
            "    from kanade_tokenizer import KanadeModel, load_vocoder\n"
            "    cloner=KokoClone.__new__(KokoClone)\n"
            "    cloner.device=torch.device('cuda' if torch.cuda.is_available() else 'cpu')\n"
            "    cloner.hf_repo=''\n"
            "    cloner.kanade=KanadeModel.from_pretrained(\n"
            "        config_path=request['kanade_config'],\n"
            "        weights_path=request['kanade_weights']).to(cloner.device).eval()\n"
            "    if request.get('vocoder_dir'):\n"
            "        from vocos import Vocos\n"
            "        cloner.vocoder=Vocos.from_pretrained(request['vocoder_dir']).eval().to(cloner.device)\n"
            "    else:\n"
            "        cloner.vocoder=load_vocoder(cloner.kanade.config.vocoder_name).to(cloner.device)\n"
            "    cloner.sample_rate=cloner.kanade.config.sample_rate\n"
            "    cloner.kokoro_cache={}\n"
            "    def ensure_model(folder, filename):\n"
            "        if folder == 'model': return request['kokoro_model']\n"
            "        if folder == 'voice': return request['voices_file']\n"
            "        return os.path.join(request['project_dir'], folder, filename)\n"
            "    cloner._ensure_file=ensure_model\n"
            "    if request.get('vocab_config'):\n"
            "        cloner._get_vocab_config=lambda lang: request['vocab_config']\n"
            "else:\n"
            "    cloner=KokoClone()\n"
            "cloner.generate(request['text'], request['lang'], request['reference_audio'], request['output_path'])"
        )
        try:
            completed = subprocess.run(
                [python, "-c", runner, str(request_path)],
                cwd=str(project),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                timeout=settings["timeout"],
                check=False,
            )
            if (
                completed.returncode != 0
                or not output_path.is_file()
                or output_path.stat().st_size <= 44
            ):
                detail = (completed.stderr or completed.stdout or "未生成音频")[-1500:]
                raise ProviderError(
                    f"KokoClone 合成失败（退出码 {completed.returncode}）：{detail}",
                    provider="tts_kokoclone",
                )
            return self._store_cache(
                cache_path,
                AudioResult(data=output_path.read_bytes(), mime="audio/wav", ext="wav"),
            )
        except subprocess.TimeoutExpired as exc:
            raise ProviderError(
                f"KokoClone 合成超时（{settings['timeout']:.0f} 秒）",
                provider="tts_kokoclone",
                retryable=False,
            ) from exc
        except ProviderError:
            raise
        except OSError as exc:
            raise ProviderError(f"无法启动 KokoClone：{exc}", provider="tts_kokoclone") from exc
        finally:
            request_path.unlink(missing_ok=True)
            output_path.unlink(missing_ok=True)

    # -- vocoder -----------------------------------------------------------
    @staticmethod
    def _complete_vocoder(directory: Path) -> bool:
        return all(
            (directory / name).is_file() and (directory / name).stat().st_size > 0
            for name in VOCOS_FILES
        )

    def _vocoder_cache_dir(self) -> Path:
        return Path(self.api.data_dir) / "vocoder"

    def _ensure_vocoder_cache(self) -> Path | None:
        """Download Vocos weights into the package data dir, trying mirrors."""
        cache = self._vocoder_cache_dir()
        if self._complete_vocoder(cache):
            return cache
        try:
            from huggingface_hub import hf_hub_download
        except Exception as exc:  # noqa: BLE001 - optional dependency
            logger.warning("无法导入 huggingface_hub，跳过声码器下载：%s", exc)
            return None
        for endpoint in _hf_endpoints():
            try:
                cache.mkdir(parents=True, exist_ok=True)
                for filename in VOCOS_FILES:
                    hf_hub_download(
                        repo_id=VOCOS_REPO,
                        filename=filename,
                        local_dir=str(cache),
                        endpoint=endpoint,
                        # Fail fast on an unreachable official endpoint so the
                        # China mirrors are tried within a reasonable time.
                        etag_timeout=5,
                    )
            except Exception as exc:  # noqa: BLE001 - try the next mirror
                logger.warning("声码器下载失败（%s）：%s", endpoint, exc)
                continue
            if self._complete_vocoder(cache):
                logger.info("声码器已从 %s 下载到 %s", endpoint, cache)
                return cache
        return None

    @staticmethod
    def _vocoder_from_dir(directory: Path):
        """Load a local Vocos checkpoint (config.yaml + pytorch_model.bin)."""
        ensure_scipy_signal()
        import torch
        from vocos import Vocos
        from vocos.feature_extractors import EncodecFeatures

        directory = Path(directory)
        model = Vocos.from_hparams(str(directory / "config.yaml"))
        state = torch.load(
            directory / "pytorch_model.bin",
            map_location="cpu",
            weights_only=True,
        )
        if isinstance(model.feature_extractor, EncodecFeatures):
            state.update(
                {
                    "feature_extractor.encodec." + key: value
                    for key, value in model.feature_extractor.encodec.state_dict().items()
                }
            )
        model.load_state_dict(state)
        return model

    @staticmethod
    def _load_vocoder_from_hub(name: str = "vocos"):
        ensure_scipy_signal()
        try:
            from kanade_tokenizer import load_vocoder

            return load_vocoder(name)  # type: ignore[arg-type]
        except Exception as exc:  # noqa: BLE001 - network / missing weights
            raise ProviderError(
                "缺少语音合成声码器（Vocos）。请把 charactr/vocos-mel-24khz 的 "
                "config.yaml 和 pytorch_model.bin 放到 models/vocoder/，"
                "或检查网络与镜像后重试。",
                provider="tts_kokoclone",
            ) from exc

    def _load_vocoder(self, settings: dict[str, Any], name: str = "vocos"):
        """Return the vocoder, preferring local weights over a Hub download.

        Order: explicitly selected directory → bundled ``models/vocoder`` →
        downloaded cache → huggingface_hub (which may use the network).
        """
        requested = str(name or "vocos").strip() or "vocos"
        if requested == "vocos":
            directory = (
                Path(settings["vocoder_dir"]).expanduser()
                if settings["vocoder_dir"]
                else None
            )
            if directory is None or not (directory / "config.yaml").is_file():
                directory = self._ensure_vocoder_cache()
            if directory is not None and self._complete_vocoder(directory):
                return self._vocoder_from_dir(directory)
        return self._load_vocoder_from_hub(requested)

    def _prepare_jieba_cache(self) -> None:
        """Keep jieba's dictionary cache out of the program/working directory."""
        try:
            import jieba

            cache_dir = Path(self.api.data_dir) / "jieba"
            cache_dir.mkdir(parents=True, exist_ok=True)
            jieba.dt.tmp_dir = str(cache_dir)
            jieba.dt.cache_file = str(cache_dir / "jieba.cache")
        except Exception:  # noqa: BLE001 - cache location is best-effort
            pass

    def _synthesize_internal(
        self,
        text: str,
        settings: dict[str, Any],
        reference: Path,
        lang: str,
        output_path: Path,
    ) -> AudioResult:
        try:
            # KokoClone/Kokoro and phonemizer print IPA symbols.  On Windows
            # the frozen app has no UTF-8 console and a GBK stdout raises
            # "'gbk' codec can't encode ..." in the middle of synthesis.
            for stream in (sys.stdout, sys.stderr):
                try:
                    stream.reconfigure(encoding="utf-8", errors="replace")
                except Exception:
                    pass
            torch_home = settings.get("torch_home", "")
            if torch_home:
                os.environ["TORCH_HOME"] = torch_home
            key = (
                settings["kokoro_model"],
                settings["voices_file"],
                settings["kanade_config"],
                settings["kanade_weights"],
                settings["vocoder_dir"],
                settings["vocab_config"],
                settings["project_dir"],
            )
            if self._cloner is None or self._cloner_key != key:
                import torch
                from kanade_tokenizer import KanadeModel

                from .kokoclone_core.cloner import KokoClone

                cloner = KokoClone.__new__(KokoClone)
                cloner.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
                cloner.hf_repo = ""
                cloner.kanade = (
                    KanadeModel.from_pretrained(
                        config_path=settings["kanade_config"],
                        weights_path=settings["kanade_weights"],
                    )
                    .to(cloner.device)
                    .eval()
                )
                cloner.vocoder = (
                    self._load_vocoder(settings, cloner.kanade.config.vocoder_name)
                    .eval()
                    .to(cloner.device)
                )
                cloner.sample_rate = cloner.kanade.config.sample_rate
                cloner.kokoro_cache = {}

                def ensure_model(folder: str, filename: str) -> str:
                    if folder == "model":
                        return settings["kokoro_model"]
                    if folder == "voice":
                        return settings["voices_file"]
                    return str(Path(settings["project_dir"] or ".") / folder / filename)

                cloner._ensure_file = ensure_model
                # Always answer the vocab lookup ourselves: KokoClone's default
                # resolves model/config-v1.1-zh.json relative to the cwd and then
                # downloads it from the Hub, which fails on offline installs.
                vocab_config = str(settings["vocab_config"] or "")
                cloner._get_vocab_config = lambda _lang: vocab_config
                self._cloner = cloner
                self._cloner_key = key
            cloner = self._cloner
            if lang in {"zh", "ja"}:
                self._prepare_jieba_cache()
            cloner.generate(text, lang, str(reference), str(output_path))
            if not output_path.is_file() or output_path.stat().st_size <= 44:
                raise ProviderError("KokoClone 内置合成未生成有效 WAV", provider="tts_kokoclone")
            data = output_path.read_bytes()
            self._synth_count += 1
            # Torch/Kokoro can retain large temporary CPU buffers.  Recycle the
            # in-process model periodically so a 15-word page cannot exhaust
            # memory halfway through.
            if self._synth_count % 6 == 0:
                self._cloner = None
                self._cloner_key = ()
            gc.collect()
            return AudioResult(data=data, mime="audio/wav", ext="wav")
        except ProviderError:
            raise
        except URLError as exc:
            logger.exception("KokoClone 缺少 WavLM 权重（语言 %s）", lang)
            raise ProviderError(
                "语音合成缺少 WavLM 权重（wavlm_base_plus.pth，约 360 MB），"
                "且无法从 download.pytorch.org 下载。请把它放到 "
                "models/torch/hub/checkpoints/ 后重试。",
                provider="tts_kokoclone",
            ) from exc
        except Exception as exc:  # noqa: BLE001
            logger.exception("KokoClone 内置合成失败（语言 %s）", lang)
            raise ProviderError(f"KokoClone 内置合成失败：{exc}", provider="tts_kokoclone") from exc
        finally:
            output_path.unlink(missing_ok=True)

    def close(self) -> None:
        return None


def setup(api: PackageContext) -> None:
    api.provide("media.tts", KokoCloneTTS(api))
