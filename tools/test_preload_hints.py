"""python3 tools/test_preload_hints.py: the hints name every module a page imports, and nothing it doesn't."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools/preload_hints.py"
sys.path.insert(0, str(ROOT / "tools"))
import preload_hints as P  # noqa: E402

PAGE = """<!doctype html>
<html><head>
<link rel="stylesheet" href="style.css">
<script type="importmap">{"imports":{"three":"./vendor/three.module.js","addons/":"./vendor/addons/"}}</script>
</head><body>
<script type="module" src="app.js?v=7"></script>
</body></html>
"""
FILES = {
    "app.js": """import * as THREE from 'three';
import {GLTFLoader} from './vendor/GLTFLoader.js';
import{walk}from"./parts/walk.js";
import './parts/side-effect.js';
import {Sky} from 'addons/Sky.js';
// import {old} from './parts/commented-out.js';
/* import './parts/block-comment.js'; */
const later = () => import('./parts/later.js');
const text = "import x from './parts/in-a-string.js'";
import {far} from 'https://example.com/far.js';
""",
    "vendor/three.module.js": "export * from './three.core.js';\nexport const WebGLRenderer = 1;\n",
    "vendor/three.core.js": "export const REVISION = '1';\n",
    "vendor/GLTFLoader.js": "import {merge} from './BufferGeometryUtils.js';\nimport {Loader} from 'three';\n",
    "vendor/BufferGeometryUtils.js": "import {BufferGeometry} from 'three';\n",
    "vendor/addons/Sky.js": "export const Sky = 1;\n",
    "parts/walk.js": "import {tap} from './tap.js';\nexport const walk = 1;\n",
    "parts/tap.js": "export const tap = 1;\n",
    "parts/side-effect.js": "",
    "parts/later.js": "import './later-dep.js';\n",
    "parts/later-dep.js": "",
    "parts/commented-out.js": "",
    "parts/block-comment.js": "",
    "parts/in-a-string.js": "",
    "model/house.glb": "glTF",
}


class Hints(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        for name, text in FILES.items():
            (self.dir / name).parent.mkdir(parents=True, exist_ok=True)
            (self.dir / name).write_text(text)
        self.page = self.dir / "index.html"
        self.page.write_text(PAGE)

    def run_tool(self, *args):
        return subprocess.run([sys.executable, "-B", str(TOOL), str(self.page), *args], capture_output=True, text=True)

    def hinted(self):
        return P.modules(self.page, self.page.read_text())

    def test_every_module_however_deep(self):
        self.assertEqual(self.hinted(), [
            "vendor/three.module.js", "vendor/GLTFLoader.js", "parts/walk.js", "parts/side-effect.js", "vendor/addons/Sky.js",
            "vendor/three.core.js", "vendor/BufferGeometryUtils.js", "parts/tap.js"])

    def test_not_the_page_s_own_script(self):
        self.assertFalse(any(m.startswith("app.js") for m in self.hinted()))

    def test_not_what_loads_later_or_is_only_mentioned(self):
        for name in ("later.js", "later-dep.js", "commented-out.js", "block-comment.js", "in-a-string.js", "far.js"):
            self.assertFalse(any(name in m for m in self.hinted()), name)

    def test_a_missing_import_is_left_out(self):
        (self.dir / "parts/tap.js").unlink()
        self.assertNotIn("parts/tap.js", self.hinted())

    def test_written_after_the_import_map_and_once(self):
        self.assertEqual(self.run_tool("--fetch", "model/house.glb").returncode, 0)
        html = self.page.read_text()
        self.assertLess(html.index('type="importmap"'), html.index("preload:start"))
        self.assertLess(html.index("preload:end"), html.index("</head>"))
        self.assertIn('<link rel="preload" href="model/house.glb" as="fetch" crossorigin>', html)
        self.assertEqual(self.run_tool("--fetch", "model/house.glb").returncode, 0)
        self.assertEqual(self.page.read_text(), html)
        self.assertEqual(html.count("preload:start"), 1)
        self.assertEqual(html.replace(P.block(self.page, PAGE, ["model/house.glb"]), ""), PAGE)

    def test_check_fails_when_an_import_is_added(self):
        self.run_tool()
        self.assertEqual(self.run_tool("--check").returncode, 0)
        before = self.page.read_text()
        (self.dir / "parts/walk.js").write_text("import './side-effect.js';\nimport './new.js';\n")
        (self.dir / "parts/new.js").write_text("")
        r = self.run_tool("--check")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("out of date", r.stderr)
        self.assertEqual(self.page.read_text(), before)

    def test_a_fetch_file_must_exist(self):
        r = self.run_tool("--fetch", "model/gone.glb")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("gone.glb", r.stderr)

    def test_check_needs_no_built_files(self):
        # so it can run before the build, which would rewrite the list and hide that the committed one was old
        (self.dir / "stats.json").write_text("{}")
        self.assertEqual(self.run_tool("--fetch", "stats.json").returncode, 0)
        (self.dir / "stats.json").unlink()
        self.assertEqual(self.run_tool("--check", "--fetch", "stats.json").returncode, 0)
        r = self.run_tool("--check", "--fetch", "stats.json", "--fetch", "model/gone.glb")
        self.assertIn("out of date", r.stderr)

    def test_a_module_preloaded_before_the_import_map_is_refused(self):
        self.page.write_text(PAGE.replace('<link rel="stylesheet"', '<link rel="modulepreload" href="app.js">\n<link rel="stylesheet"'))
        r = self.run_tool()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("before its import map", r.stderr)

    def test_no_import_map(self):
        self.page.write_text(PAGE.replace('<script type="importmap">{"imports":{"three":"./vendor/three.module.js","addons/":"./vendor/addons/"}}</script>\n', ""))
        (self.dir / "app.js").write_text("import './parts/walk.js';\n")
        self.assertEqual(self.run_tool().returncode, 0)
        html = self.page.read_text()
        self.assertIn('<link rel="modulepreload" href="parts/walk.js">', html)
        self.assertLess(html.index("preload:end"), html.index("</head>"))

    def test_the_example_s_own_page_is_current(self):
        r = subprocess.run([sys.executable, "-B", str(TOOL), str(ROOT / "site/index.html"), "--check", *EXAMPLE], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


# what the Makefile passes for the example's page: the three files app.js asks for on every visit
EXAMPLE = ["--fetch", "controls.json", "--fetch", "stats.json", "--fetch", "model/house.glb"]

if __name__ == "__main__":
    unittest.main()
