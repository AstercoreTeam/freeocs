# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Logging helpers shared by the framework and packages."""

from __future__ import annotations

import logging
import re
import tempfile
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

_SECRET_KEYS = {
    "api_key",
    "apikey",
    "password",
    "token",
    "authorization",
    "cookie",
    "secret",
    "access_key",
}
_SECRET_RE = re.compile(
    r"(?i)(api[_-]?key|password|token|authorization|cookie|secret)\s*[:=]\s*['\"]?([^'\"\s,}]+)"
)


def redact(value: Any, *, _depth: int = 0) -> Any:
    """Recursively mask secret-looking keys.  Never raises."""
    if _depth > 6:
        return "<max-depth>"
    if isinstance(value, dict):
        result: dict[Any, Any] = {}
        for key, item in value.items():
            if isinstance(key, str) and key.lower() in _SECRET_KEYS:
                result[key] = "***" if item else ""
            else:
                result[key] = redact(item, _depth=_depth + 1)
        return result
    if isinstance(value, (list, tuple)):
        return [redact(item, _depth=_depth + 1) for item in value]
    if isinstance(value, str):
        return _SECRET_RE.sub(lambda m: f"{m.group(1)}=***", value)
    return value


class _RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = _SECRET_RE.sub(lambda m: f"{m.group(1)}=***", record.msg)
        if record.args:
            record.args = tuple(redact(arg) for arg in record.args)
        return True


def _file_candidates(log_file: Path) -> list[Path]:
    """Preferred log path, then writable fallbacks (cwd, then temp)."""
    return [
        log_file,
        Path.cwd() / "logs" / log_file.name,
        Path(tempfile.gettempdir()) / "FreeOCS" / log_file.name,
    ]


def setup_logging(log_file: Path, level: str = "info") -> logging.Logger:
    """Configure root logging, falling back when the log directory is read-only."""
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    for handler in list(root.handlers):
        root.removeHandler(handler)
        try:
            handler.close()
        except Exception:  # noqa: BLE001 - best effort
            pass

    formatter = logging.Formatter(
        "%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    file_handler: RotatingFileHandler | None = None
    used_path: Path | None = None
    for candidate in _file_candidates(log_file):
        try:
            candidate.parent.mkdir(parents=True, exist_ok=True)
            file_handler = RotatingFileHandler(
                candidate, maxBytes=2_000_000, backupCount=5, encoding="utf-8"
            )
            used_path = candidate
            break
        except OSError:
            continue
    if file_handler is not None:
        file_handler.setFormatter(formatter)
        file_handler.addFilter(_RedactFilter())
        root.addHandler(file_handler)

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    console.addFilter(_RedactFilter())
    root.addHandler(console)

    logger = logging.getLogger("freeocs")
    if file_handler is None:
        logger.warning(
            "无法写入日志文件 %s（权限或占用），本次仅输出到控制台；"
            "可用 --portable 把数据目录改到程序目录下的 data/",
            log_file,
        )
    elif used_path is not None and used_path != log_file:
        logger.warning("日志文件 %s 不可写，已改用 %s", log_file, used_path)
    return logger
