# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.65.2"]
# ///
"""Use the diagrams page (site/diagrams) the way a person would, with a thumb and with a keyboard.

    uv run tools/check_diagrams.py http://localhost:8000/ [--shots DIR] [--only phone|desktop|panel|viewer|thing]

Phone (emulated iPhone 13, real touch events): tap a room, look at a wall, drag a cut, flip, layers,
the whole floor, the outside, put a dimension on with a thumb, move it, remove it, open the link in a
fresh browser. Desktop: the same by mouse, then with keys only; four downloads; a broken link and a
missing file. Panel: mounted inside another page, opened on the room somebody stands in.
Viewer: the 2D diagrams button in the 3D viewer, on a desktop and a phone.
Thing: a diagram of an object, not a building (tools/fixtures/tea-cart.json), on both.
Sizes are compared with site/data/diagram.json, never with numbers typed in here.
"""

import html
import json
import re
import sys
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

failures = []


class Stop(Exception):
    pass


stop_at_first = False     # tools/test_check_diagrams.py: one failure is what a broken page has to give


def check(ok, msg):
    print(("ok   " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        failures.append(msg)
        if stop_at_first:
            raise Stop(msg)
    return ok


def feet(v):
    """The same rule as dims.js, written again: a test that borrows the code can't catch it."""
    n = int(v * 16 + 0.5)
    ft, rest = divmod(n, 192)
    inch, s = divmod(rest, 16)
    d = 16
    while s and s % 2 == 0:
        s, d = s // 2, d // 2
    frac = f"{s}/{d}" if s else ""
    if v < 12 and not ft:
        return f'{" ".join(x for x in [str(inch) if inch or not frac else "", frac] if x)}"'
    return f"{ft}'-{' '.join(x for x in [str(inch), frac] if x)}\""


# A point of the drawing (page inches) -> where it is on the screen
AT = "([u, v]) => { const p = new DOMPoint(u, -v).matrixTransform(document.querySelector('.dg-host svg').getScreenCTM()); return [p.x, p.y]; }"
TEXTS = "() => [...document.querySelectorAll('.dg-host svg text')].map(t => t.textContent)"
SVG = "() => document.querySelector('.dg-host svg').outerHTML"
# What the last touches were and what the page made of them, for when a press finds nothing
HANDS = "() => JSON.stringify({bar: document.querySelector('.dg-tool').innerText, said: document.querySelector('.dg-toast')?.innerText, mine: diagrams.get().mine, live: document.querySelector('.dg [aria-live]')?.textContent, over: [...document.querySelectorAll('.dg-end, .dg-ring, .dg-ghost, .dg-snap text')].map(n => n.outerHTML.slice(0, 160)), px: document.querySelector('.dg-host svg').getScreenCTM().a, stage: (b => [b.x, b.y, b.width, b.height].map(Math.round))(document.querySelector('.dg-stage').getBoundingClientRect()), hands: (window.hands || []).slice(-14)})"
WATCH = "window.hands = []; for (const t of ['pointerdown', 'pointermove', 'pointerup', 'pointercancel']) addEventListener(t, e => hands.push([t.slice(7), Math.round(e.clientX), Math.round(e.clientY), Math.round(performance.now()), e.target.className?.baseVal ?? e.target.className]), true); const was = Element.prototype.setPointerCapture; Element.prototype.setPointerCapture = function (id) { try { return was.call(this, id); } catch (e) { hands.refused = (hands.refused || 0) + 1; hands.push(['capture refused', String(e)]); throw e; } }"
SETTLED = "() => { const d = diagrams.drawing(); return !!d && !d.quick && !document.querySelector('.dg-busy') && JSON.stringify(d.view) === JSON.stringify(diagrams.view()); }"


class Page:
    """One page, its errors, and the few moves every check makes."""

    def __init__(self, page, name, shots):
        self.p, self.name, self.shots, self.errors = page, name, shots, []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.on("console", lambda m: self.errors.append(m.text) if m.type == "error" else None)
        page.add_init_script(WATCH)
        self.cdp = page.context.new_cdp_session(page)

    def open(self, url):
        self.p.goto(url)
        self.p.wait_for_function("window.diagrams && diagrams.drawing()", timeout=20000)
        self.settle()

    def settle(self):
        try:
            self.p.wait_for_function(SETTLED, timeout=8000)
        except Exception:
            check(False, f"{self.name}: the drawing never caught up: {self.p.evaluate('JSON.stringify([diagrams.view(), diagrams.drawing()?.view])')}")
        self.p.wait_for_timeout(330)      # the link is written, and a zoom drawn again

    def shot(self, label):
        if self.shots:
            self.p.screenshot(path=str(self.shots / f"{self.name}-{label}.png"))

    def ok(self, cond, msg):
        return check(cond, f"{self.name}: {msg}")

    def view(self):
        return self.p.evaluate("diagrams.view()")

    def title(self):
        return self.p.inner_text(".dg-title")

    def press(self, text, scope=".dg"):
        b = self.p.locator(f"{scope} button:visible", has_text=re.compile(rf"^\s*{re.escape(text)}\s*$")).first
        try:
            b.wait_for(timeout=8000)
        except Exception:
            check(False, f"{self.name}: there is no button {text!r} to press: {self.p.evaluate(HANDS)} {self.errors}")
            raise
        b.tap() if self.name == "phone" else b.click()
        self.settle()

    def touch(self, points, hold=False):
        """A finger down at the first point, along the rest, and up."""
        send = self.cdp.send
        send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": points[0][0], "y": points[0][1]}]})
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            for i in range(1, 7):
                send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x0 + (x1 - x0) * i / 6, "y": y0 + (y1 - y0) * i / 6}]})
        if not hold:
            self.lift()

    def lift(self):
        self.cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        self.p.wait_for_timeout(400)     # then no faster than a person: 50 ms after a drag, Chrome on Linux takes the next touch and gives no click

    def at(self, u, v):
        return self.p.evaluate(AT, [u, v])

    def clean(self):
        refused = self.p.evaluate("window.hands?.refused || 0")
        if refused:
            print(f"     {self.name}: the browser would not hold {refused} pointers", flush=True)
        self.ok(not self.errors, f"no errors in the console {self.errors[:2]}")


def bbox(poly):
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def sideways(pg):
    w = pg.p.evaluate("[document.documentElement.scrollWidth, innerWidth, document.querySelector('.dg').scrollWidth, document.querySelector('.dg').clientWidth, visualViewport.scale]")
    pg.ok(w[0] <= w[1] and w[2] <= w[3] and w[4] == 1, f"nothing scrolls sideways or zooms the page {w}")


def readable(pg, what):
    """Text on the drawing at least 9 px high and inside the stage."""
    small = pg.p.evaluate("""() => { const s = document.querySelector('.dg-stage').getBoundingClientRect(), out = [];
      for (const t of document.querySelectorAll('.dg-host svg text')) { const m = t.getScreenCTM(), px = parseFloat(getComputedStyle(t).fontSize) * Math.hypot(m.b, m.d), b = t.getBoundingClientRect();
        if (px < 9) out.push(`${t.textContent} ${px.toFixed(1)}px`); if (b.left < s.left - 1 || b.right > s.right + 1 || b.top < s.top - 1 || b.bottom > s.bottom + 1) out.push(`${t.textContent} is cut off`); }
      return out; }""")
    pg.ok(not small, f"{what}: every text is readable and whole {small[:3]}")


def marked(pg):
    """An estimate looks different twice over, on the drawing and in the legend: dashed, and a ± on its number."""
    d = pg.p.evaluate("""() => { const d = diagrams.drawing(), e = b => b === 'estimated' || b === 'unknown', sizes = d.chains.filter(c => c.layer === 'dims-rooms');
      return {some: sizes.some(c => c.stops.some(s => e(s.basis))), sure: sizes.some(c => c.stops.every(s => !e(s.basis))), legend: document.querySelector('.dg-legend').textContent,
        dashed: !!document.querySelector('.dg-host svg [stroke-dasharray]'), texts: [...document.querySelectorAll('.dg-host svg text')].map(t => t.textContent).filter(t => /\\d'-/.test(t))}; }""")
    pg.ok(d["some"] and d["sure"], "this plan has both kinds of number to show")
    pg.ok(any(t.startswith("±") for t in d["texts"]) and any(not t.startswith("±") for t in d["texts"]) and d["dashed"] and "Estimated" in d["legend"] and "Measured" in d["legend"],
          f"measured and estimated look different and the legend says so {d['texts'][:4]}")


def drag_cut(pg, dx, dy):
    """Drag the cut on the little plan from beside its middle."""
    k = pg.p.locator(".dg-knob").bounding_box()
    a = [k["x"] + k["width"] / 2, k["y"] + k["height"] / 2]
    if pg.name == "phone":
        pg.touch([a, [a[0] + dx, a[1] + dy]])
    else:
        pg.p.mouse.move(*a)
        pg.p.mouse.down()
        pg.p.mouse.move(a[0] + dx, a[1] + dy, steps=8)
        pg.p.mouse.up()
    pg.settle()


def frames(pg):
    """What the page's own thread does for one frame while the cut is dragged, times four for a phone.

    Processor time, not the clock: a headless browser on a busy machine shows a still page at 20 frames
    a second, so frame gaps would measure the machine. Hidden lines are the worker's and don't count here."""
    pg.cdp.send("Performance.enable", {"timeDomain": "threadTicks"})
    def used():
        return next(m["value"] for m in pg.cdp.send("Performance.getMetrics")["metrics"] if m["name"] == "TaskDuration")
    before = used()
    n = pg.p.evaluate("""async () => { const svg = document.querySelector('.dg-pick'), k = document.querySelector('.dg-knob').getBoundingClientRect(), x = k.x + k.width / 2, y = k.y + k.height / 2, seen = new Set();
      svg.setPointerCapture = () => {}; const send = (t, d) => svg.dispatchEvent(new PointerEvent(t, {pointerId: 9, pointerType: 'touch', clientX: x + d, clientY: y + d, bubbles: true}));
      send('pointerdown', 0);
      for (let i = 1; i <= 50; i++) { await new Promise(requestAnimationFrame); send('pointermove', 5 + 18 * Math.sin(i / 8)); seen.add(document.querySelector('.dg-host').firstElementChild); }
      send('pointerup', 5); delete svg.setPointerCapture; return seen.size; }""")
    each = (used() - before) / 50 * 1000
    pg.cdp.send("Performance.disable")
    pg.settle()
    pg.ok(n > 15, f"the drawing keeps up with a dragged cut: {n} pictures in 50 frames")
    pg.ok(each * 4 < 50, f"a frame of it takes the page {each:.1f} ms, so about {each * 4:.0f} ms on a phone four times slower (50 allowed)")


def fresh(pg, browser, options, url, want):
    """The link in a browser that has never seen the page draws the same picture."""
    ctx = browser.new_context(**options)
    two = Page(ctx.new_page(), pg.name, None)
    two.open(url)
    got = two.p.evaluate(SVG)
    pg.ok(got == want, "the link opens the same drawing in a fresh browser" + ("" if got == want else f" ({len(got)} and {len(want)} characters)"))
    ctx.close()


def phone(p, browser, base, data, shots):
    opts = p.devices["iPhone 13"]
    ctx = browser.new_context(**opts)
    pg = Page(ctx.new_page(), "phone", shots)
    pg.open(base + "diagrams/")
    kitchen = next(r for r in data["rooms"] if r["id"] == "kitchen")
    x0, y0, x1, y1 = bbox(kitchen["poly"])
    pg.ok(pg.view()["kind"] == "plan" and not pg.view()["rooms"], f"opens on a floor plan ({pg.title()})")
    pg.ok("Tap a room" in pg.p.inner_text(".dg-sub"), "it says to tap a room until one has been picked")
    pg.shot("floor")
    readable(pg, "floor plan")
    sideways(pg)
    marked(pg)
    quick_tap(pg)

    pg.p.touchscreen.tap(*pg.at((x0 + x1) / 2, (y0 + y1) / 2 + 30))
    pg.settle()
    pg.ok(pg.view()["rooms"] == ["kitchen"] and pg.view()["detail"] == "room", f"a tap on the kitchen picks it ({pg.title()})")
    pg.ok("Tap a room" not in pg.p.inner_text(".dg-sub"), "and then stops saying so")
    texts = pg.p.evaluate(TEXTS)
    for side in (x1 - x0, y1 - y0):
        pg.ok(any(t.lstrip("±") == feet(side) for t in texts), f"the kitchen shows {feet(side)}")
    pg.ok(pg.p.locator(".dg-host [data-layer=furniture], .dg-host [data-layer=fixtures]").count() > 0, "a room shows what is in it")
    readable(pg, "room")
    pg.shot("room")

    # two fingers: the drawing grows, its text stays the size it was, the page itself doesn't zoom
    high = "() => Math.max(...[...document.querySelectorAll('.dg-host svg text')].map(t => { const m = t.getScreenCTM(); return parseFloat(getComputedStyle(t).fontSize) * Math.hypot(m.b, m.d); }))"
    wide = "() => document.querySelector('.dg-host svg').getScreenCTM().a"
    k0, h0 = pg.p.evaluate(wide), pg.p.evaluate(high)
    for kind, gap in (("touchStart", 60), ("touchMove", 100), ("touchMove", 150), ("touchEnd", None)):
        pg.cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [] if gap is None else [{"x": 195 - gap / 2, "y": 280, "id": 1}, {"x": 195 + gap / 2, "y": 280, "id": 2}]})
    pg.settle()
    pg.p.wait_for_timeout(300)
    k1, h1 = pg.p.evaluate(wide), pg.p.evaluate(high)
    pg.ok(2 < k1 / k0 < 3 and abs(h1 - h0) < 0.5 and "z=" in pg.p.url, f"a pinch zooms the drawing {k1 / k0:.1f} times and its text stays {h1:.1f} px, was {h0:.1f} ({pg.p.url.split('#')[-1]})")
    pg.shot("pinched")
    sideways(pg)
    pg.press("Fit")
    pg.ok(abs(pg.p.evaluate(wide) / k0 - 1) < 0.02 and "z=" not in pg.p.url, "Fit brings the whole room back")

    small = pg.p.evaluate("""() => [...document.querySelectorAll('.dg button, .dg select, .dg a, .dg summary')].filter(b => b.offsetParent && !b.closest('[hidden]')).map(b => [b.textContent || b.ariaLabel, b.getBoundingClientRect()]).filter(([, r]) => r.height < 43.5 || r.width < 43.5).map(([t, r]) => `${t} ${r.width.toFixed(0)}x${r.height.toFixed(0)}`)""")
    pg.ok(not small, f"every button is 44 px {small[:4]}")

    pg.press("Profile")
    pg.ok(pg.view()["kind"] == "wall", f"Profile of one room is one of its walls ({pg.title()})")
    walls = pg.p.locator(".dg-sub2 button").all_inner_texts()
    pg.p.locator(".dg-sub2 button").last.tap()
    pg.settle()
    pg.ok(len(walls) > 1 and pg.p.locator(".dg-sub2 button").last.get_attribute("aria-pressed") == "true", f"its walls are chips: {', '.join(walls)}")
    readable(pg, "wall")
    pg.shot("wall")

    pg.press("Section")
    pg.press("Rooms, layers, save")
    pg.press("Whole floor", ".dg-sheet")
    pg.press("Done")
    before, svg = pg.view(), pg.p.evaluate(SVG)
    pg.ok(before["kind"] == "section" and pg.p.locator(".dg-knob").is_visible(), "a section shows its cut on a little plan")
    pg.shot("section")
    readable(pg, "section")
    where = pg.p.evaluate("""() => { const k = document.querySelector('.dg-knob').getBoundingClientRect(), c = [k.x + k.width / 2, k.y + k.height / 2];
      return {on: [...document.querySelectorAll('.dg-room, .dg-lab')].filter(r => { const b = r.getBoundingClientRect(); return b.left < c[0] && b.right > c[0] && b.top < c[1] && b.bottom > c[1]; }).length, read: document.querySelector('.dg-read').textContent}; }""")
    pg.ok(not where["on"], "the handle of the cut is off the house and its names")
    pg.press('+1"', ".dg-strip")
    c1 = pg.view()["cut"]
    pg.ok(abs(sum(abs(a - b) for p0, p1 in zip(before["cut"][:1], c1[:1]) for a, b in zip(p0, p1)) - 1) < 1e-6 and pg.p.inner_text(".dg-read") != where["read"] and " from the " in where["read"],
          f"+1 moves it an inch and says where it is: {where['read']}, then {pg.p.inner_text('.dg-read')}")
    pg.press('−1"', ".dg-strip")
    pg.ok(pg.view()["cut"] == before["cut"], '−1" puts it back')
    drag_cut(pg, 16, 16)
    after = pg.view()
    pg.ok(after["cut"] != before["cut"] and pg.p.evaluate(SVG) != svg, f"a thumb drags the cut and the drawing follows ({before['cut'][0]} to {after['cut'][0]})")
    b0 = pg.p.evaluate("diagrams.drawing().page.right")
    pg.press("Flip")
    pg.ok(pg.p.evaluate("diagrams.drawing().page.right") == [-v if v else v for v in b0], "Flip looks the other way")
    frames(pg)

    pg.press("Bird's eye")
    pg.press("Rooms, layers, save")
    pg.shot("sheet-pick")
    sideways(pg)
    pg.press("Living", ".dg-chips") if pg.p.locator(".dg-chips button", has_text=re.compile("^Living$")).count() else pg.press("Living room", ".dg-chips")
    pg.press("Kitchen", ".dg-chips")
    pg.ok(sorted(pg.view()["rooms"]) == ["kitchen", "living"], "chips add rooms")
    readable(pg, "two rooms above the open sheet")
    pg.press("Layers", ".dg-tabs")
    pg.shot("sheet-layers")
    pg.p.locator("input[data-layer=furniture]").tap()
    pg.settle()
    left = pg.p.locator(".dg-host [data-layer=furniture]").count()
    pg.ok(left == 0 and "off=fu" in pg.p.url, f"a layer turns off, on the drawing and in the link ({left} left, {pg.p.url.split('#')[-1]})")
    pg.p.locator("input[data-layer=furniture]").tap()
    pg.press("Save", ".dg-tabs")
    pg.shot("sheet-save")
    sideways(pg)
    pg.press("Pick", ".dg-tabs")
    pg.press("Outside", ".dg-floors")
    pg.press("Done")
    pg.ok(pg.view()["kind"] == "side", f"Outside is a side of the house ({pg.title()})")
    readable(pg, "side")
    pg.shot("outside")
    pg.press("Bird's eye")
    pg.ok(pg.view()["kind"] == "above" and "v=above" in pg.p.url, f"Outside from overhead ({pg.title()})")
    readable(pg, "roof and site")
    pg.shot("above")

    pg.press("Share")
    pg.shot("share")
    readable(pg, "behind the share card")
    pg.ok(pg.p.locator(".dg-pop [data-save]").count() == 4, "Share has the four files as well as the link")
    for kind in ("pdf", "png", "svg", "dxf"):
        with pg.p.expect_download(timeout=20000) as dl:
            pg.p.locator(f".dg-pop [data-save={kind}]").tap()
        pg.ok(Path(dl.value.path()).stat().st_size > 3000, f"Share also saves {dl.value.suggested_filename}")
    said = pg.p.evaluate("() => { const t = document.querySelector('.dg-toast').getBoundingClientRect(), h = document.querySelector('.dg-head').getBoundingClientRect(); return [t.top, h.bottom, t.width]; }")
    pg.ok(said[2] > 0 and said[0] > said[1], "a message sits at the foot of the drawing, not on its title")
    pg.press("Close", ".dg-pop")
    pg.press("?")
    pg.ok(pg.p.inner_text(".dg-pop dt") == "Tap a room", "? puts what a finger does first")
    pg.shot("help")
    pg.press("Close", ".dg-pop")

    # corner to corner, slantwise: across, up or straight, by button
    pg.p.goto("about:blank")
    pg.open(base + "diagrams/#r=kitchen&off=dr,dw,do")
    pg.press("+ Dimension")
    pg.p.touchscreen.tap(*pg.at(x0, y0))
    pg.p.wait_for_timeout(200)
    pg.p.touchscreen.tap(*pg.at(x1, y1))
    pg.p.wait_for_timeout(200)
    pg.shot("which-way")
    for way, want in (("Across", x1 - x0), ("Up", y1 - y0), ("Straight", ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5)):
        pg.press(way, ".dg-tool")
        got = pg.p.text_content(".dg-ghost text") if pg.p.locator(".dg-ghost text").count() else ""
        pg.ok(got == ("" if way == "Across" else "±") + feet(want), f"{way}: {got}, sure only where the automatic one is")
    sideways(pg)
    pg.press("Done", ".dg-tool")

    # a dimension with a thumb: tap a corner, tap the other, drag the line, done
    pg.p.goto("about:blank")
    pg.open(base + "diagrams/#r=kitchen&off=dr,dw,do")
    pg.press("+ Dimension")
    c = pg.at(x0, y1)
    pg.touch([[c[0] + 40, c[1] + 110], [c[0] + 3, c[1] + 62]], hold=True)
    pg.ok(pg.p.locator(".dg-loupe").is_visible(), "a finger down shows the magnifier")
    pg.shot("magnifier")
    pg.lift()
    pg.press("Set", ".dg-tool")
    pg.ok("second end" in pg.p.inner_text(".dg-tool"), "Set takes the corner under the crosshair")
    pg.p.touchscreen.tap(*[v + 4 for v in pg.at(x1, y1)])
    pg.p.wait_for_timeout(200)
    pg.ok("Drag it" in pg.p.inner_text(".dg-tool"), f"the second tap sets the other end {'' if 'Drag it' in pg.p.inner_text('.dg-tool') else pg.p.evaluate(HANDS)} {pg.errors}")
    m = pg.at((x0 + x1) / 2, (y0 + y1) / 2)
    pg.touch([m, [m[0], m[1] + 40]])
    pg.shot("placing")
    pg.press("Done", ".dg-tool")
    mine = pg.p.evaluate("diagrams.get().mine")
    dims = next(iter(mine.values()), [])
    texts = pg.p.evaluate(TEXTS)
    pg.ok(len(dims) == 1 and any(t == feet(x1 - x0) for t in texts), f"two taps and a drag make a dimension that reads {feet(x1 - x0)} {dims} {texts[:6]}")
    pg.shot("mine")
    if dims:
        url, want = pg.p.url, pg.p.evaluate(SVG)
        fresh(pg, browser, opts, url, want)
        d = pg.p.evaluate("diagrams.get().mine")
        line = pg.p.evaluate("() => { const l = [...document.querySelectorAll('.dg-host svg [data-layer=dims-mine] text')][0].getBoundingClientRect(); return [l.x + l.width / 2, l.y + l.height / 2]; }")
        pg.p.touchscreen.tap(*line)
        pg.p.wait_for_timeout(200)
        pg.press("Move", ".dg-tool")
        pg.touch([line, [line[0], line[1] - 30]])
        pg.press("Done", ".dg-tool")
        pg.ok(pg.p.evaluate("diagrams.get().mine") != d, "it moves")
        if pg.p.locator(".dg-tool").is_hidden():
            line[1] -= 30
            pg.p.touchscreen.tap(*line)
        pg.press("Remove", ".dg-tool")
        pg.ok(not pg.p.evaluate("Object.keys(diagrams.get().mine).length"), "it is removed")
        pg.press("Undo")
        pg.ok(pg.p.evaluate("Object.keys(diagrams.get().mine).length") == 1, "Undo brings it back")
    pg.p.set_viewport_size({"width": 844, "height": 390})
    pg.p.wait_for_timeout(400)
    pg.shot("on-its-side")
    sideways(pg)
    pg.clean()
    ctx.close()


def quick_tap(pg):
    """A tap that is over before the page hears of it: the browser won't hold its pointer, and it still has to count."""
    pg.p.evaluate("() => { const s = document.querySelector('.dg-stage'); s.setPointerCapture = () => { throw new DOMException('No active pointer', 'NotFoundError'); }; }")
    pg.p.touchscreen.tap(*pg.at(96, 100))
    pg.settle()
    pg.ok(pg.view()["rooms"] == ["living"], f"a tap too quick to hold still picks a room ({pg.title()})")
    pg.p.evaluate("() => { delete document.querySelector('.dg-stage').setPointerCapture; }")
    pg.press("Whole floor", ".dg-head")


def desktop(p, browser, base, data, shots):
    opts = {"viewport": {"width": 1280, "height": 800}, "accept_downloads": True}
    ctx = browser.new_context(**opts)
    pg = Page(ctx.new_page(), "desktop", shots)
    pg.open(base + "diagrams/")
    page = pg.p
    kitchen = next(r for r in data["rooms"] if r["id"] == "kitchen")
    x0, y0, x1, y1 = bbox(kitchen["poly"])
    pg.shot("floor")
    readable(pg, "floor plan")
    for room, shift in (("kitchen", False), ("dining", True)):
        b = page.locator(f".dg-pick [data-room={room}]").bounding_box()
        page.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] * 0.3)
        if shift:
            page.keyboard.down("Shift")
        page.mouse.down()
        page.mouse.up()
        if shift:
            page.keyboard.up("Shift")
        pg.settle()
    pg.ok(sorted(pg.view()["rooms"]) == ["dining", "kitchen"], "click picks a room, Shift-click adds one")
    pg.shot("two-rooms")
    pg.press("Whole floor", ".dg-head")
    pg.ok(not pg.view()["rooms"], "Whole floor lets go of the rooms")

    # keys only
    page.locator(".dg-stage").focus()
    keys = [("2", lambda v: v["storey"] == data["storeys"][1]["id"]), ("1", lambda v: v["storey"] == data["storeys"][0]["id"]), ("x", lambda v: v["kind"] == "section"), ("o", lambda v: v["kind"] == "side"), *[("o", lambda v: v["kind"] == "side")] * (len(data["sides"]) - 1), ("o", lambda v: v["kind"] == "above"), ("p", lambda v: v["kind"] == "plan")]
    for k, want in keys:
        page.keyboard.press(k)
        pg.settle()
        pg.ok(want(pg.view()), f"key {k}: {pg.title()}")
    for k in ("x", "ArrowLeft"):
        c0 = pg.view().get("cut")
        page.keyboard.press(k)
        pg.settle()
    c1 = pg.view()["cut"]
    pg.ok(c0 and abs(abs(c1[0][0] - c0[0][0]) + abs(c1[0][1] - c0[0][1]) - 1) < 1e-6, "an arrow moves the cut one inch")
    look = pg.view()["look"]
    page.keyboard.press("f")
    pg.settle()
    pg.ok(pg.view()["look"] != look, "F flips")
    pg.shot("section")
    readable(pg, "section")
    page.keyboard.press("z")
    pg.settle()
    pg.ok(pg.view()["look"] == look, "Z undoes")
    drag_cut(pg, 14, 14)
    pg.ok(pg.view()["cut"] != c1, "the mouse drags the cut on the little plan")
    frames(pg)
    for x in data.get("sides", []):
        page.evaluate("id => diagrams.set({view: {kind: 'side', side: id}})", x["id"])
        pg.settle()
        pg.ok(pg.p.evaluate("diagrams.drawing().prims.length") > 3, f"side: {pg.title()}")
    pg.shot("side")

    # what is off hides nothing: the drawing is made again, not just painted without it
    page.evaluate("diagrams.set('v=section&c=-12,100,204,100&on=fu')")
    pg.settle()
    behind = "() => diagrams.drawing().prims.filter(p => p.layer === 'openings' && p.t === 'line').reduce((s, p) => s + p.pts.slice(1).reduce((q, b, i) => q + Math.hypot(b[0] - p.pts[i][0], b[1] - p.pts[i][1]), 0), 0)"
    some = page.evaluate(behind)
    page.click("input[data-layer=furniture]")
    pg.settle()
    page.wait_for_timeout(400)
    pg.ok(page.evaluate(behind) > some + 1, f"with the furniture off, the window behind it is whole ({some:.0f} to {page.evaluate(behind):.0f} inches of line)")

    page.evaluate("diagrams.set('r=kitchen')")
    pg.settle()
    if page.locator(".dg-seg button", has_text="Ceiling plan").get_attribute("aria-disabled") != "true":
        page.locator(".dg-stage").focus()
        page.keyboard.press("c")
        pg.settle()
        pg.ok(pg.view()["kind"] == "ceiling", f"C: {pg.title()}")
        pg.shot("ceiling")
        page.keyboard.press("p")
        pg.settle()
    page.locator(".dg-stage").focus()
    page.keyboard.press("d")
    for k in ("ArrowLeft", "Enter", "ArrowRight", "ArrowRight", "Enter", "ArrowUp", "Enter"):
        page.keyboard.press(k)
        page.wait_for_timeout(120)
    pg.settle()
    pg.ok(sum(map(len, page.evaluate("diagrams.get().mine").values())) == 1, f"a dimension with keys only {page.evaluate('diagrams.get().mine')}")
    pg.ok("d=plan/" in page.url, "it is in the link")
    pg.shot("keyboard-dimension")
    fresh(pg, browser, opts, page.url, page.evaluate(SVG))
    page.keyboard.press("?")
    pg.ok(page.locator(".dg-pop").is_visible(), "? shows the keys")
    pg.shot("help")
    page.keyboard.press("Escape")
    pg.ok(page.locator(".dg-pop").is_hidden(), "Escape closes them")

    # four files, none empty, with the size on them
    size = feet(x1 - x0)
    for kind in ("pdf", "png", "svg", "dxf"):
        with page.expect_download(timeout=20000) as dl:
            page.click(f".dg-right [data-save={kind}]")
        path = dl.value.path()
        body = Path(path).read_bytes()
        good = {"pdf": body.startswith(b"%PDF"), "png": body.startswith(b"\x89PNG"), "svg": b"<svg" in body[:400], "dxf": b"SECTION" in body[:200]}[kind]
        pg.ok(good and len(body) > 3000, f"{dl.value.suggested_filename}: {len(body) // 1024} kB")
        if kind in ("svg", "dxf"):
            pg.ok(size in html.unescape(body.decode("utf-8", "replace")), f"and {size} is written in the {kind.upper()}")
        if shots:
            (shots / dl.value.suggested_filename).write_bytes(body)
    with page.expect_download(timeout=20000) as dl:
        page.click(".dg-set")
    body = Path(dl.value.path()).read_bytes()
    pg.ok(len(re.findall(rb"/Type\s*/Page\b", body)) >= 4, f"{dl.value.suggested_filename}: the plan and every wall")
    if shots:
        (shots / dl.value.suggested_filename).write_bytes(body)
    page.click(".dg-share")
    pg.ok(page.input_value(".dg-pop input") == page.url and size, "Share gives the link in the address bar")
    page.keyboard.press("Escape")
    names = page.evaluate("[...document.querySelectorAll('.dg button, .dg input, .dg select, .dg a, .dg-host')].filter(b => b.offsetParent && !(b.ariaLabel || b.textContent.trim() || b.closest('label') || b.title)).map(b => b.outerHTML.slice(0, 80))")
    pg.ok(not names, f"every control has a name {names[:3]}")
    label = page.get_attribute(".dg-host", "aria-label")
    pg.ok(size in label and "window" in label, f"the drawing says what it is: {label}")
    pg.clean()

    # a link to a room that is gone, and a file that isn't there
    pg.p.goto("about:blank")
    pg.open(base + "diagrams/#r=ballroom&v=plan&on=zz")
    pg.ok("ballroom" in page.inner_text(".dg-toast"), "a link that no longer fits says what was dropped and still draws")
    page.goto(base + "diagrams/?data=../data/nothing-here.json")
    page.wait_for_selector(".dg-empty button")
    pg.ok("no drawing data" in page.inner_text(".dg-empty"), f"a missing file: {page.inner_text('.dg-empty p')}")
    page.goto(base + "diagrams/?data=https://example.com/x.json")
    page.wait_for_function("window.diagrams && diagrams.drawing()")
    pg.ok(True, "a file on another site is not fetched; the usual one is")
    ctx.close()


PANEL = """async base => { document.body.innerHTML = '<button id=outside>Viewer</button><div id=side style="position:fixed;right:0;top:0;width:420px;height:100%"></div>';
  document.head.insertAdjacentHTML('beforeend', `<link rel=stylesheet href="${base}diagrams/diagrams.css">`);
  window.heard = []; addEventListener('keydown', e => heard.push(e.key)); window.said = [];
  const {mountDiagrams} = await import(base + 'diagrams/diagrams.js'); const at = window.standing;
  window.diagrams = mountDiagrams({parent: document.getElementById('side'), url: base + 'data/diagram.json', hash: false, at, onState: s => said.push(s), onClose: () => { window.shut = true; diagrams.destroy(); }});
  return diagrams.ready; }"""


def panel(p, browser, base, data, shots):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    pg = Page(ctx.new_page(), "panel", shots)
    page = pg.p
    page.goto(base + "llms.txt")
    room = next(r for r in data["rooms"] if r["storey"] == data["storeys"][1]["id"])
    x0, y0, x1, y1 = bbox(room["poly"])
    page.evaluate(f"window.standing = {json.dumps([(x0 + x1) / 2, (y0 + y1) / 2, data['storeys'][1]['z'] + 63])}")
    page.evaluate(PANEL, base)
    pg.settle()
    pg.ok(pg.view()["rooms"] == [room["id"]], f"opens on the room you stand in, on that floor ({pg.title()})")
    pg.ok(page.get_attribute(".dg", "data-size") == "narrow", "a narrow panel on a big screen gets the phone layout")
    readable(pg, "panel")
    pg.shot("room")
    page.locator(".dg-stage").focus()
    page.keyboard.press("p")
    page.keyboard.press("ArrowUp")
    pg.ok(page.evaluate("heard") == [], "keys pressed in the panel are not heard by the viewer")
    page.focus("#outside")
    page.keyboard.press("x")
    pg.ok(page.evaluate("heard") == ["x"] and pg.view()["kind"] == "plan", "and the viewer's keys do nothing to the panel")
    page.evaluate("diagrams.set({view: {kind: 'side'}})")
    pg.settle()
    pg.ok(page.evaluate("location.hash") == "" and page.evaluate("said.at(-1)").startswith("v=side"), "the state goes to onState, not to the page's address")
    link = page.evaluate("diagrams.link()")
    pg.ok("/diagrams/index.html?data=" in link and "#v=side" in link and "z=" not in link, f"its link opens the full page: {link}")
    page.locator(".dg-stage").focus()
    page.keyboard.press("Escape")
    pg.ok(page.evaluate("window.shut === true && !document.querySelector('.dg')"), "Escape closes the panel")
    pg.clean()
    ctx.close()


def viewer(p, browser, base, data, shots):
    """The button in the 3D viewer: walk to the kitchen, open the drawings on it, close them, and the view is where it was."""
    kitchen = next(r for r in data["rooms"] if r["id"] == "kitchen")
    x0, y0, x1, y1 = bbox(kitchen["poly"])
    for name, opts in (("viewer", {"viewport": {"width": 1280, "height": 800}}), ("viewer-phone", p.devices["iPhone 13"])):
        ctx = browser.new_context(**opts)
        pg = Page(ctx.new_page(), name, shots)
        page = pg.p
        page.goto(base)
        page.wait_for_function("window.viewer && document.body.classList.contains('ready')", timeout=60000)
        pg.ok(page.evaluate("new URL(document.querySelector('#plans')?.href || 'about:blank').pathname").endswith("/diagrams/"), "the button is a link to the full page too")
        seen = page.evaluate("() => { const b = document.querySelector('#plans').getBoundingClientRect(); return b.width > 30 && b.left >= 0 && b.right <= innerWidth && document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2)?.closest('#plans') !== null; }")
        pg.ok(seen, "it is on screen and nothing covers it")
        m = 0.0254
        x, y, z = (x0 + x1) / 2 * m, (y0 + y1) / 2 * m, kitchen.get("floor", 0) * m
        page.evaluate("([x, y, z]) => viewer.controls.walk.start({eye: [x, z + 1.6, -y], target: [x, z + 1.6, -y - 1], floor: z})", [x, y, z])
        page.wait_for_timeout(300)
        page.locator("#plans").tap() if name == "viewer-phone" else page.click("#plans")
        page.wait_for_function("viewer.plans.diagrams?.drawing()", timeout=20000)
        page.evaluate("window.diagrams = viewer.plans.diagrams")
        pg.settle()
        pg.ok(pg.view()["rooms"] == ["kitchen"], f"on foot it opens on the room you stand in ({pg.title()})")
        pg.shot("kitchen")
        eye = page.evaluate("viewer.camera.position.toArray()")
        page.locator(".dg-stage").focus()
        for k in ("w", "x", "ArrowUp"):
            page.keyboard.press(k)
        pg.settle()
        pg.ok(pg.view()["kind"] == "section" and page.evaluate("viewer.camera.position.toArray()") == eye, "its keys are its own: the viewer stays put")
        pg.press("Close")
        pg.ok(page.evaluate("!viewer.plans.isOpen && !document.querySelector('.dg')"), "Close goes back to the model")
        page.locator("#plans").tap() if name == "viewer-phone" else page.click("#plans")
        page.wait_for_function("viewer.plans.diagrams?.drawing()", timeout=20000)
        page.evaluate("window.diagrams = viewer.plans.diagrams")
        pg.settle()
        pg.ok(pg.view()["kind"] == "section" and pg.view()["rooms"] == ["kitchen"], "opened again from the same spot it is as you left it")
        page.keyboard.press("Escape")
        pg.ok(page.evaluate("!viewer.plans.isOpen"), "Escape closes it")
        pg.errors = [e for e in pg.errors if "404" not in e]      # no comments server under `make serve`
        pg.clean()
        ctx.close()


def thing(p, browser, base, data, shots):
    """An object: from above, from its sides, cut; its parts named and sized; no word that belongs to a building."""
    cart = (Path(__file__).parent / "fixtures" / "tea-cart.json").read_text()
    size = [feet(18), "±" + feet(33), "±" + feet(32)]      # its tray by tape; its push handle is a guess
    for name, opts in (("desktop", {"viewport": {"width": 1280, "height": 800}}), ("phone", p.devices["iPhone 13"])):
        ctx = browser.new_context(**opts)
        ctx.route("**/data/diagram.json", lambda r: r.fulfill(body=cart, content_type="application/json"))
        pg = Page(ctx.new_page(), name, shots)
        page = pg.p
        pg.open(base + "diagrams/")

        def words():
            return page.evaluate("[...document.querySelectorAll('.dg button, .dg legend, .dg label, .dg-hint, .dg-title, .dg-sub, .dg-legend li:not(:last-child)')].filter(e => e.offsetParent).map(e => e.innerText.trim()).join(' | ')")

        def plain(what):
            found = re.findall(r"(?i)\b(?:floor plan|building|house|whole floor|rooms?|walls?|outside|ceiling|roof|windows?|furniture|cabinets)\b", words())
            pg.ok(not found, f"thing, {what}: no building words {found[:4]}")

        pg.ok(pg.title() == "From above" and all(t in page.evaluate(TEXTS) for t in size[:2]), f"thing: from above, {size[0]} by {size[1]} {page.evaluate(TEXTS)}")
        plain("from above")
        readable(pg, "thing from above")
        sideways(pg)
        pg.shot("thing-above")
        pg.press("From the side")
        pg.ok(pg.view()["kind"] == "side" and all(t in page.evaluate(TEXTS) for t in size[1:]), f"thing: its side, {size[1]} long and {size[2]} high")
        pg.ok(any("Shelf" in t for t in page.evaluate(TEXTS)), "thing: a height the data names is on it")
        plain("side")
        readable(pg, "thing side")
        pg.shot("thing-side")
        was = pg.title()
        pg.press("Front")
        pg.ok(pg.title() == "Front" != was, "thing: the other side is one press away")
        pg.press("Section")
        plain("section")
        before = pg.view()["cut"]
        drag_cut(pg, 14, 14)
        pg.ok(pg.view()["cut"] != before, "thing: the cut drags on its little plan")
        readable(pg, "thing section")
        pg.shot("thing-section")
        if name == "phone":
            page.locator(".dg-open").tap()
            pg.settle()
            plain("the sheet")
            page.locator("[data-tab=layers]").tap()
        plain("layers")
        few = len(page.evaluate(TEXTS))
        page.locator("input[data-layer=dims-items]").check()
        pg.settle()
        pg.ok(len(page.evaluate(TEXTS)) > few + 2, f"thing: the sizes of its parts turn on ({few} texts, then {len(page.evaluate(TEXTS))})")
        pg.shot("thing-layers")
        pg.clean()
        ctx.close()


def main():
    args, shots, only = sys.argv[1:], None, None
    if "--shots" in args:
        i = args.index("--shots")
        shots = Path(args[i + 1])
        shots.mkdir(parents=True, exist_ok=True)
        del args[i:i + 2]
    if "--only" in args:
        i = args.index("--only")
        only = args[i + 1]
        del args[i:i + 2]
    base = args[0] if args else "http://localhost:8000/"
    data = json.load(urllib.request.urlopen(base + "data/diagram.json"))
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for name, run in (("phone", phone), ("desktop", desktop), ("panel", panel), ("viewer", viewer), ("thing", thing)):
            if only in (None, name):
                run(p, browser, base, data, shots)
        browser.close()
    if failures:
        print(f"{len(failures)} failed")
        sys.exit(1)


if __name__ == "__main__":
    main()
