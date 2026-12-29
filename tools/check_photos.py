# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.65.2", "numpy>=1.26", "pyyaml>=6"]
# ///
"""Use the reference photos (site/photos) and the north indicator like a person would, on a
desktop and on a phone.

    uv run tools/check_photos.py http://localhost:8000/ [--shots DIR]

Opens a photo from the panel: the camera stands where the photo was taken, the photo shows over
the model and lines up with it (the same pinhole tools/solve_camera.py solves, to the pixel), the
slider changes its opacity, prev and next change the photo, `?photo=<id>` opens one directly, and
leaving gives the controls back. The photo's card never overlaps the mini map, the walk pad or
the joystick. Then the north indicator: the needle follows the camera, the N stays upright, and
it agrees with the mini map's north arrow. Then a model with dated states, each with photos of its
own: the list and the pins go with the state on screen. Headless WebGL is slow, so it waits on
state, never on a fixed time.
"""

import math
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import solve_camera  # noqa: E402

failures = []


def check(ok, msg):
    print(("ok   " if ok else "FAIL ") + msg)
    if not ok:
        failures.append(msg)


READY = "window.viewer && document.body.classList.contains('ready')"
FRAMES = "n => new Promise(done => { const f = () => (n-- ? requestAnimationFrame(f) : done()); f(); })"
STANDING = "id => viewer.refs.standing()?.id === id && !viewer.moving() && document.querySelector('.ph-over img').complete && document.querySelector('.ph-over img').naturalWidth > 0"
OVERLAP = """([a, b]) => { const A = document.querySelector(a)?.getBoundingClientRect(), B = document.querySelector(b)?.getBoundingClientRect();
  return !!A && !!B && A.width > 0 && B.width > 0 && A.left < B.right && B.left < A.right && A.top < B.bottom && B.top < A.bottom; }"""
ON_TOP = """sel => { const e = document.querySelector(sel); if (!e) return false; const b = e.getBoundingClientRect(); if (!b.width) return false;
  const top = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2); return !!top && (top === e || e.contains(top)); }"""
BOX = "sel => { const b = document.querySelector(sel).getBoundingClientRect(); return {x: b.left, y: b.top, w: b.width, h: b.height}; }"
POSE = """() => { const v = viewer, f = v.camera.getWorldDirection(new v.THREE.Vector3()), p = v.camera.position;
  return {at: [p.x, -p.z, p.y], heading: (Math.atan2(f.x, -f.z) * 180 / Math.PI + 360) % 360, pitch: Math.asin(f.y) * 180 / Math.PI}; }"""
# where the viewer draws a model point (x, y, z), in screen pixels
SCREEN = """pts => pts.map(([x, y, z]) => { const q = new viewer.THREE.Vector3(x, z, -y).project(viewer.camera); return [(q.x + 1) / 2 * innerWidth, (1 - q.y) / 2 * innerHeight, q.z]; })"""


def ready(page, base, query=""):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base + query)
    page.wait_for_function(READY, timeout=90000)
    return errors


def wait(page, expr, arg=None, timeout=30000):
    try:
        page.wait_for_function(expr, arg=arg, timeout=timeout)
        return True
    except Exception:
        return False


def turn(a, b):
    return abs((a - b + 180) % 360 - 180)


def stands_in(page, label, photo):
    """The camera is where the photo was taken, looking the way it looked, and the photo over the
    model lines up with it: model corners land where the pinhole camera of the photo puts them."""
    check(wait(page, STANDING, photo["id"]), f"{label}: standing in {photo['id']}, its picture loaded")
    pose = page.evaluate(POSE)
    d = math.dist(pose["at"], photo["at"])
    check(d < 0.03, f"{label}: the camera stands at the photo's `at` ({d * 100:.1f} cm off)")
    check(turn(pose["heading"], photo["heading"]) < 0.4 and abs(pose["pitch"] - photo["pitch"]) < 0.4,
          f"{label}: looking the photo's way (heading {pose['heading']:.1f}, pitch {pose['pitch']:.1f})")
    check(page.evaluate("viewer.state()") == photo["era"], f"{label}: the model shows the photo's era ({photo['era']})")
    img = page.evaluate(BOX, ".ph-over img")
    check(page.is_visible(".ph-over img") and abs(img["w"] / img["h"] - photo["aspect"]) < 0.01, f"{label}: the photo shows over the model, undistorted")
    # the photo's own pinhole (tools/solve_camera.py), scaled to the picture as drawn, against three's camera
    m = page.evaluate("viewer.contract.minimap")
    pts = [[x, y, z] for x, y in m["outline"] for z in (0.0, 3.0)] + [[x, y, 0.0] for r in m["rooms"] for x, y in r["poly"]]
    fpx = (img["h"] / 2) / math.tan(math.radians(photo["vfov"]) / 2)
    cam = (*photo["at"], photo["heading"], photo["pitch"], photo.get("roll", 0), fpx)
    uv, depth = solve_camera.project(cam, pts, img["w"], img["h"])
    seen = page.evaluate(SCREEN, pts)
    worst, n = 0.0, 0
    for (u, v), dep, (sx, sy, _) in zip(uv, depth, seen):
        if dep > 0.5 and 0 <= u <= img["w"] and 0 <= v <= img["h"]:
            worst, n = max(worst, math.hypot(img["x"] + u - sx, img["y"] + v - sy)), n + 1
    check(n >= 3 and worst < 1.5, f"{label}: model and photo line up ({n} known corners, worst {worst:.2f} px)")
    return img


def set_opacity(page, value):
    page.evaluate("v => { const i = document.querySelector('.ph-fade input'); i.value = v; i.dispatchEvent(new Event('input', {bubbles: true})); }", value)
    return float(page.evaluate("document.querySelector('.ph-over').style.opacity"))


def compass(page, label):
    """The needle points north for this camera, the N is upright on the north side, and the mini
    map's north arrow (drawn from up_bearing) says the same."""
    got = page.evaluate("""() => { const c = document.getElementById('compass'), i = c.querySelector('i'), cb = c.getBoundingClientRect(), ib = i.getBoundingClientRect();
      const m = new DOMMatrix(getComputedStyle(i).transform), needle = new DOMMatrix(getComputedStyle(c.querySelector('span')).transform);
      const rot = s => Number(/rotate\\(([-\\d.e]+)/.exec(document.querySelector(s)?.getAttribute('transform') || '')?.[1]);
      return {north: parseFloat(getComputedStyle(c).getPropertyValue('--north')), upright: Math.abs(m.b) < 1e-3 && m.a > 0.999,
        needle: Math.atan2(needle.b, needle.a) * 180 / Math.PI,
        n: Math.atan2(ib.left + ib.width / 2 - cb.left - cb.width / 2, -(ib.top + ib.height / 2 - cb.top - cb.height / 2)) * 180 / Math.PI,
        r: Math.hypot(ib.left + ib.width / 2 - cb.left - cb.width / 2, ib.top + ib.height / 2 - cb.top - cb.height / 2), size: cb.width,
        label: c.getAttribute('aria-label'), mapNorth: rot('.mm-north'), mapYou: rot('.mm-you'), bearing: viewer.contract.site.y_bearing}; }""")
    pose = page.evaluate(POSE)
    want = -(got["bearing"] + pose["heading"])
    check(turn(got["north"], want) < 0.2 and turn(got["needle"], want) < 0.2, f"{label}: the needle points north ({got['north'] % 360:.1f} deg on screen)")
    check(got["upright"] and turn(got["n"], want) < 3 and got["size"] / 4 < got["r"] < got["size"] / 2,
          f"{label}: the N is upright, on the north side of the dial, inside it")
    check(got["label"] and "Facing" in got["label"], f"{label}: it says which way you face ({got['label']})")
    if not math.isnan(got["mapNorth"]) and not math.isnan(got["mapYou"]):
        check(turn(got["north"], got["mapNorth"] - got["mapYou"]) < 0.6, f"{label}: the mini map's north arrow agrees (map north {got['mapNorth']:.0f}, marker {got['mapYou']:.1f})")
    return got


def desktop(browser, base, shots):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    errors = ready(page, base, "?view=street")
    photos = page.evaluate("viewer.contract.photos")
    by = {p["id"]: p for p in photos}
    check(len(photos) >= 2 and any(p["room"] for p in photos) and any(not p["room"] for p in photos), f"the example has reference photos, inside and outside ({len(photos)})")
    check(page.locator("fieldset.photos .ph-thumb").count() == len(photos), "desktop: the panel lists every photo")
    check(page.evaluate("viewer.scene.getObjectByName('photo-pins').children.filter(m => m.visible).length") == len(photos), "desktop: every photo has a pin in the model")
    lens0, polar0 = page.evaluate("[viewer.controls.fov.lens, viewer.orbit.maxPolarAngle]")

    # the north indicator, before anything else moves the camera
    compass(page, "desktop street")
    if shots:
        page.locator("#compass").screenshot(path=str(shots / "compass-desktop-street.png"))

    # and as the camera orbits: four sides of the house, from the orbit's own target
    for deg in (40, 130, 220, 310):
        page.evaluate("""d => { const v = viewer, t = v.orbit.target, a = d * Math.PI / 180; v.camera.position.set(t.x - 12 * Math.sin(a), t.y + 5, t.z + 12 * Math.cos(a)); v.orbit.update(); }""", deg)
        wait(page, "d => { const f = viewer.camera.getWorldDirection(new viewer.THREE.Vector3()), h = Math.atan2(f.x, -f.z) * 180 / Math.PI; return Math.abs((h - d + 540) % 360 - 180) < 0.3 && Math.abs((viewer.compass.heading() - document.getElementById('compass').dataset.heading + 540) % 360 - 180) < 0.1; }", deg)
        compass(page, f"desktop orbit {deg}")

    # open the first photo from the panel
    first, second = photos[0], photos[1]
    page.click(f".ph-thumb[data-id='{first['id']}']")
    img = stands_in(page, "desktop", first)
    panel = page.evaluate(BOX, "#panel")
    check(img["x"] >= 0 and img["x"] + img["w"] <= panel["x"] + 1, "desktop: the photo is beside the design panel, not under it")
    check(page.is_visible(".ph-card") and page.locator(".ph-go").inner_text() == "Standing here", "desktop: the photo's card is open")
    check(wait(page, "id => new URLSearchParams(location.search).get('photo') === id", first["id"]), "desktop: the link carries ?photo=")
    for other, what in ((".mm-card", "mini map"), ("#panel", "design panel"), ("#dock", "dock"), ("#compass", "north indicator"), ("#title", "title")):
        check(page.is_visible(other) and not page.evaluate(OVERLAP, [".ph-card", other]), f"desktop: the card is clear of the {what}")
    compass(page, "desktop in a photo")

    # the slider is the photo's opacity
    check(abs(set_opacity(page, 20) - 0.2) < 1e-6 and abs(set_opacity(page, 100) - 1) < 1e-6, "desktop: the slider sets the photo's opacity (Model 0 .. Photo 100)")
    if shots:
        set_opacity(page, 55)
        page.wait_for_timeout(600)
        page.screenshot(path=str(shots / "photos-desktop.png"))
    page.click(".ph-switch input")
    check(not page.is_visible(".ph-over img"), "desktop: Photo over model off hides it")
    page.click(".ph-switch input")
    check(page.is_visible(".ph-over img"), "desktop: and on shows it again")

    # next and previous
    page.click(".ph-step [data-act=next]")
    stands_in(page, "desktop next", second)
    check(page.locator(".ph-step i").inner_text() == f"2/{len(photos)}", "desktop: the card counts 2 of them")
    page.click(".ph-step [data-act=prev]")
    stands_in(page, "desktop prev", first)
    page.click(".ph-step [data-act=prev]")
    stands_in(page, "desktop prev wraps", photos[-1])

    # leaving: Esc closes the card, the photo comes off, the lens and the orbit limits come back
    page.keyboard.press("Escape")
    check(wait(page, "!viewer.refs.standing() && !viewer.refs.selected()"), "desktop: Esc leaves the photo")
    check(not page.is_visible(".ph-card") and not page.is_visible(".ph-over img"), "desktop: the card and the photo are gone")
    lens1, polar1, enabled = page.evaluate("[viewer.controls.fov.lens, viewer.orbit.maxPolarAngle, viewer.orbit.enabled]")
    check(lens1 == lens0 and abs(polar1 - polar0) < 1e-9 and enabled, "desktop: the lens and the orbit limits are back")
    check(wait(page, "!new URLSearchParams(location.search).has('photo')"), "desktop: the link drops ?photo=")
    before = page.evaluate(POSE)
    page.keyboard.down("ArrowLeft")
    moved = wait(page, "h => { const f = viewer.camera.getWorldDirection(new viewer.THREE.Vector3()); return Math.abs(((Math.atan2(f.x, -f.z) * 180 / Math.PI - h + 540) % 360) - 180) > 2; }", before["heading"])
    page.keyboard.up("ArrowLeft")
    check(moved, "desktop: the keys move the camera again")

    # a pin in the model opens the card; a drag takes the photo off but keeps the card
    page.goto(base + "?view=back-yard")
    page.wait_for_function(READY, timeout=90000)
    yard = by.get("rear-yard") or next(p for p in photos if not p["room"])
    x, y, z = page.evaluate(SCREEN, [yard["at"]])[0]
    check(0 < z < 1, "desktop: the yard photo's pin is in view from the back yard")
    page.mouse.click(x, y)
    check(wait(page, "id => viewer.refs.selected()?.id === id && !viewer.refs.standing()", yard["id"]), "desktop: tapping a pin opens that photo's card, without moving")
    page.click(".ph-go")
    stands_in(page, "desktop pin", yard)
    # P flips the model under the photo: today's photo over the proposed design, without moving
    page.keyboard.press("p")
    check(wait(page, "viewer.state() === 'proposed' && !viewer.moving()") and page.evaluate("viewer.refs.standing()?.id") == yard["id"] and page.is_visible(".ph-over img"),
          "desktop: P shows the proposal under the photo, still standing in it")
    if shots:
        set_opacity(page, 50)
        page.wait_for_timeout(1500)
        page.screenshot(path=str(shots / "photos-desktop-proposed.png"))
    page.keyboard.press("p")
    check(wait(page, "viewer.state() === 'existing'"), "desktop: P again is back to the photo's era")
    # let go of a drag and the view glides on for a moment: a photo picked in that moment stays on
    page.mouse.move(500, 450)
    page.mouse.down()
    page.mouse.move(700, 440, steps=4)
    page.mouse.up()
    page.click(".ph-go:has-text('Stand here')")
    wait(page, STANDING, yard["id"])
    page.evaluate(FRAMES, 20)   # what is left of a drag goes by frames, not by time
    check(page.evaluate("viewer.refs.standing()?.id") == yard["id"], "desktop: a photo picked right after a drag stays on")
    page.mouse.move(500, 450)
    page.mouse.down()
    page.mouse.move(560, 460, steps=4)
    page.mouse.up()
    check(wait(page, "!viewer.refs.standing()") and page.is_visible(".ph-card") and page.locator(".ph-go").inner_text() == "Stand here", "desktop: a drag takes the photo off and offers Stand here again")
    # Walk takes the card's corner: the card steps aside for the walk pad
    page.keyboard.press("g")
    check(wait(page, "viewer.controls.walk.on") and page.is_visible(".vc-pad") and not page.is_visible(".ph-card"), "desktop: walking, the card steps aside for the walk pad")
    wait(page, "!viewer.moving()")
    compass(page, "desktop walking")
    page.keyboard.press("Escape")

    # the plan views look straight down: the needle follows the top of the screen
    page.goto(base + "?view=first-floor-plan")
    page.wait_for_function(READY, timeout=90000)
    wait(page, "!viewer.moving()")
    got = page.evaluate("[parseFloat(getComputedStyle(document.getElementById('compass')).getPropertyValue('--north')), viewer.contract.site.y_bearing]")
    check(turn(got[0], -got[1]) < 1.5, f"desktop plan: looking straight down, north is {got[1]} deg from the top of the screen")

    # a link straight to a photo
    inside = next(p for p in photos if p["room"])
    page.goto(base + f"?photo={inside['id']}")
    page.wait_for_function(READY, timeout=90000)
    stands_in(page, "desktop ?photo=", inside)
    if shots:
        set_opacity(page, 55)
        page.wait_for_timeout(600)
        page.screenshot(path=str(shots / "photos-desktop-inside.png"))
    check(not errors, f"desktop: no page errors {errors[:2]}")
    page.close()


# A second photo viewer on the page, with the example's three photos shared out between made-up states: two from 2020, one from today
STATES = """async more => { const {mountPhotos} = await import(new URL('photos/photos.js', document.baseURI)), v = viewer, [a, b, c] = v.contract.photos;
  window.two?.destroy(); v.refs.hide(true);
  const scene = new v.THREE.Group(); v.scene.add(scene);
  window.two = mountPhotos({THREE: v.THREE, scene, camera: v.camera, orbit: v.orbit, controls: v.controls, canvas: v.renderer.domElement,
    photos: [{...a, era: 'then'}, {...b, era: 'now'}, {...c, era: 'then'}], eras: {then: '2020', now: 'Today', plan: 'Planned'}, matchEra: async p => window.two.setEra(p.era), ...more});
  window.twoPins = () => scene.getObjectByName('photo-pins').children.filter(m => m.visible);
  document.querySelector('fieldset.photos').replaceWith(two.section()); }"""
LISTED = """() => { const f = document.querySelector('fieldset.photos'); return {photos: [...f.querySelectorAll('.ph-thumb')].map(b => b.dataset.id), on: f.querySelector('[data-era][aria-pressed=true]')?.textContent ?? null,
  picks: [...f.querySelectorAll('[data-era]')].map(b => b.textContent), says: f.querySelector('.ph-none')?.textContent ?? null, pins: twoPins().map(m => m.userData.photo.id), colours: [...new Set(twoPins().map(m => m.material.color.getHexString()))]}; }"""


def states(browser, base, shots):
    """A model with dated states, each with its own photos (`era` and setEra)."""
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    errors = ready(page, base, "?view=street")
    a, b, c = (p["id"] for p in page.evaluate("viewer.contract.photos"))
    then, now, every = [a, c], [b], [a, b, c]
    pick = lambda text: page.click(f"fieldset.photos [data-era]:has-text('{text}')")

    def shows(label, listed, on, pins, colour=None):
        got = page.evaluate(LISTED)
        check(got["photos"] == listed and got["on"] == on, f"{label}: the list is on {got['on']}, {len(got['photos'])} photos")
        check(got["pins"] == pins, f"{label}: {len(got['pins'])} pins")
        if colour:
            check(got["colours"] == [colour], f"{label}: the pins' colour is {got['colours']}")
        return got

    # left out, nothing changes: every photo and every pin, whatever is on screen
    page.evaluate(STATES, {})
    shows("no era given", every, "All", every, "c4561a")

    page.evaluate(STATES, {"era": "now", "pinColor": {"then": 0x2F5D62}, "pinMin": 0.15})
    shows("states: opens on today's", now, "Today (1)", now, "c4561a")
    if shots:
        page.locator("fieldset.photos").scroll_into_view_if_needed()
        page.screenshot(path=str(shots / "photos-states-today.png"))
    page.evaluate("two.setEra('then')")
    shows("states: the model goes to 2020, the list too", then, "2020 (2)", then, "2f5d62")
    if shots:
        page.locator("fieldset.photos").scroll_into_view_if_needed()
        page.screenshot(path=str(shots / "photos-states-2020.png"))
    pick("All")
    shows("states: All", every, "All", then)
    page.evaluate("two.setEra('now')")
    shows("states: All stays when the model changes; the pins go with it", every, "All", now)
    pick("2020")
    page.evaluate("two.setEra('plan')")
    shows("states: so does another state's list", then, "2020 (2)", [])
    page.evaluate("two.setEra('then')")
    pick("2020")
    page.evaluate("two.setEra('now')")
    shows("states: picking the state on screen follows it again", now, "Today (1)", now)
    page.evaluate("two.setEra('plan')")
    got = shows("states: one without photos", [], "Planned (0)", [])
    check(got["says"] == "None from this era yet." and got["picks"] == ["2020 (2)", "Today (1)", "Planned (0)", "All"], f"states: it says so ({got['says']}), and the others are a tap away")

    # a photo from another state: the model goes there (matchEra), and the list and the card's count go along
    page.evaluate("id => two.stand(two.byId(id), {instant: true})", c)
    check(wait(page, "id => two.standing()?.id === id", c), "states: standing in a photo from 2020")
    got = page.evaluate(LISTED)
    count = page.locator(".ph-card:not([hidden]) .ph-step i").inner_text()
    check(got["on"] == "2020 (2)" and count == "2/2", f"states: the list is on {got['on']}, the card counts {count}")
    page.evaluate("two.leave()")
    pick("All")
    count = page.locator(".ph-card:not([hidden]) .ph-step i").inner_text()
    check(count == "3/3", f"states: with All picked, the open card counts {count}")
    page.evaluate("two.select(null)")
    pick("2020")

    # a state that `eras` has no name for keeps the list as it was
    page.evaluate("two.setEra('sketch')")
    shows("states: one without a name", then, "2020 (2)", [])
    page.evaluate("two.setEra('then')")

    # beside a pin: as small as the page asks for, or 0.7 as ever
    beside = """id => { const p = two.byId(id), m = twoPins().find(m => m.userData.photo === p); viewer.camera.position.copy(m.position); viewer.camera.position.y += 1; two.tick(); return m.scale.x; }"""
    small = page.evaluate(beside, a)
    page.evaluate(STATES, {"pinColor": 0x2F5D62})
    shows("one colour for all", every, "All", every, "2f5d62")
    usual = page.evaluate(beside, a)
    check(abs(small - 0.15) < 1e-6 and abs(usual - 0.7) < 1e-6, f"states: a metre from a pin it is {small:.2f} of its size with pinMin 0.15, and {usual:.2f} without")
    check(not errors, f"states: no page errors {errors[:2]}")
    page.close()


def phone(p, browser, base, shots):
    page = browser.new_page(**p.devices["iPhone 13"])
    errors = ready(page, base, "?view=street")
    photos = page.evaluate("viewer.contract.photos")
    first, second = photos[0], photos[1]
    width, height = page.evaluate("[innerWidth, innerHeight]")
    compass(page, "phone street")
    if shots:
        page.locator("#compass").screenshot(path=str(shots / "compass-phone-street.png"))

    # from the design sheet
    page.tap("#panel-toggle")
    page.tap(f".ph-thumb[data-id='{first['id']}']")
    img = stands_in(page, "phone", first)
    check(not page.evaluate("document.body.classList.contains('panel-open')"), "phone: picking a photo folds the design sheet away")
    card = page.evaluate(BOX, ".ph-card")
    check(card["x"] >= 0 and card["x"] + card["w"] <= width and card["y"] > height * 0.45, f"phone: the card is on screen, in the lower half ({card['y']:.0f} of {height})")
    check(img["x"] >= -1 and img["x"] + img["w"] <= width + 1 and img["y"] >= 0 and img["y"] + img["h"] <= card["y"] + 1,
          f"phone: the whole photo is on screen above its card (photo {img['y']:.0f}..{img['y'] + img['h']:.0f}, card from {card['y']:.0f})")
    for other, what in (("#dock", "dock"), ("#panel-toggle", "design sheet's handle"), (".mm-pill", "Map pill"), ("#compass", "north indicator"), ("#title", "title")):
        check(page.is_visible(other) and not page.evaluate(OVERLAP, [".ph-card", other]), f"phone: the card is clear of the {what}")
    page.tap(".mm-pill")
    check(page.is_visible(".mm-map") and not page.evaluate(OVERLAP, [".ph-card", ".mm-card"]), "phone: the open mini map is clear of the card")
    check(page.evaluate("viewer.refs.standing()?.id") == first["id"], "phone: opening the map doesn't take the photo off")
    check(abs(set_opacity(page, 30) - 0.3) < 1e-6 and abs(set_opacity(page, 90) - 0.9) < 1e-6, "phone: the slider sets the photo's opacity")
    if shots:
        set_opacity(page, 55)
        page.wait_for_timeout(600)
        page.screenshot(path=str(shots / "photos-phone-map.png"))
    page.tap(".mm-close")
    if shots:
        page.wait_for_timeout(300)
        page.screenshot(path=str(shots / "photos-phone.png"))

    page.tap(".ph-step [data-act=next]")
    stands_in(page, "phone next", second)
    page.tap(".ph-step [data-act=prev]")
    stands_in(page, "phone prev", first)
    check(wait(page, "id => new URLSearchParams(location.search).get('photo') === id", first["id"]), "phone: the link carries ?photo=")

    # Walk: the photo comes off, and the card is out of the way of the joystick
    page.tap("#walk")
    check(wait(page, "viewer.controls.walk.on && !viewer.refs.standing()"), "phone: Walk takes the photo off")
    for sel, what in ((".vc-stick", "joystick"), (".vc-rise", "up/down"), (".vc-finish", "Stop walking")):
        check(page.evaluate(ON_TOP, sel), f"phone: walking, the {what} is on top")
        check(not page.evaluate(OVERLAP, [".ph-card", sel]), f"phone: the card is clear of the {what}")
    page.tap(".vc-finish")
    check(wait(page, "!viewer.controls.walk.on") and page.is_visible(".ph-card"), "phone: after the walk the card is back, offering Stand here")
    page.tap(".ph-x")
    check(not page.is_visible(".ph-card") and page.evaluate("viewer.orbit.enabled && !viewer.camera.view?.enabled"), "phone: closing it gives the view back (orbit on, the picture centred again)")

    inside = next(q for q in photos if q["room"])
    page.goto(base + f"?photo={inside['id']}")
    page.wait_for_function(READY, timeout=90000)
    stands_in(page, "phone ?photo=", inside)
    if shots:
        set_opacity(page, 55)
        page.wait_for_timeout(600)
        page.screenshot(path=str(shots / "photos-phone-inside.png"))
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
        browser = p.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        desktop(browser, base, shots)
        phone(p, browser, base, shots)
        states(browser, base, shots)
        browser.close()
    if failures:
        print(f"{len(failures)} failed")
        sys.exit(1)


if __name__ == "__main__":
    main()
