# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26", "pyyaml>=6", "pillow>=10"]
# ///
"""Check the camera solve (tools/solve_camera.py) and the reference photo list (tools/refs.py).

    uv run tools/check_refs.py

The solve: project known corners through a known camera, then ask for the camera back, with
the lens held and free, with pixel noise, with roll, and without a heading to start from. It
must also say when a solve is weak. The list: photos of people, ids on a never list and private
photos stay out; web copies carry no EXIF; the lens becomes the right angle of view.
No browser and no built site needed.
"""
import math
import sys
import tempfile
from pathlib import Path

import numpy as np
import yaml
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import refs  # noqa: E402
import solve_camera as sc  # noqa: E402

failures = []


def check(ok, msg):
    print(("ok   " if ok else "FAIL ") + msg)
    if not ok:
        failures.append(msg)


# ---------------------------------------------------------------- the pinhole
W, H = 2400, 1800
F26 = sc.fpx_of(26, W)
uv, depth = sc.project((0, 0, 1.5, 0, 0, 0, F26), [[0, 10, 1.5], [1, 10, 1.5], [0, 10, 2.5], [0, -10, 1.5]], W, H)
check(np.allclose(uv[0], [W / 2, H / 2]), "a point straight ahead lands in the middle of the picture")
check(uv[1][0] > W / 2 and abs(uv[1][1] - H / 2) < 1e-6, "heading 0 looks along +y: +x is to the right")
check(uv[2][1] < H / 2, "a higher point is higher in the picture (v runs down)")
check(depth[3] < 0, "a point behind the camera has negative depth")
uv, _ = sc.project((0, 0, 0, 90, 0, 0, F26), [[10, 0, 0], [10, -1, 0]], W, H)
check(np.allclose(uv[0], [W / 2, H / 2]) and uv[1][0] > W / 2, "heading 90 looks along +x, with -y to the right")
uv, _ = sc.project((0, 0, 0, 0, 0, 10, F26), [[1, 10, 0]], W, H)
check(uv[0][1] < H / 2, "a camera rolled clockwise lifts what is on its right")
check(abs(sc.fpx_of(26, 2400) - 1733.33) < 0.01, "a 26 mm lens is 1733 px on a 2400 px picture")

# ---------------------------------------------------------------- recover a known camera
# a made-up house: a 5 x 10 m box with a lower rear wing, corners at grade and at the eaves
CORNERS = [[0, 0, -0.6], [5, 0, -0.6], [0, 0, 6.2], [5, 0, 6.2], [5, 10, 6.2], [0, 10, 6.2],
           [1.5, 14, -0.6], [5, 14, -0.6], [1.5, 14, 5.9], [5, 14, 5.9], [1.5, 10, 5.9]]
TRUE = dict(x=-6.2, y=-9.4, z=1.55, heading=31.0, pitch=6.5, roll=0.0, fpx=F26)


def observe(cam, noise=0.0, seed=1, idx=None):
    pts = [CORNERS[i] for i in (idx if idx is not None else range(len(CORNERS)))]
    uv, depth = sc.project(tuple(cam[n] for n in sc.NAMES), pts, W, H)
    assert (depth > 0).all()
    uv = uv + np.random.default_rng(seed).normal(0, noise, uv.shape)
    return [{"name": f"corner {i}", "at": p, "px": [float(a), float(b)]} for i, (p, (a, b)) in enumerate(zip(pts, uv))]


def off(got, cam=TRUE):
    turn = abs((got["heading"] - cam["heading"] + 180) % 360 - 180)
    return math.dist([got[n] for n in "xyz"], [cam[n] for n in "xyz"]), max(turn, abs(got["pitch"] - cam["pitch"]), abs(got["roll"] - cam["roll"]))


START = {"at": [-4, -12, 1.5], "heading": 20}
got = sc.solve(observe(TRUE), W, H, START, fpx=F26)
d, a = off(got)
check(d < 0.01 and a < 0.01 and got["fit_px"] < 0.01, f"exact corners, lens held: the camera comes back ({d * 100:.2f} cm, {a:.4f} deg, fit {got['fit_px']:.4f} px)")
check(not got["weak"] and not got["warnings"], "a solve from measured corners is not weak")

got = sc.solve(observe(TRUE), W, H, START)
d, a = off(got)
check(d < 0.02 and a < 0.01 and abs(got["fpx"] / F26 - 1) < 0.001, f"lens free: the camera and the lens come back ({d * 100:.2f} cm, {got['focal35']:.2f} mm)")

got = sc.solve(observe(TRUE), W, H, {"at": [-4, -12, 1.5]}, fpx=F26)
d, a = off(got)
check(d < 0.01 and a < 0.01, "no heading to start from: it tries eight and finds the right one")

got = sc.solve(observe(TRUE, noise=1.5), W, H, START, fpx=F26)
d, a = off(got)
check(d < 0.15 and a < 0.3 and 0.5 < got["fit_px"] < 3.5, f"1.5 px of noise: within 15 cm and 0.3 deg, and fit_px reports the noise ({d * 100:.1f} cm, {a:.2f} deg, fit {got['fit_px']:.1f} px)")

rolled = {**TRUE, "roll": 2.5}
got = sc.solve(observe(rolled), W, H, START, fpx=F26, solve_roll=True)
d, a = off(got, rolled)
check(d < 0.01 and a < 0.01, f"a tilted horizon: roll comes back ({got['roll']:.3f} deg)")

got = sc.solve(observe(TRUE, idx=[0, 1, 2, 3]), W, H, START, fpx=F26, hold={"z": TRUE["z"]})
d, a = off(got)
check(d < 0.02 and a < 0.02, "four corners of one wall with the lens and the eye height held: still found")

# ---------------------------------------------------------------- a pose a capture app logged
# One Y-up world point seen by one logged camera, worked out three ways that share no code: the
# OpenGL camera by hand, COLMAP's, and this repo's pinhole after the turn to Z up.
rng = np.random.default_rng(4)
worst = {"colmap": 0.0, "model": 0.0}
for _ in range(200):
    yaw, tip, tilt = rng.uniform(-math.pi, math.pi), rng.uniform(-1.2, 1.2), rng.uniform(-0.6, 0.6)
    ry = np.array([[math.cos(yaw), 0, math.sin(yaw)], [0, 1, 0], [-math.sin(yaw), 0, math.cos(yaw)]])
    rx = np.array([[1, 0, 0], [0, math.cos(tip), -math.sin(tip)], [0, math.sin(tip), math.cos(tip)]])
    rz = np.array([[math.cos(tilt), -math.sin(tilt), 0], [math.sin(tilt), math.cos(tilt), 0], [0, 0, 1]])
    c2w = np.eye(4)
    c2w[:3, :3], c2w[:3, 3] = ry @ rx @ rz, rng.uniform(-5, 5, 3)
    c = np.array([rng.uniform(-1, 1), rng.uniform(-1, 1), -rng.uniform(2, 6)])    # in front of a camera that looks along -z
    p = c2w[:3, :3] @ c + c2w[:3, 3]
    want = np.array([W / 2 + F26 * c[0] / -c[2], H / 2 - F26 * c[1] / -c[2]])     # x right, y up on the picture
    R, t = sc.colmap_pose(c2w)
    q = R @ p + t
    worst["colmap"] = max(worst["colmap"], float(np.abs([W / 2 + F26 * q[0] / q[2], H / 2 + F26 * q[1] / q[2]] - want).max()))
    cam = sc.from_pose(c2w)
    uv, _ = sc.project((*(cam[n] for n in sc.NAMES[:6]), F26), [[p[0], -p[2], p[1]]], W, H)
    worst["model"] = max(worst["model"], float(np.abs(uv[0] - want).max()))
check(worst["model"] < 1e-6, f"an ARKit or nerfstudio pose becomes a reference photo's camera (200 poses, worst {worst['model']:.1e} px)")
check(worst["colmap"] < 1e-6, f"the same pose through COLMAP's axes lands on the same pixel (worst {worst['colmap']:.1e} px)")
for bad, why in ((c2w.T, "a transposed pose"), (c2w * [[1.02], [1.02], [1.02], [1]], "a pose with a scale in it")):
    try:
        sc.from_pose(bad)
        check(False, f"{why} is refused")
    except ValueError:
        check(True, f"{why} is refused")

# ---------------------------------------------------------------- weak solves say so
got = sc.solve(observe(TRUE, idx=[0, 1, 2, 3]), W, H, START)
check(got["weak"] and any("one plane" in w for w in got["warnings"]), "one wall's corners with a free lens: flagged weak (distance and lens trade off)")
pts = observe(TRUE)
pts[3]["from_this_photo"] = True
got = sc.solve(pts, W, H, START, fpx=F26)
check(got["weak"] and any("read off this photo" in w for w in got["warnings"]), "a dimension read off the same photo: flagged weak however small the residual")
e = yaml.safe_load(sc.entry({"id": "t", "file": "x.jpg", "width": W, "height": H, "points": pts}, got))[0]
check(e["weak"] is True and "weak" in e["note"] and e["fit_px"] < 0.1, "the refs entry carries weak: true and says why in its note")
check(all(k in e for k in ("id", "file", "at", "heading", "pitch", "focal35", "fpx", "width", "room", "source", "fit_px", "note", "era")), "the refs entry has every field of the format")
try:
    sc.solve(observe(TRUE, idx=[0, 1]), W, H, START, fpx=F26)
    check(False, "two points can't fix a camera")
except ValueError:
    check(True, "two points for five unknowns is refused, not solved")

# ---------------------------------------------------------------- the list (tools/refs.py)
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    (root / "model/refs").mkdir(parents=True)
    (root / "site").mkdir()
    (root / "shots").mkdir()
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"                        # Make
    exif[0x8825] = {1: "N", 2: (40.0, 0.0, 0.0)}       # a GPS block
    for name in ("yard", "party", "never-me", "attic", "wide", "bath"):
        Image.new("RGB", (2400, 1800) if name != "wide" else (2000, 1000), (120, 140, 160)).save(root / "shots" / f"{name}.jpg", exif=exif)
    base = {"at": [1, 2, 1.5], "heading": 10, "focal35": 26, "width": 2400}
    (root / "model/refs/a.yaml").write_text(yaml.safe_dump({
        "never": ["never-me"],
        "photos": [
            {"id": "yard", "file": "shots/yard.jpg", "title": "Yard", "fit_px": 4, **base},
            {"id": "party", "file": "shots/party.jpg", "people": True, **base},
            {"id": "never-me", "file": "shots/never-me.jpg", **base},
            {"id": "bath", "file": "shots/bath.jpg", "private": True, **base},
            {"id": "gone", "file": "shots/gone.jpg", **base},
            {"id": "no-camera", "file": "shots/yard.jpg"},
            {"id": "wide", "file": "shots/wide.jpg", "at": [0, 0, 1], "heading": 0, "fpx": 1000, "width": 2000, "weak": True, "note": "width read off this photo"},
        ]}))
    (root / "model/refs/b.yaml").write_text(yaml.safe_dump({
        "private": True,
        "photos": [{"id": "attic", "file": "shots/attic.jpg", **base},
                   {"id": "yard", "file": "shots/yard.jpg", "fit_px": 9, **base}]}))
    # the private photo solved again elsewhere, unmarked: a tighter fit, and another id
    (root / "model/refs/c.yaml").write_text(yaml.safe_dump([
        {"id": "bath", "file": "shots/bath.jpg", "fit_px": 1, **base},
        {"id": "upstairs", "file": "shots/bath.jpg", **base}]))
    kw = dict(refs=root / "model/refs", root=root, out_dir=root / "site/refs")
    got, notes = refs.photos(**kw)
    ids = [p["id"] for p in got]
    check(ids == ["yard", "wide"], f"people, the never list, missing files, entries without a camera and private photos stay out ({ids})")
    check(any("shows people" in n for n in notes) and any("never-serve" in n for n in notes) and any("private" in n for n in notes), "each refusal is explained")
    check(sorted(f.name for f in (root / "site/refs").iterdir()) == ["wide.jpg", "wide_t.jpg", "yard.jpg", "yard_t.jpg"], "only the listed photos are copied to the site")
    with Image.open(root / "site/refs/yard.jpg") as im:
        check(max(im.size) == 1600 and not dict(im.getexif()), f"the web copy is 1600 px on its long side with no EXIF ({im.size}, {len(im.getexif())} tags)")
    with Image.open(root / "site/refs/yard_t.jpg") as im:
        check(max(im.size) == 240, "and a 240 px thumbnail")
    yard, wide = got
    want = math.degrees(2 * math.atan(1800 / 2 / F26))
    check(abs(yard["vfov"] - want) < 0.01 and abs(yard["aspect"] - 4 / 3) < 1e-3, f"a 26 mm lens on a 4:3 picture is {want:.1f} deg top to bottom ({yard['vfov']})")
    check(abs(wide["vfov"] - 2 * math.degrees(math.atan(0.5))) < 0.01 and wide["weak"] and wide["note"], "fpx on its own width gives the angle; weak and its note reach the viewer")
    check(yard["img"] == "refs/yard.jpg" and yard["thumb"] == "refs/yard_t.jpg" and yard["part"] == "a", "paths are relative to the site, and the part is the refs file")
    got, notes = refs.photos(private=True, **kw)
    check([p["id"] for p in got] == ["yard", "bath", "wide", "attic", "upstairs"], "asked for, private photos are listed")
    check([p["id"] for p in got if p.get("private")] == ["bath", "attic", "upstairs"], "and marked private, whether the photo or its whole file says so, in every file that lists it")
    check(got[0]["fit_px"] == 4 and any("in both" in n for n in notes), "a photo solved in two files keeps the tighter fit")
    check(any("PRIVATE" in n and "sign-in" in n for n in notes), "a build with private photos says to serve it only behind sign-in")
    got, _ = refs.photos(**kw)
    check(not (root / "site/refs/attic.jpg").exists(), "the next public build removes the private copies")

if failures:
    print(f"{len(failures)} failed")
    sys.exit(1)
print("ok: camera solve and reference photo list")
