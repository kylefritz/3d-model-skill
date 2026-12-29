# Model: from numbers to a house

The model is a clean, editable house built from measured numbers. It isn't the scan:
scans are lumpy and stop where the phone stopped. The scan is the evidence the
numbers answer to.

```
scans + tape + drawings -> model/house.yaml (numbers + sources)
  -> model/build.py -> site/model/house.glb + site/options/*.glb + site/controls.json
  -> model/check.py -> the viewer
```

## Write numbers the way you measured them

`model/house.yaml` is in feet and inches, like a tape sketch: `9' 6"`, `5 1/2"`, `-2'`.
`build.py` converts to inches once on read and to meters once on export. Convert at
those two boundaries and nowhere else, and never rescale anything by eye.

Every group says where its numbers came from:

```yaml
wing:
  source: scan             # read off the LiDAR scan, good to about 1"
  width: 11'
```

Sources are `tape`, `scan`, `drawing`, `spec` (a manufacturer's sheet) or `estimate`.
`check.py` fails a group without one. Estimates are fine. The problem is an estimate
nobody labeled.

## Actual sizes, not nominal

A 6x6 post is 5 1/2". A 2x12 is 1 1/2" x 11 1/4". An LVL is 1 3/4" wide. Brick is 7 5/8" x
2 1/4" with a 3/8" joint, 3 courses to 8" ([BIA Tech Note 10](https://gobrick.com/media/file/10-dimensioning-and-estimating-brick-masonry.pdf)).
Old houses are worse: a 100-year-old joist is whatever it measures, often 2 1/2" x 6 1/2"
of old-growth that no modern size matches. Tape it, write it down, and never "round"
an old member to a 2x size. Where old and new meet (a sister on an old joist), model both.

## Generators, not hand-modeling

`build.py` is a small kit: `box`, a `Wall` with openings in its own (u, z, t)
coordinates, and generators that write onto a wall. Cladding, trim and windows are
written once in wall coordinates and work on any wall:

```python
def clad_lap(part, wall, spec):
    board, exposure, thick = 8.25, 7.0, 5 / 16        # HardiePlank 8 1/4" at 7" exposure
    face = trimmed(part, wall, proud=1.0)             # adds casings and corner boards; what's left is for siding
    z = wall.z0 + 1
    while z < wall.z1 - 0.5:
        for band in face.bands(0, wall.length, z, min(z + exposure, wall.z1)):   # around the windows and trim
            sloped(part, wall, "lap", band, z, exposure, thick * 2 + 0.05, thick)
        z += exposure
```

Parts butt against each other the way they are built: a stile stops at the rail, siding stops at
the casing. `make geometry` fails when two share a volume ([geometry-check.md](geometry-check.md)).

Real specs where there are real specs: lap siding exposure from
[James Hardie's table](https://pages.jameshardie.com/rs/966-NNK-991/images/RS23624_HS2412_National_Product_Catalog_1024.pdf),
2 1/2" battens from the [HardieTrim spec](https://www.buildsite.com/pdf/jameshardie/HardiePanel-Vertical-Siding-Guide-Specifications-2197443.pdf),
shingle exposure inside the [Cedar Bureau's](https://www.cedarbureau.org/wp-content/uploads/2020/05/page-16-Sidewall-Application-Guidelines.pdf)
limits, the door from each maker's sheet (`model/doors.yaml`).

Material names are the hooks for parameters: `paint.body`, `paint.trim`, `porch.floor`.
Name them for the paint they wear, not the object (see [parameters.md](parameters.md)).

The real project this came from uses Blender as the editable master, with Python
generators writing into the `.blend` and an exporter writing GLBs. The idea is the
same. Plain Python + [trimesh](https://trimesh.org) is here because it runs in CI with no
installs, and it's enough for a house made of boxes.

## Where on Earth

`site:` in `house.yaml` places the model: an `anchor` latitude/longitude for the origin, a
`y_bearing` (the compass bearing of +Y, front wall toward the yard) and a `lot_depth`. The
viewer uses them for the compass, the real sun and the lot lines. The example's anchor is
NYC City Hall, deliberately not a real house. For your own, take the bearing from a map
(the angle of the party wall) and check it against a shadow photo with a known time.

## Site, terrain and sun

For a house with land around it, the ground is public data: a 1 m lidar DEM (USGS 3DEP in
the US) for the core, a coarser ring for the hills, aerial imagery draped on it. Keep the
rasters out of git.

- **Carve the ground under every floor** (a list of polygon and z), and push it below
  cellars. Otherwise the slope pokes through a raised floor or floods the cellar. Don't
  draw ground or terrain layers (lidar points, scan scraps) inside the house footprint at
  all, so none of them can cover a basement floor.
- **Mask no-data.** A DEM sampled past its edge returns its no-data value; read as a
  height, it sent a property line hundreds of metres into the ground, and because the line
  was drawn on top it showed from every view. Fall back to the coarser raster there, and
  depth-test lines.
- **Low decks are classed as ground** in lidar. Search level patches in every class.
- **Trees** come from canopy-height peaks; drop peaks over roofs, decks and roads (those
  are structures). Draw them as forms, not a point layer: a trunk, a few limbs and a crown
  in leaf, faint enough to see the house through; a conifer is a trunk and stacked cones.
  Never bare branches, even if the lidar was flown in winter: bare trees look sad.
  **Trees never block the view of the model.** Fade or cut, whole, any tree between
  the camera and the orbit target or close to the camera. Tag each tree's vertices with its
  base (a vertex attribute, set once per tree) and decide in the vertex shader; never cut
  per vertex, because a sliced crown looks like a broken model. Hide a blocking tree in
  the colour pass only and leave it in the shadow pass: separate meshes get
  `colorWrite`/`depthWrite` off; merged geometry is cut in the main shader and given a
  `customDepthMaterial` without the cut. The view stays clear, the shadows stay right, and
  the cut never has to switch off for a sun study.
- **Sun and shadow.** A first-surface DSM blocks every ray under an overhanging crown, so
  model crowns as ellipsoids (base from canopy-return percentiles, top from the lidar) and
  solid structures as voxels. A crown drawn faint still shades like a full one in leaf
  season: give it an invisible, shadow-only crown. Horizons from a wide bare-earth DEM tell
  you how late the morning sun comes over a ridge.
- **Time series in local time:** never reshape a year of 5-minute steps into 288 per day.
  DST days have 23 and 25 hours and everything after shifts. Index by local date and
  minute.

## Evidence

- **Date every photo source, and prefer the newest.** Rooms get rebuilt and sheds get
  replaced; a model built from the most photos can be the old house. When photos disagree,
  say so and ask.
- **The owner beats inference.** Without a scan, room layout, stair direction and what's
  under the stair come from the owner's words. Ask one concrete question with options,
  expect corrections, and record each as `source: owner, <date>`.
- **Solve angles, don't eyeball them.** A furniture angle read by eye from a photo came out
  backwards. Fit a level camera to the photo (eye height, a few known points) and solve.
- **Measure twice.** A one-pixel-row misread of a threshold height (0.30 vs 0.69 m) went
  through three studies before anyone caught it. Check each number against a second scale
  (brick courses against a door) before it is used anywhere else.
- **Tag every number:** spec, measured, derived from a stated number, read off a picture,
  or chosen.
- **Check every top against what's above it.** Three different bugs were one mistake: a
  side-wall liner drawn full height poked through a sloped roof ("wings"), end walls stood
  above their roof as parapets, and partitions stopped at the eave and left a band of air
  under the ceiling. Clip each wall to the roof or ceiling over it, and look before
  blaming something else (the first guess was a tree).
- **Generators must handle the small case.** A stair of one step with no floor above was
  built as a minimum flight and became a block filling a doorway. Build 1-3 risers as
  real steps.
- **Accessories in the host's frame.** Something mounted on an object (an arm on a cart)
  is built in that object's origin and axes, so it moves with it. Collect the host's part
  bounding boxes first and route around them, check clearance numerically, then in a
  close-up from the mount's side. One placed object can carry several files (`with: [...]`)
  instead of baking the accessory into the host mesh. Primitives and a swept curve for a
  cable came to about 5k triangles.

## Existing and proposed

`existing:` in `options.yaml` is the house as measured: the old window instead of the
slider, the porch as built. Everything else is proposed. Model the existing condition
first, and date it.

A proposal is data on top of the measured plan (`proposals/<name>.yaml`: walls added and
removed, fixtures), applied by the same builder to the 3D model and the drawings. Reason
it from the services, not the floor area: where the stack and supply lines run, what's
reachable from below, where a dryer can vent. Say which of those nobody has seen.

## Close the loop

Don't trust a render, and don't trust yourself reading one. Every link has a check:

| Link | Check | Fails when |
| --- | --- | --- |
| Numbers to sources | `make check` | A group has no source |
| Spec sheet to model | `make check` | A door doesn't fit its rough opening, or the opening doesn't fit the wall |
| Code basics | `make check` | A riser over 7 3/4", a tread under 10", a baluster gap of 4" or more, a guard under 36" |
| Options to files | `make check` | Some combination of choices has no GLB |
| Parts to each other | `make geometry`, in `make check` ([geometry-check.md](geometry-check.md)) | Two parts overlap, a part floats, a door hits something on the way, two faces flicker |
| Room to walk | `make walkways`, in `make check` ([walkways.md](walkways.md)) | Furniture narrows the way between two rooms to under 32" |
| Traced plan to its picture | `tools/trace_plan.py` ([capture.md](capture.md#only-a-picture-of-a-plan)) | A wall in the table has no ink under it, or a drawn wall is in no row |
| Phone budget | `make check` | First load over 6 MB |
| Startup | `make startup` ([publish.md](publish.md#startup-shaders-not-megabytes)) | Over 12 shader programs, half as many again as the example needs in CI |
| Scan to model | `make demo-scan` / `tools/register_scan.py` | Residuals over what you said the scan is good for |
| Model to eye | `make look`, twice | The subject is cut off, a frame is black, or the [look record](look.md) leaves a defect open. The rest is reading the sheets |

The loop: change the YAML, `make check`, `make look`, read the sheets, write down what you see
([look.md](look.md)). Don't apply a scan reading
blind, because it might be a cabinet or a set of blinds. After three rounds on one surface, stop
and call it an estimate. Tuning a measured wall until it agrees is the failure to avoid.

## The bar

1. **True.** Every dimension has a source and the checks pass.
2. **Oriented.** One origin, fixed, written down.
3. **Opening by opening.** Every window and door has a frame, sash, sill and head, in place.
4. **Materials from photos.** No default gray. Painted stays painted.
5. **Estimates look like estimates.** Labeled in the YAML.
6. **Viewer.** Loads on a phone, every control works with a thumb, and the URL reopens the same look.

Keep level of detail and accuracy apart: a beautifully detailed window can still be 3" off.
