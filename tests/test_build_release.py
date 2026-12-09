# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

from pathlib import Path

from scripts import build_release


def test_ensure_tts_runtime_models_copies_local_assets(
    tmp_path: Path, monkeypatch
) -> None:
    source = tmp_path / "models"
    (source / "vocoder").mkdir(parents=True)
    (source / "vocoder" / "config.yaml").write_text("cfg", encoding="utf-8")
    (source / "vocoder" / "pytorch_model.bin").write_bytes(b"vocoder")
    torch_home = tmp_path / "torch-home"
    (torch_home / "hub" / "checkpoints").mkdir(parents=True)
    (torch_home / "hub" / "checkpoints" / build_release.WAVLM_NAME).write_bytes(b"wavlm")
    monkeypatch.setenv("TORCH_HOME", str(torch_home))

    staging = tmp_path / "stage"
    added = build_release.ensure_tts_runtime_models(staging, [source])

    assert (staging / "vocoder" / "config.yaml").is_file()
    assert (staging / "vocoder" / "pytorch_model.bin").read_bytes() == b"vocoder"
    assert (
        staging / "torch" / "hub" / "checkpoints" / build_release.WAVLM_NAME
    ).read_bytes() == b"wavlm"
    assert len(added) == 2


def test_ensure_tts_runtime_models_keeps_existing_assets(
    tmp_path: Path, monkeypatch
) -> None:
    staging = tmp_path / "stage"
    (staging / "vocoder").mkdir(parents=True)
    (staging / "vocoder" / "pytorch_model.bin").write_bytes(b"keep")
    wavlm = staging / "torch" / "hub" / "checkpoints" / build_release.WAVLM_NAME
    wavlm.parent.mkdir(parents=True)
    wavlm.write_bytes(b"keep")
    monkeypatch.setenv("TORCH_HOME", str(tmp_path / "missing"))

    added = build_release.ensure_tts_runtime_models(staging, [])

    assert added == []
    assert (staging / "vocoder" / "pytorch_model.bin").read_bytes() == b"keep"
    assert wavlm.read_bytes() == b"keep"


def test_merge_models_overlays_sources_in_order(tmp_path: Path) -> None:
    first = tmp_path / "models"
    second = tmp_path / "data-models"
    (first / "asr").mkdir(parents=True)
    (first / "asr" / "model.bin").write_bytes(b"old")
    (first / "tts" / "voice.bin").parent.mkdir(parents=True)
    (first / "tts" / "voice.bin").write_bytes(b"voice")
    (first / "partial.part").write_bytes(b"partial")

    (second / "asr").mkdir(parents=True)
    (second / "asr" / "model.bin").write_bytes(b"new")
    (second / "kanade").mkdir()
    (second / "kanade" / "config.yaml").write_text("cfg", encoding="utf-8")

    target = tmp_path / "stage"
    copied = build_release.merge_models([first, second], target)

    assert copied == 4
    assert (target / "asr" / "model.bin").read_bytes() == b"new"
    assert (target / "tts" / "voice.bin").read_bytes() == b"voice"
    assert (target / "kanade" / "config.yaml").read_text(encoding="utf-8") == "cfg"
    assert not (target / "partial.part").exists()


def test_discover_models_reports_installed_catalog_entries(tmp_path: Path) -> None:
    root = tmp_path / "models"
    (root / "faster-whisper-base").mkdir(parents=True)
    for name in ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt"):
        (root / "faster-whisper-base" / name).write_bytes(b"x")
    (root / "kanade").mkdir()
    (root / "kanade" / "config.yaml").write_text("cfg", encoding="utf-8")

    entries = build_release.discover_models([root])
    by_id = {entry["id"]: entry for entry in entries}

    assert by_id["faster-whisper-base"]["complete"] is True
    assert by_id["kanade"]["complete"] is False
    assert "kokoro-en" not in by_id


def test_discover_models_includes_vocoder(tmp_path: Path) -> None:
    root = tmp_path / "models"
    (root / "vocoder").mkdir(parents=True)
    (root / "vocoder" / "config.yaml").write_text("cfg", encoding="utf-8")
    (root / "vocoder" / "pytorch_model.bin").write_bytes(b"weights")

    entries = build_release.discover_models([root])
    by_id = {entry["id"]: entry for entry in entries}

    assert by_id["vocoder"]["complete"] is True


def test_stage_models_by_id_copies_only_selected_files(tmp_path: Path) -> None:
    source = tmp_path / "models"
    asr = source / "faster-whisper-base"
    asr.mkdir(parents=True)
    for name in ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt"):
        (asr / name).write_bytes(b"asr")
    (source / "kanade").mkdir()
    (source / "kanade" / "config.yaml").write_text("cfg", encoding="utf-8")

    target = tmp_path / "stage"
    copied = build_release.stage_models_by_id(["faster-whisper-base"], [source], target)

    assert copied == 4
    assert (target / "faster-whisper-base" / "model.bin").is_file()
    assert not (target / "kanade").exists()


def test_stage_models_by_id_rejects_missing_files(tmp_path: Path) -> None:
    source = tmp_path / "models"
    (source / "kanade").mkdir(parents=True)
    (source / "kanade" / "config.yaml").write_text("cfg", encoding="utf-8")

    try:
        build_release.stage_models_by_id(["kanade"], [source], tmp_path / "stage")
    except SystemExit as exc:
        assert "model.safetensors" in str(exc)
    else:  # pragma: no cover - defensive
        raise AssertionError("expected a missing-model error")


def test_stage_linked_chromium_copies_tree(tmp_path: Path) -> None:
    source = tmp_path / "data" / "chromium"
    (source / "chrome-win").mkdir(parents=True)
    (source / "chrome-win" / "chrome.exe").write_bytes(b"exe")
    (source / ".revision").write_text("157", encoding="utf-8")

    target = tmp_path / "build" / "chromium-stage"
    build_release.stage_linked_chromium(source, target)

    assert (target / "chrome-win" / "chrome.exe").read_bytes() == b"exe"
    assert (target / ".revision").read_text(encoding="utf-8") == "157"


def test_is_chromium_dir_accepts_windows_layout(tmp_path: Path) -> None:
    chromium = tmp_path / "chromium"
    (chromium / "chrome-win").mkdir(parents=True)
    (chromium / "chrome-win" / "chrome.exe").write_bytes(b"exe")
    assert build_release.is_chromium_dir(chromium)
    assert not build_release.is_chromium_dir(tmp_path / "missing")


def test_default_model_sources_merges_root_and_data(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(build_release, "ROOT", tmp_path)
    # Point the user model dir somewhere empty: a developer checkout with
    # models/ installed would otherwise add a third source and fail the test.
    monkeypatch.setenv("FREEOCS_MODELS_DIR", str(tmp_path / "user-models"))
    (tmp_path / "data" / "models").mkdir(parents=True)
    (tmp_path / "models").mkdir()
    assert build_release.default_model_sources() == [
        tmp_path / "models",
        tmp_path / "data" / "models",
    ]


def test_release_wiring_can_disable_optional_assets(
    monkeypatch, tmp_path: Path
) -> None:
    calls: dict[str, object] = {}

    def fake_build(**kwargs: object) -> Path:
        calls.update(kwargs)
        output = tmp_path / "llmFWL"
        output.mkdir()
        return output

    monkeypatch.setattr(build_release, "ROOT", tmp_path)
    monkeypatch.setattr("scripts.build_app.build", fake_build)
    args = build_release.main(
        [
            "--skip-packages",
            "--skip-extension",
            "--no-models",
            "--no-chromium",
            "--no-zip",
            "--output-dir",
            str(tmp_path / "out"),
        ]
    )

    assert args == 0
    assert calls["models"] is None
    assert calls["chromium"] is None


def test_only_packages_stops_before_extension_and_app(
    monkeypatch, tmp_path: Path
) -> None:
    calls: list[str] = []

    monkeypatch.setattr(build_release, "ROOT", tmp_path)
    monkeypatch.setattr(
        "scripts.build_packages.main",
        lambda argv: calls.append("packages") or 0,
    )
    monkeypatch.setattr(
        "scripts.build_extension.build",
        lambda: calls.append("extension") or [],
    )
    monkeypatch.setattr(
        "scripts.build_app.build",
        lambda **kwargs: calls.append("app") or (tmp_path / "llmFWL"),
    )

    code = build_release.main(
        ["--only-packages", "--output-dir", str(tmp_path / "out")]
    )

    assert code == 0
    assert calls == ["packages"]


def test_only_ota_builds_packages_extension_and_ota(
    monkeypatch, tmp_path: Path
) -> None:
    calls: list[str] = []

    monkeypatch.setattr(build_release, "ROOT", tmp_path)
    monkeypatch.setattr(
        "scripts.build_packages.main",
        lambda argv: calls.append("packages") or 0,
    )
    monkeypatch.setattr(
        "scripts.build_extension.build",
        lambda: calls.append("extension") or [],
    )
    monkeypatch.setattr(
        "scripts.build_ota.build",
        lambda **kwargs: calls.append("ota")
        or {"path": str(tmp_path / "ota.zip"), "files": 3, "bytes": 10},
    )
    monkeypatch.setattr(
        "scripts.build_app.build",
        lambda **kwargs: calls.append("app") or (tmp_path / "llmFWL"),
    )

    code = build_release.main(["--only-ota", "--output-dir", str(tmp_path / "out")])

    assert code == 0
    assert calls == ["packages", "extension", "ota"]
