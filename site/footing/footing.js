// footing.js: what holds you up and what stops you on foot, for a model the controls' own rays aren't enough for:
// ground that is a scan of half a million triangles, steps to climb, cracks to step over, doors that stay open.
// Plain JS; three.js is passed in.
//
//   import {footing, surfaceGrid} from './footing/footing.js';
//   const terrain = surfaceGrid(THREE, scan);          // once, when it has loaded; null when it has no triangles
//   const feet = footing({
//     THREE, camera,
//     floors: () => floorMeshes,     // what you can stand on: floors, stairs, decks (not roofs or ceilings)
//     walls: () => wallMeshes,       // what stops you: leave the doors out and they stand open
//     ground: (x, z, top) => terrain?.(x, z, top),     // ground that isn't in `floors`, or null
//   });
//   mountControls({..., tuning: {floorEvery: 0}, hooks: {floor: feet.floor, walled: feet.walled}});
//
// Everything is in the scene's coordinates (Y up) except standing(), which takes the model's.

const CELL = 2;    // metres: the grid's squares
const SKY = 5000;  // above any site

// Any mesh as ground: (x, z, top) -> the height of its highest near-level surface at or under `top`, or null.
// Its triangles are sorted once into 2 m squares, so a question costs a few dozen of them and not all
// half a million. Either winding counts: a scan's triangles don't reliably face up.
export function surfaceGrid(THREE, root) {
  root.updateMatrixWorld(true);
  const meshes = [];
  root.traverse(o => { if (o.isMesh) meshes.push(o); });
  // typed arrays, sized first: plain ones took several times the memory and the time to fill
  const points = o => o.geometry.attributes.position.count, corners = o => o.geometry.index?.count ?? points(o);
  const V = new Float32Array(3 * meshes.reduce((n, o) => n + points(o), 0)), I = new Uint32Array(meshes.reduce((n, o) => n + corners(o), 0));
  if (!I.length) return null;
  const v = new THREE.Vector3();
  let base = 0, at = 0;
  for (const o of meshes) {
    const {attributes: {position}, index} = o.geometry;
    for (let i = 0; i < position.count; i++) v.fromBufferAttribute(position, i).applyMatrix4(o.matrixWorld).toArray(V, 3 * (base + i));
    for (let i = 0, n = corners(o); i < n; i++) I[at++] = base + (index ? index.getX(i) : i);
    base += position.count;
  }
  let x0 = Infinity, z0 = Infinity, x1 = -Infinity, z1 = -Infinity;
  for (let i = 0; i < V.length; i += 3) { x0 = Math.min(x0, V[i]); x1 = Math.max(x1, V[i]); z0 = Math.min(z0, V[i + 2]); z1 = Math.max(z1, V[i + 2]); }
  const nx = Math.floor((x1 - x0) / CELL) + 1, nz = Math.floor((z1 - z0) / CELL) + 1;
  // count each square's triangles, then file them: square k holds cells[starts[k]] up to cells[starts[k + 1]]
  const starts = new Uint32Array(nx * nz + 1);
  const squares = (t, each) => {
    const a = 3 * I[t], b = 3 * I[t + 1], c = 3 * I[t + 2], lo = (k, min) => Math.floor((Math.min(V[a + k], V[b + k], V[c + k]) - min) / CELL), hi = (k, min) => Math.floor((Math.max(V[a + k], V[b + k], V[c + k]) - min) / CELL);
    for (let j = lo(2, z0), j1 = hi(2, z0); j <= j1; j++) for (let i = lo(0, x0), i1 = hi(0, x0); i <= i1; i++) each(j * nx + i);
  };
  for (let t = 0; t < I.length; t += 3) squares(t, k => starts[k + 1]++);
  for (let k = 0; k < nx * nz; k++) starts[k + 1] += starts[k];
  const next = starts.slice(), cells = new Uint32Array(starts[nx * nz]);
  for (let t = 0; t < I.length; t += 3) squares(t, k => { cells[next[k]++] = t; });

  return (x, z, top) => {
    const i = Math.floor((x - x0) / CELL), j = Math.floor((z - z0) / CELL);
    if (!(i >= 0 && j >= 0 && i < nx && j < nz)) return null;
    let best = null;
    for (let q = starts[j * nx + i], end = starts[j * nx + i + 1]; q < end; q++) {
      const t = cells[q], a = 3 * I[t], b = 3 * I[t + 1], c = 3 * I[t + 2];
      const ux = V[b] - V[a], uy = V[b + 1] - V[a + 1], uz = V[b + 2] - V[a + 2], wx = V[c] - V[a], wy = V[c + 1] - V[a + 1], wz = V[c + 2] - V[a + 2];
      const ny = uz * wx - ux * wz;
      if (Math.abs(ny) < 0.5 * Math.hypot(uy * wz - uz * wy, ny, ux * wy - uy * wx) || Math.abs(ny) < 1e-12) continue;   // a wall, or nothing
      const px = x - V[a], pz = z - V[a + 2], s = (pz * wx - px * wz) / ny, r = (uz * px - ux * pz) / ny;   // how far along each side
      if (s < -1e-6 || r < -1e-6 || s + r > 1 + 1e-6) continue;
      const y = V[a + 1] + s * uy + r * wy;
      if (y <= top && (best == null || y > best)) best = y;
    }
    return best;
  };
}

export function footing({THREE, camera, floors, walls, ground = null, eye = 1.6, step = 0.35, knee = 0.45, chest = 1.25, radius = 0.28}) {
  const ray = new THREE.Raycaster(), from = new THREE.Vector3(), way = new THREE.Vector3(), down = new THREE.Vector3(0, -1, 0), n = new THREE.Vector3(), turn = new THREE.Matrix3();
  const up = h => n.copy(h.face.normal).applyNormalMatrix(turn.getNormalMatrix(h.object.matrixWorld)).y;   // 1 is up, 0 a wall, -1 an underside, however unevenly the part is scaled
  const shown = o => { for (; o; o = o.parent) if (!o.visible) return false; return true; };   // three's raycaster ignores `visible`
  // what a ray meets, of what is on show now: a hidden storey or another design's walls neither hold you nor stop you
  function cast(meshes, x, y, z, dir, far) {
    ray.set(from.set(x, y, z), dir); ray.far = far; ray.layers.mask = camera.layers.mask;
    return ray.intersectObjects(meshes, false).filter(h => shown(h.object));
  }
  // The highest surface at or under `top` that faces up: {y, object}, object null for the ground; or null.
  // ground(x, z, top, on) hears what the floors gave (`on`), for ground that shouldn't count there.
  function floorAt(x, z, top) {
    const h = cast(floors(), x, top, z, down, Infinity).find(h => h.face && up(h) >= 0.5);
    const on = h ? {y: h.point.y, object: h.object} : null, g = ground?.(x, z, top, on);
    return g != null && (!on || g > on.y) ? {y: g, object: null} : on;
  }
  // What you stand on with your feet at that height: the floor under you, up to one step higher. Where it drops
  // away by more than a step (a crack in a porch, the gap behind a top tread), the highest floor under the
  // edge of your feet, so you step over a narrow gap instead of falling into it.
  function supportAt(x, z, feet) {
    const near = f => f && f.y >= feet - step;
    let best = floorAt(x, z, feet + step);
    if (near(best)) return best;
    for (const [dx, dz] of [[radius, 0], [-radius, 0], [0, radius], [0, -radius]]) {
      const f = floorAt(x + dx, z + dz, feet + step);
      if (near(f) && (!best || f.y > best.y)) best = f;
    }
    return best;
  }
  // Does a wall stop that move? Two short rays along it, at the knee and the chest.
  function blocked(x, z, feet, dx, dz) {
    const len = Math.hypot(dx, dz);
    if (!len) return false;
    way.set(dx / len, 0, dz / len);
    return [knee, chest].some(h => cast(walls(), x, feet + h, z, way, len + radius).length > 0);
  }
  // A place on foot as the controls want it, {eye, target, floor}, from [x, y, floor, heading, pitch] in the
  // model's frame (Z up; degrees, the heading clockwise from +Y): the feet on whatever holds you up there.
  // Leave the floor null and you stand on the highest thing.
  function standing([x, y, floor = null, heading = 0, pitch = 0]) {
    const feet = floorAt(x, -y, floor == null ? SKY : floor + step)?.y ?? floor ?? 0;
    const h = heading * Math.PI / 180, p = pitch * Math.PI / 180, e = [x, feet + eye, -y];
    return {eye: e, target: [e[0] + Math.sin(h) * Math.cos(p), e[1] + Math.sin(p), e[2] - Math.cos(h) * Math.cos(p)], floor: feet};
  }
  // The controls' hooks (viewer-controls/). You can't walk off the edge of the ground either.
  const floor = ({x, z, feet}) => supportAt(x, z, feet);
  const walled = ({x, z, feet}, dir, dist) => blocked(x, z, feet, dir.x * dist, dir.z * dist) || !supportAt(x + dir.x * dist, z + dir.z * dist, feet);
  return {floorAt, supportAt, blocked, standing, floor, walled};
}
