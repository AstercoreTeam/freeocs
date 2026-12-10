# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

from pathlib import Path

from freeocs.paths import build_paths
from freeocs.storage_cleanup import clean_storage, inspect_storage


def test_inspect_and_clean_storage_across_data_and_install_dirs(tmp_path: Path) -> None:
    install_dir = tmp_path / "install"
    repo_dir = tmp_path / "repo"
    paths = build_paths(portable=True, repo=repo_dir, portable_root=tmp_path / "app").ensure()

    # Seed files in data_dir and install_dir
    (paths.log_dir / "app.log").write_bytes(b"12345")
    (install_dir / "logs").mkdir(parents=True, exist_ok=True)
    (install_dir / "logs" / "old.log").write_bytes(b"123")

    (paths.models_dir / "whisper").mkdir(parents=True, exist_ok=True)
    (paths.models_dir / "whisper" / "model.bin").write_bytes(b"abcdef")
    (install_dir / "models").mkdir(parents=True, exist_ok=True)
    (install_dir / "models" / "bundled.bin").write_bytes(b"xyz")

    (paths.data_dir / "chromium").mkdir(parents=True, exist_ok=True)
    (paths.data_dir / "chromium" / "chrome.exe").write_bytes(b"1234")
    (install_dir / "chromium").mkdir(parents=True, exist_ok=True)
    (install_dir / "chromium" / "thorium.exe").write_bytes(b"56")

    paths.settings_file.write_text('{"llm": {}}', encoding="utf-8")

    report = inspect_storage(paths, install_root=install_dir)
    by_id = {item["id"]: item for item in report["categories"]}
    assert by_id["logs"]["size_bytes"] == 8
    assert by_id["logs"]["file_count"] == 2
    assert by_id["models"]["size_bytes"] == 9
    assert by_id["browser"]["size_bytes"] == 6

    result = clean_storage(paths, ["logs", "models"], install_root=install_dir)
    assert result["freed_bytes"] == 17
    assert result["deleted_files"] == 4
    assert result["skipped_files"] == 0

    # Cleaned directories still exist (empty), while untouched categories remain intact
    assert paths.log_dir.is_dir()
    assert list(paths.log_dir.iterdir()) == []
    assert list((install_dir / "models").iterdir()) == []
    assert (paths.data_dir / "chromium" / "chrome.exe").is_file()
    assert paths.settings_file.is_file()


def test_browser_cleanup_is_opt_in() -> None:
    """浏览器与缓存会清掉登录状态，必须手动勾选。"""
    from freeocs.storage_cleanup import CATEGORIES

    by_id = {category.id: category for category in CATEGORIES}
    assert by_id["browser"].default_checked is False
    assert "登录" in by_id["browser"].description
    assert by_id["logs"].default_checked is True


def test_storage_panel_shortcut_only_selects_logs() -> None:
    root = Path(__file__).resolve().parent.parent
    script = (root / "web" / "js" / "settings.js").read_text(encoding="utf-8")
    assert "仅选日志" in script
    assert 'input.value === "logs"' in script
    assert 'input.value === "logs" || input.value === "browser"' not in script
