// node --test tools/check_diagram_output.mjs
// Dimensions and files (site/diagrams/dims.js, svg.js, export.js) from the sample Drawings and a few
// made up here. The PDF and DXF are opened again by programs that know nothing of this one
// (pypdfium2 and ezdxf, through uv) and measured. PNG needs a canvas: tools/check_diagrams.py.
import test from 'node:test';
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {LAYERS, PAPERS, SCALES, defaultLayers, isEstimate} from '../site/diagrams/contract.js';
import {loadModel} from '../site/diagrams/model.js';
import {drawView} from '../site/diagrams/project.js';
import {areaText, boxesTouch, dimBox, dimLines, feet, fitDims, layoutDims, layoutText, levelMarks, makeDim, moveDim, parseFeet, resnap, segHitsBox, snapPoints, snapTo, visible} from '../site/diagrams/dims.js';
import {legend, pickScale, pxPerInAt, sheetSize, toSVG} from '../site/diagrams/svg.js';
import {exportDXF, exportPDF, exportSVG, fileName, pagePlan, pngWithDpi, winAnsi} from '../site/diagrams/export.js';

const dir = new URL('./fixtures/diagrams/', import.meta.url);
const FIX = Object.fromEntries(readdirSync(dir).filter(f => f.endsWith('.json')).map(f => [f.replace('.json', ''), JSON.parse(readFileSync(new URL(f, dir)))]));
const ALL = new Set(LAYERS.map(l => l.id)), START = d => defaultLayers(d.view.kind, d.view.detail);
const near = (a, b, e = 1e-6) => assert.ok(Math.abs(a - b) <= e, `${a} is not ${b}`);

// a small drawing: lines are [a, b, more], chains as in the contract
const drawing = (o = {}) => ({v: 1, view: {kind: 'plan', detail: 'floor', storey: 'x', rooms: []}, key: 'plan/x', title: 'Test plan', subtitle: '', bounds: [0, 0, 120, 120], page: {right: [1, 0, 0], up: [0, 1, 0], away: [0, 0, -1], origin: [0, 0, 0]}, levels: [], notes: [], counts: {}, quick: false, prims: [], chains: [], ...o});
const ln = (a, b, more) => ({t: 'line', layer: 'walls', id: 'w', basis: 'measured', w: 'profile', pts: [a, b], ...more});
const poche = (u0, v0, u1, v1, more) => ({t: 'fill', layer: 'walls', id: 'w', basis: 'measured', fill: 'poche', loops: [[[u0, v0], [u1, v0], [u1, v1], [u0, v1]]], ...more});
const stops = (...s) => s.map(([u, v, basis = 'measured']) => ({p: [u, v], basis}));

// ---------------------------------------------------------------- warnings
test('a warning goes out whole with every file, however many notes come before it', () => {
  const last = 'Do not hang anything from this drawing: nobody has checked what the wall can carry';
  const d = drawing({prims: [poche(0, 0, 120, 6)], notes: [...Array.from({length: 9}, (_, i) => `Good to about ${i + 2} inches, however fine the numbers look: a long list of the things this one is about`), last]});
  for (const paper of Object.keys(PAPERS)) for (const portrait of [false, true]) {
    const o = {model: {title: 'A house'}, layers: ALL, paper, portrait}, p = pagePlan(d, o), svg = exportSVG(d, o), words = [...svg.matchAll(/<text[^>]*>([^<]*)</g)].map(m => m[1]).join(' ');
    for (const n of d.notes) assert.ok(words.includes(n), `${paper}: ${n}`);
    assert.ok(!words.includes('\u2026'), 'nothing cut short');
    // and the drawing is still clear of them
    const [, y0, , y1] = sheetSize(PAPERS[paper], portrait, p.more).area;
    if (paper === 'letter') assert.ok(p.more > 0, 'the strip grew'); assert.equal(p.rows, 1); assert.ok((p.bounds[3] - p.bounds[1]) * p.pxPerIn <= y1 - y0 + 0.01, `${paper}: clear of the notes`);
    const code = String(exportDXF(d, o)).split('\r\n'), said = [];
    for (let i = 0, on = ''; i < code.length - 1; i += 2) { if (code[i] === '8') on = code[i + 1]; if (code[i] === '1' && on === 'NOTES') said.push(code[i + 1]); }
    const dxf = said.join(' ');
    for (const n of d.notes) assert.ok(dxf.includes(n), `dxf: ${n}`);
  }
  assert.equal(pagePlan(drawing({prims: [poche(0, 0, 120, 6)], notes: ['Openings are not in the data']}), {model: {}, layers: ALL}).more, 0, 'a short note costs the drawing no room');
});

// ---------------------------------------------------------------- numbers
test('a name stays in the piece of the room it was put in, when a cut crosses the room twice', () => {
  const box = (a, b) => [[[a, 0], [b, 0], [b, 96], [a, 96]]], room = (a, b) => ({t: 'fill', layer: 'structure', id: 'hall', basis: 'measured', fill: 'room', loops: box(a, b)});
  const d = {view: {kind: 'section'}, bounds: [0, 0, 400, 96], chains: [], levels: [], notes: [], prims: [room(0, 330), room(360, 400), {t: 'text', layer: 'names', id: 'hall', room: 'hall', basis: 'measured', at: [165, 48], text: 'Hall', size: 'name', fit: 330}]};
  const [b] = layoutText(d, {layers: ['structure', 'names'], pxPerIn: 2, dims: []}).blocks; assert.ok(b.at[0] < 330, `at ${b.at}`);
});

test('feet and parseFeet agree on every sixteenth from 0 to 100 feet', () => {
  for (let i = 0; i <= 100 * 12 * 16; i++) assert.equal(parseFeet(feet(i / 16)), i / 16, feet(i / 16));
});
test('feet reads the way a drawing does', () => {
  for (const [v, t] of [[148.5, `12'-4 1/2"`], [9.25, `9 1/4"`], [24, `2'-0"`], [0, `0"`], [0.5, `1/2"`], [11.97, `1'-0"`], [143.99, `12'-0"`], [12.5, `1'-0 1/2"`], [0.03125, `1/16"`], [-6, `-6"`], [1e-9, `0"`]]) assert.equal(feet(v), t);
  assert.equal(feet(148, {sign: '\u00b1'}), `\u00b112'-4"`);
  assert.equal(feet(120, {sign: '+'}), `+10'-0"`);
  assert.equal(feet(9.3, {den: 8}), `9 1/4"`);
  assert.equal(areaText(141.6), '142 sq ft');
});
test('parseFeet takes what people type, and nothing else', () => {
  for (const [t, v] of [[`12' 4.5"`, 148.5], ['148.5', 148.5], ['12ft 4in', 148], ['12 feet', 144], ['9 1/4', 9.25], ['12\u2032-4\u2033', 148], ['3/4"', 0.75], ['\u00b13\u2019 6\u00bd\u201d', 42.5], ['-6"', -6], [`5'6`, 66]]) assert.equal(parseFeet(t), v, t);
  for (const t of ['', 'kitchen', '1/0', `4''5'`, '1 2 3', null, "'", '-']) assert.equal(parseFeet(t), null, String(t));
});

// ---------------------------------------------------------------- chains
const texts = r => r.dims.map(d => d.text);
test("a chain's printed parts add up to the printed whole, ends on odd fractions included", () => {
  const at = [0, 7.03, 31.41, 55.555, 80.02, 119.97];
  const d = drawing({chains: [{layer: 'dims-openings', dir: [1, 0], out: [0, -1], tier: 0, stops: stops(...at.map(u => [u, 0]))}, {layer: 'dims-overall', dir: [1, 0], out: [0, -1], tier: 1, stops: stops([0, 0], [119.97, 0])}]});
  const r = layoutDims(d, {layers: ALL, pxPerIn: 6}), part = r.dims.filter(x => x.layer === 'dims-openings'), whole = r.dims.find(x => x.layer === 'dims-overall');
  assert.equal(part.length, 5);
  near(part.reduce((s, p) => s + parseFeet(p.text), 0), parseFeet(whole.text));
  part.forEach((p, i) => near(p.value, at[i + 1] - at[i]));
  for (const [name, f] of Object.entries(FIX)) for (const c of f.chains) {
    const one = layoutDims({...f, chains: [c]}, {layers: ALL, pxPerIn: 12}).dims, on = c.stops.filter(s => s.p[0] >= f.bounds[0] - 2 && s.p[0] <= f.bounds[2] + 2 && s.p[1] >= f.bounds[1] - 2 && s.p[1] <= f.bounds[3] + 2);
    if (!one.length || on.length < 2) continue;
    const [a, b] = [on[0].p, on[on.length - 1].p];
    near(one.reduce((s, p) => s + parseFeet(p.text), 0), Math.round(Math.abs((b[0] - a[0]) * c.dir[0] + (b[1] - a[1]) * c.dir[1]) * 16) / 16, 1e-6, name);
  }
});
test('an estimated end makes a dimension \u00b1; so does an end nobody vouched for', () => {
  const r = layoutDims(drawing({chains: [{layer: 'dims-openings', dir: [1, 0], out: [0, -1], tier: 0, stops: stops([0, 0], [40, 0, 'stated'], [80, 0, 'estimated'], [120, 0, undefined])}]}), {layers: ALL, pxPerIn: 6});
  assert.deepEqual(texts(r), [`3'-4"`, `\u00b13'-4"`, `\u00b13'-4"`]);
  const off = new Set(ALL); off.delete('estimated');
  assert.deepEqual(texts(layoutDims(drawing({chains: [{layer: 'dims-openings', dir: [1, 0], out: [0, -1], tier: 0, stops: stops([0, 0], [40, 0], [120, 0, 'estimated'])}]}), {layers: off, pxPerIn: 6})), [`3'-4"`]);
});
test('equal stops are one stop, the same row is drawn once, tiers stack outward', () => {
  const c = (tier, layer, ...u) => ({layer, dir: [1, 0], out: [0, -1], tier, stops: stops(...u.map(x => [x, 0]))});
  const r = layoutDims(drawing({chains: [c(0, 'dims-openings', 0, 40, 40.001, 120), c(0, 'dims-openings', 0, 40, 120), c(1, 'dims-rooms', 0, 120), c(2, 'dims-overall', 0, 120)]}), {layers: ALL, pxPerIn: 4});
  assert.deepEqual(r.dims.map(d => d.layer), ['dims-openings', 'dims-openings', 'dims-overall']);
  assert.ok(r.dims[2].la[1] < r.dims[0].la[1]);
  assert.ok(r.bounds[1] < r.dims[2].la[1]);
});

// ---------------------------------------------------------------- nothing on top of anything
function clash(d, layers, k, mine) {
  const {dims} = layoutDims(d, {layers, pxPerIn: k, mine}), boxes = dims.map(x => ({what: x.text, box: dimBox(x, k), dim: x})), out = [];
  for (const b of layoutText(d, {layers, pxPerIn: k, dims}).blocks) boxes.push({what: b.lines.map(l => l.text).join(' '), box: b.box, tag: b.tag});
  for (const m of levelMarks(d, layers, k, dims)) boxes.push({what: m.text, box: m.box});
  for (let i = 0; i < boxes.length; i++) for (let j = 0; j < i; j++) if (boxesTouch(boxes[i].box, boxes[j].box)) out.push(`"${boxes[i].what}" on "${boxes[j].what}"`);
  const walls = visible(d, layers).filter(p => p.t === 'fill' && p.fill === 'poche');
  for (const b of boxes) if (!b.tag && !b.dim?.mine) for (const p of walls) for (const l of p.loops) l.forEach((a, i) => { if (segHitsBox(a, l[(i + 1) % l.length], b.box)) out.push(`"${b.what}" on wall ${p.id}`); });
  return [...new Set(out)];
}
for (const [name, d] of Object.entries(FIX)) test(`${name}: no text on another or on a wall, on a phone, a desktop and paper`, () => {
  for (const layers of [START(d), ALL]) {
    for (const [width, height] of [[390, 560], [740, 700], [390, 210], [320, 180]]) {     // the last two: a phone with the sheet open
      const f = fitDims(d, {layers, width, height});
      assert.ok(f.bounds[2] - f.bounds[0] <= width / f.pxPerIn + 0.01 && f.bounds[3] - f.bounds[1] <= height / f.pxPerIn + 0.01, 'it all fits the window');
      assert.deepEqual(clash(d, layers, f.pxPerIn), []);
    }
    assert.deepEqual(clash(d, layers, pagePlan(d, {layers}).pxPerIn), []);
  }
});
test('two hundred made-up walls full of openings: still nothing touches', () => {
  let drawn = 0, left = 0, seed = 7; const rnd = () => (seed = seed * 16807 % 2147483647) / 2147483647;
  for (let n = 0; n < 200; n++) {
    const W = 80 + rnd() * 500, H = 80 + rnd() * 400, prims = [poche(0, 0, W, 9), poche(0, H - 9, W, H), poche(0, 0, 9, H), poche(W - 9, 0, W, H), {t: 'fill', layer: 'structure', id: 'r', basis: 'measured', fill: 'room', loops: [[[9, 9], [W - 9, 9], [W - 9, H - 9], [9, H - 9]]]}], chains = [];
    for (let i = 0; i < 6; i++) { const x = 9 + rnd() * (W - 40), y = 9 + rnd() * (H - 40); prims.push({t: 'line', layer: 'furniture', id: `f${i}`, basis: 'estimated', w: 'object', close: true, pts: [[x, y], [x + 30, y], [x + 30, y + 20], [x, y + 20]]}); }
    prims.push({t: 'text', layer: 'names', id: 'r', basis: 'measured', at: [W / 2, H / 2], text: 'Somebody\u2019s room', size: 'name', room: 'r', fit: W}, {t: 'text', layer: 'areas', id: 'r', basis: 'measured', at: [W / 2, H / 2], text: '99 sq ft', size: 'area', room: 'r', fit: W});
    for (const [dir, out, len, p] of [[[1, 0], [0, -1], W, t => [t, 0]], [[1, 0], [0, 1], W, t => [t, H]], [[0, 1], [-1, 0], H, t => [0, t]], [[0, 1], [1, 0], H, t => [W, t]]]) for (let tier = 0; tier < 3; tier++) {
      const mid = tier === 2 ? [] : Array.from({length: Math.floor(rnd() * 9)}, () => rnd() * len).sort((a, b) => a - b);
      chains.push({layer: tier === 2 ? 'dims-overall' : 'dims-openings', dir, out, tier, stops: stops(p(0), ...mid.map(p), p(len))});
    }
    for (const [dir, a, b] of [[[1, 0], [9, H * 0.3], [W - 9, H * 0.3]], [[0, 1], [W * 0.2, 9], [W * 0.2, H - 9]]]) chains.push({layer: 'dims-rooms', dir, out: null, tier: 0, stops: stops(a, b).map(s => ({...s, id: 'r'}))});
    const d = drawing({bounds: [0, 0, W, H], prims, chains}), k = 0.4 + rnd() * 3, mine = n % 3 ? [] : [{a: [0, 0], b: [W, 0], off: -30 / k, axis: 'h'}], got = layoutDims(d, {layers: ALL, pxPerIn: k, mine});
    drawn += got.dims.length; left += got.dropped;
    assert.deepEqual(clash(d, ALL, k, mine), [], `round ${n}`);
  }
  assert.ok(drawn > 3 * left && drawn > 3000, `${drawn} drawn, ${left} left out`);
});
test('a room\u2019s own wall: measured from its inside face, the row still clears the wall', () => {
  const r = layoutDims(drawing({bounds: [0, 0, 132, 120], prims: [poche(120, -20, 132, 140)], chains: [{layer: 'dims-rooms', dir: [0, 1], out: [1, 0], tier: 0, stops: stops([120, 0], [120, 120])}]}), {layers: ALL, pxPerIn: 6});
  assert.ok(r.dims[0].la[0] > 132, `${r.dims[0].la[0]}`);
});
test('what does not fit is counted, never squeezed in', () => {
  const d = drawing({chains: [{layer: 'dims-openings', dir: [1, 0], out: [0, -1], tier: 0, stops: stops(...Array.from({length: 41}, (_, i) => [i * 3, 0]))}]});
  assert.deepEqual([layoutDims(d, {layers: ALL, pxPerIn: 1}).dims.length, layoutDims(d, {layers: ALL, pxPerIn: 1}).dropped], [0, 40]);
  assert.equal(layoutDims(d, {layers: ALL, pxPerIn: 12}).dims.length, 40);
});
test('a row stands clear of the porch in front of the wall it measures', () => {
  const porch = {t: 'fill', layer: 'exterior', id: 'p', basis: 'measured', fill: 'thing', loops: [[[20, -60], [100, -60], [100, 0], [20, 0]]]};
  const r = layoutDims(drawing({prims: [porch], chains: [{layer: 'dims-overall', dir: [1, 0], out: [0, -1], tier: 0, stops: stops([0, 0], [120, 0])}]}), {layers: ALL, pxPerIn: 3});
  assert.ok(r.dims[0].la[1] < -60);
  assert.equal(r.dims[0].text, `10'-0"`);
});

// ---------------------------------------------------------------- snapping and a person's own dimensions
test('snapping: corner before middle before edge, the surer thing first, open space is a guess', () => {
  const box = [ln([0, 0], [100, 0]), ln([100, 0], [100, 50]), ln([0, 0], [0, 50], {basis: 'estimated', id: 'e'}), ln([-20, 20], [40, 20], {id: 'x'})], d = drawing({prims: box}), s = snapPoints(d);
  const at = (p, r = 6) => { const q = snapTo(s, d, p, r); return [q.kind, q.basis, q.p.map(v => Math.round(v * 100) / 100)]; };
  assert.deepEqual(at([3, 2]), ['corner', 'measured', [0, 0]]);
  assert.deepEqual(at([52, 1]), ['mid', 'measured', [50, 0]]);
  assert.deepEqual(at([30, 2]), ['edge', 'measured', [30, 0]]);
  assert.deepEqual(at([1, 19]), ['cross', 'estimated', [0, 20]]);
  assert.deepEqual(at([70, 30]), ['free', 'estimated', [70, 30]]);
  assert.equal(snapPoints(d), s, 'worked out once');
});
test('a new dimension squares itself up; dragging moves it; past its ends it turns', () => {
  assert.equal(makeDim([0, 0], [100, 2]).axis, 'h');
  assert.equal(makeDim([0, 0], [2, 100]).axis, 'v');
  assert.equal(makeDim([0, 0], [100, 60]).axis, 'free');
  assert.equal(makeDim({p: [0, 10], dir: [0, 1]}, {p: [100, 60], dir: [0, -1]}).axis, 'h', 'between two upright faces: straight across');
  near(moveDim(makeDim([0, 0], [100, 0]), [40, 25]).off, 25);
  assert.equal(moveDim(makeDim([0, 0], [100, 60]), [50, 200]).axis, 'h');
  assert.equal(moveDim(makeDim([0, 0], [100, 60]), [200, 40]).axis, 'v');
  const d = drawing({prims: [ln([0, 0], [100, 0]), ln([100, 0], [100, 60])]}), own = m => layoutDims(d, {layers: ALL, pxPerIn: 4, mine: [m]}).dims[0];
  const h = own({a: [0, 0], b: [100, 60], off: 80, axis: 'h'}), f = own({a: [0, 0], b: [100, 60], off: 5, axis: 'free'});
  near(h.value, 100); near(h.la[1], 80); near(f.value, Math.hypot(100, 60)); assert.equal(h.mine, 0);
  assert.equal(own({a: [0, 0], b: [55, 33], off: 5, axis: 'h'}).text, `\u00b14'-7"`, 'an end on nothing is a guess');
  assert.ok(!own({a: [0, 0], b: [55, 0], off: 5, axis: 'h'}).text.startsWith('\u00b1'), 'an end on a measured edge is not');
});
test('after the cut moves, ends follow what they were on and the rest say so', () => {
  const m = [{a: [0, 0], b: [100, 0], off: 10, axis: 'h'}, {a: [0, 0], b: [60, 30], off: 0, axis: 'free'}];
  const r = resnap(m, drawing({prims: [ln([0.25, 0.25], [100.25, 0.25]), ln([0.25, 0.25], [0.25, 60]), ln([100.25, 0.25], [100.25, 60])]}));
  assert.deepEqual([r.dims[0].a, r.dims[0].b, r.loose], [[0.25, 0.25], [100.25, 0.25], 1]);
  near(r.dims[0].a[1] + r.dims[0].off, 10);
});
const HOUSE = loadModel(JSON.parse(readFileSync(new URL('../site/data/diagram.json', import.meta.url))));
test('your own dimension says \u00b1 wherever the automatic one does', () => {
  const own = (d, a, b, axis) => layoutDims(d, {layers: ALL, pxPerIn: 4, mine: [{a, b, off: 0, ...(axis ? {axis} : {})}]}).dims.find(x => x.mine === 0);
  const kitchen = drawView(HOUSE, {kind: 'plan', storey: 'first'}), along = own(kitchen, [180, 372], [180, 540], 'v'), across = own(kitchen, [72, 540], [180, 540], 'h');
  assert.deepEqual([along.text, along.basis, across.text, across.basis], [`\u00b114'-0"`, 'estimated', `9'-0"`, 'measured'], 'it just stops at one end; its side walls were measured');
  assert.equal(own(kitchen, [72, 372], [180, 540], 'free').text, `\u00b116'-7 3/4"`, 'nor any surer slantwise, though a measured pier ends there too');
  assert.equal(own(kitchen, [0, 0], [192, 0], 'h').text, `16'-0"`, 'the house is measured there, though a guessed porch is as wide');
  // every automatic dimension in every view, laid again by hand from the same point to the same point
  const views = [{kind: 'plan', storey: 'first'}, {kind: 'plan', storey: 'second'}, {kind: 'section'}, ...HOUSE.sides.map(s => ({kind: 'side', side: s.id})), ...HOUSE.rooms.flatMap(r => [{kind: 'plan', rooms: [r.id]}, {kind: 'section', rooms: [r.id]}, ...r.poly.map((_, wall) => ({kind: 'wall', rooms: [r.id], wall}))])];
  let n = 0, plain = 0;
  for (const v of views) {
    let d; try { d = drawView(HOUSE, v); } catch { continue; }      // an open edge has no wall to look at
    for (const c of d.chains) for (let i = 1; i < c.stops.length; i++) {
      const [a, b] = [c.stops[i - 1], c.stops[i]], got = own(d, a.p, b.p, Math.abs(c.dir[0]) > 0.999 ? 'h' : Math.abs(c.dir[1]) > 0.999 ? 'v' : 'free'); if (!got) continue;
      n++; if (isEstimate(a.basis) || isEstimate(b.basis)) assert.ok(isEstimate(got.basis) && got.text.startsWith('\u00b1'), `${JSON.stringify(v)} ${c.layer} ${a.id} to ${b.id}: ${got.text}`); else if (!isEstimate(got.basis)) plain++;
    }
  }
  assert.ok(n > 300 && plain > 100, `${n} compared, ${plain} plain`);
});
test('on a phone a section keeps its numbers off the windows and says how many it left out', () => {
  const d = drawView(HOUSE, {kind: 'section'}), layers = START(d), small = fitDims(d, {layers, width: 390, height: 300}), big = fitDims(d, {layers, width: 1000, height: 800});
  assert.deepEqual(levelMarks(d, layers, small.pxPerIn, small.dims).map(m => m.text), ['Ground', '1st', 'Ceiling', '2nd', 'Ceiling', 'Top']);
  assert.ok(levelMarks(d, layers, big.pxPerIn, big.dims).some(m => m.text.startsWith('2nd ceiling  \u00b1')));
  assert.ok(small.dropped > big.dropped && small.dims.length < big.dims.length);
  const glass = d.prims.filter(p => p.layer === 'openings' && p.t === 'line').flatMap(p => p.pts.map((a, i) => [a, p.pts[(i + 1) % p.pts.length]]));
  for (const x of small.dims.filter(x => x.layer === 'dims-rooms')) for (const [a, b] of glass) assert.ok(!segHitsBox(a, b, dimBox(x, small.pxPerIn)), x.text);
});
test('two numbers on one line keep a digit\u2019s width apart', () => {
  for (const [name, d] of [...Object.entries(FIX), ['rear', drawView(HOUSE, {kind: 'side', side: 'rear'})]]) for (const [width, height] of [[390, 400], [740, 700]]) {
    const {dims, pxPerIn: k} = fitDims(d, {layers: ALL, width, height}), box = dims.map(x => ({x, b: dimBox(x, k)}));
    for (const p of box) for (const q of box) if (p !== q && p.x.layer === q.x.layer && !p.x.short && p.b.a === q.b.a && p.x.la && Math.abs((p.b.c[0] - q.b.c[0]) * Math.sin(p.b.a * Math.PI / 180) - (p.b.c[1] - q.b.c[1]) * Math.cos(p.b.a * Math.PI / 180)) * k < 1) {
      const gap = Math.hypot(p.b.c[0] - q.b.c[0], p.b.c[1] - q.b.c[1]) * k - (p.b.w + q.b.w) / 2 * k; assert.ok(gap > 3, `${name} ${width}: "${p.x.text}" and "${q.x.text}" are ${gap.toFixed(1)} px apart`);
    }
  }
});
test('one way to draw a dimension', () => {
  const {lines, ticks, text} = dimLines({a: [0, 0], b: [0, 50], la: [-20, 0], lb: [-20, 50], text: `4'-2"`}, 2);
  assert.equal(lines.length, 3); assert.equal(ticks.length, 2);
  assert.equal(text.angle, 90, 'reads from the right'); assert.ok(text.at[0] < -20);
});

// ---------------------------------------------------------------- screen
test('the svg: balanced, a group a layer, ids to tap, nothing from a layer that is off', () => {
  for (const d of Object.values(FIX)) {
    const layers = START(d), f = fitDims(d, {layers, width: 800, height: 600}), s = toSVG(d, {layers, ...f});
    for (const t of ['g', 'text', 'svg']) assert.equal((s.match(new RegExp(`<${t}[ >]`, 'g')) || []).length, (s.match(new RegExp(`</${t}>`, 'g')) || []).length, t);
    assert.ok(!/NaN|undefined|Infinity/.test(s));
    const on = new Set([...s.matchAll(/data-layer="([^"]+)"/g)].map(m => m[1]));
    for (const l of on) assert.ok(layers.has(l), l);
    assert.ok(s.length < 60000, `${s.length} bytes`);
  }
  const s = toSVG(FIX['room-kitchen'], {layers: START(FIX['room-kitchen']), pxPerIn: 3, selected: ['kitchen']});
  assert.ok(s.includes('data-id="kitchen"') && s.includes('--dg-pick'));
});
test('a word out of a data file never becomes markup', () => {
  const evil = '"/><image href=x onerror=alert(1)>', d = drawing({title: evil, prims: [{t: 'fill', layer: 'walls', id: evil, basis: 'measured', fill: evil, loops: [[[0, 0], [9, 0], [9, 9]]]}, ln([0, 0], [50, 0], {id: evil, w: evil})]});
  const s = toSVG(d, {layers: ALL, pxPerIn: 4}); assert.ok(!/<image/.test(s), 'escaped or left out'); assert.ok(!s.includes('fill=""'));
});
test('the legend lists only what is on the page', () => {
  const kinds = (d, layers) => legend(d, {layers}).map(l => l.swatch);
  assert.deepEqual(kinds(drawing({prims: [ln([0, 0], [1, 1])]}), ALL), ['measured']);
  assert.deepEqual(kinds(FIX['room-kitchen'], START(FIX['room-kitchen'])), ['poche', 'measured', 'estimated', 'overhead']);
  assert.deepEqual(kinds(drawing({prims: [poche(0, 0, 9, 9, {change: 'new'}), ln([0, 0], [1, 1], {change: 'gone', id: 'g'})]}), ALL), ['measured', 'new', 'gone']);
});
test('the scale is the biggest that fits', () => {
  const {scale, fits} = pickScale([0, 0, 360, 240], PAPERS.letter, {}), [x0, y0, x1, y1] = sheetSize(PAPERS.letter, false).area, k = pxPerInAt(scale), up = SCALES[SCALES.indexOf(scale) + 1];
  assert.ok(fits && 360 * k <= x1 - x0 && 240 * k <= y1 - y0 && (360 * pxPerInAt(up) > x1 - x0 || 240 * pxPerInAt(up) > y1 - y0));
  assert.equal(pickScale([0, 0, 1e6, 10], PAPERS.letter, {}).fits, false);
});

// ---------------------------------------------------------------- files, opened by someone else
const NAME = 'Caf\u00e9 <A&B> "back" \\ (rear)';
const wall = drawing({title: NAME, prims: [ln([0, 0], [120, 0], {w: 'cut'}), ln([0, 0], [0, 60], {basis: 'estimated', id: 'e', layer: 'furniture'}), {t: 'arc', layer: 'swings', id: 'a', basis: 'measured', c: [60, 60], r: 30, a0: 0, a1: 90, w: 'symbol'}, {t: 'text', layer: 'labels', id: 'n', basis: 'measured', at: [60, 30], text: 'Caf\u00e9 <&> "x"', size: 'note'}],
  chains: [{layer: 'dims-overall', dir: [1, 0], out: [0, -1], tier: 0, stops: stops([0, 0], [120, 0])}, {layer: 'dims-items', dir: [0, 1], out: [-1, 0], tier: 0, stops: stops([0, 0], [0, 60, 'estimated'])}]});
const O = {layers: ALL, model: {id: 'example-house', title: 'Example house', up_bearing: 300}, date: '2026-01-02', url: 'https://example.com/d/#v=plan&s=first', by: 'A. Person'};

const PY = `
import json, sys, ezdxf, pypdfium2 as P
from ezdxf.lldxf.encoding import decode_dxf_unicode as U   # \\U+00E9, how a plain-text DXF writes an accent
out = {}
for f in sys.argv[1:]:
    if f.endswith('.pdf'):
        d = P.PdfDocument(f)
        out[f] = {'pages': len(d), 'size': [list(p.get_size()) for p in d], 'text': [p.get_textpage().get_text_range() for p in d], 'title': d.get_metadata_dict()['Title'],
                  'ink': [sum(1 for v in p.render(scale=0.5, grayscale=True).to_numpy().ravel() if v < 128) for p in d]}
    else:
        d = ezdxf.readfile(f); a = d.audit(); m = d.modelspace(); T = lambda e: U(ezdxf.tools.text.plain_text(e.dxf.text))
        out[f] = {'bad': [e.message for e in a.errors + a.fixes], 'units': d.header['$INSUNITS'], 'layers': {l.dxf.name: l.dxf.linetype for l in d.layers},
                  'lines': [[e.dxf.layer, list(e.dxf.start)[:2], list(e.dxf.end)[:2]] for e in m.query('LINE')], 'arcs': [[e.dxf.radius, e.dxf.start_angle, e.dxf.end_angle] for e in m.query('ARC')],
                  'text': [[e.dxf.layer, T(e)] for e in m.query('TEXT')]}
print(json.dumps(out))
`;
const tmp = mkdtempSync(join(tmpdir(), 'diagrams-'));
test.after(() => rmSync(tmp, {recursive: true, force: true}));
const files = {};
const save = (name, data) => { files[name] = join(tmp, name); writeFileSync(files[name], data); };
let read;
const opened = name => {
  if (!read) {
    save('wall.pdf', exportPDF(wall, {...O, scale: '1-4'})); save('wall.dxf', exportDXF(wall, {...O, scale: '1-4'}));
    save('tiled.pdf', exportPDF(FIX['plan-first'], {...O, layers: null, scale: '1-2'}));
    save('set.pdf', exportPDF(Object.values(FIX), {...O, layers: null}));
    for (const [n, d] of Object.entries(FIX)) { save(`${n}.pdf`, exportPDF(d, {...O, layers: START(d)})); save(`${n}.dxf`, exportDXF(d, {...O, layers: START(d)})); }
    const r = spawnSync('uv', ['run', '--no-project', '--with', 'ezdxf==1.4.2', '--with', 'pypdfium2==5.0.0', '--with', 'numpy', 'python', '-c', PY, ...Object.values(files)], {encoding: 'utf8', maxBuffer: 1e8});
    assert.equal(r.status, 0, r.stderr || String(r.error));
    read = JSON.parse(r.stdout);
  }
  return read[files[name]];
};
const bytes = u => Buffer.from(u).toString('latin1');

test('PDF: opens, one page each, and ten feet at 1/4" is 180 points', () => {
  const d = opened('wall.pdf');
  assert.equal(d.pages, 1);
  assert.deepEqual(d.size[0], [792, 612]);
  assert.ok(d.title.includes(NAME));
  const s = bytes(exportPDF(wall, {...O, scale: '1-4', portrait: false})), runs = [...s.matchAll(/([\d.]+) ([\d.]+) m\n([\d.]+) ([\d.]+) l\nS/g)].map(m => Math.hypot(m[3] - m[1], m[4] - m[2]));
  assert.ok(runs.filter(l => Math.abs(l - 180) < 0.002).length >= 2, 'the wall and its dimension line');
  assert.ok(s.includes('/PrintScaling /None'));
  assert.equal(opened('set.pdf').pages, Object.keys(FIX).length);
  for (const n of Object.keys(FIX)) { const p = opened(`${n}.pdf`); assert.equal(p.pages, 1); assert.ok(p.ink[0] > 300, `${n} has something on it`); }
});
test('PDF: a scale too big for the paper runs to several sheets that lap', () => {
  const d = opened('tiled.pdf'), p = pagePlan(FIX['plan-first'], {...O, layers: null, scale: '1-2'});
  assert.ok(p.cols * p.rows > 1 && d.pages === p.cols * p.rows && !p.fits);
  d.text.forEach((t, i) => assert.ok(t.includes(`Sheet ${i + 1} of ${d.pages}`)));
  const [x0, y0, x1, y1] = sheetSize(PAPERS.letter, p.portrait).area, k = p.pxPerIn;
  assert.ok(p.cols * (x1 - x0) - (p.cols - 1) * 48 >= (p.bounds[2] - p.bounds[0]) * k && p.rows * (y1 - y0) - (p.rows - 1) * 48 >= (p.bounds[3] - p.bounds[1]) * k, 'and between them hold all of it');
});
test('PDF: a mistake that would take thousands of sheets is refused, in words', async () => {
  const d = drawView(HOUSE, {kind: 'plan'}), far = [{a: [0, 0], b: [9999, 9999], off: 0, axis: 'free'}];
  await assert.rejects(async () => exportPDF(d, {mine: far, scale: '1', layers: ALL}), /sheets and 40 is the most\. Pick a smaller scale/);
});
test('DXF: audits clean, true inches, estimates on their own dashed layer', () => {
  for (const f of ['wall', ...Object.keys(FIX)]) assert.deepEqual([opened(`${f}.dxf`).bad, opened(`${f}.dxf`).units], [[], 1], f);
  const d = opened('wall.dxf');
  assert.ok(d.lines.some(([l, a, b]) => l === 'WALLS' && Math.abs(Math.hypot(b[0] - a[0], b[1] - a[1]) - 120) < 1e-9));
  assert.ok(d.lines.some(([l]) => l === 'FURNITURE-EST') && d.layers['FURNITURE-EST'] === 'DASHED' && d.layers.WALLS === 'CONTINUOUS');
  assert.deepEqual(d.arcs, [[30, 0, 90]]);
});
test('the same dimensions on screen paper, in the PDF and in the DXF; an estimate is never plain', () => {
  for (const [n, d] of [['wall', wall], ...Object.entries(FIX)]) {
    const o = n === 'wall' ? {...O, scale: '1-4'} : {...O, layers: START(d)}, want = pagePlan(d, o).dims.map(x => x.text).sort();
    const svg = [...exportSVG(d, o).matchAll(/<text data-dim="\d+"[^>]*>([^<]*)</g)].map(m => m[1].replace(/&quot;/g, '"')).sort();
    assert.deepEqual(svg, want, n);
    const dxf = opened(`${n}.dxf`).text.filter(([l]) => l.startsWith('DIMS-')).map(([, t]) => t), pdf = opened(`${n}.pdf`).text[0];
    for (const t of new Set(want)) { assert.ok(dxf.filter(x => x === t).length >= want.filter(x => x === t).length, `${n} dxf ${t}`); assert.ok(pdf.split(t).length > want.filter(x => x === t).length, `${n} pdf ${t}`); }
  }
  assert.ok(opened('wall.dxf').text.some(([l, t]) => l === 'DIMS-ITEMS-EST' && t === `\u00b15'-0"`));
});
test('a name with <, &, quotes, brackets and an accent comes out right', () => {
  assert.ok(exportSVG(wall, O).includes('Caf\u00e9 &lt;A&amp;B&gt; &quot;back&quot; \\ (rear)'));
  assert.ok(opened('wall.pdf').text[0].includes(NAME) && opened('wall.pdf').text[0].includes('Caf\u00e9 <&> "x"'));
  assert.ok(opened('wall.dxf').text.some(([, t]) => t.includes(NAME)) && opened('wall.dxf').text.some(([, t]) => t === 'Caf\u00e9 <&> "x"'));
  assert.equal(String.fromCharCode(...winAnsi('\u0141\u00f3d\u017a \u6f22')), 'L\u00f3dz ?');
  assert.equal(fileName(FIX['room-kitchen'], O.model, 'pdf'), 'example-house-kitchen-plan.pdf');
  assert.equal(fileName(wall, O.model, '.dxf'), 'example-house-cafe-a-b-back-rear-plan.dxf');
});
test('every file says what it is, and only a web address becomes a link', () => {
  const s = exportSVG(wall, O), bad = exportSVG(wall, {...O, url: 'javascript:alert(1)'});
  for (const t of ['Not a survey', 'Scale ', 'Example house', '2026-01-02', 'Estimated']) assert.ok(s.includes(t), t);
  assert.ok(s.includes('href="https://example.com') && !bad.includes('javascript'));
  assert.ok(opened('wall.pdf').text[0].includes('Not a survey') && opened('wall.dxf').text.some(([, t]) => t.includes('Not a survey')));
});
test('a picture says how big it prints', () => {
  const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==', 'base64'), out = Buffer.from(pngWithDpi(new Uint8Array(png), 200));
  assert.equal(out.toString('latin1', 37, 41), 'pHYs');
  assert.equal(out.readUInt32BE(41), 7874);
  assert.equal(out.length, png.length + 21);
});
test('a very big drawing still becomes files', () => {
  const d = drawing({bounds: [0, 0, 1200, 1200], prims: Array.from({length: 40000}, (_, i) => ln([i % 200 * 6, Math.floor(i / 200) * 6], [i % 200 * 6 + 3, Math.floor(i / 200) * 6 + 2], {id: `l${i}`}))});
  assert.ok(exportPDF(d, O).length > 1e6 && exportDXF(d, O).length > 1e6 && exportSVG(d, O).length > 1e6);
});
test('fast enough to follow a finger', () => {
  const d = FIX['section-A'], quick = {...d, prims: d.prims.filter(p => p.t === 'fill')}, layers = START(d), t = performance.now();
  for (let i = 0; i < 30; i++) { const q = {...quick, prims: [...quick.prims]}; toSVG(q, {layers, pxPerIn: 1, dims: layoutDims(q, {layers, pxPerIn: 1}).dims}); }
  assert.ok((performance.now() - t) / 30 < 10, `${((performance.now() - t) / 30).toFixed(1)} ms a frame`);
});
