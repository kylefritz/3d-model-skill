// node --test tools/check_diagram_object.mjs       diagrams of a thing, "subject": "object" (site/diagrams/model.js, project.js, state.js)
//
// Against an invented cart, tools/fixtures/tea-cart.json: 18" x 30" and 30" to its tray by tape, a push handle that is a
// guess, and an umbrella in a second version.
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {defaultLayers} from '../site/diagrams/contract.js';
import {fitDims} from '../site/diagrams/dims.js';
import {exportDXF, exportPDF, exportSVG} from '../site/diagrams/export.js';
import {capabilities, checkModel, layersPresent, loadModel, pick} from '../site/diagrams/model.js';
import {completeView, drawView} from '../site/diagrams/project.js';
import {decodeState, encodeState, freshState, layersOn} from '../site/diagrams/state.js';

const json = JSON.parse(readFileSync(new URL('./fixtures/tea-cart.json', import.meta.url))), M = loadModel(json), copy = () => structuredClone(json);
const near = (a, b, why = '') => assert.ok(Math.abs(a - b) < 0.01, `${why} ${a} is not ${b}`);
const size = (d, dir) => { const c = d.chains.find(c => c.layer === 'dims-overall' && Math.abs(c.dir[dir]) > 0.9), p = c.stops.map(s => s.p[dir]); return {value: Math.max(...p) - Math.min(...p), stops: c.stops}; };
const words = d => JSON.stringify([d.title, d.subtitle, d.notes, d.levels.map(l => l.name)]);
const VIEWS = [{kind: 'plan'}, {kind: 'plan', at: 20}, {kind: 'section'}, {kind: 'section', look: 'right'}, {kind: 'side', side: 'right'}, {kind: 'side', side: 'front'}];

test('the file is right, and rooms or walls in it are refused', () => {
  assert.deepEqual(checkModel(json), []);
  assert.ok(checkModel({...copy(), subject: 'boat'}).some(p => p.level === 'error' && p.at === 'subject'));
  assert.ok(checkModel({...copy(), walls: [{id: 'w', line: [[0, 0], [9, 0]], t: 4, z: [0, 9], basis: 'measured'}]}).some(p => p.level === 'error' && /not rooms or walls/.test(p.text)));
  for (const l of [{id: 'x', name: 'Seat', z: '3'}, {id: 'x', name: '', z: 3}]) assert.ok(checkModel({...copy(), levels: [l]}).some(p => p.level === 'error' && p.at === 'levels/x'), JSON.stringify(l));
});
test('it is offered from above, from the side and cut, and nothing that needs a building', () => {
  const c = capabilities(M); for (const k of ['plan', 'section', 'side']) assert.ok(c[k].ok, k);
  for (const k of ['ceiling', 'wall', 'above']) assert.match(c[k].why, /not a building/);
  assert.ok(!capabilities(loadModel({...copy(), items: []})).side.ok);
  const have = layersPresent(M); for (const l of ['fixtures', 'structure', 'dims-items', 'dims-heights', 'labels', 'site', 'estimated']) assert.ok(have.has(l), l);
  assert.deepEqual(pick(M, 'floor', [0, 0]), {outside: true});
});
test('overall sizes are the thing itself, each end as sure as what reaches it', () => {
  for (const [v, w, d] of [[{kind: 'plan'}, 18, 33], [{kind: 'plan', at: 20}, 18, 33], [{kind: 'side', side: 'front'}, 18], [{kind: 'side', side: 'right'}, 33], [{kind: 'section'}, 33]]) {
    const x = drawView(M, v); near(size(x, 0).value, w, x.title); if (d) near(size(x, 1).value, d, x.title);
  }
  const ends = size(drawView(M, {kind: 'side', side: 'right'}), 0).stops.map(s => s.id);
  assert.ok(ends.includes('handle')); assert.equal(size(drawView(M, {kind: 'side', side: 'right'}), 0).stops.find(s => s.id === 'handle').basis, 'estimated');
  assert.deepEqual(size(drawView(M, {kind: 'plan'}), 0).stops.map(s => s.basis), ['measured', 'measured'], 'the tray and a wheel end together: the surer one speaks');
});
test('heights: the floor, the levels the data names, the top', () => {
  for (const v of [{kind: 'side', side: 'front'}, {kind: 'section'}]) {
    const d = drawView(M, v); assert.deepEqual(d.levels.map(l => [l.name, l.z, l.basis]), [['Floor', 0, 'measured'], ['Shelf', 10, 'measured'], ['Tray', 30, 'measured'], ['Top', 32, 'estimated']]);
    assert.deepEqual(d.chains.filter(c => c.layer === 'dims-heights')[0].stops.map(s => s.p[1]), [0, 10, 30, 32]); near(size(d, 1).value, 32);
  }
});
test('from above nothing is cut until someone lowers the cut', () => {
  const d = drawView(M, {kind: 'plan'}); assert.equal(d.title, 'From above'); assert.match(d.subtitle, /nothing cut/); assert.ok(!d.prims.some(p => p.w === 'cut'));
  const low = drawView(M, {kind: 'plan', at: 20}); assert.match(low.subtitle, /Cut 1'-8"/); assert.equal(low.prims.filter(p => p.t === 'fill' && p.id === 'legs').flatMap(p => p.loops).length, 4);
  assert.ok(low.prims.some(p => p.layer === 'overhead' && p.id === 'tray'));
});
test('every part is named and sized, the frame too', () => {
  const d = drawView(M, {kind: 'side', side: 'front'}), on = id => d.chains.filter(c => c.layer === 'dims-items' && c.stops[0].id === id).map(c => c.stops.map(s => s.p[c.dir[0] ? 0 : 1]));
  assert.deepEqual(on('tray'), [[-9, 9], [28, 30]]); assert.deepEqual(on('legs'), [[-8, 8], [4, 28]]); assert.ok(d.prims.some(p => p.layer === 'labels' && p.text === 'Tray'));
});
test('no words that belong to a building, in any view', () => {
  for (const v of VIEWS) assert.doesNotMatch(words(drawView(M, v)), /building|house|room|wall|outside|roof|ceiling|storey/i);
});
test('a second version is only there when it is asked for', () => {
  near(size(drawView(M, {kind: 'side', side: 'front'}), 1).value, 32); near(size(drawView(M, {kind: 'side', side: 'front', era: 'umbrella'}), 1).value, 74);
  assert.deepEqual(drawView(M, {kind: 'section'}).bounds, [-15, 0, 18, 32], 'and it takes no room on the page');
  const both = drawView(M, {kind: 'side', side: 'front', era: 'both'}); assert.ok(both.prims.filter(p => p.id === 'umbrella' && p.t !== 'text').every(p => p.change === 'new'));
});
test('parts and their names are on at first; the link comes back the same', () => {
  for (const v of VIEWS) { const full = completeView(M, v); assert.equal(full.detail, 'object'); const on = defaultLayers(full.kind, full.detail); for (const l of ['fixtures', 'structure', 'labels', 'site', 'dims-overall', 'dims-heights']) assert.ok(on.has(l), l); }
  for (const v of VIEWS) { const s = freshState(M, completeView(M, v)), back = decodeState(encodeState(s, M), M); assert.deepEqual(back.view, s.view); assert.deepEqual([...layersOn(back)], [...layersOn(s)]); assert.deepEqual(back.lost, []); }
  assert.equal(encodeState(freshState(M), M), '');
});
test('SVG, PDF and DXF come out of each view, sizes on them', () => {
  for (const v of VIEWS) {
    const d = drawView(M, v), o = {model: M, layers: defaultLayers(d.view.kind, d.view.detail), date: '2026-01-01'};
    assert.match(exportSVG(d, o), /1'-6&quot;|2'-9&quot;/); assert.ok(exportPDF(d, o)); assert.match(String(exportDXF(d, o)), /SECTION/);
    assert.equal(fitDims(d, {width: 900, height: 700}).dropped, 0, d.title);
  }
});
test('a cut the data asks for is where it starts, not as high as it goes', () => {
  const j = copy(); j.storeys[0].cut = 20; const m = loadModel(j), st = m.storeys[0]; assert.equal(completeView(m, {kind: 'plan'}).at, 20);
  assert.ok(st.clear > m.z[1] - st.z); assert.match(drawView(m, {kind: 'plan', at: st.clear}).subtitle, /nothing cut/);
});
test('what a lower cut leaves overhead can be turned off, posts and guards too', () => {
  assert.ok(layersPresent(M).has('overhead'), 'the cut starts above everything and can come down');
  const j = copy(); j.items = [{...j.items.find(i => i.id === 'tray'), type: 'guard'}]; delete j.levels; const m = loadModel(j);
  assert.ok(drawView(m, {kind: 'plan', at: 20}).prims.some(p => p.layer === 'overhead' && p.id === 'tray'));
});
test('a part of any type is drawn from the start', () => {
  for (const type of ['post', 'guard', 'step', 'deck', 'column', 'light', 'other', 'table']) {
    const j = copy(); j.items = [{...j.items.find(i => i.id === 'tray'), type}]; const m = loadModel(j);
    for (const v of [{kind: 'plan'}, {kind: 'side', side: 'front'}, {kind: 'section'}]) {
      const d = drawView(m, v), on = defaultLayers(d.view.kind, d.view.detail); assert.ok(d.prims.some(p => p.id === 'tray' && p.t !== 'text' && on.has(p.layer)), `${type}, ${v.kind}`);
    }
  }
});
test('a building is as it was: a level is one more height, and the default sides keep their names', () => {
  const b = copy(); delete b.subject; delete b.sides; const m = loadModel(b); assert.equal(m.object, false); assert.match(m.sides[0].name, /of the plan$/); assert.equal(m.storeys[0].cut, 48);
  const o = copy(); delete o.sides; assert.deepEqual(loadModel(o).sides.map(s => s.name), ['Front', 'Right side', 'Back', 'Left side']);
});
