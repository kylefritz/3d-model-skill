// node --test tools/check_diagram_model.mjs            the diagrams' geometry (site/diagrams/model.js, project.js, worker.js)
// node tools/check_diagram_model.mjs --write           rewrite tools/fixtures/diagrams/*.json, the sample Drawings, from the example
//
// Against the example house (site/data/diagram.json, `make diagram-data`) and a small made-up model with what the
// example lacks: a gable, a roof that slopes, a wall that isn't square to the page, a room with a hole, inside stairs.
import test from 'node:test';
import assert from 'node:assert/strict';
import {existsSync, readFileSync, writeFileSync} from 'node:fs';
import {spawnSync} from 'node:child_process';
import {BASIS, LAYERS, isEstimate, viewKey} from '../site/diagrams/contract.js';
import {regions} from '../site/diagrams/hlr.js';
import {capabilities, checkModel, floorArea, layersPresent, loadModel, pick, roomSize, roomWalls, roomsIn, triangulate} from '../site/diagrams/model.js';
import {completeView, drawView, inchText, moveCut, stairRuns, turnCut} from '../site/diagrams/project.js';
import {createDrawer} from '../site/diagrams/worker.js';

const DATA = new URL('../site/data/diagram.json', import.meta.url), FIX = new URL('./fixtures/diagrams/', import.meta.url);
if (!existsSync(DATA)) { console.error('site/data/diagram.json is missing: run `make diagram-data` first'); process.exit(1); }
const json = JSON.parse(readFileSync(DATA)), M = loadModel(json), copy = o => structuredClone(o);
const FIXTURES = {
  'plan-first': {kind: 'plan', storey: 'first'}, 'room-kitchen': {kind: 'plan', rooms: ['kitchen']}, 'section-A': {kind: 'section'},
  'wall-kitchen': {kind: 'wall', rooms: ['kitchen'], wall: 1}, 'side-front': {kind: 'side', side: 'front'},
};
if (process.argv.includes('--write')) {
  for (const [n, v] of Object.entries(FIXTURES)) { const t = JSON.stringify(drawView(M, v)) + '\n'; writeFileSync(new URL(`${n}.json`, FIX), t); console.log(n, `${(t.length / 1000).toFixed(0)} kB`); }
  process.exit(0);
}

const area = loops => Math.abs(loops.reduce((s, l) => s + l.reduce((t, p, i) => { const q = l[(i + 1) % l.length]; return t + p[0] * q[1] - q[0] * p[1]; }, 0) / 2, 0));
const near = (a, b, e = 1 / 16, why = '') => assert.ok(Math.abs(a - b) <= e, `${why} ${a} is not ${b}`);
const poche = (d, layer = 'walls') => d.prims.filter(p => p.t === 'fill' && p.fill === 'poche' && p.layer === layer);
const all = pts => pts.flat(), pts = d => d.prims.flatMap(p => p.pts || p.loops?.flat() || []);
const inside = (loops, u, v) => { let w = 0; for (const l of loops) l.forEach((p, i) => { const q = l[(i + 1) % l.length]; if (p[1] > v !== q[1] > v && u < p[0] + (v - p[1]) * (q[0] - p[0]) / (q[1] - p[1])) w += q[1] > p[1] ? 1 : -1; }); return w !== 0; };
const sizes = c => c.stops.slice(1).map((s, i) => (s.p[0] - c.stops[i].p[0]) * c.dir[0] + (s.p[1] - c.stops[i].p[1]) * c.dir[1]);

function isDrawing(d) {   // what every Drawing must be, whatever it is of
  const ids = new Set(LAYERS.map(l => l.id)), num = p => p.length === 2 && p.every(Number.isFinite);
  assert.equal(d.key, viewKey(d.view)); assert.ok(d.title); assert.equal(d.bounds.length, 4); assert.ok(d.bounds.every(Number.isFinite) && d.bounds[2] > d.bounds[0] && d.bounds[3] > d.bounds[1], `bounds ${d.bounds}`);
  for (const p of d.prims) {
    assert.ok(ids.has(p.layer) && BASIS.includes(p.basis), JSON.stringify(p));
    assert.ok({fill: () => p.loops.every(l => l.length > 2 && l.every(num)), line: () => p.pts.length > 1 && p.pts.every(num), arc: () => p.r > 0 && p.a1 > p.a0, text: () => p.text && num(p.at)}[p.t](), JSON.stringify(p));
    if (p.t === 'text' && /\d'|sq ft|"/.test(p.text) && isEstimate(p.basis)) assert.ok(p.text.startsWith('±'), `an estimate is written with ±: ${p.text}`);
  }
  for (const c of d.chains) {
    assert.ok(ids.has(c.layer) && c.stops.length > 1 && c.stops.every(s => num(s.p) && BASIS.includes(s.basis)), JSON.stringify(c));
    near(Math.hypot(...c.dir), 1, 2e-3); if (c.out) near(c.out[0] * c.dir[0] + c.out[1] * c.dir[1], 0, 2e-3);
    assert.ok(sizes(c).every(x => x > 0.04), 'stops run in order');
  }
  return d;
}
const draw = (m, v, o) => isDrawing(drawView(m, v, o));

// ---------------------------------------------------------------- 1. the file
test('the example loads with no errors, and the json is left alone', () => {
  const before = JSON.stringify(json), bad = checkModel(json).filter(p => p.level === 'error');
  assert.deepEqual(bad, []); loadModel(json); assert.equal(JSON.stringify(json), before);
});
test('a wrong file says what is wrong in a sentence', () => {
  for (const [o, words] of [[null, 'not a diagram file'], [{}, 'format'], [{...json, version: 2}, 'version 2'], [{...json, units: 'm'}, 'inches'], [{...json, storeys: []}, 'no storeys']]) assert.throws(() => loadModel(o), e => e.message.includes(words));
});
test('checkModel finds each kind of mistake', () => {
  const wrong = (change, at, words, level = 'error') => { const j = copy(json); change(j); const got = checkModel(j); assert.ok(got.some(p => p.level === level && p.at === at && p.text.includes(words)), `${at}: ${words}, got ${JSON.stringify(got)}`); };
  const R = json.rooms[0].id, O = json.openings[0].id;
  wrong(j => { j.openings[0].wall = 'nowhere'; }, `openings/${O}`, 'No wall');
  wrong(j => { j.openings[0].u = [170, 206]; }, `openings/${O}`, 'past the end');
  wrong(j => { j.rooms[0].poly.reverse(); }, `rooms/${R}`, 'clockwise');
  wrong(j => { j.rooms[0].storey = 'attic'; }, `rooms/${R}`, 'No storey');
  wrong(j => { j.rooms[1].id = R; }, `rooms/${R}`, 'twice');
  wrong(j => { const p = j.rooms[0].poly; [p[1], p[2]] = [p[2], p[1]]; }, `rooms/${R}`, 'crosses itself');
  wrong(j => { j.items.push({id: 'm', name: 'M', type: 'furniture', shapes: [{v: [0, 0, 0, 9, 0, 0, 0, 9, 0, 0, 0, 9], f: [0, 2, 1, 0, 1, 3, 0, 3, 2]}]}); }, 'items/m', 'not closed', 'warning');
  wrong(j => { j.items.find(i => i.id === 'sofa').shapes[0].poly = [[0, 0], [400, 0], [400, 9], [0, 9]]; }, 'items/sofa', 'pokes out', 'warning');
  wrong(j => { j.items[0].type = 'gazebo'; }, `items/${json.items[0].id}`, 'not known', 'warning');
});
test('what is missing is drawn without and said', () => {
  const without = (change, view, note) => { const j = copy(json); change(j); const m = loadModel(j), d = draw(m, view); if (note) assert.ok(d.notes.some(n => n.startsWith(note)), `${note}: ${d.notes}`); return {m, d}; };
  const nw = without(j => { j.walls = []; j.openings = []; }, {kind: 'plan'}, 'Wall thickness is not in the data').d;
  assert.ok(nw.prims.some(p => p.layer === 'walls' && p.t === 'line' && p.id === 'kitchen') && !poche(nw).length);
  const nr = without(j => { j.rooms = []; }, {kind: 'plan'}, 'Rooms are not in the data');
  assert.equal(capabilities(nr.m, {storey: 'first'}).wall.why, 'Rooms are not in the data'); assert.ok(!nr.d.prims.some(p => p.layer === 'areas')); assert.equal(completeView(nr.m, {kind: 'wall'}).kind, 'plan');
  const nc = without(j => { for (const s of j.storeys) delete s.ceiling; for (const r of j.rooms) if (r.id === 'living') delete r.ceiling; }, {kind: 'section', rooms: ['living']}, 'Ceiling height not recorded: Living room').d;
  assert.ok(!nc.chains.some(c => c.layer === 'dims-heights'), 'no number for a height nobody recorded');
  const up = without(j => { delete j.storeys[1].ceiling; j.rooms.forEach(r => delete r.ceiling); j.items = []; }, {kind: 'section', rooms: ['study']}).d;
  assert.ok(up.prims.some(p => p.layer === 'structure' && p.t === 'line' && p.basis === 'unknown' && p.pts.every(q => Math.abs(q[1] - 216) < 0.01)), 'no storey above: 8 feet up, dashed');
  without(j => { j.openings = []; }, {kind: 'plan'}, 'Openings are not in the data');
  const ni = without(j => { j.items = []; }, {kind: 'plan'}).m;
  assert.ok(!layersPresent(ni).has('furniture') && !layersPresent(ni).has('dims-items')); assert.equal(capabilities(ni, {storey: 'first'}).side.why, 'Sides need roof and wall solids'); assert.equal(capabilities(ni, {storey: 'first'}).ceiling.ok, false);
  const nb = without(j => { for (const k of ['storeys', 'rooms', 'walls', 'openings', 'stairs', 'items']) for (const t of j[k]) delete t.basis; }, {kind: 'plan'}, 'How this was measured is not recorded').d;
  assert.ok(nb.prims.every(p => isEstimate(p.basis))); assert.ok(nb.prims.filter(p => p.layer === 'areas').every(p => p.text.startsWith('±')));
  const ne = without(j => { delete j.eras; delete j.era; for (const t of [...j.openings, ...j.items, ...j.stairs]) delete t.eras; }, {kind: 'plan', era: 'both'}).d; assert.equal(ne.view.era, undefined);
  const bare = loadModel({format: 'diagram', version: 1, id: 'x', title: 'x', units: 'in', storeys: [{id: 'a', name: 'A', z: 0}]});
  for (const kind of ['plan', 'ceiling', 'section', 'wall', 'side', 'above']) assert.doesNotThrow(() => drawView(bare, {kind}));
  assert.ok(Object.values(capabilities(bare)).every(c => !c.ok && c.why));
});
test('rooms, walls and picking', () => {
  assert.deepEqual(pick(M, 'first', [126, 450]), {room: 'kitchen'}); assert.deepEqual(pick(M, 'first', [30, 480]), {outside: true}); assert.deepEqual(pick(M, 'first', [6, 100]), {inside: true});
  const w = roomWalls(M, 'kitchen'); assert.equal(w.length, 4); assert.deepEqual(w.map(x => x.open), [true, false, false, false]); assert.equal(new Set(w.map(x => x.name)).size, 4);
  assert.deepEqual(w[1].look, [1, 0]); assert.equal(w[1].length, 168);
  const s = roomSize(M, 'kitchen'); assert.deepEqual([s.w, s.d, s.area, s.ceiling, s.basis], [108, 168, 126, 110, 'estimated']);
  const f = floorArea(M, 'first'); assert.equal(f.area, 546, 'the porch is not in it'); assert.equal(f.basis, 'measured');
});

// ---------------------------------------------------------------- 2. plans
test('a plan fills exactly the walls the cut goes through', () => {
  for (const [storey, at] of [['first', 48], ['second', 48], ['first', 100]]) {
    const z = M.by.storeys.get(storey).z + at, want = M.walls.filter(w => w.z[0] < z && w.z[1] > z).reduce((s, w) => s + w.L * w.t - M.openings.filter(o => o.wall === w.id && (!o.eras || o.eras.includes(M.era)) && o.z[0] < z && o.z[1] >= z).reduce((t, o) => t + (o.u[1] - o.u[0]) * w.t, 0), 0);
    near(poche(draw(M, {kind: 'plan', storey, at})).reduce((s, p) => s + area(p.loops), 0), want, 1, `${storey} at ${at}`);
  }
  const cut = d => d.prims.some(p => p.t === 'fill' && p.id === 'wall-cabinets');
  assert.ok(!cut(draw(M, {kind: 'plan', storey: 'first'})) && cut(draw(M, {kind: 'plan', storey: 'first', at: 70})), 'raise the cut and the wall cabinets are cut');
  const low = draw(M, {kind: 'plan', rooms: ['kitchen']}); assert.ok(low.prims.some(p => p.id === 'wall-cabinets' && p.dash === 'overhead')); assert.ok(!low.prims.some(p => p.id === 'sofa'));
});
test('a room is dimensioned wall by wall, a floor by its outline', () => {
  const k = draw(M, {kind: 'plan', rooms: ['kitchen']}), rooms = k.chains.filter(c => c.layer === 'dims-rooms').map(c => sizes(c)[0]).sort((a, b) => a - b); assert.deepEqual(rooms, [108, 168]);
  const len = c => sizes(c).reduce((a, b) => a + b, 0), long = k.chains.find(c => c.layer === 'dims-rooms' && len(c) === 168); assert.ok(long.stops.some(s => s.basis === 'estimated') && long.stops.some(s => s.basis === 'measured'), 'only the end with no wall is a guess');
  const door = k.chains.find(c => c.layer === 'dims-openings' && c.stops.some(s => s.id === 'rear-door')); near(sizes(door)[1], 74.25, 1e-6);
  const f = draw(M, {kind: 'plan', storey: 'first'}).chains.filter(c => c.layer === 'dims-overall').map(c => sizes(c).join()); assert.ok(f.includes('192') && f.includes('552') && f.includes('60,132') && f.includes('384,168'), f.join(' | '));
  for (const v of [{kind: 'plan'}, {kind: 'section'}, {kind: 'side'}]) { const rows = draw(M, v).chains.filter(c => c.out).map(c => { const at = c.stops.map(s => s.p[0] * Math.abs(c.dir[0]) + s.p[1] * Math.abs(c.dir[1])); return {k: c.out.join() + '/' + c.tier, a: Math.min(...at), b: Math.max(...at)}; }); rows.forEach((r, i) => rows.slice(i + 1).forEach(q => assert.ok(r.k !== q.k || r.a >= q.b - 1 || q.a >= r.b - 1, `two rows in one place: ${JSON.stringify([r, q])}`))); }
});
test('a ceiling plan shows what is overhead, not mirrored', () => {
  const c = draw(M, {kind: 'ceiling', storey: 'first'}), p = draw(M, {kind: 'plan', storey: 'first'}); assert.ok(c.prims.some(q => q.id === 'kitchen-light' && q.layer === 'services')); assert.ok(!c.prims.some(q => q.layer === 'furniture'));
  assert.deepEqual(poche(c).map(q => q.id).sort(), poche(p).map(q => q.id).sort()); assert.deepEqual(c.page.right, p.page.right); assert.ok(c.prims.some(q => q.text === `±9'-2" ceiling`));
});

// ---------------------------------------------------------------- 3 and 4. sections
test('a section is at the heights the data gives', () => {
  const d = draw(M, {kind: 'section'}), top = id => Math.max(...d.prims.filter(p => p.id === id && p.t === 'fill').flatMap(p => p.loops.flat().map(q => q[1])));
  near(top('floor-first'), 0); near(top('floor-second'), 120); near(top('roof'), 237);
  const gap = poche(d).filter(p => p.id === 'wing-rear').map(p => p.loops).flat(); near(Math.max(...all(gap).map(q => q[1]).filter(v => v < 60)), 0, 1 / 16, 'under the door'); assert.ok(all(gap).some(q => Math.abs(q[1] - 81.5) < 1 / 16), 'the door head');
  assert.deepEqual(d.levels.map(l => l.z), [-24.5, 0, 110, 120, 233, 252]);
});
test('no line lies behind what is cut', () => {
  for (const v of [{kind: 'section'}, {kind: 'section', cut: M.cuts[1].line, look: M.cuts[1].look}, {kind: 'plan', storey: 'first'}]) {
    const d = draw(M, v), caps = poche(d).map(p => p.loops);
    for (const p of d.prims) if (p.t === 'line' && p.layer !== 'names' && !p.dash) for (const t of [0.31, 0.62]) {
      const [a, b] = p.pts, u = a[0] + (b[0] - a[0]) * t, w = a[1] + (b[1] - a[1]) * t, n = [[0.15, 0], [-0.15, 0], [0, 0.15], [0, -0.15]];
      assert.ok(!caps.some(c => n.every(([x, y]) => inside(c, u + x, w + y))), `${p.id} is drawn inside a wall at ${u}, ${w}`);
    }
  }
});
test('flip mirrors it, and moving the cut there and back changes nothing', () => {
  const v = completeView(M, {kind: 'section'}), a = draw(M, v), b = draw(M, {...v, look: 'right'});
  near(a.bounds[0], -b.bounds[2]); near(a.bounds[2], -b.bounds[0]);
  const sum = d => poche(d).reduce((s, p) => s + area(p.loops), 0), mid = d => { const l = poche(d).flatMap(p => p.loops.flat().map(q => q[0])); return [Math.min(...l), Math.max(...l)]; };
  near(sum(a), sum(b), 1); near(mid(a)[0], -mid(b)[1]); near(mid(a)[1], -mid(b)[0]);
  const there = moveCut(M, v, [127, 40]); assert.equal(there.cut[0][0], 127); assert.equal(JSON.stringify(drawView(M, moveCut(M, there, [126, 40]))), JSON.stringify(drawView(M, v)));
  assert.equal(moveCut(M, v, [9999, 0]).cut[0][0], 191, 'it stays in the house');
  const t = turnCut(M, v, 87); near(t.cut[0][1], t.cut[1][1], 1e-6, 'it catches on the walls'); near(Math.abs(Math.atan2(...[1, 0].map(k => turnCut(M, v, 20).cut[1][k] - turnCut(M, v, 20).cut[0][k])) * 180 / Math.PI), 110, 0.01);
  assert.notDeepEqual(turnCut(M, v, 1).cut, v.cut, 'and lets go for a small step');
});
test('a room the cut crosses in several pieces is named in the widest, not in the slivers', () => {
  const j = {format: 'diagram', version: 1, id: 't', title: 'T', units: 'in', storeys: [{id: 'a', name: 'First floor', z: 0, ceiling: 96}], sides: [{id: 'n', name: 'Mill Race Road', look: [0, -1]}],
    rooms: [{id: 'hall', storey: 'a', name: 'Hall', poly: [[0, 0], [400, 0], [400, 100], [360, 100], [360, 40], [330, 40], [330, 100], [0, 100]]}]};
  const names = cut => draw(loadModel(j), {kind: 'section', cut, look: 'left'}).prims.filter(p => p.t === 'text' && p.layer === 'names');
  assert.equal(names([[-10, 20], [410, 20]]).length, 1);
  const two = names([[-10, 70], [410, 70]]); assert.equal(two.length, 1); assert.ok(two[0].at[0] < 330, 'in the wide piece');
  assert.match(draw(loadModel(j), {kind: 'section', cut: [[10, 0], [10, 100]], look: 'left'}).subtitle + draw(loadModel(j), {kind: 'section', cut: [[-10, 70], [410, 70]], look: 'left'}).subtitle, /Mill Race Road/);
});
test('a section of one room is that room', () => {
  const d = draw(M, {kind: 'section', rooms: ['kitchen']}); assert.equal(d.view.detail, 'room'); near(d.bounds[3], 122); near(d.bounds[1], -12); assert.deepEqual(d.levels.map(l => l.name), ['Floor', 'Ceiling']);
  assert.deepEqual(draw(M, {kind: 'section', rooms: ['kitchen'], cut: [[0, 0], [100, 0]]}).view.cut, d.view.cut, 'a cut that misses the room is put back through it');
});

// ---------------------------------------------------------------- 5. walls of a room
test('a wall seen from inside the room', () => {
  const win = M.openings.find(o => o.id === 'wing-west-win-8'), d = draw(M, {kind: 'wall', rooms: ['kitchen'], wall: 3}), h = d.chains.find(c => c.layer === 'dims-heights' && c.out[0] === 1);
  assert.deepEqual(h.stops.map(s => s.p[1]), [0, ...win.z, 110]);
  assert.ok(sizes(d.chains.find(c => c.layer === 'dims-openings')).some(x => Math.abs(x - (win.u[1] - win.u[0])) < 1e-6)); assert.equal(sizes(d.chains.find(c => c.layer === 'dims-rooms'))[0], 168);
  assert.ok(!d.prims.some(p => ['refrigerator', 'base-cabinets', 'wall-cabinets', 'sink'].includes(p.id)), 'what stands behind you is not on it');
  const e = draw(M, {kind: 'wall', rooms: ['kitchen'], wall: 1}), box = e.prims.filter(p => p.id === 'wall-cabinets' && p.t === 'line').flatMap(p => p.pts.map(q => q[1])); near(Math.min(...box), 54); near(Math.max(...box), 84);
  assert.ok(draw(M, {kind: 'wall', rooms: ['kitchen'], wall: 0}).notes.some(n => n.includes('no wall on this side')));
});

// ---------------------------------------------------------------- 6. before and after
test('eras: one, the other, and both', () => {
  const ids = era => new Map(draw(M, {kind: 'plan', storey: 'first', era}).prims.filter(p => p.layer === 'openings').map(p => [p.id, p.change]));
  assert.ok(ids('existing').has('wing-rear-window') && !ids('existing').has('rear-door')); assert.ok(ids('proposed').has('rear-door') && !ids('proposed').has('wing-rear-window'));
  const b = ids('both'); assert.equal(b.get('wing-rear-window'), 'gone'); assert.equal(b.get('rear-door'), 'new'); assert.deepEqual([...b.values()].filter(Boolean).sort(), ['gone', 'new']);
  const p = draw(M, {kind: 'plan', storey: 'first', era: 'both'}); assert.ok(p.prims.some(q => q.id === 'wing-rear' && q.change === 'gone'), 'the brick that comes out for the door');
  for (const v of [{kind: 'section'}, {kind: 'side', side: 'rear'}, {kind: 'wall', rooms: ['kitchen'], wall: 2}]) assert.deepEqual([...new Set(draw(M, {...v, era: 'both'}).prims.filter(q => q.layer === 'openings').map(q => q.change).filter(Boolean))].sort(), ['gone', 'new'], v.kind);
});
test('a layer that is off hides nothing', () => {
  const cut = [[-12, 100], [204, 100]], len = (d, id) => d.prims.filter(p => p.t === 'line' && p.id === id).reduce((s, p) => s + Math.hypot(p.pts[1][0] - p.pts[0][0], p.pts[1][1] - p.pts[0][1]), 0), v = {kind: 'section', cut, look: 'left'};
  const plain = drawView(M, v), on = new Set(LAYERS.map(l => l.id)), full = drawView(M, v, {layers: on}); on.delete('furniture'); const off = drawView(M, v, {layers: on});
  for (const d of [plain, full, off]) assert.ok(d.prims.some(p => p.layer === 'furniture'), 'it is still there to switch on'); assert.ok(len(off, 'rear-main-win-7') > len(full, 'rear-main-win-7') + 1 && Math.abs(len(plain, 'rear-main-win-7') - len(off, 'rear-main-win-7')) < 1, 'the dresser in front of the window');
});

test('a thing that is not drawn is not named', () => {
  const names = (v, o) => draw(M, v, o).prims.filter(p => p.t === 'text' && p.layer === 'labels').map(p => p.text), kitchen = {kind: 'plan', rooms: ['kitchen']};
  assert.ok(names(kitchen).includes('Refrigerator') && names(kitchen).includes('Wall cabinets'), 'one is drawn, one is dashed overhead');
  assert.deepEqual(names({...kitchen, kind: 'ceiling'}), ['Ceiling light']);
  const on = new Set(LAYERS.map(l => l.id)); on.delete('fixtures'); on.delete('overhead'); assert.ok(!names(kitchen, {layers: on}).some(n => /Refrigerator|cabinets/.test(n)));
});

test('the outside from overhead: nothing cut, the roof whole, its size and the yard', () => {
  const d = draw(M, {kind: 'above', rooms: ['kitchen']}); assert.deepEqual([d.view.detail, d.view.rooms, d.key], ['outside', [], 'above']);
  assert.ok(!d.prims.some(p => p.t === 'fill' && p.fill === 'poche') && d.prims.some(p => p.layer === 'roof' && p.t === 'line') && d.prims.some(p => p.layer === 'site' && p.t === 'line'));
  assert.ok(!d.prims.some(p => p.layer === 'furniture' || p.id === 'refrigerator'), 'nothing indoors');
  const wide = d.chains.find(c => c.tier === 2 && Math.abs(c.dir[0]) > 0.9).stops.map(s => s.p[0]), xs = M.walls.flatMap(w => w.line.map(p => p[0])); assert.ok(Math.abs(wide[1] - wide[0] - 192) < 0.1, 'the lot is 16 feet and so is the house'); assert.ok(wide[1] >= Math.max(...xs));
  assert.equal(capabilities(loadModel({...copy(json), items: []})).above.why, 'A roof plan needs roof solids');
});
test('the street does not decide how big the roof plan is, and steps are not dimensioned', () => {
  const d = draw(M, {kind: 'above'}), street = M.items.find(i => i.type === 'paving'); assert.ok(street.box[3] - street.box[0] > 900 && d.bounds[2] - d.bounds[0] < 300);
  for (const p of d.prims) for (const [u, v] of p.t === 'text' ? [p.at] : p.pts || p.loops.flat()) assert.ok(u >= d.bounds[0] - 0.01 && u <= d.bounds[2] + 0.01 && v >= d.bounds[1] - 0.01 && v <= d.bounds[3] + 0.01, `${p.id} is off the page`);
  assert.deepEqual(d.chains.find(c => c.tier === 1 && c.dir[0]).stops.map(s => s.p[0]), [0, 60, 192]);
});
test('corners a hair apart on a skewed wall do not make a chain of slivers', () => {
  // a jog in the front whose wall leans 9/16": two corners of the outline that far apart
  const j = copy(json); j.walls = [[[0, 0], [200, 0]], [[200, 0], [200.5625, -60]], [[200.5625, -60], [400, -60]], [[400, -60], [400, 300]], [[400, 300], [0, 300]], [[0, 300], [0, 0]]].map((line, i) => ({id: `w${i}`, type: 'exterior', line, t: 6, z: [0, 100], basis: 'measured', source: 'made up'})); j.openings = []; j.rooms = []; j.items = []; j.stairs = [];
  const c = draw(loadModel(j), {kind: 'plan'}).chains.filter(c => c.layer === 'dims-overall'); assert.ok(c.length >= 2);
  for (const {stops, dir} of c) stops.slice(1).forEach((s, i) => { const n = (s.p[0] - stops[i].p[0]) * dir[0] + (s.p[1] - stops[i].p[1]) * dir[1]; assert.ok(n > 3, `a ${n.toFixed(2)}" dimension`); });
});

// ---------------------------------------------------------------- 7. what was wrong once
test('a side of the house names only the openings in the walls you see', () => {
  const front = new Set(M.openings.filter(o => o.wall === 'front').map(o => o.id)), back = new Set(M.openings.filter(o => o.wall === 'rear-main' || o.wall === 'wing-rear').map(o => o.id));
  for (const [side, own] of [['front', front], ['rear', back]]) {
    const d = draw(M, {kind: 'side', side}), drawn = new Set(d.prims.filter(p => p.layer === 'openings' || p.layer === 'tags').map(p => p.id)), said = new Set(d.chains.flatMap(c => c.stops.map(s => s.id)).filter(id => M.openings.some(o => o.id === id)));
    for (const id of [...drawn, ...said]) assert.ok(own.has(id), `${side} shows ${id}`);
    assert.ok(said.size > 2 && drawn.size > 3, `${side}: ${[...said]}`);
  }
  const heads = draw(M, {kind: 'side', side: 'front'}).chains.find(c => c.layer === 'dims-heights' && c.out[0] === -1).stops.map(s => s.p[1]); assert.ok(!heads.includes(90), 'the back window\u2019s head is not on the front');
  // through an open archway you do see the door behind it, but it is not dimensioned as the front's
  const j = copy(json); j.walls.push({id: 'screen', type: 'exterior', line: [[0, -60], [192, -60]], t: 6, z: [-24, 110], basis: 'measured'}); j.openings.push({id: 'arch', type: 'opening', wall: 'screen', u: [10, 182], z: [-24, 105], basis: 'measured'});
  const a = draw(loadModel(j), {kind: 'side', side: 'front'}); assert.ok(a.prims.some(p => p.id === 'front-door') && !a.chains.some(c => c.stops.some(s => s.id === 'front-door')));
});
test('one field can be less sure than the rest, and that shows everywhere it is used', () => {
  const thin = copy(json); for (const w of thin.walls) w.basis_of = {t: 'estimated'};
  const t = loadModel(thin), sure = (m, v, layer) => draw(m, v).chains.filter(c => c.layer === layer).flatMap(c => c.stops.map(s => s.basis));
  for (const v of [{kind: 'plan', storey: 'first'}, {kind: 'section'}]) { const c = draw(t, v).chains.filter(c => c.layer === 'dims-overall' && c.dir[0]); assert.ok(c.length && c.every(c => c.stops.every(s => isEstimate(s.basis))), `${v.kind}: the outside faces depend on the thickness`); }
  assert.ok(draw(t, {kind: 'plan'}).prims.filter(p => p.t === 'fill' && p.fill === 'poche').every(p => p.basis === 'estimated')); assert.ok(sure(t, {kind: 'plan', rooms: ['living']}, 'dims-rooms').includes('measured'), 'a room is between the inside faces: its own outline says');
  const loose = copy(json); loose.rooms.find(r => r.id === 'study').basis_of = {poly: 'estimated'}; const l = loadModel(loose), s = l.by.rooms.get('study');
  assert.equal(roomSize(l, 'study').basis, 'estimated'); assert.ok(sure(l, {kind: 'plan', rooms: ['study']}, 'dims-rooms').every(isEstimate) && sure(l, {kind: 'section', rooms: ['study']}, 'dims-rooms').every(isEstimate)); assert.equal(roomWalls(l, 'study')[1].basis, 'estimated');
  assert.equal(s.basis_of.floor, 'measured', 'its heights are as sure as they were');
  for (const [k, f] of [['walls', 'line'], ['rooms', 'size'], ['openings', 'z'], ['items', 'z'], ['storeys', 'cut'], ['stairs', 'width']]) { const j = copy(json); j[k][0].basis_of = {[f]: 'estimated'}; assert.ok(checkModel(j).some(p => p.level === 'error' && p.text.includes(`can't name "${f}"`)), `${k}: ${f}`); }
});
test('what the example only guessed is marked as a guess', () => {
  const est = (id, f) => { const t = [...json.storeys, ...json.rooms, ...json.openings, ...json.items].find(t => t.id === id); return isEstimate(t.basis_of?.[f] || t.basis); };
  for (const [id, f] of [['first', 'ceiling'], ['kitchen', 'ceiling'], ['second', 'ceiling'], ['front-bedroom', 'ceiling'], ['study', 'ceiling'], ['wing-rear-win-12', 'u'], ['rear-door', 'u'], ['rear-door', 'head'], ['coping', '']]) assert.ok(est(id, f), `${id} ${f}`);
  assert.ok(!est('second', 'z') && !est('rear-door', 'sill')); assert.equal(json.rooms.find(r => r.id === 'kitchen').source, 'scan');
  const top = draw(M, {kind: 'section'}).levels.find(l => l.name === 'Top of the building'); assert.equal(top.basis, 'estimated'); assert.equal(top.short, 'Top');
  assert.ok(draw(M, {kind: 'plan', rooms: ['kitchen']}).notes.some(n => n.startsWith('Good to about 1"') && n.includes('Kitchen')), 'how good a scan is, said'); assert.ok(!draw(M, {kind: 'plan', rooms: ['living']}).notes.some(n => n.startsWith('Good to about') && n.includes('Living')));
});
test('a number that is not there, or not a number, is an error and never a crash', () => {
  const wrong = (change, at, words) => { const j = copy(json); change(j); const got = checkModel(j); assert.ok(got.some(p => p.level === 'error' && p.at === at && p.text.includes(words)), `${at}: ${words}, got ${JSON.stringify(got.slice(0, 3))}`); };
  const R = json.rooms[0].id, O = json.openings[0].id, W = json.walls[0].id;
  wrong(j => { j.rooms[0].poly[1] = null; }, `rooms/${R}`, 'missing or not a number'); wrong(j => { j.rooms[0].poly[1][0] = null; }, `rooms/${R}`, 'missing or not a number');
  wrong(j => { j.walls[0].t = -12; }, `walls/${W}`, 'more than 0'); wrong(j => { delete j.walls[0].line; }, `walls/${W}`, 'two points'); wrong(j => { delete j.openings[0].u; }, `openings/${O}`, '"u"'); wrong(j => { j.openings[0].z = [0, '80']; }, `openings/${O}`, '"z"');
  wrong(j => { j.items[0].shapes = [{poly: [[0, 0], [1, null], [1, 1]], z: [0, 1]}]; }, `items/${json.items[0].id}`, 'not a number'); wrong(j => { j.stairs[0].path = []; }, `stairs/${json.stairs[0].id}`, 'path'); wrong(j => { j.storeys[0].z = null; }, 'storeys/first', 'not a number');
  wrong(j => { j.linework = [{view: {kind: 'plan'}, prims: [{t: 'fill', layer: 'walls', fill: '"/><script>', loops: [[[0, 0], [1, 0], [1, 1]]]}]}]; }, 'linework/0', 'not in the form'); wrong(j => { j.linework = [{view: {kind: 'plan'}, prims: [{t: 'line', layer: 'x"><img>', pts: [[0, 0], [1, 1]]}]}]; }, 'linework/0', 'No layer');
});
test('a room with slanted walls has no number that depends on where the line is', () => {
  const j = {format: 'diagram', version: 1, id: 'x', title: 'x', units: 'in', storeys: [{id: 'a', name: 'A', z: 0, ceiling: 96, basis: 'measured'}], rooms: [{id: 'tri', name: 'Attic nook', storey: 'a', poly: [[0, 0], [200, 0], [0, 150]], basis: 'measured'}, {id: 'box', name: 'Box', storey: 'a', poly: [[0, -120], [200, -120], [200, -10], [0, -10]], basis: 'measured'}]};
  const d = draw(loadModel(j), {kind: 'plan'}), said = d.chains.filter(c => c.layer === 'dims-rooms'); assert.deepEqual([...new Set(said.flatMap(c => c.stops.map(s => s.id)))], ['box']); assert.ok(d.notes.some(n => n.includes('Attic nook') && !n.includes('Box')));
  assert.deepEqual(draw(loadModel(j), {kind: 'plan', rooms: ['tri']}).chains.filter(c => c.layer === 'dims-rooms').map(c => Math.round(sizes(c)[0])).sort((a, b) => a - b), [150, 200, 250], 'picked, every wall has its length');
});

// ---------------------------------------------------------------- 8. what the example hasn't got
const box = (x0, x1, y0, y1) => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], K = {basis: 'measured', source: 'made up'}, SQ = Math.SQRT1_2;
const barn = {
  format: 'diagram', version: 1, id: 'barn', title: 'Barn', units: 'in', frame: {turn: 0, up_bearing: 0},
  storeys: [{id: 'g', name: 'Ground floor', short: 'G', z: 0, ceiling: 96, cut: 48, ...K}, {id: 'u', name: 'Loft', short: 'L', z: 108, ceiling: 84, cut: 48, ...K}],
  rooms: [{id: 'hall', name: 'Hall', storey: 'g', poly: [[6, 6], [234, 6], [234, 114], [120, 114], [120, 354], [6, 354]], holes: [[[40, 200], [70, 200], [70, 230], [40, 230]]], ...K}, {id: 'loft', name: 'Loft room', storey: 'u', poly: box(6, 234, 6, 354), ...K}],
  walls: [
    {id: 'south', type: 'exterior', line: [[0, 3], [240, 3]], t: 6, z: [0, 200], top: [[0, 200], [120, 290], [240, 200]], ...K}, {id: 'north', type: 'exterior', line: [[240, 357], [0, 357]], t: 6, z: [0, 200], top: [[0, 200], [120, 290], [240, 200]], ...K},
    {id: 'west', type: 'exterior', line: [[3, 354], [3, 6]], t: 6, z: [0, 200], ...K}, {id: 'east', type: 'exterior', line: [[237, 6], [237, 354]], t: 6, z: [0, 200], ...K},
    {id: 'skew', type: 'partition', line: [[130, 130], [130 + 100 * SQ, 130 + 100 * SQ]], t: 4, z: [0, 96], ...K},
  ],
  openings: [{id: 'door', tag: 'D', type: 'door', works: 'swing', wall: 'south', u: [40, 76], z: [0, 80], swing: {hinge: 'end', into: 'left'}, ...K, basis_of: {head: 'estimated'}}, {id: 'gable-window', tag: 'W', type: 'window', works: 'casement', wall: 'south', u: [90, 150], z: [200, 260], ...K},
    {id: 'skew-door', type: 'door', works: 'swing', wall: 'skew', u: [30, 60], z: [0, 80], swing: {hinge: 'both', into: 'right'}, ...K}],
  stairs: [{id: 'stair', name: 'Stair', from: 'g', to: 'u', path: [[27, 130], [27, 240], [67, 240], [67, 150]], z: [0, 108], width: 36, risers: 15, tread: 10, ...K}],
  items: [{id: 'roof-w', name: 'Roof', type: 'roof', shapes: [{poly: box(-12, 120, -12, 372), z: [[200, 0.75, 0], [208, 0.75, 0]]}], ...K}, {id: 'roof-e', name: 'Roof', type: 'roof', shapes: [{poly: box(120, 252, -12, 372), z: [[380, -0.75, 0], [388, -0.75, 0]]}], ...K},
    {id: 'loft-floor', name: 'Loft floor', type: 'slab', shapes: [{poly: box(6, 234, 6, 354), holes: [box(9, 85, 130, 258)], z: [96, 108]}], ...K}, {id: 'post', name: 'Post', type: 'column', shapes: [{v: [200, 200, 0, 212, 200, 0, 206, 210, 0, 200, 200, 96, 212, 200, 96, 206, 210, 96], f: [0, 1, 2, 3, 5, 4, 0, 4, 1, 0, 3, 4, 1, 5, 2, 1, 4, 5, 2, 3, 0, 2, 5, 3]}], ...K}],
};
const B = loadModel(barn);
test('a gable, a window high in it, and a roof that slopes', () => {
  assert.deepEqual(checkModel(barn).filter(p => p.level === 'error'), []);
  const s = draw(B, {kind: 'side', side: B.sides.find(q => q.look[1] === 1).id}), y = s.prims.filter(p => p.id === 'gable-window' && p.t === 'line').flatMap(p => p.pts.map(q => q[1])); near(Math.min(...y), 200); near(Math.max(...y), 260);
  const c = draw(B, {kind: 'section', cut: [[-12, 180], [252, 180]], look: 'left'}), roof = c.prims.filter(p => p.t === 'fill' && p.id === 'roof-w').flatMap(p => p.loops.flat()); near(Math.max(...roof.map(p => p[1])), 298); near(Math.min(...roof.map(p => p[1])), 191);
  const cut = draw(B, {kind: 'section', cut: [[-12, 3], [252, 3]], look: 'left'}); near(area(poche(cut).filter(p => p.id === 'south').flatMap(p => p.loops)), 240 * 200 + 240 * 90 / 2 - 36 * 80 - 60 * 60, 1, 'the gable wall, cut along its length');
  assert.ok(draw(B, {kind: 'side', side: B.sides[0].id}).prims.some(p => p.id === 'door' && p.basis === 'estimated' && p.pts?.every(q => Math.abs(q[1] - 80) < 0.1)), 'a head we only guessed is drawn as a guess');
});
test('walls at an angle, holes and concave rooms', () => {
  const d = draw(B, {kind: 'plan', storey: 'g'}); near(area(poche(d).filter(p => p.id === 'skew').flatMap(p => p.loops)), (100 - 30) * 4, 0.5); assert.equal(d.prims.filter(p => p.t === 'arc' && p.id === 'skew-door').length, 2);
  near(area(d.prims.find(p => p.fill === 'room').loops), 228 * 108 + 114 * 240 - 900, 0.5); near(roomSize(B, 'hall').area, (228 * 108 + 114 * 240 - 900) / 144, 1e-6);
  near(area([triangulate(barn.rooms[0].poly, barn.rooms[0].holes)].flatMap(t => Array.from({length: t.length / 3}, (_, i) => t.slice(i * 3, i * 3 + 3)))), 228 * 108 + 114 * 240 - 900, 1e-6);
  const r = draw(B, {kind: 'plan', rooms: ['hall']}).chains.filter(c => c.layer === 'dims-rooms').map(c => sizes(c)[0]); assert.ok(r.includes(240) && r.includes(228) && r.includes(348), r.join());
  const turned = loadModel({...barn, frame: {turn: 90}}), t = drawView(turned, {kind: 'plan', storey: 'g'}); near(t.bounds[2] - t.bounds[0], d.bounds[3] - d.bounds[1], 0.01); near(area(poche(t).flatMap(p => p.loops)), area(poche(d).flatMap(p => p.loops)), 1);
});
test('stairs: the risers in the data, up to the break and dashed beyond, down from above', () => {
  const {lines} = stairRuns(barn.stairs[0]); assert.equal(lines.length, 15);
  const g = draw(B, {kind: 'plan', storey: 'g'}).prims.filter(p => p.id === 'stair'), u = draw(B, {kind: 'plan', storey: 'u'}).prims.filter(p => p.id === 'stair');
  assert.ok(draw(B, {kind: 'section'}).notes.some(n => n.endsWith('not in the data: Stair')));
  assert.ok(g.some(p => p.text === 'Up 15') && g.some(p => p.dash === 'overhead')); assert.ok(u.some(p => p.text === 'Down 15') && !u.some(p => p.dash)); assert.ok(!draw(M, {kind: 'plan', storey: 'second'}).prims.some(p => p.id === 'porch-stair'));
});
test('a section says how many risers a stair has and how big, and which of it is a guess', () => {
  const step = i => ({poly: [[9, 130 + i * 10], [45, 130 + i * 10], [45, 140 + i * 10], [9, 140 + i * 10]], z: [0, (i + 1) * 7.2]}), with_ = more => { const j = copy(barn); Object.assign(j.stairs[0], {path: [[27, 130], [27, 270]], shapes: Array.from({length: 14}, (_, i) => step(i)), ...more}); return draw(loadModel(j), {kind: 'section', cut: [[60, -12], [60, 372]], look: 'left'}).prims.filter(p => p.t === 'text' && p.layer === 'stairs'); };
  const [a] = with_({}); assert.equal(a.text, `15 risers at 7 3/16", 10" treads`); assert.equal(a.basis, 'measured');
  assert.equal(with_({basis_of: {tread: 'estimated'}})[0].text, `15 risers at 7 3/16", \u00b110" treads`); assert.equal(with_({basis: 'estimated'})[0].text, `\u00b115 risers at \u00b17 3/16", \u00b110" treads`);
});
test('outlines join, subtract and keep who drew them', () => {
  const sq = (x, y, s) => [[x, y], [x + s, y], [x + s, y + s], [x, y + s]], sum = r => r.reduce((s, l) => s + area([l.pts]) * (l.pts.reduce((t, p, i) => { const q = l.pts[(i + 1) % l.pts.length]; return t + p[0] * q[1] - q[0] * p[1]; }, 0) > 0 ? 1 : -1), 0);
  near(sum(regions([{loops: [sq(0, 0, 10)], tag: 'a'}, {loops: [sq(10, 0, 10)], tag: 'b'}])), 200, 1e-6); near(sum(regions([{loops: [sq(0, 0, 10)]}, {loops: [sq(5, 5, 10)]}])), 175, 1e-6);
  near(sum(regions([{loops: [sq(0, 0, 10)]}, {loops: [sq(5, 5, 10)], set: 1}], (a, b) => a && !b)), 75, 1e-6); near(sum(regions([{loops: [sq(0, 0, 10)]}, {loops: [sq(2, 2, 3)], set: 1}], (a, b) => a && !b)), 91, 1e-6);
  assert.deepEqual([...new Set(regions([{loops: [sq(0, 0, 10)], tag: 'a'}, {loops: [sq(10, 0, 10)], tag: 'b'}])[0].tags)].sort(), ['a', 'b']);
});
test('precomputed linework is used where it matches', () => {
  const j = copy(json), side = j.sides[0].id; j.linework = [{view: {kind: 'side', side}, bounds: [0, 0, 192, 250], prims: [{t: 'line', layer: 'walls', w: 'object', pts: [[0, 0], [192, 0]]}]}];
  const m = loadModel(j), d = draw(m, {kind: 'side', side}); assert.equal(d.prims.filter(p => p.t === 'line').length, 1); assert.deepEqual(d.bounds, [0, 0, 192, 250]); assert.ok(draw(m, {kind: 'side', side: j.sides[1].id}).prims.length > 10);
});
test('views are filled in and never throw', () => {
  for (const v of [null, {}, {kind: 'nonsense'}, {kind: 'wall'}, {kind: 'wall', rooms: ['nope'], wall: 99}, {kind: 'section', cut: [[1, 1], [1, 1]]}, {kind: 'section', cut: 'x'}, {kind: 'plan', at: NaN, rooms: 7, storey: 4, era: 'then'}, {kind: 'side', side: 'under'}]) draw(M, v);
  const v = completeView(M, {kind: 'section', rooms: ['study', 'kitchen']}); assert.deepEqual(v.rooms, ['study']); assert.deepEqual(completeView(M, v), v);
  for (const s of M.storeys) for (const r of M.rooms.filter(r => r.storey === s.id)) { draw(M, {kind: 'plan', rooms: [r.id]}); draw(M, {kind: 'section', rooms: [r.id]}); for (const w of roomWalls(M, r.id)) draw(M, {kind: 'wall', rooms: [r.id], wall: w.i}); }
  assert.deepEqual([12, 11.97, 148.5, 9.25, 0.0625, 24, 96.5, -3].map(inchText), [`1'-0"`, `1'-0"`, `12'-4 1/2"`, `9 1/4"`, `1/16"`, `2'-0"`, `8'-0 1/2"`, `-3"`]);
});
test('quick is the cut and the levels only', () => {
  const v = {kind: 'section'}, q = draw(M, v, {quick: true}), d = draw(M, v); assert.equal(q.quick, true); assert.deepEqual(q.bounds, d.bounds); assert.deepEqual(q.levels, d.levels); assert.equal(q.chains.length, 0);
  near(poche(q).reduce((s, p) => s + area(p.loops), 0), poche(d).reduce((s, p) => s + area(p.loops), 0), 0.5);
});
test('the drawer gives only the newest request', async () => {
  const w = createDrawer(json), r = await Promise.all([w.draw({kind: 'plan'}), w.draw({kind: 'section'}), w.draw({kind: 'side'})]); assert.deepEqual(r.map(d => d?.view.kind ?? null), [null, null, 'side']);
  assert.equal(JSON.stringify(w.drawNow({kind: 'plan'})), JSON.stringify(drawView(M, {kind: 'plan'}))); const p = w.draw({kind: 'plan'}); w.destroy(); assert.equal(await p, null);
});

// ---------------------------------------------------------------- 9. fast enough (this machine is shared: the best of a few)
const best = (f, n = 7) => { let b = Infinity; for (let i = 0; i < n; i++) { const t = performance.now(); f(); b = Math.min(b, performance.now() - t); } return b; };
test('fast enough', t => {
  for (const [n, v] of Object.entries(FIXTURES)) { const a = best(() => drawView(M, v)), q = best(() => drawView(M, v, {quick: true})); t.diagnostic(`${n}: ${a.toFixed(0)} ms, quick ${q.toFixed(1)} ms`); assert.ok(a < 60 && q < 10, `${n} took ${a.toFixed(0)} ms, quick ${q.toFixed(1)}`); }
  const big = copy(json); let k = 0;   // every room full of round tables
  for (const s of big.storeys) for (let x = 20; x < 176; x += 13) for (let y = 20; y < 366; y += 9) big.items.push({id: `t${k++}`, name: 'Table', type: 'furniture', basis: 'measured', shapes: [0, 1].map(q => ({poly: Array.from({length: 24}, (_, i) => [x + (q ? 1 : 4) * Math.cos(i * Math.PI / 12), y + (q ? 1 : 4) * Math.sin(i * Math.PI / 12)]), z: q ? [s.z, s.z + 28] : [s.z + 28, s.z + 29]}))});
  const m = loadModel(big), tri = big.items.length * 2 * 92; assert.ok(tri > 60000);
  for (const v of [{kind: 'section'}, {kind: 'plan'}, {kind: 'side'}]) { const a = best(() => drawView(m, v), 3), q = best(() => drawView(m, v, {quick: true}), 5); t.diagnostic(`${v.kind} of ${k} tables: ${a.toFixed(0)} ms, quick ${q.toFixed(1)} ms`); assert.ok(a < 1000 && q < 40, `${v.kind} took ${a.toFixed(0)} ms, quick ${q.toFixed(1)}`); }
});

// ---------------------------------------------------------------- the exporter's helper
test('diagram_data.py turns solids into shapes and catches mistakes', () => {
  const r = spawnSync('python3', ['-B', new URL('./test_diagram_data.py', import.meta.url).pathname], {encoding: 'utf8'}); assert.equal(r.status, 0, r.stderr);
});

test('a thing with no room given goes to the room of its own version, and a room in another one\'s hole is no overlap', () => {
  const box = (x0, y0, x1, y1) => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], chair = (id, eras) => ({id, name: 'Chair', type: 'furniture', storey: 's', basis: 'measured', source: 'scan', ...(eras && {eras}), shapes: [{poly: box(50, 50, 70, 70), z: [0, 30]}]});
  const room = (id, eras, poly, holes) => ({id, name: id, storey: 's', poly, basis: 'measured', source: 'scan', ...(eras && {eras}), ...(holes && {holes})});
  const j = {format: 'diagram', version: 1, id: 't', title: 'T', units: 'in', eras: [{id: 'old', name: 'Old'}, {id: 'new', name: 'New'}], era: 'new', storeys: [{id: 's', name: 'Floor', z: 0, ceiling: 96}],
    rooms: [room('before', ['old'], box(0, 0, 200, 200)), room('after', ['new'], box(0, 0, 200, 200), [box(120, 120, 180, 180)]), room('booth', ['new'], box(120, 120, 180, 180))],
    walls: [], openings: [], stairs: [], items: [chair('a', ['old']), chair('b', ['new']), chair('c')]};
  assert.deepEqual(loadModel(copy(j)).items.map(i => i.room), ['before', 'after', 'before']);
  const over = x => checkModel(x).filter(w => w.text.includes('Overlaps'));
  assert.deepEqual(over(copy(j)), []);
  const bad = copy(j); delete bad.rooms[1].holes; assert.equal(over(bad).length, 1);
  const shut = copy(j); shut.items = [chair('d', ['old'])]; shut.rooms = shut.rooms.slice(1); assert.equal(loadModel(shut).items[0].room, undefined);
});

test('a room picked in one version is not drawn over another: the room where it was takes its place', () => {
  const box = (x0, y0, x1, y1) => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], room = (id, eras, poly) => ({id, name: id, storey: 's', poly, basis: 'measured', source: 'scan', ...(eras && {eras})});
  const m = loadModel({format: 'diagram', version: 1, id: 't', title: 'T', units: 'in', eras: [{id: 'old', name: 'Old'}, {id: 'new', name: 'New'}], era: 'new', storeys: [{id: 's', name: 'Floor', z: 0, ceiling: 96}],
    rooms: [room('shop', ['old'], box(0, 0, 240, 120)), room('bar', ['new'], box(0, 0, 144, 120)), room('shed', ['old'], box(300, 0, 360, 60)), room('hall', null, box(0, 120, 240, 180))], walls: [], openings: [], stairs: [], items: []});
  assert.deepEqual(roomsIn(m, ['shop', 'hall'], 'new'), ['bar', 'hall']); assert.deepEqual(roomsIn(m, ['shed'], 'new'), []); assert.deepEqual(roomsIn(m, ['shop'], 'both'), ['shop']);
  const v = completeView(m, {kind: 'plan', storey: 's', rooms: ['shop', 'hall'], era: 'new'}); assert.deepEqual(v.rooms, ['hall']);
  const w = completeView(m, {kind: 'wall', rooms: ['shop'], era: 'new'}); assert.deepEqual(w.rooms, ['bar']);
  assert.equal(floorArea(m, 's').area, 220); assert.equal(floorArea(m, 's', 'old').area, 325);
});
