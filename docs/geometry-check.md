# The geometry check: do the parts fit?

A render hides the mistakes a builder would find first: a shelf an inch off its bracket, a wall
run through another wall, a door that slides into its own frame, two faces in one plane that
flicker as you orbit. `tools/geometry_check.py` finds them in the numbers.

```
$ make geometry
size 80 x 147 x 24.1 ft (x, y, z)
ok   31983 solids in 23 scenes, 476 motion poses: 0 failing, 0 known, 5659 intended, 0 stale, 5758 under tolerance, 7.2 s
     47 built GLBs hold the same solids in the same places
```

| Check | Fails when |
| --- | --- |
| `input` | A piece is open, inside out, empty, or shares its name; there are no pieces, or fewer than you said to expect; the whole thing isn't the size of a building, so the units are probably wrong |
| `overlap` | Two solids share more than 0.01 in³ and at their deepest are more than 1/16" into each other, or more than half the thinner one's thickness. One inside the other always fails |
| `coplanar` | Two solids of different material have over 1/2 in² of face in one plane, where nothing covers it: they flicker. Same material is a note |
| `support` | A piece isn't connected to the ground through things that touch (closer than 1/16"). Loose bodies in one piece are checked one by one |
| `motion` | A moving part hits something at either end, at any pose, or between two poses |
| `clearance` | A gap you asked for is too small |
| `ledger` | An exception matches nothing any more (`--strict`) |

It works on solids one at a time, so it reads the parts as the generator makes them, before they
are merged by material. `Part.add(material, mesh, name)` in `build.py` keeps that list; without a
name, a piece is called after the function that made it.

## Use it here

`make geometry` runs `model/geometry.py`, and `make check` includes it. It puts the house together
the way the viewer would, for the proposed state, the existing one, and enough others that every
pair of choices appears somewhere: 23 houses in place of 768. A porch that is fine alone can still
run into one of the claddings. In each one the rear door opens all the way. Then it opens the
GLBs those houses load and finds every solid again, in the same place to a thousandth of an inch,
so nothing got lost or moved on the way to the file.
Everything it found is in `out/geometry.json`.

When it fails, fix the generator. If the joint is deliberate, put it in the ledger.

A new `kind: range` option moves something, so it needs a line in `MOTIONS` in
`model/geometry.py`. Without one the check refuses to run.

## The ledger

`model/geometry-ledger.yaml` lists the exceptions. Each is a joint someone looked at:

```yaml
- a: house/ground
  b: porch/walk
  kind: intended        # or known: a real defect, not fixed yet
  reason: The concrete walk is let 1/2" into the ground, and the ground is one flat slab with no hole cut for it.
  max_volume: 1140      # in3, and max_depth with it if you like (in); or max_area (in2, flicker), max_gap (in, a floating part)
```

- `a` and `b` are names, with `*` and `?`. `material:`, `layer:` and `group:` match those instead.
  Order doesn't matter. `same_group: true` keeps an entry to pieces of one group.
- The limit is the size it had. If the joint grows, it fails again. One entry for parts of very
  different size is loose: its limit is the biggest one's, and a small joint can double under it.
  Split it, or add `max_depth`.
- `known` is printed on every run, so a defect someone decided to live with doesn't disappear.
- An entry with nothing left to excuse is stale. Take it out.
- Two patterns with no name in them (`*`, `*/*`) are refused. So is an entry with no reason.

Don't paste the first run's failures in. The first run on this house listed 294 overlaps and 185
floating pieces in the default options alone. Almost all came from a dozen generators and were
better fixed: a party wall through the rear wall (white stripes in the brick), a fence 1/2" off the
ground, a concrete sill under each door, siding that ran behind its own trim. What is left is four kinds of joint.

Look at the pictures from before and after as well. Fixing the joints is what showed three things
the check can't see: bare brick in a band over every window with siding, roof seams that ran level
over a sloped roof, and a porch guard that stopped a foot short of the house.

## Use it in another project

Copy `tools/geometry_check.py`. It is one file, it imports nothing from here, and it needs only
numpy and manifold3d 4 (plus pyyaml for a YAML ledger and trimesh to read a GLB). Note the commit
you took it from, and fix bugs here so every copy gets them.

Then write an adapter, which is the part that knows your model:

```python
import geometry_check as gc

pieces = [gc.Piece("ground", verts, faces, ground=True),
          gc.Piece("kitchen/shelf", verts, faces, material="oak"),
          gc.Piece("kitchen/lamp", verts, faces, attached_to={"to": "kitchen/ceiling", "max_gap": 2})]
door = gc.Motion("door", ["hall/door/*"], axis=(0, 0, 1), point=(34, 0, 0), angle=90,
                 expect=[gc.Expect("hall/door/latch", "hall/frame*", "the latch sits in the strike", max_volume=0.5)])
aisle = gc.Clearance("kitchen/counter", "kitchen/island", 36, "room to pass")
scene = gc.Scene(gc.unique_ids(pieces), units="in", motions=[door], clearances=[aisle], min_pieces=200)
report = gc.check(scene, gc.load_ledger("geometry-ledger.yaml"), strict=True)
print(report.text())
sys.exit(0 if report.ok else 1)
```

- **Units.** Say `"in"` or `"m"`. Vertices, travel, hinge points and `ground_z` are in that unit, Z
  up. Tolerances, ledger limits, `max_gap` and clearances are always inches. Reported sizes are
  inches; reported places are in your unit.
- **Size.** The report starts with the size in feet: read it. A longest side outside 6 to 1200 ft
  fails, because meters read as inches make every overlap and gap too small to see. For one cabinet,
  or a long site, set `size_ft=(1, 12)`.
- **Ground.** Mark the pieces that are the ground, or pass `ground_z`: a height, or a function of
  points for terrain. Anything that meets that surface is standing on it. A part wholly below it
  isn't, so a lamp in a cellar needs the cellar floor; mark buried pipes and footings as ground.
- **`attached_to`** is for a thing that really hangs across air, like a pendant whose cord you
  didn't model. A part that should touch shouldn't have one. They are listed on every run.
- **`sheet=True`** is for an open surface on purpose (terrain, a rug). It is checked for flicker
  only, and listed on every run.
- **`min_pieces`** is a number a little under what you have. It catches an export that lost half.
- **Several option states:** pass a list of scenes. Work repeated between them is done once.
- **Motion.** A slide has `axis` and `travel`; a hinge has `point`, `axis` and `angle`. Contacts are
  excused only by naming the pair, with the most they may share (`max_volume`), even ones already
  there at rest.

### From Blender

Blender's Python has numpy but not manifold3d. Export there, check outside:

```python
import bpy, numpy as np, geometry_check as gc

pieces, deps = [], bpy.context.evaluated_depsgraph_get()
for ob in bpy.context.scene.objects:
    if ob.type != "MESH" or ob.hide_render:
        continue
    ev = ob.evaluated_get(deps)          # with its modifiers applied
    me = ev.to_mesh()
    me.calc_loop_triangles()
    v, f = np.empty(len(me.vertices) * 3), np.empty(len(me.loop_triangles) * 3, int)
    me.vertices.foreach_get("co", v)
    me.loop_triangles.foreach_get("vertices", f)
    M = np.array(ob.matrix_world)
    v, f = v.reshape(-1, 3) @ M[:3, :3].T + M[:3, 3], f.reshape(-1, 3)
    if np.linalg.det(M[:3, :3]) < 0:     # a mirrored object
        f = f[:, ::-1]
    pieces.append(gc.Piece(ob.name, v, f, material=ob.active_material.name if ob.active_material else "",
                           layer=ob.users_collection[0].name, ground=ob.name.startswith("ground")))
    ev.to_mesh_clear()
gc.save_pieces("pieces.npz", pieces, "m", min_pieces=200)
```

```
uv run tools/geometry_check.py pieces.npz --ledger ledger.yaml --motions motions.yaml --json report.json --strict
```

A motion file is a list with the same names as `Motion`:

```yaml
- {name: drawer, moves: ["desk/drawer/*"], axis: [0, -1, 0], travel: 0.45,
   expect: [{a: "desk/drawer/*", b: desk/runner, reason: rides on the runner, max_volume: 0.2}]}
```

An object with loose parts is one piece here, and each part is checked by itself: `Chair (body 3)`.
The object's own name in a ledger matches them all, and `same_group: true` keeps an entry to the
joints inside one object.

### From a GLB

`uv run tools/geometry_check.py house.glb --ground 'ground*' --min-pieces 300` splits each node
into its separate bodies. It is second best: a file merged by material has lost its part names, so
a ledger can only say `glass#12`. It turns glTF's Y up to Z up. It refuses a file it would misread
without an error: packed with Draco or meshopt (reads as zeros), GPU instancing (one copy of many),
quantized or sparse positions, skins, or any required extension it doesn't know. Check the file
before that step.

## How it sees between two poses

A post 3/4" wide sits near the latch of a 36" door. Test the door every 5 degrees and it goes past
the post without a word. So the check also tests the space between each pose and the next: the convex
hull of the two, for a convex part. For any other shape it uses the hull of each surface triangle at
both poses, because a hull would fill in the inside of an L. Steps are 1" at the far tip, and small enough
that the hull is within 1/200" of a hinge's true arc.

## What it won't catch

- **Wrong but touching.** Connected isn't held up. A beam resting on one corner passes, and so does
  a deck hung on nothing but its railing.
- **Missing things.** No hinge, no gutter, no stair to the door: it only sees what is there.
- **Anything only a photo shows.** Wrong size, wrong color, wrong place, a window that isn't there.
- **Too close.** 1/2" between a door and a light switch passes unless you ask for a `Clearance`.
  Clearances are checked at rest, not in motion. For room to walk, where nobody can name the pair in
  advance, there is [walkways.md](walkways.md).
- **Moving parts against each other.** Each motion is run alone, with everything else at rest.
- **Open surfaces.** Sheets, scans, foliage. They are listed and not tested as solids.
- **A piece that runs through itself**, unless it is made of separate bodies.
- **Under tolerance.** 1/16" is right for a house. For joinery, pass a smaller `Tol`. A thin fin on
  a thick part counts as the thick part, so a 1/16" flange through a wall passes.
- **Flicker in a cut.** A section view opens walls and shows faces that normally touch something.
- **A wrong ledger entry.** Read them again when the model changes shape.

It says nothing about whether a structure is strong enough. That is an engineer's job.

## Who checks the checker

`tools/test_geometry_check.py` breaks things on purpose: a slider running the wrong way, a post
between two poses, a part lifted an inch, a box pushed in, a pipe inside a wall, open and inside-out
meshes, no input at all, a ledger entry that is stale and one whose joint grew. Each has to fail with
its own message. Sound parts have to pass. It then does the same to the example house: it reverses
each door, takes a door's motion away, lifts a fence board, and moves a built file.

A second set came from someone trying to get wrong geometry past it, and nine ways worked: a deep
peg behind a wide skim, a loose part inside one piece, a lamp floating in a cellar, a GLB with
instances, a 1/16" pane, an expected contact with no limit, a door that had lost its motion, a file
in the wrong place, and meters read as inches. Each is a test now. If you change the check, start
there, and have someone try to fool it.
