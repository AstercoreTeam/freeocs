"""Hard-reload the live U校园 courseware tab over CDP."""

from __future__ import annotations

import time

from playwright.sync_api import sync_playwright

CDP = "http://127.0.0.1:9333"


def main() -> int:
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(CDP)
        page = next((p for p in browser.contexts[0].pages if "ucontent" in p.url), None)
        if page is None:
            print("no ucontent tab")
            return 1
        page.reload(wait_until="load")
        time.sleep(3)
        print("reloaded:", page.url[-40:])
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
