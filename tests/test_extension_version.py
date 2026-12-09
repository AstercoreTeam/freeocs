# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Extension version probe must never depend on objects the server lacks."""

from __future__ import annotations

import json
from types import SimpleNamespace

from freeocs.server import expected_extension_version


def test_version_from_deployed_manifest(tmp_path) -> None:
    firefox = tmp_path / "firefox"
    firefox.mkdir()
    (firefox / "manifest.json").write_text(
        json.dumps({"version": "9.9.9"}), encoding="utf-8"
    )

    packages = SimpleNamespace(paths=SimpleNamespace(extension_dir=tmp_path))

    assert expected_extension_version(packages) == "9.9.9"


def test_missing_packages_or_manifest_is_tolerated() -> None:
    assert expected_extension_version(None) == ""
    assert expected_extension_version(SimpleNamespace()) == ""
    assert expected_extension_version(SimpleNamespace(paths=SimpleNamespace())) == ""
    empty = SimpleNamespace(paths=SimpleNamespace(extension_dir=__import__("pathlib").Path("/nonexistent")))
    assert expected_extension_version(empty) == ""
