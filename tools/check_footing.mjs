// node --test tools/check_footing.mjs
// What holds you up and what stops you on foot (site/footing/): the ground grid against three.js's own rays,
// then steps, gaps, drops, walls and doors. Real three.js, no page.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from '../site/vendor/three.module.js';
import {surfaceGrid, footing} from '../site/footing/footing.js';

const near = (a, b, what = '', by = 1e-4) => assert.ok(a != null && Math.abs(a - b) < by, `${what}: ${a} is not ${b}`);
const both = new THREE.MeshBasicMaterial({side: THREE.DoubleSide});
// a box from (x0, z0) to (x1, z1), its bottom at y0 and its top at y1
function box(x0, z0, x1, z1, y0, y1, name = '') {
  const m = new THREE.Mesh(new THREE.BoxGeometry(x1 - x0, y1 - y0, z1 - z0), both);
  m.position.set((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2); m.name = name; m.updateMatrixWorld(true);
  return m;
}
// rolling ground, n x n squares over `size` metres, the same every run
function terrain(size = 30, n = 40, seed = 7) {
  const rand = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
  const g = new THREE.PlaneGeometry(size, size, n, n).rotateX(-Math.PI / 2), p = g.attributes.position;
  for (let i = 0; i < p.count; i++) p.setY(i, Math.sin(p.getX(i) / 3) + 0.5 * rand());
  return new THREE.Mesh(g, both);
}
function setup({floors = [], walls = [], ...o} = {}) {
  const camera = new THREE.PerspectiveCamera();
  return {camera, ...footing({THREE, camera, floors: () => floors, walls: () => walls, ...o})};
}
const step = (feet, x, z, dx, dz) => feet.walled({x, z, feet: 0}, new THREE.Vector3(dx, 0, dz).normalize(), Math.hypot(dx, dz));

test('the grid gives the height a ray would, wherever the mesh has been moved, turned or scaled', () => {
  const root = new THREE.Group(), a = terrain(), b = terrain(12, 9, 99);
  a.geometry = a.geometry.toNonIndexed(); b.position.set(40, 3, 5); b.rotation.y = 0.4; b.scale.set(1.5, 0.5, 1.5);
  root.add(a, b); root.position.set(-7, 2, 11); root.rotation.y = -0.3;
  const at = surfaceGrid(THREE, root), ray = new THREE.Raycaster(), down = new THREE.Vector3(0, -1, 0);
  let hits = 0, misses = 0;
  for (let x = -40; x < 60; x += 1.37) for (let z = -40; z < 60; z += 1.61) {
    ray.set(new THREE.Vector3(x, 100, z), down);
    const h = ray.intersectObject(root, true)[0], y = at(x, z, 100);
    if (!h) { assert.equal(y, null, `nothing at ${x}, ${z}`); misses++; continue; }
    near(y, h.point.y, `at ${x}, ${z}`, 1e-3); hits++;
  }
  assert.ok(hits > 400 && misses > 400, `${hits} on the ground, ${misses} off it`);
});

test('the grid: the highest at or under `top`; either winding; never a wall; null where there is nothing', () => {
  const root = new THREE.Group(), deck = new THREE.Mesh(new THREE.PlaneGeometry(4, 4).rotateX(Math.PI / 2), both), wall = new THREE.Mesh(new THREE.PlaneGeometry(4, 4), both), bank = new THREE.Mesh(new THREE.PlaneGeometry(4, 4).rotateX(-0.2), both);
  bank.position.set(-5, 1.8, 0); deck.position.y = 2;   // wound downward, as half of a scan is
  root.add(terrain(20, 10), deck, wall, bank);
  const at = surfaceGrid(THREE, root);
  assert.equal(at(1, 1, 5), 2); assert.ok(at(1, 1, 1.9) < 1.6, 'under the deck: the ground'); assert.equal(at(1, 1, -50), null);
  assert.ok(at(5, 0, 50) < 1.6, 'beside the deck'); assert.ok(at(0.5, 0, 1.9) < 1.6, 'the wall that stands there has no top'); assert.ok(at(-5, 0, 50) < 1.6, 'too steep to stand on');
  for (const [x, z] of [[-99, 0], [0, 99], [10.5, 0], [NaN, 0]]) assert.equal(at(x, z, 50), null);
  assert.equal(surfaceGrid(THREE, new THREE.Group()), null, 'no triangles: null, not a grid');
});

test('a slope in a part scaled unevenly counts as it lies: a ramp holds you, a bank does not', () => {
  const slope = (x, rise, tall) => {   // a sheet that rises `rise` a metre along x, in a part stretched `tall` times upward
    const g = new THREE.PlaneGeometry(4, 4).rotateX(-Math.PI / 2), p = g.attributes.position;
    for (let i = 0; i < p.count; i++) p.setY(i, rise * p.getX(i));
    const m = new THREE.Mesh(g, both); m.scale.y = tall; m.position.set(x, 3, 0); m.updateMatrixWorld(true);
    return m;
  };
  const s = setup({floors: [box(-5, -5, 15, 5, -0.2, 0), slope(0, 5, 0.1), slope(10, 0.5, 10)]});
  near(s.floorAt(0, 0, 9).y, 3, 'a steep sheet flattened to 1 in 2');
  near(s.floorAt(10, 0, 9).y, 0, 'a gentle sheet stretched to 5 in 1');
});

test('the floor: the highest that faces up, at or under your step, of what is on show', () => {
  const floor = box(0, 0, 6, 6, -0.2, 0, 'floor'), loft = box(0, 0, 6, 6, 2.8, 3, 'loft'), other = box(0, 0, 6, 6, 1, 1.2, 'other design');
  const s = setup({floors: [floor, loft, other]});
  assert.equal(s.floorAt(3, 3, 5).object, loft); assert.equal(s.floorAt(3, 3, 1.5).object, other); assert.equal(s.floorAt(3, 3, 0.35).object, floor);
  other.layers.set(3); assert.equal(s.floorAt(3, 3, 2).object, floor, 'on a layer the camera does not show');
  s.camera.layers.enable(3); assert.equal(s.floorAt(3, 3, 2).object, other);
  const group = new THREE.Group(); group.add(other); group.visible = false;
  assert.equal(s.floorAt(3, 3, 2).object, floor, 'in a hidden group');
  near(s.floorAt(3, 3, 2.9).y, 0, 'from inside the loft: not its underside'); assert.equal(s.floorAt(9, 9, 5), null);
});

test('ground the floors do not hold: the higher of the two, and it hears what the floors gave', () => {
  const floor = box(0, 0, 6, 6, -0.2, 0, 'floor'), heard = [];
  const s = setup({floors: [floor], ground: (x, z, top, on) => { heard.push(on?.object ?? null); return x > 9 ? null : on && x > 5 ? null : x < 2 ? -0.5 : 0.2; }});
  assert.deepEqual(s.floorAt(3, 3, 1), {y: 0.2, object: null}, 'the ground is higher'); assert.equal(s.floorAt(1, 3, 1).object, floor, 'the floor is');
  assert.equal(s.floorAt(5.5, 3, 1).object, floor, 'the site left the ground out there');
  assert.deepEqual(s.floorAt(8, 3, 1), {y: 0.2, object: null}, 'only ground'); assert.equal(s.floorAt(20, 3, 1), null);
  assert.deepEqual(heard, [floor, floor, floor, null, null]);
});

test('steps: one is climbed, two at once are not; a crack is stepped over; a real drop is a drop', () => {
  const s = setup({floors: [box(0, 0, 5, 4, -1, 0, 'porch'), box(4, 0, 5, 4, 0, 0.3, 'a step on it'), box(5, 0, 6, 4, -1, 0.9, 'too high'), box(-3, 0, -0.2, 4, -1, 0, 'past the crack'), box(-3, 4, 6, 9, -2, -1.5, 'yard'), box(6.1, 4, 7, 9, -2, -0.9, 'crate')]});
  near(s.supportAt(4.5, 2, 0).y, 0.3, 'up a step'); near(s.supportAt(4.5, 2, 0.3).y, 0.3, 'on it');
  assert.equal(s.supportAt(5.9, 2, 0), null, 'its side is no floor, and nothing else is there');
  near(s.supportAt(-0.1, 2, 0).y, 0, 'over a 20 cm crack');
  near(s.supportAt(2, 6, 0).y, -1.5, 'down into the yard'); near(s.supportAt(2, 4.2, 0).y, 0, 'your heel is still on the porch'); near(s.supportAt(5.9, 7, 0).y, -1.5, 'a crate beside your heel, too far down to stand on');
  assert.equal(s.supportAt(50, 50, 0), null);
});

test('walls stop you at the knee or the chest; a sill, a beam and what is hidden do not', () => {
  const wall = box(2, -5, 2.1, -1, 0, 2.4), low = box(2, -1, 2.1, 0, 0, 0.6), sill = box(2, 0, 2.1, 1, 0, 0.3), beam = box(2, 1, 2.1, 2, 2, 2.4), shelf = box(2, 2, 2.1, 3, 1, 1.5);
  const s = setup({walls: [wall, low, sill, beam, shelf]}), go = z => s.blocked(1.5, z, 0, 0.3, 0);
  assert.deepEqual([-3, -0.5, 0.5, 1.5, 2.5].map(go), [true, true, false, false, true], 'wall, bench, sill, beam, shelf');
  assert.equal(s.blocked(1, -3, 0, 0.3, 0), false, 'still a metre off'); assert.equal(s.blocked(1.5, -3, 0, -0.3, 0), false, 'walking away');
  assert.equal(s.blocked(1.8, -3, 0, 0, 0), false, 'no move at all');
  assert.equal(s.blocked(1.5, -3, -3, 0.3, 0), false, 'a storey below'); wall.visible = false; assert.equal(go(-3), false, 'hidden');
});

test('as the controls ask: through a door that was left out, not through a wall, not off the edge', () => {
  const s = setup({floors: [box(-3, -3, 3, 3, -0.2, 0)], walls: [box(0, -3, 0.1, -0.5, 0, 2.4), box(0, 0.5, 0.1, 3, 0, 2.4)]});
  assert.equal(step(s, -0.3, 0, 0.2, 0), false, 'through the doorway'); assert.equal(step(s, -0.3, 2, 0.2, 0), true, 'into the wall beside it');
  assert.equal(step(s, 2, 0, 0.5, 0), false); assert.equal(step(s, 2.9, 0, 0.5, 0), true, 'off the edge');
  near(s.floor({x: 1, z: 1, feet: 0}).y, 0, 'the floor hook'); assert.equal(s.floor({x: 30, z: 1, feet: 0}), null);
});

test('standing: feet on what is there, facing the way you said, in the model frame', () => {
  const s = setup({floors: [box(0, -6, 6, 0, -0.2, 0.1), box(0, -6, 6, 0, 2.9, 3)]});   // scene z -6..0 is the model's y 0..6
  const a = s.standing([2, 4, 0, 90, 0]);
  near(a.floor, 0.1, 'the floor, not the number'); near(a.eye[1], 1.7, 'eye'); near(a.eye[2], -4, 'scene z'); near(a.target[0], 3, 'faces +X'); near(a.target[2], -4, 'faces +X');
  const b = s.standing([2, 4]); near(b.floor, 3, 'no height given: the highest'); near(b.target[2], -5, 'heading 0 faces +Y');
  near(s.standing([2, 4, 0, 0, 30]).target[1], 1.7 + 0.5, 'looking up'); near(s.standing([90, 4, 1.25, 0, 0]).floor, 1.25, 'nothing there: the height given');
});
