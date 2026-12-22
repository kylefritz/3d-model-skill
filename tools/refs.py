# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "pillow>=10"]
# ///
"""Reference photos for the viewer: model/refs/*.yaml -> site/refs/ + the contract's `photos`.

    uv run tools/refs.py                    # make the web copies and print the list
    uv run tools/refs.py --check            # only say what would be listed and what is refused
    uv run tools/refs.py --private-photos   # also the files marked private: only for a site behind sign-in

Each part of the model records the photos a camera was solved for in model/refs/<part>.yaml
(docs/photos.md has the format and the solve). This merges the files, makes a web copy of each
photo (long side 1600 px, JPEG, and a 240 px thumbnail; EXIF is dropped, so no GPS or device
data leaves the machine) and returns the list model/build.py writes into controls.json.

What is never served, whatever a refs file says:
  - an entry marked `people: true` (a photo that shows people is not a reference photo);
  - an id on any file's `never:` list;
  - a photo marked `private: true`, on its own entry or for its whole file, unless the build was asked for them
    (--private-photos, or build.py --private-photos). Private photos belong only on a site
    that is served behind sign-in; the default build is the one a public host gets.

site/refs/ is build output (gitignored), rebuilt from the sources every time.
"""
from __future__ import annotations

import math
import re
import sys
from pathlib import Path

import yaml
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[1]
REFS = ROOT / "model" / "refs"
OUT = ROOT / "site" / "refs"
LONG_SIDE, THUMB, QUALITY = 1600, 240, 82


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", str(s).lower()).strip("-")


def number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def entries(refs: Path = REFS, root: Path = ROOT, private=False):
    """Every servable entry of refs/*.yaml with the file it came from; refused and broken ones
    are dropped, each with a note saying why."""
    files, never, notes = [], {}, []
    for f in sorted(refs.glob("*.yaml")):
        try:
            doc = yaml.safe_load(f.read_text()) or []
        except yaml.YAMLError as e:
            notes.append(f"{f.name}: not readable ({e.__class__.__name__}); skipped")
            continue
        rows = doc if isinstance(doc, list) else (doc.get("photos") or [])
        meta = doc if isinstance(doc, dict) else {}
        for pid in meta.get("never") or []:
            never[slug(pid)] = f.name
        files.append((f, rows, bool(meta.get("private"))))

    # a photo marked private on its own entry is private in every file that lists it, by id or by picture
    marked = set()
    for _, rows, _ in files:
        for r in rows:
            if isinstance(r, dict) and r.get("private"):
                marked |= {slug(str(r["id"]))} if r.get("id") else set()
                marked |= {(root / str(r["file"])).resolve()} if r.get("file") else set()

    seen, out = {}, []
    for f, rows, file_private in files:
        for r in rows:
            if not isinstance(r, dict) or not r.get("id") or not r.get("file"):
                notes.append(f"{f.name}: an entry without id or file; skipped")
                continue
            pid, src = str(r["id"]), (root / str(r["file"])).resolve()
            key = slug(pid)
            is_private = file_private or key in marked or src in marked
            if r.get("people"):
                notes.append(f"{f.name}: {pid} shows people; refused")
                continue
            if key in never or slug(src.stem) in never:
                notes.append(f"{f.name}: {pid} is on the never-serve list ({never.get(key) or never[slug(src.stem)]}); refused")
                continue
            if is_private and not private:
                notes.append(f"{f.name}: {pid} is private; left out (build with --private-photos only for a site behind sign-in)")
                continue
            if root.resolve() not in src.parents:
                notes.append(f"{f.name}: {pid}: {r['file']} is outside the project; skipped")
                continue
            if not src.exists():
                notes.append(f"{f.name}: {pid}: {r['file']} is missing; skipped")
                continue
            at = r.get("at")
            if not (isinstance(at, list) and len(at) == 3 and all(number(v) for v in at)) or not number(r.get("heading")):
                notes.append(f"{f.name}: {pid}: needs at [x, y, z] and heading; skipped")
                continue
            r = {**r, "_src": src, "_part": f.stem, "_private": is_private}
            if key in seen:     # two parts solved the same photo: the tighter fit wins
                old = seen[key]
                better = (r.get("fit_px") or 1e9) < (old.get("fit_px") or 1e9)
                notes.append(f"{pid}: in both {old['_part']}.yaml and {f.stem}.yaml; using {(f.stem if better else old['_part'])}.yaml")
                if better:
                    out[out.index(old)] = r
                    seen[key] = r
                continue
            seen[key] = r
            out.append(r)
    return out, notes


def web_copy(src: Path, key: str, out: Path = OUT):
    """<out>/<key>.jpg and <key>_t.jpg, rebuilt when the source is newer. Returns (w, h) of the source as shown."""
    out.mkdir(parents=True, exist_ok=True)
    big, small = out / f"{key}.jpg", out / f"{key}_t.jpg"
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)
        size = im.size
        if not (big.exists() and small.exists() and big.stat().st_mtime >= src.stat().st_mtime):
            im = im.convert("RGB")
            im.thumbnail((LONG_SIDE, LONG_SIDE), Image.LANCZOS)
            im.save(big, "JPEG", quality=QUALITY, optimize=True)      # a fresh file: no EXIF carried over
            th = im.copy()
            th.thumbnail((THUMB, THUMB), Image.LANCZOS)
            th.save(small, "JPEG", quality=78, optimize=True)
    return size


def photos(write=True, private=False, refs: Path = REFS, root: Path = ROOT, out_dir: Path = OUT):
    """The contract's `photos` list. Makes the web copies and removes ones no longer listed."""
    rows, notes = entries(refs, root, private)
    out, keep = [], set()
    for r in rows:
        key = slug(r["id"])
        if write:
            w, h = web_copy(r["_src"], key, out_dir)
        else:
            with Image.open(r["_src"]) as im:
                w, h = ImageOps.exif_transpose(im).size
        # the solve's focal length is in pixels on `width`; the vertical angle follows from the picture's shape
        ref_w = float(r.get("width") or w)
        fpx = r.get("fpx") or (float(r["focal35"]) / 36.0 * ref_w if r.get("focal35") else None)
        if not fpx:
            notes.append(f"{r['id']}: no fpx or focal35; assuming a 26 mm lens")
            fpx = 26 / 36.0 * ref_w
        vfov = math.degrees(2 * math.atan((ref_w * h / w) / 2 / float(fpx)))
        keep |= {f"{key}.jpg", f"{key}_t.jpg"}
        rel = out_dir.relative_to(root / "site").as_posix()
        out.append({
            "id": str(r["id"]), "era": str(r.get("era") or "existing"), "title": str(r.get("title") or r["id"]),
            "source": str(r.get("source") or ""), "part": r["_part"], "room": r.get("room"),
            "at": [round(float(v), 2) for v in r["at"]], "heading": round(float(r["heading"]), 2),
            "pitch": round(float(r.get("pitch") or 0), 2), "roll": round(float(r.get("roll") or 0), 2),
            "vfov": round(vfov, 2), "aspect": round(w / h, 4),
            "fit_px": r.get("fit_px"), "weak": bool(r.get("weak")), "note": str(r.get("note") or ""),
            **({"private": True} if r["_private"] else {}),
            "img": f"{rel}/{key}.jpg", "thumb": f"{rel}/{key}_t.jpg",
        })
    if write and out_dir.exists():
        for f in out_dir.glob("*.jpg"):
            if f.name not in keep:
                f.unlink()      # a photo taken off the list stops being served at the next deploy
    if any(p.get("private") for p in out):
        notes.append(f"{sum(1 for p in out if p.get('private'))} PRIVATE photos are in {out_dir.relative_to(root)}: serve this build only behind sign-in")
    return out, notes


if __name__ == "__main__":
    got, notes = photos(write="--check" not in sys.argv, private="--private-photos" in sys.argv)
    for n in notes:
        print("  note:", n)
    for p in got:
        print(f"  {p['id']:<24} {p['era']:<9} {p['part']:<10} vfov {p['vfov']:5.1f}  fit {p['fit_px'] if p['fit_px'] is not None else '?':>4} px"
              f"{'  weak' if p['weak'] else ''}  {p['title']}")
    print(f"{len(got)} reference photos")
