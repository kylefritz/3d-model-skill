"""Which browser engine the page checks drive: Chromium unless ENGINE=webkit (Safari's engine).

    ENGINE=webkit uv run tools/check_controls.py http://localhost:8000/

`uvx --from playwright==1.65.2 playwright install webkit` gets it (set PLAYWRIGHT_SKIP_BROWSER_GC=1 on a
machine other Playwright versions share: an install otherwise deletes the browsers they use).

Playwright's WebKit on a Mac is Safari's engine, not an iPhone: it can't pretend a notch (no safe-area
insets), has no address bar that comes and goes and no on-screen keyboard. safe_area() says so, and the
checks that need a notch skip it there.
"""

import os

ENGINE = os.environ.get("ENGINE", "chromium")
WEBKIT = ENGINE == "webkit"
SWIFTSHADER = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]


def launch(p, args=SWIFTSHADER):
    """The browser for a check. `args` are Chromium's (software WebGL); WebKit takes none."""
    if WEBKIT:
        return p.webkit.launch()
    if ENGINE != "chromium":
        raise SystemExit(f"ENGINE={ENGINE}: chromium or webkit")
    return p.chromium.launch(args=args)


def safe_area(page):
    """set(left=, right=, bottom=) -> True where the engine can pretend a notch (Chromium), else False."""
    cdp = None if WEBKIT else page.context.new_cdp_session(page)

    def set(left=0, right=0, bottom=0):
        if cdp:
            cdp.send("Emulation.setSafeAreaInsetsOverride", {"insets": {"left": left, "right": right, "bottom": bottom}})
        return bool(cdp)

    return set
