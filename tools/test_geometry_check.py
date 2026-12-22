# /// script
# requires-python = ">=3.11"
# dependencies = ["trimesh>=4.4", "numpy>=1.26", "pyyaml>=6", "manifold3d>=4,<5"]
# ///
"""tools/geometry_check.py has to fail on broken parts, and say why, and pass on sound ones.

    uv run tools/test_geometry_check.py

A check that never fails proves nothing, so most of these are deliberately broken: small fixtures
first, then the example house with one thing wrong in it.
"""

import json
import math
import struct
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "model")]
import geometry_check as gc  # noqa: E402

CORNERS = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], float)
FACES = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1],
                  [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])


def box(pid, lo, hi, **kw):
    lo, hi = np.array(lo, float), np.array(hi, float)
    return gc.Piece(pid, lo + CORNERS * (hi - lo), FACES, **kw)


def solid(pid, man, **kw):
    """A piece from the kernel, for shapes a box can't make."""
    p = man.to_mesh64()
    return gc.Piece(pid, np.asarray(p.vert_properties)[:, :3], np.asarray(p.tri_verts, np.int64), **kw)


def cut(lo, hi):
    import manifold3d as m
    return m.Manifold.cube([b - a for a, b in zip(lo, hi)]).translate(lo)


def ell(pid, **kw):
    """An L in plan: 10 x 10 with a 6 x 6 bite out of the far corner, 10 tall. One solid, not convex."""
    import manifold3d as m
    return solid(pid, m.CrossSection([np.array([[0, 0], [10, 0], [10, 4], [4, 4], [4, 10], [0, 10]], float)]).extrude(10), **kw)


def joined(pid, *pieces, **kw):
    """Several loose bodies in one piece, as a Blender object often has."""
    at = np.cumsum([0, *(len(p.verts) for p in pieces)])
    return gc.Piece(pid, np.concatenate([p.verts for p in pieces]), np.concatenate([p.faces + n for p, n in zip(pieces, at)]), **kw)


GROUND = box("ground", (-100, -100, -4), (100, 100, 0), ground=True, material="ground")


def run(*pieces, ledger=None, strict=False, tol=None, ground=True, **kw):
    pieces = [*([GROUND] if ground else []), *pieces]
    if not ground:
        kw.setdefault("size_ft", (0, 1e6))   # a few loose blocks aren't the size of a house
    return gc.check(gc.Scene(pieces, **kw), gc.Ledger(ledger or []), tol, strict)


class Base(unittest.TestCase):
    def fails(self, report, check, *words):
        """There is a failure of this kind that says all these words, and nothing else failed."""
        self.assertFalse(report.ok)
        hits = [f for f in report.by("fail") if f.check == check and all(w in f.message for w in words)]
        self.assertTrue(hits, f"no {check} failure with {words} in:\n{report.text()}")
        self.assertEqual({f.check for f in report.by("fail")}, {check}, report.text())
        return hits[0]

    def passes(self, report):
        self.assertTrue(report.ok, report.text())


class Input(Base):
    def test_open_mesh(self):
        b = box("lid", (0, 0, 0), (5, 5, 5))
        b.faces = b.faces[:-1]
        self.fails(run(b), "input", "lid", "open mesh, 3 loose edges")

    def test_inside_out(self):
        b = box("lid", (0, 0, 0), (5, 5, 5))
        b.faces = b.faces[:, ::-1]
        self.fails(run(b), "input", "lid", "inside out")

    def test_one_face_flipped(self):
        b = box("lid", (0, 0, 0), (5, 5, 5))
        b.faces = b.faces.copy()
        b.faces[0] = b.faces[0][::-1]
        self.fails(run(b), "input", "lid", "wrong way round")

    def test_loose_bodies_are_checked_one_by_one(self):
        post, high = box("a", (0, 0, 0), (4, 4, 40)), box("b", (20, 0, 50), (24, 4, 90))
        self.fails(run(joined("fence", post, high)), "support", "fence (body 2) floats: 1", "from fence (body 1)")
        self.fails(run(joined("fence", post, box("b", (2, 0, 0), (6, 4, 40)))), "overlap", "fence (body 1) runs into fence (body 2)")
        self.passes(run(joined("fence", post, box("b", (20, 0, 0), (24, 4, 40)))))
        # one entry, by the piece's own name, covers a joint between its bodies
        led = [dict(a="fence", b="fence", kind="intended", reason="halved together", max_volume=320, same_group=True)]
        r = run(joined("fence", post, box("b", (2, 0, 0), (6, 4, 40))), ledger=led)
        self.passes(r)
        self.assertEqual(run(joined("fence", post, high), min_pieces=3).by("fail")[0].check, "input")   # bodies don't make up for a missing piece

    def test_a_flap_with_no_thickness(self):
        flap = gc.Piece("flap", np.array([[0, 0, 20], [9, 0, 20], [9, 9, 20], [0, 9, 20]], float), np.array([[0, 1, 2], [0, 2, 3], [0, 2, 1], [0, 3, 2]]))
        self.fails(run(joined("post", box("a", (0, 0, 0), (9, 9, 9)), flap)), "input", "post: part of it is flat")

    def test_the_wrong_units(self):
        room = [box("floor", (0, 0, -0.2), (5, 5, 0), ground=True), box("wall", (0, 0, 0), (5, 0.2, 2.5))]   # a room in meters
        self.fails(gc.check(gc.Scene(room, "in")), "input", "0.417 x 0.417 x 0.225 ft", "really in 'in'")
        r = gc.check(gc.Scene(room, "m"))
        self.passes(r)
        self.assertIn("size 16.4 x 16.4 x 8.86 ft", r.text())
        yard = [box("floor", (0, 0, -4), (400, 500, 0), ground=True), box("wall", (0, 0, 0), (400, 8, 96))]   # inches, called meters
        self.fails(gc.check(gc.Scene(yard, "m")), "input", "really in 'm'")
        self.passes(gc.check(gc.Scene(yard, "m", size_ft=(6, 5000))))

    def test_a_number_that_isnt_one(self):
        # NaN compares false with everything, so it would switch the check off
        a, b = box("a", (0, 0, 0), (9, 9, 9)), box("b", (1, 1, 1), (8, 8, 20))
        away = lambda **k: [gc.Motion("d", ["a"], (1, 0, 0), **{"travel": 9, **k})]
        for kw in (dict(tol=gc.Tol(volume=math.nan)), dict(motions=away(travel=math.nan)), dict(motions=away(step=0)), dict(ground_z=math.nan),
                   dict(clearances=[gc.Clearance("a", "b", math.nan, "x")]), dict(min_pieces=math.nan)):
            with self.assertRaises(gc.InputError, msg=str(kw)):
                run(a, b, **kw)

    def test_an_inverted_body_beside_a_good_one(self):
        # the volumes add up to more than zero, so only looking at bodies one by one finds it
        a, b = box("a", (0, 0, 0), (5, 5, 5)), box("b", (8, 0, 0), (9, 1, 1))
        both = gc.Piece("pair", np.concatenate([a.verts, b.verts]), np.concatenate([a.faces, b.faces[:, ::-1] + 8]))
        self.fails(run(both), "input", "pair", "inside out")

    def test_nothing_at_all(self):
        r = run(ground=False)
        self.assertFalse(r.ok)
        self.assertIn("no pieces at all", r.text())
        self.assertFalse(gc.check([]).ok)

    def test_only_sheets(self):
        s = box("terrain", (0, 0, 0), (5, 5, 5), sheet=True)
        s.faces = s.faces[:2]
        r = run(s, ground=False)
        self.assertIn("no solid to check", r.text())
        self.assertFalse(r.ok)

    def test_empty_piece_and_bad_numbers(self):
        self.fails(run(gc.Piece("void", np.zeros((0, 3)), np.zeros((0, 3), int))), "input", "void", "empty")
        b = box("nan", (0, 0, 0), (1, 1, 1))
        b.verts[0, 0] = math.nan
        self.fails(run(b), "input", "nan", "isn't a number")

    def test_fewer_than_expected(self):
        self.fails(run(box("a", (0, 0, 0), (1, 1, 1)), min_pieces=10), "input", "2 solids, expected at least 10")

    def test_two_pieces_one_name(self):
        r = run(box("a", (0, 0, 0), (1, 1, 1)), box("a", (5, 0, 0), (6, 1, 1)))
        self.fails(r, "input", "two pieces have this id")
        ids = [p.id for p in gc.unique_ids([box("a", (0, 0, 0), (1, 1, 1)), box("a", (5, 0, 0), (6, 1, 1)), box("b", (9, 0, 0), (10, 1, 1))])]
        self.assertEqual(ids, ["a#1", "a#2", "b"])

    def test_a_solid_marked_as_a_sheet(self):
        self.fails(run(box("wall", (0, 0, 0), (5, 5, 5), sheet=True)), "input", "wall", "closed solid")

    def test_a_sheet_is_listed(self):
        s = box("decal", (0, 0, 2), (5, 5, 5), sheet=True)
        s.faces = s.faces[:2]
        r = run(s)
        self.passes(r)
        self.assertEqual(r.skipped, ["decal"])
        self.assertIn("decal", r.text())

    def test_repeated_vertices_are_sewn(self):
        b = box("flat-shaded", (0, 0, 0), (5, 5, 5))
        self.passes(run(gc.Piece("flat-shaded", b.verts[b.faces].reshape(-1, 3), np.arange(36).reshape(-1, 3))))

    def test_units(self):
        with self.assertRaises(gc.InputError):
            run(box("a", (0, 0, 0), (1, 1, 1)), units="mm")
        m = 0.0254   # the same inch of overlap, given in meters, is reported as the same inch
        a, b = box("a", (0, 0, 0), (10, 10, 10), material="oak"), box("b", (9, 0, 0), (20, 10, 10), material="oak")
        for p in (a, b):
            p.verts = p.verts * m
        g = box("ground", (-9, -9, -1), (9, 9, 0), ground=True)
        f = self.fails(run(g, a, b, ground=False, units="m"), "overlap", "a runs into b")
        self.assertAlmostEqual(f.volume, 100, 2)
        self.assertAlmostEqual(f.thickness, 1, 3)
        self.assertAlmostEqual(f.at[0], 9.5 * m, 3)


class Overlap(Base):
    def test_pushed_in(self):
        f = self.fails(run(box("wall", (0, 0, 0), (4, 100, 96)), box("shelf", (3, 10, 40), (15, 40, 41))), "overlap", "wall runs into shelf", "30 in3")
        self.assertAlmostEqual(f.thickness, 1)

    def test_fully_inside(self):
        self.fails(run(box("wall", (0, 0, 0), (12, 100, 96)), box("pipe", (4, 10, 40), (6, 12, 60))), "overlap", "wall runs into pipe", "80 in3")

    def test_a_peg_behind_a_skim(self):
        # the panel is 0.01" into the wall all over, and its peg is 4 1/2" in. An average would call that a skim
        wall = box("wall", (0, 0, 0), (120, 6, 96))
        for peg in (1, 3, 4.5):
            panel = solid("panel", cut((0, 5.99, 0), (120, 7, 96)) + cut((50, 6 - peg, 50), (50 + peg, 6.5, 50 + peg)))
            f = self.fails(run(wall, panel), "overlap", "wall runs into panel")
            self.assertAlmostEqual(f.thickness, peg, delta=0.03 * peg)
            self.assertLess(abs(f.at[1] - (6 - peg / 2)), 0.5)   # and it says where the peg is
        self.passes(run(wall, solid("panel", cut((0, 5.99, 0), (120, 7, 96)) + cut((50, 5.98, 50), (53, 6.5, 53)))))

    def test_the_ball_that_measures_it(self):
        import manifold3d as m
        for want, body in ((4, m.CrossSection([np.array([[0, 0], [30, 0], [30, 4], [4, 4], [4, 40], [0, 40]], float)]).extrude(50)),
                           (1 / 64, cut((0, 0, 0), (20, 20, 9)) - cut((-1, -1, -1), (20 - 1 / 64, 20 - 1 / 64, 10))),
                           (2, cut((0, 0, 0), (40, 40, 2)) + cut((9, 9, 1), (10, 10, 30)))):
            _, deep, at = gc._measure(body.rotate([20, 30, 40]).translate([500, 0, 0]))
            self.assertGreater(deep, want * 0.99)
            self.assertLess(deep, want * 1.2)   # the ball is a little bigger in the corner of an L

    def test_a_fin_that_thins_to_nothing(self):
        """The ball started at a knife edge used to be left outside the solid: 0.2 read as hundreds."""
        import manifold3d as m
        for taper in ([(110, 0.02)], []):
            foot = [(-0.2, 0), (110, 0), *taper, (0, 0.1), (0, 3), (-0.2, 3)]
            for turn in (0, 30, 45):
                body = m.CrossSection([foot]).extrude(3).rotate([0, 0, turn])
                _, deep, _ = gc._measure(body)
                self.assertAlmostEqual(deep, 0.2, delta=0.02, msg=f"{taper} turned {turn}")

    def test_an_uneven_skim_passes(self):
        import manifold3d as m
        slab = m.CrossSection([[(-10, -5), (40, -5), (40, 0), (-10, 0)]]).extrude(60)
        part = m.CrossSection([[(0, 0), (15, -0.0001), (30, -0.004), (30, 5), (0, 5)]]).extrude(60)
        for turn in (0, 10, 30, 45):
            self.passes(run(solid("slab", slab.rotate([0, 0, turn]), ground=True),
                            solid("part", part.rotate([0, 0, turn]), ground=True)))

    def test_thin_parts(self):
        # 1/16" is a skim between two walls, and the whole of a pane
        wall = box("wall", (0, 0, 0), (120, 6, 96), material="w")
        self.fails(run(wall, box("plate", (-10, -10, 40), (130, 20, 40.0625))), "overlap", "wall runs into plate")
        self.fails(run(wall, box("film", (10, 1, 40), (100, 5, 40.005))), "overlap", "wall runs into film")
        r = run(box("s1", (0, 0, 0), (40, 0.06, 40), material="p"), box("s2", (0, 0, 0), (40, 0.06, 40), material="p"))
        self.fails(r, "overlap", "s1 runs into s2")
        self.fails(run(wall, box("pin", (50, 2, 50), (50.1, 2.1, 50.1))), "overlap", "wall runs into pin")   # a thousandth of a cubic inch
        self.passes(run(wall, box("mat", (0, 6, 0), (40, 40, 0.005))))

    def test_touching_is_fine(self):
        self.passes(run(box("wall", (0, 0, 0), (4, 100, 96)), box("shelf", (4, 10, 40), (15, 40, 41)), box("cap", (0, 0, 96), (4, 100, 98))))

    def test_a_skim_is_under_tolerance_and_counted(self):
        r = run(box("a", (0, 0, 0), (4, 50, 50)), box("b", (3.97, 0, 0), (8, 50, 50)))
        self.passes(r)
        self.assertEqual(r.small, 1)

    def test_thin_shell_round_a_corner(self):
        # 1/64" deep along two sides of a corner: the overlap is an L 10" across, but it is still a skim
        import manifold3d as m
        a = box("post", (0, 0, 0), (10, 10, 10))
        hollow = (m.Manifold.cube([20, 20, 10]) - m.Manifold.cube([10 - 1 / 64, 10 - 1 / 64, 10])).to_mesh64()
        self.passes(run(a, gc.Piece("wrap", np.asarray(hollow.vert_properties), np.asarray(hollow.tri_verts, np.int64))))

    def test_faces_in_one_plane(self):
        wall, panel = box("wall", (0, 0, 0), (4, 100, 96), material="plaster"), box("panel", (3, 0, 0), (4, 50, 96), material="brick")
        led = [dict(a="wall", b="panel", kind="intended", reason="only the flicker is under test", max_volume=5000)]
        f = self.fails(run(wall, panel, ledger=led), "coplanar", "wall and panel", "flicker")
        # the +x face, the end at y=0 and the top; the bottoms lie on the ground, where nobody sees them
        self.assertAlmostEqual(f.area, 50 * 96 + 96 + 50)
        panel.material = "plaster"
        r = run(wall, panel, ledger=led)
        self.passes(r)   # the same color over itself doesn't show, but it is still reported, apart
        self.assertEqual([x.check for x in r.by("note")], ["coplanar"])

    def test_a_sheet_on_a_face(self):
        s = gc.Piece("rug", np.array([[0, 0, 0], [5, 0, 0], [5, 5, 0], [0, 5, 0]], float), np.array([[0, 1, 2], [0, 2, 3]]), sheet=True, material="wool")
        self.fails(run(s), "coplanar", "rug", "ground", "25 in2")


class Support(Base):
    def test_lifted_an_inch(self):
        f = self.fails(run(box("table", (0, 0, 1), (30, 30, 30))), "support", "table floats: 1 in from ground")
        self.assertAlmostEqual(f.gap, 1)

    def test_an_island_of_two(self):
        self.fails(run(box("shelf", (0, 0, 40), (30, 12, 41)), box("vase", (5, 5, 41), (8, 8, 50))), "support", "1 pieces joined to it floats: 40 in")

    def test_held_up_through_others(self):
        self.passes(run(box("leg", (0, 0, 0), (2, 2, 28)), box("top", (0, 0, 28), (30, 30, 29)), box("vase", (20, 20, 29), (23, 23, 40))))

    def test_ground_height(self):
        self.passes(run(box("a", (0, 0, 5), (1, 1, 9)), ground=False, ground_z=5))
        self.fails(run(box("a", (0, 0, 5), (1, 1, 9)), box("b", (9, 9, 6), (10, 10, 9)), ground=False, ground_z=5), "support", "b floats")
        slope = lambda xyz: xyz[:, 0] * 0.1   # terrain
        self.passes(run(box("a", (50, 0, 4), (60, 1, 9)), ground=False, ground_z=slope))

    def test_below_grade_isnt_held_up(self):
        cellar = [box("slab", (0, 0, -100), (200, 200, -96)), box("wall", (0, 0, -96), (200, 8, 100))]
        lamp = box("lamp", (80, 80, -50), (90, 90, -40))
        self.passes(run(*cellar, ground=False, ground_z=0))
        self.fails(run(*cellar, lamp, ground=False, ground_z=0), "support", "lamp floats: 46 in from slab")
        self.fails(run(*cellar, lamp, ground=False, ground_z=lambda xyz: xyz[:, 0] * 0), "support", "lamp floats")

    def test_no_ground_named(self):
        self.fails(run(box("a", (0, 0, 0), (1, 1, 1)), ground=False), "support", "nothing is marked as ground")

    def test_hung_things(self):
        ceiling = [box("wall", (0, 0, 0), (4, 50, 96)), box("ceiling", (0, 0, 96), (50, 50, 100))]
        lamp = box("lamp", (20, 20, 80), (24, 24, 94), attached_to={"to": "ceiling", "max_gap": 2.5})
        r = run(*ceiling, lamp)
        self.passes(r)
        self.assertEqual(r.hung, ["lamp 2 in from ceiling"])   # said on every run, like any other exception
        self.assertIn("hung across air: lamp", r.text())
        two = joined("lamp", box("shade", (20, 20, 80), (24, 24, 94)), box("bulb", (21, 21, 77), (23, 23, 80)), attached_to=lamp.attached_to)
        self.passes(run(*ceiling, two))   # the shade hangs and the bulb is on the shade
        for loose in ("*", "*/*", {"to": "layer:*", "max_gap": 1e9}, {"to": "ceiling", "max_gap": math.nan}):
            lamp.attached_to = loose
            with self.assertRaises(gc.InputError):
                run(*ceiling, lamp)
        lamp.attached_to = {"to": "ceiling", "max_gap": 1}
        r = run(*ceiling, lamp)
        self.fails(r, "support", "lamp is 2 in from ceiling; its attached_to allows 1")
        lamp.attached_to = "roof"
        self.fails(run(*ceiling, lamp), "support", "attached to roof, which isn't in the model")

    def test_clearance_only_when_asked(self):
        a, b = box("counter", (0, 0, 0), (25, 60, 36)), box("island", (60, 0, 0), (84, 60, 36))
        self.passes(run(a, b))
        self.passes(run(a, b, clearances=[gc.Clearance("counter", "island", 35, "aisle")]))
        self.fails(run(a, b, clearances=[gc.Clearance("counter", "island", 42, "aisle")]), "clearance", "35 in from island, wants 42 (aisle)")


class Sweep(Base):
    jamb = staticmethod(lambda: box("jamb", (40, 0, 0), (44, 6, 80)))
    panel = staticmethod(lambda **k: box("panel", (0, 1, 0), (40, 3, 80), **k))

    def test_slider(self):
        away = gc.Motion("open", ["panel"], (-1, 0, 0), travel=36)
        self.passes(run(self.jamb(), self.panel(), motions=[away]))

    def test_slider_reversed(self):
        back = gc.Motion("open", ["panel"], (1, 0, 0), travel=36)
        f = self.fails(run(self.jamb(), self.panel(), motions=[back]), "motion", "open: panel hits jamb")
        self.assertLess(f.position, 0.06)     # it stands against the jamb at rest, so the first step hits it

    def test_hits_only_at_the_end_or_only_on_the_way(self):
        m = [gc.Motion("open", ["panel"], (-1, 0, 0), travel=36)]
        self.fails(run(self.panel(), box("stop", (-40, 0, 0), (-35, 6, 9)), motions=m), "motion", "from 36 in of travel")
        # a drawer passing a thin rail: clear of it at both ends
        front = box("front", (0, 0, 0), (1, 10, 10))
        self.fails(run(front, box("rail", (10, 0, 0), (10.2, 10, 10)), motions=[gc.Motion("pull", ["front"], (1, 0, 0), travel=20)]), "motion", "front hits rail")

    def test_thin_post_between_two_poses(self):
        # a 36" leaf, 1 3/4" thick, and a 3/4" post near its latch edge
        leaf = box("leaf", (0, 0, 0), (36, 1.75, 80))
        a = math.radians(47.5)
        x, y = 35 * math.cos(a) - 0.9 * math.sin(a), 35 * math.sin(a) + 0.9 * math.cos(a)
        post = box("post", (x - 0.375, y - 0.375, 0), (x + 0.375, y + 0.375, 80))
        swing = gc.Motion("swing", ["leaf"], (0, 0, 1), point=(0, 0, 0), angle=90)
        solids, _ = gc.validate(gc.Scene([leaf, post]))
        for deg in range(0, 91, 5):   # what a check at every 5 degrees sees: nothing
            hit = solids[0].man.transform(gc._pose(swing, 1, deg / 90)) ^ solids[1].man
            self.assertLess(hit.volume(), 0.01, f"the fixture is wrong: a pose at {deg} touches the post")
        self.fails(run(leaf, post, motions=[swing]), "motion", "swing: leaf hits post")

    def test_through_a_thin_pane(self):
        leaf, pane = box("door", (0, 0, 0), (36, 1.5, 80)), box("pane", (50, -20, 0), (50.0625, 20, 80))
        self.fails(run(leaf, pane, motions=[gc.Motion("open", ["door"], (1, 0, 0), travel=40)]), "motion", "door hits pane")

    def test_the_hull_is_what_catches_it(self):
        # a 1/4" glass leaf and a 1/4" rod: even the 1" steps go past it
        leaf, rod = box("leaf", (0, 0, 0), (36, 0.25, 80)), box("rod", (24.6, 24.6, 0), (24.85, 24.85, 80))
        swing = gc.Motion("swing", ["leaf"], (0, 0, 1), point=(0, 0, 0), angle=90)
        self.fails(run(leaf, rod, motions=[swing]), "motion", "between two poses")

    def test_an_l_shape_isnt_filled_in(self):
        inside = box("post", (6, 6, 0), (8, 8, 10))
        up = gc.Motion("lift", ["ell"], (0, 0, 1), travel=20)
        self.passes(run(ell("ell"), inside, motions=[up]))
        self.fails(run(ell("ell"), box("lid", (1, 1, 15), (3, 3, 16), ground=True), motions=[up]), "motion", "ell hits lid")

    def test_contact_at_rest_needs_a_name(self):
        led = [dict(a="panel", b="track", kind="intended", reason="runs in the track", max_volume=200)]
        track = box("track", (-40, 0, 0), (41, 4, 1))
        m = gc.Motion("open", ["panel"], (-1, 0, 0), travel=36)
        self.fails(run(self.panel(), track, ledger=led, motions=[m]), "motion", "panel hits track at rest")
        m.expect = [gc.Expect("panel", "track", "runs in the track", max_volume=200)]
        self.passes(run(self.panel(), track, ledger=led, motions=[m]))
        m.expect = [gc.Expect("panel", "track", "runs in the track", max_volume=10)]
        self.fails(run(self.panel(), track, ledger=led, motions=[m]), "motion", "10 was expected")

    def test_an_expected_contact_needs_a_limit(self):
        # "the latch sits in the strike" must not excuse the door going through the whole frame
        latch, frame = box("door/latch", (0, 0, 0), (36, 1.5, 80)), box("frame", (38, -5, 0), (60, 5, 80))
        shut = lambda **k: [gc.Motion("d", ["door/*"], (1, 0, 0), travel=40, expect=[gc.Expect("door/latch", "frame*", "sits in the strike", **k)])]
        self.fails(run(latch, frame, motions=shut()), "motion", "needs max_volume")
        self.fails(run(latch, frame, motions=shut(max_volume=5)), "motion", "door/latch hits frame", "5 was expected")

    def test_an_expected_contact_that_never_happens(self):
        m = gc.Motion("open", ["panel"], (-1, 0, 0), travel=36, expect=[gc.Expect("panel", "jamb", "weatherstrip", max_volume=1)])
        r = run(self.jamb(), self.panel(), motions=[m], strict=True)
        self.assertFalse(r.ok)
        self.assertIn("never happens", r.text())

    def test_a_motion_that_checks_nothing(self):
        for m, words in ((gc.Motion("open", ["pannel"], (-1, 0, 0), travel=36), "matches 0 of"),
                         (gc.Motion("open", ["panel", "handle"], (-1, 0, 0), travel=36), "moves handle, which isn't in the model"),
                         (gc.Motion("open", ["panel"], (-1, 0, 0), travel=0), "doesn't move"),
                         (gc.Motion("open", ["panel"], (0, 0, 1)), "needs an axis")):
            self.fails(run(self.jamb(), self.panel(), motions=[m]), "motion", words)


class LedgerRules(Base):
    wall, shelf = staticmethod(lambda: box("wall", (0, 0, 0), (4, 100, 96))), staticmethod(lambda d=1: box("shelf", (4 - d, 10, 40), (15, 40, 41)))
    entry = staticmethod(lambda **k: {"a": "shelf", "b": "wall*", "kind": "intended", "reason": "let into the wall", "max_volume": 30, **k})

    def test_excused(self):
        r = run(self.wall(), self.shelf(), ledger=[self.entry()], strict=True)
        self.passes(r)
        self.assertEqual(len(r.by("intended")), 1)

    def test_grown(self):
        self.fails(run(self.wall(), self.shelf(2), ledger=[self.entry()]), "overlap", "60 in3", "allows 30, so it has grown")

    def test_grown_deeper_but_not_bigger(self):
        lap = lambda d, w: box("lap", (4 - d, 10, 40), (15, 10 + w, 41))
        e = self.entry(a="lap", max_volume=3, max_depth=0.15)
        self.passes(run(self.wall(), lap(0.1, 30), ledger=[e]))
        self.fails(run(self.wall(), lap(0.3, 10), ledger=[e]), "overlap", "allows 0.15 in deep, so it has grown")

    def test_known_is_printed_every_time(self):
        r = run(self.wall(), self.shelf(), ledger=[self.entry(kind="known", reason="bracket not modelled")])
        self.passes(r)
        self.assertIn("KNOWN overlap: wall runs into shelf", r.text())
        self.assertIn("bracket not modelled", r.text())

    def test_stale(self):
        loose = run(self.wall(), self.shelf(0), ledger=[self.entry()])
        self.passes(loose)
        self.assertIn("STALE ledger: shelf x wall*", loose.text())
        strict = run(self.wall(), self.shelf(0), ledger=[self.entry()], strict=True)
        self.assertFalse(strict.ok)
        self.assertIn("FAIL ledger: shelf x wall*: max_volume 30 matches nothing any more", strict.text())

    def test_a_known_gap(self):
        up = box("table", (0, 0, 1), (30, 30, 30))
        e = {"a": "table", "b": "ground", "kind": "known", "reason": "feet not modelled", "max_gap": 1}
        self.passes(run(up, ledger=[e]))
        self.fails(run(box("table", (0, 0, 2), (30, 30, 30)), ledger=[e]), "support", "floats: 2 in", "has grown")

    def test_same_group(self):
        a, b = self.wall(), self.shelf()
        a.group, b.group = "one", "two"
        self.fails(run(a, b, ledger=[self.entry(same_group=True)]), "overlap", "runs into")
        b.group = "one"
        self.passes(run(a, b, ledger=[self.entry(same_group=True)]))

    def test_bad_entries_are_refused(self):
        for bad, words in ((self.entry(reason=" "), "needs reason"), (self.entry(kind="ok"), "intended or known"), (self.entry(a="*", b="*"), "excuses everything"),
                           (self.entry(a="material:*", b="**"), "excuses everything"),
                           (self.entry(a="*/*", b="*/*"), "excuses everything"), (self.entry(a="*#*", b="*"), "excuses everything"),
                           (self.entry(a="group:*/*", b="*"), "excuses everything"), (self.entry(max_volume=None, max_area=1, max_depth=1), "goes with max_volume"),
                           (self.entry(max_volume=None), "needs a limit"),
                           (self.entry(max_volume="lots"), "must be a number"), (self.entry(max_vol=3), "unknown key")):
            with self.assertRaises(gc.InputError) as e:
                gc.Ledger([bad])
            self.assertIn(words, str(e.exception))


class Files(Base):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)

    def test_round_trip_and_cli(self):
        jamb, panel = Sweep.jamb(), Sweep.panel(material="oak", attached_to={"to": "jamb", "max_gap": 1})
        f = self.dir / "p.npz"
        gc.save_pieces(f, [GROUND, jamb, panel], "in", name="door", min_pieces=3,
                       motions=[gc.Motion("open", ["panel"], (1, 0, 0), travel=36, expect=[gc.Expect("panel", "nothing", "x", max_volume=1)])],
                       clearances=[gc.Clearance("jamb", "panel", 0, "none")])
        s = gc.load_pieces(f)
        self.assertEqual([p.id for p in s.pieces], ["ground", "jamb", "panel"])
        self.assertTrue(s.pieces[0].ground)
        self.assertEqual((s.units, s.name, s.min_pieces, s.pieces[2].material, s.pieces[2].attached_to), ("in", "door", 3, "oak", {"to": "jamb", "max_gap": 1}))
        np.testing.assert_array_equal(s.pieces[2].verts, panel.verts)
        self.assertEqual(gc.main([str(f), "--json", str(self.dir / "r.json")]), 1)
        r = json.loads((self.dir / "r.json").read_text())
        self.assertFalse(r["ok"])
        self.assertEqual((r["counts"]["fail"], r["findings"][0]["check"]), (1, "motion"))
        good = self.dir / "good.npz"
        gc.save_pieces(good, [GROUND, jamb, panel])
        led = self.dir / "l.yaml"
        led.write_text("- {a: jamb, b: panel, kind: intended, reason: r, max_volume: 1}\n")
        self.assertEqual(gc.main([str(good), "--ledger", str(led)]), 0)
        self.assertEqual(gc.main([str(good), "--ledger", str(led), "--strict"]), 1)

    def test_unreadable_is_not_clean(self):
        f = self.dir / "x.npz"
        f.write_bytes(b"nope")
        self.assertEqual(gc.main([str(f)]), 2)
        self.assertEqual(gc.main([str(self.dir / "missing.npz")]), 2)
        good = self.glb("good.glb").read_bytes()
        for i, data in enumerate((b"glTF" + b"\0" * 3, good[:30], good[:300], good[:-20])):
            f = self.dir / f"cut{i}.glb"
            f.write_bytes(data)
            self.assertEqual(gc.main([str(f)]), 2, f"{len(data)} bytes")
        f = self.dir / "p.npz"
        gc.save_pieces(f, [GROUND, Sweep.panel()])
        self.assertEqual(gc.main([str(f)]), 0)
        self.assertEqual(gc.main([str(f), "--min-volume", "nan"]), 2)
        for row in ("travel: .nan", "travel: 9, step: 0", "travel: 9, speed: 3"):
            m = self.dir / "m.yaml"
            m.write_text("- {name: d, moves: [panel], axis: [1, 0, 0], " + row + "}\n")
            self.assertEqual(gc.main([str(f), "--motions", str(m)]), 2, row)
        led = self.dir / "typo.yaml"
        led.write_text("entry:\n- {a: x}\n")
        self.assertEqual(gc.main([str(f), "--ledger", str(led)]), 2)

    def test_files_this_reader_would_misplace(self):
        """Valid GLBs whose parts a plain reader puts somewhere else, without an error."""
        doc = lambda **k: self.glb("odd.glb", **k)
        for words, kw in (("EXT_mesh_gpu_instancing", dict(extensionsUsed=["EXT_mesh_gpu_instancing"])),
                          ("KHR_mesh_quantization", dict(extensionsRequired=["KHR_mesh_quantization"])),
                          ("VENDOR_moves_things", dict(extensionsRequired=["VENDOR_moves_things"])),
                          ("sparse", dict(patch=lambda d: [a.update(sparse={"count": 1}) for a in d["accessors"]])),
                          ("aren't floats", dict(patch=lambda d: [a.update(componentType=5122, normalized=True) for a in d["accessors"] if a["type"] == "VEC3"])),
                          ("skinned", dict(patch=lambda d: [n.update(skin=0) for n in d["nodes"]])),
                          ("morph", dict(patch=lambda d: [m.update(weights=[1.0]) for m in d["meshes"]]))):
            with self.assertRaises(gc.InputError, msg=words) as e:
                gc.load_glb(doc(**kw))
            self.assertIn(words, str(e.exception))
        self.assertEqual(len(gc.load_glb(doc(extensionsUsed=["KHR_materials_unlit"], extensionsRequired=["KHR_materials_unlit"])).pieces), 2)

    def glb(self, name, patch=None, **doc):
        import trimesh
        s = trimesh.Scene()
        for i in (0, 1):   # two unit cubes that share an edge, in one node, as a merge by material leaves them
            s.add_geometry(trimesh.creation.box((1, 1, 1), transform=trimesh.transformations.translation_matrix((i, i, 0))), node_name=f"n{i}")
        m = trimesh.util.concatenate(list(s.dump()))
        m.unmerge_vertices()
        data = trimesh.Scene({"pair": m}).export(file_type="glb")
        n = struct.unpack("<I", data[12:16])[0]
        head = {**json.loads(data[20:20 + n]), **doc}
        if patch:
            patch(head)
        body = json.dumps(head).encode()
        body += b" " * (-len(body) % 4)
        out = data[:8] + struct.pack("<II", len(body) + len(data) - n, len(body)) + b"JSON" + body + data[20 + n:]
        (self.dir / name).write_bytes(out)
        return self.dir / name

    def test_glb(self):
        s = gc.load_glb(self.glb("a.glb"), ground=["pair#1"])
        self.assertEqual([p.id for p in s.pieces], ["pair#1", "pair#2"])
        self.assertEqual(s.units, "m")
        s.size_ft = (0, 20)
        self.passes(gc.check(s))

    def test_packed_glb_is_refused(self):
        for ext, word in (("KHR_draco_mesh_compression", "Draco"), ("EXT_meshopt_compression", "meshopt")):
            with self.assertRaises(gc.InputError) as e:
                gc.load_glb(self.glb("b.glb", extensionsUsed=[ext], extensionsRequired=[ext]))
            self.assertIn(word, str(e.exception))
        lfs = self.dir / "c.glb"
        lfs.write_bytes(b"version https://git-lfs.github.com/spec/v1\n")
        with self.assertRaises(gc.InputError) as e:
            gc.load_glb(lfs)
        self.assertIn("git lfs pull", str(e.exception))


class ExampleHouse(Base):
    """The example with one thing wrong. If these stop failing, the adapter has stopped checking it."""

    @classmethod
    def setUpClass(cls):
        import geometry
        cls.g, cls.house = geometry, geometry.House()
        cls.choice = {k: str(cls.house.fields[k]["default"]) for k in cls.house.choices}
        cls.ledger = staticmethod(lambda: gc.load_ledger(geometry.LEDGER))

    def scene(self, **over):
        return self.house.scene("test", {**self.choice, **over})

    def piece(self, s, pid):
        return next(p for p in s.pieces if p.id == pid)

    def test_as_built(self):
        self.passes(gc.check(self.scene(), self.ledger()))

    def test_every_door_reversed(self):
        for door in ("andersen200", "marvin", "pella"):
            s = self.scene(door=door)
            s.motions[0].axis = (1, 0, 0)
            self.fails(gc.check(s, self.ledger()), "motion", "door_open: door/door.operable/", "hits door/frame")

    def test_a_door_that_lost_its_motion(self):
        """Nothing swept and nothing hit look the same, so a door with no motion has to stop the run."""
        build, made = self.g.build, self.g.build.door_part
        self.addCleanup(setattr, build, "door_part", made)

        def renamed(*a):
            part, travel = made(*a)
            part.nodes = {f"{k}-old": v for k, v in part.nodes.items()}
            return part, travel

        for broken, words in ((renamed, "no node 'door.operable'"), (lambda *a: (made(*a)[0], 0.0), "no travel")):
            build.door_part = broken
            with self.assertRaises(gc.InputError) as e:
                self.g.House().scene("test", self.choice)
            self.assertIn(words, str(e.exception))

    def test_a_file_that_isnt_what_was_checked(self):
        """The built door, 5 m up: the same solids and the same volume, in the wrong place."""
        if not (self.g.build.SITE / "model/house.glb").exists():
            self.skipTest("needs model/build.py to have run")
        house = self.g.House()
        house.scene("test", self.choice)
        report = gc.Report(scenes=1)
        self.g.exported(house, report)
        self.assertEqual(report.by("fail"), [])
        read = gc.load_glb

        def lifted(path, **k):
            s = read(path, **k)
            for p in s.pieces if "door-" in str(path) else ():
                p.verts = p.verts + [0, 0, 5]
            return s

        self.addCleanup(setattr, gc, "load_glb", read)
        gc.load_glb = lifted
        self.g.exported(house, report)
        self.assertEqual([f.a for f in report.by("fail")], ["options/door-andersen200.glb"])
        self.assertIn("in another place", report.text())

    def test_a_panel_on_the_wrong_track(self):
        s = self.scene()
        for p in s.pieces:
            if p.id.startswith("door/door.operable/"):
                p.verts = p.verts - [0, 1.5, 0]
        self.assertTrue([f for f in gc.check(s, self.ledger()).by("fail") if f.check == "motion" and "door/panel" in f.message])

    def test_a_fence_off_the_ground(self):
        s = self.scene()
        p = self.piece(s, "house/fence#9")
        p.verts = p.verts + [0, 0, 0.5]
        self.fails(gc.check(s, self.ledger()), "support", "house/fence#9 floats: 0.")

    def test_a_party_wall_run_into_the_rear_wall(self):
        s = self.scene()
        p = self.piece(s, "house/party-wall#2")
        p.verts = np.where(p.verts == p.verts[:, 1].max(), p.verts + 12, p.verts)
        r = gc.check(s, self.ledger())
        self.assertEqual({f.check for f in r.by("fail")}, {"overlap", "coplanar"}, r.text())

    def test_every_pair_of_choices_is_covered(self):
        c = self.house.choices
        rows = self.g.covering(c)
        self.assertLess(len(rows), 40)
        for a in c:
            for b in c:
                if a < b:
                    self.assertEqual({(r[a], r[b]) for r in rows}, {(x, y) for x in c[a] for y in c[b]})


if __name__ == "__main__":
    unittest.main()
