# /// script
# requires-python = ">=3.11"
# dependencies = ["trimesh>=4.4", "numpy>=1.26", "scipy>=1.11", "shapely>=2.0", "pyyaml>=6", "reportlab>=4.2", "ezdxf>=1.3", "pypdfium2>=4.30"]
# ///
"""The drawing check, checked: take the example's real set, break one thing the way it breaks in life, and see
that the rule meant for it says so. A check nobody has seen fail isn't one.

    make sheets && uv run tools/test_drawing_set.py
"""

import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import drawing_set  # noqa: E402
from drawset import linework as lw  # noqa: E402
from drawset import paper  # noqa: E402
from drawset.check import parse_len, run  # noqa: E402
from drawset.compose import Project, adding_up, feet, inches, size  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SHEETS = ROOT / "model/sheets.yaml"


class Broken(unittest.TestCase):
    """Each test copies the built set, breaks the copy, and names the words the check has to say."""

    @classmethod
    def setUpClass(cls):
        cls.P = Project(SHEETS)
        cls.source = drawing_set.fingerprint(cls.P)
        cls.built = drawing_set.out_dir(cls.P)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "set"
        shutil.copytree(self.built, self.out)
        self.man = json.loads((self.out / "sheets.json").read_text())

    def svg(self, number):
        return self.out / f"{next(l['file'] for l in self.man['sheets'] if l['number'] == number)}.svg"

    def edit(self, number, has, change, nth=0, every=False):
        """Change the nth element whose line matches `has`."""
        rows = self.svg(number).read_text().split("\n")
        hits = [i for i, r in enumerate(rows) if re.search(has, r)]
        self.assertGreater(len(hits), nth, f"nothing on {number} matches {has}: the test needs a new target")
        for i in hits if every else [hits[nth]]:
            rows[i] = change(rows[i])
        self.svg(number).write_text("\n".join(rows))
        return rows[hits[nth]]

    def mirror(self, number, vid):
        """Flip one drawing left for right inside its own outline, tags with it: what a wrong axis in the generator does."""
        rows = self.svg(number).read_text().split("\n")
        mine = [i for i, r in enumerate(rows) if f'data-v="{vid}"' in r and 'data-role="dim' not in r]
        xs = [float(x) for i in mine if rows[i].startswith("<path") and "data-role" not in rows[i] for x in re.findall(r"[ML]([\d.]+) ", rows[i])]
        c = min(xs) + max(xs)
        for i in mine:
            if rows[i].startswith("<path"):
                rows[i] = re.sub(r"([ML])([\d.]+) ", lambda m: f"{m[1]}{c - float(m[2]):.3f} ", rows[i])
            elif "opening-tag" in rows[i]:
                rows[i] = re.sub(r' x="([\d.]+)"', lambda m: f' x="{c - float(m[1]):.3f}"', rows[i])
        self.svg(number).write_text("\n".join(rows))

    def cell(self, row, col, to):
        """Type over a cell of the schedule."""
        self.edit("A-601", f'data-row="{row}" data-col="{col}"', lambda r: re.sub(r">[^<]*<", f">{to}<", r))

    def says(self, words, only=None, P=None, source=None, files=False):
        found, _ = run(P or self.P, self.out, source or self.source, only, files)
        self.assertTrue(any(re.search(words, f) for f in found), f"wanted {words!r}, got {found}")
        return found

    def project(self, change):
        """The sheets file with something changed, still pointing at the real model."""
        import yaml
        cfg = yaml.safe_load(SHEETS.read_text())
        cfg["root"] = str(ROOT)
        change(cfg)
        f = Path(self.tmp.name) / "sheets.yaml"
        f.write_text(yaml.safe_dump(cfg))
        return Project(f)

    # ---- it passes as built
    def test_as_built(self):
        self.assertEqual(run(self.P, self.out, self.source)[0], [])

    # ---- stale
    def test_a_source_changed(self):
        self.says("stale", source="0" * 64)

    def test_the_fingerprint_moves_with_the_sheets_file(self):
        self.assertNotEqual(drawing_set.fingerprint(self.project(lambda c: c.update(size="ARCH D"))), self.source)

    def test_a_sheet_edited_by_hand(self):
        self.edit("A-101", ">KITCHEN<", lambda r: r.replace("KITCHEN", "GALLEY"))
        self.says("A-101.*isn't the file that was built", files=True)

    def test_an_old_date(self):
        self.edit("A-101", 'data-key="DATE BUILT"', lambda r: re.sub(r">[^<]+<", ">2001-01-01<", r))
        self.says("prints build date 2001-01-01", "A-101")

    def test_the_model_moved_and_the_drawing_did_not(self):
        P = Project(SHEETS)
        for st in P.states:
            m = P.model(st)
            m.tri[:, :, 0] *= 1.02
        self.says("A-101-1: 16'-0\" is measured to x = 192.00 in, where the model has nothing", "A-101", P)

    # ---- missing sheets
    def test_a_required_sheet_is_missing(self):
        P = self.project(lambda c: c["sheets"].__delitem__(next(i for i, s in enumerate(c["sheets"]) if s["kind"] == "roof")))
        self.says("needs: roof plan", "none", P)
        P = self.project(lambda c: c["sheets"].__delitem__(next(i for i, s in enumerate(c["sheets"]) if s["kind"] == "demolition")))
        self.says("needs: demolition", "none", P)

    def test_leaving_one_out_needs_a_reason(self):
        def change(c, why):
            c["sheets"] = [s for s in c["sheets"] if s["kind"] != "roof"]
            c["omitted"] = {"roof plan": why}
        self.says("needs: roof plan", "none", self.project(lambda c: change(c, "")))
        found, _ = run(self.project(lambda c: change(c, "nobody has been on the roof")), self.out, self.source, "none", False)
        self.assertFalse(any("roof plan" in f for f in found))

    def test_one_section_is_not_two(self):
        def change(c):
            s = next(s for s in c["sheets"] if s["kind"] == "section")
            s["rows"] = s["rows"][:1]
        self.says("needs: two sections", "none", self.project(change))

    # ---- readable
    def test_words_on_words(self):
        self.edit("A-101", ">KITCHEN<", lambda r: r + "\n" + r.replace("KITCHEN", "PANTRY").replace(' data-role="room"', ""))
        self.says("overlap", "A-101")

    def test_words_off_the_sheet(self):
        self.edit("A-101", ">KITCHEN<", lambda r: re.sub(r' x="[\d.]+"', ' x="10"', r))
        self.says("'KITCHEN' runs off the sheet", "A-101")

    def test_a_line_through_words(self):
        def strike(r):
            x, y = (float(re.search(rf' {k}="([\d.]+)"', r)[1]) for k in "xy")
            return r + f'\n<path class="object" d="M{x - 40} {y - 3}L{x + 40} {y - 3}"/>'
        self.edit("A-101", ">KITCHEN<", strike)
        self.says("'KITCHEN' is crossed by a line", "A-101")

    def test_words_too_small(self):
        self.edit("A-301", 'data-role="level"', lambda r: r.replace('font-size="8"', 'font-size="5.5"'))
        self.says("5.5 points", "A-301")

    # ---- dimensions
    def test_a_figure_typed_over(self):
        self.edit("A-101", 'data-role="dim-text".*>16&#x27;-0', lambda r: r.replace("16&#x27;-0", "15&#x27;-6"))
        self.says("says 15'-6\" where the model has 192.00", "A-101")

    def test_a_dimension_to_nowhere(self):
        """The figure, the distance and the paper all agree with each other. Only the model says no."""
        line = self.edit("A-101", 'data-role="dim".*data-along="u"', lambda r: r)
        value = float(re.search(r'data-value="([\d.]+)"', line)[1])
        k = 72 / 48

        def longer(r):
            r = r.replace(f'data-value="{value:.4f}"', f'data-value="{value + 7:.4f}"')
            r = re.sub(r'data-wb="([\d.-]+) ', lambda m: f'data-wb="{float(m[1]) + 7:.3f} ', r)
            return re.sub(r"L([\d.]+) ", lambda m: f"L{float(m[1]) + 7 * k} ", r)
        self.edit("A-101", 'data-role="dim".*data-along="u"', longer)
        self.edit("A-101", f'data-role="dim-text" data-value="{value:.4f}"', lambda r: re.sub(r">[^<]+<", ">" + feet(value + 7).replace("'", "&#x27;").replace('"', "&quot;") + "<", r))
        found = self.says("where the model has nothing", "A-101")
        self.assertFalse(any("on the paper" in f or "says" in f for f in found), found)

    def test_a_level_typed_over(self):
        self.edit("A-201", "SECOND FLOOR  ", lambda r: r.replace("+10&#x27;-0", "+9&#x27;-6"))
        self.says("level.*the data has 120", "A-201")

    def test_a_room_size_typed_over(self):
        self.edit("A-101", 'data-role="room-size" data-room="study"', lambda r: re.sub(r">[^<]+<", ">9&#x27;-0&quot; x 12&#x27;-0&quot;<", r))
        self.says("Study is printed", "A-101")

    def test_a_row_that_does_not_add_up(self):
        """Two piers of 28 7/8 and a door, each rounded on its own, came to an eighth more than the wall."""
        self.assertEqual(sum(adding_up([28.875, 74.25, 28.875], 2)), 132)
        self.assertEqual(adding_up([10, 20.25], 16), [10, 20.25])
        line = self.edit("A-102", 'data-role="dim".*data-chain=', lambda r: r)
        at = re.search(r'data-value="([\d.]+)"', line)[1]
        self.edit("A-102", f'data-role="dim-text" data-value="{at}"', lambda r: re.sub(r">[^<]+<", ">" + size(float(at) + 0.9, "estimated" if "±" in r else "measured").replace("'", "&#x27;").replace('"', "&quot;") + "<", r))
        self.says("a row of dimensions adds up to", "A-102")

    # ---- the right way round, all there
    def test_a_mirrored_drawing(self):
        for number, vid in (("A-201", "A-201-1"), ("A-201", "A-201-2"), ("A-202", "A-202-1"), ("A-202", "A-202-2"), ("A-301", "A-301-1"), ("A-301", "A-301-2"), ("A-102", "A-102-1")):
            with self.subTest(vid):
                kept = self.svg(number).read_text()
                self.mirror(number, vid)
                self.says(f"{vid}: ", number)
                self.svg(number).write_text(kept)

    def test_tags_on_each_others_openings(self):
        swap = lambda a, b: lambda r: r.replace(f">{a}<", ">@<").replace(f">{b}<", f">{a}<").replace(">@<", f">{b}<")
        self.edit("A-201", ">W[67]<", swap("W6", "W7"), every=True)
        self.says("A-201-2: the tag W[67] stands on opening W", "A-201")
        self.edit("A-101", ">W[89]<", swap("W8", "W9"), every=True)
        self.says("the tag W[89] stands at opening W", "A-101")

    def test_the_building_left_out(self):
        self.edit("A-201", 'class="(object|profile|fine)".*data-v="A-201-2"', lambda r: "", every=True)
        self.says("A-201-2: only .* of the building's outline is drawn", "A-201")

    def test_a_window_left_out(self):
        P = self.P
        w = next(o for o in P.building("proposed").openings if o.tag == "W3")
        v = re.search(r'data-view="A-201-1".*?data-origin="([^"]+)"', self.svg("A-201").read_text())[1]
        u0, z0, x0, y0 = map(float, v.split())
        h = paper.SIZES["ARCH C"][1] * 72
        us = sorted(q[0] for q in (w.a, w.b))
        a, b = (x0 + (us[0] - 2 - u0) * 1.5, h - (y0 + (w.z[1] + 2 - z0) * 1.5)), (x0 + (us[1] + 2 - u0) * 1.5, h - (y0 + (w.z[0] - 2 - z0) * 1.5))
        inside = lambda r: r.startswith("<path") and 'data-v="A-201-1"' in r and all(a[0] <= float(x) <= b[0] and a[1] <= float(y) <= b[1] for x, y in re.findall(r"([\d.]+) ([\d.]+)", re.search(r' d="([^"]+)"', r)[1]))
        rows = self.svg("A-201").read_text().split("\n")
        self.svg("A-201").write_text("\n".join(r for r in rows if not inside(r)))
        self.says("A-201-1: opening W3 has no line at its", "A-201")

    def test_a_side_named_for_a_wind_it_does_not_face(self):
        P = Project(SHEETS)
        for st in P.states:
            next(q for q in P.building(st).raw["sides"] if q["id"] == "west")["name"] = "West side"
        self.says("'West side' faces SSW", "none", P)

    # ---- the schedule, the areas, the falls
    def test_the_schedule_typed_over(self):
        self.cell("opening:wing-west-win-8", "OPENING W", "3&#x27;-8&quot;") if "wing-west-win-8" in self.svg("A-601").read_text() else self.cell("opening:front-win-1", "OPENING W", "3&#x27;-8&quot;")
        self.says("the schedule gives .* opening w 3'-8\"", "A-601")
        self.cell("opening:wing-rear-window", "STATUS", "existing, stays")
        self.says("the schedule says W0 is 'existing, stays', the data says 'remove'", "A-601")
        self.cell("opening:rear-door", "OPENING H", "6&#x27;-0&quot;")
        self.says("rear-door opening h 6'-0\"", "A-601")
        self.cell("room:kitchen", "AREA", "999 SF")
        self.says("the schedule gives Kitchen 999 SF", "A-601")
        self.cell("room:study", "CEILING", "7&#x27;-0&quot;")
        self.says("study ceiling 7'-0\"", "A-601")

    def test_a_ceiling_nobody_measured(self):
        self.edit("A-301", 'data-role="ceiling" data-room="living"', lambda r: r.replace("±", "").replace("estimated", "measured"))
        self.says("in living is an estimate and doesn't say so", "A-301")
        self.edit("A-301", 'data-role="ceiling" data-room="dining"', lambda r: re.sub(r">[^<]+<", ">CLG ±8&#x27;-2&quot;<", r))
        self.says("in dining: the data has 110 in", "A-301")

    def test_areas_and_falls_typed_over(self):
        self.edit("C-101", 'data-role="lot-area"', lambda r: r.replace("1,392", "2,392"))
        self.says("the lot is printed", "C-101")
        self.edit("C-101", 'data-role="footprint"', lambda r: re.sub(r">[\d,]+ SF", ">999 SF", r))
        self.says("the footprint is printed 999 SF", "C-101")
        self.edit("A-103", 'data-role="slope"', lambda r: r.replace("±2 IN", "±4 IN"))
        self.says("no face of the roof falls like that", "A-103")

    # ---- scale
    def test_the_wrong_scale_in_words(self):
        self.edit("A-201", 'data-role="scale"', lambda r: r.replace("1/4", "1/8"))
        self.says("is drawn at 1:48 but prints 'SCALE: 1/8", "A-201")

    def test_the_wrong_scale_bar(self):
        self.edit("A-201", 'data-role="bar-label".*>4&#x27;<', lambda r: r.replace(">4&#x27;<", ">8&#x27;<"))
        self.says("the scale bar is not 8' long", "A-201")

    def test_shrunk_to_fit_the_printer(self):
        s = paper.Sheet("X", "x", "ARCH B")
        s.text((50, 50), "x")
        paper.pdf([s] * len(self.man["sheets"]), self.out / self.man["pdf"], "x")
        self.says(r"PDF page is 18.00 x 12.00 in, not ARCH C", files=True)

    def test_a_dxf_that_is_not_full_size(self):
        import ezdxf
        f = self.out / f"{next(l['file'] for l in self.man['sheets'] if l['number'] == 'A-101')}.dxf"
        doc = ezdxf.readfile(f)
        for e in doc.modelspace().query("LINE"):
            e.dxf.start, e.dxf.end = e.dxf.start / 48, e.dxf.end / 48
        doc.saveas(f)
        self.says("A-101: its DXF has no dimension line", files=True)

    def test_a_dxf_whose_dashes_read_as_solid(self):
        import ezdxf
        f = self.out / f"{next(l['file'] for l in self.man['sheets'] if l['number'] == 'A-201')}.dxf"
        doc = ezdxf.readfile(f)
        doc.header["$PSLTSCALE"] = 1
        doc.saveas(f)
        self.says("A-201: its DXF scales dashes twice", files=True)

    def test_a_pdf_without_its_lettering(self):
        from reportlab.pdfgen import canvas
        c = canvas.Canvas(str(self.out / self.man["pdf"]), pagesize=(24 * 72, 18 * 72))
        for _ in self.man["sheets"]:
            c.setFont("Helvetica-Bold", 12)
            c.drawString(50, 50, "x")
            c.showPage()
        c.save()
        self.says("doesn't carry its lettering", files=True)

    # ---- how sure
    def test_a_wall_left_hollow(self):
        for number in ("A-102", "A-301"):      # white where the cut goes through brick
            self.edit(number, r'class="poche"', lambda r: r.replace('class="poche"', 'class="rule"'), every=True)
            self.says(r"wall [\w-]+ is cut here and not filled in", only=number)

    def test_demolition_that_stops_at_the_sill(self):
        def shorter(r):
            pts = [tuple(map(float, q.split())) for q in re.search(r' d="M([^"Z]+)Z', r)[1].split("L")]
            low = max(y for _, y in pts)
            d = "L".join(f"{x} {y - 54 if y == low else y}" for x, y in pts)      # up 36 in at 1/4 in to the foot
            return re.sub(r' d="[^"]+"', f' d="M{d}Z"', r)
        self.edit("D-101", r'class="gone"(?=.*data-v="D-101-2")', shorter)
        self.says("what is hatched to come out", only="D-101")

    def test_demolition_that_leaves_the_old_lintel(self):
        """The first set hatched the holes in the data and nothing else. The lintel over the old window comes out too."""
        P, old = self.P, next(o for o in self.P.building("existing").openings if o.tag == "W0")
        rows = self.svg("D-101").read_text()
        u0, z0, x0, y0 = map(float, re.search(r'data-view="D-101-2".*?data-origin="([^"]+)"', rows)[1].split())
        new = next(o for o in P.building("proposed").openings if o.tag == "D2")
        h = paper.SIZES["ARCH C"][1] * 72
        def rect(o):
            us = sorted(-q[0] for q in (o.a, o.b))
            return "M" + "L".join(f"{x0 + (u - u0) * 1.5:.2f} {h - (y0 + (z - z0) * 1.5):.2f}" for u, z in ((us[0], o.z[0]), (us[1], o.z[0]), (us[1], o.z[1]), (us[0], o.z[1]))) + "Z"
        self.edit("D-101", r'class="gone"(?=.*data-v="D-101-2")', lambda r: "\n".join(re.sub(r' d="[^"]+"', f' d="{rect(o)}"', r) for o in (old, new)))
        self.says("what is hatched to come out of wing-rear is wrong", only="D-101")

    def test_work_that_no_drawing_shows(self):
        for l in self.man["sheets"]:
            f = self.svg(l["number"])
            f.write_text(re.sub(r'class="(gone|new-face)"', 'class="rule"', f.read_text()))
        found = self.says("Porch roof comes out, and no demolition drawing hatches it")
        self.assertTrue(any("Porch roof is new, and no drawing marks it" in q for q in found), found)

    def test_an_estimate_printed_plain(self):
        self.edit("A-101", 'data-role="dim-text".*data-basis="estimated"', lambda r: r.replace(">±", ">"))
        self.says("is an estimate and doesn't say so", "A-101")

    def test_an_estimate_that_calls_itself_measured(self):
        """Dropping the mark and the tag that says it needs one: the data still knows."""
        self.edit("A-101", 'data-role="room-size" data-room="porch"', lambda r: r.replace("±", "").replace("estimated", "measured"))
        self.says("Front porch is not measured", "A-101")
        self.edit("A-201", "GRADE", lambda r: r.replace(" ±", "").replace("estimated", "measured"))
        self.says("level GRADE is an estimate", "A-201")

    def test_estimated_parts_drawn_solid(self):
        self.edit("A-202", 'class="est', lambda r: re.sub('class="est(-fine)?"', 'class="object"', r), every=True)
        self.says("drawn as if they were measured", "A-202")

    def test_a_lot_line_that_looks_surveyed(self):
        self.edit("C-101", "NOT A SURVEY", lambda r: r.replace("ESTIMATED: NOT A SURVEY", "16 FT x 87 FT"))
        self.says("doesn't say NOT A SURVEY", "C-101")
        self.edit("C-101", 'class="lot"', lambda r: r.replace('class="lot"', 'class="lot-survey"'))
        self.says("no survey is named", "C-101")

    def test_a_key_that_leaves_something_out(self):
        self.edit("D-101", 'data-style-name="gone"', lambda r: r.replace('data-style-name="gone"', 'data-style-name="cut"'))
        self.says("the key doesn't explain 'existing, to be removed'", "D-101")

    # ---- claims
    def test_claims_it_cannot_make(self):
        for claim in ("Permit-ready", "Approved for construction", "Sealed by the engineer", "Code compliant", "Meets the building code", "Issued for construction",
                      "Permit set", "Engineered beam", "Complies with all applicable codes"):
            self.edit("G-001", 'data-key="SHEET"', lambda r, c=claim: re.sub(r">[^<]+<", f">{c}<", r))
            self.says("claims", "G-001")

    def test_a_survey_nobody_made(self):
        for claim in ("Boundary per survey", "Surveyed lot line"):
            self.edit("C-101", 'data-key="SHEET"', lambda r, c=claim: re.sub(r">[^<]+<", f">{c}<", r))
            self.says("no survey is named", "C-101")

    def test_no_stair_and_no_word_of_it(self):
        self.edit("G-001", "No stair is recorded", lambda r: r.replace("No stair is recorded", "Two floors"))
        self.says("no stair joins the floors in the data", "none")

    def test_no_contact_details(self):
        for who in ("someone@example.com", "555 010 0199"):
            self.edit("G-001", 'data-key="SHEET"', lambda r, c=who: re.sub(r">[^<]+<", f">{c}<", r))
            self.says("contact details", "G-001")

    def test_the_limits_are_on_every_sheet(self):
        self.edit("A-601", "Not a survey", lambda r: r.replace("Not a survey", "Final"))
        self.says("doesn't say it is not a survey", "A-601")

    # ---- sheets that point at each other
    def test_a_section_nobody_can_find(self):
        for n in ("A-101", "A-102", "D-101"):
            self.edit(n, 'data-role="section-mark" data-section="B"', lambda r: r.replace('data-section="B"', 'data-section="Z"'), every=True)
        self.says("section B has no mark on any plan", "none")

    def test_no_north(self):
        self.edit("A-103", 'data-role="north"', lambda r: r.replace('data-role="north"', ""))
        self.says("A-103: has no north arrow", "none")

    def test_an_opening_with_no_tag_or_no_row(self):
        self.edit("A-102", 'data-opening="W6"|>W6<', lambda r: r.replace('data-role="opening-tag"', ""))
        self.says("opening W6 is cut and has no tag", "none")
        self.edit("A-601", ">W8<", lambda r: r.replace(">W8<", ">W88<"))
        self.says("opening W8 is on the plan and not in the schedule", "none")


def solid(*boxes):
    """A model of axis-aligned boxes: (material, (x0, y0, z0), (x1, y1, z1))."""
    import trimesh
    tris, mats, names = [], [], []
    for name, lo, hi in boxes:
        m = trimesh.creation.box(bounds=[lo, hi])
        if name not in names:
            names.append(name)
        tris.append(m.triangles)
        mats += [names.index(name)] * len(m.triangles)
    tri, mat = np.concatenate(tris), np.array(mats)
    return lw.Model(tri, mat, lw.pieces(tri, mat), names)


class Lines(unittest.TestCase):
    """The cut and the hidden lines, on shapes small enough to count by hand."""

    def test_a_cut_is_what_the_plane_goes_through(self):
        m = solid(("wall", (0, 0, 0), (120, 12, 100)), ("wall", (0, 12, 0), (12, 90, 100)), ("sill", (20, -2, 0), (40, 0, 30)))
        cuts, open_ = lw.cut(m, lw.Look.plan(48))
        self.assertEqual((list(cuts), open_), (["wall"], []))
        self.assertAlmostEqual(cuts["wall"].area, 120 * 12 + 12 * 78, delta=1)

    def test_an_open_mesh_is_named_not_filled(self):
        m = solid(("wall", (0, 0, 0), (120, 12, 100)))
        keep = m.tri[:, :, 1].min(1) < 6      # lose the back face
        half = lw.Model(m.tri[keep], m.mat[keep], m.part[keep], m.names)
        cuts, open_ = lw.cut(half, lw.Look.plan(48))
        self.assertEqual((cuts, open_), ({}, ["wall"]))

    def test_what_is_behind_is_not_drawn(self):
        front = ("front", (0, 0, 0), (100, 10, 100))
        lines, _, _ = lw.look(solid(front), lw.Look.facing(180))
        self.assertEqual(len(lines), 4)
        hidden, _, _ = lw.look(solid(front, ("back", (20, 40, 20), (60, 50, 60))), lw.Look.facing(180))
        self.assertEqual(sorted(map(str, hidden)), sorted(map(str, lines)))
        beside, _, _ = lw.look(solid(front, ("back", (80, 40, 20), (140, 50, 60))), lw.Look.facing(180))
        self.assertEqual(len(beside), 7)      # and the three edges that stick out are
        self.assertAlmostEqual(max(q[0] for _, _, a, b in beside for q in (a, b)), 140, places=2)

    def test_two_flush_pieces_show_no_seam(self):
        lines, _, _ = lw.look(solid(("wall", (0, 0, 0), (50, 10, 100)), ("wall", (50, 0, 0), (100, 10, 100))), lw.Look.facing(180))
        self.assertEqual(len(lines), 4)

    def test_an_estimated_thing_is_marked_though_its_material_is_not(self):
        m = solid(("concrete", (0, 0, 0), (120, 12, 100)), ("concrete", (30, -40, 0), (80, 0, 20)))
        g = m.guessed([((30, -40, 0), (80, 0, 20))])
        kinds = {g.names[i] for i in g.mat}
        self.assertEqual(kinds, {"concrete", "concrete" + lw.GUESS})
        self.assertTrue(all(lw.match(k, ["concrete"]) for k in kinds))      # still concrete to every other rule
        self.assertEqual([k for k in kinds if lw.match(k, ["*" + lw.GUESS])], ["concrete" + lw.GUESS])

    def test_a_wall_beside_an_estimated_thing_stays_measured(self):
        m = solid(("wall", (0, 0, 0), (120, 12, 100)))
        m = lw.Model(m.tri, m.mat, np.arange(len(m.tri)) // 2, m.names)      # its six faces, each a loose piece
        g = m.guessed([((20, -50, 0), (80, 0, 40)), ((-90, 0, 0), (0, 12, 100))])      # a step and a neighbour against it
        self.assertEqual({g.names[i] for i in g.mat}, {"wall"})

    def test_lengths_read_back(self):
        for v in (0.5, 11.9375, 12, 71, 148.5, 192.0625):
            self.assertAlmostEqual(parse_len(feet(v)), v)
            self.assertAlmostEqual(inches(feet(v)), v)
        self.assertEqual((feet(11.97), size(148.4, "estimated"), size(148.4, "measured", 1)), ("1'-0\"", "±12'-4\"", "12'-4 1/2\""))


if __name__ == "__main__":
    unittest.main()
