# /// script
# requires-python = ">=3.11"
# dependencies = ["trimesh>=4.4", "numpy>=1.26", "pyyaml>=6", "manifold3d>=4,<5", "scipy>=1.11"]
# ///
"""Can you walk through the example house with its furniture in? (make walkways, docs/walkways.md)

    uv run model/walk.py --svg out/walkways.svg

The house comes from model/geometry.py and the furniture from model/furniture.yaml, which the 3D model
doesn't draw yet. tools/walkways.py does the measuring and knows nothing about this house.
"""
import argparse
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "model"), str(ROOT / "tools")]
import build  # noqa: E402
import geometry  # noqa: E402
import walkways as ww  # noqa: E402

gc = geometry.gc
FIXED = {"casework", "plumbing", "appliance"}   # nobody moves these to get past
BOX = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]])


def furnished(z):
    """The furniture as pieces, each box of a sofa its own."""
    out = []
    for storey, rows in build.resolve(build.load("furniture.yaml")).items():
        if storey not in z:
            continue
        for f in rows:
            (x, y), (w, d, h), up = f["at"], f["size"], z[storey] + f.get("z", 0)
            for x0, x1, y0, y1, z0, z1 in f.get("parts") or [[0, w, 0, d, 0, h]]:
                ring = [(x + x0, y + y0), (x + x1, y + y0), (x + x1, y + y1), (x + x0, y + y1)]
                v = np.array([(*p, up + z0) for p in ring] + [(*p, up + z1) for p in ring], float)
                out.append(gc.Piece(f"{'fixed' if f['type'] in FIXED else 'furniture'}/{f['id']}", v, BOX, layer=f["id"]))
    return gc.unique_ids(out)


def levels(p):
    area = ((0, 0), (p["W"], 46 * 12))   # the main block and the wing
    ft = lambda x, y: (x * 12, y * 12)
    return [
        ww.Level("first floor", 0, [
            ww.Route("front of the living room to the dining room", ft(8, 2.5), ft(8, 18)),
            ww.Route("dining room to the kitchen", ft(8, 18), ft(10, 33)),
            ww.Route("kitchen to the back", ft(10, 33), ft(10, 41))], area),
        ww.Level("second floor", p["f1"], [
            ww.Route("front bedroom, front to back", ft(8, 4), ft(3, 14)),
            ww.Route("front bedroom to the back bedroom", ft(3, 14), ft(11, 22)),
            ww.Route("back bedroom to the study", ft(11, 22), ft(9.5, 38))], area)]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--svg", default=str(ROOT / "out/walkways.svg"))
    a = ap.parse_args(argv)
    try:
        house = geometry.House()
        scene = house.scene("proposed", {k: str(house.fields[k]["default"]) for k in house.choices})
        scene.pieces = [*scene.pieces, *furnished({"first": 0, "second": house.p["f1"]})]
        report = ww.check(scene, levels(house.p), ["furniture/*"], ignore=["door/*"], svg=a.svg)
    except gc.InputError as e:
        print(f"walkways: {e}", file=sys.stderr)
        return 2
    print(report.text())
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
