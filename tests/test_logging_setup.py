# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from freeocs import logging_setup


@pytest.fixture(autouse=True)
def _restore_handlers():
    root = logging.getLogger()
    original = list(root.handlers)
    yield
    for handler in list(root.handlers):
        if handler not in original:
            root.removeHandler(handler)
            try:
                handler.close()
            except Exception:  # noqa: BLE001
                pass


def test_logging_falls_back_to_writable_candidate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    configured = tmp_path / "config" / "freeocs.log"
    fallback = tmp_path / "cwd" / "freeocs.log"
    monkeypatch.setattr(
        logging_setup, "_file_candidates", lambda _path: [configured, fallback]
    )
    real_handler = logging_setup.RotatingFileHandler

    def handler(path, **kwargs):
        if Path(path) == configured:
            raise PermissionError(13, "denied")
        return real_handler(path, **kwargs)

    monkeypatch.setattr(logging_setup, "RotatingFileHandler", handler)

    logging_setup.setup_logging(configured)

    assert fallback.is_file()


def test_logging_survives_when_no_file_is_writable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(logging_setup, "_file_candidates", lambda _path: [])

    logger = logging_setup.setup_logging(tmp_path / "freeocs.log")

    assert any(isinstance(h, logging.StreamHandler) for h in logging.getLogger().handlers)
    assert logger.name == "freeocs"
