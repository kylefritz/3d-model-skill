# Walkways: can a person get through?

The [geometry check](geometry-check.md) asks whether parts touch. A sofa 20" from a radiator touches
nothing, and it is still the thing you'd want to know before buying the sofa. `tools/walkways.py`
measures the space between parts.

```
$ make walkways
ok     first floor: front of the living room to the dining room: 48"
...
narrow second floor: back bedroom to the study: 31.5" at (135.8, 371.2), between house/doorway-casing#1 and house/back-wall#3
ok: 6 routes, 0 narrowed by furniture to under 32"
```

It lays a floor out on a half inch grid, marks everything that stands between 5" and 76" above it, and
finds the widest route from one spot to another: the largest round thing you could roll along it. Then
it does it again without the furniture.

| Word | Means |
| --- | --- |
| `ok` | At least `min_width`, 32" unless you say otherwise |
| `narrow` | Less, and the building itself is that narrow: an old doorway. Reported, never failed |
| `FAIL` | The furniture makes it narrower than the building does, and under `min_width` |
| `known` | A pinch someone accepted, with a reason. Narrower than that and it fails again |

The line says where the tightest point is and which two parts make it. `--svg` draws the floors with a
circle at each, as wide as the way through.

The first run on this example found the dresser and the bed 30" apart on the only way through the front
bedroom. The floor diagram had shown them that way all along.

## Use it in another project

Copy `tools/walkways.py` with `tools/geometry_check.py`; it takes the same `Scene`. It needs scipy.

```python
import walkways as ww

floor = ww.Level("first", 0, area=((0, 0), (192, 552)), routes=[
    ww.Route("front door to the stove", (30, 18), (120, 400)),
    ww.Route("hall to the far side of the bed", (60, 210), (150, 260))])
report = ww.check(scene, [floor], movable=["furniture/*"], ignore=["*/door-leaf"], svg="out/walkways.svg",
                  known=[{"route": "first: hall to the far side of the bed", "width": 24, "reason": "one person sleeps there"}])
```

- **Routes go where people go**: both sides of the bed, the desk, the stove, the tub, the way out. A
  route from door to door misses the corner you can't reach.
- **Put the ends in doorways or on open floor.** An end a foot from a wall is only two feet wide itself.
- **`movable` is what someone could move.** Radiators and islands are the building.
- **`ignore` the door leaves.** The geometry check swings them. Here they'd block their own doorway.
- **Give an `area`**, or the way round through the yard counts.
- **A narrow door hides what's behind it.** A route through a 27" door can't report a 28" pinch further
  on. Start a second route past the door.

## What 32" is

About the 80 cm people use as a rule of thumb for walking past furniture without turning. It isn't a code
check. Accessibility and exit widths are different numbers, measured differently: look those up for the
place and the building, and pass your own `min_width`.

It doesn't know that a chair gets pulled out, a drawer opens or a door stands open in the way. Widths are
good to about 1", and never better than the furniture's own positions.

`tools/test_walkways.py` checks it on rooms with a known answer and on each thing that should fail.
