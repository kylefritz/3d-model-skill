// svg.js: a Drawing and its laid-out dimensions as an SVG string. No DOM.
//
// paint() turns them into a flat list of marks, in order; toSVG() writes the marks as SVG and
// export.js writes the same marks as PDF, so the two can't say different things.
//
// Marks, coordinates in the drawing's inches with v up, sizes in px (96 to the paper inch):
//   {k: 'path', d: [{pts, close} | {arc: {c, r, a0, a1}}], fill, stroke, width, dash, round, layer, id}
//   {k: 'text', at, angle, anchor, text, size, bold, color, halo, layer, id}
//   {k: 'group', s, tx, ty, clip: [x0, y0, x1, y1], marks}       a drawing placed on a sheet (export.js)
//   {k: 'link', box, url}                                        on a sheet
// Colours are names from COLORS: --dg-* properties on screen, fixed on paper.
import {LAYERS, PENS, SCALES, isEstimate} from './contract.js';
import {TYPE, dimLines, layoutText, levelMarks, shown, visible} from './dims.js';

export const FONT = "Helvetica, Arial, 'Liberation Sans', Roboto, sans-serif";
// name: [on screen, on paper]
export const COLORS = {
  ink: ['var(--dg-ink,#1f2a2e)', '#111111'], est: ['var(--dg-est,#6f7c80)', '#666666'],
  paper: ['var(--dg-paper,#f6f4ef)', '#ffffff'], room: ['var(--dg-room,#fffdf8)', '#ffffff'],
  poche: ['var(--dg-poche,#2b2f30)', '#333333'], 'poche-est': ['var(--dg-poche-est,#969d9e)', '#a6a6a6'],
  glass: ['var(--dg-glass,#dbe7ea)', '#e6eef0'], thing: ['var(--dg-thing,#dcd8cd)', '#dddddd'], 'thing-est': ['var(--dg-thing-est,#ebe8df)', '#eeeeee'],
  ground: ['var(--dg-ground,#a9a699)', '#bbbbbb'], dim: ['var(--dg-dim,#33474d)', '#222222'], mine: ['var(--dg-accent,#2f5d62)', '#2f5d62'],
  new: ['var(--dg-warm,#c4561a)', '#c4561a'], gone: ['var(--dg-gone,#8a6a58)', '#8a6a58'], pick: ['var(--dg-pick,#cfe0df)', '#dce8e7'], grid: ['var(--dg-grid,#d9d4c7)', '#dddddd'],
};
const px = mm => mm * 3;      // contract.js: PENS are mm on paper; on screen a px each third of one
const EST = [3.5, 2.5], OVER = [8, 3], CENTRE = [10, 2.5, 2, 2.5], GONE = [0.1, 2.6];

const num = v => { const r = Math.round(v * 1000) / 1000; return Object.is(r, -0) ? '0' : String(r); };
export const esc = s => String(s).replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

// Lines arrive in bits, split where something hid them. Joined end to end a dash runs on past the
// joints, corners are mitred, and the file is a third the size.
export function joinLines(prims) {
  const runs = new Map(), out = [];
  for (const p of prims) {
    const key = [p.layer, p.id, p.basis, p.w, p.dash, p.change].join('|');
    let r = runs.get(key);
    if (!r) { runs.set(key, r = {...p, d: [], open: []}); out.push(r); }
    if (p.t === 'arc') r.d.push({arc: p});
    else if (p.close) r.d.push({pts: p.pts, close: true});
    else r.open.push(p.pts);
  }
  const id = p => `${Math.round(p[0] * 100)},${Math.round(p[1] * 100)}`;
  for (const r of out) {
    const ends = new Map(), left = new Set(r.open.map((_, i) => i));
    r.open.forEach((l, i) => { for (const p of [l[0], l[l.length - 1]]) { const k = id(p); if (!ends.has(k)) ends.set(k, []); ends.get(k).push(i); } });
    const grow = pts => {
      for (;;) {
        const e = pts[pts.length - 1], q = pts[pts.length - 2], c = (ends.get(id(e)) || []).filter(i => left.has(i)).map(i => { const l = r.open[i]; return {i, l: id(l[0]) === id(e) ? l : [...l].reverse()}; });
        if (!c.length) return pts;
        const straight = ({l}) => { const a = [e[0] - q[0], e[1] - q[1]], b = [l[1][0] - l[0][0], l[1][1] - l[0][1]]; return (a[0] * b[0] + a[1] * b[1]) / ((Math.hypot(...a) * Math.hypot(...b)) || 1); };
        const n = c.reduce((m, x) => straight(x) > straight(m) ? x : m), on = straight(n) > 0.99999;
        left.delete(n.i);
        if (on) pts.pop();
        pts.push(...n.l.slice(1));
      }
    };
    r.open.forEach((l, i) => {
      if (!left.has(i)) return;
      left.delete(i);
      let pts = grow([...l]); pts = grow(pts.reverse());
      const close = pts.length > 3 && id(pts[0]) === id(pts[pts.length - 1]);
      r.d.push({pts: close ? pts.slice(0, -1) : pts, close});
    });
    delete r.open;
  }
  return out;
}

function grid([u0, v0, u1, v1], k) {
  const step = 12 * k >= 6 ? 12 : 60, out = [];
  for (const heavy of [false, true]) {      // every fifth line is darker
    const d = [];
    for (const [a, b, f] of [[u0, u1, t => [[t, v0], [t, v1]]], [v0, v1, t => [[u0, t], [u1, t]]]]) for (let i = Math.ceil(a / step - 1e-9); i * step <= b + 1e-9; i++) if ((i * step % 60 === 0) === heavy) d.push({pts: f(i * step)});
    if (d.length) out.push({k: 'path', d, stroke: 'grid', width: heavy ? 0.9 : 0.45, layer: 'grid', id: null});
  }
  return out;
}

const RANK = Object.fromEntries(LAYERS.map((l, i) => [l.id, i]));

export function paint(drawing, {layers, pxPerIn: k, dims = [], selected = []}) {
  const marks = [], prims = visible(drawing, layers), sel = new Set(selected), byLayer = (a, b) => RANK[a.layer] - RANK[b.layer];
  // ---- areas: the floors, the one-foot grid on them, then what is cut
  const fills = prims.filter(p => p.t === 'fill').sort(byLayer), floors = fills.filter(p => p.fill === 'room');
  for (const p of floors) marks.push(...area(p));
  if (layers.has('grid')) marks.push(...grid(drawing.bounds, k));
  for (const p of fills) if (p.fill !== 'room') marks.push(...area(p));
  function area(p) {
    const marks = [];
    const e = isEstimate(p.basis), d = p.loops.map(pts => ({pts, close: true})), base = {k: 'path', d, layer: p.layer, id: p.id};
    if (p.change === 'gone') return [{...base, fill: null, stroke: 'gone', width: px(PENS.profile), dash: GONE, round: true}];
    const fill = p.fill === 'room' ? (sel.has(p.id) ? 'pick' : 'room') : p.change === 'new' && p.fill === 'poche' ? 'new' : (p.fill === 'poche' || p.fill === 'thing') && e ? `${p.fill}-est` : p.fill;
    marks.push({...base, fill, stroke: fill, width: 0.4});       // its own colour round it, or a pale crack shows where two touch
    if (p.fill === 'thing' || (p.fill === 'poche' && e)) marks.push({...base, fill: null, stroke: e ? 'est' : 'ink', width: px(p.fill === 'poche' ? PENS.profile : PENS.fine), dash: e ? EST : null});
    return marks;
  }
  // ---- lines
  for (const p of joinLines(prims.filter(p => p.t === 'line' || p.t === 'arc')).sort(byLayer)) {
    const e = isEstimate(p.basis), gone = p.change === 'gone';
    marks.push({k: 'path', d: p.d, fill: null, layer: p.layer, id: p.id, round: gone || undefined,
      stroke: gone ? 'gone' : p.change === 'new' ? 'new' : sel.has(p.id) ? 'mine' : e ? 'est' : 'ink',
      width: px(PENS[p.w] ?? PENS.object) * (gone ? 1.3 : 1), dash: gone ? GONE : p.dash === 'overhead' ? OVER : p.dash === 'centre' ? CENTRE : e ? EST : null});
  }
  // ---- heights
  const texts = [];
  for (const l of levelMarks(drawing, layers, k, dims)) {
    const e = isEstimate(l.basis), color = e ? 'est' : 'dim';
    marks.push({k: 'path', d: [{pts: l.line}], stroke: color, width: px(PENS.dim), dash: e ? EST : null, layer: 'dims-heights', id: null});
    texts.push({k: 'text', at: l.at, angle: 0, anchor: l.anchor, text: l.text, size: l.size, color, halo: 'paper', layer: 'dims-heights', id: null});
  }
  // ---- dimensions: every line first, then every text, so no line runs through a number
  dims.forEach((d, i) => {
    const L = dimLines(d, k), e = isEstimate(d.basis), own = d.mine != null, color = own ? 'mine' : e ? 'est' : 'dim', on = own && (sel.has(`mine:${d.mine}`) || sel.has(d.mine));
    const who = {layer: d.layer, id: null, dim: i, mine: d.mine};
    marks.push({k: 'path', d: [{pts: L.lines[0]}], stroke: color, width: px(PENS.dim) * (on ? 4 : own ? 2 : 1.4), dash: e ? EST : null, ...who});
    if (L.lines.length > 1) marks.push({k: 'path', d: L.lines.slice(1).map(pts => ({pts})), stroke: color, width: px(PENS.dim) * 0.8, ...who});
    marks.push({k: 'path', d: L.ticks.map(pts => ({pts})), stroke: color, width: px(PENS.object) * 1.5, ...who});
    texts.push({k: 'text', at: L.text.at, angle: L.text.angle, anchor: L.text.anchor, text: d.text, size: TYPE.dim, bold: on, color, halo: 'paper', ...who});
  });
  // ---- names, areas, tags, notes
  for (const b of layoutText(drawing, {layers, pxPerIn: k, dims}).blocks) {
    if (b.tag) {
      const w = b.box.w / 2 - 2 / k, h = b.box.h / 2 - 1 / k, c = h * 0.45, at = (x, y) => [b.at[0] + x, b.at[1] + y];
      marks.push({k: 'path', d: [{close: true, pts: [at(-w + c, -h), at(w - c, -h), at(w, -h + c), at(w, h - c), at(w - c, h), at(-w + c, h), at(-w, h - c), at(-w, -h + c)]}], fill: 'paper', stroke: b.change === 'new' ? 'new' : 'ink', width: px(PENS.symbol), layer: b.layer, id: b.id});
    }
    for (const l of b.lines) texts.push({k: 'text', at: [b.at[0], b.at[1] + l.dy / k], angle: 0, anchor: 'middle', text: l.text, size: l.size, bold: l.bold, color: isEstimate(l.basis) && l.layer !== 'names' ? 'est' : 'ink', halo: b.tag ? null : 'room', layer: l.layer, id: l.id});
  }
  return [...marks, ...texts];
}

// ---------------------------------------------------------------- marks -> SVG
const pathD = d => d.map(s => {
  if (s.arc) {
    const {c, r, a0, a1} = s.arc, at = a => `${num(c[0] + r * Math.cos(a * Math.PI / 180))} ${num(c[1] + r * Math.sin(a * Math.PI / 180))}`;
    return a1 - a0 >= 359.99 ? `M${at(0)}A${num(r)} ${num(r)} 0 1 1 ${at(180)}A${num(r)} ${num(r)} 0 1 1 ${at(360)}Z` : `M${at(a0)}A${num(r)} ${num(r)} 0 ${a1 - a0 > 180 ? 1 : 0} 1 ${at(a1)}`;
  }
  return `M${s.pts.map(p => `${num(p[0])} ${num(p[1])}`).join('L')}${s.close ? 'Z' : ''}`;
}).join('');

// k: px in one unit of these coordinates. Written inside a group that has v up.
export function svgMarks(marks, k, theme = 'screen', ids = true) {
  const col = c => Object.hasOwn(COLORS, c) ? COLORS[c][theme === 'print' ? 1 : 0] : 'none', out = []; let open = null;   // only our own colours: a name out of a data file never reaches the markup
  for (const m of marks) {
    if (ids && (m.layer || null) !== open) { if (open) out.push('</g>'); open = m.layer || null; if (open) out.push(`<g data-layer="${esc(open)}">`); }
    const who = !ids ? '' : (m.id != null ? ` data-id="${esc(m.id)}"` : '') + (m.dim != null ? ` data-dim="${m.dim}"` : '') + (m.mine != null ? ` data-mine="${m.mine}"` : '');
    if (m.k === 'path') {
      out.push(`<path${who} d="${pathD(m.d)}" fill="${m.fill ? col(m.fill) : 'none'}"${m.stroke ? ` stroke="${col(m.stroke)}" stroke-width="${num4(m.width / k)}"` : ''}${m.dash ? ` stroke-dasharray="${m.dash.map(v => num4(v / k)).join(' ')}"` : ''}${m.round ? ' stroke-linecap="round"' : ''}/>`);
    } else if (m.k === 'text') {
      const s = m.size / k;
      out.push(`<text${who} transform="translate(${num(m.at[0])} ${num(m.at[1])}) scale(1 -1)${m.angle ? ` rotate(${num(-m.angle)})` : ''}" font-size="${num4(s)}"${m.bold ? ' font-weight="700"' : ''}${m.anchor && m.anchor !== 'start' ? ` text-anchor="${esc(m.anchor)}"` : ''} fill="${col(m.color)}"${m.halo ? ` stroke="${col(m.halo)}" stroke-width="${num4(3 / k)}" paint-order="stroke"` : ''}>${esc(m.text)}</text>`);
    } else if (m.k === 'group') {
      const c = `dg-clip-${m.name || 'a'}`, [x0, y0, x1, y1] = m.clip;
      out.push(`<clipPath id="${c}"><rect x="${num(x0)}" y="${num(y0)}" width="${num(x1 - x0)}" height="${num(y1 - y0)}"/></clipPath><g clip-path="url(#${c})"><g transform="matrix(${m.s} 0 0 ${m.s} ${num(m.tx)} ${num(m.ty)})">${svgMarks(m.marks, k * m.s, theme, true)}</g></g>`);
    } else if (m.k === 'link') {
      const [x0, y0, x1, y1] = m.box;
      out.push(`<a href="${esc(m.url)}"><rect x="${num(x0)}" y="${num(y0)}" width="${num(x1 - x0)}" height="${num(y1 - y0)}" fill="#fff" fill-opacity="0"/></a>`);
    }
  }
  if (open) out.push('</g>');
  return out.join('');
}
const num4 = v => String(Math.round(v * 1e4) / 1e4);

// view: the window to show, in the drawing's inches; the svg is that many inches times pxPerIn wide.
export function toSVG(drawing, {layers, pxPerIn, dims = [], theme = 'screen', selected = [], view, ids = true}) {
  const [u0, v0, u1, v1] = view || drawing.bounds, w = u1 - u0, h = v1 - v0;
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${num(u0)} ${num(-v1)} ${num(w)} ${num(h)}" width="${num(w * pxPerIn)}" height="${num(h * pxPerIn)}" font-family="${FONT}" stroke-linejoin="round">`
    + `<g transform="scale(1 -1)">${svgMarks(paint(drawing, {layers, pxPerIn, dims, selected}), pxPerIn, theme, ids)}</g></svg>`;
}

// ---------------------------------------------------------------- legend
export function legend(drawing, {layers}) {
  const on = {poche: new Set(), measured: new Set(), estimated: new Set(), overhead: new Set(), new: new Set(), gone: new Set()};
  visible(drawing, layers).forEach((p, i) => {
    const id = p.id ?? `#${i}`;
    if (p.t === 'text') return;
    if (p.t === 'fill' && p.fill === 'poche' && !p.change) on.poche.add(id);
    if (p.dash === 'overhead') on.overhead.add(id);
    if (p.change) on[p.change].add(id);
    on[isEstimate(p.basis) ? 'estimated' : 'measured'].add(id);
  });
  const text = {poche: 'Cut through', measured: 'Measured, or from a drawing', estimated: `Estimated: dashed, number with \u00b1`, overhead: 'Overhead', new: 'New', gone: 'To be removed'};
  return Object.entries(on).filter(([, s]) => s.size).map(([swatch, s]) => ({swatch, text: text[swatch], count: s.size}));
}
// How many things the "Estimated parts" switch is hiding: the footer says so.
export const leftOut = (drawing, layers) => layers.has('estimated') ? 0 : new Set(drawing.prims.filter(p => p.t !== 'text' && layers.has(p.layer) && !shown(layers, p.basis)).map(p => p.id)).size;

// ---------------------------------------------------------------- scale
// The room on a sheet for a drawing, in px: export.js puts the title block in the strip left over.
export const MARGIN = 0.4 * 96, STRIP = 1.12 * 96;
// `more` is what the strip needs beyond that, for a drawing with a lot of notes.
export function sheetSize(paper, portrait, more = 0) { const [w, h] = portrait ? [paper.h, paper.w] : [paper.w, paper.h]; return {w: w * 96, h: h * 96, area: [MARGIN, MARGIN + STRIP + more, w * 96 - MARGIN, h * 96 - MARGIN]}; }
export const pxPerInAt = scale => scale.k / 12 * 96;
// bounds: [u0, v0, u1, v1], or a function (pxPerIn) => bounds, since dimensions take more room the smaller the scale
export function pickScale(bounds, paper, {portrait = false, more = 0} = {}) {
  const [x0, y0, x1, y1] = sheetSize(paper, portrait, more).area;
  for (const scale of [...SCALES].reverse()) {
    const k = pxPerInAt(scale), b = typeof bounds === 'function' ? bounds(k) : bounds;
    if ((b[2] - b[0]) * k <= x1 - x0 + 0.01 && (b[3] - b[1]) * k <= y1 - y0 + 0.01) return {scale, fits: true};
  }
  return {scale: SCALES[0], fits: false};
}
