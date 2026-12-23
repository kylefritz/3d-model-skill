# Drawings: plans someone can build from

Once the model has the right numbers, a contractor, the permit office or the person at the lumber
yard wants the same numbers on paper. The trap is a second copy: a CAD file or a hand sketch that
drifts the day the model changes. Here every drawing is generated from the model, every time.

There are two kinds, and a model of a building ships both:

| | Shows | Made by | Written by a person |
| --- | --- | --- | --- |
| **The drawing set** | The whole building: site, plans, roof, elevations, sections, schedules, cover | `tools/drawing_set.py`, for any model | `model/sheets.yaml`: which sheets, cuts and scales |
| **Installation sheets** | One piece of work close up: how a door goes in, how a rail is built, what to cut and buy | `model/drawings.py`, for this house | `model/drawings.yaml`: a brief per sheet |

The set reads the building as `diagram.json` ([its schema](../site/diagrams/diagram.schema.json)), which is
also what the viewer's room diagrams read, so paper and screen can't disagree.

# The drawing set

![The proposed plans, to scale, from the model](img/set-A-102.png)

```
site/data/diagram.json  (rooms, walls, openings, how sure) ─┐
the GLBs the viewer shows (cut and seen, hidden lines out) ─┼─> tools/drawing_set.py ─> SVG, PDF, DXF per sheet
model/sheets.yaml       (which sheets, cuts, scales)       ─┘                        ─> one PDF, a page to read it on
```

```
$ make sheets
wrote 10 sheets to site/drawings/set/: SVG, PDF and DXF each, example-house-drawings.pdf, source 03e510e5ec85
$ uv run tools/drawing_set.py model/sheets.yaml --check
$ uv run tools/drawing_set.py model/sheets.yaml --png out/sheets     # look at them
```

No Blender. Lines come from the GLBs the viewer loads: a plan or a section is the model cut by a
plane, an elevation is the model looked at square on with hidden lines removed. Words and numbers
come from `diagram.json`, which says how each one is known. Nothing in `sheets.yaml` is a dimension.

- **SVG** to read, on a page that shows each sheet whole and then each drawing at a size a phone can read.
- **PDF** at true scale: the page is the named sheet (ARCH C is 24 x 18 in). Print at 100 %. The scale
  bar under each drawing survives a copier that shrinks it; the words don't.
- **DXF** in inches, full size in model space, on named layers, with the sheet as a scaled layout.

## Which drawings a model must have

Say what the model is for with `profile:`. The check fails when a sheet on this list is missing, unless
`omitted:` gives the reason, and the cover prints the reason.

| `profile` | For | Must have |
| --- | --- | --- |
| `permit-review` | A change someone will ask permission for | Cover, site plan, floor plans existing and proposed, demolition if anything goes, roof plan, every side, two sections, door, window and room schedules |
| `existing-record` | A building as it is | The same without site plan, demolition and proposed plans |
| `interior` | Rooms and what goes in them | Cover, a plan of every floor drawn, two sections, schedules |
| `object` | Furniture, a gate, a machine | Cover, a plan, two sides, a section |

```yaml
omitted:
  roof plan: nobody has been on the roof; a drone survey is booked
```

Sheet numbers follow the usual pattern, discipline then type then two digits: `G-001` cover, `C-101`
site, `D-101` demolition, `A-1xx` plans, `A-2xx` elevations, `A-3xx` sections, `A-5xx` details,
`A-6xx` schedules. An installation sheet from `drawings.py` is listed on the cover under `related:`.

## Prepared for permit review, never permit-ready

The set says **"Prepared for permit review. Not a survey, not engineered, not sealed, not approved"**
on every sheet, and the check fails without it. It also fails on "permit-ready", "permit set", "approved",
"certified", "sealed", "engineered", "issued for construction" and "meets the code", and on "per survey" when no
survey is named, because a model can't make any of those true. The cover
lists what only someone else can supply:

| Who | What the set does not have |
| --- | --- |
| Surveyor | Boundary survey, lot lines, setbacks, grades |
| Structural engineer | Lintels, beams, footings, loads: no member is sized |
| Architect or engineer | Seals where they are asked for, and responsibility for the code |
| On site | Soil and footings, framing hidden in floors and walls, what fire-rated walls are made of |
| The city | Zoning, flood and historic decisions, waivers, the permit |

Add to it with `by_others:`. Never draw a seal, a property line from a tax map as if it were surveyed, a
beam size nobody calculated, or a footing nobody has seen. Leave it off and say so. Offices differ on
sheet size, minimum lettering and what must be sealed, so ask before printing. This is a drafting
standard, not legal advice.

**A lot line is an estimate until `lot.survey` names the survey.** Until then it is drawn blue and
labelled "estimated: not a survey", and so are the setbacks.

## Measured and estimated

- A number whose `basis` is estimated or unknown prints with **±**, in blue italics, to the inch.
- A part is drawn in the blue short dash when its item in `diagram.json` is estimated (the tool finds the
  solids inside the item's shapes), or its material is under `materials.estimated`. A piece that is not
  a closed solid is never marked this way, because it may be the side of a measured wall: use the material.
- One look, one meaning: the red dash is only ever "to be removed", the blue one only ever "estimated",
  black is new where it is cut and yellow where it is seen, grey is existing. Each sheet prints a key for what it uses.
- A dimension from a measured thing to an estimated one is an estimate.
- `basis_of` in `diagram.json` marks one field of a thing whose source is otherwise good. A ceiling worked out from a
  measured floor less a floor thickness nobody measured is an estimate; so is a hole in the brick that is the maker's
  rough opening plus an allowance.
- An estimated part that a section cuts through is filled blue, not grey.
- `sure:` and `open:` on each sheet say the rest in words. The cover's table of sources is made from the data.

## Dates and fingerprints

Every sheet prints the day it was built and the first 12 characters of a sha256 over everything it was
drawn from: the sheets file, `diagram.json`, the GLBs, the model's YAML and generators, and the tool.
Nobody types either. Change the model without redrawing and `--check` says `stale`. Two prints with the
same fingerprint are the same drawing. `SOURCE_DATE_EPOCH` fixes the date for a repeatable build.

No email address or phone number goes in a title block unless the project asks (`project.contact: true`).

## `sheets.yaml`

The example's is [`model/sheets.yaml`](../model/sheets.yaml). The parts:

| Key | |
| --- | --- |
| `root`, `data`, `out` | The repository from here, `diagram.json`, where the set goes |
| `size`, `profile` | `ARCH A` to `D`, `ANSI A` to `D`, `ISO A4` to `A1`; a sheet may have its own `size` |
| `project` | `slug`, `title`, `subtitle`, `about`; `address` only if it may be printed |
| `states` | Each design state: `name`, its `era` in `diagram.json`, and the `glbs` that show it. Oldest first |
| `materials` | What each GLB material is: `wall floor glass ground roof site context`, `estimated`, `plan_omit`. Patterns allowed |
| `finishes` | What things are made of: `{of: [roof.metal], text: ...}`. Numbered on the drawings, named in the title strip. Say so where nobody knows |
| `stays` | Items near the work that don't change, for the cover's scope: a landing, porch posts |
| `patterns` | Courses to draw on a material, by their real step: `{cladding.brick: 8}` |
| `frame` | `gltf-m` (default: metres, Y up) or `z-up-in` for a mesh already in the model's inches |
| `grade`, `levels` | Heights by reference: `wall:front.top`, `item:sidewalk.top`, `room:porch.floor`, `storey:second` |
| `lot` | Where the outline is, its `basis` and `source`, and `survey` once there is one. Or a `lot` item in `diagram.json` |
| `cuts` | Section lines, if not the ones suggested in `diagram.json`: `{A: {name, line, look: left}}` |
| `sources` | Other files that make the set stale: the model's YAML and generators |
| `omitted`, `related`, `by_others`, `links` | Words for the cover and the page |
| `sheets` | `number`, `title`, `kind`, `brief`, `sure`, `notes`, `open`, `state`, `scale`, and `rows` of drawings |

A drawing is `{kind: plan, storey: first}`, `{kind: elevation, side: front}`, `{kind: section, cut: A}`,
`{kind: roof}`, `{kind: site}` or `{kind: corner}`. A list inside a row is a column of drawings. `compare: existing`
shows what's new; `compare: proposed, demolition: true` on a plan, an elevation or a section hatches what goes, worked
out as the difference between the two models, so nothing is left off by hand: a lintel that takes the place of brick
counts, and so does a porch roof. `crop: {of: "room:porch", pad: [24, 30, 48]}` draws one part of a section. A label or
note can stand on a thing instead of a coordinate: `at: {of: "item:landing", at: [0.5, 0.35]}`.

Call a side front, rear, left or right, as seen from the street. "West" is only right if the side faces west: the
elevations print the bearing, and the check compares the two.

When a label lands badly, `move: {room: [dx, dy]}` in points moves it. A set that doesn't fit its sheet stops with how many inches it is over: drop a scale or take
a bigger sheet, and never let the tool shrink it.

## What the check proves

`--check` reads the files people get, and cuts the model again:

- **Current:** the fingerprint matches, and every file is the one that was built.
- **Complete:** every sheet the profile needs, every section marked on a plan with its sheet number,
  every opening tagged and in the schedule, north on every plan.
- **Readable:** no words over words, no line through words, nothing off the sheet, nothing under 8
  points (about 1/9 in; a half-size print still reads).
- **True:** each figure equals the distance it spans, that distance measured on the paper at the printed
  scale gives the same number, and both ends are on an edge of the model cut again. A row of dimensions adds up.
- **The right way round:** each tag stands on its own opening, each opening in sight has its outline where the data
  has it, and the building's edge is drawn where the model ends. A mirrored drawing fails all three.
- **Schedules:** every size, sill, ceiling, area and status is read back and compared with the data. So are the lot, the
  footprint and the roof's fall.
- **Solid:** every wall in `diagram.json` that a plan or section goes through is filled in on the sheet, and
  what a demolition elevation hatches is where the two models differ, point by point. Everything the data says goes
  is hatched on some sheet, and everything new is marked as new on another.
- **To scale:** the words, the bar and the lines agree; the PDF page is the named size; the DXF is full size.
- **It opens elsewhere:** the PDF carries its own lettering (Liberation Sans, `tools/drawset/fonts/`) and the day it
  was built; the DXF's dashes are as long on the sheet as in the PDF
  (ezdxf's own sheet renderer ignores `$PSLTSCALE` and draws them solid; its model space is right).
- **Honest:** estimates say ±, the lot says it isn't a survey, floors that no stair joins are mentioned, no claims, no
  contact details.

`tools/test_drawing_set.py` breaks a copy of the set some fifty ways, one at a time, and sees that the
right rule says so. The rules can't see a bad drawing, so **look at every sheet**, whole and at phone width,
twice: once to fix, once to see that the fix didn't break the next thing. The Solid rule exists because a
fix emptied this house's party walls and every other rule still passed. The rules on mirrors, schedules and lintels
exist because a reviewer flipped an elevation, typed over a schedule and read the demolition sheet, and nothing said no.
When looking finds a fault, add the rule that would have found it.

## In another repository

1. Copy `tools/drawing_set.py` and `tools/drawset/`. `uv` fetches what they need.
2. Write a `diagram.json` exporter for your model ([the schema](../site/diagrams/diagram.schema.json); this
   house's is `model/diagram.py`). Every wall, opening and room with its `basis` and `source`.
3. Copy `model/sheets.yaml` and change the states, materials and sheets. Give every material a role.
4. Build, `--check`, then `--png` and read every sheet.
5. Add both commands to `make check`, link `drawings/set/` from the viewer, and list the PDF and DXFs in
   `handoff.json`.

Walls have to be closed solids for a cut to have an inside to fill. A mesh that isn't closed is
drawn as lines, and the sheet names the material that is open.

# Installation sheets

The rest of this page is the close-up sheets: one door, one railing, with what to cut and buy.
They are drawn by the same functions that build the 3D model.

```
house.yaml + doors.yaml ─┬─> build.py ──> GLBs
                         └─> build.rear_opening(), build.rail_runs(), build.baluster_layout()
                                  └─> drawings.py ──> SVG sheets + cut list + buy list ──> PDF
```

| Set | Sheets | One per |
| --- | --- | --- |
| Rear slider installation | A1 exterior elevation, A2 plan at the jamb, A3 head and sill | door option (`door-andersen200/`, `door-marvin/`, `door-pella/`) |
| Front porch railing | P1 railing elevation, P2 porch plan | guard height x porch depth step (`porch-36-8/` …) |

The viewer links each section to the set for exactly what's on screen: change the door
or drag the guard-height slider and the "Construction drawings" link changes with it.

![Exterior elevation](img/drawing-door-elevation.png)

## One set of numbers

`build.rear_opening(spec, plan, door)` returns the door's layers from the spec sheet
out: unit inside rough opening inside a PT buck inside the masonry opening, plus the
setback and lintel bearing. The 3D model cuts the brick at the masonry opening and
builds the buck from it. The drawings dimension the same four rectangles, and the cut
list buys the buck and lintel from them. Change `buck: 1 1/2"` in `house.yaml` and all
three move.

The porch works the same way: `rail_runs()` says where the guards go and
`baluster_layout()` spaces the balusters under the 4" sphere. The model, the plan, the
elevation and the baluster count on the buy list all call them.

Plans of a whole house work the same way: the builder writes the plan data (walls,
openings, stairs) that the drawings read, so they can't disagree, and an owner's
correction to a stair or a door goes in that data, not in a code constant. Stairs below a
floor are drawn dashed (DN under UP). Each sheet fits its own extents: drop to the next
scale (1/4" to 3/16") when a floor doesn't fit, and say so in the title block, rather than
let the drawing run under it.

**Which one?** These sheets are designed one by one, for a job someone will do. For "how wide is the kitchen" or "a
section through here", use the [diagrams](diagrams.md): anyone can pick a room, cut it, dimension it and print it, and
nobody has to write a brief. Both read the same numbers.

## The register

`model/drawings.yaml` is the register: one brief per sheet saying what was asked for,
how sure the numbers are, and what's still open. The generator prints all three on the
sheet, so nobody mistakes an estimate for a measurement:

```yaml
A1:
  title: Exterior elevation
  brief: The opening as the mason sees it from the yard...
  confidence: Door sizes from the maker's sheet. Wall length from the scan (about 1"). Lintel size is an estimate.
  open: [Engineer to size both lintels; the wall carries the second floor.]
```

Add a brief before you add a sheet.

## Drawing kit

`drawings.py` has a small SVG kit, after the Tunnel of Terror coffin drawings:

- `Svg(k, x0, y0, w, h)`: k px per inch, y up, inches in.
- `dim(a, b, label, off)`: a dimension with extension lines and architectural ticks.
- `note(at, target, text)`: a callout whose leader leaves the side of the text nearest
  the target, so a leader never runs through its own words.
- Classes, not colors: `brick`, `masonry`, `pt` (pressure-treated), `steel`, `eng` (by
  engineer, dashed red), `unit`, `gap`. One stylesheet sets the look on screen and in print.
- Phone first: an SVG never shrinks below the width where 12 px labels render at 9.5 px;
  narrower screens scroll the drawing, not the page.

## Cut list and buy list

Every piece comes from the same layout calls. Boards are packed longest-first into the
stock length that wastes least, with a 1/8" kerf between cuts:

For the 36" guard on the 8' porch, the 48 balusters are 2'-6" each, so three come out
of every 8' 2x2: 16 boards. The caps and bottom rails pack two runs per 12' board.

`make check` proves the takeoff:

- every piece on the cut list is in a bought board, and nothing else is;
- no board is bought for nothing, and none is over-cut;
- balusters drawn on the plan = balusters on the cut list = balusters bought;
- the door's unit, rough opening and masonry opening widths are printed on its sheets;
- the lintel gets its bearing plus 4" of brick past it on each side.

## Drawings against the model

The takeoff checks prove the drawings agree with the layout functions. `check.py` also
cuts the exported GLBs and checks they agree with the drawings:

- each door's rear wall GLB is cut 3' up, and the hole in the brick must equal the
  masonry opening on its sheets, to 1/8";
- each porch GLB is cut 18" above the floor, and the number of 1 1/2" baluster sections
  must equal the cut list.

## Traceable takeoff

A buy list that's missing things is worse than none, because it looks complete. Each set in
`drawings.yaml` has a `coverage:` table: every material in that set's GLBs, and either
`buy` or who it belongs to ("decking and treads not taken off yet", "by the roofer").
The sheets print the non-`buy` rows under **Not on this list**. If the model grows a
material the table doesn't mention, `make check` fails.

```yaml
coverage:
  porch.trim: "buy: posts, caps, bottom rails, balusters. Not yet: beam, fascia, skirt, stair risers and stringers"
  porch.floor: decking and treads not taken off yet
  roof.metal: by the roofer
```

## Readable, or it fails

`tools/check_drawings.py` opens every set in Chromium and fails when two labels overlap,
a line crosses a label (leaders, dimension and extension lines, part outlines), a label
runs off its drawing, leaders cross each other, a label renders under 9 px on a 390 px
phone, or the page scrolls sideways. It's strict on purpose: the first run on these
sheets found 44 problems, every one of which you'd have hit on a phone at the lumber
yard. With `--pdf` it prints each set to a letter-size PDF from the same page, so the PDF
and the web page can't disagree. CI runs both before it deploys.

```
$ make serve            # in one shell
$ make check-drawings   # in another
ok   every drawing is readable
```

## A solid for the shop

A fabricator wants a STEP file: real faces to dimension and edit. Don't convert the GLB, and
never a scan. A STEP made from a mesh is a pile of triangles that opens but can't be used.
Build the part again as solids from the same numbers:

```
$ uv run tools/export_step.py --run 1 --rail 36 --depth 8 --out out/guard-1.step
ok   out/guard-1.step: 11 solids, 1098.0 in3, the same as the model
```

It makes one guard section from `rail_runs()`, `baluster_layout()` and `RAIL`, reads the file
back, and fails unless every part has the volume and size it has in the model. It uses
[build123d](https://github.com/gumyr/build123d), whose CAD kernel is a big download, so it stays
out of the build and CI. For another part, copy the pattern: a function that lists the part's
solids from the model's own numbers, and the comparison at the end.

## Not for construction

The sheets say so at the top. Anything structural (here, both lintels in a bearing brick
wall) needs an engineer, and every dimension needs checking in the field. The point is
that what you hand the engineer and the contractor matches the model you've all been
looking at.
