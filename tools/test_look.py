# /// script
# requires-python = ">=3.11"
# dependencies = ["pillow>=10", "pyyaml>=6"]
# ///
"""The look record's checker and the frame checks, each proven on something broken.

    uv run tools/test_look.py
"""
import copy
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import look  # noqa: E402

CONTRACT = {"views": [{"name": "Street"}, {"name": "First floor plan", "section": 1.2}], "lights": [{}],
            "minimap": {"rooms": [{"id": "kitchen"}]}, "photos": [{"id": "street"}, {"id": "hall", "private": True}]}
VIEWS = look.expected(CONTRACT)
GOOD = {
    "title": "A house",
    "rounds": [{"round": 1, "views": VIEWS, "looked_at": "every sheet, and the porch twice as large"},
               {"round": 2, "views": VIEWS, "looked_at": "every sheet again, and nothing new showed"}],
    "defects": [
        {"name": "a", "miss": "floating part", "where": ["back"], "found": 1, "status": "fixed", "seen_fixed": 2, "why": "set down"},
        {"name": "b", "miss": "other", "where": ["top"], "found": 1, "status": "estimate, not fixed", "why": "no evidence for it"},
        {"name": "c", "miss": "other", "where": ["top"], "found": 2, "status": "handed on", "to": "#12", "why": "not ours"}],
}


class Record(unittest.TestCase):
    def broken(self, change, says):
        rec = copy.deepcopy(GOOD)
        change(rec)
        bad = look.check_record(rec, CONTRACT)
        self.assertTrue(any(says in b for b in bad), f"wanted {says!r}, got {bad}")

    def test_a_complete_record_passes(self):
        self.assertEqual(look.check_record(GOOD, CONTRACT), [])

    def test_one_round_is_not_enough(self):
        self.broken(lambda r: r["rounds"].pop(), "fewer than two rounds")

    def test_a_round_says_what_was_looked_at(self):
        self.broken(lambda r: r["rounds"][1].update(looked_at="fine"), "round 2: say what was looked at")

    def test_every_view_is_covered(self):
        self.broken(lambda r: r["rounds"][1].update(views=[v for v in VIEWS if v != "room-kitchen"]), "not covered: room-kitchen")

    def test_a_private_photo_is_not_demanded(self):
        self.assertNotIn("photo-hall", VIEWS)
        self.assertIn("photo-hall", look.expected(CONTRACT, private=True))

    def test_an_open_defect_fails(self):
        self.broken(lambda r: r["defects"][0].update(status="open"), "still open")

    def test_fixed_names_the_round_that_shows_it(self):
        self.broken(lambda r: r["defects"][0].pop("seen_fixed"), "no later round")
        self.broken(lambda r: r["defects"][0].update(seen_fixed=1), "no later round")

    def test_an_estimate_says_why(self):
        self.broken(lambda r: r["defects"][1].pop("why"), "b: no why")

    def test_handed_on_says_to_whom(self):
        self.broken(lambda r: r["defects"][2].pop("to"), "not to whom")
        self.broken(lambda r: r["defects"][2].update(to="later"), "give the issue or pull request")

    def test_a_round_isnt_a_copy_of_the_last(self):
        self.broken(lambda r: r["rounds"][1].update(looked_at="Every sheet, and the porch twice as LARGE."), "word for word round 1's")

    def test_no_defects_is_said_out_loud(self):
        self.broken(lambda r: r.pop("defects"), "say so with `defects: []`")
        self.assertEqual(look.check_record({**GOOD, "defects": []}, CONTRACT), [])

    def test_where_is_a_view_that_was_shot(self):
        self.broken(lambda r: r["defects"][0].update(where=["narnia"]), "a: where says narnia")

    def test_the_round_that_shows_the_fix_shot_it(self):
        def change(r):   # three rounds, and the middle one only went back to the top
            r["rounds"].append({**r["rounds"][1], "round": 3, "looked_at": "all of it a third time, for good measure"})
            r["rounds"][1]["views"] = ["top"]
            r["defects"].pop()
        self.broken(change, "a: round 2 is said to show the fix, but shot none of back")

    def test_a_bare_word_is_not_a_defect(self):
        self.broken(lambda r: r.update(defects=["porch"]), "a bare word")

    def test_three_rounds_then_an_estimate(self):
        def change(r):
            r["rounds"] = [{**r["rounds"][0], "round": n, "looked_at": f"every sheet there is, time {n}"} for n in range(1, 6)]
            r["defects"][0]["seen_fixed"] = 5
        self.broken(change, "call it an estimate")

    def test_a_made_up_name_is_refused(self):
        self.broken(lambda r: r["defects"][0].update(miss="weird bit"), "isn't on the list")

    def test_the_doc_lists_every_miss(self):
        doc = (look.ROOT / "docs" / "look.md").read_text()
        self.assertEqual([m for m in look.MISSES - {"other"} if f"**{m}**" not in doc], [])


class Frames(unittest.TestCase):
    room = {"left": 0.1, "right": 0.1, "top": 0.2, "bottom": 0.2, "behind": 0, "points": 9}

    def test_framing(self):
        self.assertIsNone(look.framing_fault(self.room))
        self.assertIn("cropped", look.framing_fault({**self.room, "left": 0.02}))
        self.assertIn("cropped", look.framing_fault({**self.room, "behind": 3}))
        self.assertIn("small", look.framing_fault({k: 0.3 if k in ("left", "right", "top", "bottom") else v for k, v in self.room.items()}))
        self.assertIn("no subject", look.framing_fault({**self.room, "points": 0}))

    def test_pictures(self):
        ok = Image.new("RGB", (300, 200), (220, 230, 235))
        ImageDraw.Draw(ok).rectangle((60, 40, 240, 199), fill=(140, 74, 54))
        self.assertIsNone(look.picture_fault(ok))
        self.assertIn("nearly black", look.picture_fault(Image.new("RGB", (300, 200), (6, 6, 8))))
        self.assertIn("empty", look.picture_fault(Image.new("RGB", (300, 200), (200, 200, 190))))

    def test_a_black_house_under_a_bright_sky(self):
        """Most of the frame is sky and grass, so only the subject's own pixels can say it is black."""
        im, house = Image.new("RGB", (300, 200), (220, 230, 235)), Image.new("L", (300, 200), 0)
        for picture, tone in ((im, (4, 4, 5)), (house, 255)):
            ImageDraw.Draw(picture).rectangle((110, 60, 190, 160), fill=tone)
        self.assertIsNone(look.picture_fault(im))
        self.assertIn("of the subject", look.picture_fault(im, house))
        ImageDraw.Draw(im).rectangle((110, 60, 190, 160), fill=(140, 74, 54))
        self.assertIsNone(look.picture_fault(im, house))

    def test_a_blocked_room(self):
        self.assertIsNone(look.room_fault(4.4, 5.5))
        self.assertIn("0.3 m in front of the camera", look.room_fault(0.3, 5.5))

    def test_what_the_page_couldnt_load(self):
        """The viewer catches a failed download and carries on, so no error is thrown: the porch is just gone."""
        on, errors = {}, []
        look.watch(NS(on=on.__setitem__), errors)
        on["response"](NS(status=200, url="http://x/model/house.glb"))
        on["response"](NS(status=404, url="http://x/api/comments?site=a"))   # a static host has no comments
        on["console"](NS(type="error", text="Failed to load resource: 404"))
        on["console"](NS(type="log", text="hello"))
        self.assertEqual(errors, [])
        on["response"](NS(status=404, url="http://x/options/porch.glb"))
        on["console"](NS(type="error", text="couldn't load options/porch.glb\n  at three.js"))
        on["requestfailed"](NS(url="http://x/app.css", failure="net::ERR_CONNECTION_REFUSED"))
        on["pageerror"]("TypeError")
        self.assertEqual(errors, ["404 http://x/options/porch.glb", "couldn't load options/porch.glb",
                                  "didn't load: http://x/app.css (net::ERR_CONNECTION_REFUSED)", "TypeError"])

    def test_a_photo_stays_beside_its_model_shot(self):
        """Portrait photos fit three across, which put one of them a row above its model shot."""
        for size in ((90, 120), (160, 100), (100, 100)):
            with tempfile.TemporaryDirectory() as d:
                stills = []
                for i in range(3):
                    for j, name in enumerate(("ref", "model")):
                        Image.new("RGB", size, (60 + 60 * i, 200 * j, 0)).save(Path(d) / f"{i}-{name}.png")
                        stills.append(Path(d) / f"{i}-{name}.png")
                look.contact_sheet.sheet(stills, Path(d) / "s.png", pairs=True)
                im = Image.open(Path(d) / "s.png").convert("RGB")
                px = im.load()
                row = lambda tone: next(y for y in range(im.height) for x in range(im.width) if px[x, y] == tone)
                for i in range(3):
                    self.assertEqual(row((60 + 60 * i, 0, 0)), row((60 + 60 * i, 200, 0)), size)

    def test_private_photos_get_their_own_sheet(self):
        with tempfile.TemporaryDirectory() as d:
            out, shots = Path(d), []
            for name, private in (("photo-street", False), ("photo-hall", True)):
                folder = out / "private" if private else out
                folder.mkdir(exist_ok=True)
                for f in (f"{name}.png", f"{name}-ref.png"):
                    Image.new("RGB", (120, 80), (90, 90, 90)).save(folder / f)
                shots.append({"name": name, "group": "photos", "file": f"{'private/' if private else ''}{name}.png"})
            self.assertEqual(look.tile(out, shots), ["sheet-photos.jpg", "private/sheet-photos.jpg"])
            self.assertTrue(all(max(Image.open(out / s).size) <= 1568 for s in ("sheet-photos.jpg", "private/sheet-photos.jpg")))


if __name__ == "__main__":
    unittest.main()
