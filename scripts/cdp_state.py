"""Print the current U校园 agent state (panel status, log, video) over CDP."""

from __future__ import annotations

import json

from playwright.sync_api import sync_playwright

CDP = "http://127.0.0.1:9333"

STATE = r"""
() => {
  const video = document.querySelector("video");
  return {
    url: location.href.slice(-46),
    status: document.querySelector("#freeocs-ucampus-panel .foc-status")?.innerText || "",
    log: [...document.querySelectorAll("#freeocs-ucampus-panel .foc-log-message")]
      .slice(-5).map((el) => el.innerText.slice(0, 90)),
    video: video ? {
      time: Math.round(video.currentTime), duration: Math.round(video.duration || 0),
      paused: video.paused, ended: video.ended, rate: video.playbackRate,
    } : null,
    tabs: [...document.querySelectorAll("[class*='pc-task']")]
      .filter((el) => el.className.includes("activity")).map((el) => el.innerText.trim()).slice(0, 4),
  };
}
"""


def main() -> int:
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(CDP)
        context = browser.contexts[0]
        page = next((item for item in context.pages if "unipus" in item.url), context.pages[0])
        page.set_default_timeout(10000)
        print(json.dumps(page.evaluate(STATE), ensure_ascii=False, indent=1))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
