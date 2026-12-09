# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""OneClass (一课英语) package entry."""

from __future__ import annotations

from freeocs.sdk import ModuleContext

from .module import OneClassModule


def setup(api: ModuleContext) -> None:
    if api.package_type != "module":
        raise RuntimeError("oneclass 只能作为 module 加载")
    api.register_module(OneClassModule(api))
