# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.65.2"]
# ///
"""The camera in the page's link (site/camera-link), as a person uses it, on a desktop and a phone.

    uv run tools/check_links.py http://localhost:8000/ [--shots DIR]

A plain link opens on the overview, never on foot, and a named view's link stays short. Move, and the
address says where you are: a reload stands in the same place, with the same view angle, and on foot if
you were on foot. Links from before open where they say. And what app.js gives a comment panel
(`forComments`): the place a note keeps, what's under a tap, where a pin is, the picture.
Headless WebGL is slow, so it waits on state, never on a fixed time.
"""

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

from engine import launch

failures = []


def check(ok, msg):
    print(("ok   " if ok else "FAIL ") + msg)
    if not ok:
        failures.append(msg)


# where the camera is: eye, the way it looks, the view angle, on foot or not, and the floor
POSE = """() => { const c = viewer.camera, d = new viewer.THREE.Vector3(); c.getWorldDirection(d); const w = viewer.controls.walk.probe();
  return {eye: c.position.toArray(), dir: d.toArray(), fov: c.fov, walking: w.walking, floor: w.floorY}; }"""
READY = "window.viewer && document.body.classList.contains('ready')"
# the address has caught up: it is the link you would copy now, view angle and all, and the camera stands where it says.
# The place alone won't do: the address is also written on the way, so a change that came after that isn't in it yet. Nor
# will the link alone: on the stairs it gives the height you come to rest at, and the eye is still on its way there
CAUGHT_UP = """() => { const n = (new URLSearchParams(location.search).get('cam') || '').split(',').map(Number), p = viewer.camera.position;
  return !viewer.moving() && location.search.slice(1) === viewer.forComments.view() && Math.hypot(n[0] - p.x, n[1] - p.y, n[2] - p.z) < 0.02; }"""
AT = """id => { const m = viewer.contract.minimap, r = m.rooms.find(r => r.id === id).poly, svg = document.querySelector('.mm-map');
  const c = [0, 1].map(k => r.reduce((s, p) => s + p[k], 0) / r.length), p = new DOMPoint(c[0] + 0.7, -c[1] - 0.5).matrixTransform(svg.getScreenCTM()); return [p.x, p.y]; }"""


def wait(page, js, arg=None):
    try:
        page.wait_for_function(js, arg=arg, timeout=30000)
        return True
    except Exception:
        return False


def opened(page, url):
    page.goto(url)
    page.wait_for_function(READY, timeout=90000)
    return page.evaluate(POSE)


def again(page):
    page.reload()
    page.wait_for_function(READY, timeout=90000)
    wait(page, "!viewer.controls.walk.on || viewer.controls.walk.probe().floorY != null")
    return page.evaluate(POSE)


def same(a, b):
    """The same place to 2 cm, the same way to a quarter of a degree, the same angle, on foot or not alike."""
    far = sum((p - q) ** 2 for p, q in zip(a["eye"], b["eye"])) ** 0.5
    turned = sum((p - q) ** 2 for p, q in zip(a["dir"], b["dir"])) ** 0.5
    return far < 0.02 and turned < 0.0045 and abs(a["fov"] - b["fov"]) < 0.05 and a["walking"] == b["walking"]


def brief(p):
    return f"{', '.join(f'{v:.2f}' for v in p['eye'])} {'on foot' if p['walking'] else 'looking around'}, {p['fov']:.1f} degrees"


def on_foot(page, who, room, tap, shots):
    """Into a room by the mini map, a turn and up off the floor with E, then a reload."""
    page.click(".mm-tabs button[data-sheet='first']")
    x, y = page.evaluate(AT, room)
    (page.touchscreen.tap if tap else page.mouse.click)(x, y)
    check(wait(page, "viewer.controls.walk.on && viewer.controls.walk.probe().floorY != null"), f"{who}: a tap on the map walks into the {room}")
    if not tap:
        page.evaluate("window.d0 = viewer.camera.getWorldDirection(new viewer.THREE.Vector3())")
        page.keyboard.down("ArrowLeft")
        wait(page, "viewer.camera.getWorldDirection(new viewer.THREE.Vector3()).distanceTo(window.d0) > 0.3")
        page.keyboard.up("ArrowLeft")
        page.keyboard.down("e")   # up off the floor: a reload is as high
        wait(page, "viewer.controls.walk.probe().lift > 0.5")
        page.keyboard.up("e")
    check(wait(page, CAUGHT_UP), f"{who}: the address says where you stand ({page.evaluate('location.search')})")
    here = page.evaluate(POSE)
    if shots:
        page.screenshot(path=str(shots / f"links-{who}-on-foot.png"))
    back = again(page)
    check(same(here, back) and abs((back["floor"] or 0) - here["floor"]) < 0.02, f"{who}: a reload is on foot in the same spot ({brief(here)}; {brief(back)})")
    if shots:
        page.wait_for_timeout(500)
        page.screenshot(path=str(shots / f"links-{who}-on-foot-reloaded.png"))


def desktop(browser, base, shots):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    first = opened(page, base)
    aimed = page.evaluate("viewer.orbit.target.distanceTo(new viewer.THREE.Vector3(...viewer.contract.views[0].target)) < 0.02")
    check(not first["walking"] and aimed, f"desktop: a plain link opens on the overview, not on foot ({brief(first)})")
    if shots:
        page.wait_for_timeout(500)
        page.screenshot(path=str(shots / "links-desktop-plain.png"))

    long = []
    for i, name in enumerate(page.evaluate("viewer.contract.views.map(v => v.name)")):
        page.select_option("#view", str(i))
        slug = page.evaluate("s => s.toLowerCase().replace(/\\W+/g, '-')", name)
        wait(page, "s => new URLSearchParams(location.search).get('view') === s && !viewer.moving()", slug)
        page.wait_for_timeout(700)   # as long as the camera link waits before it writes a place
        if page.evaluate("new URLSearchParams(location.search).has('cam')"):
            long.append(name)
    check(not long, f"desktop: every named view's link is only its name {long}")

    page.select_option("#view", "0")
    wait(page, "!viewer.moving()")
    page.mouse.move(560, 520)
    page.mouse.down()
    page.mouse.move(690, 470, steps=8)
    page.mouse.up()
    page.keyboard.press("[")
    check(wait(page, CAUGHT_UP), f"desktop: after a drag the address has the camera ({page.evaluate('location.search')})")
    here = page.evaluate(POSE)
    back = again(page)
    check(same(here, back), f"desktop: a reload stands in the same place, same view angle ({brief(here)}; {brief(back)})")
    new_angle(page)

    # on the way too, not only at the end: a drag glides on for as many frames as it needs, which is seconds on a slow phone
    page.keyboard.press("1")
    wait(page, "!viewer.moving() && !new URLSearchParams(location.search).has('cam')")
    page.keyboard.down("d")
    check(wait(page, "new URLSearchParams(location.search).has('cam')"), "desktop: the address follows while you are still moving (D held down)")
    page.keyboard.up("d")
    check(wait(page, CAUGHT_UP), "desktop: and has the place where you stop")

    on_foot(page, "desktop", "kitchen", False, shots)
    page.keyboard.press("Escape")
    check(wait(page, CAUGHT_UP) and not page.evaluate("new URLSearchParams(location.search).has('walk')"), "desktop: stop walking, and the address isn't on foot any more")

    old = [-6.512, 3.234, 9.255, 0.251, 1.602, 0.004]   # eye and target to the millimetre: every link a comment kept before
    p = opened(page, f"{base}?view=street&cam={','.join(map(str, old))}")
    aim = [b - a for a, b in zip(old, old[3:])]
    size = sum(v * v for v in aim) ** 0.5
    check(not p["walking"] and max(abs(a - b) for a, b in zip(p["eye"], old)) < 0.002 and max(abs(a - b / size) for a, b in zip(p["dir"], aim)) < 0.002, f"desktop: a link from before opens where it says ({brief(p)})")

    plan = page.evaluate("viewer.contract.views.findIndex(v => v.section != null)")
    check(plan >= 0, "desktop: the example has a plan cut to check with")
    slug = page.evaluate("i => viewer.contract.views[i].name.toLowerCase().replace(/\\W+/g, '-')", plan)
    p = opened(page, f"{base}?view={slug}&cam=0,1.6,0,90,0&walk=0")
    check(p["walking"] and page.evaluate("viewer.renderer.clippingPlanes.length") == 0, "desktop: on foot, a plan cut doesn't take the ceiling away")

    # the place a comment keeps: there, somewhere else, and back, with the design it was about
    opened(page, base + "?view=street&state=existing")
    page.evaluate("viewer.controls.flyTo([4, 3, 8], [0, 1, 0], {instant: true})")
    here = page.evaluate(POSE)
    page.evaluate("window.kept = viewer.forComments.view()")
    page.evaluate("viewer.setState('proposed')")
    page.select_option("#view", "2")
    wait(page, "!viewer.moving()")
    page.evaluate("viewer.forComments.goTo(window.kept)")
    check(wait(page, "viewer.state() === 'existing' && !viewer.moving()") and same(here, page.evaluate(POSE)), f"desktop: a comment's place goes back there, design and all ({page.evaluate('window.kept')})")
    page.evaluate("viewer.forComments.goTo('4,3,8,0,1,0')")
    check(wait(page, "viewer.camera.position.distanceTo(new viewer.THREE.Vector3(4, 3, 8)) < 0.01"), "desktop: and so does an older note's, which is only the camera")
    hit, pin = page.evaluate("(() => { const h = viewer.forComments.pick(560, 480); return [h, h && viewer.forComments.project(h)]; })()")
    check(hit and hit["label"] and pin and abs(pin[0] - 560) < 1 and abs(pin[1] - 480) < 1, f"desktop: a tap for a comment finds a thing, and its pin sits where the tap was ({hit and hit['label']}, {pin})")
    check(page.evaluate("viewer.forComments.project({x: 0, y: 0, z: 500})") is None, "desktop: a pin behind you isn't on the screen")
    colors = page.evaluate("""() => { const f = viewer.forComments.frame(), c = document.createElement('canvas'); c.width = 64; c.height = 45; const g = c.getContext('2d');
      g.drawImage(f, 0, 0, 64, 45); const d = g.getImageData(0, 0, 64, 45).data, seen = new Set(); for (let i = 0; i < d.length; i += 4) if (d[i + 3]) seen.add((d[i] >> 4) * 256 + (d[i + 1] >> 4) * 16 + (d[i + 2] >> 4)); return seen.size; }""")
    check(colors > 10, f"desktop: the picture for a comment has the model in it ({colors} colors)")
    slider(page)
    check(not errors, f"desktop: no page errors {errors[:2]}")
    page.close()


def new_angle(page):
    """A new view angle is in the address at once. It doesn't wait for the camera to come to rest, or for a flight
    to land, so a reload right after it keeps it. First the page is left until it has written nothing for half a
    second: writes come 400 ms apart at least, and this one shouldn't have to wait its turn."""
    address, link = page.evaluate("""async () => { const write = history.replaceState, start = performance.now(); let last = start;
      history.replaceState = function (...a) { last = performance.now(); return write.apply(this, a); };
      while (performance.now() - last < 500 && performance.now() - start < 20000) await new Promise(f => setTimeout(f, 50));
      viewer.controls.fov.step(-1);
      history.replaceState = write;
      return [location.search.slice(1), viewer.forComments.view()]; }""")
    check(address == link, f"desktop: a new view angle is in the address at once (?{address}, and the link is ?{link})")


def slider(page):
    """A slider dragged through 180 values as fast as the page takes them (60 a second on a real GPU): the
    address keeps up, and is written far less often than Safari allows (100 times in 10 seconds, then it
    throws). Only Safari has the limit, so the writes are counted, whichever browser this is."""
    page.evaluate("""() => { const write = history.replaceState.bind(history); window.writes = [];
      history.replaceState = (...a) => { window.writes.push(performance.now()); return write(...a); }; }""")
    final, took = page.evaluate("""async () => { const r = document.querySelector('#panel input[aria-label="Exposure"]'), was = Number(r.value), t0 = performance.now();
      const set = v => { r.value = v; r.dispatchEvent(new Event('input', {bubbles: true})); };
      for (let i = 0; i < 180; i++) { set(-2 + 4 * ((i % 60) / 60)); await new Promise(f => setTimeout(f, 16)); }
      set(was === 0.7 ? 0.6 : 0.7);
      return [Number(r.value), performance.now() - t0]; }""")
    page.wait_for_timeout(600)
    writes, values = page.evaluate("[window.writes.length, [...new URLSearchParams(location.search).values()].map(Number)]")
    check(2 <= writes <= took / 390 + 3, f"desktop: a slider dragged through 180 values writes the address once each 400 ms at most ({writes} writes in {took / 1000:.1f} s)")
    check(final in values, f"desktop: and the last value is the one in the address ({final} in {page.evaluate('location.search')})")


def phone(p, browser, base, shots):
    page = browser.new_page(**p.devices["iPhone 13"])
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    first = opened(page, base)
    check(not first["walking"], f"phone: a plain link opens looking around ({brief(first)})")
    if shots:
        page.wait_for_timeout(500)
        page.screenshot(path=str(shots / "links-phone-plain.png"))
    page.tap(".mm-pill")
    on_foot(page, "phone", "living", True, shots)
    check(page.is_visible(".vc-stick"), "phone: with the joystick up, ready to walk on")
    check(not errors, f"phone: no page errors {errors[:2]}")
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
        phone(p, browser, base, shots)
        browser.close()
    print(f"\n{len(failures)} failed" if failures else "\nall good")
    sys.exit(bool(failures))


if __name__ == "__main__":
    main()
