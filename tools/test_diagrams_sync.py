"""python3 tools/test_diagrams_sync.py: the copy rule. Makes a pinned copy, then breaks it in every way it should catch."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import diagrams_sync as S  # noqa: E402

SRC, DATA = ROOT / S.PATH, ROOT / "site/data/diagram.json"


class Sync(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.copy = self.tmp / "diagrams"
        S.sync(self.copy, "a" * 40, {f: (SRC / f).read_bytes() for f in S.FILES})

    def says(self, words, **kw):
        bad = S.check(self.copy, **kw)
        self.assertTrue(any(words in b for b in bad), f"nothing says {words!r}: {bad}")

    def test_the_list_is_the_folder(self):
        self.assertEqual(sorted(p.name for p in SRC.iterdir() if p.is_file() and p.name != ".DS_Store"), sorted(S.FILES))

    def test_a_good_copy(self):
        self.assertEqual(S.check(self.copy, page=ROOT / "site/index.html"), [])

    def test_an_edited_file(self):
        (self.copy / "dims.js").write_text((self.copy / "dims.js").read_text() + "\n// a quick fix\n")
        self.says("dims.js was edited")

    def test_a_missing_file(self):
        (self.copy / "worker.js").unlink()
        self.says("worker.js is missing")
        self.says("loads worker.js")

    def test_a_project_file_inside_it(self):
        (self.copy / "our-theme.css").write_text(".dg {}")
        self.says("our-theme.css is not part")

    def test_no_pin(self):
        (self.copy / "VERSION").unlink()
        self.says("VERSION is missing")

    def test_a_pin_to_nothing(self):
        v = self.copy / "VERSION"
        v.write_text(v.read_text().replace("a" * 40, "main"))
        self.says("names no commit")

    def test_no_way_in(self):
        page = self.tmp / "index.html"
        page.write_text("<a href='minimap/'>map</a>")
        self.says("no link to the diagrams", page=page)

    def test_the_data(self):
        self.says("is missing: the project's exporter", data=self.tmp / "none.json")
        if not DATA.exists():
            self.skipTest("make diagram-data")
        self.assertEqual(S.check(self.copy, data=DATA), [])
        for words, wreck in (
            ("past the end", lambda d: d["openings"][0].update(u=[0, 9999])),
            ("nowhere", lambda d: d["openings"][0].update(wall="nowhere")),
            ("inches", lambda d: d.update(units="m")),
        ):
            d = json.loads(DATA.read_text())
            wreck(d)
            f = self.tmp / "bad.json"
            f.write_text(json.dumps(d))
            self.says(words, data=f)

    def test_an_uncommitted_checkout_is_refused(self):
        repo = self.tmp / "skill"
        shutil.copytree(SRC, repo / S.PATH, ignore=shutil.ignore_patterns("__pycache__"))
        git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "add", "."], check=True)
        subprocess.run([*git, "commit", "-qm", "x"], check=True)
        self.assertEqual(sorted(S.from_checkout(repo)[1]), sorted(S.FILES))
        (repo / S.PATH / "svg.js").write_text("// half a change")
        with self.assertRaisesRegex(SystemExit, "not committed"):
            S.from_checkout(repo)


if __name__ == "__main__":
    unittest.main()
