# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.65.2"]
# ///
"""Use the mini map (site/minimap) like a person would, on a desktop and on a phone.

    uv run tools/check_minimap.py http://localhost:8000/ [--shots DIR]

Taps rooms on both floors, the porch, the yard and the rear-door point, and checks each tap
ends in Walk, standing on that floor at that spot, with the map's marker there too. A tap on
a neighbor's house must not put you inside it. On the phone the map starts as a "Map" pill,
opens clear of the walk pad, and the big map folds back after a pick. Then the same in short
windows (a phone on its side, a shallow desktop window), where the plan once had no height at
all, and with the map made smaller by the page around it. Headless WebGL is slow, so it waits
on state, never on a fixed time.
"""

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

from engine import launch, safe_area

failures = []


def check(ok, msg):
    print(("ok   " if ok else "FAIL ") + msg)
    if not ok:
        failures.append(msg)


# map coordinates -> where that is on the screen
AT = """([x, y]) => { const svg = document.querySelector('.mm-map'), p = new DOMPoint(x, -y).matrixTransform(svg.getScreenCTM()); return [p.x, p.y]; }"""
CENTROID = """id => { const m = viewer.contract.minimap, e = [...m.rooms, ...m.places].find(e => e.id === id);
  if (!e.poly) return e.at; let a = 0, cx = 0, cy = 0;
  for (let i = 0, j = e.poly.length - 1; i < e.poly.length; j = i++) { const w = e.poly[j][0] * e.poly[i][1] - e.poly[i][0] * e.poly[j][1]; a += w; cx += (e.poly[j][0] + e.poly[i][0]) * w; cy += (e.poly[j][1] + e.poly[i][1]) * w; }
  return [cx / (3 * a), cy / (3 * a)]; }"""
INSIDE = """([id, x, y]) => { const m = viewer.contract.minimap, e = [...m.rooms, ...m.places].find(e => e.id === id);
  if (!e.poly) return Math.hypot(x - e.at[0], y - e.at[1]) < 0.2; let hit = false;
  for (let i = 0, j = e.poly.length - 1; i < e.poly.length; j = i++) { const [x0, y0] = e.poly[i], [x1, y1] = e.poly[j];
    if ((y0 > y) !== (y1 > y) && x < x0 + (y - y0) * (x1 - x0) / (y1 - y0)) hit = !hit; }
  return hit; }"""


def go(page, label, sheet, place, floor, tap, off=(0.0, 0.0)):
    """Pick a sheet, tap a place on the map, and check the walk that follows."""
    page.click(f".mm-tabs button[data-sheet='{sheet}']")
    page.wait_for_function(f"viewer.map.sheet() === '{sheet}'")
    if not tap:
        page.keyboard.press("Escape")      # desktop: start each pick from a stop; the phone goes walk to walk
    c = page.evaluate(CENTROID, place)
    x, y = page.evaluate(AT, [c[0] + off[0], c[1] + off[1]])
    (page.touchscreen.tap if tap else page.mouse.click)(x, y)
    try:
        page.wait_for_function("viewer.controls.walk.on && viewer.controls.walk.probe().floorY != null", timeout=20000)
    except Exception:
        pass
    pr = page.evaluate("viewer.controls.walk.probe()")
    check(pr["walking"], f"{label}: tapping {place} starts Walk")
    cam = page.evaluate("[viewer.camera.position.x, -viewer.camera.position.z, viewer.camera.position.y]")
    check(page.evaluate(INSIDE, [place, cam[0], cam[1]]), f"{label}: standing in {place} ({cam[0]:.2f}, {cam[1]:.2f})")
    want = floor if floor is not None else page.evaluate("([x, y]) => viewer.groundAt(x, y)", cam[:2])
    check(want is not None and abs(cam[2] - want - 1.6) < 0.08 and abs((pr["floorY"] or 0) - want) < 0.08,
          f"{label}: on the floor there (eye {cam[2]:.2f}, floor {want})")
    try:   # the marker moves on the next frame
        page.wait_for_function("""([x, y]) => { const m = /translate\\(([-\\d.]+),([-\\d.]+)\\)/.exec(document.querySelector('.mm-you').getAttribute('transform') || '');
          return !!m && Math.hypot(m[1] - x, -m[2] - y) < 0.1; }""", arg=cam[:2], timeout=20000)
        marked = True
    except Exception:
        marked = False
    check(marked, f"{label}: the map's marker is there too")
    return cam


# is a neighbor's house over your head? Judged from the model itself, not with the page's own way to find a floor
NEXT_DOOR = """() => { const {THREE, camera, root} = viewer, down = new THREE.Raycaster(camera.position.clone().setY(100), new THREE.Vector3(0, -1, 0));
  const roof = down.intersectObject(root.getObjectByName('context'), true)[0]; return !!roof && roof.point.y > camera.position.y; }"""

ROOM_AHEAD = """() => { const {THREE, camera, root} = viewer; return new THREE.Raycaster(camera.position, camera.getWorldDirection(new THREE.Vector3())).intersectObject(root, true)[0]?.distance ?? 99; }"""


def next_door(page, label, tap, shots):
    """The neighbors' houses are plain blocks let into the ground, with one-sided faces: from above there's a roof, and then lawn."""
    for what, at, beside in (("the middle of a neighbor's house", (5.8, 5.6), False), ("the front corner of one", (5.6, 0.4), True)):
        page.click(".mm-tabs button[data-sheet='lot']")
        page.wait_for_function("viewer.map.sheet() === 'lot'")
        if not tap:
            page.keyboard.press("Escape")
        x, y = page.evaluate(AT, at)
        (page.touchscreen.tap if tap else page.mouse.click)(x, y)
        try:   # on foot, and no more than a step or two from where you tapped
            page.wait_for_function("([x, y]) => viewer.controls.walk.on && Math.hypot(viewer.camera.position.x - x, -viewer.camera.position.z - y) < 1.2", arg=at, timeout=20000)
            there = True
        except Exception:
            there = False
        cam = page.evaluate("[viewer.camera.position.x, -viewer.camera.position.z, viewer.camera.position.y]")
        check(there and not page.evaluate(NEXT_DOOR), f"{label}: a tap on {what} doesn't put you inside it (eye at {cam[0]:.2f}, {cam[1]:.2f}, {cam[2]:.2f} up)")
        check((cam[2] < 1.5) == beside, f"{label}: {'beside it, on the ground' if beside else 'on its roof'}")
        check(page.evaluate(ROOM_AHEAD) > 1, f"{label}: with something to see, not a wall in your face")
        if shots:
            page.wait_for_timeout(500)
            page.screenshot(path=str(shots / f"minimap-{label}-next-door-{'edge' if beside else 'middle'}.png"))


def ready(page, base, query=""):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base + query)
    page.wait_for_function("window.viewer && document.body.classList.contains('ready')", timeout=90000)
    return errors


FIRST, SECOND = 0.0, 3.048
STOPS = [("first", "kitchen", FIRST, (0.0, 0.0)), ("second", "front-bedroom", SECOND, (0.9, -0.8)), ("second", "study", SECOND, (0.0, 0.0)),
         ("first", "living", FIRST, (-1.0, 0.6)), ("lot", "porch", None, (0.8, 0.3)), ("lot", "yard", None, (0.5, 2.0)), ("lot", "rear-door", None, (0.0, 0.0))]


ON_TOP = """sel => { const e = document.querySelector(sel); if (!e) return false; const b = e.getBoundingClientRect(); if (!b.width) return false;
  const top = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2); return !!top && (top === e || e.contains(top)); }"""
OVERLAP = """([a, b]) => { const A = document.querySelector(a)?.getBoundingClientRect(), B = document.querySelector(b)?.getBoundingClientRect();
  return !!A && !!B && A.width > 0 && B.width > 0 && A.left < B.right && B.left < A.right && A.top < B.bottom && B.top < A.bottom; }"""


def desktop(browser, base, shots):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    errors = ready(page, base, "?view=street")
    check(page.is_visible(".mm-map"), "desktop: the map is open on a first visit")
    check(page.locator(".mm-tabs button").count() == 3, "desktop: a tab per sheet")
    box, title, panel = (page.locator(s).bounding_box() for s in (".mm-card", "#compass", "#panel"))
    check(box["y"] >= title["y"] + title["height"] and box["x"] + box["width"] < panel["x"], "desktop: clear of the title, the compass and the panel")
    page.wait_for_timeout(500)
    if shots:
        page.screenshot(path=str(shots / "minimap-desktop-street.png"))
    for sheet, place, floor, off in STOPS:
        go(page, "desktop", sheet, place, floor, False, off)
        if shots and place in ("kitchen", "front-bedroom", "porch"):
            page.wait_for_timeout(500)
            page.screenshot(path=str(shots / f"minimap-desktop-{place}.png"))
    check(page.is_visible(".vc-pad") and not page.evaluate(OVERLAP, [".mm-card", ".vc-pad"]), "desktop: walking, the map is clear of the walk pad")
    next_door(page, "desktop", False, shots)
    # the house on the lot sheet opens its plan
    page.click(".mm-tabs button[data-sheet='lot']")
    x, y = page.evaluate(AT, page.evaluate("viewer.contract.minimap.focus"))
    page.mouse.click(x, y)
    check(page.evaluate("viewer.map.sheet()") == "first", "desktop: tapping the house on the lot sheet opens the first floor")
    # the marker turns with the camera
    page.evaluate("window.m0 = document.querySelector('.mm-you').getAttribute('transform')")
    page.keyboard.down("ArrowLeft")
    try:
        page.wait_for_function("document.querySelector('.mm-you').getAttribute('transform') !== window.m0", timeout=20000)
        turned = True
    except Exception:
        turned = False
    page.keyboard.up("ArrowLeft")
    check(turned, "desktop: the marker turns when you do")
    # bigger, closed, open again; the choice survives a reload
    page.click(".mm-size")
    check(page.evaluate("viewer.map.el.dataset.state") == "big", "desktop: the arrows make it bigger")
    go(page, "desktop, bigger", "first", "dining", FIRST, False)
    check(page.evaluate("viewer.map.el.dataset.state") == "big", "desktop: there's room for it, so it stays bigger after a pick")
    page.set_viewport_size({"width": 756, "height": 720})
    fits(page, "desktop 756x720, bigger", PAGE)
    if shots:
        page.screenshot(path=str(shots / "minimap-desktop-756x720-big.png"))
    page.set_viewport_size({"width": 1280, "height": 900})
    page.click(".mm-close")
    check(page.is_visible(".mm-pill") and not page.is_visible(".mm-map"), "desktop: closing leaves a Map pill")
    page.reload()
    page.wait_for_function("window.viewer && document.body.classList.contains('ready')", timeout=90000)
    check(page.is_visible(".mm-pill"), "desktop: closed is remembered")
    page.click(".mm-pill")
    check(page.is_visible(".mm-map"), "desktop: the pill opens it")
    check(not errors, f"desktop: no page errors {errors[:2]}")
    page.close()


# start walking in a room, whatever the map shows
WALK_IN = """id => { const m = viewer.contract.minimap, r = m.rooms.find(r => r.id === id), n = r.poly.length, x = r.poly.reduce((s, p) => s + p[0], 0) / n, y = r.poly.reduce((s, p) => s + p[1], 0) / n;
  viewer.controls.walk.start({eye: [x, r.floor + m.eye, -y], target: [x, r.floor + m.eye, -y - 3], floor: r.floor}); }"""


def follows(browser, base):
    """The map turns to your floor when you come onto one, and leaves a sheet you open yourself alone."""
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    errors = ready(page, base, "?view=street")

    def sheet():
        page.evaluate(FRAMES)
        return page.evaluate("viewer.map.sheet()")

    page.click(".mm-tabs button[data-sheet='lot']")
    check(sheet() == "lot", "follow: looking around, the map stays where you put it")
    page.evaluate(WALK_IN, "front-bedroom")
    check(sheet() == "second", f"follow: a walk that starts upstairs turns the map to that floor ({sheet()})")
    page.click(".mm-tabs button[data-sheet='first']")
    page.evaluate("window.p0 = viewer.camera.position.clone()")
    page.keyboard.down("w")
    page.wait_for_function("viewer.camera.position.distanceTo(p0) > 0.4", timeout=20000)
    page.keyboard.up("w")
    check(sheet() == "first", f"follow: a sheet you open yourself stays while you walk on ({sheet()})")
    page.click(".mm-tabs button[data-sheet='lot']")
    page.evaluate(WALK_IN, "kitchen")   # downstairs, still on foot
    check(sheet() == "first", f"follow: on another floor the map turns to it ({sheet()})")
    page.click(".mm-close")
    page.evaluate(WALK_IN, "front-bedroom")
    page.evaluate(FRAMES)
    page.click(".mm-pill")
    check(sheet() == "second", f"follow: opened again after the stairs, it shows the floor you're on ({sheet()})")
    page.click(".mm-tabs button[data-sheet='lot']")
    page.click(".mm-close")
    page.evaluate("viewer.controls.walk.stop()")
    page.evaluate(FRAMES)
    page.evaluate(WALK_IN, "front-bedroom")
    page.evaluate(FRAMES)
    page.click(".mm-pill")
    check(sheet() == "second", f"follow: and after a new walk on that floor, started while it was closed ({sheet()})")
    page.evaluate(WALK_IN, "kitchen")
    page.evaluate(FRAMES)
    page.click(".mm-tabs button[data-sheet='lot']")
    page.evaluate("viewer.controls.walk.start({eye: [1, 1.6, -24.4], target: [3.2, 1.6, -14], floor: 0})")
    check(sheet() == "lot", f"follow: out in the yard it stays on the lot ({sheet()})")
    page.evaluate(WALK_IN, "kitchen")
    check(sheet() == "first", f"follow: and back inside it turns to that floor, the one you left too ({sheet()})")
    page.evaluate("viewer.controls.walk.stop()")
    page.click(".mm-tabs button[data-sheet='second']")
    check(sheet() == "second", f"follow: when you stop walking it leaves the map alone ({sheet()})")
    page.evaluate(WALK_IN, "kitchen")
    check(sheet() == "first", f"follow: and the next walk turns it again ({sheet()})")
    check(not errors, f"follow: no page errors {errors[:2]}")
    page.close()


def phone(p, browser, base, shots):
    page = browser.new_page(**p.devices["iPhone 13"])
    errors = ready(page, base, "?view=street")
    check(page.is_visible(".mm-pill") and not page.is_visible(".mm-map"), "phone: the map starts as a pill")
    if shots:
        page.screenshot(path=str(shots / "minimap-phone-pill.png"))
    page.tap(".mm-pill")
    check(page.is_visible(".mm-map"), "phone: the pill opens the map")
    w = page.locator(".mm-card").bounding_box()
    check(w["x"] >= 0 and w["x"] + w["width"] <= 390 and w["width"] <= 200, f"phone: the open map is small and on screen ({w['width']:.0f} px)")
    for sheet, place, floor, off in STOPS[:5]:
        go(page, "phone", sheet, place, floor, True, off)
        if shots and place in ("kitchen", "front-bedroom", "porch"):
            page.wait_for_timeout(500)
            page.screenshot(path=str(shots / f"minimap-phone-{place}.png"))
    for sel, what in ((".vc-stick", "joystick"), (".vc-rise", "up/down"), (".vc-finish", "Stop walking")):
        check(page.evaluate(ON_TOP, sel), f"phone: walking, the {what} is on top")
        check(not page.evaluate(OVERLAP, [".mm-card", sel]), f"phone: the map is clear of the {what}")
    check(not page.evaluate(OVERLAP, [".mm-card", ".vc-hint-touch"]), "phone: the map is clear of the hint")
    next_door(page, "phone", True, shots)
    # bigger: nearly the full width; a pick folds it back so you see where you landed
    page.tap(".mm-size")
    page.wait_for_function("viewer.map.el.dataset.state === 'big'")
    page.wait_for_timeout(300)
    big = page.locator(".mm-card").bounding_box()
    check(big["width"] > 330, f"phone: bigger fills the width ({big['width']:.0f} px)")
    if shots:
        page.screenshot(path=str(shots / "minimap-phone-big.png"))
    go(page, "phone big", "first", "dining", FIRST, True)
    check(page.evaluate("viewer.map.el.dataset.state") == "open", "phone: the big map folds back after a pick")
    page.set_viewport_size({"width": 390, "height": 844})
    crowded(page, "phone 390x844")
    page.tap(".mm-close")
    check(page.is_visible(".mm-pill"), "phone: close leaves the pill")
    check(not errors, f"phone: no page errors {errors[:2]}")
    page.close()


def fits(page, label, clear_of):
    """The open map has a plan you can read and hit, all of it on screen, and covers none of these."""
    page.wait_for_timeout(300)   # the plan is drawn to its box on the next frame
    card, plan, win = page.locator(".mm-card").bounding_box(), page.locator(".mm-map").bounding_box(), page.viewport_size
    check(plan["height"] >= 100 and plan["width"] >= 90, f"{label}: the plan is {plan['width']:.0f} by {plan['height']:.0f} px")
    check(card["x"] >= 0 and card["y"] >= 0 and card["x"] + card["width"] <= win["width"] and card["y"] + card["height"] <= win["height"], f"{label}: the map is all on screen")
    covered = [what for sel, what in clear_of.items() if page.evaluate(OVERLAP, [".mm-card", sel])]
    check(not covered, f"{label}: the map covers nothing{' but ' + ', '.join(covered) if covered else ''}")


# the row of floors with names as long as real ones, and what in it a finger can't get at: a tab the row cuts off, a button under another
LONG_NAMES = """() => document.querySelectorAll('.mm-tabs button').forEach((b, i) => { b.textContent = ['First', 'Second', 'Grounds'][i]; })"""
OUT_OF_REACH = """() => { const row = document.querySelector('.mm-tabs').getBoundingClientRect();
  return [...document.querySelectorAll('.mm-tabs button, .mm-size, .mm-close')].filter(b => { const r = b.getBoundingClientRect(), top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    return top !== b || (b.dataset.sheet && (r.left < row.left - 1 || r.right > row.right + 1)); }).map(b => b.textContent); }"""

# how tall the names on the map are on the screen, in px; how often it is drawn; and ten frames, enough to see it draw in a loop
NAMES = """() => { const svg = document.querySelector('.mm-map'), px = svg.getScreenCTM().a; return [...svg.querySelectorAll('.mm-label')].map(t => t.getAttribute('font-size') * px); }"""
COUNT = """() => { const svg = document.querySelector('.mm-map'), clear = svg.replaceChildren; window.drawn = 0; window.complaints = [];
  svg.replaceChildren = (...a) => { window.drawn++; clear.apply(svg, a); }; addEventListener('error', e => window.complaints.push(e.message)); }"""
FRAMES = "() => new Promise(done => { let n = 10; const next = () => n-- ? requestAnimationFrame(next) : done(); next(); })"


def crowded(page, label):
    """The page around the map, not the window, makes it smaller: its names are drawn again at their size, once."""
    def names(what, most):
        page.evaluate(FRAMES)
        sizes, drawn = page.evaluate(NAMES), page.evaluate("window.drawn")
        check(bool(sizes) and all(abs(n - 10.5) < 0.3 for n in sizes), f"{label}, {what}: the names are {', '.join(sorted({f'{n:.1f}' for n in sizes})) or 'gone'} px tall")
        check(drawn <= most, f"{label}, {what}: drawn {drawn} times in ten frames")

    def style(css):
        page.evaluate("css => { window.drawn = 0; viewer.map.el.style.cssText = css; }", css)

    page.evaluate("viewer.map.open()")
    page.evaluate(FRAMES)
    page.evaluate(COUNT)
    style("--mm-w: 120px")
    names("a panel beside it", 2)
    style("--mm-max-h: 80px")
    names("a card under it", 2)
    # out of sight it may draw or not, as long as it's right when it's back
    style("display: none")
    page.evaluate(FRAMES)
    style("--mm-w: 130px; --mm-max-h: 90px")
    names("hidden by the page and shown again", 2)
    page.evaluate("viewer.map.close()")
    style("")
    page.evaluate(FRAMES)
    check(page.evaluate("window.drawn") == 0, f"{label}: closed, it isn't drawn")
    page.evaluate("viewer.map.open()")
    names("closed and opened again", 2)
    check(not page.evaluate("window.complaints"), f"{label}: nothing complains about it {page.evaluate('window.complaints')[:2]}")


PAGE = {"#title": "the title", "#compass": "the compass", "#dock": "the dock", "#panel": "the design panel"}
THUMBS = {".vc-stick": "the joystick", ".vc-rise": "up/down", ".vc-finish": "Stop walking"}


def sideways(p, browser, base, shots):
    """A phone on its side: there is no room above the joystick, so the map opens beside it."""
    page = browser.new_page(**p.devices["iPhone 13 landscape"])
    errors = ready(page, base, "?view=street")
    check(page.is_visible(".mm-pill") and not page.is_visible(".mm-map"), "sideways: the map starts as a pill")
    insets = safe_area(page)
    page.evaluate(LONG_NAMES)
    for w, h, notch in ((750, 342, 0), (740, 330, 0), (844, 390, 59), (852, 344, 59), (932, 430, 0), (667, 375, 0), (568, 320, 0)):
        label = f"sideways {w}x{h}{' with a notch' if notch else ''}"
        page.set_viewport_size({"width": w, "height": h})
        if notch and not insets(left=notch, right=notch, bottom=21):
            print(f"skip {w}x{h} with a notch: this engine can't pretend one")
            continue
        if not notch:
            insets()
        page.evaluate("viewer.controls.walk.on && viewer.controls.walk.stop(); viewer.map.open()")
        fits(page, label, PAGE)
        if w > 720:   # narrower, the row of floors scrolls
            lost = page.evaluate(OUT_OF_REACH)
            check(not lost, f"{label}: every floor and both buttons can be pressed{' but ' + ', '.join(lost) if lost else ''}")
        go(page, label, "first", "kitchen", FIRST, True)
        fits(page, f"{label}, walking", PAGE | THUMBS | {".vc-hint-touch": "the hint"})
        for sel, what in THUMBS.items():
            check(page.evaluate(ON_TOP, sel), f"{label}, walking: {what} can be pressed")
        if shots:
            page.screenshot(path=str(shots / f"minimap-sideways-{w}x{h}.png"))
    # with the page's longest title, and a reference photo's card open
    page.evaluate("viewer.controls.walk.stop(); viewer.setState('existing'); viewer.refs.select(viewer.refs.byId(viewer.contract.photos[0].id))")
    page.wait_for_function("document.body.classList.contains('photo-open')")
    for w, h in ((667, 375), (750, 342)):
        page.set_viewport_size({"width": w, "height": h})
        page.evaluate("viewer.map.open()")
        fits(page, f"sideways {w}x{h}, a photo open", PAGE | {".ph-card": "the photo's card"})
        page.evaluate("viewer.map.close()")
        check(not page.evaluate(OVERLAP, [".mm-pill", "#title"]), f"sideways {w}x{h}: the closed map is clear of the title")
        check(page.is_visible(".ph-card"), f"sideways {w}x{h}: closing the map brings the photo's card back")
    page.evaluate("viewer.refs.select(null); viewer.setState('proposed'); viewer.map.open()")
    # bigger: over the page, all on screen, and a pick folds it back
    small = page.locator(".mm-map").bounding_box()
    page.tap(".mm-size")
    page.wait_for_function("viewer.map.el.dataset.state === 'big'")
    fits(page, "sideways, bigger", {})
    big = page.locator(".mm-map").bounding_box()
    check(big["width"] > small["width"] and big["height"] > small["height"], f"sideways: bigger is bigger ({small['width']:.0f} by {small['height']:.0f} px, then {big['width']:.0f} by {big['height']:.0f})")
    if shots:
        page.screenshot(path=str(shots / "minimap-sideways-big.png"))
    go(page, "sideways, bigger", "first", "dining", FIRST, True)
    check(page.evaluate("viewer.map.el.dataset.state") == "open", "sideways: the bigger map folds back after a pick")
    page.set_viewport_size({"width": 667, "height": 331})
    crowded(page, "sideways 667x331")
    # an upright phone that shares its screen with another app is as short, and too narrow for any of this
    page.set_viewport_size({"width": 390, "height": 380})
    fits(page, "half an upright phone, walking", {".vc-stick": "the joystick", ".vc-finish": "Stop walking"})
    check(not errors, f"sideways: no page errors {errors[:2]}")
    page.close()


def shallow(browser, base, shots):
    """A desktop window without much height: the plan stays big enough to use, whatever is under it."""
    page = browser.new_page(viewport={"width": 1280, "height": 640})
    errors = ready(page, base, "?view=street")
    for w, h, clear_of in ((1280, 640, PAGE | {".vc-pad": "the walk pad"}), (1280, 500, PAGE | {".vc-finish": "Stop walking"}), (700, 420, {".vc-finish": "Stop walking"})):
        page.set_viewport_size({"width": w, "height": h})
        go(page, f"shallow {w}x{h}", "first", "kitchen", FIRST, False)
        fits(page, f"shallow {w}x{h}, walking", clear_of)
        if shots:
            page.screenshot(path=str(shots / f"minimap-shallow-{w}x{h}.png"))
    page.set_viewport_size({"width": 1200, "height": 440})
    page.click(".mm-size")
    page.wait_for_function("viewer.map.el.dataset.state === 'big'")
    go(page, "shallow 1200x440, bigger", "first", "dining", FIRST, False)
    check(page.evaluate("viewer.map.el.dataset.state") == "open", "shallow 1200x440: the bigger map folds back after a pick")
    check(not errors, f"shallow: no page errors {errors[:2]}")
    page.close()


def main():
    args = sys.argv[1:]
    shots = None
    if "--shots" in args:
        i = args.index("--shots")
        shots = Path(args[i + 1])
        shots.mkdir(parents=True, exist_ok=True)
        del args[i:i + 2]
    base = args[0] if args else "http://localhost:8000/"
    with sync_playwright() as p:
        browser = launch(p)
        desktop(browser, base, shots)
        follows(browser, base)
        phone(p, browser, base, shots)
        sideways(p, browser, base, shots)
        shallow(browser, base, shots)
        browser.close()
    if failures:
        print(f"{len(failures)} failed")
        sys.exit(1)


if __name__ == "__main__":
    main()
