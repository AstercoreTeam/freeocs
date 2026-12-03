"""Open the Conversation 1 form page in a fresh tab and run "重答本页" there.

Used to verify blank filling without the automation loop of the bound tab.
"""

from __future__ import annotations

import json
import time

from playwright.sync_api import sync_playwright

CDP = "http://127.0.0.1:9333"
URL = (
    "https://ucontent.unipus.cn/_explorationpc_default/pc.html"
    "?cid=1843229547807055872&theme=3264FA&aitutorialId=38257"
    "&cloudCurriculaId=378128&schoolId=8663&source=cloud"
    "&courseResourceId=20001294688"
    "#/course-v2:811c3db2800c9e6+nsce_3_vls_1+20240130/courseware/"
    "6ea8ba122002a2c/70b26adac002ab2/6ea8bfc5c002a2c/6ea8bfd48002a2c"
)

READ = r"""
() => ({
  values: [...document.querySelectorAll(".comp-abs-input input")].map((el) => el.value),
  status: document.querySelector("#freeocs-ucampus-panel [data-foc='status']")?.innerText || "",
  log: [...document.querySelectorAll("#freeocs-ucampus-panel .foc-log-message")]
    .slice(-6).map((el) => el.innerText.slice(0, 80)),
})
"""


def main() -> int:
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(CDP)
        context = browser.contexts[0]
        page = context.new_page()
        page.set_default_timeout(30000)
        page.goto(URL, wait_until="load")
        page.wait_for_selector("#freeocs-ucampus-panel", timeout=40000)
        page.evaluate("() => localStorage.removeItem('freeocs:ucampus:ucampusAssistantRunState')")
        time.sleep(2)
        state = page.evaluate(READ)
        print("before:", json.dumps(state["values"], ensure_ascii=False))
        page.evaluate(
            "() => document.querySelector('#freeocs-ucampus-panel [data-foc=\"redo\"]').click()"
        )
        deadline = time.time() + 120
        last = state
        while time.time() < deadline:
            time.sleep(3)
            last = page.evaluate(READ)
            values = last["values"]
            if values and all(str(item).strip() for item in values):
                break
        print("after :", json.dumps(last["values"], ensure_ascii=False))
        print("status:", last["status"])
        for line in last["log"]:
            print("  log:", line)
        page.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
