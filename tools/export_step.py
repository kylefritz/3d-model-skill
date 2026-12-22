# /// script
# requires-python = ">=3.12"
# dependencies = ["build123d>=0.15,<1", "trimesh>=4.4", "numpy>=1.26", "pyyaml>=6"]
# ///
"""One guard section of the front porch as a STEP file, for a shop that will make it.

    uv run tools/export_step.py --run 1 --rail 36 --depth 8 --out out/guard-1.step

A STEP converted from a mesh is triangles: nothing to select, dimension or edit. So this doesn't
convert the model. It builds the caps, rails and balusters again as real solids from the numbers
the model and the drawings use (build.rail_runs, build.baluster_layout, build.RAIL), writes the
file in true size (STEP carries its unit; this one is millimeters), reads it back, and fails unless every part's volume and size match the mesh's.

Not part of the build or CI: the CAD kernel is a big download. Copy the pattern for another part
someone will make: rebuild it from its numbers, never from a scan or a mesh.
"""

import argparse
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "model"))
import build  # noqa: E402


def guard(length, pc):
    """(name, x0, x1, width, z0, z1) of each part, x along the run from the first post, z from the floor."""
    (cw, ct), (bw, bt), gap = build.RAIL["cap"], build.RAIL["bottom"], build.RAIL["bottom_gap"]
    top, b = pc["rail_height"], pc["baluster"]
    n, start, pitch = build.baluster_layout(length, pc)
    return [("cap", 0, length, cw, top - ct, top), ("bottom rail", 0, length, bw, gap, gap + bt),
            *((f"baluster {i + 1}", start + i * pitch, start + i * pitch + b, b, gap + bt, top - ct) for i in range(n))]


def main():
    import build123d as cad
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--run", type=int, default=1, help="guard run, as numbered on sheet P2")
    ap.add_argument("--rail", default="36")
    ap.add_argument("--depth", default="8")
    ap.add_argument("--out", default="out/guard.step")
    a = ap.parse_args()
    spec = build.resolve(build.load("house.yaml"))
    spec = build.porch_variant(spec, spec["porch"]["roof_pitch"], a.rail, a.depth)
    p, pc = build.plan(spec), spec["porch"]
    runs = build.rail_runs(spec, p)
    if not 1 <= a.run <= len(runs):
        ap.error(f"--run is 1 to {len(runs)}")
    start, end = runs[a.run - 1]
    parts = guard(abs(end[0] - start[0]) + abs(end[1] - start[1]), pc)

    solids = []
    for name, x0, x1, w, z0, z1 in parts:
        s = cad.Pos(x0, -w / 2, z0) * cad.Box(x1 - x0, w, z1 - z0, align=(cad.Align.MIN,) * 3)
        s.label = name
        solids.append(s)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cad.export_step(cad.Compound(label=f"guard run {a.run}", children=solids), str(out), unit=cad.Unit.IN)

    # the file against the model: same parts, same sizes. import_step gives millimeters
    mesh = build.Part()
    build.rail(mesh, start, end, 0.0, pc)
    size = lambda dims, vol: (*sorted(float(d) for d in dims), float(vol))
    want = np.array(sorted(size(np.ptp(m.vertices, axis=0), m.volume) for _, _, m in mesh.pieces))
    read = cad.import_step(str(out)).solids()
    got = np.array(sorted(size([d / 25.4 for d in s.bounding_box().size], s.volume / 25.4 ** 3) for s in read))
    if got.shape != want.shape or not np.allclose(got, want, atol=1e-3):
        sys.exit(f"FAIL {out} doesn't match the model: {len(got)} solids against {len(want)}\n{got}\n{want}")
    print(f"ok   {out}: {len(got)} solids, {got[:, 3].sum():.1f} in3, the same as the model")


if __name__ == "__main__":
    main()
