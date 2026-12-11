# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""彩蛋脚本：首页标签随机化 + 点 logo 换一句。"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "web" / "js" / "easter-eggs.js"


def _source() -> str:
    return SCRIPT.read_text(encoding="utf-8")


def test_easter_eggs_script_is_loaded_by_the_shell() -> None:
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert 'src="js/easter-eggs.js' in html
    # 必须早于 app.js 之前加载：app 启动后就要能拿到 window.EasterEggs。
    assert html.index("js/easter-eggs.js") < html.index("js/app.js")


def test_home_lines_are_plentiful_and_unique() -> None:
    source = _source()
    block = source.split("const HOME_LINES = [", 1)[1].split("];", 1)[0]
    lines = [line for line in re.findall(r'"([^"]*)"', block) if line.strip()]
    # 文案由用户自己删改（目前 5 句），只保证“够轮换、不重复、别太长”。
    assert len(lines) >= 3
    assert len(set(lines)) == len(lines), "彩蛋句子不要重复"
    assert all(len(line) <= 120 for line in lines), "太长会撑坏标签行"


def test_public_api_allows_more_eggs_later() -> None:
    source = _source()
    assert "window.EasterEggs" in source
    for token in ("register", "onLogoClick", "reroll", "pick", "lines"):
        assert token in source, token


def test_subtitle_only_touches_the_home_page() -> None:
    source = _source()
    assert 'App.currentId === "home"' in source
    assert '#home-root' in source
    # 页面切换只监听 #page-content 的直接子节点，避免首页日志每秒触发重排。
    assert "observer.observe(content, { childList: true })" in source


def test_logo_is_clickable_and_subtitle_animates() -> None:
    css = (ROOT / "web" / "css" / "app.css").read_text(encoding="utf-8")
    assert ".focs-logo.egg-clickable" in css
    assert "egg-flash" in css
    assert "prefers-reduced-motion" in css
    source = _source()
    assert '"egg-clickable"' in source
    assert '"egg-flash"' in source
