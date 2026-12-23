# Diagrams: pick a room or a floor, get a dimensioned drawing

`site/diagrams/` is a self-contained module, like `site/viewer-controls/` and `site/minimap/`.
Someone taps a room, several rooms, a floor or the outside; picks bird's eye or profile; turns
layers on and off; adds a dimension by tapping two points; and shares the link or downloads SVG,
PNG, PDF or DXF. It knows nothing about any one house. A project supplies one file,
**`diagram.json`**, written by its own generator. No Blender, no server, no build step, no
libraries.

This page is the design and the contract. Part 1 is for whoever writes a `diagram.json` (or
reads one, like the print sheet sets in `docs/drawings.md`). Part 2 is for whoever works on the module.

---

# Part 1. The data: `diagram.json`, version 1

Checked by `site/diagrams/diagram.schema.json` (JSON Schema 2020-12, usable from Python and JS).
The example's is written by `model/diagram.py`, `make diagram-data`, into `site/data/diagram.json`.

**Writing one.** `site/diagrams/diagram_data.py` does the parts every exporter needs, from the numbers a generator
already has: walls from a centre line, a face line or an outline; openings from two points on a wall; `known()` to turn your
own source words into a `basis`; `shapes_of()` to turn a closed mesh into prisms where it is one; `ground()` for terrain.
`write()` checks the whole file and refuses a wrong one. `python3 diagram_data.py file.json` checks one by hand (with
`jsonschema` and node installed it checks everything; without, it says what it skipped).

## Rules

- **Inches.** Every length, everywhere, in the model's own frame: right-handed, `z` up, x right and
  y up on a plan. Convert once, in the exporter. Heights (`z`) are absolute in the frame, not above
  the floor; the tool subtracts the storey's floor when it prints a sill.
- **Real forms, not triangles of a display mesh.** A wall is a line, a thickness and a height; an
  opening is a rectangle in it. Slicing the viewer's GLB was tried on three real houses: lines come
  out right but some walls come out hollow, because a display mesh needn't be closed.
- **Every thing says how sure it is**: `basis` and `source`. The tool prints no number that isn't
  computed from this file.
- **Ids never change.** They are in people's links.
- Only `format`, `version`, `id`, `title`, `units` and `storeys` are required. See "What happens
  when something is missing".
- Unknown keys are ignored, so a project may add its own. New optional keys keep version 1; a
  changed meaning makes version 2.

## Top level

```jsonc
{
  "format": "diagram", "version": 1,
  "id": "example-house", "title": "Example house", "about": "...",
  "units": "in",
  "subject": "building",         // or "object": a machine, a cart, a chair. See "A thing, not a building"
  "generated": {"by": "model/diagram.py", "source_sha256": "..."},
  "frame": {"x": "...", "y": "...", "z": "...",      // words, for people and agents
            "up_bearing": 300,   // compass bearing of +y: the north arrow. Same number as the mini map's
            "turn": 0},          // degrees counterclockwise to turn plans so the house sits square on the page
  "eras": [{"id": "existing", "name": "Existing"}, {"id": "proposed", "name": "Proposed"}],  // oldest first
  "era": "proposed",             // the one shown first (default: the last)
  "storeys": [], "rooms": [], "walls": [], "openings": [], "stairs": [], "items": [],
  "levels": [], "sides": [], "cuts": [], "grid": {}, "linework": [], "notes": []
}
```

## On every thing

| Key | |
| --- | --- |
| `id` | `[A-Za-z0-9_.-]`, unique within its list |
| `basis` | `measured` (tape, scan, survey), `stated` (a drawing, a maker's sheet, someone's word), `estimated` (off a photo, by eye, by convention), `unknown`. Missing = `unknown` |
| `basis_of` | `{"ceiling": "estimated"}`: one field is less sure than the rest. Storeys: `ceiling`. Rooms: `poly`, `floor`, `ceiling`. Walls: `t`. Openings: `u` (both ends), `sill`, `head`. Stairs: `risers`, `tread`. Any other name is an error, because nothing would read it |
| `source` | the words your data already has |
| `tol` | plus or minus, inches, when known. The notes say it for measured things: "Good to about 1", however fine the numbers look: Kitchen" |
| `eras` | the eras it exists in. Missing = all of them |

`unknown` is drawn like `estimated`. Map your own words in the exporter and write the table down:
tape, scan, lidar → measured; spec, drawing, record → stated; estimate, reasoned, photo, working → estimated.

## storeys, rooms

```jsonc
{"id": "first", "name": "First floor", "short": "1st",
 "z": 0,            // finished floor
 "ceiling": 110,    // height above that floor; null = not known
 "cut": 48}         // where a plan is cut, above the floor (default 48)

{"id": "kitchen", "name": "Kitchen", "label": "Kitchen",   // label: a short one
 "storey": "first",
 "poly": [[72, 372], ...],        // the inside faces of its walls, counterclockwise, not closed
 "holes": [],                     // a chimney breast, a shaft
 "floor": 0, "ceiling": 110,      // only if different: floor is a z, ceiling a height above it
 "open": [0],                     // edges with no wall on them: edge i runs from poly[i] to poly[i+1].
                                  // Where a room ends with no wall is a choice, so a size to an open edge is estimated
 "outdoor": true,                 // a porch, a deck: left out of the floor's area
 "area_stated": 142}              // square feet someone else gives; printed beside ours, never instead
```

Storeys run lowest first. A split level is one storey whose rooms have their own `floor`.

## walls

```jsonc
{"id": "front", "name": "Front wall", "type": "exterior",   // exterior partition party foundation low
 "line": [[192, 6], [0, 6]],     // the CENTRE line
 "t": 12,                        // thickness
 "z": [-24.5, 250],              // bottom and top, absolute
 "top": [[0, 250], [96, 310], [192, 250]],   // optional: a gable, a stepped parapet; [u, z] along the line
 "poly": [[...]],                // optional plan outline, for a skewed or mitred end; line, t still required
 "material": "brick"}
```

`u` is the distance along `line` from its first point. **Left** and **right** are as you walk from
the first point to the second. Walls may overlap at corners. One wall can run through several
storeys: a plan takes whatever its cut goes through. A curved wall is short straight ones.

## openings

```jsonc
{"id": "rear-door", "tag": "D2", "name": "Sliding door",
 "type": "door",                 // window door opening (a gap with nothing in it)
 "works": "slide",               // swing slide double-hung casement awning fixed pocket bifold overhead
 "wall": "wing-rear",
 "u": [28.875, 103.125],         // the hole in the wall, along its line
 "z": [0, 81.5],                 // sill and head, absolute
 "transom": 84,                  // bottom of a transom light, if it has one
 "swing": {"hinge": "start",     // start (the low-u jamb), end, or both (a pair)
           "into": "right",      // the side of the wall the leaf swings to
           "basis": "estimated"},
 "unit": [70.5, 79.5], "rough": [71.25, 80],   // optional sizes, width and height
 "shapes": []}                   // optional: frames, sashes and glass as solids
```

With no wall in the data, an opening stands alone: `line`, `t`, and `u` along that line.
Without `shapes` the tool draws a plain frame, a meeting rail for a double-hung and a swing.

## stairs

```jsonc
{"id": "main", "name": "Main stair", "from": "first", "to": "second",
 "path": [[36, -124], [36, -96]],    // the walking line, going UP, bottom riser to top riser; bends at a landing
 "z": [-24, -1], "width": 48, "risers": 3, "tread": 11,
 "shapes": []}                       // the treads as solids: needed for sections, not for plans
```

## items: everything else

```jsonc
{"id": "sofa", "name": "Sofa", "type": "furniture",
 "storey": "first", "room": "living",     // optional; worked out from its height and place if missing
 "shapes": [], "color": "#8a7f74", "url": "..."}
```

`type` picks the layer: `furniture`; `fixture appliance casework plumbing`; `trim`; `slab ceiling
beam column lintel`; `roof chimney gutter`; `deck step guard post cornice`; `light electrical
mechanical vent`; `ground paving fence tree lot`; `neighbour`; `other`.

**A shape** is one of two solids; a thing is as many as it needs:

```jsonc
{"poly": [[x, y], ...], "holes": [], "z": [0, 30]}           // a footprint pulled up
{"poly": [[x, y], ...], "z": [[129, 0, 0.1667], [130, 0, 0.1667]]}   // [a, b, c]: z = a + b x + c y. A roof plane, a ramp
{"v": [x, y, z, x, y, z, ...], "f": [i, j, k, ...]}          // a closed mesh, faces outward: for what isn't a prism
```

Prefer prisms: a box is 60 bytes and exact. Round things get 24 sides. Keep meshes light: 60,000
triangles in all is the budget for a phone.

## A thing, not a building

`"subject": "object"` says the file is one thing made of `items`: a cart, a machine, a chair. No rooms, no walls
(a file with either is refused). One storey, the floor it stands on.

- **Views:** from above (nothing cut until someone lowers the cut; a storey `cut` starts it lower), its `sides`, and
  sections anywhere. No ceiling, wall or roof plan. Without `sides` the front is at the bottom of the plan.
- **Sizes:** overall width, depth and height are worked out from the parts, each end as sure as the part that reaches
  it, so one guessed handle makes the length a guess. Each part has its own size under "Sizes of parts".
- **Parts:** any item type but `site` and `context` ones, which are the floor and what stands beside it. `other` is
  the plain choice; `beam` or `column` is listed as the frame.
- **Versions:** `eras` work as usual: the thing alone, and with something mounted on it.
- The words change too: no floors, rooms, walls or outside in the page. `tools/fixtures/tea-cart.json` is a whole one.

`levels` names heights: `{"id": "seat", "name": "Seat", "z": 19, "basis": "measured"}`, `z` absolute. They are drawn and
dimensioned on sides and whole sections, of a building too.

## sides, cuts, grid, linework, notes

- `sides`: the outside views, `{"id", "name", "look": [dx, dy]}`, `look` pointing at the house.
  Missing = four, along the axes after `turn`, named by compass if `up_bearing` is known.
- `cuts`: suggested sections, `{"id", "name", "line", "look": "left"|"right"}`.
- `grid`: `{"x": [{"name": "A", "at": 0}], "y": [...]}`, column lines. Not drawn in version 1's first release.
- `linework`: **optional, precomputed**. `{"view": {"kind": "side", "side": "front"}, "bounds", "prims": [...]}`
  with prims as in part 2. Used instead of computing when it matches the view's kind and its
  storey or side (and era, if given). For a project that already makes better lines, or has no solids.
- `notes`: sentences printed under every diagram's legend, and whole on every PDF, PNG, SVG and DXF: the place for a
  warning about what a drawing must not be used for.

## What happens when something is missing

The tool never fills a gap with a guess that looks like data. It draws less and says so in the notes.

| Missing | What still works | What it says |
| --- | --- | --- |
| walls | Plans from room outlines, thin lines; openings that stand alone; sections show room heights | "Wall thickness is not in the data" |
| rooms | Plans, sections, sides; the picker picks floors and spots, not rooms; no areas | "Rooms are not in the data" |
| a ceiling height | Plans; a section stops at the storey above, or 8' up with a dashed line | "Ceiling height not recorded: living" |
| storey `cut` | 48" above the floor | nothing: the subtitle always gives the cut |
| opening ends, sill or head (`basis_of`) | Drawn dashed | "±" on the number |
| a coordinate, or a thickness of 0 or less | Nothing: `checkModel` and `diagram_data.py` refuse the file, by name | "A corner of its outline is missing or not a number" |
| a room whose walls aren't square to each other | It is drawn, with its area. On a floor it gets no width and depth, which would depend on where the line fell; picked alone, every wall has its length | "Its walls are not square to each other" |
| openings | Walls without holes | "Openings are not in the data" |
| items | No furniture or fixture layers offered | the switches aren't shown |
| solids for the roof and floors | Sections of walls and rooms; no sides | "Sides need roof and wall solids" |
| lights, beams, ceilings | Ceiling plan isn't offered | reason under the greyed button |
| eras | No existing / proposed switch | |
| `basis` | Everything drawn as estimated | "How this was measured is not recorded" |

`capabilities()` decides what is offered; a view that can't be drawn is greyed with the reason,
never hidden without one.

## Using it for print sheets

A sheet set in Python reads the same file: rooms, walls, openings and stairs are plain
rectangles and polygons, and shapes are prisms, so a plan needs no 3D library. The page frames
below (part 2, "Page coordinates") are the convention for sections and sides, so a dimension means
the same on both. Validate with the schema; don't add a second description of the building. A
sheet may also start from a Drawing the module exported, or put its own lines back in `linework`.

---

# Part 2. The module

## Decision: profiles are computed in the browser

Timed on 2026-12-22 with `site/diagrams/hlr.js` in Node on an M-series Mac mini shared with
other jobs, best of three. `cut` is finding what the plane goes through; `all` adds everything
beyond it with hidden lines left out.

| Model | Triangles | Cut | All | Lines out |
| --- | --- | --- | --- | --- |
| The example's display GLB | 5,988 | 3 ms | 29 ms | 33 |
| A warehouse | 29,009 | 4 ms | 101 ms | 1,117 |
| A three-storey rowhouse, furnished | 213,158 | 12 ms | 146 ms | 1,092 |
| A furnished rowhouse, porch and garden | 303,900 | 14 ms | 653 ms | 4,300 |
| **The example's `diagram.json`, long section** | 6,264 | | 34 ms | 280 |
| **The same, front seen square on** | 6,216 | | 53 ms | 300 |

So: **the browser cuts named solids; nothing is precomputed.** A person can put the cut
anywhere, which no set of precomputed views allows. Allow four to six times longer on a phone (not
measured yet; the acceptance tests do). While the line is dragged only the cut is redrawn;
the lines beyond follow when it stops, from a worker so the page never freezes. `linework` stays
as the way in for a project that wants its own.

The method is exact, not a picture: each edge is clipped against every triangle in front of it, so
lines can be snapped to and exported to DXF. Hidden lines are left out, as in an ordinary section.

Three things the prototype taught, for whoever touches `hlr.js`: pass one `group` for all walls of a
material, or a joint shows where two flush walls meet; one edge can be a window's jamb and then a
seam in the wall above, so what is on either side is looked at along the line, not once; and fills
that touch need a hairline stroke of their own colour, or a pale crack shows between them on screen.

## Page coordinates

Real inches, `u` right, `v` up. The page origin is the model's origin projected, so a point keeps
its `u` when a cut moves sideways.

- **Plan and ceiling:** `(u, v)` is `(x, y)` turned by `frame.turn`. A ceiling plan is *reflected*:
  what is overhead, laid out like the floor plan, not mirrored.
- **Vertical views:** `v` is `z`. Looking along the unit vector `d = (dx, dy)`, `u = x dy - y dx`.
  Looking toward +y, u is x; toward +x, u is -y. A section looking `left` of `a -> b` runs a to b
  across the page. `away` (depth) is `x dx + y dy`, zero at the cut.
- **A room's wall** (`wall`) is seen from inside the room: `roomWalls()[i]` is edge `i` of the room's
  counterclockwise outline, so `d` is the edge direction turned a quarter turn right. The cut stands
  36" in front of the wall (or at the middle of a shallower room): what is against the wall
  is drawn, the table in the middle isn't. Only the room's things and what is in that wall, which
  can be more than one wall in the data (an old wall and the wing's, end to end).
- **A side** isn't cut. Neighbours don't hide it while their layer is off.
- **From overhead** (`above`): the outside again, looking straight down, nothing cut: the roof, the porch, the
  yard. It needs roof solids. The street and paving are drawn but don't set how big the picture is.

What a plan shows: cut at `storey.z + cut`, looking down to 12" below the floor. What is above
the cut and below the ceiling (wall cabinets, a pendant) is `overhead`, dashed.

## Detail

| | Floor | Room, or any view of a thing | Outside |
| --- | --- | --- | --- |
| Always | walls, openings, swings, stairs, names, areas | same, only the picked rooms and their walls, 18" of the next room faded out | the building, ground line |
| On at first | fixtures; overall and room sizes | furniture, fixtures, trim, overhead; openings with sill, head and size; every wall's length; names of things | porch, roof, trim; storey, sill, head and roof heights |
| One tap away | furniture, opening dimensions, tags, grid | item sizes, tags, lights | neighbours, tags |

The table is `LAYERS` in `contract.js`; `defaultLayers(kind, detail)` reads it.

## Files

What each file is for is in the module's own README, `site/diagrams/README.md`, with how to add it to a site.
`contract.js` holds the names everything shares and imports nothing. `model.js`, `project.js` and `hlr.js`
make a Drawing; `dims.js`, `svg.js` and `export.js` turn one into pictures and files; none of the six touches the
page, so all of them run in node. `diagrams.js`, `state.js` and `panel.js` are the interface.

The fixtures, `tools/fixtures/diagrams/*.json`, are Drawings of the example, one per kind of view. After a change to
what is drawn, look at it, then `node tools/check_diagram_model.mjs --write`.

## Model and projection (no DOM)

```js
// model.js
loadModel(json) -> Model            // throws Error with a plain sentence on wrong format, version or units.
                                    // Fills defaults, indexes ids, works out storey and room of items,
                                    // turns walls (minus openings, per era) and shapes into solids once, lazily.
                                    // Model: {json, id, title, storeys, rooms, walls, openings, stairs, items, sides, cuts, eras, era, notes, bounds, z}   (z: lowest and highest)
checkModel(json) -> [{level: 'error'|'warning', at: 'rooms/kitchen', text}]
                                    // beyond the schema: dangling ids, an opening past its wall's end, a clockwise
                                    // room, a mesh that isn't closed, furniture outside its room, over the triangle budget
capabilities(model, {storey, rooms, era}) -> {plan, ceiling, section, wall, side, above}    // each {ok: true} or {ok: false, why}
layersPresent(model) -> Set         // layer ids with something in them; the panel hides the rest
pick(model, storeyId, [x, y], era) -> {room: id} | {outside: true} | {inside: true}  // inside: in the house, in no room
roomWalls(model, roomId) -> [{i, a: [x, y], b: [x, y], length, name, look: [dx, dy], open: boolean, basis}]
                                    // name: "North wall" from up_bearing, else "Wall 1"; two on one side: "North wall 2"
roomSize(model, roomId) -> {w, d, area, ceiling, basis}     // inches, square feet; w and d of the bounding box square to the longest wall
floorArea(model, storeyId) -> {area, basis}                 // indoor rooms only

// project.js
completeView(model, view) -> View                 // fills defaults, drops ids that don't exist; never throws
drawView(model, view, {quick = false, layers} = {}) -> Drawing      // quick: caps, outline, levels only
                                    // layers: the Set that is on. Everything stays in the Drawing; only what is on hides what
                                    // is behind it, so turning the furniture off gives the window back. Missing = all of them
moveCut(model, view, [x, y]) -> View              // the same direction, through this point, kept inside the house's bounds
turnCut(model, view, degrees) -> View             // about its middle; snaps to the walls' directions within 4 degrees

// worker.js  (a module worker that falls back to the main thread)
createDrawer(json) -> {draw(view, opts) -> Promise<Drawing>, drawNow(view, opts) -> Drawing, model: Model, destroy()}
                                    // draw: only the newest request resolves with a Drawing; older ones resolve null
```

## Dimensions and output

```js
// dims.js (no DOM)
feet(inches, {den = 16, sign = ''} = {}) -> string        // 148.5 -> 12'-4 1/2", 9.25 -> 9 1/4", 24 -> 2'-0"; exact halves round up
parseFeet(string) -> inches | null
areaText(sqft) -> string                                  // 142 sq ft
layoutDims(drawing, {layers, pxPerIn, mine = [], den}) -> {dims: Dim[], bounds: [u0, v0, u1, v1], dropped: number}
                                    // chains -> Dim rows stacked by tier, equal stops merged, a text that doesn't fit moved
                                    // outside its ticks or the row dropped (counted); bounds include them. Sizes are paper sizes: they need pxPerIn
snapPoints(drawing, layers) -> Snap[]       // {p: [u, v], kind: 'corner'|'end'|'mid'|'centre'|'cross', basis, id}
snapTo(snaps, drawing, [u, v], radius) -> {p, kind: ...|'edge'|'free', basis, id} // corner beats mid beats edge; 'free' is estimated
makeDim(a, b, {axis = 'auto', off}) -> MyDim              // a, b: snaps or points. auto: h or v when within 3 degrees or when the two ends' facing edges say so
moveDim(myDim, [u, v]) -> MyDim                           // drag the line: changes off; past the ends of a free dim switches to h or v
resnap(mine, drawing) -> {dims: MyDim[], loose: number}   // after the cut moved: ends still within 1/2" of a snap follow it; the rest are estimated
dimLines(dim, pxPerIn) -> {lines: [P, P][], ticks: [P, P][], text: {at: P, angle, anchor}}    // every renderer uses this one

// svg.js (strings; no DOM)
toSVG(drawing, {layers: Set, pxPerIn, dims: Dim[], theme = 'screen'|'print', selected = [], view: [u0, v0, u1, v1], ids = true}) -> string
                                    // one <svg>; v flipped once on the root group; a <g data-layer> per layer; data-id on prims
                                    // so the UI can hit-test; text drawn upright at paper size; colours are --dg-* properties on screen, literal in print
fitDims(drawing, {layers, mine, width, height}) -> {pxPerIn, bounds, dims, dropped}   // in dims.js: the largest size at which it all fits a window
legend(drawing, {layers}) -> [{swatch: 'poche'|'measured'|'estimated'|'overhead'|'new'|'gone', text, count}]   // only what is on the page
pickScale(bounds, paper, {portrait, more}) -> {scale: SCALES[i], fits: boolean}     // largest that fits with the title block

// export.js (SVG text, PDF and DXF run in node; PNG needs a canvas)
exportSVG(drawing, o) -> string        // stands alone: fonts, colours and title block inside
exportPNG(drawing, o) -> Promise<Blob>
exportPDF(drawing, o) -> Uint8Array    // vector, Helvetica, real scale: 1 ft at 1/4" is 18 pt exactly. Several drawings = several pages: drawing may be an array
exportDXF(drawing, o) -> string        // R12 ASCII, 1 unit = 1 inch, $INSUNITS 1, a layer per diagram layer, estimated on LAYER-EST dashed; dims as lines and text
fileName(drawing, model, ext) -> string   // example-house-kitchen-plan.pdf
// o: {layers, mine, paper: 'letter', portrait, scale: 'fit'|SCALES id, title, by, date, url, model: {id, title}, den}
```

The title block is one strip: model and view name, scale and a bar, north arrow on plans, date,
the legend, the link, and `DISCLAIMER`. An estimated number prints as `±12'-4"`, never plain.

## The interface

```js
// diagrams.js
mountDiagrams({parent, data | url, state?: string, onState?(string), hash = true, title?, home?: url, say?(text), storageKey?})
  -> {el, get(): State, set(partial), view(): View, drawing(): Drawing|null, ready: Promise, destroy()}
// data or url: the diagram.json. hash: keep the state in location.hash; several on a page: hash false and use onState.

// state.js (no DOM)
encodeState(state, model) -> string      // only what differs from the defaults
decodeState(string, model) -> State      // never throws: what it can't read or find is dropped and listed in state.lost
State: {view: View, layers: {[id]: boolean} /* only changes from defaultLayers */, mine: {[viewKey]: MyDim[]},
        paper, portrait, scale, title, zoom: [u, v, width] | null, lost: string[]}
```

`site/diagrams/index.html` is the page: it mounts one full screen from `?data=` (default
`../data/diagram.json`, same origin only) with a link back to the viewer (`?home=`, default `../`).

```js
// panel.js: the same, over a viewer. Nothing is fetched until it is opened
diagramsPanel({url, page, where?() -> {at?: [x, y, z] in inches, era?}, title?, onToggle?(open), parent?})
  -> {open(), close(), isOpen, diagrams, destroy()}
```

`where()` is asked each time it opens: on foot, it opens on the room the person stands in, in the version on screen;
from the same place it is as they left it. More options and methods are at the top of `diagrams.js`.

## URL state

In the hash, readable, stable. Only differences from the defaults are written.

| Key | Example | |
| --- | --- | --- |
| `v` | `plan` `ceiling` `section` `wall` `side` `above` | |
| `s` | `first` | storey |
| `r` | `kitchen,dining` | picked rooms; detail follows: rooms = room, none = floor |
| `c` | `126,-132,126,648` | the cut line, inches |
| `f` | `1` | looking right of the line, not left |
| `w` | `2` | which wall |
| `e` | `front` | which side |
| `h` | `60` | plan cut height |
| `t` | `existing` or `both` | era |
| `on`, `off` | `fu,ta` | layers changed, by two-letter `code` |
| `d` | `plan/first:60,384,180,384,18,h` | the person's dimensions on one view: ends, offset, axis; `;` between them, and `d` again for another view |
| `p` | `tabloid,1-4,portrait` | paper, scale, and way round if they chose one (else whichever prints bigger) |
| `n` | `Kitchen for the plumber` | their title |
| `z` | `120,460,200` | zoom: centre and width |

A dimension, cut or zoom more than 100' or so from the house is dropped from a link, and the page says so.
Coordinates are to 1/16" (at most four decimals). 40 dimensions must stay under 2,000 characters.
`#v=section&c=126,-132,126,648&d=section/90:...`

## Screens

**Phone** (390 x 844). The drawing is the page; the sheet is for choosing. Everything a thumb needs
is in the bottom third.

```
+------------------------------+   +------------------------------+
| <  Example house      Share  |   |  First floor . Kitchen       |
| Kitchen, plan          [N]   |   |      (the drawing,           |
|                              |   |       still visible)         |
|        12'-0"                |   +------------------------------+
|     +----------+             |   | [ Pick ] [ Layers ] [ Save ] |  44 px tabs
|     |          | 13'-0"      |   |  1st | 2nd | Outside         |
|     |          |             |   |  +----------------------+    |
|     +----------+             |   |  | plan: tap rooms      |    |
|                              |   |  | Living Dining        |    |
|  measured --- estimated - -  |   |  | [Kitchen]            |    |
+------------------------------+   |  +----------------------+    |
| ( Bird's eye | Profile )     |   |  Whole floor     Clear       |
| Section | Wall | Side        |   +------------------------------+
| [+ Dimension] [Rooms, layers, save] |
+------------------------------+
```

- Pinch and drag move the drawing; a tap picks. The page itself never zooms or scrolls sideways.
- **Profile** opens a strip with a little plan and the cut on it: drag anywhere on the strip with a thumb
  (the handle is past the end of the line, off the house and its names), −1" and +1" either side, "10'-6"
  from the west side" under it, a Flip button, and "A Front to back", "B Across" from `cuts`. With one
  room picked, its walls are chips: North, East, South, West.
- **A section under 420 px wide** has short level names (`2nd`, `Ceiling`), ceiling heights only down the
  side, and no room size across a window. What it leaves out is counted in the Notes.
- **Share** has the link and the four files. Messages come up at the foot of the drawing.
- **+ Dim**: a crosshair 60 px above the thumb with a round magnifier, the snap named under it
  ("corner of Base cabinets"). Tap to set the first end, tap to set the second, drag to place.
  Between two points that aren't level, Across, Up and Straight say which way it measures.
  A set dimension: tap it for Move, Remove. It says ± wherever the automatic one would: what counts is
  how sure each end is *in the direction measured*.

**Desktop** (1280 x 800). Left 280 px: floors, the picker plan, the view buttons, the cut. Middle:
the drawing. Right 260 px: layers grouped Building, Contents, Dimensions, Labels, with counts;
under them paper, scale and downloads. Shift-click adds a room. The cut line can also be
dragged on the picker plan while the section is on screen.

**Keys** (only with the module focused, never with a modifier, so they don't fight the viewer's):
`1`-`9` storeys, `P` plan, `C` ceiling, `X` section, `L` next wall, `O` outside (each side, then overhead), `F` flip, arrow keys
nudge the cut 1" (Shift 12"), `D` add a dimension, arrows then move the crosshair from snap to snap,
Enter sets, Escape lets go, Delete removes, `+` `-` `0` zoom, `?` help. `Z` undoes and Shift+Z does it again. Each has a visible button. Every control has a name;
the drawing is `role="img"` with a sentence ("Kitchen, plan. 12'-0" by 13'-0", 1 window, 1 door"); a live region says what a key did.

**Look:** the module's own `--dg-*` custom properties with the site's colours as defaults (paper `#f6f4ef`,
ink `#1f2a2e`, accent `#2f5d62`, warm `#c4561a`), system font, 12 px radius, as in `minimap.css`.
Measured is solid ink. **Estimated is dashed and lighter, and its number starts with ±**: two signs,
so it survives a black-and-white print and colour blindness. New is the warm colour, gone is dotted.
All classes start `dg-`.

## Acceptance

Model and projection, `node --test tools/check_diagram_model.mjs`:
1. The example loads with no errors from `checkModel`; each missing-key case in the table above draws and says its sentence.
2. Plan of `first`: the poché's area equals the walls' cut area minus openings, to 1 sq in. Cut raised to 100": the front windows close, the wall cabinets are cut.
3. Section `A`: the slab, the rear door's head and the roof are at the model's heights to 1/16"; no line lies behind a cap.
4. Flip mirrors `u`; moving the cut 1" and back gives the same Drawing, byte for byte.
5. Wall views of the kitchen: the window's sill, head and width equal the data; the pier's wall shows no kitchen thing behind the viewer.
6. Era `existing` has the window, `proposed` the slider, `both` has one `gone` and one `new`.
7. A gable (`top`), a sloped roof, a rotated wall and a stair, on a small made-up model in the test file.
8. `drawView` under 60 ms for the example, under 1 s for a generated 60,000-triangle model; quick under 10 ms and 40 ms.

Output, `node --test tools/check_diagram_output.mjs`, from the fixtures:
1. `feet` and `parseFeet` round-trip every 1/16" from 0 to 100'. 11.97" prints 1'-0", never 0'-12".
2. Every chain's parts add up to its overall. An estimated stop makes the dimension `±`, and so it does when a person puts the same dimension on by hand.
3. No two dimension texts overlap, none crosses a wall, at 390 px and 1280 px and on Letter at the chosen scale.
4. PDF: opens in a real reader, one page each, and a 10' wall at 1/4" is 180 pt. DXF: `ezdxf` audit clean, same wall 120 units.
5. SVG and PDF of one drawing have the same dimension texts. PNG is 200 dpi at the chosen paper.
6. A name with `<`, `&`, quotes or an accent comes out right in all four.

The interface, `node --test tools/check_diagram_state.mjs` and `uv run tools/check_diagrams.py http://localhost:PORT/`:
1. `decode(encode(state))` is the same state for every view kind; rubbish in the hash gives the default view and a message.
2. iPhone 13 and 1280 x 800: tap Kitchen, plan appears with its sizes; Profile, wall, section; drag the cut and the drawing follows; flip; layers; whole floor; outside.
3. Add a dimension by touch and by keyboard only, move it, remove it. Reload the link in a fresh browser: the same SVG.
4. Four downloads arrive and aren't empty. No console errors. Nothing scrolls sideways. Controls are 44 px on the phone. Text on the drawing is at least 9 px.
5. A frame while dragging the cut takes the page under 50 ms of processor time, times four for a phone.
6. The viewer's button, on foot, opens on that room; the viewer doesn't hear its keys; Close gives the viewer back.

The checks themselves: `uv run tools/test_check_diagrams.py` breaks the page eleven ways (a size a foot long, an
estimate that looks measured, a link that forgets) and each has to be caught in words. `python3 tools/test_diagrams_sync.py`
does the same to a copied module and to its data.

Together: `make diagram-data test-diagrams` with `make serve` running, in about a minute; screenshots read by eye, phone and desktop.

## Not in version 1

Editing the building. Automatic furniture clearances. Angles and radii. Material hatching. Column
grids. Hidden lines drawn dashed. Sheets with several views (that is `docs/drawings.md`, from the
same file). A diagram is not a permit drawing or a survey: `DISCLAIMER` is on every download.
