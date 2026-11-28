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

if (fails.length) { console.error(`${fails.length} failed`); process.exit(1); }
