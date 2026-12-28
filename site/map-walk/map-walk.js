// map-walk.js: from a tap on the mini map to standing there. It finds the floor where the map doesn't
// know it, starts Walk, and tells the map where the camera is. Plain JS; three.js is passed in.
//
//   import {mapWalk} from './map-walk/map-walk.js';
//   const toWalk = mapWalk({
//     THREE, camera, controls,       // controls: what mountControls() returned (viewer-controls/)
//     data,                          // the map's data, the same object mountMinimap() gets
//     root: () => model,             // what a ray down can land on: an object, a list, or a function giving either
//     up: [0, -1],                   // which way the map's up points on the ground: scene [x, z]. The default is
//                                    //   the +Y of a Z-up model exported to glTF; its right is 90 degrees clockwise
//     before(spot) {},               // about to go: lift a plan cut, stop a tour, close a card
//     say(text) {},                  // the page's toast: "No ground to stand on there"
//     solid: (hit, storey) => true,  // what can hold you up; left out, everything but glass
//     ground: (x, z, top) => y,      // ground the model doesn't hold (a height grid), scene coordinates; or null
//   });
//   const map = mountMinimap({data, pose: toWalk.pose, go: toWalk.go, say, storageKey: '...'});
//   toWalk.groundAt(x, y)            // the floor there, map coordinates; null when there's none

const glass = m => !!m?.transparent && m.opacity < 0.9;
const materialOf = h => { const m = [].concat(h.object.material); return m[h.face.materialIndex] ?? m[0]; };
const shown = o => { for (; o; o = o.parent) if (!o.visible) return false; return true; };   // three's raycaster ignores `visible`
const SKY = 5000;   // a ray down starts higher than any site
const DECK = 0.5;   // a deck or a porch floor is thinner than this

export function mapWalk({THREE, camera, controls, root, data = null, up: [ux, uz] = [0, -1], headroom = 1.9,
  solid = h => !glass(materialOf(h)), ground = null, before = null, say = null}) {
  const rx = -uz, rz = ux;   // the map's right on the ground
  const scene = (x, y, height) => [x * rx + y * ux, height, x * rz + y * uz];
  const ray = new THREE.Raycaster(), down = new THREE.Vector3(0, -1, 0), v = new THREE.Vector3(), turn = new THREE.Matrix3();

  // The lowest surface that faces up and has headroom over it. Lowest, so under a porch roof you land
  // on the porch and not on its roof. Faces up, so never the underside of something: in a double-sided
  // model that is a surface too, and under anything taller than a person it would have the headroom.
  // Headroom, so on a landing you stand on the landing and not in the ground just under it.
  // With none, up onto what covers you: the top of the thing you would be inside, where you can stand on
  // it, or the next floor if it's a low deck away. Any other next floor is a roof over the bush you tapped.
  // `storey` is the floor height of the storey a place belongs to: a surface within a metre of it wins,
  // even with something low over it.
  function groundAt(x, y, storey = null) {
    const [sx, , sz] = scene(x, y, 0), found = [];
    ray.set(v.set(sx, SKY, sz), down);
    ray.layers.mask = camera.layers.mask;   // a design state that isn't on show holds nobody up
    for (const h of ray.intersectObjects([].concat((typeof root === 'function' ? root() : root) ?? []), true)) {
      if (!h.face || !shown(h.object) || !solid(h, storey)) continue;
      // faces: 1 is up, 0 a wall, -1 an underside, however unevenly the part is scaled
      found.push({y: h.point.y, faces: v.copy(h.face.normal).applyNormalMatrix(turn.getNormalMatrix(h.object.matrixWorld)).y, of: h.object});
    }
    const g = ground?.(sx, sz, SKY);
    if (g != null) found.push({y: g, faces: 1, of: null});
    const height = f => f.y + (f.faces < -0.5 ? 0.001 : 0);   // an underside flush with the ground lies on it
    found.sort((a, b) => height(b) - height(a));              // from the sky down
    const floors = [], fits = f => !f.over || f.over.y - f.y >= headroom;
    found.forEach((f, i) => { if (f.faces > 0.5) floors.push({...f, over: found[i - 1]}); });
    if (storey != null) {
      const off = f => Math.abs(f.y - storey), here = floors.filter(f => off(f) < 1).sort((a, b) => fits(b) - fits(a) || off(a) - off(b));
      if (here.length) return here[0].y;
    }
    for (let k = floors.length - 1; k >= 0; k--) {
      const f = floors[k], next = floors[k - 1];
      if (!next || fits(f)) return f.y;
      const top = f.over.faces < -0.5 && floors.slice(0, k).findLast(o => o.of === f.over.of && fits(o));
      if (top) return top.y;
      if (next.y - f.y >= headroom + DECK) return f.y;
    }
    return null;
  }

  // The map's go(spot): stand there, on the floor the map gives or the one under that spot.
  function go(spot) {
    before?.(spot);
    const level = data?.places?.find(p => p.id === spot.id)?.level;
    const floor = spot.floor ?? groundAt(spot.x, spot.y, data?.floors?.[level] ?? null);
    if (floor == null) { say?.('No ground to stand on there'); return; }
    const y = floor + spot.eye, look = spot.look && Math.hypot(spot.look[0] - spot.x, spot.look[1] - spot.y) > 0.05 ? spot.look : [spot.x, spot.y + 1];
    controls.walk.start({eye: scene(spot.x, spot.y, y), target: scene(look[0], look[1], y), floor});
  }

  // The map's pose(): where the camera is, and its heading clockwise from the map's up. Looking straight
  // down (a plan) or up, forward has no direction on the ground: the top of the screen stands in for it.
  function pose() {
    camera.getWorldDirection(v);
    if (Math.abs(v.y) > 0.99) { const s = v.y < 0 ? 1 : -1; v.set(0, s, 0).transformDirection(camera.matrixWorld); }
    const {x, z} = camera.position;
    return {x: x * rx + z * rz, y: x * ux + z * uz, heading: Math.atan2(v.x * rx + v.z * rz, v.x * ux + v.z * uz) * 180 / Math.PI};
  }
  return {pose, go, groundAt};
}
