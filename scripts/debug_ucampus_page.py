"""Debug one U校园 page fixture: does the agent start and what does it log?

    .venv\\Scripts\\python.exe scripts/debug_ucampus_page.py "/mini-lecture?stall=1"
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import e2e_ucampus_pages as harness  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402


def main() -> int:
    path = sys.argv[1] if len(sys.argv) > 1 else "/mini-lecture"
    work = Path(harness.tempfile.mkdtemp(prefix="ucampus-debug-"))
    video = work / "test.webm"
    print("video:", harness.build_video(video))
    server = harness.start_server(video)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    launch = {"headless": True, "args": ["--no-sandbox", "--autoplay-policy=no-user-gesture-required"]}
    if harness.THORIUM.exists():
        launch["executable_path"] = str(harness.THORIUM)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(**launch)
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            page = context.new_page()
            page.on("pageerror", lambda err: print("PAGEERROR:", str(err)[:160]))
            page.goto(f"{base}{path}", wait_until="load")
            page.evaluate(harness.STUB)
            page.add_script_tag(path=str(harness.AGENT))
            page.wait_for_selector("#freeocs-ucampus-panel", timeout=15000)
            for step in range(20):
                time.sleep(3)
                if step == 4:
                    print("redo:", page.evaluate(
                        "() => { const b = document.querySelector('#freeocs-ucampus-panel [data-foc=\"redo\"]');"
                        " if (!b) return 'none'; b.click(); return 'clicked'; }"
                    ))
                state = page.evaluate(
                    "() => ({s: (document.querySelector('#freeocs-ucampus-panel .foc-status')?.innerText || '').slice(0, 36),"
                    " last: window.__focTest.logs.slice(-3).map(x => x.slice(0, 34)),"
                    " text: (document.querySelector('textarea')?.value || '').slice(0, 20),"
                    " click: window.__practiceClicks})"
                )
                print(f"t={3 * (step + 1):>3}s", json.dumps(state, ensure_ascii=False)[:240])
            browser.close()
    finally:
        server.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
