# map-walk

From a tap on the mini map to standing there. The map (`minimap/`) knows the plan and the rooms' floors
but nothing about three.js; the controls (`viewer-controls/`) walk but know nothing of the map. This is
the piece between them: it finds the floor where the map doesn't know it, starts Walk, and tells the map
where the camera is.

## Use

```js
import {mountMinimap} from './minimap/minimap.js';
import {mapWalk} from './map-walk/map-walk.js';

const toWalk = mapWalk({
  THREE, camera, controls,
  data: contract.minimap,              // the same object the map gets
  root: () => model,                   // what can hold you up: an object, a list of meshes, or a function
  before(spot) { stopTour(); liftPlanCut(); closePanel(); },
  say: toast,                          // "No ground to stand on there"
});
const map = mountMinimap({data: contract.minimap, pose: toWalk.pose, go: toWalk.go, say: toast, storageKey: 'minimap-example'});
```

It returns `{pose, go, groundAt}`: `pose` and `go` are what `mountMinimap()` takes, and `groundAt(x, y)` is
the height of the floor at a point of the map, or null.

`before` runs before the ground is looked for. Whatever a view has hidden (a storey, a ceiling) should be
back by then: what is hidden holds nobody up.

## Which floor

One ray, straight down, and then **the lowest surface that faces up and has 1.9 m of headroom over it**:

- **Lowest**, so under a porch roof you stand on the porch and not on its roof.
- **Faces up**, so never on the underside of something. In a double-sided model that is a surface too, and
  under a hollow block taller than a person it is the lowest one with headroom: you'd stand inside the
  neighbor's house. Testing that a surface is level isn't enough. An underside is level.
- **Headroom**, so on a landing you stand on the landing and not in the ground just under it.

Where nothing low enough has the headroom:

- Under a slab, a landing or a low deck: up onto it.
- Inside something tall and hollow (a chimney, a shed): on top of it, if there's room to stand.
- In a bush by the wall, with a roof overhead: down there with the bush, never up on the roof.

Hidden things, layers the camera doesn't show, and glass don't count. A place that belongs to a storey (its
`level`, with the height in the map data's `floors`) takes the surface within a meter of that floor, so an
upstairs deck doesn't put you in the yard.

## Options

| Option | Default | |
|---|---|---|
| `up` | `[0, -1]` | which way the map's up points on the ground, as scene [x, z]. The default is the +Y of a Z-up model exported to glTF. A map drawn with +X up is `[1, 0]` |
| `solid(hit, storey)` | all but glass (see-through under 0.9) | what can hold you up. When `root` is a list you picked by hand, pass `() => true`: a see-through deck may well be a floor |
| `ground(x, z, top)` | none | ground the model doesn't hold, such as a height grid or a scan (`surfaceGrid()` in `footing/`), in scene coordinates |
| `headroom` | 1.9 | meters |

On a site with a scan or stairs, give it the same floors that Walk stands on: `root: () => floorMeshes`,
and the same `ground`.

Something a site knows better (a ramp that the map calls flat) goes in front of `go`:

```js
go: spot => toWalk.go(spot.id === 'ramp' ? {...spot, floor: toWalk.groundAt(spot.x, spot.y)} : spot)
```

## Tests

`node --test tools/check_map_walk.mjs`: each rule on a small scene that breaks without it, and a round trip
for each way the map can be turned. `uv run tools/check_minimap.py URL`: taps rooms and places in a browser.
