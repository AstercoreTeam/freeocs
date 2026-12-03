"""Evaluate a JavaScript file inside the live U校园 tab over CDP.

Usage:
    python scripts/cdp_eval.py path/to/probe.js [--out data/tmp/out.json]

The script is evaluated as an expression body: write `() => { ... }` or a bare
expression.  Output is printed as UTF-8 JSON to stdout (redirect it to a file
when the console codepage mangles Chinese text).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

CDP = "http://127.0.0.1:9333"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("script", help="path to the JavaScript file")
    parser.add_argument("--url", default="unipus", help="substring of the target tab URL")
    parser.add_argument("--frame", default="", help="substring of the frame URL")
    parser.add_argument("--timeout", type=int, default=20000)
    parser.add_argument("--arg", default="null", help="JSON value passed to the JS function")
    parser.add_argument("--out", default="", help="write UTF-8 JSON to this file")
    args = parser.parse_args()

    code = Path(args.script).read_text(encoding="utf-8")
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(CDP)
        context = browser.contexts[0]
        page = next(
            (item for item in context.pages if args.url in item.url),
            context.pages[0],
        )
        page.set_default_timeout(args.timeout)
        target = page
        if args.frame:
            target = next(
                (frame for frame in page.frames if args.frame in frame.url),
                page.main_frame,
            )
        try:
            arg = json.loads(args.arg)
        except json.JSONDecodeError:
            arg = args.arg
        result = target.evaluate(code, arg)
        payload = json.dumps(result, ensure_ascii=False, indent=1).encode("utf-8") + b"\n"
        if args.out:
            Path(args.out).write_bytes(payload)
            sys.stdout.write(f"wrote {args.out} ({len(payload)} bytes)\n")
            return 0
        sys.stdout.buffer.write(payload)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
