# /// script
# requires-python = ">=3.11"
# dependencies = ["trimesh>=4.4", "numpy>=1.26", "scipy>=1.11", "shapely>=2.0", "pyyaml>=6", "reportlab>=4.2", "ezdxf>=1.3", "pypdfium2>=4.30"]
# ///
"""A drawing set from a model: plans, elevations, sections, roof, site, schedules, cover. No Blender.

    uv run tools/drawing_set.py model/sheets.yaml                 # build: SVG, PDF and DXF per sheet, one PDF of all
    uv run tools/drawing_set.py model/sheets.yaml --check         # is the set current, complete, readable and true
    uv run tools/drawing_set.py model/sheets.yaml --png out/look  # every sheet as a picture, full page and phone size

It reads the building as data (diagram.json, docs/diagrams.md) and the solids the viewer shows (the GLBs), and
draws from those two and nothing else. docs/drawings.md says how to write a sheets file and which sheets a
model must have. To use it in another repo, copy tools/drawing_set.py and tools/drawset/.
"""

from __future__ import annotations

import datetime
import hashlib
import html
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from drawset import paper  # noqa: E402
from drawset.compose import Project, build  # noqa: E402


def sources(P: Project) -> list[Path]:
    """Every file a sheet depends on: the sheets file, the data, the GLBs, the project's own sources, this tool."""
    files = {P.path, P.data, Path(__file__).resolve(), *Path(paper.__file__).resolve().parent.glob("*.py"), *Path(paper.__file__).resolve().parent.glob("fonts/*.ttf")}
    files -= {f for f in files if f.name == "check.py"}      # a checker isn't an input
    for st in P.states.values():
        files |= {(P.root / g).resolve() for g in st["glbs"]}
    if P.cfg.get("lot", {}).get("file"):
        files.add((P.root / P.cfg["lot"]["file"]).resolve())
    for pat in P.cfg.get("sources", []):
        files |= {f.resolve() for f in P.root.glob(pat)}
    return sorted(files)


def fingerprint(P: Project) -> str:
    """The sha256 of all of that. Printed on every sheet; --check compares it, so a model change that did not
    redraw the set fails instead of leaving an old size on a contractor's desk."""
    h = hashlib.sha256()
    for f in sources(P):
        if not f.is_file():
            raise SystemExit(f"drawing set: {f} is missing. Build the model and its data first")
        h.update(f.name.encode() + b"\0" + hashlib.sha256(f.read_bytes()).digest())
    return h.hexdigest()


def today() -> str:
    """The day it was built, never a typed date. SOURCE_DATE_EPOCH makes a build repeatable."""
    e = os.environ.get("SOURCE_DATE_EPOCH")
    d = datetime.datetime.fromtimestamp(int(e), datetime.timezone.utc) if e else datetime.datetime.now()
    return d.strftime("%Y-%m-%d")


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def out_dir(P):
    return P.root / P.cfg.get("out", "site/drawings/set")


def make(path):
    P = Project(path)
    meta = {"built": today(), "source": fingerprint(P)}
    out = out_dir(P)
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob("*"):
        if f.suffix in (".svg", ".pdf", ".dxf", ".html", ".json"):
            f.unlink()
    sheets = build(P, meta)
    name = P.cfg["project"]["slug"]
    title = P.cfg["project"]["title"]
    listing = []
    for s, c in zip(sheets, P.cfg["sheets"]):
        base = f"{s.number}-{slug(s.title)}"
        (out / f"{base}.svg").write_text(paper.svg(s))
        paper.pdf([s], out / f"{base}.pdf", f"{title} {s.number} {s.title}", f"source {meta['source']}", meta["built"])
        paper.dxf(s, out / f"{base}.dxf", f"{s.number} built {meta['built']} from source {meta['source']}")
        listing.append({"number": s.number, "title": s.title, "kind": c["kind"], "state": s.facts["state"], "size": s.size_name, "file": base, "brief": c.get("brief", ""),
                        "dims": sorted({round(float(it.meta["value"]), 3) for it in s.items if it.meta.get("role") == "dim"}),
                        "views": [{"id": v.id, "title": v.title, "kind": v.kind, "scale": v.scale, "k": v.k,  "box": [round(b, 2) for b in v.box], **v.facts} for v in s.views.values()],
                        "sha256": {e: hashlib.sha256((out / f"{base}.{e}").read_bytes()).hexdigest() for e in ("svg", "pdf", "dxf")}})
    paper.pdf(sheets, out / f"{name}-drawings.pdf", f"{title}: drawing set", f"source {meta['source']}", meta["built"])
    (out / "sheets.json").write_text(json.dumps({"title": title, "slug": name, "profile": P.cfg.get("profile", "existing-record"), "built": meta["built"], "source_sha256": meta["source"],
                                                 "pdf": f"{name}-drawings.pdf", "pdf_sha256": hashlib.sha256((out / f"{name}-drawings.pdf").read_bytes()).hexdigest(), "sheets": listing}, indent=1) + "\n")
    (out / "index.html").write_text(index_page(P, listing, meta, name))
    for i, (s, l) in enumerate(zip(sheets, listing)):
        (out / f"{l['file']}.html").write_text(sheet_page(P, s, l, listing, i, meta))
    print(f"wrote {len(sheets)} sheets to {out.relative_to(P.root)}/: SVG, PDF and DXF each, {name}-drawings.pdf, source {meta['source'][:12]}")


# ---------------------------------------------------------------- pages to read them on

CSS = """
:root{--ink:#1f2a2e;--muted:#5d6b70;--line:#d9dcd6;--accent:#2f5d62;--paper:#f6f4ef}
*{box-sizing:border-box} body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.5 system-ui,-apple-system,sans-serif}
main{max-width:1180px;margin:0 auto;padding:18px 16px 70px} h1{font:600 26px/1.2 Georgia,serif;margin:10px 0 6px} h2{font-size:17px;margin:26px 0 6px}
a{color:var(--accent)} p{max-width:760px;margin:6px 0} .muted{color:var(--muted);font-size:14px} .warn{background:#fff6e5;border:1px solid #f0d9a8;border-radius:8px;padding:10px 12px;font-size:15px}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:14px;margin:16px 0;padding:0;list-style:none}
.cards li{background:#fff;border:1px solid var(--line);border-radius:12px;overflow:hidden} .cards img{display:block;width:100%;height:auto;border-bottom:1px solid var(--line)}
.cards div{padding:10px 12px} .cards b{display:block} .files a{display:inline-block;padding:9px 14px 9px 0;font-size:15px}
.nav{display:flex;flex-wrap:wrap;gap:2px 16px} .nav a{padding:10px 0}
.full{display:block;border:1px solid var(--line);background:#fff} .full img{display:block;width:100%;height:auto}
.scroll{overflow:auto;-webkit-overflow-scrolling:touch;background:#fff;border:1px solid var(--line);border-radius:6px;max-height:88vh}
.crop{position:relative;overflow:hidden} .crop img{position:absolute;max-width:none}
"""


def page(title, body):
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{html.escape(title)}</title><style>{CSS}</style></head><body><main>{body}</main></body></html>\n")


def warning(P):
    from drawset.compose import STATUS
    return f'<p class="warn"><b>{html.escape(P.cfg.get("status", STATUS))}</b> Sizes marked ± are estimates.</p>'


def index_page(P, listing, meta, name):
    back = "".join(f'<a href="{html.escape(l["href"])}">{html.escape(l["text"])}</a>' for l in P.cfg.get("links", []))
    cards = "".join(
        f'<li><a href="{l["file"]}.html"><img src="{l["file"]}.svg" alt="{html.escape(l["number"] + " " + l["title"])}" loading="lazy"></a><div><b>{l["number"]} {html.escape(l["title"])}</b>'
        f'<span class="muted">{html.escape(l["brief"])}</span><div class="files"><a href="{l["file"]}.pdf">PDF</a><a href="{l["file"]}.svg">SVG</a><a href="{l["file"]}.dxf">DXF</a></div></div></li>' for l in listing)
    s = listing[0]["size"]
    return page(f"{P.cfg['project']['title']}: drawings", f'<nav class="nav">{back}</nav><h1>{html.escape(P.cfg["project"]["title"])}: drawings</h1><p>{html.escape(P.cfg["project"].get("about", ""))}</p>{warning(P)}'
                f'<p><a href="{name}-drawings.pdf"><b>The whole set, one PDF</b></a> ({len(listing)} sheets, {s}, {paper.SIZES[s][0]:g} x {paper.SIZES[s][1]:g} in; print at 100 % for true scale)</p>'
                f'<p class="muted">Built {meta["built"]} from source {meta["source"][:12]}. The DXF is full size in inches, on named layers, with the sheet as a layout.</p><ul class="cards">{cards}</ul>')


def sheet_page(P, s, l, listing, i, meta):
    """The sheet whole, then each drawing on it at a size a phone can read, scrolling in its own box."""
    PX = 1.3        # screen px per point: 8 pt lettering reads at 10 px
    links = ['<a href="./">All sheets</a>'] + [f'<a href="{listing[j]["file"]}.html">{t} {listing[j]["number"]}</a>' for j, t in ((i - 1, "Previous:"), (i + 1, "Next:")) if 0 <= j < len(listing)]
    parts = [("Title strip: notes, key, how sure", (s.w - 36 - 3.05 * 72, 36, s.w - 36, s.h - 36))]
    parts = [(f"{v.title} ({v.scale})", v.box) for v in s.views.values()] + ([("Tables", (36, 36, s.w - 36 - 3.05 * 72, s.h - 36))] if l["kind"] in ("cover", "schedule") else []) + parts
    crops = "".join(
        f'<h2>{html.escape(t)}</h2><div class="scroll"><div class="crop" style="width:{(b[2] - b[0]) * PX:.0f}px;height:{(b[3] - b[1]) * PX:.0f}px">'
        f'<img src="{l["file"]}.svg" alt="{html.escape(t)}" loading="lazy" style="width:{s.w * PX:.0f}px;height:{s.h * PX:.0f}px;left:{-b[0] * PX:.0f}px;top:{-(s.h - b[3]) * PX:.0f}px"></div></div>' for t, b in parts)
    return page(f"{l['number']} {l['title']}", f'<nav class="nav">{"".join(links)}</nav><h1>{l["number"]} {html.escape(l["title"])}</h1><p>{html.escape(l["brief"])}</p>{warning(P)}'
                f'<div class="files"><a href="{l["file"]}.pdf">PDF to print</a><a href="{l["file"]}.svg">SVG</a><a href="{l["file"]}.dxf">DXF</a></div>'
                f'<a class="full" href="{l["file"]}.svg"><img src="{l["file"]}.svg" alt="The whole sheet"></a><p class="muted">Tap the sheet for the full-size drawing. Built {meta["built"]} from source {meta["source"][:12]}.</p>{crops}')


def png(path, out):
    """Each sheet as a picture to look at: the full page, and every page of the site at phone width needs a browser."""
    import pypdfium2
    P = Project(path)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    man = json.loads((out_dir(P) / "sheets.json").read_text())
    doc = pypdfium2.PdfDocument(out_dir(P) / man["pdf"])
    for i, l in enumerate(man["sheets"]):
        img = doc[i].render(scale=100 / 72).to_pil()
        img.save(out / f"{l['number']}.png")
        for v in l["views"]:
            x0, y0, x1, y1 = v["box"]
            big = doc[i].render(scale=2, crop=(x0, y0, img.width * 72 / 100 - x1, img.height * 72 / 100 - y1)).to_pil()
            big.save(out / f"{v['id']}.png")
    print(f"wrote {len(man['sheets'])} sheets to {out}/")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        raise SystemExit(__doc__)
    if "--check" in sys.argv:
        from drawset.check import run
        problems, done = run(Project(args[0]), out_dir(Project(args[0])), fingerprint(Project(args[0])))
        for p in problems:
            print("FAIL", p)
        print(f"{len(problems)} problems in the drawing set" if problems else f"ok   {done}")
        sys.exit(1 if problems else 0)
    if "--png" in sys.argv:
        return png(args[0], sys.argv[sys.argv.index("--png") + 1])
    make(args[0])


if __name__ == "__main__":
    main()
