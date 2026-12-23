// export.js: a Drawing as a file someone can print, send or open in CAD. SVG, PDF and DXF are plain
// text and bytes, made in node or a browser; PNG needs a canvas.
//
//   o: {layers, mine, paper: 'letter', portrait, scale: 'fit' | SCALES id, title, by, date, url,
//       model: {id, title, up_bearing?} (the Model itself will do), den}
//
// `portrait` left out picks whichever way gives the bigger scale. A scale that doesn't fit the paper
// is kept: the PDF runs to several sheets that overlap by half an inch (SHEETS at most), the SVG and PNG get a bigger page.
// Every sheet has the scale, a bar to check the print with, what is measured and what is estimated,
// and the DISCLAIMER. The PDF tells the reader not to shrink it to fit.
import {DISCLAIMER, FLAT, LAYERS, PAPERS, SCALES, defaultLayers, isEstimate} from './contract.js';
import {TYPE, dimLines, feet, layoutDims, layoutText, levelMarks, textWidth, visible} from './dims.js';
import {COLORS, FONT, MARGIN, STRIP, joinLines, leftOut, legend, paint, pickScale, pxPerInAt, sheetSize, svgMarks} from './svg.js';

export const SHEETS = 40;                             // the most one drawing may take: more is a mistake, and making them would hang the page
const M = MARGIN, OVERLAP = 48;                       // px: tiled sheets share half an inch
const opts = (d, o = {}) => ({...o, layers: o.layers instanceof Set ? o.layers : o.layers ? new Set(o.layers) : defaultLayers(d.view?.kind, d.view?.detail), paper: PAPERS[o.paper] ? o.paper : 'letter', scale: o.scale || 'fit', model: o.model || {}});

// What will come out, before making it: {scale, portrait, fits, cols, rows, pxPerIn, dims, bounds, dropped}
export function pagePlan(drawing, options) {
  const o = opts(drawing, options), paper = PAPERS[o.paper], lay = k => layoutDims(drawing, {layers: o.layers, mine: o.mine, den: o.den, pxPerIn: k});
  const seen = new Map(), at = k => { if (!seen.has(k)) seen.set(k, lay(k)); return seen.get(k); };
  const b0 = drawing.bounds, ways = o.portrait == null ? [false, true] : [!!o.portrait], fixed = SCALES.find(s => s.id === o.scale);
  const tries = ways.map(portrait => {
    const more = moreStrip(drawing, o, (portrait ? paper.h : paper.w) * 96), [x0, y0, x1, y1] = sheetSize(paper, portrait, more).area, w = x1 - x0, h = y1 - y0;
    // the building alone is cheap to test, so only the scales it fits at get their dimensions laid out
    const {scale, fits} = fixed ? {scale: fixed} : pickScale(k => (b0[2] - b0[0]) * k > w || (b0[3] - b0[1]) * k > h ? b0 : at(k).bounds, paper, {portrait, more});
    const k = pxPerInAt(scale), got = at(k), bw = (got.bounds[2] - got.bounds[0]) * k, bh = (got.bounds[3] - got.bounds[1]) * k;
    const n = (len, room) => len <= room + 0.01 ? 1 : 1 + Math.ceil((len - room) / (room - OVERLAP) - 1e-6), cols = n(bw, w), rows = n(bh, h);
    return {scale, portrait, more, fits: fits ?? cols * rows === 1, cols, rows, pxPerIn: k, ...got};
  });
  return tries.reduce((a, b) => b.scale.k > a.scale.k || (b.scale.k === a.scale.k && b.cols * b.rows < a.cols * a.rows) ? b : a);
}

// ---------------------------------------------------------------- the title block
const line = (pts, width = 0.6, stroke = 'ink') => ({k: 'path', d: [{pts}], stroke, width});
const words = (x, y, text, size, more = {}) => ({k: 'text', at: [x, y], angle: 0, anchor: 'start', text, size, color: 'ink', ...more});
function clip(text, size, max, bold) { let t = String(text); if (textWidth(t, size, bold) <= max) return t; while (t && textWidth(t + '\u2026', size, bold) > max) t = t.slice(0, -1); return t.trimEnd() + '\u2026'; }
function wrap(text, size, max, rows) {
  const out = [''];
  for (const w of text.split(/\s+/)) { const t = out[out.length - 1] ? `${out[out.length - 1]} ${w}` : w; if (textWidth(t, size) <= max) out[out.length - 1] = t; else out.push(w); }
  return out.length <= rows ? out : [...out.slice(0, rows - 1), clip(out.slice(rows - 1).join(' '), size, max)];
}
// Compass bearing of "up the page", or null. The model's up_bearing is for +y; page.up says which way the page runs.
function north(drawing, model) {
  const b = model.up_bearing ?? model.json?.frame?.up_bearing ?? model.frame?.up_bearing;
  if (!Number.isFinite(b) || !FLAT.includes(drawing.view?.kind)) return null;
  const [x, y] = drawing.page?.up || [0, 1];
  return b + Math.atan2(x, y) * 180 / Math.PI;
}
const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };

// What the drawing says about itself: what is missing, how good it is, what not to use it for. A warning cut off
// at an ellipsis is no warning, so the strip grows to hold every line, and the DXF carries them all.
const notesOf = (drawing, o, dropped) => {
  const hid = leftOut(drawing, o.layers);
  return [dropped ? `${dropped} ${dropped === 1 ? 'dimension has' : 'dimensions have'} no room at this scale.` : '', hid ? `${hid} estimated ${hid === 1 ? 'part is' : 'parts are'} hidden.` : '', ...(drawing.notes || [])].filter(Boolean).map(t => /[.!?]$/.test(t) ? t : `${t}.`);
};
const NOTE = 8, NOTE_LINE = 10, NOTE_ROWS = 2, NOTE_MOST = 26;    // px, and lines: the strip has room for 2, and half a letter sheet is the most it takes
const noteLines = (drawing, o, dropped, W) => { const t = notesOf(drawing, o, dropped).join(' '); return t ? wrap(t, NOTE, W - 2 * M, NOTE_MOST) : []; };
const moreStrip = (drawing, o, W) => Math.max(0, noteLines(drawing, o, 999, W).length - NOTE_ROWS) * NOTE_LINE;   // 999: room for the line about dropped dimensions, before anyone knows

function titleBlock(drawing, o, plan, W, sheet) {
  const out = [], Y = M + STRIP + plan.more - 12, wide = W - 2 * M, c1 = wide * 0.4, x2 = M + c1 + 12, c2 = 190, x3 = x2 + c2 + 16, c3 = W - M - x3;
  out.push(line([[M, Y], [W - M, Y]], 1));
  // what it is
  const t = o.title || drawing.title, sub = [o.title ? drawing.title : '', drawing.subtitle, sheet].filter(Boolean).join('. ');
  let size = 15; while (size > 11 && textWidth(t, size, true) > c1) size--;
  out.push(words(M, Y - 13, clip(o.model.title || '', 9, c1), 9, {color: 'est'}), words(M, Y - 30, clip(t, size, c1, true), size, {bold: true}),
    words(M, Y - 43, clip(sub, 9, c1), 9), words(M, Y - 55, clip([o.by, o.date || today()].filter(Boolean).join(', '), 9, c1), 9));
  // the scale, and a bar to check the print against
  const ft = 12 * plan.pxPerIn, bearing = north(drawing, o.model), room = bearing == null ? c2 : c2 - 44, len = [...[1, 2, 4, 8, 12, 16, 20, 40, 60, 80, 160]].reverse().find(n => n * ft <= room - 22) || 1, y = Y - 30;
  out.push(words(x2, Y - 13, `Scale ${plan.scale.name}`, 10, {bold: true}));
  for (let i = 0; i < 4; i++) out.push({k: 'path', d: [{close: true, pts: [[0, 0], [1, 0], [1, 1], [0, 1]].map(([p, q]) => [x2 + (i + p) * len * ft / 4, y + q * 5])}], fill: i % 2 ? 'paper' : 'ink', stroke: 'ink', width: 0.5});
  for (const f of [0, 0.5, 1]) if (f !== 0.5 || len * ft > 60) out.push(words(x2 + f * len * ft, y - 10, f ? feet(len * f * 12).replace('-0"', '') : '0', 8, {anchor: f ? 'middle' : 'start'}));
  out.push(words(x2, Y - 55, `Printed at 100%, the bar is ${feet(len * ft / 96)} long`, 8, {color: 'est'}));
  if (bearing != null) {
    const c = [x2 + c2 - 18, Y - 26], a = (90 + bearing) * Math.PI / 180, at = (r, da) => [c[0] + r * Math.cos(a + da), c[1] + r * Math.sin(a + da)];   // north is `bearing` to the left of up
    out.push({k: 'path', d: [{arc: {c, r: 13, a0: 0, a1: 360}}], stroke: 'ink', width: 0.6}, {k: 'path', d: [{close: true, pts: [at(13, 0), at(9, 2.6), at(3, Math.PI), at(9, -2.6)]}], fill: 'ink', stroke: 'ink', width: 0.3});
    const n = at(19.5, 0); out.push(words(n[0], n[1] - 3.2, 'N', 9, {anchor: 'middle', bold: true}));
  }
  // what the lines mean
  const key = legend(drawing, {layers: o.layers}), two = c3 > 300, cw = two ? c3 / 2 : c3;
  key.slice(0, two ? 8 : 5).forEach((l, i) => {
    const x = x3 + (two ? Math.floor(i / 4) * cw : 0), yy = Y - 12 - (two ? i % 4 : i) * 11.5, bar = [[x, yy + 3], [x + 20, yy + 3]];
    if (l.swatch === 'poche') out.push({k: 'path', d: [{close: true, pts: [[x, yy], [x + 20, yy], [x + 20, yy + 6], [x, yy + 6]]}], fill: 'poche', stroke: 'poche', width: 0.4});
    else out.push({...line(bar, l.swatch === 'overhead' ? 0.6 : 1.05, {estimated: 'est', new: 'new', gone: 'gone'}[l.swatch] || 'ink'), dash: {estimated: [3.5, 2.5], overhead: [8, 3], gone: [0.1, 2.6]}[l.swatch], round: l.swatch === 'gone' || undefined});
    out.push(words(x + 26, yy, clip(l.text, 8.5, cw - 28), 8.5));
  });
  // what is missing, and what this is not
  noteLines(drawing, o, plan.dropped, W).forEach((l, i) => out.push(words(M, Y - 69 - i * NOTE_LINE, l, NOTE, {color: 'est'})));
  out.push(words(M, M, DISCLAIMER, 8));
  const url = /^https?:\/\//i.test(o.url || '') ? o.url : null, left = wide - textWidth(DISCLAIMER, 8) - 16;
  if (url && left > 60) { const s = clip(url.replace(/^https?:\/\/(www\.)?/i, ''), 8, left), w = textWidth(s, 8); out.push(words(W - M, M, s, 8, {anchor: 'end', color: 'mine'}), {k: 'link', url, box: [W - M - w, M - 2, W - M, M + 8]}); }
  return out;
}

// A drawing on paper: [{w, h, marks}], one a sheet, px with v up from the bottom left.
let clips = 0;
function sheets(drawing, options, onePage) {
  const o = opts(drawing, options), p = pagePlan(drawing, o), k = p.pxPerIn, [u0, v0, u1, v1] = p.bounds, bw = (u1 - u0) * k, bh = (v1 - v0) * k;
  let {w: W, h: H, area} = sheetSize(PAPERS[o.paper], p.portrait, p.more), {cols, rows} = p;
  if (onePage && cols * rows > 1) { W = Math.max(W, bw + 2 * M); H = Math.max(H, bh + 2 * M + STRIP + p.more); area = [M, M + STRIP + p.more, W - M, H - M]; cols = rows = 1; }
  if (cols * rows > SHEETS) throw new Error(`at ${p.scale.name} it needs ${(cols * rows).toLocaleString('en-US')} sheets and ${SHEETS} is the most. Pick a smaller scale or bigger paper`);
  const [x0, y0, x1, y1] = area, aw = x1 - x0, ah = y1 - y0, marks = paint(drawing, {layers: o.layers, pxPerIn: k, dims: p.dims}), out = [];
  for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) {
    const tx = cols === 1 ? x0 + (aw - bw) / 2 - u0 * k : x0 - u0 * k - c * (aw - OVERLAP), ty = rows === 1 ? y0 + (ah - bh) / 2 - v0 * k : y1 - v1 * k + r * (ah - OVERLAP);
    const sheet = cols * rows > 1 ? `Sheet ${r * cols + c + 1} of ${cols * rows}, ${'ABCDEFGHIJKLMNOPQRSTUVWXYZ'[r % 26]}${c + 1}` : '', all = [{k: 'group', name: `s${++clips}`, s: k, tx, ty, clip: area, marks}];
    if (sheet) {      // where the next sheet laps over this one
      const cross = (x, y) => ({k: 'path', d: [{pts: [[x - 6, y], [x + 6, y]]}, {pts: [[x, y - 6], [x, y + 6]]}], stroke: 'est', width: 0.5});
      const xs = [c ? x0 + OVERLAP / 2 : null, c < cols - 1 ? x1 - OVERLAP / 2 : null].filter(v => v != null), ys = [r ? y1 - OVERLAP / 2 : null, r < rows - 1 ? y0 + OVERLAP / 2 : null].filter(v => v != null);
      for (const x of xs) for (const y of ys.length ? ys : [y0 + 12, y1 - 12]) all.push(cross(x, y));
      if (!xs.length) for (const y of ys) all.push(cross(x0 + 12, y), cross(x1 - 12, y));
    }
    out.push({w: W, h: H, marks: [...all, ...titleBlock(drawing, o, p, W, sheet)]});
  }
  return out;
}

// ---------------------------------------------------------------- SVG and PNG
export function exportSVG(drawing, o) {
  clips = 0;
  const [s] = sheets(drawing, o, true), n = v => +v.toFixed(3);
  return `<?xml version="1.0" encoding="UTF-8"?>\n<svg xmlns="http://www.w3.org/2000/svg" width="${n(s.w / 96)}in" height="${n(s.h / 96)}in" viewBox="0 0 ${n(s.w)} ${n(s.h)}" font-family="${FONT}" stroke-linejoin="round">`
    + `<rect width="${n(s.w)}" height="${n(s.h)}" fill="#ffffff"/><g transform="matrix(1 0 0 -1 0 ${n(s.h)})">${svgMarks(s.marks, 1, 'print')}</g></svg>\n`;
}

let crcTable;
function crc(bytes) {
  crcTable ||= Uint32Array.from({length: 256}, (_, n) => { for (let i = 0; i < 8; i++) n = n & 1 ? 0xedb88320 ^ (n >>> 1) : n >>> 1; return n >>> 0; });
  let c = 0xffffffff; for (const b of bytes) c = crcTable[(c ^ b) & 255] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}
// A canvas writes no size into its PNG. This adds it, so the picture prints at the drawing's scale.
export function pngWithDpi(png, dpi) {
  const at = 33, ppm = Math.round(dpi / 0.0254), chunk = new Uint8Array(21), v = new DataView(chunk.buffer);   // after the signature (8) and IHDR (25)
  v.setUint32(0, 9); chunk.set([112, 72, 89, 115], 4); v.setUint32(8, ppm); v.setUint32(12, ppm); chunk[16] = 1; v.setUint32(17, crc(chunk.subarray(4, 17)));
  const out = new Uint8Array(png.length + 21); out.set(png.subarray(0, at)); out.set(chunk, at); out.set(png.subarray(at), at + 21);
  return out;
}
export async function exportPNG(drawing, o) {
  const svg = exportSVG(drawing, o), [, w, h] = /viewBox="0 0 ([\d.]+) ([\d.]+)"/.exec(svg).map(Number);
  const img = new Image();
  await new Promise((ok, no) => { img.onload = ok; img.onerror = () => no(new Error('The picture could not be made.')); img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`; });
  for (let dpi = 200; dpi >= 40; dpi *= 0.7) {      // 200 dpi; a phone that has no canvas that big hands back a blank one, so look and go smaller
    const c = document.createElement('canvas'); c.width = Math.round(w / 96 * dpi); c.height = Math.round(h / 96 * dpi);
    const g = c.getContext('2d');
    if (!g) continue;
    g.fillStyle = '#ffffff'; g.fillRect(0, 0, c.width, c.height); g.drawImage(img, 0, 0, c.width, c.height);
    let ok = false; try { ok = g.getImageData(c.width - 1, c.height - 1, 1, 1).data[3] === 255; } catch { /* too big */ }
    const blob = ok && await new Promise(r => c.toBlob(r, 'image/png'));
    c.width = c.height = 0;                          // give the memory back now: iOS keeps count
    if (blob) return new Blob([pngWithDpi(new Uint8Array(await blob.arrayBuffer()), dpi)], {type: 'image/png'});
  }
  throw new Error('This device could not make a picture that big. Try a smaller paper, or the PDF.');
}

// ---------------------------------------------------------------- PDF
// WinAnsi, the encoding the built-in Helvetica has. What it hasn't got loses its accent, or becomes "?".
const WIN = {'\u20ac': 128, '\u201a': 130, '\u0192': 131, '\u201e': 132, '\u2026': 133, '\u2020': 134, '\u2021': 135, '\u02c6': 136, '\u2030': 137, '\u0160': 138, '\u2039': 139, '\u0152': 140, '\u017d': 142, '\u2018': 145, '\u2019': 146, '\u201c': 147, '\u201d': 148, '\u2022': 149, '\u2013': 150, '\u2014': 151, '\u02dc': 152, '\u2122': 153, '\u0161': 154, '\u203a': 155, '\u0153': 156, '\u017e': 158, '\u0178': 159, '\u2032': 39, '\u2033': 34, '\u2212': 45};
const LOOSE = {'\u0141': 'L', '\u0142': 'l', '\u0110': 'D', '\u0111': 'd', '\u0131': 'i'};
export function winAnsi(text) {
  const out = [];
  for (const c of String(text).normalize('NFC')) {
    const n = c.codePointAt(0);
    if ((n >= 32 && n < 127) || (n >= 160 && n < 256)) out.push(n);
    else if (WIN[c]) out.push(WIN[c]);
    else { const b = (LOOSE[c] || c.normalize('NFD')[0]).charCodeAt(0); out.push(b >= 32 && b < 127 ? b : n < 32 ? 32 : 63); }
  }
  return out;
}
const pdfText = s => `(${winAnsi(s).map(b => b === 40 || b === 41 || b === 92 ? `\\${String.fromCharCode(b)}` : b < 127 ? String.fromCharCode(b) : `\\${b.toString(8).padStart(3, '0')}`).join('')})`;
const utf16 = s => `<FEFF${[...Array(s.length)].map((_, i) => s.charCodeAt(i).toString(16).padStart(4, '0')).join('').toUpperCase()}>`;
const n3 = v => { const r = Math.round(v * 1000) / 1000; return Object.is(r, -0) ? '0' : String(r); };
const rgb = c => { const h = (Object.hasOwn(COLORS, c) ? COLORS[c] : COLORS.paper)[1]; return [1, 3, 5].map(i => n3(parseInt(h.slice(i, i + 2), 16) / 255)).join(' '); };

function pdfMarks(marks, T, links, out = []) {       // T: {s, tx, ty} from the marks' units to points; widths are px, 3/4 of a point
  const X = p => `${n3(p[0] * T.s + T.tx)} ${n3(p[1] * T.s + T.ty)}`, pt = 0.75;
  for (const m of marks) {
    if (m.k === 'path') {
      const d = [];
      for (const s of m.d) {
        if (s.arc) {
          const {c, r, a0, a1} = s.arc, n = Math.max(1, Math.ceil((a1 - a0) / 90 - 1e-9)), da = (a1 - a0) / n * Math.PI / 180, q = 4 / 3 * Math.tan(da / 4) * r;
          for (let i = 0; i < n; i++) {
            const p = a0 * Math.PI / 180 + i * da, e = p + da, A = [c[0] + r * Math.cos(p), c[1] + r * Math.sin(p)], B = [c[0] + r * Math.cos(e), c[1] + r * Math.sin(e)];
            if (!i) d.push(`${X(A)} m`);
            d.push(`${X([A[0] - q * Math.sin(p), A[1] + q * Math.cos(p)])} ${X([B[0] + q * Math.sin(e), B[1] - q * Math.cos(e)])} ${X(B)} c`);
          }
        } else { s.pts.forEach((p, i) => d.push(`${X(p)} ${i ? 'l' : 'm'}`)); if (s.close) d.push('h'); }
      }
      if (m.fill) out.push(`${rgb(m.fill)} rg`);
      if (m.stroke) out.push(`${rgb(m.stroke)} RG ${n3(m.width * pt)} w ${m.round ? 1 : 0} J [${(m.dash || []).map(v => n3(v * pt)).join(' ')}] 0 d`);
      out.push(d.join('\n'), m.fill && m.stroke ? 'B' : m.fill ? 'f' : 'S');
    } else if (m.k === 'text') {
      const a = m.angle * Math.PI / 180, c = Math.cos(a), s = Math.sin(a), size = m.size * pt, w = textWidth(m.text, size, m.bold), back = m.anchor === 'middle' ? w / 2 : m.anchor === 'end' ? w : 0;
      const x = m.at[0] * T.s + T.tx - c * back, y = m.at[1] * T.s + T.ty - s * back;
      if (m.halo) { const q = [[-1, -0.8], [w + 1, -0.8], [w + 1, size * 0.76], [-1, size * 0.76]].map(([p, r]) => `${n3(x + p * c - r * s)} ${n3(y + p * s + r * c)}`); out.push(`${rgb(m.halo)} rg ${q[0]} m ${q[1]} l ${q[2]} l ${q[3]} l h f`); }
      out.push(`BT ${rgb(m.color)} rg /${m.bold ? 'F2' : 'F1'} ${n3(size)} Tf ${n3(c)} ${n3(s)} ${n3(-s)} ${n3(c)} ${n3(x)} ${n3(y)} Tm ${pdfText(m.text)} Tj ET`);
    } else if (m.k === 'group') {
      const [x0, y0, x1, y1] = m.clip;
      out.push(`q ${n3(x0 * pt)} ${n3(y0 * pt)} ${n3((x1 - x0) * pt)} ${n3((y1 - y0) * pt)} re W n`);
      pdfMarks(m.marks, {s: m.s * T.s, tx: m.tx * T.s + T.tx, ty: m.ty * T.s + T.ty}, links, out);      // into the same list: a big drawing is too many lines to pass as arguments
      out.push('Q');
    } else if (m.k === 'link') links.push(`<< /Type /Annot /Subtype /Link /Border [0 0 0] /Rect [${m.box.map(v => n3(v * pt)).join(' ')}] /A << /S /URI /URI ${pdfText(encodeURI(decodeURI2(m.url)))} >> >>`);
  }
  return out;
}
const decodeURI2 = u => { try { return decodeURI(u); } catch { return u; } };

export function exportPDF(drawing, o = {}) {
  const list = Array.isArray(drawing) ? drawing : [drawing], pages = list.flatMap(d => sheets(d, o)), objs = [], add = s => objs.push(s);
  const title = o.title || [o.model?.title, list[0].title].filter(Boolean).join(', '), first = 6;
  add('<< /Type /Catalog /Pages 2 0 R /ViewerPreferences << /PrintScaling /None /DisplayDocTitle true >> >>');
  add(`<< /Type /Pages /Count ${pages.length} /Kids [${pages.map((_, i) => `${first + i * 2} 0 R`).join(' ')}] >>`);
  add('<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>');
  add('<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>');
  add(`<< /Title ${utf16(title)} /Subject ${pdfText(DISCLAIMER)} >>`);
  pages.forEach((p, i) => {
    const links = [], body = `0 j\n${pdfMarks(p.marks, {s: 0.75, tx: 0, ty: 0}, links).join('\n')}`;
    add(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${n3(p.w * 0.75)} ${n3(p.h * 0.75)}] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents ${first + i * 2 + 1} 0 R${links.length ? ` /Annots [${links.join(' ')}]` : ''} >>`);
    add(`<< /Length ${body.length} >>\nstream\n${body}\nendstream`);
  });
  let text = '%PDF-1.4\n%\u00e2\u00e3\u00cf\u00d3\n';
  const at = objs.map((s, i) => { const p = text.length; text += `${i + 1} 0 obj\n${s}\nendobj\n`; return p; }), start = text.length;
  text += `xref\n0 ${objs.length + 1}\n0000000000 65535 f \n${at.map(p => `${String(p).padStart(10, '0')} 00000 n \n`).join('')}trailer\n<< /Size ${objs.length + 1} /Root 1 0 R /Info 5 0 R >>\nstartxref\n${start}\n%%EOF\n`;
  return Uint8Array.from(text, c => c.charCodeAt(0));      // all of it is Latin-1 by now
}

// ---------------------------------------------------------------- DXF
// R12 text, which everything opens. One unit is one inch, the page's u and v: a plan is in the model's
// own x and y (turned by frame.turn), a section's v is the model's z. No title block; two lines of text say what it is.
export function exportDXF(drawing, options) {
  const o = opts(drawing, options), plan = pagePlan(drawing, o), k = plan.pxPerIn, out = [], used = new Map(), n = v => { const r = Math.round(v * 1e4) / 1e4; return Number.isInteger(r) ? `${r === 0 ? 0 : r}.0` : String(r); };
  const w = (...a) => { for (let i = 0; i < a.length; i += 2) out.push(a[i], a[i + 1]); };
  const ascii = s => String(s).replace(/[\r\n]+/g, ' ').replace(/[^\x20-\x7e]/gu, c => c === '\u00b1' ? '%%p' : [...Array(c.length)].map((_, i) => `\\U+${c.charCodeAt(i).toString(16).toUpperCase().padStart(4, '0')}`).join(''));
  const layer = (id, basis, change) => {
    const est = isEstimate(basis), name = id.toUpperCase() + (change ? `-${change.toUpperCase()}` : '') + (est ? '-EST' : '');
    if (!used.has(name)) used.set(name, {color: change === 'gone' ? 1 : change === 'new' ? 30 : est ? 8 : id.startsWith('dims-') ? 3 : 7, type: change === 'gone' ? 'DOT' : est ? 'DASHED' : 'CONTINUOUS'});
    return name;
  };
  const poly = (on, pts, close, type) => {
    const lt = type ? [6, type] : [];
    if (pts.length === 2 && !close) return w(0, 'LINE', 8, on, ...lt, 10, n(pts[0][0]), 20, n(pts[0][1]), 30, '0.0', 11, n(pts[1][0]), 21, n(pts[1][1]), 31, '0.0');
    w(0, 'POLYLINE', 8, on, ...lt, 66, 1, 10, '0.0', 20, '0.0', 30, '0.0', 70, (close ? 1 : 0) + 128);
    for (const p of pts) w(0, 'VERTEX', 8, on, 10, n(p[0]), 20, n(p[1]), 30, '0.0');
    w(0, 'SEQEND', 8, on);
  };
  const text = (on, at, s, px, angle = 0, anchor = 'middle') => w(0, 'TEXT', 8, on, 6, 'CONTINUOUS', 10, n(at[0]), 20, n(at[1]), 30, '0.0', 40, n(px * 0.72 / k), 1, ascii(s), ...(angle ? [50, n(angle)] : []), 7, 'STANDARD', 72, {start: 0, middle: 1, end: 2}[anchor], 11, n(at[0]), 21, n(at[1]), 31, '0.0');

  const prims = visible(drawing, o.layers), outlined = new Set(prims.filter(p => p.t === 'line' && p.w === 'cut').map(p => p.id));
  for (const p of prims) if (p.t === 'fill' && p.fill !== 'room' && !outlined.has(p.id)) for (const l of p.loops) poly(layer(p.layer, p.basis, p.change), l, true);
  for (const r of joinLines(prims.filter(p => p.t === 'line' || p.t === 'arc'))) {
    const on = layer(r.layer, r.basis, r.change);
    for (const s of r.d) {
      if (!s.arc) poly(on, s.pts, s.close, r.dash === 'overhead' ? 'OVERHEAD' : r.dash === 'centre' ? 'CENTER' : null);
      else if (s.arc.a1 - s.arc.a0 >= 359.99) w(0, 'CIRCLE', 8, on, 10, n(s.arc.c[0]), 20, n(s.arc.c[1]), 30, '0.0', 40, n(s.arc.r));
      else w(0, 'ARC', 8, on, 10, n(s.arc.c[0]), 20, n(s.arc.c[1]), 30, '0.0', 40, n(s.arc.r), 50, n(((s.arc.a0 % 360) + 360) % 360), 51, n(((s.arc.a1 % 360) + 360) % 360));
    }
  }
  for (const d of plan.dims) { const L = dimLines(d, k), on = layer(d.layer, d.basis); for (const l of [...L.lines, ...L.ticks]) poly(on, l, false); text(on, L.text.at, d.text, TYPE.dim, L.text.angle); }
  for (const l of levelMarks(drawing, o.layers, k, plan.dims)) { const on = layer('dims-heights', l.basis); poly(on, l.line, false); text(on, l.at, l.text, l.size, 0, l.anchor); }
  for (const b of layoutText(drawing, {layers: o.layers, pxPerIn: k, dims: plan.dims}).blocks) for (const l of b.lines) text(layer(l.layer, l.layer === 'names' ? 'measured' : l.basis), [b.at[0], b.at[1] + l.dy / k], l.text, l.size);
  used.set('NOTES', {color: 7, type: 'CONTINUOUS'});
  const [u0, v0, u1, v1] = plan.bounds, foot = [[o.model.title, o.title, drawing.title, drawing.subtitle, o.by, o.date || today()].filter(Boolean).join('. '), `1 unit = 1 inch. Text sized for ${plan.scale.name}. Layers ending -EST are estimated.`, ...notesOf(drawing, o, plan.dropped).flatMap(t => wrap(t, 9, Math.max((u1 - u0) * k, 480), Infinity)), DISCLAIMER];
  foot.forEach((s, i) => text('NOTES', [u0, v0 - (20 + i * 14) / k], s, 9, 0, 'start'));

  const body = out.splice(0), rank = Object.fromEntries(LAYERS.map((l, i) => [l.id.toUpperCase(), i])), dash = (name, about, px) => w(0, 'LTYPE', 2, name, 70, 0, 3, about, 72, 65, 73, px.length, 40, n(px.reduce((s, v) => s + Math.abs(v), 0) / k), ...px.flatMap(v => [49, n(v / k)]));
  w(0, 'SECTION', 2, 'HEADER', 9, '$ACADVER', 1, 'AC1009', 9, '$INSUNITS', 70, 1, 9, '$MEASUREMENT', 70, 0, 9, '$LUNITS', 70, 4, 9, '$LUPREC', 70, 4, 9, '$LTSCALE', 40, '1.0',
    9, '$EXTMIN', 10, n(u0), 20, n(v0 - (32 + (foot.length - 1) * 14) / k), 30, '0.0', 9, '$EXTMAX', 10, n(u1), 20, n(v1), 30, '0.0', 0, 'ENDSEC');
  w(0, 'SECTION', 2, 'TABLES', 0, 'TABLE', 2, 'LTYPE', 70, 5, 0, 'LTYPE', 2, 'CONTINUOUS', 70, 0, 3, 'Solid line', 72, 65, 73, 0, 40, '0.0');
  dash('DASHED', 'Estimated', [3.5, -2.5]); dash('OVERHEAD', 'Overhead', [8, -3]); dash('CENTER', 'Centre line', [10, -2.5, 2, -2.5]); dash('DOT', 'To be removed', [0, -2.6]);
  w(0, 'ENDTAB', 0, 'TABLE', 2, 'LAYER', 70, used.size + 1, 0, 'LAYER', 2, '0', 70, 0, 62, 7, 6, 'CONTINUOUS');
  for (const [name, l] of [...used].sort((a, b) => (rank[a[0].replace(/(-NEW|-GONE)?(-EST)?$/, '')] ?? 99) - (rank[b[0].replace(/(-NEW|-GONE)?(-EST)?$/, '')] ?? 99))) w(0, 'LAYER', 2, name, 70, 0, 62, l.color, 6, l.type);
  w(0, 'ENDTAB', 0, 'TABLE', 2, 'STYLE', 70, 1, 0, 'STYLE', 2, 'STANDARD', 70, 0, 40, '0.0', 41, '1.0', 50, '0.0', 71, 0, 42, '1.0', 3, 'arial.ttf', 4, '', 0, 'ENDTAB', 0, 'ENDSEC');
  w(0, 'SECTION', 2, 'BLOCKS', 0, 'ENDSEC', 0, 'SECTION', 2, 'ENTITIES');
  const head = out.splice(0);
  w(0, 'ENDSEC', 0, 'EOF');
  return [...head, ...body, ...out].join('\r\n') + '\r\n';
}

// ---------------------------------------------------------------- example-house-kitchen-plan.pdf
const slug = s => String(s ?? '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
export function fileName(drawing, model, ext) {
  const d = Array.isArray(drawing) ? drawing[0] : drawing, kind = {plan: 'plan', ceiling: 'ceiling-plan', section: 'section', wall: 'wall', side: 'side'}[d.view?.kind], t = slug(d.title).slice(0, 60).replace(/-$/, '');
  return [slug(model?.id || model?.title) || 'diagram', t, t.includes(kind?.split('-')[0] || '') ? '' : kind].filter(Boolean).join('-') + `.${String(ext).replace(/^\./, '')}`;
}
