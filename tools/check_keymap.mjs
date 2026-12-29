// The key map contract: every canonical key is present, means one thing, and can't be rebound.
//   node tools/check_keymap.mjs
// A site that vendors viewer-controls runs this against its copy too (pass the path).
import {pathToFileURL} from 'node:url';
import {resolve} from 'node:path';

const path = resolve(process.argv[2] || 'site/viewer-controls/controls.js');
const mod = await import(pathToFileURL(path));
const {KEYMAP, RESERVED, checkExtraKeys, keyOf, diagFromMm, verticalFromDiag, diagFromVertical, cutBlockers} = mod;
const fails = [];
const check = (ok, msg) => { console.log((ok ? 'ok   ' : 'FAIL ') + msg); if (!ok) fails.push(msg); };

// what every site promises: these keys, these meanings
const CANON = {
  forward: ['w', 'ArrowUp'], back: ['s', 'ArrowDown'], left: ['a'], right: ['d'], down: ['q', 'PageDown'], up: ['e', 'PageUp'],
  turnLeft: ['ArrowLeft'], turnRight: ['ArrowRight'], run: ['Shift'], walk: ['g'], escape: ['Escape'], reset: ['r', 'Ctrl+0'],
  narrower: ['['], wider: [']'], zoomIn: ['Ctrl+='], zoomOut: ['Ctrl+-'], quick: ['1', '2', '3', '4', '5', '6', '7', '8', '9'],
  state: ['p'], dayBack: [','], dayForward: ['.'], timeBack: [';'], timeForward: ["'"], fullscreen: ['f'], labels: ['l'], help: ['?'],
};
const ids = KEYMAP.map(k => k.id);
check(new Set(ids).size === ids.length, 'every action is listed once');
const all = KEYMAP.flatMap(k => k.keys);
check(new Set(all).size === all.length, 'no key means two things');
for (const [id, keys] of Object.entries(CANON)) {
  const m = KEYMAP.find(k => k.id === id);
  check(!!m && keys.every(k => m.keys.includes(k)) && m.keys.length === keys.length, `${id} is ${keys.join(' / ')}`);
}
check(KEYMAP.every(k => k.walk && k.orbit), 'every key says what it does walking and looking around (the help reads this)');
check(ids.length === Object.keys(CANON).length, `no action beyond the canon (${ids.length}); add new ones here and in the spec together`);

// a site can add free keys, never take a canonical one
let threw = '';
try { checkExtraKeys([{key: 'w', label: 'Spotlight', run() {}}]); } catch (e) { threw = e.message; }
check(/canonical/.test(threw), 'rebinding W is refused');
let ok = true;
try { checkExtraKeys([{key: 't', label: 'Tour', run() {}}]); } catch { ok = false; }
check(ok, 'a free key (T) is allowed');
check(!RESERVED.has('t') && RESERVED.has('?'), 'RESERVED holds the canon only');

// keys by position, Shift only where it makes another key, Ctrl/⌘ folded together
const ev = (key, code, mods = {}) => ({key, code, shiftKey: false, ctrlKey: false, metaKey: false, altKey: false, ...mods});
check(keyOf(ev('W', 'KeyW', {shiftKey: true})) === 'w', 'Shift+W is still W (run while walking)');
check(keyOf(ev('?', 'Slash', {shiftKey: true})) === '?', '? is Shift+/');
check(keyOf(ev('<', 'Comma', {shiftKey: true})) === ',', 'Shift+, is still , (a week)');
check(keyOf(ev('+', 'Equal', {metaKey: true, shiftKey: true})) === 'Ctrl+=', '⌘+ zooms in');
check(keyOf(ev('z', 'KeyW')) === 'w', 'letters go by position (AZERTY Z is W)');

// lenses: matched across the diagonal
const near = (a, b) => Math.abs(a - b) < 0.2;
check(near(diagFromMm(43), 53.4), `43 mm sees ${diagFromMm(43).toFixed(1)}° across the diagonal`);
check(near(diagFromMm(13), 118.0), `13 mm sees ${diagFromMm(13).toFixed(1)}°`);
check(near(diagFromVertical(verticalFromDiag(70, 0.46), 0.46), 70), 'diagonal and vertical convert both ways');

// cutBlockers: a whole tree goes, shared materials stay put, multi-material meshes keep every material
const mat = name => ({name, colorWrite: true, depthWrite: true, clone() { return mat(name + "'"); }});
const shared = mat('leaf');
const mesh = material => ({isMesh: true, material, userData: {}});
const tree = (x, z, meshes) => ({object: {traverse: f => meshes.forEach(f)}, base: {x, z}, radius: 2});
const aMeshes = [mesh(shared), mesh([mat('bark'), shared])], bMeshes = [mesh(shared)];
const a = tree(0, 5, aMeshes), b = tree(30, 30, bMeshes);
const cam = {position: {x: 0, z: 0}}, target = {x: 0, z: 10};
const cut = cutBlockers([a, b], cam, target);
check(cut === 1, `the tree on the sightline is cut, the far one isn't (${cut})`);
check(Array.isArray(aMeshes[1].material) && aMeshes[1].material.length === 2, 'a multi-material mesh keeps all its materials');
check([aMeshes[0].material, ...aMeshes[1].material].every(m => !m.colorWrite && !m.depthWrite), 'every material of the cut tree is hidden from the colour pass');
check(bMeshes[0].material.colorWrite && shared.colorWrite, 'the far tree and the shared original still draw');
cutBlockers([a, b], cam, {x: 40, z: 0});
check(aMeshes[1].material.every(m => m.colorWrite), 'moving the target brings the tree back, every material');
check(typeof mod.engagement === 'function' && typeof mod.emptyLink === 'function', 'engagement() and emptyLink() are exported');

// hooks that throw never stop walk: each warns once and returns its fallback
const {guardHooks, startPlace, THREW} = mod;
check(typeof guardHooks === 'function' && typeof startPlace === 'function', 'guardHooks() and startPlace() are exported');
if (guardHooks && startPlace) {
  const warns = [];
  const boom = () => { throw new Error('colliders not built yet'); };
  const raw = {startAt: boom, floor: boom, walled: boom, active: boom, onWalk: boom, baseFov: () => ({fov: 40})};
  const g = guardHooks(raw, (...a) => warns.push(a));
  let escaped = null;
  try {
    check(g.hooks.startAt() === undefined, 'a throwing startAt gives nothing (walk starts from the camera)');
    check(g.hooks.floor({x: 0, z: 0, feet: 0}) === THREW, 'a throwing floor says so (walk keeps the last good height)');
    check(g.hooks.walled({x: 0, z: 0, feet: 0}, {}, 1) === false, 'a throwing walled is no wall');
    check(g.hooks.active() === true, 'a throwing active leaves the keys with the viewer');
    g.hooks.onWalk(true); g.hooks.floor({}); g.hooks.floor({});
  } catch (e) { escaped = e; }
  check(!escaped, `no hook's throw escapes the guard ${escaped || ''}`);
  check(warns.length === 5, `one warning per hook that threw, not per call (${warns.length})`);
  check(g.threw().sort().join() === 'active,floor,onWalk,startAt,walled', `threw() names them (${g.threw()})`);
  check(g.hooks.baseFov().fov === 40 && g.hooks.missing === undefined, 'hooks that work, and hooks that are absent, are unchanged');
  raw.later = boom;
  let lateOk = true;
  try { g.hooks.later(); } catch { lateOk = false; }
  check(lateOk, 'a hook added after mounting is guarded too');
  check(startPlace({eye: [0, 1.6, 0], target: [0, 1.6, -1], floor: 0})?.floor === 0, 'startPlace keeps a good place');
  check(startPlace({eye: [0, NaN, 0]}) === null && startPlace(null) === null && startPlace({target: [0, 0, 0]}) === null, 'startPlace refuses a place without a usable eye');
  check(startPlace({eye: [1, 2, 3], look: [1, 2, 2]})?.target?.[2] === 2, 'startPlace takes look for target');
  check(startPlace({eye: [0, 3, 0], floor: 0, lift: 1.4})?.lift === 1.4 && startPlace({eye: [0, 3, 0], floor: 0})?.lift === 0 && startPlace({eye: [0, 3, 0], lift: NaN})?.lift === 0,
    'startPlace keeps how far up from standing you were, and that is nothing when nobody says');
}

// the lens readout: degrees across the diagonal and the full-frame lens they are
const {mmFromDiag, autoFov, arrivalPitch, blocks} = mod;
check(typeof mmFromDiag === 'function' && near(mmFromDiag(diagFromMm(43)), 43) && near(mmFromDiag(diagFromMm(13)), 13), 'mmFromDiag undoes diagFromMm (the readout says 53° · 43 mm)');

// each view's own angle on a phone held upright
if (autoFov) {
  check(autoFov({fov: 48}, 1.6) === 48, "a landscape screen keeps the view's own angle");
  check(autoFov({fov: 48}, 0.46) === 72, 'upright, an outside view widens to 72°');
  check(autoFov({fov: 74, inside: true}, 0.46) === 95, 'upright, an inside view widens to 95° (never backs out through a wall)');
  check(autoFov({fov: 100, inside: true}, 0.46) === 100, 'a view already wider than that keeps its angle');
  check(autoFov({fov: 48, fitted: true}, 0.46) === 48 && autoFov({fov: 48, fitted: true, inside: true}, 0.46) === 48, 'a view the site fits to the screen (fitted: a plan) keeps its angle upright');
  check(autoFov({}, 1.5) === 50 && autoFov(null, 1.5) === 50, 'no baseFov: 50°');
} else check(false, 'autoFov() is exported');

// a double-tap onto a floor in walk: a look down at the spot comes up to 8° down; a level or upward look stays
if (arrivalPitch) {
  check(near(arrivalPitch(-1.2), -0.14), 'looking steeply down at the spot you tapped, you arrive looking into the room');
  check(arrivalPitch(-0.05) === -0.05 && arrivalPitch(0.4) === 0.4, 'a level or upward look stays as it was');
} else check(false, 'arrivalPitch() is exported');

// what stops you and holds you up in walk
if (blocks) {
  const plane = c => ({distanceToPoint: p => c - p.y});   // keeps y <= c, like a floor plan cut at c
  const solidMat = (extra = {}) => ({visible: true, colorWrite: true, transparent: false, opacity: 1, ...extra});
  const group = (visible, parent = null) => ({visible, parent});
  const hit = (material, parent = null, point = {y: 1}, extra = {}) => ({object: {isMesh: true, visible: true, material, parent, ...extra}, point});
  check(blocks(hit(solidMat())), 'a plain mesh stops you');
  check(!blocks(hit(solidMat(), group(false, group(true)))), "a mesh in a hidden group (a design state switched off) does not: three's raycaster ignores visible");
  check(!blocks(hit(solidMat(), group(true, group(false)))), 'nor does one whose grandparent is hidden');
  check(!blocks(hit(solidMat(), null, {y: 1}, {visible: false})), 'nor a hidden mesh');
  check(!blocks(hit(solidMat({transparent: true, opacity: 0.4}))), 'glass does not');
  check(!blocks(hit(solidMat({colorWrite: false}))), 'a tree cutBlockers hid does not');
  check(!blocks(hit(solidMat({clippingPlanes: [plane(0.5)]}))), 'what a section cuts away (clipping planes) does not');
  check(blocks(hit(solidMat({clippingPlanes: [plane(2)]}))), 'what the section keeps still does');
  check(blocks(hit(solidMat({clippingPlanes: [plane(0.5), plane(2)], clipIntersection: true}))), 'clipIntersection: cut only behind every plane');
  check(blocks(hit([solidMat(), solidMat({transparent: true, opacity: 0.2})])), 'a multi-material mesh goes by its first material');
} else check(false, 'blocks() is exported');

if (fails.length) { console.error(`${fails.length} failed`); process.exit(1); }
