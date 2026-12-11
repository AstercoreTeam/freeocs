# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Tests for theme gacha draws, 90-pull gold pity, 10-pull epic pity, and stardust exchange."""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from freeocs.theme_gacha import (
    DUPLICATE_STARDUST,
    EXCHANGE_COST,
    PITY_GOLD_MAX,
    RATES,
    TOKENS_PER_DRAW,
    ThemeGachaStore,
)
from freeocs.themes import GACHA_THEMES, ThemeManager


class _HighRollRandom(random.Random):
    """Always rolls 0.99 (blue) unless pity forces epic/legendary."""

    def random(self) -> float:
        return 0.99

    def choice(self, seq):  # type: ignore[override]
        return seq[0]


def test_gacha_themes_cover_three_rarities_and_dual_modes() -> None:
    rarities = {item["rarity"] for item in GACHA_THEMES}
    assert rarities == {"rare", "epic", "legendary"}
    assert RATES == {"legendary": 0.006, "epic": 0.094, "rare": 0.900}
    sp_themes = [item for item in GACHA_THEMES if item.get("sp")]
    assert len(sp_themes) >= 4
    assert all(item["rarity"] == "legendary" for item in sp_themes)
    for item in GACHA_THEMES:
        assert item["gacha_only"] is True
        assert "light" in item["modes"]
        assert "dark" in item["modes"]


def test_token_conversion_and_insufficient_draws(tmp_path: Path) -> None:
    store = ThemeGachaStore(tmp_path / "theme-gacha.json")
    status = store.status(total_tokens=2350)
    assert status["earned_draws"] == 2
    assert status["available_draws"] == 2
    assert status["tokens_in_current"] == 350
    assert status["tokens_to_next_draw"] == 650

    with pytest.raises(ValueError, match="抽卡次数不足"):
        store.draw(10, total_tokens=2350)


def test_ten_pull_guarantees_at_least_epic(tmp_path: Path) -> None:
    store = ThemeGachaStore(tmp_path / "theme-gacha.json")
    res = store.draw(10, total_tokens=10 * TOKENS_PER_DRAW, rng=_HighRollRandom())
    results = res["results"]
    assert len(results) == 10
    assert results[-1]["rarity"] == "epic"
    assert res["gacha"]["available_draws"] == 0
    assert res["gacha"]["pity_gold"] == 10
    # First 9 pulls all hit the first rare theme -> 1 new + 8 duplicates = 8 stardust
    assert res["gacha"]["stardust"] == 8 * DUPLICATE_STARDUST["rare"]


def test_ninety_pull_gold_pity_and_reset(tmp_path: Path) -> None:
    store = ThemeGachaStore(tmp_path / "theme-gacha.json")
    total_tokens = PITY_GOLD_MAX * TOKENS_PER_DRAW
    rng = _HighRollRandom()
    last_res = None
    for _ in range(9):
        last_res = store.draw(10, total_tokens=total_tokens, rng=rng)
    assert last_res is not None
    assert last_res["results"][-1]["rarity"] == "legendary"
    assert last_res["gacha"]["pity_gold"] == 0
    assert last_res["gacha"]["draws_spent"] == 90

    # Reload from disk to verify persistence
    reloaded = ThemeGachaStore(tmp_path / "theme-gacha.json")
    assert reloaded.status(total_tokens)["draws_spent"] == 90
    assert reloaded.is_unlocked(last_res["results"][-1]["id"]) is True


def test_stardust_exchange_unlocks_theme(tmp_path: Path) -> None:
    store = ThemeGachaStore(tmp_path / "theme-gacha.json")
    # 20 pulls with _HighRollRandom yields 16 rare dupes (16 dust) + 1 epic dupe (5 dust) = 21 dust
    rng = _HighRollRandom()
    tokens = 20 * TOKENS_PER_DRAW
    store.draw(10, total_tokens=tokens, rng=rng)
    res2 = store.draw(10, total_tokens=tokens, rng=rng)
    dust_before = res2["gacha"]["stardust"]
    assert dust_before >= EXCHANGE_COST["rare"]

    target_id = "lavender-mist"
    assert store.is_unlocked(target_id) is False
    ex = store.exchange(target_id, total_tokens=tokens)
    assert ex["theme"]["id"] == target_id
    assert store.is_unlocked(target_id) is True
    assert ex["gacha"]["stardust"] == dust_before - EXCHANGE_COST["rare"]

    with pytest.raises(ValueError, match="已解锁"):
        store.exchange(target_id, total_tokens=tokens)


def test_local_theme_installed_into_gacha_pool(tmp_path: Path) -> None:
    manager = ThemeManager(tmp_path / "themes")
    store = ThemeGachaStore(tmp_path / "theme-gacha.json")

    css = tmp_path / "my-gold.css"
    css.write_text(":root { --primary: #eab308; }", encoding="utf-8")
    installed = manager.install_from_file(css, gacha_only=True, rarity="legendary")
    assert installed["gacha_only"] is True
    assert installed["rarity"] == "legendary"
    assert manager.is_gacha_theme(installed["id"]) is True

    pool = manager.gacha_pool()
    assert any(item["id"] == installed["id"] for item in pool)
    assert store.is_unlocked(installed["id"], pool=pool) is False

    # Give enough stardust by simulating duplicate draws, then manually exchange the local pool theme
    status_before = store.status(total_tokens=0, pool=pool)
    assert status_before["pool_size"] == len(GACHA_THEMES) + 1

