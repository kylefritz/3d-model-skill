# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.65.2", "pillow>=10", "pyyaml>=6"]
# ///
"""The look-and-fix loop: shoot the standard review set, tile it, and check the record of what was found.

    uv run tools/look.py http://localhost:8000/ --round 1   # with `make serve` running
    uv run tools/look.py http://localhost:8000/ --clay      # the same set in flat gray, for shape alone
    uv run tools/look.py --check                            # model/looks/*.yaml: rounds, views, defects

The set, all of it computed from the model on the page: four corners, front, back and top from the
model's own bounds, a plan per floor (the contract's `section` views), every room from its corner,
two at dusk, every reference photo beside the model from the same camera, and one phone frame. It
writes stills, labelled sheets (under 1568 px) and manifest.json to out/look/round-N/, plus
round.yaml to paste into the record. docs/look.md has the loop, the record and the common misses.

A script can only catch the mechanical part, and it exits 1 on that: the subject closer than 8%
to an edge of the frame, a subject that is nearly black, a frame of all one color, a room seen from
behind something, a file that didn't load or an error on the page. It can't know that part of the
house was filed as scenery, so it names what the frame cuts near the house and leaves that to you.
Whether the model is right is for whoever reads the sheets.

Conventions it relies on, all of them this repo's viewer's: `window.viewer` (THREE, scene, camera,
renderer, root, contract), meters, Y up, with the model's (x, y, z) at (x, z, -y) and +y running
from the front to the back.
"""
import argparse
import base64
import datetime as dt
import io
import json
import re
import sys
from pathlib import Path

import yaml
from PIL import Image, ImageStat

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import contact_sheet  # noqa: E402

LOOKS = ROOT / "model" / "looks"
OUT = ROOT / "out" / "look"

# Not the subject: a sidewalk that runs on past the neighbors would push the camera down the street.
# A material counts by its first word, so `context` covers `context.trim`.
CONTEXT = "ground,street,context,neighbor,fence,terrain,tree,conifer"
# Worn by both: the sidewalk and the back steps are concrete. The part of it near the house counts.
MIXED = "concrete,paving"
# Hidden in the shots from outside, where it would stand between the camera and the subject.
IN_THE_WAY = "context,neighbor"

MARGIN = 0.10        # what the camera aims for, on the tightest side
MIN_MARGIN = 0.08    # what the check accepts
MAX_MARGIN = 0.20    # more than this on every side and the subject is too small to judge
DARK, DARK_SHARE = 20, 0.60      # luminance (0-255) that counts as near black, and how much of the subject may be
CLEAR_SHARE = 0.4                # a room's camera should see at least this far across it
OPTIONAL = re.compile(r"/api/|/favicon\.ico")   # what a static host doesn't have, and the page does without
FLAT_SHARE = 0.85                # one color over this much of the frame: empty, or the camera is inside something
TILES = 6                        # per sheet: two across, so a tile is about 780 px wide
MAX_TRIES = 3                    # rounds of fixing one surface before it's called an estimate

CORNERS = {"corner-front-left": (-1, 1), "corner-front-right": (1, 1), "corner-back-right": (1, -1), "corner-back-left": (-1, -1)}
MISSES = {   # the names a defect record uses; docs/look.md says what each looks like
    "cropped subject", "floating part", "missing support", "faceted curve", "black interior", "z-fighting stripes",
    "inside-out face", "part through a wall or ceiling", "door that cannot open", "roof visible past the ceiling",
    "unlit night view", "mirrored or buried lettering", "stand-in that reads cheap", "other",
}

READY = "window.viewer && document.body.classList.contains('ready')"

# Runs in the page. One function per job, on window.look.
PAGE = """({context, hide, mixed}) => {
  const v = window.viewer, T = v.THREE, cam = v.camera, first = s => (s || '').split('.')[0];
  const matName = o => [].concat(o.material)[0]?.name || '';
  const meshes = []; v.scene.updateMatrixWorld(true);
  const collect = () => { meshes.length = 0; v.root.traverse(o => { if (o.isMesh) meshes.push(o); }); };
  const points = cut => {   // the subject's vertices in the world, pressed down to a plan's cut
    const out = [], near = new T.Box3(), p = new T.Vector3();
    const take = (o, keep) => {
      const a = o.geometry.attributes.position;
      for (let i = 0; i < a.count; i++) { p.fromBufferAttribute(a, i).applyMatrix4(o.matrixWorld); if (keep(p)) out.push([p.x, cut == null ? p.y : Math.min(p.y, cut), p.z]); }
    };
    const kind = o => first(matName(o));
    for (const o of meshes) if (!context.includes(kind(o)) && !mixed.includes(kind(o))) take(o, q => { near.expandByPoint(q); return true; });
    near.expandByScalar(2.5);
    for (const o of meshes) if (mixed.includes(kind(o))) take(o, q => near.containsPoint(q));
    return out;
  };
  const lens = (w, h, fov, page) => {
    v.renderer.setAnimationLoop(null);
    cam.clearViewOffset(); cam.aspect = w / h; cam.fov = fov; cam.near = 0.05; cam.far = 2000; cam.updateProjectionMatrix();
    if (!page) { v.renderer.setPixelRatio(1); v.renderer.setSize(w, h); }
  };
  const draw = () => { v.renderer.render(v.scene, cam); return v.renderer.domElement.toDataURL('image/png'); };
  // Which pixels are the subject: the same frame with it white and everything else black. A black
  // house under a bright sky is a mostly bright picture.
  const mask = () => {
    const paint = c => new T.MeshBasicMaterial({color: c, side: T.DoubleSide, fog: false, toneMapped: false}), white = paint(0xffffff), black = paint(0x000000);
    const was = [], hid = [], bg = v.scene.background, clear = v.renderer.getClearColor(new T.Color()).clone(), alpha = v.renderer.getClearAlpha();
    const ours = new Set(meshes.filter(o => !context.includes(first(matName(o))) && !mixed.includes(first(matName(o)))));
    v.scene.traverse(o => {
      if (o.isMesh) { was.push([o, o.material]); o.material = ours.has(o) ? white : black; }
      else if ((o.isLine || o.isPoints || o.isSprite) && o.visible) { hid.push(o); o.visible = false; }
    });
    v.scene.background = null; v.renderer.setClearColor(0x000000, 1);
    const url = draw();
    for (const [o, m] of was) o.material = m;
    for (const o of hid) o.visible = true;
    v.scene.background = bg; v.renderer.setClearColor(clear, alpha); white.dispose(); black.dispose();
    return url;
  };
  // What counts as scenery, stands near the subject, and is cut by the frame: "concrete" here would
  // mean the back steps are out of the picture and nobody was told.
  const cutOff = pts => {
    const near = new T.Box3(), p = new T.Vector3(), out = new Set();
    for (const [x, y, z] of pts) near.expandByPoint(p.set(x, y, z));
    near.expandByScalar(2.5);
    for (const o of meshes) {
      const name = matName(o), a = o.geometry.attributes.position;
      if (!o.visible || !context.includes(first(name)) || out.has(name)) continue;
      for (let i = 0; i < a.count; i++) {
        p.fromBufferAttribute(a, i).applyMatrix4(o.matrixWorld);
        if (!near.containsPoint(p)) continue;
        p.project(cam);
        if (Math.abs(p.x) > 1 || Math.abs(p.y) > 1) { out.add(name); break; }
      }
    }
    return [...out];
  };
  // How much room is left on each side, as a share of the frame, measured from the camera as it ended up.
  const margins = pts => {
    cam.updateMatrixWorld(true);
    const m = new T.Matrix4().multiplyMatrices(cam.projectionMatrix, cam.matrixWorldInverse), q = new T.Vector4();
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity, behind = 0;
    for (const [x, y, z] of pts) {
      q.set(x, y, z, 1).applyMatrix4(m);
      if (q.w <= 0) { behind++; continue; }
      x0 = Math.min(x0, q.x / q.w); x1 = Math.max(x1, q.x / q.w); y0 = Math.min(y0, q.y / q.w); y1 = Math.max(y1, q.y / q.w);
    }
    return {left: (1 + x0) / 2, right: (1 - x1) / 2, bottom: (1 + y0) / 2, top: (1 - y1) / 2, behind, points: pts.length};
  };
  window.look = {
    // The camera looks along -dir and backs off until every vertex is inside the frame less its margin.
    // Exact, not a search: each side of the frame is a plane, and the farthest vertex sets it.
    fitted({dir, up, w, h, fov, margin, cut, page, sceneryToo}) {
      collect();
      lens(w, h, fov, page);
      const Z = new T.Vector3(...dir).normalize(), X = new T.Vector3(...(up || [0, 1, 0])).cross(Z).normalize(), Y = Z.clone().cross(X);
      const pts = points(cut), ty = Math.tan(fov * Math.PI / 360) * (1 - 2 * margin), tx = ty * w / h;
      let R = -Infinity, L = -Infinity, U = -Infinity, D = -Infinity;
      for (const [px, py, pz] of pts) {
        const x = px * X.x + py * X.y + pz * X.z, y = px * Y.x + py * Y.y + pz * Y.z, z = px * Z.x + py * Z.y + pz * Z.z;
        R = Math.max(R, x + tx * z); L = Math.max(L, -x + tx * z); U = Math.max(U, y + ty * z); D = Math.max(D, -y + ty * z);
      }
      const back = Math.max((R + L) / 2 / tx, (U + D) / 2 / ty);
      cam.position.copy(X.clone().multiplyScalar((R - L) / 2).addScaledVector(Y, (U - D) / 2).addScaledVector(Z, back));
      cam.quaternion.setFromRotationMatrix(new T.Matrix4().makeBasis(X, Y, Z));
      const hidden = [], sides = [], planes = v.renderer.clippingPlanes;
      if (!sceneryToo) for (const o of meshes) if (hide.includes(first(matName(o))) && o.visible) { o.visible = false; hidden.push(o); }
      if (cut != null) {   // the viewer's plan cut: clip above it and show the cut walls from inside
        v.renderer.clippingPlanes = [new T.Plane(new T.Vector3(0, -1, 0), cut)];
        for (const o of meshes) for (const m of [].concat(o.material)) { sides.push([m, m.side]); m.side = T.DoubleSide; }
      }
      const seen = margins(pts), cut_off = cutOff(pts), subject = mask(), url = draw();   // the picture last: the phone's page is photographed as it's left
      if (!page) { for (const o of hidden) o.visible = true; }
      v.renderer.clippingPlanes = planes; for (const [m, s] of sides) m.side = s;
      return {url, subject, margins: seen, cut_off};
    },
    // Stand 0.5 m in from a corner of the room and look across it. The first corner with a clear
    // view wins: one behind a cabinet or an open door shows the cabinet.
    room({poly, floor, w, h, fov}) {
      collect();
      lens(w, h, fov);
      const c = poly.reduce((s, q) => [s[0] + q[0] / poly.length, s[1] + q[1] / poly.length], [0, 0]);
      const d = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
      const far = a => poly.reduce((m, q) => d(a, q) > d(a, m) ? q : m, a), ray = new T.Raycaster();
      let best = null;
      for (const q of [...poly].sort((a, b) => d(b, far(b)) - d(a, far(a)))) {
        const k = 0.5 * Math.SQRT2 / d(q, c), eye = [q[0] + (c[0] - q[0]) * k, q[1] + (c[1] - q[1]) * k], f = far(q);
        const at = [eye[0] + (f[0] - eye[0]) * 0.8, eye[1] + (f[1] - eye[1]) * 0.8];
        const from = new T.Vector3(eye[0], floor + 1.6, -eye[1]), to = new T.Vector3(at[0], floor + 1.0, -at[1]);
        ray.set(from, to.clone().sub(from).normalize());
        const clear = ray.intersectObjects(meshes, false)[0]?.distance ?? 1e3;
        if (!best || clear > best.clear + 0.5) best = {from, to, clear, across: d(eye, f)};
        if (clear > from.distanceTo(to) * 0.8) break;
      }
      cam.position.copy(best.from); cam.up.set(0, 1, 0); cam.lookAt(best.to); cam.updateMatrixWorld();
      return {url: draw(), clear: best.clear, across: best.across};
    },
    // The camera a reference photo was solved for: the same pinhole as tools/solve_camera.py.
    photo({at, heading, pitch, roll, vfov, w, h}) {
      collect();
      lens(w, h, vfov);
      const r = Math.PI / 180;
      cam.position.set(at[0], at[2], -at[1]); cam.up.set(0, 1, 0);
      cam.lookAt(at[0] + Math.sin(heading * r) * Math.cos(pitch * r), at[2] + Math.sin(pitch * r), -at[1] - Math.cos(heading * r) * Math.cos(pitch * r));
      cam.rotateZ(-(roll || 0) * r); cam.updateMatrixWorld();
      return {subject: mask(), url: draw()};
    },
    // Every solid in one gray, so nothing but shape is left to judge. Glass stays glass.
    clay() {
      collect();
      const gray = new T.MeshStandardMaterial({color: 0xb8b8b4, roughness: 1, side: T.DoubleSide, name: ''}), by = new Map();
      for (const o of meshes) {
        const swap = m => { if (m.transparent) return m; if (!by.has(m.name)) { const c = gray.clone(); c.name = m.name; by.set(m.name, c); } return by.get(m.name); };
        o.material = Array.isArray(o.material) ? o.material.map(swap) : swap(o.material);
      }
      return by.size;
    },
    light(name) { if (!v.display || !v.applyLight) return false; v.display.light = name; v.applyLight(); return true; },
  };
  v.refs?.hide(true);   // photo pins are the viewer's, not the model's
  if (v.display) { v.display.lot = false; }
}"""


# ---------------------------------------------------------------- what the set is

def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", str(s).lower()).strip("-")


def expected(contract, private=False):
    """The names of every shot a full set has for this model, in order. The record is checked against
    the same list, so a room or a photo added later is a room nobody has looked at yet."""
    names = [*CORNERS, "front", "back", "top"]
    names += [slug(v["name"]) for v in contract.get("views", []) if v.get("section") is not None]
    names += ["dusk-front", "dusk-back"] if contract.get("lights") else []
    names += [f"room-{slug(r['id'])}" for r in (contract.get("minimap") or {}).get("rooms", [])]
    names += [f"photo-{slug(p['id'])}" for p in contract.get("photos") or [] if private or not p.get("private")]
    return names + ["phone"]


# ---------------------------------------------------------------- what a script can see in a frame

def framing_fault(m):
    """Why the subject isn't properly in the frame, or None. `m` is the room left on each side."""
    if m.get("behind"):
        return f"cropped subject: {m['behind']} of its points are behind the camera"
    if not m.get("points"):
        return "no subject: every material on the page counts as context"
    side, least = min(((s, m[s]) for s in ("left", "right", "top", "bottom")), key=lambda x: x[1])
    if least < MIN_MARGIN:
        return f"cropped subject: {least * 100:.0f}% left on the {side}, wants about {MARGIN * 100:.0f}%"
    if least > MAX_MARGIN:
        return f"small subject: {least * 100:.0f}% empty on every side"
    return None


def picture_fault(im, subject=None):
    """Nearly black, or nearly all one color. Says nothing about a frame that is merely ugly.
    `subject` is a mask, white where the model is: darkness is measured there, because sky and
    grass keep the frame bright around a house that is black."""
    grey = im.convert("L")
    where = subject.convert("L").resize(grey.size).point(lambda x: 255 if x > 127 else 0) if subject else None
    inside = grey.histogram(where) if where else grey.histogram()
    if sum(inside) and sum(inside[:DARK]) / sum(inside) > DARK_SHARE:
        return (f"nearly black: {sum(inside[:DARK]) / sum(inside) * 100:.0f}% of {'the subject' if where else 'the frame'} "
                "(unlit, inside a solid, or faces the wrong way out)")
    hist, n = grey.histogram(), grey.width * grey.height
    flat = max(sum(hist[max(0, i - 1):i + 2]) for i in range(256)) / n
    if flat > FLAT_SHARE and ImageStat.Stat(grey).stddev[0] < 12:
        return f"empty: {flat * 100:.0f}% of the frame is one tone (the camera may be inside something)"
    return None


def room_fault(clear, across):
    """Something stands in front of the camera, whichever corner it tried."""
    if clear < CLEAR_SHARE * across:
        return f"blocked view: something {clear:.1f} m in front of the camera, in a room {across:.1f} m across"
    return None


# ---------------------------------------------------------------- shooting

def watch(page, errors, where=""):
    """What the page complains about, and what it asked for and didn't get. A viewer that catches a
    failed download carries on, so the porch is missing and no error is thrown."""
    page.on("pageerror", lambda e: errors.append(f"{where}{e}"))
    # the browser's own line about a failed file says less than the response below
    page.on("console", lambda m: errors.append(where + m.text.split("\n")[0]) if m.type == "error" and not m.text.startswith("Failed to load resource") else None)
    page.on("response", lambda r: errors.append(f"{where}{r.status} {r.url}") if r.status >= 400 and not OPTIONAL.search(r.url) else None)
    page.on("requestfailed", lambda r: errors.append(f"{where}didn't load: {r.url} ({r.failure})") if not OPTIONAL.search(r.url) and "ERR_ABORTED" not in str(r.failure) else None)


def decode(url):
    return Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1]))).convert("RGB")


def shoot(args):
    from playwright.sync_api import sync_playwright
    rounds = [int(m[1]) for p in args.out.glob("round-*") if (m := re.fullmatch(r"round-(\d+)", p.name))]
    n = args.round or max(rounds, default=0) + 1
    out = args.out / ("clay" if args.clay else f"round-{n}")
    out.mkdir(parents=True, exist_ok=True)
    words = {k: getattr(args, k).split(",") for k in ("context", "hide", "mixed")}
    W, H, shots, errors, cut_off = 1200, 750, [], [], {}

    def keep(name, im, group, fault=None, private=False, subject=None, **facts):
        folder = out / "private" if private else out
        folder.mkdir(exist_ok=True)
        im.save(folder / f"{name}.png")
        flags = [f for f in (fault, picture_fault(im, decode(subject) if subject else None)) if f]
        shots.append({"name": name, "group": group, "file": str((folder / f"{name}.png").relative_to(out)), "flags": flags, **facts})
        print(("FLAG " if flags else "ok   ") + name + (": " + "; ".join(flags) if flags else ""))

    def wanted(name):
        return not args.only or name in args.only

    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": W, "height": H}, device_scale_factor=1)
        watch(page, errors)
        page.goto(f"{args.base}?{args.query or 'lot=0'}")
        page.wait_for_function(READY, timeout=90000)
        page.evaluate(PAGE, words)
        if args.clay and not page.evaluate("look.clay()"):
            raise SystemExit("--clay found no solid to turn gray")
        contract = page.evaluate("viewer.contract")
        photos = [q for q in contract.get("photos") or [] if args.private or not q.get("private")]
        if args.clay:   # shape only: a photo beside a gray model, dusk and the phone's page say nothing about it
            args.only = args.only or [s for s in expected(contract, args.private) if not s.startswith(("dusk", "photo-")) and s != "phone"]
        names = expected(contract, args.private)
        unknown = [n for n in args.only or [] if n not in names]
        if unknown:
            print(f"no shot called {', '.join(unknown)}. There are: {', '.join(names)}", file=sys.stderr)
            return 2

        def fitted(name, group, dir_, light=None, pg=page, w=W, h=H, **kw):
            if name not in names or not wanted(name):
                return
            if light:
                pg.evaluate("n => look.light(n)", light)
            got = pg.evaluate("a => look.fitted(a)", {"dir": dir_, "w": w, "h": h, "fov": 35, "margin": args.margin, **kw})
            if light:
                pg.evaluate("n => look.light(n)", "day")
            for m in got["cut_off"]:
                cut_off.setdefault(m, []).append(name)
            keep(name, decode(got["url"]), group, framing_fault(got["margins"]), subject=got["subject"], margins={k: round(v, 3) for k, v in got["margins"].items()})

        for name, (x, z) in CORNERS.items():
            fitted(name, "outside", [x, 0.6, z])
        fitted("front", "outside", [0, 0.12, 1])
        fitted("back", "outside", [0, 0.25, -1])
        fitted("top", "above", [0, 1, 0], up=[0, 0, -1])
        for v in contract.get("views", []):
            if v.get("section") is not None:
                fitted(slug(v["name"]), "above", [0, 1, 0], up=[0, 0, -1], cut=v["section"])
        fitted("dusk-front", "above", [1, 0.35, 1], light="dusk")
        fitted("dusk-back", "above", [-1, 0.35, -1], light="dusk")
        for r in (contract.get("minimap") or {}).get("rooms", []):
            name = f"room-{slug(r['id'])}"
            if wanted(name):
                got = page.evaluate("a => look.room(a)", {"poly": r["poly"], "floor": r["floor"], "w": W, "h": H, "fov": 65})
                keep(name, decode(got["url"]), "rooms", room_fault(got["clear"], got["across"]), clear_m=round(got["clear"], 2))
        for q in photos:
            name = f"photo-{slug(q['id'])}"
            if not wanted(name):
                continue
            if q.get("era") in ("existing", "proposed"):
                page.evaluate("s => viewer.setState && viewer.setState(s)", q["era"])
            h = round(W / q["aspect"])
            got = page.evaluate("a => look.photo(a)", {**{k: q.get(k) for k in ("at", "heading", "pitch", "roll", "vfov")}, "w": W, "h": h})
            theirs = Image.open(io.BytesIO(page.request.get(args.base + q["img"]).body())).convert("RGB").resize((W, h))
            keep(name, decode(got["url"]), "photos", private=bool(q.get("private")), subject=got["subject"], fit_px=q.get("fit_px"))
            theirs.save(out / ("private" if q.get("private") else ".") / f"{name}-ref.png")
        page.close()

        # The phone frame is the page itself, panels and all: what a person holding one sees.
        if wanted("phone"):
            pw, ph = 390, 844
            page = browser.new_page(viewport={"width": pw, "height": ph}, device_scale_factor=2, is_mobile=True, has_touch=True)
            watch(page, errors, "phone: ")
            page.goto(f"{args.base}?{args.query or 'lot=0'}&view=street")
            page.wait_for_function(READY, timeout=90000)
            page.evaluate(PAGE, words)
            got = page.evaluate("a => look.fitted(a)", {"dir": [1, 0.6, 1], "w": pw, "h": ph, "fov": 50, "margin": args.margin, "page": True, "sceneryToo": True})
            im = Image.open(io.BytesIO(page.screenshot())).convert("RGB")
            keep("phone", im, "phone", framing_fault(got["margins"]), subject=got["subject"], margins={k: round(v, 3) for k, v in got["margins"].items()})
        browser.close()

    sheets = tile(out, shots)
    flags = [f"{s['name']}: {f}" for s in shots for f in s["flags"]] + [f"the page: {e}" for e in dict.fromkeys(errors)]
    source = contract.get("source_sha256", "")[:12]
    (out / "manifest.json").write_text(json.dumps({
        "round": n, "date": dt.date.today().isoformat(), "source_sha256": source, "shots": shots, "sheets": sheets, "flags": flags, "cut_off": cut_off}, indent=1) + "\n")
    if not args.clay:   # gray stills are never a round: nobody has seen the colors
        (out / "round.yaml").write_text(round_stub(n, source, [s["name"] for s in shots], flags))
    print(f"\n{len(shots)} shots, {len(sheets)} sheets in {out}")
    for s in sheets:
        print("  read", out / s)
    for note in left_out(photos):
        print("  not shot:", note)
    if cut_off:
        print("  scenery the frame cuts beside the house:", "; ".join(f"{m} ({len(v)} shots)" for m, v in cut_off.items()),
              "- if any of it is the house, take it off --context")
    if any(s["file"].startswith("private") for s in shots):
        print("  PRIVATE photos are in", out / "private", "- those sheets never go in a PR")
    if flags:
        print("\n".join(["", *(f"FLAG {f}" for f in flags)]))
    return 1 if flags else 0


def tile(out, shots):
    """Sheets of up to six stills, private photos on their own in private/."""
    sheets = []
    for group in dict.fromkeys(s["group"] for s in shots):
        for private in (False, True):
            stills = []
            for s in shots:
                if s["group"] == group and s["file"].startswith("private") == private:
                    f = out / s["file"]
                    stills += [f.with_name(f"{f.stem}-ref.png"), f] if group == "photos" else [f]
            for i in range(0, len(stills), TILES):
                more = f"-{i // TILES + 1}" if len(stills) > TILES else ""
                rel = f"{'private/' if private else ''}sheet-{group}{more}.jpg"
                contact_sheet.sheet(stills[i:i + TILES], out / rel, pairs=group == "photos")
                sheets.append(rel)
    return sheets


def left_out(shot):
    """Reference photos in model/refs that weren't shot, and why: a silent gap reads as covered."""
    try:
        import refs
        rows, notes = refs.entries()
    except Exception as e:  # no refs folder, or a site with its own list
        return [f"model/refs not read ({e.__class__.__name__})"]
    have = {p["id"] for p in shot}
    return notes + [f"{r['id']} is in model/refs but not on the page: rebuild" for r in rows if str(r["id"]) not in have]


def round_stub(n, source, views, flags):
    lines = [f"  - round: {n}", f"    date: {dt.date.today().isoformat()}", f"    source: \"{source}\"   # what the model was built from",
             "    views: [" + ", ".join(views) + "]", "    looked_at:   # in your own words: what you checked on these sheets"]
    return "\n".join(lines + [f"    # flagged: {f}" for f in flags]) + "\n"


# ---------------------------------------------------------------- the record

def check_record(rec, contract=None, private=False):
    """Everything wrong with one record, as sentences. It can't tell whether anyone looked."""
    bad = []
    rounds, defects = rec.get("rounds") or [], rec.get("defects") or []
    for key in ("title", "rounds"):
        if not rec.get(key):
            bad.append(f"no {key}")
    if not isinstance(rec.get("defects"), list):
        bad.append("no list of defects: if there were none, say so with `defects: []`")
        defects = []
    if not all(isinstance(x, dict) for x in [*rounds, *defects]):
        return [*bad, "a round or a defect is a bare word, not a set of `key: value` lines"]
    numbers = [r.get("round") for r in rounds]
    if numbers != list(range(1, len(rounds) + 1)):
        bad.append(f"rounds are {numbers}, not 1, 2, 3...")
    if len(rounds) < 2:
        bad.append("fewer than two rounds: the second is the one that shows the fixes")
    found = {d.get("found") for d in defects}
    shot, said = {r.get("round"): set(r.get("views") or []) for r in rounds}, {}
    for r in rounds:
        n = r.get("round")
        if len(str(r.get("looked_at") or "").split()) < 5:
            bad.append(f"round {n}: say what was looked at" + ("" if n in found else ", above all in a round that found nothing"))
        words = " ".join(re.findall(r"\w+", str(r.get("looked_at") or "").lower()))
        if words and words in said:
            bad.append(f"round {n}: looked_at is word for word round {said[words]}'s")
        said.setdefault(words, n)
        views = shot[n]
        # a round in the middle may re-shoot only what changed; the first and the last are the whole set
        need = (set(expected(contract, private)) if contract else {*CORNERS, "top", "back", "phone"}) if n in (1, len(rounds)) else set()
        if need - views:
            bad.append(f"round {n}: not covered: {', '.join(sorted(need - views))}")
    seen = set()
    for d in defects:
        name = d.get("name") or "a defect with no name"
        if name in seen:
            bad.append(f"{name}: listed twice")
        seen.add(name)
        bad += [f"{name}: no {k}" for k in ("name", "miss", "where", "found", "status", "why") if not d.get(k)]
        if d.get("miss") and d["miss"] not in MISSES:
            bad.append(f"{name}: miss {d['miss']!r} isn't on the list in docs/look.md (use one, or `other`)")
        if d.get("found") and d["found"] not in numbers:
            bad.append(f"{name}: found in round {d['found']}, which isn't recorded")
        where = d.get("where") or []
        where = {where} if isinstance(where, str) else {str(w) for w in where}
        lost = where - (shot[d["found"]] if d.get("found") in shot else set().union(*shot.values()))
        if lost:
            bad.append(f"{name}: where says {', '.join(sorted(lost))}, which round {d.get('found')} didn't shoot")
        status = d.get("status")
        if status == "fixed":
            seen_in = d.get("seen_fixed")
            if seen_in not in numbers or not isinstance(d.get("found"), int) or seen_in <= d["found"]:
                bad.append(f"{name}: fixed, but no later round is named (`seen_fixed`) that shows it")
            elif seen_in - d["found"] > MAX_TRIES:
                bad.append(f"{name}: more than {MAX_TRIES} rounds on one surface; stop and call it an estimate")
            elif not where & shot[seen_in]:
                bad.append(f"{name}: round {seen_in} is said to show the fix, but shot none of {', '.join(sorted(where)) or 'its views'}")
        elif status == "handed on":
            if not d.get("to"):
                bad.append(f"{name}: handed on, but not to whom (`to`)")
            elif not re.search(r"https?://\S+|#\d+", str(d["to"])):
                bad.append(f"{name}: handed on to {d['to']!r}: give the issue or pull request (#12 or its link), or nobody will pick it up")
        elif status == "open":
            bad.append(f"{name}: still open. Fix it, hand it on, or call it an estimate and say why")
        elif status and status != "estimate, not fixed":
            bad.append(f"{name}: status {status!r} (fixed, handed on, or `estimate, not fixed`)")
    return bad


def check(folder=LOOKS, contract_file=ROOT / "site" / "controls.json"):
    files = sorted(folder.glob("*.yaml"))
    if not files:
        print(f"FAIL no look record in {folder.relative_to(ROOT)}: nobody has recorded looking at this model (docs/look.md)")
        return 1
    contract = json.loads(contract_file.read_text()) if contract_file.exists() else None
    failed = 0
    for f in files:
        try:
            rec = yaml.safe_load(f.read_text())
        except yaml.YAMLError as e:
            rec, bad = {}, [f"not readable: {e.__class__.__name__}"]
        else:
            # rooms and photos come and go, so only the newest record answers for the model as it is
            bad = check_record(rec, contract if f == files[-1] else None) if isinstance(rec, dict) else ["not a record"]
        for b in bad:
            print(f"FAIL {f.name}: {b}")
        failed += bool(bad)
        if not bad:
            by = {}
            for d in rec.get("defects") or []:
                by[d["status"]] = by.get(d["status"], 0) + 1
            print(f"ok   {f.name}: {len(rec['rounds'])} rounds, " + (", ".join(f"{n} {s}" for s, n in by.items()) or "no defects"))
            now, then = (contract or {}).get("source_sha256", "")[:12], str(rec["rounds"][-1].get("source") or "")
            if f == files[-1] and now and then != now:
                print(f"     note: the model has changed since that last round ({then or 'unknown'}, now {now}). Look again if it shows.")
    print("The record is complete. It doesn't prove anyone looked: the sheets in the pull request do." if not failed else "")
    return 1 if failed else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Shoot the review set, or check the record of it.")
    ap.add_argument("base", nargs="?", help="the running site, e.g. http://localhost:8000/")
    ap.add_argument("--check", action="store_true", help="check model/looks/*.yaml instead of shooting")
    ap.add_argument("--round", type=int, help="round number (default: the next one)")
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--clay", action="store_true", help="flat gray, into out/look/clay: settle size and place before any color. Not a round")
    ap.add_argument("--only", nargs="+", help="only these shots, while you work on one thing")
    ap.add_argument("--query", help="settings for the page, as in a share link (default: the site's own)")
    ap.add_argument("--context", default=CONTEXT, help="materials that aren't the subject, by first word")
    ap.add_argument("--mixed", default=MIXED, help="materials the subject shares with the scenery: counted within 2.5 m of it")
    ap.add_argument("--hide", default=IN_THE_WAY, help="materials hidden in the shots from outside")
    ap.add_argument("--margin", type=float, default=MARGIN, help="room to leave around the subject")
    ap.add_argument("--private", action="store_true", help="also photos marked private; they go in round-N/private/")
    args = ap.parse_args(argv)
    if args.check:
        return check()
    if not args.base:
        ap.error("give the site's address, or --check")
    args.base = args.base.rstrip("/") + "/"
    return shoot(args)


if __name__ == "__main__":
    sys.exit(main())
