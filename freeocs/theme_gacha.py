# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Theme gacha store: 50 tokens per draw, 90-pull gold pity, stardust exchange."""

from __future__ import annotations

import json
import os
import random
import threading
import time
from pathlib import Path
from typing import Any

from .themes import GACHA_THEMES

GACHA_VERSION = 1
TOKENS_PER_DRAW = 1000
PITY_GOLD_MAX = 90

RATES: dict[str, float] = {
    "legendary": 0.006,
    "epic": 0.094,
    "rare": 0.900,
}

RARITY_LABELS: dict[str, str] = {
    "rare": "蓝色品质",
    "epic": "紫色品质",
    "legendary": "金色品质",
}

DUPLICATE_STARDUST: dict[str, int] = {
    "rare": 1,
    "epic": 5,
    "legendary": 20,
}

EXCHANGE_COST: dict[str, int] = {
    "rare": 10,
    "epic": 40,
    "legendary": 120,
}


def _resolve_pool(
    pool: list[dict[str, Any]] | None,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    items = list(pool) if pool is not None else list(GACHA_THEMES)
    by_id = {str(t["id"]): t for t in items if t.get("id")}
    by_rarity: dict[str, list[dict[str, Any]]] = {
        "rare": [t for t in items if t.get("rarity") == "rare"],
        "epic": [t for t in items if t.get("rarity") == "epic"],
        "legendary": [t for t in items if t.get("rarity") == "legendary"],
    }
    return items, by_id, by_rarity


class ThemeGachaStore:
    """Persist theme gacha draws, 90-pull gold pity, unlocked themes, and stardust."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._data = self._load()

    def _empty(self) -> dict[str, Any]:
        return {
            "version": GACHA_VERSION,
            "draws_spent": 0,
            "pity_gold": 0,
            "stardust": 0,
            "unlocked": [],
            "counts": {},
            "history": [],
        }

    def _load(self) -> dict[str, Any]:
        data = self._empty()
        if not self.path.is_file():
            return data
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return data
        if not isinstance(loaded, dict):
            return data
        for key in ("draws_spent", "pity_gold", "stardust"):
            try:
                data[key] = max(0, int(loaded.get(key, 0) or 0))
            except (TypeError, ValueError):
                data[key] = 0
        unlocked = loaded.get("unlocked")
        if isinstance(unlocked, list):
            seen: set[str] = set()
            cleaned: list[str] = []
            for item in unlocked:
                if isinstance(item, str) and item.strip() and item not in seen:
                    seen.add(item)
                    cleaned.append(item)
            data["unlocked"] = cleaned
        counts = loaded.get("counts")
        if isinstance(counts, dict):
            data["counts"] = {
                str(k): max(0, int(v or 0))
                for k, v in counts.items()
                if str(k).strip()
            }
        history = loaded.get("history")
        if isinstance(history, list):
            data["history"] = history[-60:]
        return data

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp, self.path)

    def unlocked_ids(self) -> set[str]:
        with self._lock:
            return set(self._data["unlocked"])

    def is_unlocked(
        self,
        theme_id: str,
        *,
        pool: list[dict[str, Any]] | None = None,
    ) -> bool:
        target = str(theme_id or "").strip().lower()
        _, by_id, _ = _resolve_pool(pool)
        if target not in by_id:
            return True
        with self._lock:
            return target in self._data["unlocked"]

    def status(
        self,
        total_tokens: int,
        *,
        pool: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        tokens = max(0, int(total_tokens or 0))
        items, by_id, _ = _resolve_pool(pool)
        with self._lock:
            earned = tokens // TOKENS_PER_DRAW
            spent = int(self._data["draws_spent"])
            available = max(0, earned - spent)
            remainder = tokens % TOKENS_PER_DRAW
            active_unlocked = [tid for tid in self._data["unlocked"] if tid in by_id]
            return {
                "total_tokens": tokens,
                "tokens_per_draw": TOKENS_PER_DRAW,
                "earned_draws": earned,
                "draws_spent": spent,
                "available_draws": available,
                "tokens_in_current": remainder,
                "tokens_to_next_draw": TOKENS_PER_DRAW - remainder,
                "pity_gold": int(self._data["pity_gold"]),
                "pity_gold_max": PITY_GOLD_MAX,
                "stardust": int(self._data["stardust"]),
                "unlocked": active_unlocked,
                "counts": dict(self._data["counts"]),
                "rates": dict(RATES),
                "duplicate_stardust": dict(DUPLICATE_STARDUST),
                "exchange_cost": dict(EXCHANGE_COST),
                "pool_size": len(items),
                "history": list(self._data["history"][-20:]),
            }

    def draw(
        self,
        count: int,
        total_tokens: int,
        *,
        pool: list[dict[str, Any]] | None = None,
        rng: random.Random | None = None,
    ) -> dict[str, Any]:
        if count not in (1, 10):
            raise ValueError("仅支持单抽（1）或十连抽（10）")
        tokens = max(0, int(total_tokens or 0))
        chooser = rng or random.SystemRandom()
        items, _, by_rarity = _resolve_pool(pool)
        if not items:
            raise ValueError("卡池为空，无法抽卡")

        with self._lock:
            earned = tokens // TOKENS_PER_DRAW
            spent = int(self._data["draws_spent"])
            available = max(0, earned - spent)
            if available < count:
                raise ValueError(
                    f"抽卡次数不足：当前可用 {available} 次，需要 {count} 次（每使用 {TOKENS_PER_DRAW} Token 获 1 抽）"
                )

            results: list[dict[str, Any]] = []
            got_high_in_ten = False
            now_ts = int(time.time())

            for idx in range(count):
                pity = int(self._data["pity_gold"]) + 1
                if pity >= PITY_GOLD_MAX and by_rarity["legendary"]:
                    rarity = "legendary"
                elif count == 10 and idx == 9 and not got_high_in_ten:
                    if by_rarity["legendary"] and chooser.random() < RATES["legendary"]:
                        rarity = "legendary"
                    elif by_rarity["epic"]:
                        rarity = "epic"
                    else:
                        rarity = "rare"
                else:
                    roll = chooser.random()
                    if roll < RATES["legendary"] and by_rarity["legendary"]:
                        rarity = "legendary"
                    elif roll < RATES["legendary"] + RATES["epic"] and by_rarity["epic"]:
                        rarity = "epic"
                    else:
                        rarity = "rare"

                if rarity == "legendary":
                    self._data["pity_gold"] = 0
                    got_high_in_ten = True
                else:
                    self._data["pity_gold"] = pity
                    if rarity == "epic":
                        got_high_in_ten = True

                candidates = by_rarity.get(rarity) or items
                theme = chooser.choice(candidates)
                theme_id = str(theme["id"])
                is_new = theme_id not in self._data["unlocked"]
                stardust_gained = 0
                if is_new:
                    self._data["unlocked"].append(theme_id)
                else:
                    stardust_gained = DUPLICATE_STARDUST[rarity]
                    self._data["stardust"] = int(self._data["stardust"]) + stardust_gained

                self._data["counts"][theme_id] = int(self._data["counts"].get(theme_id, 0)) + 1
                item = {
                    "id": theme_id,
                    "name": theme["name"],
                    "description": theme.get("description", ""),
                    "rarity": rarity,
                    "rarity_label": RARITY_LABELS[rarity],
                    "sp": bool(theme.get("sp", False)),
                    "is_new": is_new,
                    "stardust_gained": stardust_gained,
                    "ts": now_ts,
                }
                results.append(item)
                self._data["history"].append(item)

            self._data["history"] = self._data["history"][-60:]
            self._data["draws_spent"] = spent + count
            self._save()

        return {
            "results": results,
            "gacha": self.status(tokens, pool=items),
        }

    def exchange(
        self,
        theme_id: str,
        total_tokens: int,
        *,
        pool: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        target = str(theme_id or "").strip().lower()
        items, by_id, _ = _resolve_pool(pool)
        theme = by_id.get(target)
        if theme is None:
            raise ValueError("该主题不在星尘兑换池中")
        rarity = str(theme.get("rarity") or "rare")
        cost = EXCHANGE_COST[rarity]

        with self._lock:
            if target in self._data["unlocked"]:
                raise ValueError(f"主题「{theme['name']}」已解锁，无需重复兑换")
            current_dust = int(self._data["stardust"])
            if current_dust < cost:
                raise ValueError(f"星尘不足：需要 {cost} 星尘，当前仅有 {current_dust}")
            self._data["stardust"] = current_dust - cost
            self._data["unlocked"].append(target)
            self._data["counts"][target] = int(self._data["counts"].get(target, 0)) + 1
            self._save()

        return {
            "theme": {
                "id": target,
                "name": theme["name"],
                "rarity": rarity,
                "rarity_label": RARITY_LABELS[rarity],
                "cost": cost,
            },
            "gacha": self.status(total_tokens, pool=items),
        }
