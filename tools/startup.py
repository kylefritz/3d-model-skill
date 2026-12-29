# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.65.2"]
# ///
"""What a viewer makes a phone do before it can be used: bytes, shaders, and how long the page froze.

    uv run tools/startup.py http://localhost:8000/                       # one page, or several
    uv run tools/startup.py http://localhost:8000/ --max-programs 40     # exit 1 over a limit

`glb_stats.py` weighs the files. A page can be light and still freeze, because every different kind
of material (lit or not, see-through or not, textured, shadowed) is its own shader program and the
browser compiles each one before the first picture. This counts the programs, from outside: it wraps
WebGL before the page runs, so any three.js page works and nothing has to be exposed.

- programs    shader programs linked by the time the page went quiet. Nearly the same everywhere: the
              example links 6 on a Mac and 8 on a Linux software renderer
- late        of those, linked more than a second after the first picture: a stutter later on
- frozen      the longest single block of the main thread up to a second after the last shader, and all
              of them over 50 ms added up
- loaded      bytes over the network, and the largest files

Programs and bytes barely depend on the machine, so they can be held to a limit with a little room. The times are this machine's,
on its own graphics chip (or a software one, which it says): compare them with each other, before and
after, never with a phone's. Each page is loaded --runs times in a fresh profile; the median is shown.
"""
import argparse
import json
import statistics
import sys

from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

WATCH = """(() => {
  const s = window.__startup = {programs: [], blocks: [], first: null, last: 0, gpu: ''};
  try { new PerformanceObserver(l => { for (const e of l.getEntries()) s.blocks.push([e.startTime, e.duration]); }).observe({type: 'longtask', buffered: true}); } catch {}
  for (const C of [window.WebGLRenderingContext, window.WebGL2RenderingContext]) {
    if (!C) continue;
    const link = C.prototype.linkProgram;
    C.prototype.linkProgram = function (p) { s.programs.push(performance.now()); s.last = performance.now(); return link.call(this, p); };
    for (const n of ['drawElements', 'drawArrays', 'drawElementsInstanced', 'drawArraysInstanced']) {
      const draw = C.prototype[n];
      if (draw) C.prototype[n] = function (...a) {
        if (s.first == null) {
          s.first = performance.now();
          const x = this.getExtension('WEBGL_debug_renderer_info'); s.gpu = x ? this.getParameter(x.UNMASKED_RENDERER_WEBGL) : '';
        }
        return draw.apply(this, a);
      };
    }
  }
})();"""


def load(browser, url, phone, quiet, limit):
    ctx = browser.new_context(**({"viewport": {"width": 390, "height": 844}, "device_scale_factor": 2, "is_mobile": True, "has_touch": True} if phone
                                 else {"viewport": {"width": 1280, "height": 800}}))
    page, sizes = ctx.new_page(), {}
    net = ctx.new_cdp_session(page)
    net.send("Network.enable")
    names = {}
    net.on("Network.responseReceived", lambda e: names.__setitem__(e["requestId"], e["response"]["url"]))
    net.on("Network.loadingFinished", lambda e: sizes.__setitem__(e["requestId"], e["encodedDataLength"]))
    page.add_init_script(WATCH)
    page.goto(url, wait_until="load")
    # Quiet: a picture, then nothing downloaded and no new shader for a while. Not "no long frame": a
    # viewer that draws every frame on a slow chip is never done with those.
    settled = True
    try:
        page.wait_for_function("""q => { const s = window.__startup, r = performance.getEntriesByType('resource');
            return s.first != null && performance.now() - Math.max(s.last, s.first, ...r.map(e => e.responseEnd)) > q; }""", arg=quiet * 1000, timeout=limit * 1000)
    except PlaywrightTimeout:
        settled = False
    s = page.evaluate("window.__startup")
    ctx.close()
    if s["first"] is None:
        raise SystemExit(f"{url}: drew nothing in {limit} s. Is it a WebGL page, and did its files load?")
    end = (s["last"] or s["first"]) + 1000     # freezes while starting, not every slow frame after it
    s["blocks"] = [b for b in s["blocks"] if b[0] < end]
    big = sorted(((n, names.get(i, "?").split("?")[0].rsplit("/", 1)[-1] or "page") for i, n in sizes.items()), reverse=True)[:3]
    return {"programs": len(s["programs"]), "late": sum(t > s["first"] + 1000 for t in s["programs"]), "first_ms": s["first"],
            "longest_ms": max((d for _, d in s["blocks"]), default=0), "frozen_ms": sum(d for _, d in s["blocks"]),
            "bytes": sum(sizes.values()), "largest": big, "gpu": s["gpu"], "settled": settled}


def measure(urls, runs=3, phone=False, quiet=2.0, limit=60):
    out = {}
    with sync_playwright() as p:
        args = ["--use-angle=metal"] if sys.platform == "darwin" else ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
        for url in urls:
            got = []
            for _ in range(runs):     # a new browser each time: one that is still open keeps its compiled shaders
                browser = p.chromium.launch(args=[*args, "--disable-gpu-shader-disk-cache"])
                got.append(load(browser, url, phone, quiet, limit))
                browser.close()
            mid = {k: statistics.median(g[k] for g in got) for k in ("programs", "late", "first_ms", "longest_ms", "frozen_ms", "bytes")}
            out[url] = {**mid, "largest": got[0]["largest"], "gpu": got[0]["gpu"], "settled": all(g["settled"] for g in got)}
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("urls", nargs="+")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--phone", action="store_true", help="a phone's screen; still this machine's speed")
    ap.add_argument("--max-programs", type=int)
    ap.add_argument("--max-mb", type=float, help="loaded over the network, as served")
    ap.add_argument("--json")
    a = ap.parse_args()
    got, over = measure(a.urls, a.runs, a.phone), []
    for url, m in got.items():
        print(f"{url}\n  {m['programs']:.0f} shader programs ({m['late']:.0f} late), first picture {m['first_ms'] / 1000:.1f} s, "
              f"longest freeze {m['longest_ms'] / 1000:.2f} s, {m['frozen_ms'] / 1000:.2f} s in all, {m['bytes'] / 1e6:.1f} MB "
              f"({', '.join(f'{n} {b / 1e6:.1f}' for b, n in m['largest'])})"
              + ("" if m["settled"] else "\n  still downloading or compiling when the time ran out: these are at least"))
        if a.max_programs and m["programs"] > a.max_programs:
            over.append(f"{url}: {m['programs']:.0f} shader programs, limit {a.max_programs}")
        if a.max_mb and m["bytes"] > a.max_mb * 1e6:
            over.append(f"{url}: {m['bytes'] / 1e6:.1f} MB, limit {a.max_mb}")
    print(f"on {next(iter(got.values()))['gpu'] or 'an unnamed graphics chip'}, {a.runs} runs each, medians")
    if a.json:
        with open(a.json, "w") as f:
            json.dump(got, f, indent=1)
    print("\n".join(f"FAIL {o}" for o in over))
    return 1 if over else 0


if __name__ == "__main__":
    sys.exit(main())
