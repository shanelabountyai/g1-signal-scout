"""Screenshots of the built demo for the PR and docs (D-37). Uses the Playwright + Chromium preinstalled on the
build machine; it is not a project dependency. Serves site/ on 127.0.0.1 only, for the duration of the run.

  uv run scout demo-site --out site && python3 docs/demo/take-screenshots.py [site] [docs/demo] [scale]
"""

import functools
import http.server
import sys
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

site = Path(sys.argv[1] if len(sys.argv) > 1 else "site").resolve()
out = Path(sys.argv[2] if len(sys.argv) > 2 else "docs/demo").resolve()
scale = float(sys.argv[3]) if len(sys.argv) > 3 else 2.0
SHOTS = [  # (page, file, width, color scheme, full page)
    ("index.html", "landing.png", 1280, "light", True),
    ("step-3-editor.html", "agent-step-editor.png", 1280, "light", True),
    ("results.html", "results.png", 1280, "light", True),
    ("index.html", "landing-phone-dark.png", 390, "dark", False),
    ("step-1-researcher.html", "agent-step-researcher-phone.png", 390, "light", False),
]

handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(site))
httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{httpd.server_address[1]}/"
errors: list[str] = []
with sync_playwright() as p:
    browser = p.chromium.launch()
    for page_name, file, width, scheme, full in SHOTS:
        ctx = browser.new_context(viewport={"width": width, "height": 900}, device_scale_factor=scale, color_scheme=scheme)
        page = ctx.new_page()
        page.on("console", lambda m: errors.append(f"{page_name}: {m.type}: {m.text}") if m.type in ("error", "warning") else None)
        page.goto(base + page_name, wait_until="load")
        page.screenshot(path=str(out / file), full_page=full)
        ctx.close()
    browser.close()
httpd.shutdown()
print("\n".join(errors) if errors else "no console errors or warnings")
