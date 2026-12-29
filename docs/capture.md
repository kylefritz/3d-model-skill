# Capture: scanning a house with a phone

You need an iPhone or iPad Pro with LiDAR (iPhone 12 Pro and later Pros), a free scanning
app, a tape measure and an afternoon. The scans are evidence, not the model: they tell
you where the walls are to about an inch, and they stop wherever the phone couldn't see.

## The app

I use **[Scaniverse](https://apps.apple.com/us/app/scaniverse-lidar-3d-scanner/id1541433223)**.
It's free, it processes on the phone, and one capture exports both a textured mesh (GLB)
and points (PLY). It also makes Gaussian splats (SPZ or PLY), which look great and measure badly.

| App | Exports | Good for |
| --- | --- | --- |
| [Scaniverse](https://www.nianticspatial.com/products/capture) | GLB, USDZ, FBX meshes; PLY, SPZ splats | Free. The default here |
| [Polycam](https://poly.cam/pricing) | glTF free; OBJ, PLY, LAS, DXF, floor plans on paid plans | Floor plans and documentation exports |
| [3d Scanner App](https://apps.apple.com/us/app/-/id1419913995) | GLB, OBJ, USDZ; PLY, LAS, PTS, XYZ points; DXF | The rawest point clouds |
| [Matterport](https://apps.apple.com/us/app/matterport-3d-capture/id701086043) | E57, OBJ, XYZ (paid) | Walkthrough tours; schematic floor plans |
| [RoomPlan](https://developer.apple.com/augmented-reality/roomplan) apps | USDZ with walls, doors, furniture as boxes | A quick parametric room, not a measured one |

Niantic describes Scaniverse output as "metric-scale". Trust it after you've checked it:
tape one long dimension in every scan (a wall, a door width) and compare.

## How to walk a scan

Sources: [Scaniverse's techniques page](https://www.nianticspatial.com/docs/scaniverse/techniques),
[Apple's RoomPlan session](https://developer.apple.com/videos/play/wwdc2022/10127/),
[Polycam on buildings](https://poly.cam/blog/how-to-scan-a-building-interior-exterior-and-multi-story-workflows)
and [on glass and mirrors](https://poly.cam/blog/how-to-handle-reflective-glass-and-mirrors-in-3d-scans).

1. **Short scans with overlap.** A scan per room or per facade, under 5 minutes each.
   "A shorter scan with strong coverage is more reliable than a longer scan with gaps."
   Start each one on something the last scan saw (a doorway, a window), so they can be
   tied together.
2. **Slow.** Moving too fast is the most common cause of a warped scan. Keep moving,
   even if very slowly; slow down further on stairs and in dark corners.
3. **Mind the range.** iPhone LiDAR reaches about 5 m. A second-floor cornice from the
   sidewalk is out of range: it comes from photos and the camera, not the laser, and is
   worth less.
4. **Exteriors as a loop.** Walk the perimeter pointing in, then walk it back the other
   way. Overcast light beats sun for facades.
5. **Glass, mirrors, blinds, dark paint.** Glass reads whatever is behind it, and a
   mirror makes a room twice as deep. Scan glass at an angle from several spots. Blinds
   and curtains return points that look like a wall. Open them, or know they're there.
   Very dark surfaces return little.
6. **Tape one thing per scan.** Write it on the sketch with where you measured it.
   That one number is how you'll know whether the scan's scale is right.

## Export both files

Export the **GLB** (photo-textured mesh) *and* the **PLY** (points) from the same scan.
They're the same capture in the same coordinates, so one registration fits both.

In Scaniverse, for each scan:

1. Tap the scan to open it.
2. Tap **Share**, then **Export Model**.
3. Pick **GLB** (color images) and send it to your laptop. AirDrop is quickest to a Mac;
   Files / iCloud Drive works for anything else.
4. Do it again on the same scan: **Share → Export Model → PLY** (point cloud), and send it.

AirDrop drops them in `~/Downloads`. Rename each pair to match
(`2026-09-11-rear-yard.glb`, `2026-09-11-rear-yard.ply`) and move them into `captures/`.

- Read the **texture** to tell what a thing is: brick or siding, old joist or new
  pressure-treated lumber, wall or the blinds in front of it.
- Read the **points** for where it is.

Name files for what they saw and when (`2026-09-11-rear-yard.glb`), and keep the originals.
If they live in git, use [Git LFS](https://git-lfs.com) and a `SHA256SUMS` file so a
changed scan is obvious.

## An app that logs its poses

Scaniverse stays the default. Some apps also save what the phone knew at each frame: where the
camera was, its lens, and the depth it saw. That's worth having when photos matter as much as
walls, since every keyframe is a reference photo whose camera is already solved. Polycam's raw
data and Record3D are two; [Nerfstudio's
list](https://docs.nerf.studio/quickstart/custom_dataset.html) has more and says which need LiDAR.

What a good bundle holds. Check for it before you leave the house:

| In the bundle | Why |
| --- | --- |
| **Keyframes**: full-size JPEGs, each with intrinsics (`fl_x`, `fl_y`, `cx`, `cy`, `w`, `h`) and a pose | The lens moves with focus, so per frame, not once |
| **`transforms.json`** in [Nerfstudio's layout](https://docs.nerf.studio/quickstart/data_conventions.html): `frames[]` with `file_path` and a 4x4 `transform_matrix`, camera to world | Splat trainers and most scripts read it as it is |
| **Depth** per keyframe in meters, with **confidence** | Throw out low confidence before measuring. Nerfstudio reads depth PNGs as millimeters: set `depth_unit_scale_factor` if yours aren't |
| **Planes**, classed (wall, floor, ceiling, door, window) with their extents | A first guess at the walls, and the floor to level on |
| **Coverage**: what was seen, how often, and what never was | A hole in the scan and a missing wall look the same later |
| **Points or a mesh**, in the same frame | For `register_scan.py` and the scan sheets |

With no textured GLB in the bundle, "export both files" becomes points plus keyframes: read what a
thing is off the photo, and where it is off the points.

**Axes.** Every one of these is a sign flip that still looks nearly right:

| From | Convention | To this repo |
| --- | --- | --- |
| ARKit world | right-handed, meters, +Y up | the model is Z up: (x, y, z) -> (x, -z, y), as Blender's glTF importer does |
| ARKit and Nerfstudio camera | OpenGL: x right, y up, looks along -z; poses are camera to world | as it is |
| COLMAP camera | x right, y down, looks along +z; poses are **world to camera** | `inverse(c2w @ diag(1, -1, -1, 1))` |

`from_pose()` and `colmap_pose()` in `tools/solve_camera.py` do these, and `check_refs.py` puts
200 random poses through both and through a hand-worked camera: the same pixel every time. ARKit's
matrices are stored by column, so one read by row comes out transposed; `from_pose()` refuses it.
One it can't catch: a transposed pose with the camera at the world's origin, usually a scan's first
frame, is still a valid rotation. Test on a later frame.
The image is in the sensor's orientation (landscape). Turn a portrait picture upright and you must
turn its intrinsics and its pose with it. Nerfstudio's own world is Z up and some exporters turn it
for you, so find which way is down in the points before you apply the first row.

**Keyframes as reference photos.** Register the points as usual, then move the poses with the same
transform:

```python
import json
import numpy as np
from solve_camera import Y_UP_TO_Z_UP, from_pose     # run from tools/

shot = json.load(open("transforms.json"))
fit = np.array(json.load(open("out/rear.json"))["transform"])   # register_scan.py's: raw scan to the GLB, both Y up
to_model = Y_UP_TO_Z_UP @ fit                        # then the GLB to the model's own Z up
for f in shot["frames"]:
    lens = {**shot, **f}                             # per-frame intrinsics win over the shared ones
    cam = from_pose(np.array(f["transform_matrix"]), to_model)
    print(f["file_path"], cam, "fpx", lens["fl_x"], "width", lens["w"])
```

Those go into `model/refs/<part>.yaml` as `at`, `heading`, `pitch`, `roll`, `fpx` and `width`.
Still measure `fit_px`, against a few known corners in each picture: the pose drifts along a scan,
and the viewer's camera has the lens dead center while `cx`, `cy` are some pixels off. Pick one
sharp keyframe per wall, not all 300, and leave out any with people in it.

**With known poses, have COLMAP triangulate first.** The poses go in as a model with an empty
`points3D.txt`, with image ids that match the database; then features, matches and
`point_triangulator`, and then dense stereo, which uses those points to choose neighbors and
depth ranges. You can skip the points, but then you set each image's neighbors and depth range by hand ([COLMAP's FAQ](https://colmap.github.io/faq.html)). It gives you more points, not a
new scale: the scale is the phone's.

**Without LiDAR**, a phone still tracks its own motion in meters, but nothing checks that scale.
Tape one length of 3 m (10 ft) or more that the scan can see end to end, and compare. A short
length hides the error: 2% is 3/4 in on a door and 5 in across a 20 ft room.

## Register scans to one frame

Pick an origin that won't move: the outside face of a masonry wall at finished floor is
good. Write it down. Never move it later, because every scan, drawing and number hangs off it.

`tools/register_scan.py` does what you'd do by hand in [CloudCompare](https://github.com/CloudCompare/CloudCompare):

1. **Level** each scan on its biggest floor plane. Phones drift in tilt more than anything.
2. **Coarse align.** FPFH features + RANSAC, tried a few times and judged by ICP fitness.
   When that fails (it will, on scans that are mostly flat walls), pick 3 matching points
   by eye and pass the transform with `--seed`.
3. **Refine** with [point-to-plane ICP](https://www.open3d.org/docs/release/tutorial/pipelines/icp_registration.html).
4. **Measure** the distance from every scan point to the model, and write a colored
   `-deviation.ply`: green fits, red is something the model doesn't explain yet.

Try it without a phone. The demo cuts a noisy partial "scan" out of the example house,
throws it 2 m off and 25 degrees around, and finds it again:

```
$ make demo-scan
 "leveled_by_degrees": 2.8,
 "median_cm": 0.64,
 "p90_cm": 1.59,
 "within_3cm": 0.998,
 "demo_translation_error_cm": 0.26,
 "demo_rotation_error_deg": 0.015
```

Then look at it against the model, cut in the same places:

```
$ uv run tools/scan_sheets.py out/rear-deviation.ply
out/scan-sheets/plan-first-floor-plan.png
out/scan-sheets/plan-second-floor-plan.png
out/scan-sheets/section-long.png
```

![Scan vs model, long section](img/scan-sheet-section.png)

Black is scan points in a band around each cut, red is the model cut at the same height,
on a 1' grid, with the median distance printed underneath. A wall the scan sees 3" from where
the model puts it is either a measurement to fix or furniture to ignore. The sheets don't
know which; you do. The viewer can also show the scan as a point layer over a ghosted
model (Evidence & site).

Lessons from real scans:

- **Rules break; seeds don't.** Finding features by rule ("the biggest vertical plane is
  the back wall") fails when the neighbor's wall is coplanar with yours or blinds
  return a fake wall. When that happens, pick the features by eye on a rendered sheet,
  save them as seeds, and let the script measure from the seeds.
- **Register on features, not on the cloud's center.** A window center and a transom
  head are better datums than the middle of a lumpy point cloud.
- **Chain what can't see the datum.** A street-side scan that never sees the rear wall
  gets tied in through an interior scan that sees both.
- **Write down the residual** next to the transform. "Rear good to about 1", street end
  about 3" in Z" is a real result. Don't claim better.
- **Scan into scan by agreement.** Fitting an inside scan into an outside one on square
  rooms is ambiguous by quarter turns; a rule-based fit picked the wrong one. Match
  features nobody can confuse (window glass), let two or three independent pickers choose
  them, fit where they agree, and have a fresh verifier check it.
- **Bend a drifting loop.** A long exterior loop can drift most of a metre at its far end.
  Pin the walls the inside scan fixes and bend the rest onto them with a stiff spline, no
  extrapolation, rather than keeping a rigid fit with a big residual.
- **Georeference on roof edges.** Public lidar's first returns give roof edges and the
  ridge; fit the model's roof to them (a few tens of cm is typical) and check its height
  against ground returns.

## Only a picture of a plan

A listing's floor plan, a scan of an old drawing, a photo of a sketch. Don't model from it. Read
every wall and opening into a table first, with a source per row, and lay the table back over the
picture:

```
uv run tools/trace_plan.py plan.jpg trace.yaml --out out/trace.png
```

![A traced plan over its picture: outside walls green, one partition red a foot from where it is drawn, and the drawn partition orange because no row covers it](img/trace-plan.png)

Green is a wall with ink under it. Red has none, and orange is a thick line no row covers. It exits 1
while there is either. Fix the numbers and run it again; only then write `house.yaml`. The format is at
the top of the tool. It checks place, not scale, so give it a second known length (`check:`), and
tape one wall if you can get in.

## No scan

A house can be modelled with no scan at all, from public lidar, the assessor's sketch, the
owner and photos:

- Footprint, ridge and eave heights from lidar first returns and a canopy-height model.
- Sizes from known objects in photos: an 80" door, a 16x7' garage door, siding or brick
  courses, a 48x40" pallet. Write the error bar into the source (`estimate ±12"`).
- Layout from the owner: ask one concrete question with options, record the answer with
  a date, and expect corrections.
- Find the reference photos fast with an image-embedding search over the photo library
  ("water totes" against a local index), date each one, and prefer the newest.

## What's new (late 2026)

None of these replace a tape measure. They're worth knowing about:

- **Gaussian splatting** ([paper](https://arxiv.org/abs/2308.04079),
  [project](https://repo-sam.inria.fr/fungraph/3d-gaussian-splatting/)) makes
  photoreal captures. Edit them in [SuperSplat](https://superspl.at/editor) and show them
  in three.js with [Spark](https://sparkjs.dev/). A splat next to the clean model works
  well as an "existing" view. Train your own with
  [gsplat](https://github.com/nerfstudio-project/gsplat) / [Nerfstudio](https://nerf.studio/).
- **Photos to geometry without LiDAR:** [COLMAP](https://colmap.github.io/) (now includes
  GLOMAP's global mapper), and the feed-forward models
  [DUSt3R](https://github.com/naver/dust3r), [MASt3R](https://github.com/naver/mast3r) and
  [VGGT](https://vgg-t.github.io/) (CVPR 2025 best paper), plus
  [π³](https://arxiv.org/abs/2507.13347). Good for a facade that's out of LiDAR range.
- **Photogrammetry apps:** [Apple Object Capture](https://developer.apple.com/documentation/realitykit/realitykit-object-capture),
  [RealityScan](https://www.realityscan.com/).
- **Scan to floor plan:** [RoomFormer](https://arxiv.org/abs/2211.15658),
  [SpatialLM](https://manycore-research.github.io/SpatialLM/) (an LLM that writes a
  structured layout from a point cloud), [CAGE](https://arxiv.org/abs/2509.15459).
