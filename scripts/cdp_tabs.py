"""Dump U校园 tab state to understand why navigation stalls."""

from __future__ import annotations

import json

from playwright.sync_api import sync_playwright

CDP = "http://127.0.0.1:9333"

SCRIPT = r"""
() => {
  const visible = (el) => {
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 && style.visibility !== "hidden" && style.display !== "none";
  };
  const activeOf = (el) => {
    let node = el;
    for (let depth = 0; node && depth < 5; depth += 1, node = node.parentElement) {
      const cls = typeof node.className === "string" ? node.className : "";
      if (node.getAttribute("aria-selected") === "true" ||
        node.getAttribute("aria-current") === "page" ||
        /(?:^|[\s_-])(?:active|selected|current)(?:$|[\s_-])|tabActive|tabItemActive|pc-header-tab-activity|pc-header-task-activity|pc-menu-activity|ant-tabs-tab-active|ant-radio-button-wrapper-checked/i.test(cls)) {
        return `${depth}:${cls.slice(0, 60)}`;
      }
    }
    return "";
  };
  const nodes = [...document.querySelectorAll(
    "[role='tab'], button, [role='button'], [class*='tab'], [class*='Tab'], [class*='radio-button-wrapper'], [class*='sub-tab'], [class*='subTab'], .pc-task"
  )].filter((el) => visible(el) && !el.closest("#uca-panel, #freeocs-ucampus-panel"));
  const tabs = nodes.map((el) => {
    const text = (el.innerText || el.getAttribute("aria-label") || "").trim().replace(/\s+/g, " ");
    const rect = el.getBoundingClientRect();
    return {
      text: text.slice(0, 30),
      cls: (typeof el.className === "string" ? el.className : "").slice(0, 50),
      top: Math.round(rect.top),
      left: Math.round(rect.left),
      active: activeOf(el),
    };
  }).filter((tab) => tab.text && tab.text.length <= 60);
  const catalog = [...document.querySelectorAll(".pc-slider-menu-micro")].filter(visible)
    .map((el) => ({
      label: (el.querySelector(".pc-menu-node-name")?.getAttribute("title") || el.innerText || "").trim().slice(0, 30),
      active: el.classList.contains("pc-menu-activity") || !!el.closest(".pc-menu-activity") || !!el.querySelector(".pc-menu-activity"),
    }));
  return { url: location.href.slice(-24), tabs, catalog: catalog.slice(0, 12) };
}
"""


def main() -> int:
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(CDP)
        context = browser.contexts[0]
        page = next((item for item in context.pages if "unipus" in item.url), context.pages[0])
        page.set_default_timeout(8000)
        print(json.dumps(page.evaluate(SCRIPT), ensure_ascii=False, indent=1))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
