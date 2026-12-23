// diagrams.js: pick a room, a floor or the outside; bird's eye or profile; layers; dimensions; share
// and download. Plain JS, no libraries, no build step. The data is one diagram.json (docs/diagrams.md).
//
//   import {mountDiagrams} from './diagrams.js';
//   const dg = mountDiagrams({
//     parent: document.body,          // fills it. Under 860 px wide it is the phone layout, whatever the screen
//     url: 'data/diagram.json',       // or data: the object itself
//     state: 'r=kitchen',             // what to open on, a string from encodeState; the address bar wins when hash is true
//     hash: true,                     // keep the state in location.hash. false in a panel; then onState(string) tells you
//     at: [x, y, z],                  // open on the room this point is in (model inches), e.g. where the viewer's camera stands
//     era: 'existing',                // which version to open on, when neither the link nor state says
//     title: 'Example house', home: '../',   // the name at the top, and where "back" goes
//     page: 'https://…/diagrams/',    // the full page a shared link opens, for a panel; default: index.html here with ?data=
//     onClose() {},                   // shows a Close button (a panel in a viewer); Escape with nothing open calls it too
//     say(text) {}, storageKey: 'diagrams',
//   });
//   await dg.ready;                   // -> true, or false when the data could not be read (the page says why)
//   dg.set({view: {rooms: ['kitchen']}}); dg.openAt([x, y, z]); dg.get(); dg.view(); dg.drawing(); dg.link(); dg.destroy();
//
// Keys work only while something in here has the focus, and are not passed on, so a viewer's own keys
// are never touched and never fight these. Styles: diagrams.css, themed with --dg-* custom properties.

import {FLAT, LAYERS, OBJECT_NAMES, PAPERS, SCALES, DISCLAIMER, viewKey, defaultLayers, isEstimate} from './contract.js';
import {capabilities, isPart, layersPresent, pick, roomWalls, roomSize, roomsIn, floorArea} from './model.js';
import {completeView, moveCut, shadow, turnCut} from './project.js';
import {createDrawer} from './worker.js';
import {feet, areaText, layoutDims, fitDims, snapPoints, snapTo, makeDim, moveDim, resnap, dimLines} from './dims.js';
import {toSVG, legend} from './svg.js';
import {SHEETS, exportSVG, exportPNG, exportPDF, exportDXF, fileName, pagePlan} from './export.js';
import {encodeState, decodeState, freshState, tidyView, layersOn, homeStorey, isOutside} from './state.js';

const NS = 'http://www.w3.org/2000/svg';
const WIDE = 860;            // px: three columns from here up
const OVER = 0.25;           // how far past the stage the drawing is rendered, so a pan has something to show
const LIFT = 60;             // px the crosshair floats above a thumb
const GROUPS = [...new Set(LAYERS.map(l => l.group))];
const SHORT = {poche: 'Cut', measured: 'Measured', estimated: 'Estimated ±'};   // the legend on a phone, in one row
const KEYS = [['1 – 9', 'Floors'], ['P', 'Floor plan'], ['C', 'Ceiling plan'], ['X', 'Section'], ['L', 'Next wall of the room'], ['O', 'Outside, next side'],
  ['F', 'Flip the section'], ['Arrows', 'Move the cut 1" (Shift: 12"), or move the drawing'], ['D', 'Add a dimension: arrows go from corner to corner, Enter sets'],
  ['Delete', 'Remove the chosen dimension'], ['Z', 'Undo (Shift: redo)'], ['+  −  0', 'Zoom in, out, fit'], ['Esc', 'Let go'], ['?', 'This list']];
// The same two lists for a thing: no floors, rooms or walls.
const THING = {'1 – 9': null, C: null, L: null, P: 'From above', O: 'From the side, next side', 'Tap a room': null, Profile: 'A side or a section. Drag the orange handle to move the cut, or press \u22121" and +1"', 'Rooms, layers, save': null};
const listFor = (m, l) => m?.object ? l.map(([k, t]) => [k, k in THING ? THING[k] : t]).filter(([, t]) => t) : l;

const TOUCH = [['Tap a room', 'Draw it on its own'], ['Drag, pinch', 'Move the drawing, zoom it. Fit brings it back'], ['+ Dimension', 'Tap two corners, then drag the line where you want it. Hold and slide for a magnifier'],
  ['Tap a dimension', 'Move or remove one of yours'], ['Profile', 'A section, a wall or a side. Drag the orange handle to move the cut, or press \u22121" and +1"'], ['Rooms, layers, save', 'Add rooms, turn things on and off, paper and scale'], ['Share', 'A link, or a PDF, PNG, SVG or DXF']];
const FILES = ['pdf', 'png', 'svg', 'dxf'];

// ---------------------------------------------------------------- small DOM helpers
function h(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) e.addEventListener(k.slice(2), v); else if (k === 'class') e.className = v; else e.setAttribute(k, v === true ? '' : v);
  }
  e.append(...kids.flat().filter(x => x != null && x !== false));
  return e;
}
function s(tag, attrs, text) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) if (v != null) e.setAttribute(k, v);
  if (text != null) e.textContent = text;
  return e;
}
const btn = (label, onclick, attrs) => h('button', {type: 'button', onclick, ...attrs}, label);
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const plural = (n, one, many = one + 's') => `${n} ${n === 1 ? one : many}`;
const rot = ([x, y], deg) => { const a = deg * Math.PI / 180, c = Math.cos(a), q = Math.sin(a); return [x * c - y * q, x * q + y * c]; };
const segDist = (p, a, b) => { const d = [b[0] - a[0], b[1] - a[1]], t = clamp(((p[0] - a[0]) * d[0] + (p[1] - a[1]) * d[1]) / (d[0] * d[0] + d[1] * d[1] || 1), 0, 1); return Math.hypot(p[0] - a[0] - d[0] * t, p[1] - a[1] - d[1] * t); };
const boxOf = pts => pts.reduce((b, [x, y]) => [Math.min(b[0], x), Math.min(b[1], y), Math.max(b[2], x), Math.max(b[3], y)], [Infinity, Infinity, -Infinity, -Infinity]);
const centre = pts => { const b = boxOf(pts); return [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]; };

export function mountDiagrams(o) {
  const {parent, hash = true, home, say, storageKey = 'diagrams', onClose, onState} = o;
  const off = [];             // undo for every listener that is not on our own elements
  const listen = (t, type, fn, opt) => { t.addEventListener(type, fn, opt); off.push(() => t.removeEventListener(type, fn, opt)); };
  const kept = (() => { try { return JSON.parse(localStorage.getItem(storageKey)) || {}; } catch { return {}; } })();
  const keep = more => { Object.assign(kept, more); try { localStorage.setItem(storageKey, JSON.stringify(kept)); } catch { /* private window */ } };

  let model = null, drawer = null, S = null, gone = false;
  let drawing = null, drawnFor = '', shown = null, laid = null;   // shown: the drawing with only the layers that are on; laid: its dimensions
  let cam = null, rendered = null;                                // {px, cu, cv}: pixels per inch and the page point in the middle
  let tool = null, chosen = null, tab = null, wide = true;
  const past = [], future = [], recall = {};                       // recall: the last storey, rooms, cut, wall and side, so switching back returns to them

  // ---------------------------------------------------------------- the skeleton
  const live = h('div', {class: 'dg-live', 'aria-live': 'polite'});
  const toast = h('div', {class: 'dg-toast', hidden: true});
  const titleEl = h('h2', {class: 'dg-title'}), subEl = h('p', {class: 'dg-sub'});
  const north = h('span', {class: 'dg-north', role: 'img', hidden: true}, h('i', {}), h('b', {}, 'N'));
  const wholeBtn = btn('Whole floor', () => setRooms([]), {class: 'dg-whole', hidden: true});
  const undoBtn = btn('Undo', () => undo(), {class: 'dg-quiet', disabled: true}), redoBtn = btn('Redo', () => redo(), {class: 'dg-quiet dg-redo', disabled: true});
  const top = h('div', {class: 'dg-top'},                                // not a <header>: over a viewer, the site's own header style would move it
    home ? h('a', {class: 'dg-home', href: home, 'aria-label': `Back to ${o.title || 'the model'}`}, '‹') : null,
    h('b', {class: 'dg-name'}, o.title || 'Diagrams'), undoBtn, redoBtn,
    btn('?', () => help(true), {class: 'dg-quiet dg-help-btn', 'aria-label': 'Keys and help'}),
    btn('Share', () => share(), {class: 'dg-primary dg-share'}),
    onClose ? btn('Close', () => onClose(), {class: 'dg-quiet dg-close'}) : null);
  const host = h('div', {class: 'dg-host', role: 'img', 'aria-label': 'Loading'});
  const ov = s('svg', {class: 'dg-ov', 'aria-hidden': 'true'});
  const loupe = h('div', {class: 'dg-loupe', hidden: true, 'aria-hidden': 'true'}, h('div', {}), h('i', {}));
  const note = h('div', {class: 'dg-empty'}, 'Loading the drawing…');
  const zooms = h('div', {class: 'dg-zoom', role: 'group', 'aria-label': 'Zoom'}, btn('+', () => zoomBy(1.5), {'aria-label': 'Zoom in'}), btn('−', () => zoomBy(1 / 1.5), {'aria-label': 'Zoom out'}), btn('Fit', () => fitAll(), {'aria-label': 'Fit the whole drawing'}));
  const stage = h('div', {class: 'dg-stage', tabindex: '0', role: 'application', 'aria-label': 'Drawing. Press ? for keys'}, host, ov, note, loupe, zooms);
  const legendEl = h('div', {class: 'dg-legend'});
  const toolbar = h('div', {class: 'dg-tool', role: 'group', 'aria-label': 'Dimension', hidden: true});
  const mid = h('div', {class: 'dg-mid'}, h('div', {class: 'dg-head'}, h('div', {class: 'dg-titles'}, titleEl, subEl), wholeBtn, north), stage, legendEl, toolbar);

  const seg1 = h('div', {class: 'dg-seg dg-seg-big', role: 'group', 'aria-label': 'Which way to look'}), seg2 = h('div', {class: 'dg-seg', role: 'group', 'aria-label': 'Kind of drawing'});
  const why = h('p', {class: 'dg-why'}), sub = h('div', {class: 'dg-sub2'}), readout = h('span', {class: 'dg-read'}), stripMid = h('div', {class: 'dg-stripmid'}, readout);
  const strip = h('div', {class: 'dg-strip', role: 'group', 'aria-label': 'Where the cut is'}, btn('\u22121"', () => step(-1), {'aria-label': 'Move the cut back 1 inch'}), stripMid, btn('+1"', () => step(1), {'aria-label': 'Move the cut on 1 inch'}));
  const views = h('div', {class: 'dg-views'}, seg1, seg2, why, strip, sub);
  const addBtn = btn('+ Dimension', () => startTool(), {class: 'dg-warm dg-add'});
  const openBtn = btn('Rooms, layers, save', () => openSheet(tab ? null : 'pick'), {class: 'dg-open', 'aria-expanded': 'false'});
  const bar = h('div', {class: 'dg-bar'});

  const floors = h('div', {class: 'dg-seg dg-floors', role: 'group', 'aria-label': 'Floor'});
  const pmap = s('svg', {class: 'dg-pick', 'aria-hidden': 'true'});
  const rooms = h('div', {class: 'dg-chips', role: 'group', 'aria-label': 'Rooms'});
  const pickHint = h('p', {class: 'dg-hint'});
  const eraSeg = h('div', {class: 'dg-seg', role: 'group', 'aria-label': 'Version'});
  const atIn = h('input', {type: 'range', min: 6, max: 120, step: 1, 'aria-label': 'Height of the cut above the floor'}), atOut = h('output', {});
  const atRow = h('label', {class: 'dg-at'}, h('span', {}, 'Cut at '), atOut, atIn);
  const mapBox = h('div', {class: 'dg-mapbox'}, pmap);
  const pickPane = h('section', {class: 'dg-pane dg-pane-pick', 'aria-label': 'Pick'}, floors, h('div', {class: 'dg-pickrow'}, mapBox, rooms), pickHint, eraSeg, atRow);
  const layerList = h('div', {}), layerPane = h('section', {class: 'dg-pane dg-pane-layers', 'aria-label': 'Layers'}, layerList);
  const savePane = h('section', {class: 'dg-pane dg-pane-save', 'aria-label': 'Save'});
  const PANES = {pick: pickPane, layers: layerPane, save: savePane};
  const tabs = h('div', {class: 'dg-tabs', role: 'tablist'}, ...[['pick', 'Pick'], ['layers', 'Layers'], ['save', 'Save']].map(([id, t]) => btn(t, () => openSheet(id), {role: 'tab', 'data-tab': id})), btn('Done', () => openSheet(null), {class: 'dg-done'}));
  const sheetBody = h('div', {class: 'dg-sheet-body'}), sheet = h('div', {class: 'dg-sheet', hidden: true}, tabs, sheetBody);
  const left = h('div', {class: 'dg-left'}), right = h('div', {class: 'dg-right'});
  const pop = h('div', {class: 'dg-pop', role: 'dialog', hidden: true});
  const root = h('div', {class: 'dg', 'data-size': 'wide'}, top, h('div', {class: 'dg-main'}, left, mid, right, bar, sheet), pop, toast, live);
  parent.append(root);

  // ---------------------------------------------------------------- telling people things
  let toastT = 0;
  function tell(text, {quiet = false} = {}) {
    live.textContent = ''; live.textContent = text;
    if (quiet) return;
    if (say) return say(text);
    const a = root.getBoundingClientRect(), b = stage.getBoundingClientRect(); toast.style.left = `${b.left - a.left + b.width / 2}px`; toast.style.bottom = `${Math.max(8, a.bottom - b.bottom + (wide && !toolbar.hidden ? 64 : 10))}px`;   // the foot of the drawing: clear of its title and of the buttons
    toast.textContent = text; toast.hidden = false; clearTimeout(toastT); toastT = setTimeout(() => { toast.hidden = true; }, 3200);
  }
  function blank(text, ...actions) { note.replaceChildren(h('p', {}, text), ...actions); note.hidden = false; }

  // ---------------------------------------------------------------- state: S is never changed in place
  function commit(patch, {undoable = true} = {}) {
    rest(); if (undoable) { past.push(S); if (past.length > 100) past.shift(); future.length = 0; }
    settle({...S, ...patch});
  }
  function settle(next) {
    clearTimeout(restT); restT = 0;
    const before = S; S = next;
    if (before && (viewKey(before.view) !== viewKey(S.view) || !same(before.view.rooms, S.view.rooms)) && before.zoom === S.zoom) S = {...S, zoom: null};
    const v = S.view;
    if (!isOutside(v)) { if (v.storey) recall.storey = v.storey; recall.rooms = v.rooms; }
    if (v.cut) { recall.cut = v.cut; recall.look = v.look; }
    if (v.kind === 'wall') recall.wall = [v.rooms[0], v.wall];
    if (v.kind === 'side') recall.side = v.side;
    if (chosen != null && chosen >= mine().length) chosen = null;
    panels(); write();
    if (wanted() !== drawnFor) draw(); else render();
  }
  const swap = (from, to, word) => { if (!from.length) return tell(`Nothing to ${word}`); endTool(); to.push(S); settle(from.pop()); tell(word === 'undo' ? 'Undone' : 'Done again', {quiet: true}); };
  const undo = () => swap(past, future, 'undo'), redo = () => swap(future, past, 'redo');
  const mine = () => S.mine[viewKey(S.view)] || [];
  const setMine = (list, opt) => { const m = {...S.mine}, k = viewKey(S.view); if (list.length) m[k] = list; else delete m[k]; commit({mine: m}, opt); };
  const go = (view, opt) => { endTool(); chosen = null; commit({view: completeView(model, tidyView(view, model))}, opt); };

  let writeT = 0;
  function write() {
    clearTimeout(writeT);
    writeT = setTimeout(() => {
      if (gone) return;
      const text = encodeState(S, model);
      if (hash) history.replaceState(history.state, '', text ? '#' + text : location.pathname + location.search);
      onState?.(text);
    }, 200);
  }
  function link() {
    const text = encodeState(S, model), tail = text ? '#' + text : '';
    if (o.page) return new URL(o.page, location.href).href.split('#')[0] + tail;
    if (hash) return location.href.split('#')[0] + tail;
    if (!o.url) return '';
    const u = new URL('index.html', import.meta.url); u.searchParams.set('data', new URL(o.url, location.href).pathname);
    return u.href + tail;
  }

  // ---------------------------------------------------------------- choosing what to draw
  const curStorey = () => S.view.storey || recall.storey || homeStorey(model);
  const curRooms = () => isOutside(S.view) ? [] : S.view.rooms;
  const base = () => ({storey: curStorey(), rooms: curRooms(), era: S.view.era});
  const setEra = era => { const was = S.view.rooms, rooms = roomsIn(model, was, era); go({...S.view, era, rooms, ...(rooms[0] === was[0] ? {} : {wall: undefined, ...(S.view.kind === 'wall' && !rooms.length ? {kind: 'plan'} : {})})}); };
  const caps = () => capabilities(model, base());
  const room = id => model.rooms.find(r => r.id === id);
  const walls = id => roomWalls(model, id).filter(w => !w.open);

  function setKind(kind) {
    const can = caps()[kind];
    if (can && !can.ok) return tell(can.why || 'The data has nothing for that view');
    const v = {...base(), kind};
    if (isOutside(S.view) && !isOutside(v)) v.rooms = recall.rooms || [];
    if (kind === 'plan') v.at = recall.at;
    if (kind === 'side') v.side = recall.side;
    if (kind === 'wall') {
      const w = walls(v.rooms[0]);
      v.rooms = v.rooms.slice(0, 1);
      v.wall = recall.wall?.[0] === v.rooms[0] ? recall.wall[1] : (w[0]?.i ?? 0);
    }
    if (kind === 'section') Object.assign(v, sectionFor(v));
    go(v);
  }
  // A section that goes through what was picked: the last cut if it does, else the same direction through the middle.
  function sectionFor(v) {
    let c = completeView(model, tidyView({...v, kind: 'section', cut: recall.cut, look: recall.look || (recall.cut ? undefined : model.cuts?.[0]?.look)}, model));
    if (v.rooms.length && c.cut) {
      const pts = v.rooms.flatMap(id => room(id).poly), [a, b] = c.cut, side = pts.map(p => (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]));
      if (Math.min(...side) >= 0 || Math.max(...side) <= 0) c = moveCut(model, c, centre(pts));
    }
    return {cut: v.rooms.length ? c.cut : across(c.cut), look: c.look};
  }
  // A cut made for one room is short: with no room picked it runs the whole way through the house.
  function across(cut) {
    if (!cut) return cut;
    const [a, b] = cut, L = Math.hypot(b[0] - a[0], b[1] - a[1]), e = [(b[0] - a[0]) / L, (b[1] - a[1]) / L], [x0, y0, x1, y1] = model.bounds;
    const t = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]].map(p => (p[0] - a[0]) * e[0] + (p[1] - a[1]) * e[1]), lo = Math.min(...t), hi = Math.max(...t);
    if (lo > -1 && hi < L + 1) return cut;
    const at = q => [n4(a[0] + e[0] * q), n4(a[1] + e[1] * q)]; return [at(Math.min(0, lo - 12)), at(Math.max(L, hi + 12))];
  }
  function setRooms(ids) {
    const v = S.view, one = ids.length === 1;
    if (isOutside(v) || (v.kind === 'wall' && ids.length > 1)) return go({...base(), rooms: ids, storey: ids.length ? room(ids[0]).storey : curStorey(), kind: 'plan', at: recall.at});
    if (v.kind === 'wall') return one ? go({...v, rooms: ids, wall: walls(ids[0])[0]?.i ?? 0}) : go({...base(), rooms: [], kind: 'section', ...sectionFor({...base(), rooms: []})});
    if (v.kind === 'section') return go({...v, rooms: ids, storey: ids.length ? room(ids[0]).storey : curStorey(), ...sectionFor({...v, rooms: ids})});
    go({...v, rooms: ids, storey: ids.length ? room(ids[0]).storey : curStorey()});
  }
  function toggleRoom(id) {
    const now = curRooms(), sameFloor = now.length && room(now[0]).storey === room(id).storey;
    setRooms(now.includes(id) ? now.filter(x => x !== id) : sameFloor ? [...now, id] : [id]);
    tell(curRooms().map(x => room(x).name).join(', ') || 'Whole floor', {quiet: true});
  }
  function setStorey(id) {
    const v = S.view;
    go({...base(), storey: id, rooms: [], kind: v.kind === 'ceiling' && capabilities(model, {storey: id, rooms: [], era: v.era}).ceiling.ok ? 'ceiling' : 'plan', at: undefined});
    tell(model.storeys.find(x => x.id === id).name, {quiet: true});
  }
  const outside = () => { const c = caps(); if (!isOutside(S.view)) setKind(c.side.ok || !c.above.ok ? 'side' : 'above'); };
  function nextSide() {   // every side in turn, then from overhead
    if (!isOutside(S.view)) return outside();
    const l = caps().side.ok ? model.sides : [], i = l.findIndex(x => x.id === S.view.side), n = S.view.kind === 'above' ? l[0] : l[i + 1];
    if (n) go({...S.view, kind: 'side', side: n.id}); else if (caps().above.ok) setKind('above'); else if (l.length) go({...S.view, side: l[0].id});
    tell(n?.name || drawing.title, {quiet: true});
  }
  function flip() { if (S.view.kind === 'section') { go({...S.view, look: S.view.look === 'left' ? 'right' : 'left'}); tell('Looking the other way', {quiet: true}); } }
  function nextWall(step = 1) {
    if (S.view.kind !== 'wall') return setKind('wall');
    const w = walls(S.view.rooms[0]), i = w.findIndex(x => x.i === S.view.wall), n = w[(i + step + w.length) % w.length];
    if (n) { go({...S.view, wall: n.i}); tell(n.name, {quiet: true}); }
  }
  function nudge(du, dv, big) {
    if (S.view.kind !== 'section') { cam = {...cam, cu: cam.cu + du * 60 / cam.px, cv: cam.cv + dv * 60 / cam.px}; return moved(); }
    const [[x0, y0], [x1, y1]] = S.view.cut, L = Math.hypot(x1 - x0, y1 - y0), n = [-(y1 - y0) / L, (x1 - x0) / L], m = [(x0 + x1) / 2, (y0 + y1) / 2];
    // right or up on the little plan, whichever way the line runs
    const k = (du * n[0] + dv * n[1] || (du + dv) * Math.sign(n[0] + n[1] || 1)) > 0 ? 1 : -1, d = k * (big ? 12 : 1);
    go(moveCut(model, S.view, [m[0] + n[0] * d, m[1] + n[1] * d]));
    tell(`Cut moved ${big ? '12"' : '1"'}: ${whereCut()?.text || ''}`, {quiet: true});
  }

  // The same inch by button: + goes further from the side the readout names.
  function step(k) {
    const w = whereCut(); if (!w) return;
    const [a, b] = S.view.cut, m = [(a[0] + b[0]) / 2 + w.n[0] * k, (a[1] + b[1]) / 2 + w.n[1] * k];
    go(moveCut(model, S.view, m)); tell(whereCut()?.text || '', {quiet: true});
  }
  // How far the cut is from the outside of the house, and from which side: {n: the way it is counted, text}
  function whereCut() {
    if (S.view.kind !== 'section' || !S.view.cut) return null;
    const [a, b] = S.view.cut, L = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1; let n = [-(b[1] - a[1]) / L, (b[0] - a[0]) / L];
    const to = d => model.sides.find(x => x.look[0] * d[0] + x.look[1] * d[1] > 0.9), flat = Math.abs(n[0]) > Math.abs(n[1]) ? 0 : 1; if (n[flat] < 0) n = n.map(v => -v);
    const near = {v: Infinity, basis: 'estimated'}, side = to(n), put = (p, basis) => { const v = p[0] * n[0] + p[1] * n[1]; if (v < near.v - 0.01) Object.assign(near, {v, basis}); };
    for (const w of model.walls) if (alive(w)) for (const p of w.poly || wallQuad(w)) put(p, w.face || w.basis);
    if (model.object) for (const i of model.items) if (alive(i) && isPart(model, i)) for (const [j, k] of [[0, 1], [3, 1], [3, 4], [0, 4]]) put([i.box[j], i.box[k]], i.basis);
    if (near.v === Infinity) for (const [i, j] of [[0, 1], [2, 1], [2, 3], [0, 3]]) put([model.bounds[i], model.bounds[j]], 'estimated');
    const d = a[0] * n[0] + a[1] * n[1] - near.v, called = side && (/[A-Z].*[A-Z]/.test(side.name) ? side.name : side.name.toLowerCase()), name = side ? /side$/i.test(called) ? called : `${called} side` : 'near side';
    return {n, text: `${feet(Math.abs(d), {sign: isEstimate(near.basis) ? '\u00b1' : ''})} ${d < 0 ? 'outside' : 'from'} the ${name}`};
  }

  // ---------------------------------------------------------------- drawing
  let busyT = 0;
  // A drawing depends on the view, and on which solid layers are on: what is off hides nothing.
  const wanted = () => JSON.stringify([S.view, solidOn()]);
  const solidOn = () => { const on = layersOn(S); return LAYERS.filter(l => on.has(l.id) && (l.id === 'estimated' || !['Dimensions', 'Labels'].includes(l.group))).map(l => l.id); };
  function draw() {
    const want = wanted();
    clearTimeout(busyT); busyT = setTimeout(() => root.classList.add('dg-busy'), 250);
    drawer.draw(S.view, {layers: layersOn(S)}).then(d => { if (!d || gone || want !== wanted()) return; got(d, want); }, fail);
  }
  function got(d, want) { clearTimeout(busyT); root.classList.remove('dg-busy'); drawing = d; drawnFor = want; look = null; render(); }
  function fail(e) {
    clearTimeout(busyT); root.classList.remove('dg-busy'); drawing = null; drawnFor = ''; host.replaceChildren(); ov.replaceChildren(); legendEl.replaceChildren();
    console.error(e);
    blank('This view could not be drawn. The others still work.', btn('First plan', () => settle(freshState(model)), {class: 'dg-primary'}));
  }
  // While a line is being dragged only the cut is redrawn, one at a time and always the newest.
  let quickBusy = false, quickAgain = false, stillT = 0;
  function quick() {
    if (quickBusy) { quickAgain = true; return; }
    quickBusy = true;
    drawer.draw(S.view, {quick: true, layers: layersOn(S)}).then(d => { if (d && !gone) { drawing = d; drawnFor = ''; look = null; render(true); } }, fail).finally(() => { quickBusy = false; if (quickAgain) { quickAgain = false; quick(); } });
    clearTimeout(stillT); stillT = setTimeout(draw, 220);
  }

  const size = () => [Math.max(1, stage.clientWidth), Math.max(1, stage.clientHeight)];
  const toPx = ([u, v], c = cam) => { const [W, H] = size(); return [W / 2 + (u - c.cu) * c.px, H / 2 - (v - c.cv) * c.px]; };
  const toPage = ([x, y]) => { const [W, H] = size(); return [cam.cu + (x - W / 2) / cam.px, cam.cv - (y - H / 2) / cam.px]; };
  const toModel = ([u, v]) => { const {origin: g, right: r, up: q} = drawing.page; return [0, 1, 2].map(i => g[i] + r[i] * u + q[i] * v); };
  const lay = (px, list) => layoutDims(drawing, {layers: layersOn(S), pxPerIn: px, mine: list});

  let look = null;            // the points to snap to: worked out once for each drawing and set of layers
  const seen = () => look ||= snapPoints(drawing, layersOn(S));
  // The person's dimensions as this drawing has them: ends follow the corner they were put on.
  function mineNow() { const l = mine(); if (!l.length || drawing.quick) return {dims: l, loose: 0}; return resnap(l, drawing); }

  function fitCam(list) {
    const [W, H] = size(), f = fitDims(drawing, {layers: layersOn(S), mine: list, width: W, height: H, pad: W < 500 ? 10 : 20}), b = f.bounds;
    return {px: f.pxPerIn, cu: (b[0] + b[2]) / 2, cv: (b[1] + b[3]) / 2};
  }

  let warned = '';
  function render(live2 = false) {
    if (!drawing || gone) return;
    const [W, H] = size(), on = layersOn(S), {dims: list, loose} = mineNow(), hide = tool?.step === 'place' ? tool.index : null;
    if (!live2 || !cam) cam = S.zoom ? {cu: S.zoom[0], cv: S.zoom[1], px: clamp(W / S.zoom[2], 0.02, 60)} : fitCam(list);
    shown = hide == null ? list : list.filter((_, i) => i !== hide);
    laid = lay(cam.px, shown);
    const ow = W * OVER, oh = H * OVER, [u0, v1] = toPage([-ow, -oh]), [u1, v0] = toPage([W + ow, H + oh]);
    host.innerHTML = toSVG(drawing, {layers: on, pxPerIn: cam.px, dims: laid.dims, theme: 'screen', selected: [], view: [u0, v0, u1, v1], ids: true});
    host.style.cssText = `left:${-ow}px;top:${-oh}px;width:${W + 2 * ow}px;height:${H + 2 * oh}px`;
    const svg = host.firstElementChild; if (svg) { svg.setAttribute('width', W + 2 * ow); svg.setAttribute('height', H + 2 * oh); svg.setAttribute('aria-hidden', 'true'); }
    rendered = cam; note.hidden = true;
    if (!live2) {
      if (!drawing.prims.some(p => on.has(p.layer))) blank(drawing.prims.length ? 'Every layer in this view is off.' : 'The data has nothing to draw here.', btn('Reset layers', () => commit({layers: {}}), {class: 'dg-primary'}));
      titleEl.textContent = S.title || drawing.title; subEl.textContent = drawing.subtitle || '';
      if (S.view.rooms.length && !kept.picked) keep({picked: true});
      if (!wide && !kept.picked && S.view.kind === 'plan' && model.rooms.length) subEl.replaceChildren(h('b', {}, 'Tap a room'), ` to draw it on its own. ${drawing.subtitle || ''}`);
      host.setAttribute('aria-label', sentence());
      footer(on); counts(on); scaleNote();
      const key = `${drawing.key} ${loose}`;
      if (loose && warned !== key) tell(`${plural(loose, 'dimension')} of yours ${loose === 1 ? 'is' : 'are'} no longer on a corner here, so ${loose === 1 ? 'it is' : 'they are'} marked ±`);
      warned = key;
    }
    overlay();
  }
  // A pan or a pinch slides the picture that is there; it is drawn again, text back to its size, when the hand rests.
  let restT = 0;
  function moved() {
    const [W, H] = size(), b = drawing.bounds;
    cam.cu = clamp(cam.cu, b[0] - W / cam.px * 0.4, b[2] + W / cam.px * 0.4); cam.cv = clamp(cam.cv, b[1] - H / cam.px * 0.4, b[3] + H / cam.px * 0.4);
    const k = cam.px / rendered.px, [x, y] = toPx([rendered.cu, rendered.cv]);
    host.style.transform = `translate(${x - W / 2}px,${y - H / 2}px) scale(${k})`;
    overlay();
    clearTimeout(restT); restT = setTimeout(() => { rest(); write(); render(); }, 110);
  }
  // Where the hand left the picture. Taken before anything else changes, or a pan would land on the next view.
  function rest() { if (!restT) return; clearTimeout(restT); restT = 0; S = {...S, zoom: [cam.cu, cam.cv, size()[0] / cam.px]}; }
  function zoomBy(k, at) {
    if (!drawing) return;
    const [W, H] = size(), p = at || [W / 2, H / 2], a = toPage(p);
    cam = {...cam, px: clamp(cam.px * k, 0.02, 60)};
    const b = toPage(p); cam.cu += a[0] - b[0]; cam.cv += a[1] - b[1];
    moved();
  }
  function fitAll() { clearTimeout(restT); restT = 0; S = {...S, zoom: null}; write(); render(); }

  function sentence() {
    const v = S.view, n = {}, seenIds = new Set();
    for (const p of drawing.prims) if (p.layer === 'openings' && p.id && !seenIds.has(p.id)) { seenIds.add(p.id); const t = model.openings.find(x => x.id === p.id)?.type || 'opening'; n[t] = (n[t] || 0) + 1; }
    const bits = [];
    const two = laid.dims.filter(d => d.layer === 'dims-rooms');   // what the drawing itself says, so a measured width isn't called an estimate for its depth
    if (v.rooms.length === 1 && v.kind !== 'wall') { const z = roomSize(model, v.rooms[0]), sign = isEstimate(z?.basis) ? '±' : ''; if (two.length === 2) bits.push(two.map(d => d.text).join(' by ')); else if (z) bits.push(`${feet(z.w, {sign})} by ${feet(z.d, {sign})}`); }
    else if (v.kind === 'plan' && !v.rooms.length) { const f = floorArea(model, v.storey, v.era); if (f?.area) bits.push((isEstimate(f.basis) ? '±' : '') + areaText(f.area)); }
    for (const [t, k] of Object.entries(n)) bits.push(plural(k, t));
    return `${drawing.title}. ${bits.join(', ')}`.trim();
  }
  function footer(on) {
    const items = legend(drawing, {layers: on}).map(l => h('span', {class: 'dg-key'}, h('i', {class: `dg-sw dg-sw-${l.swatch}`}), wide ? l.text : SHORT[l.swatch] || l.text));
    const notes = [...(drawing.notes || []), ...(laid.dropped ? [`${plural(laid.dropped, 'dimension')} left out for lack of room: zoom in to see ${laid.dropped === 1 ? 'it' : 'them'}`] : [])];
    const was = legendEl.querySelector('details')?.open;
    legendEl.replaceChildren(h('div', {class: 'dg-keys'}, ...items), h('details', {open: was}, h('summary', {}, notes.length ? `Notes (${notes.length})` : 'Note'), h('ul', {}, ...notes.map(t => h('li', {}, t)), h('li', {}, DISCLAIMER))));
  }

  // ---------------------------------------------------------------- what is drawn over the drawing: crosshair, chosen dimension
  function oneDim(my) { return layoutDims(drawing, {layers: new Set(['dims-mine', 'estimated']), pxPerIn: cam.px, mine: [my]}).dims[0]; }
  function putDim(d, cls) {
    if (!d) return;
    const g = s('g', {class: cls}), {lines, ticks, text} = dimLines(d, cam.px);
    for (const [a, b] of [...lines, ...ticks]) { const p = toPx(a), q = toPx(b); g.append(s('path', {d: `M${p}L${q}`})); }
    const t = toPx(text.at);
    g.append(s('text', {x: t[0], y: t[1], 'text-anchor': text.anchor || 'middle', transform: `rotate(${-(text.angle || 0)} ${t})`}, d.text));
    ov.append(g);
  }
  function overlay() {
    ov.replaceChildren(); loupe.hidden = true; root.toggleAttribute('data-zoomed', !!S.zoom || cam !== rendered);
    if (!drawing || !cam) return;
    if (chosen != null && !tool) { const d = laid.dims.find(x => x.mine === chosen); if (d) { const p = toPx(d.la), q = toPx(d.lb); ov.append(s('path', {class: 'dg-chosen', d: `M${p}L${q}`})); } }
    if (!tool) return;
    if (tool.step === 'place') return putDim(oneDim(tool.my), 'dg-ghost');
    const at = tool.at; if (!at) return;
    if (tool.step === 'b') { const p = toPx(tool.a.p); ov.append(s('circle', {class: 'dg-end', cx: p[0], cy: p[1], r: 5})); if (Math.hypot(at.p[0] - tool.a.p[0], at.p[1] - tool.a.p[1]) > 0.1) putDim(oneDim(makeDim(tool.a, at, {axis: 'auto', off: 0})), 'dg-ghost'); }
    const [x, y] = toPx(at.p), [W, H] = size(), free = at.kind === 'free';
    ov.append(s('path', {class: 'dg-cross', d: `M${x - 16},${y}H${x + 16}M${x},${y - 16}V${y + 16}`}), s('circle', {class: free ? 'dg-ring dg-free' : 'dg-ring', cx: x, cy: y, r: 6}));
    const label = snapName(at), w = Math.min(W - 8, label.length * 6.6 + 16), lx = clamp(x, w / 2 + 4, W - w / 2 - 4), under = tool.lift ? Math.max(50, y) + 64 : y + 30, ly = under > H - 14 ? y - (tool.lift ? 66 : 26) : under;   // clear of the magnifier
    const g = s('g', {class: 'dg-snap'}); g.append(s('rect', {x: lx - w / 2, y: ly - 12, width: w, height: 22, rx: 11}), s('text', {x: lx, y: ly + 3.5, 'text-anchor': 'middle'}, label)); ov.append(g);
    if (tool.lift) {   // the magnifier, right on the crosshair and above the thumb
      const [px, py] = toPx(at.p, rendered), z = 2.4, pic = loupe.firstChild;
      if (pic.dataset.of !== drawnFor + rendered.px + rendered.cu) { pic.innerHTML = host.innerHTML; pic.dataset.of = drawnFor + rendered.px + rendered.cu; }
      pic.style.transform = `translate(${50 - (px + W * OVER) * z}px,${50 - (py + H * OVER) * z}px) scale(${z})`;
      loupe.style.left = `${clamp(x - 50, 0, W - 100)}px`; loupe.style.top = `${Math.max(0, y - 50)}px`; loupe.hidden = false;
    }
  }
  const nameOf = id => ['rooms', 'walls', 'openings', 'items', 'stairs'].map(k => (model[k] || []).find(t => t.id === id)).find(Boolean)?.name || '';
  const WORD = {corner: 'Corner', end: 'End', mid: 'Middle', centre: 'Centre', cross: 'Crossing', edge: 'Edge', free: 'Nothing here: ±'};
  const snapName = at => at.kind === 'free' ? WORD.free : `${WORD[at.kind] || 'Point'}${nameOf(at.id) ? ` of ${nameOf(at.id)}` : ''}`;

  // ---------------------------------------------------------------- the dimension tool: first end, second end, where it sits
  function startTool() {
    if (!drawing) return;
    if (tool) return endTool();
    openSheet(null); chosen = null;
    if (!layersOn(S).has('dims-mine')) S = {...S, layers: {...S.layers, 'dims-mine': true}};
    const [W, H] = size(); tool = {step: 'a', at: near([W / 2, H / 2], 1e9)};
    root.classList.add('dg-measuring'); stage.focus({preventScroll: true}); toolbarNow(); render(true);
    tell('Tap the first end', {quiet: true});
  }
  function near(px, radius) { return snapTo(seen(), drawing, toPage(px), radius / cam.px); }
  function setEnd() {
    if (!tool?.at) return;
    if (tool.step === 'a') { tool = {...tool, step: 'b', a: tool.at, lift: false}; tell(`First end: ${snapName(tool.a)}. Now the second`, {quiet: true}); }
    else if (tool.step === 'b') {
      if (Math.hypot(tool.at.p[0] - tool.a.p[0], tool.at.p[1] - tool.a.p[1]) < 1 / 16) return tell('Pick a different second end');
      const my = plain(makeDim(tool.a, tool.at, {axis: 'auto', off: 26 / cam.px})), at = mine().length;
      setMine([...mine(), my]); tool = {step: 'place', my, index: at, added: true, follow: true};
      render(true); tell(`${oneDim(my)?.text || ''}. Drag it where you want it`, {quiet: true});
    }
    toolbarNow(); overlay();
  }
  // Only what the link can carry, at the link's precision, so a reload draws the same thing.
  const n4 = v => Math.round(v * 1e4) / 1e4 || 0;
  const plain = d => ({a: d.a.map(n4), b: d.b.map(n4), off: n4(d.off), axis: d.axis});
  function placeAt(page) { const d = moveDim(tool.my, page); if (tool.kept && d.axis !== tool.my.axis) return; tool.my = plain(d); overlay(); }
  // Across, up or straight from end to end: said outright, it stays that way wherever the line is dragged.
  function setAxis(axis) {
    const {a, b} = tool.my; tool.my = plain(makeDim(a, b, {axis, off: 26 / cam.px})); tool.kept = true; tool.follow = false; toolbarNow(); overlay(); tell(oneDim(tool.my)?.text || '', {quiet: true});
  }
  const slanted = ({a, b}) => Math.abs(a[0] - b[0]) > 1 / 16 && Math.abs(a[1] - b[1]) > 1 / 16;
  // Write down where the line was put. A new one was already one step in the undo list when its second end was set.
  function keepPlace() {
    if (tool?.step !== 'place') return;
    const {index, my, added} = tool, l = [...mine()]; tool = null;
    if (same(l[index], my)) return;
    l[index] = my; setMine(l, {undoable: !added});
  }
  function donePlacing() { chosen = tool.added ? null : tool.index; endTool(); toolbarNow(); overlay(); tell('Dimension set', {quiet: true}); }
  function endTool() { if (!tool) return; keepPlace(); tool = null; root.classList.remove('dg-measuring'); toolbarNow(); if (drawing && cam) render(true); }
  function cancelTool() {
    const undoIt = tool.step === 'place' && tool.added; tool = null; root.classList.remove('dg-measuring');
    if (undoIt && past.length) settle(past.pop()); else render(true);
    toolbarNow(); tell('Let go', {quiet: true});
  }
  function moveChosen() { const m = mine()[chosen]; if (!m) return; tool = {step: 'place', my: m, index: chosen, added: false}; root.classList.add('dg-measuring'); toolbarNow(); render(true); }
  function removeChosen() { const i = tool?.step === 'place' ? tool.index : chosen; if (i == null) return; tool = null; root.classList.remove('dg-measuring'); chosen = null; setMine(mine().filter((_, k) => k !== i)); toolbarNow(); tell('Dimension removed. Undo brings it back'); }
  function toolbarNow() {
    const items = !tool && chosen != null ? [h('span', {}, laid?.dims.find(d => d.mine === chosen)?.text || 'Dimension'), btn('Move', moveChosen), btn('Remove', removeChosen), btn('Done', () => { chosen = null; toolbarNow(); overlay(); }, {class: 'dg-primary'})]
      : !tool ? [] : tool.step === 'place' ? [h('span', {}, 'Drag it where you want it', wide ? '' : h('small', {}, 'Anywhere on the drawing')),
          slanted(tool.my) ? h('div', {class: 'dg-seg dg-axis', role: 'group', 'aria-label': 'Which way it measures'}, ...[['h', 'Across'], ['v', 'Up'], ['free', 'Straight']].map(([x, t]) => btn(t, () => setAxis(x), {'aria-pressed': String(tool.my.axis === x)}))) : null, btn('Remove', removeChosen), btn('Done', donePlacing, {class: 'dg-primary'})]
      : [h('span', {}, tool.step === 'a' ? 'Tap the first end' : 'Tap the second end', wide ? '' : h('small', {}, 'Or hold and slide for the magnifier, then Set')), btn('Cancel', cancelTool), btn('Set', setEnd, {class: 'dg-primary'})];
    toolbar.replaceChildren(...items.filter(Boolean)); toolbar.hidden = !items.length; toolbar.style.minHeight = wide || !bar.offsetHeight ? '' : `${bar.offsetHeight}px`; root.classList.toggle('dg-tooling', !!items.length); addBtn.setAttribute('aria-pressed', String(!!tool));
  }
  // The next snap point in a direction: near, and not far off to the side.
  function hop(du, dv) {
    const from = tool.at.p; let best = null, score = Infinity;
    for (const q of seen()) { const d = [q.p[0] - from[0], q.p[1] - from[1]], along = d[0] * du + d[1] * dv, across = Math.abs(d[0] * dv - d[1] * du); if (along < 0.05) continue; const c = along + across * 2.5; if (c < score) { score = c; best = q; } }
    if (!best) return tell('Nothing further that way', {quiet: true});
    tool.at = best; tool.lift = false;
    const [x, y] = toPx(best.p), [W, H] = size(); if (x < 10 || y < 10 || x > W - 10 || y > H - 10) { cam = {...cam, cu: best.p[0], cv: best.p[1]}; moved(); }
    overlay(); tell(tool.step === 'b' ? `${snapName(best)}, ${oneDim(makeDim(tool.a, best, {axis: 'auto', off: 0}))?.text || ''}` : snapName(best), {quiet: true});
  }
  function dimAt(p, reach) {
    let best = null, d0 = reach;
    for (const d of laid?.dims || []) { if (d.mine == null) continue; const t = dimLines(d, cam.px).text.at, k = Math.min(segDist(p, toPx(d.la), toPx(d.lb)), Math.hypot(...toPx(t).map((v, i) => v - p[i])) - 14); if (k < d0) { d0 = k; best = d.mine; } }
    return best;
  }

  // ---------------------------------------------------------------- hands on the drawing
  const hands = new Map(); let grab = null;
  // Keep getting a finger's moves when it slides off. A tap so quick that it is over already can't be held; it still counts.
  function hold(el, e) { try { el.setPointerCapture(e.pointerId); } catch { /* gone already */ } }
  const local = (e, el = stage) => { const b = el.getBoundingClientRect(); return [e.clientX - b.left, e.clientY - b.top]; };
  stage.addEventListener('pointerdown', e => {
    if (!drawing || e.target.closest('button') || (e.pointerType === 'mouse' && e.button)) return;
    hold(stage, e); stage.focus({preventScroll: true});
    const p = local(e); hands.set(e.pointerId, p);
    if (hands.size === 2) { const [a, b] = [...hands.values()]; grab = {pinch: Math.hypot(a[0] - b[0], a[1] - b[1]) || 1, mid: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]}; if (tool) { tool.lift = false; overlay(); } return; }
    const touch = e.pointerType !== 'mouse';
    grab = {from: p, last: p, touch, shift: e.shiftKey || e.metaKey || e.ctrlKey, far: false};
    if (tool?.step === 'place') { const d = oneDim(tool.my); grab.line = d ? [(d.la[0] + d.lb[0]) / 2, (d.la[1] + d.lb[1]) / 2] : toPage(p); }
    else if (!tool && chosen != null && dimAt(p, touch ? 24 : 10) === chosen) { moveChosen(); const d = oneDim(tool.my); grab.line = [(d.la[0] + d.lb[0]) / 2, (d.la[1] + d.lb[1]) / 2]; grab.drop = true; }
  });
  stage.addEventListener('pointermove', e => {
    if (!drawing) return;
    const p = local(e);
    if (!hands.has(e.pointerId)) {   // a mouse with no button down
      if (tool && e.pointerType === 'mouse') { if (tool.step === 'place') { if (tool.follow) placeAt(toPage(p)); } else { tool.at = near(p, 12); tool.lift = false; overlay(); } }
      return;
    }
    hands.set(e.pointerId, p);
    if (hands.size === 2 && grab?.pinch) {
      const [a, b] = [...hands.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]) || 1, m = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
      const at = toPage(grab.mid); cam = {...cam, px: clamp(cam.px * d / grab.pinch, 0.02, 60)}; const now = toPage(m); cam.cu += at[0] - now[0]; cam.cv += at[1] - now[1];
      grab.pinch = d; grab.mid = m; return moved();
    }
    if (!grab?.from) return;
    if (!grab.far && Math.hypot(p[0] - grab.from[0], p[1] - grab.from[1]) < (grab.touch ? 8 : 4)) return;
    grab.far = true;
    if (tool?.step === 'place') { const was = tool.my.axis; placeAt([grab.line[0] + (p[0] - grab.from[0]) / cam.px, grab.line[1] - (p[1] - grab.from[1]) / cam.px]); if (tool.my.axis !== was) toolbarNow(); return; }
    if (tool && grab.touch) { tool.at = near([p[0], p[1] - LIFT], 18); tool.lift = true; return overlay(); }
    cam = {...cam, cu: cam.cu - (p[0] - grab.last[0]) / cam.px, cv: cam.cv + (p[1] - grab.last[1]) / cam.px}; grab.last = p; moved();
  });
  function up(e) {
    if (!hands.delete(e.pointerId)) return;
    const g = grab; if (hands.size) { grab = null; return; } grab = null;
    if (e.type === 'pointercancel' || !g?.from) { if (tool) { tool.lift = false; overlay(); } return; }
    if (g.far) { if (tool?.lift) { tool.lift = false; overlay(); tell(snapName(tool.at), {quiet: true}); } else if (g.drop && tool) donePlacing(); else if (tool?.step === 'place') tool.follow = false; return; }
    tap(g.from, g);
  }
  stage.addEventListener('pointerup', up); stage.addEventListener('pointercancel', up);
  function tap(p, {touch, shift, drop}) {
    if (tool) {
      if (drop) { tool = null; root.classList.remove('dg-measuring'); render(true); return toolbarNow(); }
      if (tool.step === 'place') { if (!touch && tool.follow) placeAt(toPage(p)); return donePlacing(); }
      tool.at = near(p, touch ? 26 : 12); return setEnd();
    }
    const d = dimAt(p, touch ? 24 : 10);
    if (d != null) { chosen = d; toolbarNow(); overlay(); return; }
    if (chosen != null) { chosen = null; toolbarNow(); overlay(); return; }
    if (model.object || (S.view.kind !== 'plan' && S.view.kind !== 'ceiling')) return;
    const [x, y] = toModel(toPage(p)), hit = pick(model, S.view.storey, [x, y], S.view.era);
    if (hit?.room) { if (shift) toggleRoom(hit.room); else if (!same(S.view.rooms, [hit.room])) { setRooms([hit.room]); tell(room(hit.room).name, {quiet: true}); } }
  }
  stage.addEventListener('wheel', e => { e.preventDefault(); if (drawing) zoomBy(Math.exp(-clamp(e.deltaY, -120, 120) * (e.ctrlKey ? 0.01 : 0.0022)), local(e)); }, {passive: false});

  // ---------------------------------------------------------------- the little plan: pick on it, drag the cut on it
  let pm = null;              // {k, ox, oy, turn}: model inches -> its pixels
  const toMap = p => { const q = rot(p, pm.turn); return [pm.ox + q[0] * pm.k, pm.oy - q[1] * pm.k]; };
  const fromMap = ([x, y]) => rot([(x - pm.ox) / pm.k, (pm.oy - y) / pm.k], -pm.turn);
  const alive = t => !t.eras || S.view.era === 'both' || S.view.era == null || t.eras.includes(S.view.era);
  const wallQuad = (w, u0 = 0, u1 = null, t = w.t) => { const [[x0, y0], [x1, y1]] = w.line, L = Math.hypot(x1 - x0, y1 - y0) || 1, e = [(x1 - x0) / L, (y1 - y0) / L], n = [-e[1] * (t || 0) / 2, e[0] * (t || 0) / 2]; u1 ??= L; return [[u0, 1], [u1, 1], [u1, -1], [u0, -1]].map(([u, k]) => [x0 + e[0] * u + n[0] * k, y0 + e[1] * u + n[1] * k]); };
  const inStrip = () => !wide && !tab;
  function map() {
    if (!model || !S) return;
    const st = model.storeys.find(x => x.id === curStorey()), cz = st.z + (st.cut ?? 48), W = mapBox.clientWidth, H = mapBox.clientHeight, sec = S.view.kind === 'section' && S.view.cut, isStrip = inStrip();
    if (W < 20 || H < 20) return;
    const rs = model.rooms.filter(r => r.storey === st.id && alive(r) && r.poly), ws = (model.walls || []).filter(w => alive(w) && w.z[0] < cz && w.z[1] > cz);
    const parts = model.object ? model.items.filter(i => alive(i) && isPart(model, i)).sort((a, b) => a.box[5] - b.box[5]).flatMap(i => i.shapes.map(shadow)) : [];   // a thing: its parts from above, highest on top
    const pts = [...rs.flatMap(r => r.poly), ...ws.flatMap(w => w.line), ...parts.flat()]; if (!pts.length) pts.push(model.bounds.slice(0, 2), model.bounds.slice(2));
    const turn0 = model.frame.turn, pad = isStrip ? 11 : 22, R = isStrip ? 9 : 10, room4 = 2 * R + 6;      // room4: the handle sits past the end of the line, off the house and its names
    const fit = turn => {
      const b = boxOf(pts.map(p => rot(p, turn))), q = sec && rot([sec[1][0] - sec[0][0], sec[1][1] - sec[0][1]], turn), lies = q && Math.abs(q[0]) > Math.abs(q[1]), r = pad + (q && lies ? room4 : 0), f = pad + (q && !lies ? room4 : 0);
      const k = Math.min((W - pad - r) / (b[2] - b[0] || 1), (H - pad - f) / (b[3] - b[1] || 1)); return {k, turn, ox: (pad + W - r) / 2 - (b[0] + b[2]) / 2 * k, oy: (pad + H - f) / 2 + (b[1] + b[3]) / 2 * k};
    };
    pm = fit(turn0); if (isStrip) { const q = fit(turn0 - 90); if (q.k > pm.k * 1.3) pm = q; }   // a long house lies down to fill the strip
    const d = poly => 'M' + poly.map(p => toMap(p).map(v => v.toFixed(1))).join('L') + 'Z', picked = curRooms();
    pmap.setAttribute('viewBox', `0 0 ${W} ${H}`); pmap.replaceChildren();
    for (const r of rs) pmap.append(s('path', {class: `dg-room${picked.includes(r.id) ? ' dg-on' : ''}${r.outdoor ? ' dg-out' : ''}`, 'data-room': r.id, d: d(r.poly) + (r.holes || []).map(d).join('')}));
    for (const p of parts) pmap.append(s('path', {class: 'dg-room', d: d(p)}));
    for (const w of ws) pmap.append(s('path', {class: 'dg-wall', d: d(w.poly || wallQuad(w))}));
    for (const x of model.openings || []) { const w = ws.find(q => q.id === x.wall); if (w && alive(x) && x.z[0] < cz && x.z[1] > cz) pmap.append(s('path', {class: 'dg-gap', d: d(wallQuad(w, x.u[0], x.u[1], w.t + 1))})); }
    const names = () => { for (const r of rs) { const b = boxOf(r.poly.map(toMap)), t = r.label || r.name, c = toMap(centre(r.poly)); if (b[2] - b[0] > t.length * 6.2 + 4 && b[3] - b[1] > 14) pmap.append(s('text', {class: `dg-lab${picked.includes(r.id) ? ' dg-on' : ''}`, x: c[0], y: c[1] + 4, 'text-anchor': 'middle'}, t)); } };
    pmap.classList.toggle('dg-cutting', !!sec);
    if (!sec) { pm.line = null; return names(); }
    const [a, b] = sec.map(toMap), L = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1, e = [(b[0] - a[0]) / L, (b[1] - a[1]) / L], lim = [Infinity, -Infinity];
    // keep the line on the map, whatever length the cut has
    let t0 = 0, t1 = L; for (const i of [0, 1]) { const max = [W, H][i] - 5; if (Math.abs(e[i]) > 1e-6) { const q = [(5 - a[i]) / e[i], (max - a[i]) / e[i]].sort((x, y) => x - y); t0 = Math.max(t0, q[0]); t1 = Math.min(t1, q[1]); } }
    const P = [a[0] + e[0] * t0, a[1] + e[1] * t0], Q = [a[0] + e[0] * t1, a[1] + e[1] * t1], n = S.view.look === 'left' ? [e[1], -e[0]] : [-e[1], e[0]];
    const s0 = (Math.abs(e[0]) > Math.abs(e[1]) ? e[0] : e[1]) > 0 ? 1 : -1, end = s0 > 0 ? Q : P, far = Math.max(...pts.map(p => { const q = toMap(p); return ((q[0] - a[0]) * e[0] + (q[1] - a[1]) * e[1]) * s0; })) + R + 9;
    const knob = [0, 1].map(i => clamp(a[i] + e[i] * s0 * Math.min(far, ((end[0] - a[0]) * e[0] + (end[1] - a[1]) * e[1]) * s0), R + 2, [W, H][i] - R - 2));
    const arrow = p => `M${p}L${[p[0] + n[0] * 11, p[1] + n[1] * 11]}M${[p[0] + n[0] * 11 - e[0] * 4 - n[0] * 5, p[1] + n[1] * 11 - e[1] * 4 - n[1] * 5]}L${[p[0] + n[0] * 11, p[1] + n[1] * 11]}L${[p[0] + n[0] * 11 + e[0] * 4 - n[0] * 5, p[1] + n[1] * 11 + e[1] * 4 - n[1] * 5]}`;
    pmap.append(s('path', {class: 'dg-cut', d: `M${P}L${Q}`}), s('path', {class: 'dg-cutend', d: arrow(s0 > 0 ? P : Q) + arrow([knob[0] + n[0] * (R - 1), knob[1] + n[1] * (R - 1)])}), s('circle', {class: 'dg-knob', cx: knob[0], cy: knob[1], r: R}), s('path', {class: 'dg-grip', d: `M${knob[0] - n[0] * 5 - e[0] * 3},${knob[1] - n[1] * 5 - e[1] * 3}l${n[0] * 10},${n[1] * 10}M${knob[0] - n[0] * 5 + e[0] * 3},${knob[1] - n[1] * 5 + e[1] * 3}l${n[0] * 10},${n[1] * 10}`}));
    names(); pm.line = [P, Q]; pm.knob = knob; readout.textContent = whereCut()?.text || '';
  }
  let pull = null;
  pmap.addEventListener('pointerdown', e => {
    if (!S || !pm || (e.pointerType === 'mouse' && e.button)) return;
    const p = local(e, pmap), touch = e.pointerType !== 'mouse';
    hold(pmap, e);
    pull = {id: e.pointerId, from: p, touch, shift: e.shiftKey || e.metaKey || e.ctrlKey, before: S, far: false};
    if (S.view.kind === 'section' && pm.line && (inStrip() || segDist(p, ...pm.line) < (touch ? 22 : 9) || Math.hypot(p[0] - pm.knob[0], p[1] - pm.knob[1]) < 24)) pull.cut = centre(S.view.cut);
    e.preventDefault();
  });
  pmap.addEventListener('pointermove', e => {
    if (!pull || e.pointerId !== pull.id) return;
    const p = local(e, pmap); if (!pull.far && Math.hypot(p[0] - pull.from[0], p[1] - pull.from[1]) < 4) return;
    pull.far = true; if (!pull.cut) return;
    const a = fromMap(pull.from), b = fromMap(p), v = moveCut(model, S.view, [pull.cut[0] + b[0] - a[0], pull.cut[1] + b[1] - a[1]]);
    if (same(v.cut, S.view.cut)) return;
    S = {...S, view: v}; recall.cut = v.cut; map(); quick();
  });
  function letGo(e) {
    if (!pull || e.pointerId !== pull.id) return;
    const g = pull; pull = null; clearTimeout(stillT);
    if (g.far && g.cut) { const now = S; if (same(now.view, g.before.view)) return; past.push(g.before); future.length = 0; settle(now); return tell('Cut moved', {quiet: true}); }
    if (g.far || e.type === 'pointercancel') return;
    const at = fromMap(g.from);
    if (g.cut && inStrip()) return go(moveCut(model, S.view, at));
    if (g.cut || model.object) return;
    const hit = pick(model, curStorey(), at, S.view.era);
    if (hit?.room) { if (g.shift || g.touch) toggleRoom(hit.room); else setRooms(same(curRooms(), [hit.room]) ? [] : [hit.room]); }
    else if (hit?.outside) outside(); else tell('No room is recorded there');
  }
  pmap.addEventListener('pointerup', letGo); pmap.addEventListener('pointercancel', letGo);

  // ---------------------------------------------------------------- panels: built once, then kept in step
  const mark = (e, on) => { if (e.getAttribute('aria-pressed') !== String(on)) e.setAttribute('aria-pressed', String(on)); };
  // Rebuild a row only when what it lists changed, and give the focus back to the same button.
  function fill(box, items) {
    const key = JSON.stringify(items.map(i => [i.k, i.t]));
    if (box.dataset.key !== key) {
      const had = box.contains(document.activeElement) ? document.activeElement.dataset.k : null;
      box.replaceChildren(...items.map(i => btn(i.t, null, {'data-k': i.k, 'aria-label': i.name, onclick: () => box.items.find(x => x.k === i.k).go()})));
      box.dataset.key = key; if (had != null) box.querySelector(`[data-k="${CSS.escape(had)}"]`)?.focus();
    }
    box.items = items;
    items.forEach((i, n) => { const b = box.children[n]; if (i.on != null) mark(b, i.on); if (i.no) { b.setAttribute('aria-disabled', 'true'); b.title = i.no; } else { b.removeAttribute('aria-disabled'); b.removeAttribute('title'); } });
    box.hidden = !items.length;
  }
  const cutText = at => model.object && at >= model.z[1] - (model.storeys[0]?.z || 0) ? 'the top: nothing cut' : feet(at);
  function panels() {
    const v = S.view, c = caps(), up2 = FLAT.includes(v.kind), out = isOutside(v);
    const thing = model.object, last = out ? 'side' : recall.profile && c[recall.profile]?.ok ? recall.profile : v.rooms.length === 1 && c.wall.ok ? 'wall' : thing && c.side.ok ? 'side' : c.section.ok ? 'section' : c.side.ok ? 'side' : 'section';
    if (!up2 && !out) recall.profile = v.kind === 'wall' ? undefined : v.kind; if (v.kind === 'plan') recall.at = v.at;
    fill(seg1, [{k: 'eye', t: thing ? 'From above' : 'Bird\'s eye', on: up2, go: () => up2 || setKind(out && c.above.ok ? 'above' : 'plan')}, {k: 'profile', t: thing ? 'From the side' : 'Profile', on: !up2, go: () => up2 && setKind(last)}]);
    const kinds = thing ? up2 ? [] : [['side', 'Side'], ['section', 'Section']] : v.kind === 'above' ? [['above', 'Roof and site']] : up2 ? [['plan', 'Floor plan'], ['ceiling', 'Ceiling plan']] : [['section', 'Section'], ['wall', 'Wall'], ['side', 'Side']];
    fill(seg2, kinds.map(([k, t]) => ({k, t, on: v.kind === k, no: v.kind !== k && !c[k].ok ? c[k].why || 'Not in the data' : null, go: () => setKind(k)})));
    why.textContent = kinds.filter(([k]) => v.kind !== k && !c[k].ok).map(([k, t]) => `${t}: ${c[k].why || 'not in the data'}`).join('. '); why.hidden = !why.textContent;
    const rowKind = v.kind === 'wall' ? walls(v.rooms[0]).map(w => ({k: 'w' + w.i, t: w.name, on: w.i === v.wall, go: () => go({...S.view, wall: w.i})}))
      : v.kind === 'side' ? model.sides.map(x => ({k: 'e' + x.id, t: x.name, on: x.id === v.side, go: () => go({...S.view, side: x.id})}))
      : v.kind === 'section' ? [{k: 'flip', t: 'Flip', go: flip}, {k: 'turn', t: 'Turn 90°', go: () => { go(turnCut(model, S.view, 90)); }}, ...(model.cuts || []).map(x => ({k: 'c' + x.id, t: `${x.id}  ${x.name}`, on: same(x.line, v.cut) && x.look === v.look, go: () => go({...S.view, cut: x.line, look: x.look})}))] : [];
    fill(sub, rowKind);
    fill(floors, thing ? [] : [...model.storeys.map(x => ({k: 's' + x.id, t: model.storeys.length < 2 ? x.name : x.short || x.name, name: x.name, on: !out && !(v.kind === 'section' && !v.rooms.length) && x.id === curStorey(), go: () => setStorey(x.id)})), {k: 'out', t: 'Outside', on: out, no: c.side.ok || c.above.ok ? null : c.side.why, go: outside}]);
    const here = model.rooms.filter(r => r.storey === curStorey() && alive(r));
    fill(rooms, here.length ? [...here.map(r => ({k: r.id, t: r.label || r.name, name: r.name, on: curRooms().includes(r.id), go: () => toggleRoom(r.id)})), {k: '*', t: 'Whole floor', on: !curRooms().length && !out, go: () => out ? setStorey(curStorey()) : setRooms([])}] : []);
    pickHint.textContent = thing ? v.kind === 'section' ? 'Drag the orange line to move the cut.' : v.kind === 'plan' ? 'Bring the cut down to see inside.' : '' : here.length ? (v.kind === 'section' ? 'Drag the orange line to move the cut. ' : '') + (wide ? 'Click a room. Shift-click adds one. Click beside the house for the outside.' : 'Tap rooms to add or drop them. Tap beside the house for the outside.') : 'Rooms are not in the data, so pick a floor.';
    fill(eraSeg, model.eras?.length > 1 ? [...model.eras.map(x => ({k: x.id, t: x.name, on: v.era === x.id, go: () => setEra(x.id)})), {k: 'both', t: 'Both', name: 'Both: what goes and what is new', on: v.era === 'both', go: () => setEra('both')}] : []);
    atRow.hidden = v.kind !== 'plan';
    if (v.kind === 'plan') { const st = model.storeys.find(x => x.id === v.storey); atIn.min = thing ? 1 : 6; atIn.max = String(thing ? st.clear : Math.round(st?.ceiling || 108)); atIn.value = v.at; atOut.textContent = cutText(v.at); }
    wholeBtn.hidden = !v.rooms.length;
    north.hidden = !up2 || model.frame.up_bearing == null;
    if (!north.hidden) { const a = -(model.frame.up_bearing + model.frame.turn); north.firstChild.style.transform = `rotate(${a}deg)`; north.setAttribute('aria-label', 'North arrow'); }
    undoBtn.disabled = !past.length; redoBtn.disabled = !future.length;
    place(); layerPanel(); savePanel(); map();
  }
  // One little plan, wherever it is needed: the left column, the sheet, or the strip under a section on a phone.
  function place() {
    const slot = inStrip() ? stripMid : pickPane.querySelector('.dg-pickrow'); strip.hidden = !((wide || inStrip()) && S?.view.kind === 'section');
    if (mapBox.parentNode !== slot) slot.prepend(mapBox);
  }

  let rows = null, F = null;
  function layerPanel() {
    if (!rows) {
      const have = layersPresent(model), called = (id, name) => model.object && OBJECT_NAMES[id] || name; rows = new Map();
      const reset = btn('Back to the usual layers', () => { commit({layers: {}}); tell('Layers are back to the usual ones for this view', {quiet: true}); }, {class: 'dg-reset'});
      layerList.replaceChildren(...GROUPS.map(g => {
        const ls = LAYERS.filter(l => l.group === g && have.has(l.id));
        if (!ls.length) return null;
        const all = btn('All', () => { const on = layersOn(S), want = !ls.every(l => on.has(l.id)); setLayers(Object.fromEntries(ls.map(l => [l.id, want]))); tell(`${called(g, g)} ${want ? 'on' : 'off'}`, {quiet: true}); }, {class: 'dg-all'});
        rows.set('#' + g, {all, ls, g: called(g, g)});
        return h('fieldset', {}, h('legend', {}, called(g, g), all), ...ls.map(l => { const box = h('input', {type: 'checkbox', 'data-layer': l.id, onchange: () => setLayers({[l.id]: box.checked})}), n = h('span', {class: 'dg-n'}), row = h('label', {class: 'dg-layer'}, box, h('span', {}, called(l.id, l.name)), n); rows.set(l.id, {box, n, row}); return row; }));
      }).filter(Boolean), reset);
      rows.set('reset', reset);
    }
    const on = layersOn(S);
    for (const [id, r] of rows) {
      if (id === 'reset') { r.hidden = !Object.keys(S.layers).length; continue; }
      if (r.ls) { const every = r.ls.every(l => on.has(l.id)); r.all.textContent = every ? 'None' : 'All'; r.all.setAttribute('aria-label', `${r.g}: turn ${every ? 'all off' : 'all on'}`); } else r.box.checked = on.has(id);
    }
  }
  function setLayers(change) {
    const usual = defaultLayers(S.view.kind, S.view.detail), layers = {...S.layers};
    for (const [id, yes] of Object.entries(change)) if (yes === usual.has(id)) delete layers[id]; else layers[id] = yes;
    look = null; commit({layers});
  }
  function counts(on) {
    const ids = {}, add = (l, id) => (ids[l] ||= new Set()).add(id);
    drawing.prims.forEach((p, i) => { add(p.layer, p.id ?? i); if (isEstimate(p.basis)) add('estimated', p.id ?? i); });
    drawing.chains.forEach((c, i) => c.stops.slice(1).forEach((_, k) => add(c.layer, `${i}/${k}`))); mine().forEach((_, i) => add('dims-mine', i));
    for (const [id, r] of rows) if (r.n) { const n = ids[id]?.size || 0; r.n.textContent = id === 'grid' ? '' : n || '–'; r.row.classList.toggle('dg-none', !n && id !== 'grid'); }
  }

  function savePanel() {
    if (!F) {
      const opt = (v, t) => h('option', {value: v}, t);
      F = {
        title: h('input', {type: 'text', maxlength: 120, placeholder: 'Title (optional)', 'aria-label': 'Title', onchange: () => commit({title: F.title.value.trim()})}),
        by: h('input', {type: 'text', maxlength: 60, placeholder: 'Drawn by (optional)', 'aria-label': 'Drawn by', autocomplete: 'name', value: kept.by || '', onchange: () => keep({by: F.by.value.trim()})}),
        paper: h('select', {'aria-label': 'Paper', onchange: () => { keep({paper: F.paper.value}); commit({paper: F.paper.value}); }}, ...Object.entries(PAPERS).map(([k, p]) => opt(k, `${p.name}, ${p.w} × ${p.h}`))),
        way: h('select', {'aria-label': 'Way round', onchange: () => commit({portrait: F.way.value === 'a' ? null : F.way.value === 'p'})}, opt('a', 'Best way round'), opt('l', 'Landscape'), opt('p', 'Portrait')),
        scale: h('select', {'aria-label': 'Scale', onchange: () => commit({scale: F.scale.value})}, opt('fit', 'Largest that fits'), ...SCALES.map(x => opt(x.id, x.name))),
        note: h('p', {class: 'dg-hint'}),
        set: btn('Room set: plan and walls, one PDF', () => save('set'), {class: 'dg-set'}),
      };
      F.more = h('details', {class: 'dg-more', open: !wide}, h('summary', {}, 'Paper, scale and title'), h('div', {class: 'dg-two'}, F.paper, F.way), F.scale, F.title, F.by);
      savePane.replaceChildren(h('fieldset', {}, h('legend', {}, 'Save this drawing'),
        fileButtons(), F.set,
        F.note, F.more, h('p', {class: 'dg-hint dg-fine'}, 'PDF prints to scale. DXF is in real inches for CAD. ' + DISCLAIMER)));
    }
    if (document.activeElement !== F.title) F.title.value = S.title;
    F.paper.value = S.paper; F.way.value = S.portrait == null ? 'a' : S.portrait ? 'p' : 'l'; F.scale.value = S.scale; F.set.hidden = S.view.rooms.length !== 1 || !caps().wall.ok;
  }
  const fileButtons = () => h('div', {class: 'dg-files'}, ...FILES.map(x => btn(x.toUpperCase(), () => save(x), {'data-save': x, 'aria-label': `Download ${x.toUpperCase()}`})));
  let noteT = 0;
  function scaleNote() {
    if (!F || !drawing || !(wide || tab === 'save')) return;
    clearTimeout(noteT);   // laying a sheet out takes a moment on a big drawing, so not while anything moves
    noteT = setTimeout(() => {
      if (gone || !drawing) return;
      const p = pagePlan(drawing, paperwork()), n = p.cols * p.rows, way = S.portrait == null ? p.portrait ? ', portrait' : ', landscape' : '';
      F.note.textContent = p.fits ? `Prints at ${p.scale.name}${way}` : S.scale === 'fit' ? 'Too big for this paper at any listed scale: pick a bigger sheet' : n > SHEETS ? `At ${p.scale.name} it would take ${n.toLocaleString('en-US')} sheets, and ${SHEETS} is the most: pick a smaller scale or bigger paper` : `At ${p.scale.name} the PDF takes ${n} sheets, with 1/2" to overlap`;
    }, 160);
  }
  const paperwork = (st = S) => ({layers: layersOn(st), mine: st === S ? mineNow().dims : [], paper: S.paper, portrait: S.portrait, scale: S.scale, title: st === S ? S.title : '', by: kept.by || '', date: new Date().toLocaleDateString('en-CA'), url: link(), model});
  async function save(kind) {
    if (!drawing) return;
    try {
      const full = drawnFor === wanted() ? drawing : drawer.drawNow(S.view, {layers: layersOn(S)}), p = paperwork();
      let body, type, name = kind === 'set' ? fileName(full, model, 'pdf').replace(/\.pdf$/, '-set.pdf') : fileName(full, model, kind);
      if (kind === 'svg') { body = exportSVG(full, p); type = 'image/svg+xml'; }
      else if (kind === 'dxf') { body = exportDXF(full, p); type = 'image/vnd.dxf'; }
      else if (kind === 'pdf') { body = exportPDF(full, p); type = 'application/pdf'; }
      else if (kind === 'png') { tell('Making the picture…', {quiet: true}); body = await exportPNG(full, p); type = 'image/png'; }
      else {
        const r = S.view.rooms[0], pages = [{kind: 'plan'}, ...walls(r).map(w => ({kind: 'wall', wall: w.i}))].map(v => completeView(model, tidyView({...base(), ...v, rooms: [r]}, model)));
        body = exportPDF(pages.map(v => drawer.drawNow(v, {})), {...paperwork({...S, view: pages[0]}), mine: []}); type = 'application/pdf';
      }
      const href = URL.createObjectURL(body instanceof Blob ? body : new Blob([body], {type})), a = h('a', {href, download: name});
      root.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(href), 30000);
      tell(`Saved ${name}`);
    } catch (e) { console.error(e); tell(`That file could not be made: ${e.message}`); }
  }

  // ---------------------------------------------------------------- the sheet (phone), share, help
  function openSheet(id) {
    if (wide) return;
    const was = !!tab; tab = id; if (id) endTool();
    sheet.hidden = !id; bar.hidden = !!id; openBtn.setAttribute('aria-expanded', String(!!id));
    if (id) { sheetBody.replaceChildren(PANES[id]); sheetBody.scrollTop = 0; for (const b of tabs.querySelectorAll('[role=tab]')) b.setAttribute('aria-selected', String(b.dataset.tab === id)); }
    if (was && !id) openBtn.focus({preventScroll: true});
    if (S) { place(); requestAnimationFrame(() => { if (!gone) { map(); if (drawing) render(); } }); }
  }
  let backTo = null;
  function popup(name, ...kids) {
    toast.hidden = true; backTo = document.activeElement; pop.setAttribute('aria-label', name);
    pop.replaceChildren(h('div', {class: 'dg-card'}, h('div', {class: 'dg-cardtop'}, h('b', {}, name), btn('Close', closePop, {class: 'dg-quiet'})), ...kids)); pop.hidden = false;
    pop.querySelector('button, input').focus();
  }
  function closePop() { if (pop.hidden) return false; pop.hidden = true; if (root.contains(backTo)) backTo.focus({preventScroll: true}); return true; }
  pop.addEventListener('pointerdown', e => { if (e.target === pop) closePop(); });
  function share() {
    if (!S) return;
    const url = link(), files = [h('b', {}, 'Or a file'), fileButtons()];
    if (!url) return popup('Share this drawing', h('p', {class: 'dg-hint'}, 'There is no page to link to from here, so send a file.'), fileButtons());
    const f = h('input', {type: 'text', readonly: true, value: url, 'aria-label': 'Link to this drawing', onfocus: () => f.select()});
    const copy = async () => { try { await navigator.clipboard.writeText(url); tell('Link copied'); } catch { f.focus(); f.select(); tell('Copy the link in the box'); } };
    popup('Share this drawing', h('p', {class: 'dg-hint'}, 'The link holds the view, the layers and your dimensions. It opens for whoever can already open this page.'), f,
      h('div', {class: 'dg-two'}, btn('Copy link', copy, {class: 'dg-primary'}), navigator.share ? btn('Send…', () => navigator.share({title: `${model.title}: ${drawing?.title || ''}`, url}).catch(() => {})) : null), ...files);
  }
  function help(on) { if (!on || !pop.hidden) return closePop(); const list = l => h('dl', {class: 'dg-keys-list'}, ...l.flatMap(([k, t]) => [h('dt', {}, k), h('dd', {}, t)])); popup(wide ? 'Keys and help' : 'Help', ...(wide ? [list(listFor(model, KEYS))] : [list(listFor(model, TOUCH)), h('details', {}, h('summary', {}, 'With a keyboard'), list(listFor(model, KEYS)))]), h('p', {class: 'dg-hint'}, 'Solid lines are measured or written down. Dashed lines and numbers with ± are estimates. ' + DISCLAIMER)); }

  // ---------------------------------------------------------------- keys
  root.addEventListener('keydown', () => root.setAttribute('data-keys', ''), true); root.addEventListener('pointerdown', () => root.removeAttribute('data-keys'), true);
  const ARROW = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1]};
  root.addEventListener('keydown', e => {
    const typing = e.target.matches('input:not([type=checkbox]):not([type=range]), select, textarea');
    if (!(e.metaKey || e.ctrlKey || e.altKey)) e.stopPropagation();   // a viewer's keys are for when the viewer has the focus
    if (e.key === 'Escape') {
      if (closePop()) { /* closed */ } else if (tool) cancelTool(); else if (chosen != null) { chosen = null; toolbarNow(); overlay(); } else if (tab) openSheet(null); else if (onClose) onClose(); else return;
      return e.preventDefault();
    }
    if (!S || typing || !pop.hidden) { if (e.key === '?' && !typing) help(false); return; }
    const z = e.key.toLowerCase() === 'z';
    if (z && !e.altKey) { e.preventDefault(); return e.shiftKey ? redo() : undo(); }
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    const arrow = ARROW[e.key]; let done = true;
    if (arrow) {
      if (e.target.matches('input[type=range]')) return;
      if (tool?.step === 'place') { const d = oneDim(tool.my), k = (e.shiftKey ? 40 : 10) / cam.px; placeAt([(d.la[0] + d.lb[0]) / 2 + arrow[0] * k, (d.la[1] + d.lb[1]) / 2 + arrow[1] * k]); tool.follow = false; }
      else if (tool) hop(...arrow); else if (drawing) nudge(...arrow, e.shiftKey);
    } else if (e.key === 'Enter' && tool && e.target === stage) { if (tool.step === 'place') donePlacing(); else setEnd(); }
    else if ((e.key === 'Delete' || e.key === 'Backspace') && (chosen != null || tool?.step === 'place')) removeChosen();
    else if (/^[1-9]$/.test(e.key) && !model.object) { const x = model.storeys[+e.key - 1]; if (x) setStorey(x.id); else tell(`There ${model.storeys.length === 1 ? 'is' : 'are'} ${plural(model.storeys.length, 'floor')}`); }
    else {
      const k = e.key.toLowerCase();
      if (k === 'p') setKind('plan'); else if (k === 'c') setKind('ceiling'); else if (k === 'x') setKind('section'); else if (k === 'l') nextWall(e.shiftKey ? -1 : 1);
      else if (k === 'o') nextSide();
      else if (k === 'f') flip(); else if (k === 'd') startTool(); else if (k === '+' || k === '=') zoomBy(1.5); else if (k === '-' || k === '_') zoomBy(1 / 1.5); else if (k === '0') fitAll(); else if (k === '?') help(true); else done = false;
    }
    if (done) e.preventDefault();
  });
  atIn.addEventListener('input', () => { atOut.textContent = cutText(+atIn.value); });
  atIn.addEventListener('change', () => go({...S.view, at: +atIn.value}));

  // ---------------------------------------------------------------- the layout
  function resize() {
    const W = root.clientWidth, H = root.clientHeight; if (!W || !H) return;
    const now = W >= WIDE, first = !root.dataset.laid; root.dataset.laid = '1';
    root.dataset.size = now ? 'wide' : 'narrow'; root.toggleAttribute('data-short', !now && H < 520 && W > 560);
    if (now !== wide || first) {
      wide = now; tab = null; sheet.hidden = true; bar.hidden = wide; left.hidden = right.hidden = !wide;
      if (wide) { left.replaceChildren(pickPane, views); wholeBtn.after(addBtn); right.replaceChildren(layerPane, savePane); }
      else { bar.replaceChildren(views, h('div', {class: 'dg-row'}, addBtn, openBtn)); mid.after(bar); sheetBody.replaceChildren(pickPane); }
      (wide ? mid : mid.parentNode).append(toolbar); if (F) F.more.open = !wide;
      if (S) panels();
    }
    if (S) map(); if (drawing) render();
  }
  const watch = new ResizeObserver(() => resize()); watch.observe(root); watch.observe(stage); watch.observe(mapBox);
  off.push(() => watch.disconnect());
  // The page itself never zooms: Safari's pinch goes to the drawing.
  for (const t of ['gesturestart', 'gesturechange']) root.addEventListener(t, e => e.preventDefault(), {passive: false});
  resize();

  // ---------------------------------------------------------------- start
  function openText(text, {undoable = false} = {}) {
    const st = decodeState(text, model), {lost} = st; st.view = completeView(model, st.view);
    if (!/(^|[#&])p=/.test(text || '')) { if (PAPERS[kept.paper]) st.paper = kept.paper; }
    endTool(); chosen = null;
    if (undoable && S) { past.push(S); future.length = 0; }
    settle(st);
    if (lost.length) tell(`Part of this link could not be used: ${lost.slice(0, 3).join(', ')}${lost.length > 3 ? ` and ${lost.length - 3} more` : ''}`);
  }
  function openAt([x, y, z = null]) {
    const up3 = [...model.storeys].sort((a, b) => a.z - b.z), ground = model.storeys.find(q => q.id === homeStorey(model)), st = z == null ? ground : up3.filter(q => q.z <= z + 12).pop() || up3[0], hit = pick(model, st.id, [x, y], S.view.era);
    if (hit?.outside) return go({...base(), kind: 'plan', storey: ground.id, rooms: []});
    go({...base(), kind: 'plan', at: undefined, storey: st.id, rooms: hit?.room ? [hit.room] : []});
  }
  async function start() {
    blank('Loading the drawing…');
    try {
      let json = o.data;
      if (!json) {
        let r; try { r = await fetch(o.url); } catch { throw new Error('The drawing data could not be reached. Check the connection.'); }
        if (!r.ok) throw new Error(r.status === 404 ? 'There is no drawing data here yet.' : `The drawing data could not be read (${r.status}).`);
        try { json = await r.json(); } catch { throw new Error('The drawing data is not in a form this page can read.'); }
      }
      if (gone) return false;
      drawer = createDrawer(json); model = drawer.model;
      if (model.object) openBtn.textContent = 'Cut, layers, save';
      if (!o.title) top.querySelector('.dg-name').textContent = model.title;
      const here = hash ? location.hash.slice(1) : '';
      openText(here || o.state || (o.era ? `t=${o.era}` : '')); if (o.at && !here && !o.state) { openAt(o.at); past.length = 0; panels(); }
      if (hash) { listen(window, 'hashchange', () => openText(location.hash.slice(1), {undoable: true})); if (document.activeElement === document.body) stage.focus({preventScroll: true}); }
      return true;
    } catch (e) { blank(e.message, o.data ? '' : btn('Try again', () => start(), {class: 'dg-primary'})); host.setAttribute('aria-label', e.message); return false; }
  }
  const ready = start();

  return {
    el: root, ready, link: () => model ? link() : '',
    get: () => S && structuredClone(S),
    // A State, any part of one, or a string from encodeState.
    set(p) { if (!model) return void ready.then(ok => ok && this.set(p)); if (typeof p === 'string') return openText(p, {undoable: true}); const {view, lost, ...rest} = p; endTool(); chosen = null; commit({...rest, ...(view ? {view: completeView(model, tidyView({...S.view, ...view}, model))} : {})}); },
    openAt(p) { model ? openAt(p) : ready.then(ok => ok && openAt(p)); }, view: () => S && structuredClone(S.view), drawing: () => drawing,
    focus: () => stage.focus({preventScroll: true}),
    destroy() { gone = true; off.forEach(f => f()); for (const t of [writeT, busyT, restT, stillT, toastT, noteT]) clearTimeout(t); drawer?.destroy(); root.remove(); },
  };
}
