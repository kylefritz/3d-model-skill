# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.65.2"]
# ///
"""Does tools/check_diagrams.py fail when it should? It serves site/ itself with one thing broken at a time.

    uv run tools/test_check_diagrams.py [name ...]

Each breakage is one replacement in one file, made in the server and never on disk, and the check has to stop on
the sentence that is about it. If the text to replace is gone from the source, that is a failure too: the breakage
has to be real.
"""

import contextlib
import functools
import http.server
import io
import json
import sys
import threading
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
sys.path.insert(0, str(ROOT / "tools"))
import check_diagrams as C  # noqa: E402

# name: which run, file, what is there, what to put instead, what the check has to say
BREAKS = {
    "sizes a foot too long": ("phone", "diagrams/dims.js", "const ft = Math.floor(whole / 12), inch", "const ft = Math.floor(whole / 12) + 1, inch", "the kitchen shows"),
    "estimates look measured": ("phone", "diagrams/dims.js", "sign: isEstimate(basis) ? PM : ''});", "sign: ''});", "measured and estimated look different"),
    "the page scrolls sideways": ("phone", "index-free", "", "", "nothing scrolls sideways"),
    "a quick tap is lost": ("phone", "diagrams/diagrams.js", "catch { /* gone already */ }", "finally { /* gone already */ }", "a tap too quick to hold"),
    "a layer won't turn off": ("phone", "diagrams/state.js", "yes ? on.add(id) : on.delete(id)", "on.add(id)", "a layer turns off"),
    "a link forgets dimensions": ("phone", "diagrams/state.js", "(mine[key] ||= []).push(", "[].push(", "the link opens the same drawing"),
    "your own dimension hides a guess": ("phone", "diagrams/dims.js", "basis = chainSays(drawing, ...ends, way) ?? worst(...ends.map(q => sureAlong(drawing, q, way)));", "basis = ends[0].basis;", "sure only where the automatic one is"),
    "no files on a phone": ("phone", "diagrams/diagrams.js", "files = [h('b', {}, 'Or a file'), fileButtons()];", "files = [];", "Share has the four files"),
    "keys leak into the viewer": ("panel", "diagrams/diagrams.js", "e.stopPropagation();   // a viewer's keys", ";   // a viewer's keys", "are not heard by the viewer"),
    "no button in the viewer": ("viewer", "index.html", 'id="plans" href="diagrams/"', 'id="plans" href="#"', "the button is a link"),
    "it opens on the wrong room": ("viewer", "app.js", "return {at: controls.walk.on ? [x * k, -z * k,", "return {at: controls.walk.on ? [x * k, z * k,", "opens on the room you stand in"),
}
EXTRA_CSS = "\n.dg-top { min-width: 900px; } .dg { overflow: visible; } body { overflow: auto; }\n"


class Handler(http.server.SimpleHTTPRequestHandler):
    swap: dict = {}

    def do_GET(self):
        name = self.path.split("?")[0].lstrip("/")
        name += "index.html" if name.endswith("/") or not name else ""
        if name in self.swap:
            body = self.swap[name].encode()
            self.send_response(200)
            self.send_header("Content-Type", self.guess_type(name))
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            super().do_GET()

    def log_message(self, *a):
        pass


def main():
    names = sys.argv[1:] or list(BREAKS)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(SITE)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base, data = f"http://127.0.0.1:{server.server_port}/", json.loads((SITE / "data/diagram.json").read_text())
    C.stop_at_first, bad = True, 0
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for name in names:
            run, file, old, new, words = BREAKS[name]
            t = time.time()
            if file == "index-free":
                file, text = "diagrams/diagrams.css", (SITE / "diagrams/diagrams.css").read_text() + EXTRA_CSS
            else:
                text = (SITE / file).read_text()
                if text.count(old) != 1:
                    print(f"FAIL {name}: {file} has {text.count(old)} of {old!r}; write the breakage again")
                    bad += 1
                    continue
                text = text.replace(old, new)
            Handler.swap = {file: text}
            said = "nothing: it passed"
            with contextlib.redirect_stdout(io.StringIO()):
                try:
                    getattr(C, run)(p, browser, base, data, None)
                except C.Stop as e:
                    said = str(e)
                except Exception as e:      # a check that falls over also says no, but not in words
                    said = f"{type(e).__name__}: {str(e).splitlines()[0]}"
            for ctx in browser.contexts:
                ctx.close()
            ok = words in said
            bad += not ok
            print(f"{'ok  ' if ok else 'FAIL'} {name}: {said[:150]} ({time.time() - t:.1f} s)", flush=True)
        browser.close()
    server.shutdown()
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
