# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import numpy as np
import pytest

from freeocs.sdk import ProviderError
from packages.src.tts_kokoclone.backend.main import KokoCloneTTS
from packages.src.tts_kokoclone.backend.vocos_compat import cosine, ensure_scipy_signal


class Settings:
    def __init__(self, values):
        self.values = values

    def get(self, key, default=None):
        return self.values.get(key, default)


def make_api(tmp_path: Path, project: Path, reference: Path):
    return SimpleNamespace(
        data_dir=tmp_path / "data",
        settings=Settings(
            {
                "engine": "external",
                "project_dir": str(project),
                "python_path": sys.executable,
                "reference_audio": str(reference),
                "language": "en",
                "timeout": 30,
            }
        ),
    )


def test_kokoclone_generates_wav(tmp_path: Path) -> None:
    project = tmp_path / "kokoclone"
    (project / "core").mkdir(parents=True)
    (project / "core" / "__init__.py").write_text("", encoding="utf-8")
    (project / "core" / "cloner.py").write_text(
        "import wave\n"
        "class KokoClone:\n"
        "    def generate(self, text, lang, reference_audio, output_path):\n"
        "        with wave.open(output_path, 'wb') as wav:\n"
        "            wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(16000)\n"
        "            wav.writeframes(b'\\x00\\x00' * 1600)\n",
        encoding="utf-8",
    )
    reference = tmp_path / "reference.wav"
    reference.write_bytes(b"RIFF" + b"\x00" * 100)
    api = make_api(tmp_path, project, reference)
    result = KokoCloneTTS(api).synthesize("Hello")
    assert result.mime == "audio/wav"
    assert result.ext == "wav"
    assert result.data.startswith(b"RIFF")
    assert len(result.data) > 44


def test_models_root_uses_global_data_dir(tmp_path: Path) -> None:
    data = tmp_path / "data"
    package_data = data / "package-data" / "tts_kokoclone"
    package_data.mkdir(parents=True)
    models = data / "models"
    for relative in (
        "kokoclone/model/kokoro.onnx",
        "kokoclone/voice/voices-v1.0.bin",
        "kanade/config.yaml",
        "kanade/model.safetensors",
    ):
        target = models / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"x")

    api = SimpleNamespace(data_dir=package_data, settings=Settings({}))
    assert KokoCloneTTS(api)._models_root() == models


def test_kokoclone_uses_selected_models(tmp_path: Path) -> None:
    project = tmp_path / "kokoclone"
    (project / "core").mkdir(parents=True)
    (project / "core" / "__init__.py").write_text("", encoding="utf-8")
    (project / "core" / "cloner.py").write_text(
        "import wave\n"
        "class KokoClone:\n"
        "    def generate(self, text, lang, reference_audio, output_path):\n"
        "        with wave.open(output_path, 'wb') as wav:\n"
        "            wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(16000)\n"
        "            wav.writeframes(b'\\x00\\x00' * 800)\n",
        encoding="utf-8",
    )
    # Fake torch / kanade / vocos modules so the external runner path can be
    # exercised without multi-GB ML dependencies.
    (project / "torch.py").write_text(
        "class _D:\n"
        "    def __init__(self, name): self.name=name\n"
        "    def __str__(self): return self.name\n"
        "class cuda:\n"
        "    @staticmethod\n"
        "    def is_available(): return False\n"
        "def device(name): return _D(name)\n",
        encoding="utf-8",
    )
    (project / "kanade_tokenizer.py").write_text(
        "class _C:\n"
        "    vocoder_name='vocos'; sample_rate=24000\n"
        "class _M:\n"
        "    config=_C()\n"
        "    def to(self, device): return self\n"
        "    def eval(self): return self\n"
        "class KanadeModel:\n"
        "    @classmethod\n"
        "    def from_pretrained(cls, **kwargs): return _M()\n"
        "class _V:\n"
        "    def to(self, device): return self\n"
        "    def eval(self): return self\n"
        "def load_vocoder(name): return _V()\n",
        encoding="utf-8",
    )
    reference = tmp_path / "reference.wav"
    reference.write_bytes(b"RIFF" + b"\x00" * 100)
    models = {}
    for key, name in [
        ("kokoro_model", "kokoro.onnx"),
        ("voices_file", "voices.bin"),
        ("kanade_config", "config.yaml"),
        ("kanade_weights", "model.safetensors"),
    ]:
        path = tmp_path / name
        path.write_bytes(b"fake")
        models[key] = str(path)
    api = make_api(tmp_path, project, reference)
    api.settings.values.update(models)
    result = KokoCloneTTS(api).synthesize("Hello")
    assert result.data.startswith(b"RIFF")
    assert len(result.data) > 44


def make_external_project(tmp_path: Path) -> Path:
    project = tmp_path / "kokoclone"
    (project / "core").mkdir(parents=True)
    (project / "core" / "__init__.py").write_text("", encoding="utf-8")
    (project / "core" / "cloner.py").write_text(
        "import wave\n"
        "class KokoClone:\n"
        "    def generate(self, text, lang, reference_audio, output_path):\n"
        "        with wave.open(output_path, 'wb') as wav:\n"
        "            wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(16000)\n"
        "            wav.writeframes(b'\\x00\\x00' * 160)\n",
        encoding="utf-8",
    )
    reference = tmp_path / "reference.wav"
    reference.write_bytes(b"RIFF" + b"\x00" * 100)
    return project


def test_kokoclone_has_no_text_limit_by_default(tmp_path: Path) -> None:
    project = make_external_project(tmp_path)
    api = make_api(tmp_path, project, tmp_path / "reference.wav")

    assert api.settings.values.get("max_chars") is None
    result = KokoCloneTTS(api).synthesize("长文本" * 3000)
    assert result.data.startswith(b"RIFF")


def test_kokoclone_respects_configured_text_limit(tmp_path: Path) -> None:
    project = make_external_project(tmp_path)
    api = make_api(tmp_path, project, tmp_path / "reference.wav")
    api.settings.values["max_chars"] = 5

    with pytest.raises(ProviderError, match="单次合成上限"):
        KokoCloneTTS(api).synthesize("超过五个字符的文本")


def test_kokoclone_uses_bundled_moss_reference(tmp_path: Path) -> None:
    project = make_external_project(tmp_path)
    api = make_api(tmp_path, project, tmp_path / "missing.wav")
    result = KokoCloneTTS(api).synthesize("Hello")
    assert result.data.startswith(b"RIFF")


# -- Vocos vocoder resolution ---------------------------------------------
def write_models(
    root: Path,
    *,
    kokoro: bool = True,
    kanade: bool = True,
    vocoder: bool = False,
    wavlm: bool = False,
    zh: bool = False,
    zh_vocab: dict | None = None,
) -> None:
    files: list[str] = []
    if kokoro:
        files += ["kokoclone/model/kokoro.onnx", "kokoclone/voice/voices-v1.0.bin"]
    if zh:
        files += [
            "kokoclone/model/kokoro-v1.1-zh.onnx",
            "kokoclone/voice/voices-v1.1-zh.bin",
            "kokoclone/model/config-v1.1-zh.json",
        ]
    if kanade:
        files += ["kanade/config.yaml", "kanade/model.safetensors"]
    if vocoder:
        files += ["vocoder/config.yaml", "vocoder/pytorch_model.bin"]
    if wavlm:
        files += ["torch/hub/checkpoints/wavlm_base_plus.pth"]
    for relative in files:
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"x")
    if zh:
        (root / "kokoclone/model/config-v1.1-zh.json").write_text(
            json.dumps(zh_vocab if zh_vocab is not None else {"vocab": {"a": 1}}),
            encoding="utf-8",
        )


def test_vocoder_root_finds_package_data_models(tmp_path: Path) -> None:
    data = tmp_path / "data"
    package_data = data / "package-data" / "tts_kokoclone"
    package_data.mkdir(parents=True)
    write_models(data / "models")
    bundled = package_data / "models"
    write_models(bundled, kokoro=False, kanade=False, vocoder=True)

    api = SimpleNamespace(data_dir=package_data, settings=Settings({}))
    assert KokoCloneTTS(api)._vocoder_root() == bundled / "vocoder"


def test_apply_local_model_defaults_finds_vocoder_in_other_root(tmp_path: Path) -> None:
    data = tmp_path / "data"
    package_data = data / "package-data" / "tts_kokoclone"
    package_data.mkdir(parents=True)
    models = data / "models"
    write_models(models)
    bundled = package_data / "models"
    write_models(bundled, kokoro=False, kanade=False, vocoder=True)

    api = SimpleNamespace(data_dir=package_data, settings=Settings({"language": "en"}))
    provider = KokoCloneTTS(api)
    settings = provider._settings()
    provider._apply_local_model_defaults(settings)

    assert settings["kanade_config"] == str(models / "kanade" / "config.yaml")
    assert settings["vocoder_dir"] == str(bundled / "vocoder")


def test_apply_local_model_defaults_uses_zh_vocab_table(tmp_path: Path) -> None:
    data = tmp_path / "data"
    package_data = data / "package-data" / "tts_kokoclone"
    package_data.mkdir(parents=True)
    models = data / "models"
    write_models(models, zh=True)

    api = SimpleNamespace(data_dir=package_data, settings=Settings({"language": "zh"}))
    provider = KokoCloneTTS(api)
    settings = provider._settings()
    provider._apply_local_model_defaults(settings)

    assert settings["kokoro_model"] == str(models / "kokoclone" / "model" / "kokoro-v1.1-zh.onnx")
    assert settings["vocab_config"] == str(
        models / "kokoclone" / "model" / "config-v1.1-zh.json"
    )


def test_apply_local_model_defaults_skips_vocabless_config(tmp_path: Path) -> None:
    data = tmp_path / "data"
    package_data = data / "package-data" / "tts_kokoclone"
    package_data.mkdir(parents=True)
    models = data / "models"
    write_models(models, zh=True, zh_vocab={"model_type": "style_text_to_speech_2"})

    api = SimpleNamespace(data_dir=package_data, settings=Settings({"language": "zh"}))
    provider = KokoCloneTTS(api)
    settings = provider._settings()
    provider._apply_local_model_defaults(settings)

    # kokoro_onnx would raise KeyError('vocab') for such a file.
    assert settings["vocab_config"] == ""


def test_apply_local_model_defaults_finds_wavlm_in_other_root(tmp_path: Path) -> None:
    data = tmp_path / "data"
    package_data = data / "package-data" / "tts_kokoclone"
    package_data.mkdir(parents=True)
    models = data / "models"
    write_models(models)
    bundled = package_data / "models"
    write_models(bundled, kokoro=False, kanade=False, wavlm=True)

    api = SimpleNamespace(data_dir=package_data, settings=Settings({"language": "en"}))
    provider = KokoCloneTTS(api)
    settings = provider._settings()
    provider._apply_local_model_defaults(settings)

    assert settings["torch_home"] == str(bundled / "torch")


def test_apply_local_model_defaults_honours_requested_language(tmp_path: Path) -> None:
    data = tmp_path / "data"
    package_data = data / "package-data" / "tts_kokoclone"
    package_data.mkdir(parents=True)
    models = data / "models"
    write_models(models, zh=True)

    api = SimpleNamespace(data_dir=package_data, settings=Settings({"language": "en"}))
    provider = KokoCloneTTS(api)
    settings = provider._settings()
    # A Chinese line must use the Chinese Kokoro model even though the stored
    # language preference is English.
    provider._apply_local_model_defaults(settings, "zh")

    assert settings["kokoro_model"] == str(models / "kokoclone" / "model" / "kokoro-v1.1-zh.onnx")
    assert settings["voices_file"] == str(models / "kokoclone" / "voice" / "voices-v1.1-zh.bin")
    assert settings["vocab_config"] == str(
        models / "kokoclone" / "model" / "config-v1.1-zh.json"
    )


def test_ensure_vocoder_cache_falls_back_to_mirror(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import huggingface_hub

    package_data = tmp_path / "package-data" / "tts_kokoclone"
    package_data.mkdir(parents=True)
    calls: list[tuple[str, str]] = []

    def fake_download(*, repo_id, filename, local_dir, endpoint, **_kwargs):
        calls.append((endpoint, filename))
        if endpoint == "https://huggingface.co":
            raise OSError("hub unreachable")
        target = Path(local_dir) / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"vocos")
        return str(target)

    monkeypatch.setattr(huggingface_hub, "hf_hub_download", fake_download)
    api = SimpleNamespace(data_dir=package_data, settings=Settings({}))
    cache = KokoCloneTTS(api)._ensure_vocoder_cache()

    assert cache == package_data / "vocoder"
    for name in ("config.yaml", "pytorch_model.bin"):
        assert (cache / name).read_bytes() == b"vocos"
    assert [endpoint for endpoint, _ in calls][0] == "https://huggingface.co"
    assert "https://hf-mirror.com" in {endpoint for endpoint, _ in calls}


def test_load_vocoder_prefers_local_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = tmp_path / "vocoder"
    directory.mkdir()
    for name in ("config.yaml", "pytorch_model.bin"):
        (directory / name).write_bytes(b"x")

    api = SimpleNamespace(data_dir=tmp_path / "data", settings=Settings({}))
    provider = KokoCloneTTS(api)
    sentinel = object()
    monkeypatch.setattr(KokoCloneTTS, "_vocoder_from_dir", staticmethod(lambda path: sentinel))

    def fail_hub(name: str = "vocos"):
        raise AssertionError("bundled vocoder must not trigger a Hub download")

    monkeypatch.setattr(KokoCloneTTS, "_load_vocoder_from_hub", staticmethod(fail_hub))
    assert provider._load_vocoder({"vocoder_dir": str(directory)}) is sentinel


def test_load_vocoder_reports_missing_weights(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = ModuleType("kanade_tokenizer")

    def boom(name: str):
        raise RuntimeError("cannot download vocos")

    fake.load_vocoder = boom  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "kanade_tokenizer", fake)
    monkeypatch.setattr(KokoCloneTTS, "_ensure_vocoder_cache", lambda self: None)

    api = SimpleNamespace(data_dir=tmp_path / "data", settings=Settings({}))
    with pytest.raises(ProviderError, match="声码器"):
        KokoCloneTTS(api)._load_vocoder({"vocoder_dir": ""})


def test_chinese_phonemizer_dependencies_importable() -> None:
    # misaki's Chinese path imports these lazily; a packaged app missing them
    # can only speak English even though the Chinese Kokoro model is installed.
    for module in ("pypinyin", "ordered_set", "cn2an", "jieba"):
        importlib.import_module(module)


# -- scipy shim (packaged builds exclude the real scipy) -------------------
def test_cosine_window_matches_scipy() -> None:
    windows = pytest.importorskip("scipy.signal.windows")
    for length in (0, 1, 2, 5, 256):
        assert np.allclose(cosine(length), windows.cosine(length)), length


def test_scipy_shim_supplies_signal_cosine() -> None:
    saved = {name: sys.modules.get(name) for name in ("scipy", "scipy.signal")}
    try:
        sys.modules.pop("scipy", None)
        sys.modules.pop("scipy.signal", None)

        assert ensure_scipy_signal(force=True) is True
        stub = sys.modules["scipy.signal"]
        assert np.allclose(stub.cosine(8), cosine(8))
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


