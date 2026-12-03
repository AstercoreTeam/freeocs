"""Append a compact U校园 progress line every N seconds (bridge only).

Used while the real course runs, so the console/DSH stays light: one line per
sample in ``data/tmp/ucampus-progress.log`` instead of a full page dump.

    .venv\\Scripts\\python.exe scripts/monitor_ucampus_progress.py --interval 30
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

BRIDGE = "http://127.0.0.1:8765"
ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "data" / "tmp" / "ucampus-progress.log"


def call(method: str, *args):
    payload = json.dumps({"method": method, "args": list(args)}).encode("utf-8")
    request = urllib.request.Request(
        f"{BRIDGE}/call",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=12) as response:
        return json.loads(response.read().decode("utf-8")).get("result")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--interval", type=float, default=30.0)
    parser.add_argument("--samples", type=int, default=240)
    args = parser.parse_args()

    LOG.parent.mkdir(parents=True, exist_ok=True)
    last = ("", "")
    same = 0
    for _ in range(args.samples):
        stamp = datetime.now().strftime("%H:%M:%S")
        try:
            status = call("getText", "#freeocs-ucampus-panel .foc-status") or ""
            info = call("getPageInfo") or {}
            url = str(info.get("url", ""))
        except Exception as error:  # noqa: BLE001
            line = f"{stamp} BRIDGE-ERROR {str(error)[:80]}"
        else:
            tail = url[-34:] if len(url) > 34 else url
            same = same + 1 if (tail, status) == last else 0
            last = (tail, status)
            line = f"{stamp} stuck={same:>2} {tail} | {status[:60]}"
        with LOG.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
        print(line, flush=True)
        if same >= 10:
            print(f"{stamp} WARNING: no progress for ~{same * args.interval:.0f}s", flush=True)
        time.sleep(args.interval)
    return 0


if __name__ == "__main__":
    sys.exit(main())
