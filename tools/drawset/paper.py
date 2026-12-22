"""One sheet of paper, written three ways: SVG to read, PDF at true scale to print, DXF in real units to edit.

A sheet is a display list in paper points (72 to the inch), origin at the bottom left, y up. Everything
drawn names a STYLE, and a style is the only place that says a layer, a line weight, a colour and a dash
pattern. That is what keeps a line meaning one thing: "removed" is the only red dash, "estimated" the only
blue one, and each sheet prints the key for the styles it used.

A View is a drawing on the sheet: it carries the scale, so a point in real inches lands on the paper and
back again for the DXF, where every view is full size in model space and the sheet is a paper-space layout
with a scaled viewport onto it.
"""

from __future__ import annotations

import calendar
import html
import math
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from reportlab.pdfbase.pdfmetrics import registerFont, stringWidth
from reportlab.pdfbase.ttfonts import TTFont
from shapely.geometry import LineString, MultiPolygon, Polygon
from shapely.ops import unary_union

PT = 72.0

# Named sheets, width x height in inches, landscape. The PDF page is exactly this size.
SIZES = {
    "ANSI A": (11, 8.5), "ANSI B": (17, 11), "ANSI C": (22, 17), "ANSI D": (34, 22),
    "ARCH A": (12, 9), "ARCH B": (18, 12), "ARCH C": (24, 18), "ARCH D": (36, 24),
    "ISO A4": (11.693, 8.268), "ISO A3": (16.535, 11.693), "ISO A2": (23.386, 16.535), "ISO A1": (33.110, 23.386),
}

# Printed scale -> real inches per paper inch. The text in the title is parsed back by the check.
SCALES = {
    "1/32\" = 1'-0\"": 384, "1/16\" = 1'-0\"": 192, "3/32\" = 1'-0\"": 128, "1/8\" = 1'-0\"": 96, "3/16\" = 1'-0\"": 64,
    "1/4\" = 1'-0\"": 48, "3/8\" = 1'-0\"": 32, "1/2\" = 1'-0\"": 24, "3/4\" = 1'-0\"": 16, "1\" = 1'-0\"": 12,
    "1 1/2\" = 1'-0\"": 8, "3\" = 1'-0\"": 4, "1\" = 10'": 120, "1\" = 20'": 240, "1\" = 30'": 360, "1\" = 40'": 480, "1\" = 60'": 720,
}

MIN_TEXT = 8.0   # points on paper. Below this a half-size print can't be read


@dataclass(frozen=True)
class Style:
    layer: str            # CAD layer (discipline-major-minor, after the US National CAD Standard)
    weight: float = 0.18  # mm
    color: str = "#1a1a1a"
    dash: tuple = ()      # paper points on, off, ...
    fill: str | None = None
    key: str | None = None   # what it means, printed in the sheet's key when used


INK, GREY, EST, GONE, SOFT = "#1a1a1a", "#7a7f82", "#1f5fa8", "#c0281c", "#b9bdbf"

STYLES = {
    # cut and seen
    "cut": Style("A-WALL-CUT", 0.50, key="cut by the drawing"),
    "cut-fine": Style("A-DETL-CUT", 0.25),
    "profile": Style("A-ELEV-OTLN", 0.35),
    "object": Style("A-ELEV-OBJT", 0.18),
    "fine": Style("A-ELEV-FINE", 0.13, "#4c5255"),
    "beyond": Style("A-SECT-MBND", 0.13, GREY, key="beyond the cut"),
    "pattern": Style("A-ELEV-PATT", 0.05, SOFT),
    "grade": Style("C-TOPO-GRND", 0.70, key="ground"),
    "glass": Style("A-GLAZ", 0.0, INK, fill="#dfeaf0"),
    # poche: what the cut goes through
    "poche": Style("A-WALL-PATT", 0.0, INK, fill="#9da2a4", key="existing, cut"),
    "poche-new": Style("A-WALL-NEWW", 0.0, INK, fill="#1a1a1a", key="new, cut"),
    "poche-light": Style("A-FLOR-PATT", 0.0, INK, fill="#dcdedd"),
    "poche-est": Style("X-ESTIMATE-PATT", 0.0, EST, fill="#cbdaea", key="estimated, cut"),
    "new-face": Style("A-ELEV-NEWW", 0.0, INK, fill="#f6e3a1", key="new work, seen"),
    "earth": Style("C-TOPO-PATT", 0.05, GREY),
    "new-edge": Style("A-WALL-NEWW-OTLN", 0.50),
    # state: one look, one meaning
    "est": Style("X-ESTIMATE", 0.25, EST, (5, 2.5), key="estimated, not measured (sizes marked ±)"),
    "est-fine": Style("X-ESTIMATE-FINE", 0.13, EST, (3, 1.6), key="estimated, not measured (sizes marked ±)"),
    "gone": Style("A-DEMO", 0.35, GONE, (9, 3), key="existing, to be removed"),
    "gone-hatch": Style("A-DEMO-PATT", 0.09, GONE),
    "overhead": Style("A-OVHD", 0.13, GREY, (7, 2, 1, 2), key="overhead, or hidden below"),
    "swing": Style("A-DOOR-SWNG", 0.18),
    "leaf": Style("A-DOOR", 0.35),
    "furniture": Style("I-FURN", 0.09, GREY),
    # annotation
    "dim": Style("A-ANNO-DIMS", 0.13),
    "dim-tick": Style("A-ANNO-DIMS", 0.35),
    "text": Style("A-ANNO-TEXT", 0.13),
    "leader": Style("A-ANNO-NOTE", 0.13),
    "tag": Style("A-ANNO-SYMB", 0.18, fill="#ffffff"),
    "tag-solid": Style("A-ANNO-SYMB", 0.18, fill=INK),
    "level": Style("A-ANNO-LEVL", 0.09, GREY, (10, 2, 2, 2), key="height carried across to the building"),
    "section-mark": Style("A-ANNO-SECT", 0.35, INK, (14, 3, 3, 3), key="where a section is cut; the arrow looks"),
    "lot": Style("C-PROP-ESTM", 0.35, EST, (16, 3, 3, 3, 3, 3), key="lot line, estimated: not a survey"),
    "lot-survey": Style("C-PROP", 0.35, INK, (16, 3, 3, 3, 3, 3), key="lot line, from the survey named on the sheet"),
    "context": Style("C-BLDG-CONT", 0.09, GREY, fill="#f1f2f1", key="neighbours and street, for context"),
    "frame": Style("G-ANNO-TTLB", 0.70),
    "rule": Style("G-ANNO-TTLB", 0.18),
    "rule-light": Style("G-ANNO-TTLB", 0.05, SOFT),
}

# Liberation Sans is as wide as Helvetica and Arial, letter by letter, so the SVG in a browser and the PDF match; and
# its licence lets the PDF carry it, so bold and italic print the same on a machine that has none of the three.
FONTS = {(False, False): "Regular", (True, False): "Bold", (False, True): "Italic", (True, True): "BoldItalic"}
for _face in FONTS.values():
    registerFont(TTFont(_face, str(Path(__file__).resolve().parent / f"fonts/LiberationSans-{_face}.ttf")))


def width(s: str, size: float, bold=False, italic=False) -> float:
    return stringWidth(s, FONTS[(bool(bold), bool(italic))], size)


def wrap(s: str, size: float, room: float, bold=False, italic=False) -> list[str]:
    out, line = [], ""
    for word in str(s).split():
        t = f"{line} {word}".strip()
        if line and width(t, size, bold, italic) > room:
            out.append(line)
            line = word
        else:
            line = t
    return out + [line] if line else out


@dataclass
class Item:
    kind: str                 # path | text | circle | arc
    style: str
    data: dict
    view: str | None = None
    meta: dict = field(default_factory=dict)


@dataclass
class View:
    """A drawing on the sheet. `k` is real inches per paper inch; (u0, v0) in real inches sits at
    (x0, y0) on the paper, in points."""
    id: str
    title: str
    scale: str
    k: float
    u0: float
    v0: float
    x0: float
    y0: float
    box: tuple = ()           # the paper this drawing owns (x0, y0, x1, y1), points
    kind: str = "plan"
    facts: dict = field(default_factory=dict)

    def p(self, u, v):
        return self.x0 + (u - self.u0) * PT / self.k, self.y0 + (v - self.v0) * PT / self.k

    def inv(self, x, y):
        return self.u0 + (x - self.x0) * self.k / PT, self.v0 + (y - self.y0) * self.k / PT


class Sheet:
    def __init__(self, number, title, size):
        self.number, self.title, self.size_name = number, title, size
        w, h = SIZES[size]
        self.w, self.h = w * PT, h * PT
        self.items: list[Item] = []
        self.views: dict[str, View] = {}
        self.used: set[str] = set()
        self._view: str | None = None
        self.facts: dict = {}

    # -------------------------------------------------------- drawing, in paper points

    def add(self, kind, style, meta=None, **data):
        if style not in STYLES:
            raise KeyError(f"no style {style!r}: add it to paper.STYLES with a layer and a meaning")
        self.used.add(style)
        self.items.append(Item(kind, style, data, self._view, meta or {}))

    def path(self, pts, style="object", close=False, holes=(), **meta):
        pts = [(float(x), float(y)) for x, y in pts]
        if len(pts) > 1:
            self.add("path", style, meta, pts=pts, close=close, holes=[[(float(x), float(y)) for x, y in h] for h in holes])

    def line(self, a, b, style="object", **meta):
        self.path([a, b], style, **meta)

    def rect(self, x0, y0, x1, y1, style="tag", **meta):
        self.path([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], style, close=True, **meta)

    def circle(self, c, r, style="tag", **meta):
        self.add("circle", style, meta, c=c, r=r)

    def arc(self, c, r, a0, a1, style="swing", **meta):
        """Counter-clockwise from a0 to a1, degrees."""
        self.add("arc", style, meta, c=c, r=r, a0=a0, a1=a1)

    def text(self, at, s, size=8.0, anchor="start", rot=0, bold=False, italic=False, color=INK, mask=False, **meta):
        """`mask` clears the paper behind the words, as CAD text masks do: for a tag or a figure set in a line."""
        s = str(s)
        if mask:
            self.path(text_box(at, s, size, anchor, rot, bold, italic, pad=1.2), "tag-mask", close=True)
        self.add("text", "text", meta, at=(float(at[0]), float(at[1])), s=s, size=float(size), anchor=anchor, rot=rot, bold=bold, italic=italic, color=color)

    def para(self, x, y, s, room, size=8.0, lead=1.28, bold=False, italic=False, color=INK):
        """Wrapped text from the top down. Returns the baseline the next paragraph can start at."""
        for ln in wrap(s, size, room, bold, italic):
            self.text((x, y), ln, size, bold=bold, italic=italic, color=color)
            y -= size * lead
        return y

    # -------------------------------------------------------- views

    def view(self, v: View):
        self.views[v.id] = v
        return _On(self, v.id)

    # -------------------------------------------------------- polygons and hatches

    def poly(self, geom, style, view: View | None = None, **meta):
        for g in polygons(geom):
            f = (lambda c: [view.p(*q[:2]) for q in c]) if view else (lambda c: list(c))
            self.path(f(g.exterior.coords[:-1]), style, close=True, holes=[f(r.coords[:-1]) for r in g.interiors], **meta)

    def hatch(self, geom, style, gap=5.0, angle=45, view: View | None = None):
        """Parallel lines clipped to a polygon, as lines, so all three files show the same thing."""
        for g in polygons(geom):
            if view:
                g = Polygon([view.p(*q[:2]) for q in g.exterior.coords], [[view.p(*q[:2]) for q in r.coords] for r in g.interiors])
            for a, b in hatch_lines(g, gap, angle):
                self.line(a, b, style, fill_line=True)


class _On:
    def __init__(self, sheet, vid):
        self.sheet, self.vid = sheet, vid

    def __enter__(self):
        self.was, self.sheet._view = self.sheet._view, self.vid
        return self.sheet.views[self.vid]

    def __exit__(self, *exc):
        self.sheet._view = self.was


STYLES["tag-mask"] = Style("A-ANNO-MASK", 0.0, "#ffffff", fill="#ffffff")


def polygons(geom):
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    return [g for g in getattr(geom, "geoms", []) for g in polygons(g)]


def hatch_lines(poly, gap, angle):
    poly = poly if poly.is_valid else poly.buffer(0)
    x0, y0, x1, y1 = poly.bounds
    c, r = ((x0 + x1) / 2, (y0 + y1) / 2), math.hypot(x1 - x0, y1 - y0) / 2 + gap
    dx, dy = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    # start the rows from the paper's corner, so two pieces side by side share one hatch
    base = -(c[0] * -dy + c[1] * dx)
    n0 = math.floor((-r - base) / gap)
    for i in range(n0, n0 + int(2 * r / gap) + 3):
        o = base + i * gap
        a = (c[0] - dy * o - dx * r, c[1] + dx * o - dy * r)
        b = (c[0] - dy * o + dx * r, c[1] + dx * o + dy * r)
        cut = poly.intersection(LineString([a, b]))
        for g in getattr(cut, "geoms", [cut]):
            if g.geom_type == "LineString" and g.length > 0.3:
                yield g.coords[0], g.coords[-1]


def text_box(at, s, size, anchor="start", rot=0, bold=False, italic=False, pad=0.0):
    """The ink box of a line of text: from the descender to the cap height."""
    w = width(s, size, bold, italic)
    x0 = {"start": 0, "middle": -w / 2, "end": -w}[anchor]
    c, n = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    deep = 0.20 if any(ch in "gjpqy,;()Q[]" for ch in s) else 0.0
    pts = [(x0 - pad, -deep * size - pad), (x0 + w + pad, -deep * size - pad), (x0 + w + pad, 0.72 * size + pad), (x0 - pad, 0.72 * size + pad)]
    return [(at[0] + x * c - y * n, at[1] + x * n + y * c) for x, y in pts]


def mm(w):
    return w * PT / 25.4


# ---------------------------------------------------------------- SVG

def svg(sheet: Sheet) -> str:
    """Points, one to one: the drawing prints at its true scale because the root carries its size in inches."""
    H = sheet.h
    f = lambda v: f"{v:.2f}".rstrip("0").rstrip(".")
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{f(sheet.w / PT)}in" height="{f(sheet.h / PT)}in" viewBox="0 0 {f(sheet.w)} {f(H)}" '
           f'data-sheet="{html.escape(sheet.number)}" data-size="{sheet.size_name}" role="img" aria-label="{html.escape(sheet.number + " " + sheet.title)}">',
           "<style>", "text{font-family:Helvetica,Arial,'Liberation Sans',sans-serif;white-space:pre}"]
    for name in sorted(sheet.used | {"tag-mask"}):
        s = STYLES[name]
        dash = f"stroke-dasharray:{' '.join(map(str, s.dash))};" if s.dash else ""
        stroke = f"stroke:{s.color};stroke-width:{f(mm(s.weight))};" if s.weight else "stroke:none;"
        out.append(f".{name}{{fill:{s.fill or 'none'};{stroke}{dash}stroke-linejoin:round}}")
    out += ["</style>", f'<rect width="{f(sheet.w)}" height="{f(H)}" fill="#fff"/>']
    for v in sheet.views.values():
        box = " ".join(f(b) for b in v.box)
        out.append(f'<metadata data-view="{html.escape(v.id)}" data-kind="{v.kind}" data-k="{v.k}" data-origin="{v.u0} {v.v0} {f(v.x0)} {f(v.y0)}" data-box="{box}" data-title="{html.escape(v.title)}" data-scale="{html.escape(v.scale)}"/>')
    d = lambda pts, close: "M" + "L".join(f"{f(x)} {f(H - y)}" for x, y in pts) + ("Z" if close else "")
    for it in sheet.items:
        q = it.data
        attr = f' data-v="{html.escape(it.view)}"' if it.view else ""
        attr += "".join(f' data-{k.replace("_", "-")}="{html.escape(str(v))}"' for k, v in it.meta.items())
        if it.kind == "path":
            dd = d(q["pts"], q["close"]) + "".join(d(h, True) for h in q["holes"])
            rule = ' fill-rule="evenodd"' if q["holes"] else ""
            out.append(f'<path class="{it.style}"{attr}{rule} d="{dd}"/>')
        elif it.kind == "circle":
            out.append(f'<circle class="{it.style}"{attr} cx="{f(q["c"][0])}" cy="{f(H - q["c"][1])}" r="{f(q["r"])}"/>')
        elif it.kind == "arc":
            a, b = (_on(q["c"], q["r"], q[k]) for k in ("a0", "a1"))
            big = 1 if (q["a1"] - q["a0"]) % 360 > 180 else 0
            out.append(f'<path class="{it.style}"{attr} d="M{f(a[0])} {f(H - a[1])}A{f(q["r"])} {f(q["r"])} 0 {big} 0 {f(b[0])} {f(H - b[1])}"/>')
        else:
            x, y = q["at"][0], H - q["at"][1]
            rot = f' transform="rotate({f(-q["rot"])} {f(x)} {f(y)})"' if q["rot"] else ""
            anc = f' text-anchor="{q["anchor"]}"' if q["anchor"] != "start" else ""
            face = (' font-weight="700"' if q["bold"] else "") + (' font-style="italic"' if q["italic"] else "")
            fill = f' fill="{q["color"]}"' if q["color"] != "#000" else ""
            out.append(f'<text{attr} x="{f(x)}" y="{f(y)}" font-size="{f(q["size"])}"{anc}{face}{fill}{rot}>{html.escape(q["s"])}</text>')
    return "\n".join(out) + "\n</svg>\n"


def _on(c, r, a):
    return c[0] + r * math.cos(math.radians(a)), c[1] + r * math.sin(math.radians(a))


# ---------------------------------------------------------------- PDF

def pdf(sheets: list[Sheet], path, title, subject="", built=None):
    """Every sheet on a page of its real size, one point to one point, so it prints to scale at 100 %. `built`:
    the date on the sheets, YYYY-MM-DD, which is also the file's: the same day and sources give the same file."""
    from reportlab.lib.colors import HexColor
    from reportlab.pdfgen import canvas
    was = os.environ.get("SOURCE_DATE_EPOCH")
    if built:
        os.environ["SOURCE_DATE_EPOCH"] = str(calendar.timegm(time.strptime(built, "%Y-%m-%d")) + 12 * 3600)      # noon UTC: the same day from Hawaii to Tokyo
    try:
        c = canvas.Canvas(str(path), pagesize=(sheets[0].w, sheets[0].h), invariant=1)
    finally:
        os.environ.pop("SOURCE_DATE_EPOCH", None)
        if was is not None:
            os.environ["SOURCE_DATE_EPOCH"] = was
    c.setTitle(title)
    c.setSubject(subject)
    c.setCreator("tools/drawing_set.py")
    c.setAuthor("")
    for sh in sheets:
        c.setPageSize((sh.w, sh.h))
        c.bookmarkPage(sh.number)
        c.addOutlineEntry(f"{sh.number}  {sh.title}", sh.number)
        c.setLineJoin(1)
        for it in sh.items:
            s, q = STYLES[it.style], it.data
            if it.kind == "text":
                c.setFillColor(HexColor(q["color"]))
                c.setFont(FONTS[(q["bold"], q["italic"])], q["size"])
                draw = {"start": c.drawString, "middle": c.drawCentredString, "end": c.drawRightString}[q["anchor"]]
                if q["rot"]:
                    c.saveState()
                    c.translate(*q["at"])
                    c.rotate(q["rot"])
                    draw(0, 0, q["s"])
                    c.restoreState()
                else:
                    draw(*q["at"], q["s"])
                continue
            c.setStrokeColor(HexColor(s.color))
            c.setLineWidth(mm(s.weight))
            c.setDash(*([list(s.dash)] if s.dash else [[]]))
            if s.fill:
                c.setFillColor(HexColor(s.fill))
            stroke, fill = int(s.weight > 0), int(bool(s.fill))
            if it.kind == "circle":
                c.circle(*q["c"], q["r"], stroke=stroke, fill=fill)
                continue
            p = c.beginPath()
            if it.kind == "arc":
                x, y, r = *q["c"], q["r"]
                p.arc(x - r, y - r, x + r, y + r, q["a0"], (q["a1"] - q["a0"]) % 360)
                fill = 0
            else:
                for ring, close in [(q["pts"], q["close"]), *((h, True) for h in q["holes"])]:
                    p.moveTo(*ring[0])
                    for pt in ring[1:]:
                        p.lineTo(*pt)
                    if close:
                        p.close()
                fill = fill and q["close"]
            c.drawPath(p, stroke=stroke, fill=fill, fillMode=0)
        c.showPage()
    c.save()


# ---------------------------------------------------------------- DXF

LINEWEIGHTS = (5, 9, 13, 18, 25, 35, 50, 70)


def dxf(sheet: Sheet, path, note=""):
    """Model space holds each view at full size in inches, on its layers: a plan keeps the model's own x and y,
    the others stand to its right. Paper space is the sheet: title block, notes, a true-scale viewport per view."""
    import ezdxf
    from ezdxf import options
    from ezdxf.enums import TextEntityAlignment
    options.write_fixed_meta_data_for_testing = True     # no clock and no random ids: same inputs, same file
    doc = ezdxf.new("R2010", setup=False)
    doc.header["$INSUNITS"] = 1        # inches
    doc.header["$MEASUREMENT"] = 0
    doc.header["$LTSCALE"] = 1.0
    # A dash is as long on the paper as in the PDF. Each line carries its drawing's scale (`ltscale`), so the paper
    # layout must not scale it again: with $PSLTSCALE 1 every dash is 48 times too long and reads as a solid line.
    doc.header["$PSLTSCALE"] = 0
    doc.styles.new("SHEET", dxfattribs={"font": "arial.ttf"})
    rgb = lambda h: tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))
    for name in sorted(sheet.used | {"tag-mask"}):
        s = STYLES[name]
        lt = "CONTINUOUS"
        if s.dash:
            lt = f"DS-{name}".upper()
            runs = [d / PT * (1 if i % 2 == 0 else -1) for i, d in enumerate(s.dash)]
            doc.linetypes.add(lt, [sum(map(abs, runs)), *runs], description=s.key or name)
        if s.layer not in doc.layers:
            layer = doc.layers.add(s.layer, linetype=lt, lineweight=min(LINEWEIGHTS, key=lambda w: abs(w - s.weight * 100)))
            layer.rgb = rgb(s.color if not s.fill or s.weight else s.fill)
            layer.description = s.key or name
    doc.set_wipeout_variables(frame=0)
    msp = doc.modelspace()
    layout = doc.layouts.new(sheet.number)
    layout.page_setup(size=(sheet.w / PT, sheet.h / PT), margins=(0, 0, 0, 0), units="inch")
    layout.dxf.layout_flags = layout.dxf.get("layout_flags", 1) & ~1      # the same switch, kept per layout: bit 1 is PSLTSCALE
    for vp in list(layout.viewports()):
        layout.delete_entity(vp)

    shift, right = {}, None
    for v in sheet.views.values():        # full size, side by side, first one where the model is
        (u0, v0), (u1, v1) = v.inv(*v.box[:2]), v.inv(*v.box[2:])
        dx = 0.0 if right is None else right + 120 - u0
        shift[v.id], right = dx, u1 + dx
        layout.add_viewport(center=((v.box[0] + v.box[2]) / 2 / PT, (v.box[1] + v.box[3]) / 2 / PT),
                            size=((v.box[2] - v.box[0]) / PT, (v.box[3] - v.box[1]) / PT),
                            view_center_point=((u0 + u1) / 2 + dx, (v0 + v1) / 2), view_height=v1 - v0).dxf.layer = "Defpoints"
        t = msp.add_text(f"{sheet.number} {v.title}  ({v.scale} on the sheet; full size here)", height=v.k * 9 / PT, dxfattribs={"layer": "A-ANNO-TEXT", "style": "SHEET"})
        t.set_placement((u0 + dx, v1 + v.k * 0.2))

    for it in sheet.items:
        s, q = STYLES[it.style], it.data
        v = sheet.views.get(it.view)
        space = msp if v else layout
        size = v.k / PT if v else 1 / PT                     # real inches per paper point
        def at(pt, v=v):
            if v is None:
                return pt[0] / PT, pt[1] / PT
            a, b = v.inv(*pt)
            return a + shift[v.id], b
        attr = {"layer": s.layer}
        if s.dash:
            attr["ltscale"] = v.k if v else 1.0
            attr["linetype"] = f"DS-{it.style}".upper()
        if it.kind == "text":
            t = space.add_text(q["s"], height=0.72 * q["size"] * size, rotation=q["rot"], dxfattribs={"layer": s.layer, "style": "SHEET"})
            t.rgb = rgb(q["color"])
            t.set_placement(at(q["at"]), align={"start": TextEntityAlignment.LEFT, "middle": TextEntityAlignment.CENTER, "end": TextEntityAlignment.RIGHT}[q["anchor"]])
        elif it.kind == "circle":
            if it.style == "tag":
                space.add_wipeout([at(_on(q["c"], q["r"], a)) for a in range(0, 360, 15)], dxfattribs={"layer": s.layer})
            space.add_circle(at(q["c"]), q["r"] * size, dxfattribs=attr)
        elif it.kind == "arc":
            space.add_arc(at(q["c"]), q["r"] * size, q["a0"], q["a1"], dxfattribs=attr)
        else:
            rings = [(q["pts"], q["close"]), *((h, True) for h in q["holes"])]
            if q["close"] and it.style in ("tag", "tag-mask"):       # white paper under words and tags: CAD's own mask
                space.add_wipeout([at(p) for p in q["pts"]], dxfattribs={"layer": s.layer})
            elif s.fill and q["close"] and it.style != "context":
                h = space.add_hatch(dxfattribs={"layer": s.layer})
                h.rgb = rgb(s.fill)
                for ring, _ in rings:
                    h.paths.add_polyline_path([at(p) for p in ring], is_closed=True)
            if s.weight:
                for ring, close in rings:
                    pts = [at(p) for p in ring]
                    if len(pts) == 2 and not close:
                        space.add_line(*pts, dxfattribs=attr)
                    else:
                        space.add_lwpolyline(pts, close=close, dxfattribs=attr)
    if note:
        doc.header.custom_vars.append("SOURCE", note)
    doc.saveas(path)


def union(geoms):
    geoms = [g for g in geoms if not g.is_empty]
    return unary_union(geoms) if geoms else MultiPolygon()
