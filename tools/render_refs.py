# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.65.2", "pyyaml>=6", "pillow>=10"]
# ///
"""Make the example's stand-in "photos": renders of the example model from each ref's camera.

    uv run tools/render_refs.py http://localhost:8000/        # with `make serve` running

The example house is made up, so it has no photographs. Every entry of model/refs/*.yaml with a
`render:` key ({query, height}) is rendered in the viewer from the camera the entry gives (at,
heading, pitch, focal35 on `width`) and saved to its `file`, with a caption in the picture
saying what it is. A real project never runs this: its `file`s are photos and their cameras
come from tools/solve_camera.py. Run it again after the example model changes, then rebuild.
"""
import base64
import io
import math
import sys
from pathlib import Path

import yaml
from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
CAPTION = "Render of the example model, standing in for a photo"

SHOOT = """async ({at, heading, pitch, vfov, w, h}) => {
  const v = window.viewer, cam = v.camera, r = Math.PI / 180;
  v.renderer.setAnimationLoop(null);
  v.refs?.hide(true);                                  // no photo pins in the picture
  cam.clearViewOffset(); cam.aspect = w / h; cam.fov = vfov; cam.updateProjectionMatrix();
  v.renderer.setPixelRatio(1); v.renderer.setSize(w, h);
  // the model's (x, y, z) is (x, z, -y) in the viewer; heading is clockwise from +y
  cam.position.set(at[0], at[2], -at[1]);
  cam.up.set(0, 1, 0);
  cam.lookAt(at[0] + Math.sin(heading * r) * Math.cos(pitch * r), at[2] + Math.sin(pitch * r), -at[1] - Math.cos(heading * r) * Math.cos(pitch * r));
  cam.updateMatrixWorld();
  v.renderer.render(v.scene, cam);
  return v.renderer.domElement.toDataURL('image/png');
}"""


def main(base):
    jobs = []
    for f in sorted((ROOT / "model/refs").glob("*.yaml")):
        doc = yaml.safe_load(f.read_text()) or []
        for e in doc if isinstance(doc, list) else doc.get("photos") or []:
            if e.get("render"):
                jobs.append(e)
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        for e in jobs:
            w, h = int(e["width"]), int(e["render"]["height"])
            fpx = e.get("fpx") or float(e["focal35"]) / 36.0 * w
            page = browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=1)
            page.goto(f"{base}?{e['render']['query']}")
            page.wait_for_function("window.viewer && document.body.classList.contains('ready')", timeout=90000)
            url = page.evaluate(SHOOT, {"at": e["at"], "heading": e["heading"], "pitch": e.get("pitch", 0),
                                        "vfov": math.degrees(2 * math.atan(h / 2 / fpx)), "w": w, "h": h})
            page.close()
            im = Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1]))).convert("RGB")
            d = ImageDraw.Draw(im, "RGBA")
            tw = d.textlength(CAPTION)
            d.rectangle((0, h - 22, tw + 16, h), fill=(20, 28, 30, 190))
            d.text((8, h - 17), CAPTION, fill=(255, 255, 255, 255))
            out = ROOT / e["file"]
            out.parent.mkdir(parents=True, exist_ok=True)
            im.save(out, "JPEG", quality=80, optimize=True)
            print(f"{out.relative_to(ROOT)}  {w}x{h}  {out.stat().st_size // 1024} KB")
        browser.close()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000/")
