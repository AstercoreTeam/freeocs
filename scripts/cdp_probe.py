"""Ad-hoc CDP probe used to diagnose a frozen U校园 page.

Usage:
    python scripts/cdp_probe.py eval "<js>"
    python scripts/cdp_probe.py pause
    python scripts/cdp_probe.py start
    python scripts/cdp_probe.py status
"""

from __future__ import annotations

import json
import sys
import time

from playwright.sync_api import sync_playwright

CDP = "http://127.0.0.1:9333"


def main() -> int:
    action = sys.argv[1] if len(sys.argv) > 1 else "status"
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(CDP)
        context = browser.contexts[0]
        page = next((item for item in context.pages if "unipus" in item.url), None)
        if page is None:
            page = context.pages[0]
        print("url:", page.url)
        if action == "eval":
            started = time.time()
            value = page.evaluate(sys.argv[2])
            print(f"eval took {time.time() - started:.2f}s")
            print(json.dumps(value, ensure_ascii=False, indent=2)[:4000])
        elif action == "start":
            print(page.evaluate(
                "() => { const b = document.querySelector('#freeocs-ucampus-panel [data-foc=\"start\"]');"
                " if (!b) return 'no-panel'; b.click(); return 'clicked'; }"
            ))
        elif action == "status":
            print(page.evaluate(
                "() => ({ panel: !!document.getElementById('freeocs-ucampus-panel'),"
                " nodes: document.getElementsByTagName('*').length,"
                " tabs: document.querySelectorAll(\"[role='tab'],button,[role='button']\").length,"
                " iframes: document.querySelectorAll('iframe').length })"
            ))
        elif action == "pause":
            session = context.new_cdp_session(page)
            session.send("Debugger.enable")
            session.send("Debugger.pause")
            deadline = time.time() + 10
            while time.time() < deadline:
                for _event in session.events:
                    pass
                break
            # Playwright exposes events only through the callback API.
            print("pause requested")
            time.sleep(3)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
