# footing

What holds you up and what stops you on foot, for a model where the controls' own rays aren't enough:

- **the ground is a scan**, half a million triangles, too many to test on every step;
- **there are stairs and steps** to climb one at a time, and cracks in a porch to step over;
- **doors should stand open**, and what a view has hidden should neither hold you nor stop you.

Without any of that, leave it out: `viewer-controls/` finds floors and walls by itself.

## Use

```js
import {footing, surfaceGrid} from './footing/footing.js';

const terrain = surfaceGrid(THREE, scan);          // once, when the scan has loaded
const feet = footing({
  THREE, camera,
  floors: () => floorMeshes,                       // floors, stairs, decks; not roofs or ceilings
  walls: () => wallMeshes,                         // walls, rails, counters; no doors, so they stand open
  ground: (x, z, top) => terrain?.(x, z, top),
});
mountControls({..., tuning: {floorEvery: 0}, hooks: {floor: feet.floor, walled: feet.walled}});
```

Put every mesh in the lists, the hidden ones too, and build them once. Each question asks what is on show at
that moment. A list made while a floor plan hid the upstairs would never have an upstairs.

`floorEvery: 0` asks for the floor on every frame. Do that only when a question is cheap.

## What it does

| | |
|---|---|
| `surfaceGrid(THREE, root)` | any mesh as ground: `(x, z, top)` gives the highest near-level surface at or under `top`, or null. It sorts the triangles into 2 m squares once, and then a question looks at a few dozen. Either winding counts, since a scan's triangles don't reliably face up. Null when there are no triangles |
| `floorAt(x, z, top)` | the highest surface at or under `top` that faces up: `{y, object}`, `object` null for the ground |
| `supportAt(x, z, feet)` | what you stand on: the floor under you, up to one step (0.35 m) higher. Where it falls away by more than that, the highest floor under the edge of your feet, so you step over a narrow gap |
| `blocked(x, z, feet, dx, dz)` | does a wall stop that move, at the knee or the chest |
| `standing([x, y, floor, heading, pitch])` | a place on foot in the model's frame, as `walk.start()` takes it. A null floor stands on the highest thing |
| `floor`, `walled` | the two hooks. You can't walk off the edge of the ground either |

`eye`, `step`, `knee`, `chest` and `radius` are options, in meters.

**Ground that shouldn't count somewhere** (a scan that also caught the porch, where the model has a better
one): `ground(x, z, top, on)` hears what the floors gave there, `{y, object}` or null, and can return null.

Which storey you're on, which doors are open and when a scan is worth loading stay with the site.

## Cost

On two houses of 130 and 280 floor meshes, each on scanned ground: about 0.1 s to build the grid, and 0.1 ms a
question on a desktop.

## Tests

`node --test tools/check_footing.mjs`: a scan against a ray through it, steps up and down, a crack, a hidden
storey, another design's walls, the edge of the ground.
