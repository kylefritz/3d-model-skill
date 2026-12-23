// state.js: everything a person has set, as one short string for the address bar. No DOM.
// The keys are in docs/diagrams.md ("URL state"). They are in people's links: never change what one means.
//
//   encodeState(state, model) -> string     // only what differs from the defaults; '' is the first plan
//   decodeState(string, model) -> State     // never throws: what it can't read or find is dropped and listed in state.lost
//
//   State: {view, layers: {[id]: boolean}, mine: {[viewKey]: MyDim[]}, paper, portrait: true | false | null (whichever prints bigger), scale, title,
//           zoom: [u, v, width] | null, lost: string[]}
// `layers` holds only what the person changed from defaultLayers(kind, detail), so a choice such as
// "show furniture" stays on from a floor to a room to a section.

import {KINDS, LAYERS, PAPERS, SCALES, defaultLayers, viewKey} from './contract.js';

const CODE = new Map(LAYERS.map(l => [l.id, l.code])), BY_CODE = new Map(LAYERS.map(l => [l.code, l.id]));
const AXIS = {f: 'free', h: 'h', v: 'v'};
const TITLE_MAX = 120, MINE_MAX = 200;

const num = v => String(Math.round(v * 1e4) / 1e4 || 0);
const read = s => { const v = s === '' || s == null ? NaN : Number(s); return Number.isFinite(v) && Math.abs(v) < 1e7 ? v : null; };
const list = s => s.split(',').filter(Boolean);
const find = (l, id) => (l || []).find(x => x.id === id);

// The floor a link with no `s` means: the one nearest the model's zero, so a basement doesn't come first.
export function homeStorey(model) {
  const s = model.storeys || [];
  return s.reduce((a, b) => Math.abs(b.z) < Math.abs(a.z) ? b : a, s[0])?.id;
}
export const isOutside = v => v.kind === 'side' || v.kind === 'above';
export function detailOf(view, model) {
  return model?.object ? 'object' : isOutside(view) ? 'outside' : view.rooms?.length ? 'room' : view.kind === 'section' ? 'house' : 'floor';
}
const cutHeight = (model, storey) => find(model.storeys, storey)?.cut ?? 48;

const isIn = (r, era) => !!r && (era == null || era === 'both' || !r.eras || r.eras.includes(era));

// A view with only the fields its kind has, so the same picture is always the same link.
export function tidyView(view, model) {
  const kind = KINDS.includes(view.kind) ? view.kind : 'plan', era = view.era ?? model.era;
  const rooms = isOutside({kind}) ? [] : (view.rooms || []).filter(id => isIn(find(model.rooms, id), era));
  const storey = rooms.length ? find(model.rooms, rooms[0]).storey : find(model.storeys, view.storey) ? view.storey : homeStorey(model);
  const v = {kind, detail: detailOf({kind, rooms}, model)};
  if (kind === 'plan' || kind === 'ceiling' || kind === 'wall' || rooms.length) v.storey = storey;
  v.rooms = kind === 'wall' ? rooms.slice(0, 1) : rooms.filter(id => find(model.rooms, id).storey === storey);
  if (kind === 'plan') v.at = view.at ?? cutHeight(model, storey);
  if (kind === 'section') { if (view.cut) v.cut = view.cut.map(p => [...p]); v.look = view.look === 'right' ? 'right' : 'left'; }
  if (kind === 'wall') v.wall = view.wall ?? 0;
  if (kind === 'side') v.side = find(model.sides, view.side) ? view.side : model.sides?.[0]?.id;
  if (era != null) v.era = era;
  return v;
}

// How far from the model's zero anything in a link may be, on any page: the building and a hundred feet round it. A dimension
// two miles off would make a drawing two miles wide.
function farthest(model) {
  const b = model.bounds; if (!b) return Infinity;
  const w = Math.max(b[2] - b[0], b[3] - b[1]);
  return Math.max(Math.hypot(Math.max(Math.abs(b[0]), Math.abs(b[2])), Math.max(Math.abs(b[1]), Math.abs(b[3]))), ...(model.z || []).map(Math.abs)) + w + 1200;
}

export const freshState = (model, view = {}) => ({view: tidyView({kind: 'plan', ...view}, model), layers: {}, mine: {}, paper: 'letter', portrait: null, scale: 'fit', title: '', zoom: null, lost: []});

// The layers that are on: the defaults for this view, then what the person changed.
export function layersOn(state) {
  const on = defaultLayers(state.view.kind, state.view.detail);
  for (const [id, yes] of Object.entries(state.layers)) yes ? on.add(id) : on.delete(id);
  return on;
}

export function encodeState(state, model) {
  const v = state.view, q = [], put = (k, s) => q.push(`${k}=${s}`);
  if (v.kind !== 'plan') put('v', v.kind);
  if (v.storey && v.storey !== homeStorey(model) && !v.rooms?.length) put('s', v.storey);
  if (v.rooms?.length) put('r', v.rooms.join(','));
  if (v.kind === 'section') { if (v.cut) put('c', v.cut.flat().map(num).join(',')); if (v.look === 'right') put('f', 1); }
  if (v.kind === 'wall') put('w', v.wall);
  if (v.kind === 'side') put('e', v.side);
  if (v.kind === 'plan' && v.at != null && v.at !== cutHeight(model, v.storey)) put('h', num(v.at));
  if (v.era != null && v.era !== model.era) put('t', v.era);
  for (const [k, want] of [['on', true], ['off', false]]) {
    const c = LAYERS.filter(l => state.layers[l.id] === want).map(l => l.code);
    if (c.length) put(k, c.join(','));
  }
  for (const [key, dims] of Object.entries(state.mine)) {
    if (dims.length) put('d', `${key}:${dims.map(d => [...d.a, ...d.b, d.off].map(num).join(',') + ',' + d.axis[0]).join(';')}`);
  }
  const way = state.portrait == null ? [] : [state.portrait ? 'portrait' : 'landscape'];
  if (state.paper !== 'letter' || state.scale !== 'fit' || way.length) put('p', [state.paper, state.scale, ...way].join(','));
  if (state.title) put('n', encodeURIComponent(state.title));
  if (state.zoom) put('z', state.zoom.map(num).join(','));
  return q.join('&');
}

export function decodeState(string, model) {
  const lost = [], view = {kind: 'plan'}, layers = {}, mine = {}, out = {paper: 'letter', portrait: null, scale: 'fit', title: '', zoom: null};
  const drop = (what, v) => { lost.push(v ? `${what} "${String(v).slice(0, 40)}"` : what); };
  const pairs = [], far = farthest(model), here = l => l.every(v => v != null && Math.abs(v) <= far);
  for (const part of String(string ?? '').replace(/^[#?]/, '').split('&')) {
    if (!part) continue;
    const i = part.indexOf('='), k = i < 0 ? part : part.slice(0, i);
    try { pairs.push([k, decodeURIComponent((i < 0 ? '' : part.slice(i + 1)).replace(/\+/g, ' '))]); } catch { drop('part', k); }
  }
  let storey = null;
  for (const [k, s] of pairs) {
    if (k === 'v') { if (KINDS.includes(s)) view.kind = s; else drop('view', s); }
    else if (k === 's') { if (find(model.storeys, s)) storey = s; else drop('floor', s); }
    else if (k === 'r') { const ids = [...new Set(list(s))]; view.rooms = ids.filter(id => find(model.rooms, id) || drop('room', id)); }
    else if (k === 'c') { const n = s.split(',').map(read); if (n.length === 4 && here(n) && Math.hypot(n[2] - n[0], n[3] - n[1]) > 1) view.cut = [[n[0], n[1]], [n[2], n[3]]]; else drop('cut line', s); }
    else if (k === 'f') view.look = s === '1' ? 'right' : 'left';
    else if (k === 'w') { if (/^\d{1,3}$/.test(s)) view.wall = +s; else drop('wall', s); }
    else if (k === 'e') { if (find(model.sides, s)) view.side = s; else drop('side', s); }
    else if (k === 'h') { const n = read(s); if (n != null && n > 0 && n < 1200) view.at = n; else drop('cut height', s); }
    else if (k === 't') { if (find(model.eras, s) || (s === 'both' && (model.eras || []).length > 1)) view.era = s; else drop('version', s); }
    else if (k === 'on' || k === 'off') { for (const c of list(s)) if (BY_CODE.has(c)) layers[BY_CODE.get(c)] = k === 'on'; else drop('layer', c); }
    else if (k === 'd') {
      const i = s.indexOf(':'), key = s.slice(0, i);
      if (i < 1 || !keyExists(key, model)) { drop('dimension', key || s); continue; }
      for (const one of s.slice(i + 1).split(';')) {
        const p = one.split(','), n = p.slice(0, 5).map(read), axis = AXIS[(p[5] || '')[0]];
        if (p.length !== 6 || !here(n) || !axis || (n[0] === n[2] && n[1] === n[3]) || (mine[key]?.length || 0) >= MINE_MAX) { drop('dimension', one); continue; }
        (mine[key] ||= []).push({a: [n[0], n[1]], b: [n[2], n[3]], off: n[4], axis});
      }
    }
    else if (k === 'p') {
      for (const w of list(s)) {
        if (Object.hasOwn(PAPERS, w)) out.paper = w; else if (w === 'fit' || SCALES.some(x => x.id === w)) out.scale = w;
        else if (w === 'portrait' || w === 'landscape') out.portrait = w === 'portrait'; else drop('paper', w);
      }
    }
    else if (k === 'n') out.title = s.replace(/[\u0000-\u001f]/g, ' ').slice(0, TITLE_MAX);
    else if (k === 'z') { const n = s.split(',').map(read); if (n.length === 3 && here(n) && n[2] > 0) out.zoom = n; else drop('zoom', s); }
    else drop('setting', k);
  }
  view.storey = storey ?? find(model.rooms, view.rooms?.[0])?.storey;   // a room that is dropped below still says which floor
  view.rooms = view.rooms?.filter(id => isIn(find(model.rooms, id), view.era ?? model.era) || drop('room', id));   // it is in another version
  if (view.kind === 'wall' && !view.rooms?.length) { drop('wall view: no room to stand in'); view.kind = 'plan'; }
  if (view.kind === 'wall' && !(view.wall < (find(model.rooms, view.rooms[0]).poly?.length ?? 0))) { if (view.wall != null) drop('wall', view.wall); view.wall = 0; }
  if (view.kind === 'side' && !model.sides?.length) { drop('side view'); view.kind = 'plan'; }
  return {view: tidyView(view, model), layers, mine, ...out, lost};
}

// Does this model still have the view a dimension was put on?
function keyExists(key, model) {
  const [kind, id, n] = key.split('/');
  if (kind === 'section') return /^\d{1,3}$/.test(id || '');
  if (kind === 'side') return !!find(model.sides, id);
  if (kind === 'above') return id == null;
  if (kind === 'wall') return !!find(model.rooms, id) && +n < (find(model.rooms, id).poly?.length ?? 0);
  return (kind === 'plan' || kind === 'ceiling') && !!find(model.storeys, id);
}

export {viewKey, CODE as LAYER_CODE};
