"""Start the U校园 page agent and watch CPU / responsiveness."""

from __future__ import annotations

import subprocess
import time

from playwright.sync_api import sync_playwright

CDP = "http://127.0.0.1:9333"


def cpu_map() -> dict[int, float]:
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "Get-Process thorium | ForEach-Object { \"$($_.Id) $($_.CPU)\" }"],
        capture_output=True, text=True, check=False,
    ).stdout
    result = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2:
            try:
                result[int(parts[0])] = float(parts[1])
            except ValueError:
                pass
    return result


def main() -> int:
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(CDP)
        context = browser.contexts[0]
        page = next((item for item in context.pages if "unipus" in item.url), context.pages[0])
        page.set_default_timeout(4000)
        print("url:", page.url[-40:])
        print("start:", page.evaluate(
            "() => { const b = document.querySelector('#freeocs-ucampus-panel [data-foc=\"start\"]');"
            " if (!b) return 'no-panel'; b.click(); return 'clicked'; }"
        ))
        before = cpu_map()
        for step in range(45):
            time.sleep(2)
            started = time.time()
            try:
                page.evaluate("() => 1")
                latency = time.time() - started
            except Exception as exc:  # noqa: BLE001
                latency = -1
                print("eval failed:", str(exc)[:160])
            after = cpu_map()
            busy = max((after.get(pid, 0) - before.get(pid, 0) for pid in after), default=0)
            before = after
            status = ""
            if latency >= 0:
                status = page.evaluate(
                    "() => (document.querySelector('#freeocs-ucampus-panel')?.innerText || '')"
                    ".split('\\n').filter(Boolean).slice(-4).join(' / ')"
                )
            print(f"t={2 * (step + 1):>3}s latency={latency:.2f}s cpu={busy:5.2f}s {status[:120]}")
            if latency < 0 or latency > 1.5:
                print("PAGE UNRESPONSIVE - stopping watch")
                break
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
