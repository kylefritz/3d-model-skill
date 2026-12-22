# The brief: agree on this before modelling

A page, written before any geometry, by whoever asks and whoever builds. Most rework comes from
something nobody said: which photo was newer, how the door opens, who the model is for. Copy the
template, answer every line, and write "don't know" where you don't. Four rules:

- **Ranges, not adjectives.** "A gap of 1/4 to 1/2 in", not "a snug fit". If a script can't test
  the line, a person has to, so say who.
- **Say how parts meet and how they move.** That's where models break.
- **Every model ships with its 2D diagrams** ([diagrams.md](diagrams.md)), so ask for what they need while someone is on site: wall
  thickness, ceiling heights, sill and head heights. A room without them is drawn with less, and says so.
- **Name what the model can't know.** An honest gap gets filled. A guess gets built.

## Template

```yaml
purpose:       # the decision this model is for, in one sentence
reader:        # who opens it, on what: viewer | drawings | fabrication | video
deliverables:  # files and pages, each with its format
drawings:      # profile (permit-review | existing-record | interior | object), paper size, who gets them, what is left out and why
frame:         # origin on a durable feature, axes, which way is north
units:         # what the data is written in, what the export is in
evidence:      # every source with its date, best first; what wins when two disagree
tolerances:    # part or group: a range you could measure
joints:        # how parts meet: gap, overlap or bearing, as a range
motion:        # what moves: axis, from, to, what it must clear
unknown:       # what nobody has measured, and what stands in for it
acceptance:    # the checks that must pass, and what a person must look at
stops:         # where the owner decides before work goes on
limits:        # machine, time, money, and what must not be touched
```

## Filled in: the example house

```yaml
purpose: Choose a rear sliding door and a cladding, and see what a new porch does to the front.
reader:
  viewer: the owner, on a phone, outside, with a thumb
  drawings: a carpenter pricing the door install and the railing; not for construction
  fabrication: none; the door is bought, the lintel is an engineer's
  video: two short tours, for sending
deliverables:
  - site/: the viewer, one GLB per option, first load under 6 MB
  - site/drawings/: a sheet set per door and per railing, with cut and buy lists, SVG and PDF
  - site/drawings/set/: the whole house on ten sheets, SVG, PDF at true scale and DXF
  - site/diagrams/: plans, sections and sides of any room, floor or the outside, dimensioned; every model ships with them
  - kit/example-house-agent-kit.zip: the data and the model for someone else's agent
drawings:
  profile: permit-review; ARCH C (24 x 18 in), 1/4 in to the foot
  for: the owner first, then a contractor, an engineer for the lintels, and the permit office
  others supply: survey, engineering, seals, what is inside the walls, the permit
frame:
  origin: outside face of the front wall, west party line, first-floor finished floor. Never moves.
  axes: x project east along the front, y from the front wall to the yard, z up
  north: +y has a compass bearing of 300 degrees
units: feet and inches in the YAML, inches in the generator, meters in the GLB. Two conversions.
evidence:      # best first; the newer of two equals wins
  order:
    - tape, with the date and where it was held
    - the maker's sheet, for anything bought
    - the registered scan, good to about 1 in
    - photos with a solved camera, good to their fit_px
    - estimate, always labelled
  conflict: tape beats scan by up to 1 in. Past that something is wrong; ask, don't average.
tolerances:
  measured walls and openings: within 1/2 in of the tape
  scanned walls: median 0 to 1 in from the registered points
  bought products: 0 in from the maker's published size
  the porch: estimate, within 3 in; nothing is cut from it
joints:
  door unit in rough opening: the maker's clearance, 3/8 to 1/2 in a side
  lintel on masonry: 8 in of bearing each side, unless the engineer says otherwise
  baluster gaps: over 0 and under 4 in, the gap to a wall or post included
  solids: touching or lapped on purpose; no gap over 1/16 in where one carries the other
motion:
  sliding panel: along the track, 0 to 32 1/2 in (Andersen); clears the fixed panel by 1/4 in or more at every point
  front door: fixed in this model
unknown:
  - what the party walls are made of behind the plaster (drawn 12 in thick)
  - joist size and direction (a 10 in floor depth stands in)
  - the condition of the brick over the new opening
acceptance:
  by script: make check, make geometry, make check-drawings, and the browser checks, on the built files
  by eye: two rounds of make look with nothing left open, and every reference photo laid over the model
  by the owner: opens it on a phone, finds the back door, slides it
stops:
  - after grey massing: proportions and layout, before any material
  - after the first photo is laid over the model
  - before the first public deploy
limits:
  machine: one build or render at a time, at low priority
  checks: about a minute for the ones run on every change
  tries: three rounds on one surface, then it's an estimate
  hands off: source scans and photos, and anything already sent to the shop
```

The last word on a size is the YAML with its `source`, not this page. When the two disagree, fix
the brief or say why in the pull request.

**Where each line ends up:** frame, evidence and tolerances in `model/house.yaml`; joints and
motion in the [geometry check](geometry-check.md); acceptance in `make check` and the [look
record](look.md); must-not-touch limits in permissions, because prose doesn't stop anyone.
