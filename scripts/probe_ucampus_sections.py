"""Probe how the page agent behaves on individual courseware sections.

Navigates the live U校园 courseware (ucontent) sidebar to each requested
section, clicks the panel's "重答本页" button and records the resulting status
plus the tail of the run log.  Used to find section types the agent still
mishandles.

Usage:
    python scripts/probe_ucampus_sections.py "Plan your presentation" "Unit test"
    python scripts/probe_ucampus_sections.py --task "Oral practice 1" "Pronunciation"
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

CDP = "http://127.0.0.1:9333"
OUT = Path("data/tmp/ucampus-section-probe.json")

OPEN_SECTION = r"""
(name) => {
  const spans = [...document.querySelectorAll(".pc-menu-node-name")];
  const span = spans.find((el) => (el.innerText || "").trim() === name);
  if (!span) return { ok: false };
  (span.closest(".pc-slider-menu-micro") || span).click();
  return { ok: true };
}
"""

READ_PANEL = r"""
() => {
  const panel = document.querySelector("#freeocs-ucampus-panel");
  if (!panel) return { panel: false };
  const redo = panel.querySelector("[data-foc='redo']");
  return {
    panel: true,
    status: (panel.querySelector("[data-foc='status']")?.innerText || "").trim(),
    log: [...panel.querySelectorAll(".foc-log-message")].slice(-8).map((el) => el.innerText.trim()),
    busy: redo ? redo.disabled : false,
    tasks: [...document.querySelectorAll(".pc-task")].map((el) => (el.getAttribute("title") || "").trim()),
  };
}
"""

CLICK_TASK = r"""
(name) => {
  const tab = [...document.querySelectorAll(".pc-task")].find((el) =>
    (el.getAttribute("title") || el.innerText || "").trim().toLowerCase() === name.toLowerCase());
  if (!tab) return { ok: false };
  tab.click();
  return { ok: true };
}
"""

CLICK_REDO = r"""
() => {
  const panel = document.querySelector("#freeocs-ucampus-panel");
  const btn = panel?.querySelector("[data-foc='redo']");
  if (!btn || btn.disabled) return { ok: false };
  btn.click();
  return { ok: true };
}
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("sections", nargs="+", help="sidebar section names to probe")
    parser.add_argument("--task", default="", help="task tab to open first")
    parser.add_argument("--wait", type=float, default=45.0, help="max seconds per section")
    args = parser.parse_args()

    results = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(CDP)
        context = browser.contexts[0]
        page = next((p for p in context.pages if "ucontent" in p.url), None)
        if page is None:
            print("no ucontent tab")
            return 1
        page.set_default_timeout(15000)
        for name in args.sections:
            page.evaluate(OPEN_SECTION, name)
            time.sleep(2.5)
            if args.task:
                page.evaluate(CLICK_TASK, args.task)
                time.sleep(2.0)
            entry = {"section": name, "task": args.task}
            snapshot = page.evaluate(READ_PANEL)
            if not snapshot.get("panel"):
                entry["error"] = "no-panel"
                results.append(entry)
                continue
            entry["tasks"] = snapshot.get("tasks", [])
            clicked = page.evaluate(CLICK_REDO)
            entry["clicked"] = clicked.get("ok", False)
            deadline = time.time() + args.wait
            last = snapshot
            while time.time() < deadline:
                time.sleep(2.0)
                last = page.evaluate(READ_PANEL)
                if not last.get("busy") and last.get("status") not in ("", "正在重答当前页面…"):
                    break
            entry["status"] = last.get("status")
            entry["log"] = last.get("log", [])[-6:]
            entry["busy"] = last.get("busy")
            results.append(entry)
            print(f"[{name}] {entry['status']} busy={entry['busy']}")
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
