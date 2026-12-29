# /// script
# requires-python = ">=3.11"
# dependencies = ["pillow>=10", "numpy>=1.26", "scipy>=1.11", "pyyaml>=6"]
# ///
"""Check a floor plan you traced against the picture you traced it from, before any geometry exists.

    uv run tools/trace_plan.py plan.jpg trace.yaml --out out/trace.png

Read every wall and opening off the picture into a table first. This draws the table back over the
picture: a wall in green where there is ink under it, red where there isn't, and any thick line in the
picture that no wall in the table covers in orange. Fix the numbers and run it again; exit 1 while
anything is red or orange. A wall that is wrong here costs one edit. Wrong in the model, it moves
every door, room and drawing after it.

    scale: {a: [212, 1430], b: [212, 310], length: 38' 6"}   # two pixels, and the real distance between them
    origin: [212, 1430]                                      # the pixel that is (0, 0); x runs right, y runs up
    walls:
      - {id: party-south, from: [0, 0], to: [38' 6", 0], thick: 12", source: drawing}
      - {id: closet, from: [10', 4'], to: [13', 4'], thick: 4 1/2", source: estimate}
    openings:
      - {id: front-door, wall: party-south, at: 3', width: 2' 10", source: drawing}   # `at` runs from the wall's start

Numbers are inches; feet, inches and fractions work as everywhere in this repo. `from` and `to` run
down the middle of the wall. An estimate is drawn dashed. It finds walls drawn solid or as two lines,
in dark ink. It can't read a dimension, so a wall in the right place with a wrong scale passes: check the
scale against a second length (`check: {a:, b:, length:}`; more than 1% off fails).
"""
import argparse
import math
import re
import sys
from fractions import Fraction
from pathlib import Path

import numpy as np
import yaml
from PIL import Image, ImageDraw, ImageFont

HOLD = 0.75       # of a wall's length must have ink
MISSED = 18.0     # inches: a thick line this long that no wall covers is a wall left out
OK, BAD, LEFT = (20, 140, 60), (210, 30, 30), (240, 140, 0)


def inches(v):
    if isinstance(v, (int, float)):
        return float(v)
    m = re.fullmatch(r"""\s*(-)?(?:(\d+(?:\.\d+)?)\s*')?\s*(?:(\d+(?:\.\d+)?)?(?:\s*(?<![\d.])(\d+/\d+))?\s*"?)?\s*""", str(v))
    if not m or not any(m.groups()[1:]):
        raise ValueError(f"not a length: {v!r}")
    sign, ft, whole, frac = m.groups()
    return (-1 if sign else 1) * (float(ft or 0) * 12 + float(whole or 0) + float(Fraction(frac or 0)))


def scale_of(row):
    (ax, ay), (bx, by) = row["a"], row["b"]
    return math.hypot(bx - ax, by - ay) / inches(row["length"])   # pixels per inch


def ink(im):
    g = np.asarray(im.convert("L"), float)
    paper = np.percentile(g, 90)
    return g < paper * 0.6


def check(im, trace):
    """Everything wrong as sentences, and what to draw."""
    from scipy import ndimage
    bad, marks, dark = [], [], ink(im)
    ppi = scale_of(trace["scale"])
    if trace.get("check"):
        off = scale_of(trace["check"]) / ppi - 1
        if abs(off) > 0.01:
            bad.append(f"scale: the second length disagrees by {off:+.1%}")
    ox, oy = trace["origin"]
    px = lambda p: np.array([ox + inches(p[0]) * ppi, oy - inches(p[1]) * ppi])
    covered, walls = np.zeros(dark.shape, bool), {}
    for w in trace["walls"]:
        if w["id"] in walls:
            raise ValueError(f"two walls called {w['id']}")
        if not w.get("source"):
            bad.append(f"{w['id']}: no source")
        a, b, t = px(w["from"]), px(w["to"]), inches(w["thick"]) * ppi
        long = np.linalg.norm(b - a)
        if long < 1:
            raise ValueError(f"{w['id']} has no length")
        walls[w["id"]] = (a, (b - a) / long, long, t, w)
    gaps = {}
    for o in trace.get("openings") or []:
        if o["wall"] not in walls:
            raise ValueError(f"{o['id']} is in {o['wall']}, which is no wall here")
        s = inches(o["at"]) * ppi
        e = s + inches(o["width"]) * ppi
        if s < -1 or e > walls[o["wall"]][2] + 1:
            bad.append(f"{o['id']}: runs past the end of {o['wall']}")
        if not o.get("source"):
            bad.append(f"{o['id']}: no source")
        gaps.setdefault(o["wall"], []).append((s, e, o))
    H, W = dark.shape

    def along(a, u, t, s):
        """Whether each step along a wall has a dark core, or a line at both faces."""
        n = np.array([-u[1], u[0]])
        q = np.linspace(-0.5 * t - 1.5, 0.5 * t + 1.5, max(5, int(t * 2) + 7))
        at = a + s[:, None, None] * u + q[None, :, None] * n
        i = np.clip(np.rint(at).astype(int), 0, (W - 1, H - 1))
        d = dark[i[..., 1], i[..., 0]]
        inner = abs(q) <= 0.3 * t
        edge = max(1.5, 0.2 * t)
        return (d[:, inner].mean(1) > 0.6) | (d[:, abs(q + t / 2) <= edge].any(1) & d[:, abs(q - t / 2) <= edge].any(1))

    yy, xx = np.mgrid[0:H, 0:W]
    for name, (a, u, long, t, w) in walls.items():
        s = np.arange(0, long, 1.0)
        solid = np.ones(len(s), bool)
        for g0, g1, o in gaps.get(name, []):
            hole = (s >= g0 + 2) & (s <= g1 - 2)
            solid &= ~((s >= g0) & (s <= g1))
            core = np.rint(a + s[hole][:, None] * u).astype(int)
            core = dark[np.clip(core[:, 1], 0, H - 1), np.clip(core[:, 0], 0, W - 1)].mean() if hole.any() else 0
            wrong = core > 0.8   # a window is drawn as thin lines, sometimes one down the middle: a neighbour each side tells
            if wrong:
                n = np.array([-u[1], u[0]]) * 0.25 * t
                wrong = all(dark[tuple(np.clip(np.rint(a + s[hole][:, None] * u + k * n).astype(int), 0, (W - 1, H - 1)).T[::-1])].mean() > 0.8 for k in (-1, 1))
            if wrong:
                bad.append(f"{o['id']}: the picture has solid wall there")
            marks.append((a + u * g0, a + u * g1, 2, BAD if wrong else (30, 90, 200), o["id"], o.get("source") == "estimate"))
        there = along(a, u, t, s)
        # corners belong to the other wall too, so judge the length between openings
        share = there[solid].mean() if solid.any() else 1
        if share < HOLD:
            bad.append(f"{name}: ink under {share:.0%} of it")
        run = np.flatnonzero(np.diff(np.concatenate([[-1], np.where(solid, there + 1, 0), [-1]])))
        for i, j in zip(run, run[1:]):
            if solid[i]:
                marks.append((a + u * i, a + u * j, t, OK if there[i] else BAD, name if i == run[0] else "", w.get("source") == "estimate"))
        n = np.array([-u[1], u[0]])
        rel = np.stack([xx - a[0], yy - a[1]], -1)
        covered |= (rel @ u > -t) & (rel @ u < long + t) & (abs(rel @ n) < t / 2 + max(3, 0.35 * t))
    thin = min(v[3] for v in walls.values())
    core = ndimage.binary_opening(dark, np.ones((max(3, int(thin * 0.6)),) * 2)) & ~covered
    lab, n = ndimage.label(core, np.ones((3, 3)))
    for k, sl in enumerate(ndimage.find_objects(lab), 1):
        h, w = (x.stop - x.start for x in sl)
        if max(h, w) >= MISSED * ppi and max(h, w) > 2.5 * min(h, w):
            x, y = sl[1].start, sl[0].start
            bad.append(f"something like a wall at pixels ({x}, {y}) to ({x + w}, {y + h}) is in no row")
            marks.append((np.array([x, y + h / 2]) if w > h else np.array([x + w / 2, y]), np.array([x + w, y + h / 2]) if w > h else np.array([x + w / 2, y + h]), min(h, w), LEFT, "?", False))
    return bad, marks


def draw(im, marks):
    im = Image.blend(im.convert("RGB"), Image.new("RGB", im.size, "white"), 0.45).convert("RGBA")
    top = Image.new("RGBA", im.size)
    d, font = ImageDraw.Draw(top), ImageFont.load_default(max(11, im.size[0] // 110))
    for a, b, t, c, name, dashed in marks:
        long = np.linalg.norm(b - a)
        u = (b - a) / max(long, 1e-9)
        step = max(8, t * 1.5) if dashed else long
        for s in np.arange(0, max(long, 1e-9), step * (1.6 if dashed else 1)):
            d.line([*(a + u * s), *(a + u * min(long, s + step))], fill=(*c, 150), width=max(2, round(t)))
        if name:
            d.text(tuple((a + b) / 2 + 4), name, fill=(*c, 255), font=font)
    return Image.alpha_composite(im, top).convert("RGB")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("picture", type=Path)
    ap.add_argument("trace", type=Path)
    ap.add_argument("--out", type=Path, default=Path("out/trace.png"))
    a = ap.parse_args()
    trace, im = yaml.safe_load(a.trace.read_text()), Image.open(a.picture)
    try:
        bad, marks = check(im, trace)
    except (KeyError, ValueError) as e:
        print(f"{a.trace}: {e!r}", file=sys.stderr)
        return 2
    a.out.parent.mkdir(parents=True, exist_ok=True)
    draw(im, marks).save(a.out)
    guess = sum(r.get("source") == "estimate" for r in [*trace["walls"], *(trace.get("openings") or [])])
    print("\n".join(f"FAIL {b}" for b in bad))
    print(f"{'FAIL' if bad else 'ok'}: {len(trace['walls'])} walls, {len(trace.get('openings') or [])} openings, {guess} estimates; read {a.out}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
