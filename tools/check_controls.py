# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.65.2"]
# ///
"""Drive the shared controls (site/viewer-controls) like a person would.

    uv run tools/check_controls.py http://localhost:8000/ [--shots DIR]

Desktop: a plain link opens on a view, not on foot, and Walk from that view starts at the entrance,
after a reload too; W/A/D/Q/E move; Esc stops right there; the same keys work looking around;
[ and ] change the view angle and the link; ?
opens the help; a drag turns the model about the point pressed; keys pause while typing; Ctrl-wheel over a panel never zooms the page;
onChange fires once when a walk comes to rest; the rest of a drag doesn't turn the place you go to next.
Phone: an inside view widens the lens instead of backing out, and the joystick walks. At
390x844 and 669x755 (touch, coarse pointer) Walk shows the joystick, up/down and Stop walking
on top of everything, and a viewer whose startAt/floor/walled hooks all throw still walks.
The buttons keep clear of a notch and of what the page says it covers (--vc-right, --vc-under), and
the hint is all on screen, lets taps through, and goes after a few seconds.
The README names everything the controls ask of `orbit`, for whoever hands in an object of their own.
Headless WebGL is slow, so it waits on state, never on a fixed time.
"""

import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

from engine import launch, safe_area

failures = []
# what the README says an object of your own needs in place of OrbitControls
README = (Path(__file__).parent.parent / "site/viewer-controls/README.md").read_text()
STAND_IN = set(re.findall(r"`(\w+)(?:\(\))?`", README.partition("**An orbit of your own**")[2].partition("\n\n")[0]))


def check(ok, msg):
    print(("ok   " if ok else "FAIL ") + msg)
    if not ok:
        failures.append(msg)


def dist(a, b):
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


POS = "viewer.camera.position.toArray()"
DIR = "viewer.camera.getWorldDirection(new viewer.THREE.Vector3()).toArray()"
READY = "window.viewer && document.body.classList.contains('ready')"
AT_ENTRANCE = """() => { const e = viewer.contract.entrance.eye, p = viewer.camera.position; return viewer.controls.walk.on && Math.hypot(p.x - e[0], p.z - e[2]) < 0.5; }"""


FRAMES = "n => new Promise(done => { const f = () => (n-- ? requestAnimationFrame(f) : done()); f(); })"


def soon(page, js, timeout=20000):
    """Wait for something the page does in its own time; returns whether it did."""
    try:
        page.wait_for_function(js, timeout=timeout)
        return True
    except Exception:
        return False


def hold(page, key, until, timeout=20000):
    """Hold a key until a JS condition holds (or time runs out); returns whether it did."""
    page.keyboard.down(key)
    ok = soon(page, until, timeout)
    page.keyboard.up(key)
    return ok


def desktop(browser, base, shots):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base)   # nothing in the link: a first visit
    page.wait_for_function("window.viewer && document.body.classList.contains('ready')", timeout=90000)
    check(not page.evaluate("viewer.controls.walk.on"), "a first visit opens on a view, not on foot")
    page.click("#walk")
    page.wait_for_timeout(400)
    check(page.evaluate(AT_ENTRANCE), "Walk from there starts at the entrance")
    check(page.is_visible(".vc-pad"), "the walk pad shows")
    page.wait_for_timeout(600)
    if shots:
        page.screenshot(path=str(shots / "controls-desktop-entrance.png"))

    # W forward, A/D sideways, Q/E down and up
    page.evaluate("window.p0 = viewer.camera.position.clone()")
    check(hold(page, "w", "viewer.camera.position.distanceTo(window.p0) > 0.4"), "W walks forward")
    page.evaluate("window.p0 = viewer.camera.position.clone(); window.d0 = viewer.camera.getWorldDirection(new viewer.THREE.Vector3())")
    check(hold(page, "d", "viewer.camera.position.distanceTo(window.p0) > 0.25"), "D steps sideways")
    side = page.evaluate("(() => { const m = viewer.camera.position.clone().sub(window.p0); m.y = 0; m.normalize(); return Math.abs(m.dot(window.d0)); })()")
    check(side < 0.3, f"D steps sideways, not forward (|cos| {side:.2f})")
    check(dist(page.evaluate(DIR), page.evaluate("window.d0.toArray()")) < 0.02, "D never turns")
    page.evaluate("window.l0 = viewer.controls.walk.probe().lift")
    check(hold(page, "e", "viewer.controls.walk.probe().lift > window.l0 + 0.2"), "E rises")
    check(hold(page, "q", "viewer.controls.walk.probe().lift < window.l0"), "Q goes down")
    page.evaluate("window.y0 = Math.atan2(window.d0.x, window.d0.z)")
    check(hold(page, "ArrowLeft", "(() => { const d = viewer.camera.getWorldDirection(new viewer.THREE.Vector3()); return Math.abs(Math.atan2(d.x, d.z) - window.y0) > 0.2; })()"), "← turns")

    # Esc stops right here, looking the same way
    page.wait_for_function("!viewer.moving()", timeout=20000)
    page.wait_for_timeout(300)
    before, look = page.evaluate(POS), page.evaluate(DIR)
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    check(not page.evaluate("viewer.controls.walk.on"), "Esc stops walking")
    check(dist(before, page.evaluate(POS)) < 0.05 and dist(look, page.evaluate(DIR)) < 0.05, "stopping keeps where you are and where you look")

    # the same keys looking around: W moves in, A slides, ← circles
    page.keyboard.press("1")
    page.wait_for_function("!viewer.moving()", timeout=20000)
    page.evaluate("window.r0 = viewer.camera.position.distanceTo(viewer.orbit.target)")
    check(hold(page, "w", "viewer.camera.position.distanceTo(viewer.orbit.target) < window.r0 * 0.9"), "W moves in while looking around")
    page.evaluate("window.t0 = viewer.orbit.target.clone()")
    check(hold(page, "a", "viewer.orbit.target.distanceTo(window.t0) > 0.3"), "A slides the view")
    page.evaluate("window.t0 = viewer.orbit.target.clone()")
    check(hold(page, "e", "viewer.orbit.target.y > window.t0.y + 0.2"), "E rises while looking around")

    # a page that listens for a drag (the orbit's start and end) hears of these moves too, and of none on foot
    page.evaluate(FRAMES, 3)   # first it has to notice that E is up: straight on to D would be one move
    page.evaluate("window.heard = []; for (const type of ['start', 'end']) viewer.orbit.addEventListener(type, () => heard.push(type))")

    def heard(what):
        page.evaluate(FRAMES, 3)
        got = page.evaluate("heard.splice(0).join(' ')")
        return got if got == what else f"NOT {what}: {got or 'nothing'}"

    page.evaluate("window.t0 = viewer.orbit.target.clone()")
    page.keyboard.down("d")
    soon(page, "viewer.orbit.target.distanceTo(window.t0) > 0.3")
    told = [heard("start")]
    page.keyboard.up("d")
    told.append(heard("end"))
    page.keyboard.press("Control+Equal")
    told.append(heard("start end"))
    page.keyboard.press("g")
    page.evaluate("window.p0 = viewer.camera.position.clone()")
    hold(page, "w", "viewer.camera.position.distanceTo(window.p0) > 0.2")
    told.append(heard(""))
    page.keyboard.press("g")
    check(not any(t.startswith("NOT") for t in told), f"moving with the keys counts as a drag does: D held, let go, zoomed in, and nothing on foot ({', '.join(t or 'nothing' for t in told)})")

    # G toggles Walk, P switches existing / proposed, 1-9 views
    page.keyboard.press("g")
    check(page.evaluate("viewer.controls.walk.on"), "G starts walking")
    page.keyboard.press("g")
    check(not page.evaluate("viewer.controls.walk.on"), "G stops walking")
    # G from up in the air comes down where the view was looking, on its floor
    page.evaluate("""(() => { const t = viewer.orbit.target.clone();
      viewer.controls.flyTo([t.x, t.y + 25, t.z + 15], t.toArray(), {instant: true}); window.tg = t; })()""")
    page.keyboard.press("g")
    page.wait_for_timeout(300)
    pr = page.evaluate("viewer.controls.walk.probe()")
    check(
        pr["walking"] and pr["floorY"] is not None and abs(pr["eye"][1] - pr["floorY"] - 1.6) < 0.2,
        f"G from the air stands on the floor at the view's target (eye {pr['eye'][1]:.2f}, floor {pr['floorY']})",
    )
    check(
        page.evaluate("Math.hypot(viewer.camera.position.x - tg.x, viewer.camera.position.z - tg.z)") < 0.3,
        "right at the target",
    )
    page.evaluate("""(() => { const {walk, lookTarget} = viewer.controls, p = walk.probe();
      walk.start({eye: p.eye, target: lookTarget().toArray(), floor: p.floorY, lift: 1.5}); })()""")
    page.evaluate(FRAMES, 20)
    pr = page.evaluate("viewer.controls.walk.probe()")
    check(pr["lift"] == 1.5 and abs(pr["eye"][1] - pr["floorY"] - 3.1) < 0.02, f"a place that says you had risen 1.5 m puts you that high, and you stay there (eye {pr['eye'][1]:.2f}, floor {pr['floorY']})")
    # a steep sheet in a part squashed to a tenth of its height lies 1 in 2: a ramp, so you walk up it
    page.evaluate("""(() => { const T = viewer.THREE, g = new T.PlaneGeometry(8, 8).rotateX(-Math.PI / 2), p = g.attributes.position;
      for (let i = 0; i < p.count; i++) p.setY(i, 5 * p.getX(i));
      const m = window.ramp = new T.Mesh(g, new T.MeshBasicMaterial()); m.scale.y = 0.1; m.position.set(200, 50, 0);
      viewer.root.add(m); viewer.root.updateMatrixWorld(true);
      viewer.controls.walk.start({eye: [200, 51.6, 0], target: [203, 51.6, 0], floor: 50}); })()""")
    check(hold(page, "w", "viewer.controls.walk.probe().floorY > 50.2"), "W walks up a ramp in a part that is scaled unevenly")
    page.evaluate("viewer.root.remove(ramp)")
    page.keyboard.press("g")
    page.keyboard.press("p")
    page.wait_for_timeout(300)
    check(page.evaluate("viewer.state()") == "existing", "P switches to existing")
    page.keyboard.press("p")
    page.wait_for_timeout(300)
    check(page.evaluate("viewer.state()") == "proposed", "P switches back")
    page.keyboard.press("3")
    check(soon(page, "/view=back-yard/.test(location.search)"), "3 goes to the third view, and the link says so")

    # view angle: [ and ] change it and the link remembers it
    f0 = page.evaluate("viewer.camera.fov")
    page.keyboard.press("]")
    page.keyboard.press("]")
    f1 = page.evaluate("viewer.camera.fov")
    check(f1 > f0 + 2, f"] widens the view ({f0:.1f}° -> {f1:.1f}°)")
    check(soon(page, "/lens=custom/.test(location.search) && /fov=/.test(location.search)"), "the link carries the view angle")   # written once the camera has come to rest
    page.keyboard.press("[")
    check(page.evaluate("viewer.camera.fov") < f1, "[ narrows it")
    page.evaluate("viewer.controls.fov.set('eye')")
    check(abs(page.evaluate("viewer.controls.fov.diagonal") - 53.4) < 0.5, "the Eye lens is 53° across the diagonal")

    # ? opens the help, built from the key map; Esc closes it
    page.keyboard.press("?")
    check(page.is_visible(".vc-help"), "? opens the help")
    rows = page.locator(".vc-help tbody tr").count()
    check(rows >= 25, f"the help lists every key ({rows} rows)")
    if shots:
        page.screenshot(path=str(shots / "controls-desktop-help.png"))
    page.keyboard.press("Escape")
    check(not page.is_visible(".vc-help"), "Esc closes the help")

    # keys pause while typing
    page.evaluate("(() => { const i = document.createElement('input'); i.id = 'typing'; document.body.append(i); i.focus(); })()")
    page.wait_for_function("!viewer.moving()", timeout=20000)
    page.wait_for_timeout(1500)   # orbit damping settles
    before = page.evaluate(POS)
    page.keyboard.down("w")
    page.wait_for_timeout(800)
    page.keyboard.up("w")
    check(dist(before, page.evaluate(POS)) < 0.01, "W types instead of moving while a field has focus")
    page.evaluate("document.getElementById('typing').remove()")

    # zoom guard
    prevented = page.evaluate("""() => { const e = new WheelEvent('wheel', {deltaY: -50, ctrlKey: true, bubbles: true, cancelable: true});
      document.querySelector('#panel').dispatchEvent(e); return e.defaultPrevented; }""")
    check(prevented, "Ctrl-wheel over the panel never zooms the page")
    prevented = page.evaluate("""() => { const e = new KeyboardEvent('keydown', {key: '=', code: 'Equal', ctrlKey: true, bubbles: true, cancelable: true});
      document.body.dispatchEvent(e); return e.defaultPrevented; }""")
    check(prevented, "Ctrl+= zooms the model, not the page")

    # active(): a viewer embedded in a scrolling page leaves the keys alone until it's in use.
    # A second instance on its own camera, driven here, with active() switched from the page.
    page.evaluate("""async () => {
      const m = await import('./viewer-controls/controls.js');
      const T = viewer.THREE, cam = new T.PerspectiveCamera(50, 1, 0.1, 100);
      cam.position.set(0, 2, 10);
      const orbit = Object.assign(new T.EventDispatcher(), {enabled: true, target: new T.Vector3(), minDistance: 0.1, maxDistance: 100, update() { cam.lookAt(this.target); }});
      window.__asked = new Set();   // what the controls ask of it
      const asked = new Proxy(orbit, {get(o, k) { window.__asked.add(String(k)); return typeof o[k] === 'function' ? o[k].bind(o) : o[k]; }});
      const canvas = document.createElement('canvas');
      document.body.append(canvas);
      window.__act = false;
      window.__changes = 0;
      window.__vc2 = m.mountControls({THREE: T, camera: cam, orbit: asked, canvas, hooks: {active: () => window.__act,
        floor: () => window.__floor ?? null, walled: () => !!window.__wall, onChange: () => { window.__changes++; }}});
      window.__cam2 = cam; window.__orbit2 = orbit;
      let t = performance.now();
      (function tick(now) { window.__vc2.update((now - t) / 1000); t = now; requestAnimationFrame(tick); })(t);
    }""")
    d0 = page.evaluate("__cam2.position.length()")
    page.keyboard.down("s")
    page.wait_for_timeout(600)
    page.keyboard.up("s")
    check(abs(page.evaluate("__cam2.position.length()") - d0) < 0.01, "an inactive viewer leaves S to the page")
    page.evaluate("__act = true")
    check(hold(page, "s", f"__cam2.position.length() > {d0} + 0.2"), "once active, S moves out")
    page.evaluate("__vc2.walk.start(); __act = false; window.__w0 = __cam2.position.clone()")
    check(hold(page, "w", "__cam2.position.distanceTo(__w0) > 0.2"), "walking is always active")
    check(page.evaluate("__vc2.lookTarget().distanceTo(__cam2.position)") > 2.9, "lookTarget() is ahead of the camera while walking")
    page.evaluate("__vc2.walk.stop()")
    check(page.evaluate("__vc2.lookTarget().distanceTo(__orbit2.target)") < 1e-6, "lookTarget() is the orbit target when not walking")
    # a site's own footing and walls: hooks.floor and hooks.walled
    page.evaluate("__act = true; window.__floor = 0.5; __vc2.walk.start()")
    try:
        page.wait_for_function("Math.abs(__cam2.position.y - 2.1) < 0.05", timeout=10000)
        footed = True
    except Exception:
        footed = False
    check(footed, "hooks.floor sets the footing (eye 1.6 m over it)")
    page.evaluate("window.__wall = true; window.__w0 = __cam2.position.clone()")
    page.keyboard.down("w")
    page.wait_for_timeout(600)
    page.keyboard.up("w")
    check(page.evaluate("Math.hypot(__cam2.position.x - __w0.x, __cam2.position.z - __w0.z)") < 0.01, "hooks.walled stops you")
    page.evaluate("window.__wall = false")
    check(hold(page, "w", "__cam2.position.distanceTo(__w0) > 0.2"), "and lets you go when it says so")
    # onChange once when a walk comes to rest, so a site's link follows the walk without polling
    # (waits on state, not time: headless WebGL can go a long while between frames)
    page.wait_for_timeout(300)
    c0 = page.evaluate("__changes")
    page.evaluate("window.__w0 = __cam2.position.clone()")
    page.keyboard.down("w")
    try:
        page.wait_for_function("__cam2.position.distanceTo(__w0) > 0.3", timeout=20000)   # many frames of walking
    except Exception:
        pass
    mid = page.evaluate("__changes")
    page.keyboard.up("w")
    try:
        page.wait_for_function(f"__changes > {c0}", timeout=20000)
    except Exception:
        pass
    page.wait_for_timeout(500)
    c1 = page.evaluate("__changes")
    check(mid == c0 and c1 == c0 + 1, f"onChange fires once when a walk comes to rest, not every frame ({c0} -> {mid} -> {c1})")
    page.evaluate("__vc2.walk.stop(); window.__floor = null")
    page.evaluate("__vc2.destroy()")
    asked = set(page.evaluate("[...__asked]"))
    check("dispatchEvent" in asked and asked <= STAND_IN,
          f"the README names all that the controls ask of a stand-in orbit (missing: {sorted(asked - STAND_IN)})")

    # the lens control in the panel
    if shots:
        page.locator(".vc-lens").scroll_into_view_if_needed()
        page.screenshot(path=str(shots / "controls-desktop-lens.png"))
    check(not errors, f"no page errors {errors[:2]}")
    page.close()


PAD_ON_TOP = """sel => { const e = document.querySelector(sel); if (!e) return false;
  const b = e.getBoundingClientRect(); if (!b.width || !b.height) return false;
  const x = b.left + b.width / 2, y = b.top + b.height / 2;
  if (x < 0 || y < 0 || x > innerWidth || y > innerHeight) return false;
  const top = document.elementFromPoint(x, y); return !!top && (top === e || e.contains(top)); }"""


def drag_stick(page, scope, moved_js, timeout=20000):
    """Push the joystick up and hold it until moved_js holds."""
    box = page.locator(f"{scope} .vc-stick").bounding_box()
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(cx, cy - 60)
    try:
        page.wait_for_function(moved_js, timeout=timeout)
        moved = True
    except Exception:
        moved = False
    page.mouse.up()
    return moved


def throwing_hooks(page, label):
    """A second viewer whose startAt, floor and walled all throw (colliders not built yet):
    walk still starts, the pad shows on top with its joystick, up/down and Stop walking, and the
    joystick walks."""
    page.evaluate("""async () => {
      const m = await import('./viewer-controls/controls.js');
      const T = viewer.THREE, cam = new T.PerspectiveCamera(50, 1, 0.1, 100);
      cam.position.set(0, 1.6, 6);
      const orbit = Object.assign(new T.EventDispatcher(), {enabled: true, target: new T.Vector3(0, 1.6, 0), minDistance: 0.1, maxDistance: 100,
        update() { cam.lookAt(this.target); }});
      orbit.update();
      const root = document.createElement('div'); root.id = 'vc-throw'; document.body.append(root);
      const canvas = document.createElement('canvas'); root.append(canvas);
      const boom = () => { throw new Error('colliders not built yet'); };
      window.__warns = [];
      const warn = console.warn; console.warn = (...a) => { __warns.push(String(a[0])); warn(...a); };
      window.__vc3 = m.mountControls({THREE: T, camera: cam, orbit, canvas, root,
        hooks: {startAt: boom, floor: boom, walled: boom, onWalk: boom}});
      window.__cam3 = cam;
      let t = performance.now();
      (function tick(now) { if (!window.__vc3) return; __vc3.update((now - t) / 1000); t = now; requestAnimationFrame(tick); })(t);
    }""")
    threw = None
    try:
        page.evaluate("__vc3.walk.start()")
    except Exception as e:
        threw = str(e)
    check(threw is None, f"{label}: walk.start() never throws when the site's hooks do {threw or ''}")
    check(page.evaluate("__vc3.walk.on"), f"{label}: walk starts anyway")
    for sel, what in ((".vc-stick", "joystick"), (".vc-rise", "up/down"), (".vc-finish", "Stop walking")):
        check(page.evaluate(PAD_ON_TOP, f"#vc-throw {sel}"), f"{label}: the {what} shows, on top")
    page.evaluate("window.__p3 = __cam3.position.clone()")
    check(drag_stick(page, "#vc-throw", "__cam3.position.distanceTo(__p3) > 0.2"), f"{label}: the joystick walks")
    check(abs(page.evaluate("__cam3.position.y") - 1.6) < 0.05, f"{label}: a throwing floor keeps the height you had")
    check(sorted(page.evaluate("__vc3.hookErrors()")) == ["floor", "onWalk", "startAt", "walled"],
          f"{label}: hookErrors() names the hooks that threw ({page.evaluate('__vc3.hookErrors()')})")
    check(page.evaluate("__warns.filter(w => w.includes('hooks.')).length") == 4, f"{label}: one console warning per hook, not per frame")
    page.click("#vc-throw .vc-finish")
    check(not page.evaluate("__vc3.walk.on"), f"{label}: Stop walking stops")
    page.evaluate("__vc3.destroy(); window.__vc3 = null; document.getElementById('vc-throw').remove()")


PHONES = [
    ("iPhone 390x844", {"viewport": {"width": 390, "height": 844}}),
    ("phone 669x755", {"viewport": {"width": 669, "height": 755}}),   # a larger phone, wide in Chrome on iOS
]


def phone_sizes(p, browser, base):
    """Every phone size: the site's own Walk button shows the pad, and throwing hooks don't stop it."""
    dev = p.devices["iPhone 13"]
    for label, size in PHONES:
        page = browser.new_page(**{**dev, **size, "has_touch": True, "is_mobile": True})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(base + "?view=inside")
        page.wait_for_function("window.viewer && document.body.classList.contains('ready')", timeout=90000)
        check(page.evaluate("matchMedia('(pointer: coarse)').matches"), f"{label}: a coarse pointer")
        page.click("#walk")
        for sel, what in ((".vc-stick", "joystick"), (".vc-rise", "up/down"), (".vc-finish", "Stop walking")):
            check(page.evaluate(PAD_ON_TOP, sel), f"{label}: Walk shows the {what}, on top")
        page.evaluate("window.p0 = viewer.camera.position.clone()")
        check(drag_stick(page, "", "viewer.camera.position.distanceTo(window.p0) > 0.2"), f"{label}: the joystick walks")
        page.click(".vc-finish")
        check(not page.evaluate("viewer.controls.walk.on"), f"{label}: Stop walking stops")
        throwing_hooks(page, label)
        check(not errors, f"{label}: no page errors {errors[:2]}")
        page.close()


BOX = "sel => { const b = document.querySelector(sel).getBoundingClientRect(); return [b.left, b.top, b.right, b.bottom]; }"


def pad_layout(p, browser, base, shots):
    """Where the thumb controls and their hint stand: upright, sideways with a notch, and beside a docked panel."""
    page = browser.new_page(**p.devices["iPhone 13"])
    page.goto(base + "?view=inside")
    page.wait_for_function("window.viewer && document.body.classList.contains('ready')", timeout=90000)
    insets = safe_area(page)
    box = lambda sel: page.evaluate(BOX, sel)
    apart = lambda a, bs: not any(a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3] for b in bs)

    def walk():   # the hint is there at the start of a walk
        page.evaluate("viewer.controls.walk.on && viewer.controls.walk.stop()")
        page.wait_for_selector(".vc-pad", state="hidden")
        page.evaluate("viewer.controls.walk.start()")

    for w, h, notch in ((390, 664, 0), (375, 553, 0), (750, 342, 0), (844, 390, 59), (568, 320, 0)):
        label = f"{w}x{h}{' with a notch' if notch else ''}"
        page.set_viewport_size({"width": w, "height": h})
        if notch and not insets(left=notch, right=notch, bottom=21):
            print(f"skip {w}x{h} with a notch: this engine can't pretend one")
            continue
        if not notch:
            insets()
        page.wait_for_function("([w, h]) => innerWidth === w && innerHeight === h", arg=[w, h])
        walk()
        stick, rise, stop, hint = (box(s) for s in (".vc-stick", ".vc-rise", ".vc-finish", ".vc-hint-touch"))
        check(stick[0] >= max(16, notch) and rise[2] <= w - max(16, notch), f"{label}: the thumb controls keep clear of the edges ({stick[0]:.0f} and {w - rise[2]:.0f} px)")
        check(hint[0] >= 0 and hint[2] <= w and hint[1] >= 0, f"{label}: the hint is all on screen ({hint[0]:.0f} to {hint[2]:.0f} of {w})")
        check(apart(hint, (stick, rise, stop)), f"{label}: the hint lies on none of them")
        if w > h:   # the mini map opens between that and the joystick (check_minimap.py measures it); the button is as wide as the font makes it
            check(abs(hint[0] - stop[0]) < 12, f"{label}: the hint starts about where Stop walking does ({hint[0]:.0f} and {stop[0]:.0f} px)")
        check(page.evaluate("([x, y]) => !document.elementFromPoint(x, y)?.closest('.vc-pad')", [(hint[0] + hint[2]) / 2, (hint[1] + hint[3]) / 2]), f"{label}: a tap on the hint goes to the model")
        if shots:
            page.screenshot(path=str(shots / f"controls-pad-{w}x{h}.png"))
    insets()
    page.set_viewport_size({"width": 844, "height": 390})
    page.wait_for_function("innerWidth === 844 && innerHeight === 390")
    page.evaluate("document.body.style.cssText = '--vc-right: 300px; --vc-under: 100px'")
    stick, rise, stop, hint = (box(s) for s in (".vc-stick", ".vc-rise", ".vc-finish", ".vc-hint-touch"))
    check(abs(rise[2] - (844 - 300 - 16)) < 1, f"beside a panel 300 px wide: up/down ends at {rise[2]:.0f}")
    check(hint[2] <= 844 - 300 and apart(hint, (stick, rise, stop)), f"beside a panel 300 px wide: the hint is clear of it and of the controls ({hint[0]:.0f} to {hint[2]:.0f})")
    check(abs(stick[3] - (390 - 12 - 100)) < 1 and abs(rise[3] - stick[3]) < 1, f"over a bar 100 px high: they stand at {stick[3]:.0f}")
    page.evaluate("document.body.style.cssText = ''")
    try:
        page.wait_for_function("getComputedStyle(document.querySelector('.vc-hint-touch')).visibility === 'hidden'", timeout=20000)
        gone = True
    except Exception:
        gone = False
    check(gone and page.is_visible(".vc-stick"), "the hint goes after a few seconds, the joystick stays")
    walk()
    check(page.is_visible(".vc-hint-touch"), "the next walk shows it again")
    page.close()


def after_a_drag(browser, base):
    """Let go of a drag, and the view glides on for a moment. Go somewhere in that moment, and what is left stays behind."""
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(base)
    page.wait_for_function(READY, timeout=90000)

    def view(key):
        page.keyboard.press(key)
        soon(page, "!viewer.moving()")
        page.evaluate(FRAMES, 20)   # what is left of a drag goes by frames, not by time
        return page.evaluate(POS), page.evaluate(DIR)

    def swipe():
        page.mouse.move(560, 450)
        page.mouse.down()
        page.mouse.move(760, 430, steps=4)
        page.mouse.up()

    there = view("2")
    view("1")
    swipe()
    here = view("2")
    off, turned = dist(there[0], here[0]), dist(there[1], here[1])
    check(off < 0.02 and turned < 0.005, f"a view picked right after a drag lands where it always does ({off:.2f} m off, turned {turned:.3f})")
    target = page.evaluate("viewer.orbit.target.toArray()")
    view("1")
    swipe()
    page.evaluate("""([eye, target]) => { const {camera, orbit, controls} = viewer;
      controls.settle?.();
      camera.position.fromArray(eye); orbit.target.fromArray(target); orbit.update(); }""", [there[0], target])
    page.evaluate(FRAMES, 20)
    off, turned = dist(there[0], page.evaluate(POS)), dist(there[1], page.evaluate(DIR))
    check(off < 0.02 and turned < 0.005, f"and so does a site that moves the camera itself, after settle() ({off:.2f} m off, turned {turned:.3f})")
    view("1")
    swipe()
    page.keyboard.press("g")
    page.evaluate(FRAMES, 5)
    look = page.evaluate(DIR)
    page.keyboard.press("g")
    page.evaluate(FRAMES, 20)
    turned = dist(look, page.evaluate(DIR))
    check(turned < 0.03, f"walk right after a drag, stop, and you still look the same way (turned {turned:.3f})")
    page.close()


def about_the_press(browser, base):
    """A drag turns the model about what was under the pointer, and that spot stays under it."""
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(base)
    page.wait_for_function(READY, timeout=90000)
    page.wait_for_function("!viewer.moving()", timeout=20000)
    page.evaluate(FRAMES, 20)
    canvas = page.locator("canvas").first.bounding_box()
    # a spot whose surface, by the site's own pick (it looks through glass), is well away from the target
    spots = [(0.35, 0.6), (0.62, 0.62), (0.42, 0.45), (0.55, 0.4)]
    shot = page.evaluate("""([spots, b]) => { for (const [u, v] of spots) { const x = b.x + u * b.width, y = b.y + v * b.height, h = viewer.forComments.pick(x, y);
        if (h && Math.hypot(h.x - viewer.orbit.target.x, h.y - viewer.orbit.target.y, h.z - viewer.orbit.target.z) > 1) return [x, y]; } return null; }""", [spots, canvas])
    check(shot is not None, "there is a spot on the model well away from the target to press on")
    if not shot:
        return page.close()
    x, y = shot
    page.evaluate("window.heard = []; for (const t of ['start', 'end']) viewer.orbit.addEventListener(t, () => heard.push(t))")
    where = "(() => { const q = window.__press.clone().project(viewer.camera), b = document.querySelector('canvas').getBoundingClientRect(); return [b.x + (q.x + 1) / 2 * b.width, b.y + (1 - q.y) / 2 * b.height]; })()"
    page.evaluate("""([x, y]) => { const h = viewer.forComments.pick(x, y);
      window.__press = new viewer.THREE.Vector3(h.x, h.y, h.z); window.d0 = viewer.camera.getWorldDirection(new viewer.THREE.Vector3()); }""", [x, y])
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 90, y + 20, steps=4)
    page.evaluate(FRAMES, 40)
    check(page.is_visible(".vc-pivot"), "a ring marks the point the drag turns about")
    off = dist(page.evaluate(where), (x, y))
    turned = page.evaluate("viewer.camera.getWorldDirection(new viewer.THREE.Vector3()).angleTo(window.d0)")
    page.mouse.up()
    page.evaluate(FRAMES, 5)
    check(turned > 0.1 and off < 4, f"a drag turns the view and the spot you pressed stays put ({turned:.2f} rad, {off:.1f} px off)")
    check(not page.is_visible(".vc-pivot"), "the ring goes when you let go")
    heard = page.evaluate("heard.splice(0).join(' ')")
    check(heard == "start end", f"one drag says start and end once each ({heard or 'nothing'})")
    # past the top and past the bottom: the site's own limits hold
    for dy, what in ((700, "straight down"), (-1400, "level")):
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x, y + dy, steps=3)
        page.mouse.up()
        page.evaluate(FRAMES, 60)
        phi = page.evaluate("(() => { const v = viewer.camera.position.clone().sub(viewer.orbit.target); return Math.acos(v.y / v.length()); })()")
        check(-1e-6 <= phi <= page.evaluate("viewer.orbit.maxPolarAngle") + 1e-4, f"dragged past {what}, the view stops at the site's limit ({phi:.3f})")
    page.close()


def stays_in_the_room(browser, base):
    """In a room, a drag never swings the eye out through a wall: with a far point it turns you on the spot."""
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(base)
    page.wait_for_function(READY, timeout=90000)
    page.wait_for_function("!viewer.moving()", timeout=20000)
    # the middle of the living room (96 in, 102 in), facing along the house
    page.evaluate("viewer.controls.walk.start({eye: [2.44, 1.6, -2.59], target: [2.44, 1.6, -5], floor: 0})")
    page.evaluate("viewer.controls.walk.stop()")
    page.evaluate(FRAMES, 10)
    over = """(() => { const T = viewer.THREE, r = new T.Raycaster(); return [1, -1].every(y => { r.set(viewer.camera.position, new T.Vector3(0, y, 0)); r.far = 5;
      return r.intersectObject(viewer.root, true).length > 0; }); })()"""
    check(page.evaluate(over), "the walk stands in a room")
    page.evaluate("window.g0 = viewer.camera.getWorldDirection(new viewer.THREE.Vector3())")
    page.evaluate("""() => { window.crossed = 0; let last = viewer.camera.position.clone(); const T = viewer.THREE, r = new T.Raycaster();
      const step = () => { const d = viewer.camera.position.clone().sub(last), n = d.length();
        if (n > 1e-4) { r.set(last, d.divideScalar(n)); r.far = n; crossed += r.intersectObject(viewer.root, true).filter(h => h.object.material.opacity === 1).length; }
        last = viewer.camera.position.clone(); window.stepping = requestAnimationFrame(step); }; step(); }""")
    for dx in (500, -700):
        page.mouse.move(640, 430)
        page.mouse.down()
        page.mouse.move(640 + dx, 430, steps=12)
        page.mouse.up()
        page.evaluate(FRAMES, 50)
    turned = page.evaluate("viewer.camera.getWorldDirection(new viewer.THREE.Vector3()).angleTo(window.g0)")
    check(page.evaluate("window.crossed") == 0 and page.evaluate(over), "in a room, wide drags never take the eye through a wall")
    check(turned > 0.2, f"and the view still turns ({turned:.2f} rad)")
    page.close()


def fills_the_window(browser, base):
    """expander(): a framed stage over the whole window and back, with the page where it was."""
    page = browser.new_page(viewport={"width": 1000, "height": 700})
    page.goto(base)
    page.wait_for_function(READY, timeout=90000)
    page.evaluate("""async () => { const m = await import('./viewer-controls/controls.js');
      const s = document.createElement('div'); s.id = 'stage9'; s.style.cssText = 'position:relative;width:300px;height:200px;margin:40px'; s.append(document.createElement('canvas'));
      document.body.append(s); window.__fill = m.expander(s); s.append(__fill.element); }""")
    size = "(() => { const b = document.querySelector('#stage9').getBoundingClientRect(); return [b.x, b.y, b.width, b.height].map(Math.round).join(); })()"
    before = page.evaluate(size)
    page.evaluate("__fill.element.click()")
    check(page.evaluate(size) == "0,0,1000,700", f"Expand fills the window ({page.evaluate(size)})")
    check(page.evaluate("__fill.element.textContent") == "Shrink", "its button then says Shrink")
    check(page.evaluate("__fill.close()") and page.evaluate(size) == before, "closing puts it back where it was")
    check(not page.evaluate("__fill.close()"), "closing it twice says there was nothing to close")
    page.close()


def opening(browser, base):
    """Walk from the opening view goes in at the entrance, however you came to stand there."""
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(base)
    page.wait_for_function(READY, timeout=90000)
    page.wait_for_timeout(1000)   # longer than the page waits before it writes its address
    check(page.evaluate("location.search") == "", f"a plain link stays plain until you do something ({page.evaluate('location.search')})")
    elsewhere = []

    def walk(how):
        page.click("#walk")
        soon(page, "viewer.controls.walk.on")
        if not page.evaluate(AT_ENTRANCE):
            elsewhere.append(how)
        page.keyboard.press("Escape")

    page.reload()
    page.wait_for_function(READY, timeout=90000)
    walk("after a reload")
    page.keyboard.press("r")
    soon(page, "!viewer.moving()")
    walk("after a reset")
    page.select_option("#view", "2")
    soon(page, "!viewer.moving()")
    page.click("#walk")
    check(page.evaluate("viewer.controls.walk.on") and not page.evaluate(AT_ENTRANCE), "Walk from another view starts there, not at the entrance")
    page.keyboard.press("Escape")
    page.select_option("#view", "0")
    soon(page, "!viewer.moving()")
    walk("from the menu")
    named = "?view=" + page.evaluate("viewer.contract.views[0].name.toLowerCase().replace(/\\W+/g, '-')")
    for how, link in (("from the view's own link", named), ("from a link to the existing house", "?state=existing")):
        page.goto(base + link)
        page.wait_for_function(READY, timeout=90000)
        walk(how)
    check(not elsewhere, f"Walk from the opening view starts at the entrance, however you came to it{': not ' + ', '.join(elsewhere) if elsewhere else ''}")
    page.close()


def phone(p, browser, base, shots):
    page = browser.new_page(**p.devices["iPhone 13"])
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base + "?view=inside")
    page.wait_for_function("window.viewer && document.body.classList.contains('ready')", timeout=90000)
    fov = page.evaluate("viewer.camera.fov")
    check(fov >= 90, f"an inside view widens the lens on a phone ({fov:.0f}° tall)")
    page.click("#walk")
    check(page.is_visible(".vc-stick"), "the joystick shows on a touch screen")
    box = page.locator(".vc-stick").bounding_box()
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.evaluate("window.p0 = viewer.camera.position.clone()")
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(cx, cy - 60)
    try:
        page.wait_for_function("viewer.camera.position.distanceTo(window.p0) > 0.2", timeout=20000)
        moved = True
    except Exception:
        moved = False
    if shots:
        page.screenshot(path=str(shots / "controls-phone-walk.png"))
    page.mouse.up()
    check(moved, "the joystick walks")
    page.click(".vc-finish") if page.is_visible(".vc-finish") else page.click("#walk")
    page.evaluate("viewer.controls.help.show()")
    if shots:
        page.screenshot(path=str(shots / "controls-phone-help.png"))
    page.evaluate("viewer.controls.help.hide()")
    page.click("#panel-toggle")
    page.locator(".vc-lens").scroll_into_view_if_needed()
    page.wait_for_timeout(400)
    if shots:
        page.screenshot(path=str(shots / "controls-phone-lens.png"))
    check(not errors, f"no page errors on the phone {errors[:2]}")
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
        opening(browser, base)
        after_a_drag(browser, base)
        about_the_press(browser, base)
        stays_in_the_room(browser, base)
        fills_the_window(browser, base)
        phone(p, browser, base, shots)
        phone_sizes(p, browser, base)
        pad_layout(p, browser, base, shots)
        browser.close()
    if failures:
        print(f"{len(failures)} failed")
        sys.exit(1)


if __name__ == "__main__":
    main()
