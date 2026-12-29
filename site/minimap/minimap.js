// minimap.js: a small plan of a model that you click to go somewhere. Plain JS and SVG, no
// framework, no three.js: the viewer tells it where the camera is and does the walking.
//
//   import {mountMinimap} from './minimap.js';
//   const map = mountMinimap({
//     data: contract.minimap,      // sheets, outline, rooms, places (docs/minimap.md)
//     variant: 'today',            // which rooms and places exist (a design state, an era); optional
//     pose: () => ({x, y, heading}),   // the camera in map coordinates (x to the right, y up the map,
//                                      //   the data's units), heading in degrees clockwise from +y;
//                                      //   null hides the marker. For `follow` also floor: the height of the
//                                      //   floor you stand on, or null when you aren't on foot
//     go(spot) {},                 // someone picked a spot: put them there (see below)
//     say(text) {},                // optional: a short message for the page's own toast
//     parent: document.body, storageKey: 'minimap',
//     open: true | false,          // on a first visit; left out, it is open except on a phone
//     shrinkOnGo: true,            // on a phone or in a low window the big map folds back to small after a pick
//     follow: false,               // true: turn to your floor when you come onto one (a walk starts, the stairs, the door)
//   });
//   map.tick();                    // every frame (or whenever the camera moved): moves the marker
//   map.setVariant('2020');        // the model changed state
//
// go(spot) gets {x, y, floor, eye, look: [x, y], name, id, kind, sheet, poly}:
//   x, y    where to stand, map coordinates
//   floor   the floor's height there (the data's units, above the model's zero), or null when the
//           map doesn't know it (open ground): find it yourself, e.g. with a ray down
//   eye     eye height above the floor (data.eye)
//   look    a point to face: into the room, across the yard, toward the house
//   name    what was picked ("Kitchen", "Back yard"), or null for open ground
//   poly    the outline of what you stand on (beside a pond, not the pond's), or null: stay inside it if
//           something is in the way at x, y
//
// It returns {el, tick, setVariant, setSheet, sheet, open, close, isOpen, resize, destroy}.
// Everything it draws comes from `data`; nothing here knows about any one house. Styles are in
// minimap.css, themed with --mm-* custom properties. It watches its own size, so a panel that
// narrows it needs no call.

const NS = 'http://www.w3.org/2000/svg';
const EDGE = 0.4;        // stand at least this far inside a room's walls (map units)
const SNAP = 1.5;        // a tap this close to a room (on a wall, in a gap) counts as that room
const BESIDE = 1.2;      // where you stand next to something you can't stand in (water)
const STEP = 0.9;        // feet this near a room's floor are on it: a step down, a sill, the last stairs
const PHONE = '(max-width: 720px), (max-height: 500px) and (pointer: coarse)';   // held either way: the same lines as in minimap.css
const SMALL = '(max-width: 720px), (max-height: 500px)';   // the bigger map covers most of the view, touch screen or not

const svgEl = (tag, attrs = {}, text) => {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) e.setAttribute(k, v);
  if (text != null) e.textContent = text;
  return e;
};

// ---------------------------------------------------------------- geometry (map coordinates)
export function inside(poly, x, y) {
  let hit = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [x0, y0] = poly[i], [x1, y1] = poly[j];
    if ((y0 > y) !== (y1 > y) && x < x0 + (y - y0) * (x1 - x0) / (y1 - y0)) hit = !hit;
  }
  return hit;
}
export function centroid(poly) {
  let a = 0, cx = 0, cy = 0;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const w = poly[j][0] * poly[i][1] - poly[i][0] * poly[j][1];
    a += w; cx += (poly[j][0] + poly[i][0]) * w; cy += (poly[j][1] + poly[i][1]) * w;
  }
  if (Math.abs(a) < 1e-9) return [poly.reduce((s, p) => s + p[0], 0) / poly.length, poly.reduce((s, p) => s + p[1], 0) / poly.length];
  return [cx / (3 * a), cy / (3 * a)];
}
// The nearest point on a polygon's edge, and how far away it is.
export function nearestOnEdge(poly, x, y) {
  let best = {d: Infinity, x, y};
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [x0, y0] = poly[j], [x1, y1] = poly[i], dx = x1 - x0, dy = y1 - y0;
    const t = Math.max(0, Math.min(1, ((x - x0) * dx + (y - y0) * dy) / (dx * dx + dy * dy || 1)));
    const px = x0 + t * dx, py = y0 + t * dy, d = Math.hypot(x - px, y - py);
    if (d < best.d) best = {d, x: px, y: py};
  }
  return best;
}
// A point at least `edge` inside a polygon: the point itself, or pulled toward the middle.
export function pullInside(poly, x, y, edge = EDGE) {
  const [cx, cy] = centroid(poly);
  for (let i = 0; i <= 10; i++) {
    const px = x + (cx - x) * i / 10, py = y + (cy - y) * i / 10;
    if (inside(poly, px, py) && nearestOnEdge(poly, px, py).d >= edge) return [px, py];
  }
  return [cx, cy];
}
// The ends of a polygon's long axis through its middle: where a label click looks along.
export function longAxis(poly) {
  let best = [0, 1, 0];
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const dx = poly[i][0] - poly[j][0], dy = poly[i][1] - poly[j][1], l = Math.hypot(dx, dy);
    if (l > best[2]) best = [dx / l, dy / l, l];
  }
  return best;
}
// How wide a polygon is along the horizontal line through (x, y): does a label fit?
function widthAt(poly, x, y) {
  const xs = [];
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [x0, y0] = poly[i], [x1, y1] = poly[j];
    if ((y0 > y) !== (y1 > y)) xs.push(x0 + (y - y0) * (x1 - x0) / (y1 - y0));
  }
  xs.sort((a, b) => a - b);
  for (let i = 0; i + 1 < xs.length; i += 2) if (x >= xs[i] && x <= xs[i + 1]) return xs[i + 1] - xs[i];
  return 0;
}

// A place with a `level` (an upstairs deck) belongs to that level's sheet; without one it is on every sheet.
const onSheet = (p, sheet) => !p.level || p.level === sheet.level;
const isLive = (e, variant) => !e.variants || variant == null || e.variants.includes(String(variant));

// The level you stand on, from pose(): that of the room, or the deck, around you with its floor at your feet.
// In a doorway or on the stairs it is still `was`, the last answer; outside or not on foot, null.
export function levelAt(data, variant, {x, y, floor}, was = null) {
  if (floor == null) return null;
  let best = null;
  for (const e of [...(data.rooms || []), ...(data.places || [])]) {
    if (!e.level || !e.poly || !isLive(e, variant) || !inside(e.poly, x, y)) continue;
    const off = Math.abs((e.floor ?? data.floors?.[e.level]) - floor);   // NaN when nobody knows its height
    if (off <= STEP && (!best || off < best.off)) best = {off, level: e.level};
  }
  return best ? best.level : !data.outline?.length || inside(data.outline, x, y) ? was : null;
}

// ---------------------------------------------------------------- picking (pure: tested in node)
// What a tap at (x, y) on a sheet means. Returns a spot for go(), {sheet} to switch sheets, {miss:
// reason}, or null. `from` is where the camera is now ([x, y] or null): a tap on the middle of a
// room faces onward from there.
export function pickSpot(data, sheet, variant, x, y, from = null) {
  const live = e => isLive(e, variant);
  const rooms = (data.rooms || []).filter(r => live(r) && sheet.level && r.level === sheet.level);
  const places = (data.places || []).filter(p => live(p) && onSheet(p, sheet));
  const eye = data.eye ?? 1.6;
  const spot = (e, px, py, look, on = e) => ({x: px, y: py, floor: on?.floor ?? null, eye, look, name: e.name || null, id: e.id || null, kind: e.kind || 'room', sheet: sheet.id, poly: on?.poly ?? null});
  // a step back from the middle of an L can end in its notch, in the wall: then back into the shape
  const within = (poly, px, py) => inside(poly, px, py) ? [px, py] : pullInside(poly, px, py);
  const intoRoom = (r, px, py) => {
    const [sx, sy] = pullInside(r.poly, px, py), [cx, cy] = centroid(r.poly);
    if (Math.hypot(sx - cx, sy - cy) > 0.8) return spot(r, sx, sy, [cx, cy]);
    // on the middle (the label): look along the room, onward from where you were
    const [ux, uy, len] = longAxis(r.poly), sign = from && (cx - from[0]) * ux + (cy - from[1]) * uy < 0 ? -1 : 1;
    return spot(r, ...within(r.poly, cx - sign * ux * len * 0.2, cy - sign * uy * len * 0.2), [cx + sign * ux * len, cy + sign * uy * len]);
  };
  // a named point (a gate, a bench): near enough is on it
  for (const p of places) if (!p.poly && p.at && Math.hypot(x - p.at[0], y - p.at[1]) <= (p.radius ?? 2.5)) return spot(p, p.at[0], p.at[1], p.look || data.focus || null);
  const room = rooms.find(r => inside(r.poly, x, y));
  if (room) return intoRoom(room, x, y);
  if (data.outline?.length && inside(data.outline, x, y)) {
    if (!sheet.level) {   // the grounds sheet draws the house as one shape: tapping it opens its plan
      const first = (data.sheets || []).find(s => s.level);
      return first ? {sheet: first.id} : null;
    }
    let near = null;
    for (const r of rooms) { const n = nearestOnEdge(r.poly, x, y); if (n.d <= SNAP && (!near || n.d < near.n.d)) near = {r, n}; }
    return near ? intoRoom(near.r, near.n.x, near.n.y) : {miss: 'no-room'};
  }
  // outside: the topmost place under the tap (later in the list draws on top)
  for (const p of [...places].reverse()) {
    if (!p.poly || !inside(p.poly, x, y)) continue;
    const c = p.at || centroid(p.poly);
    if (p.stand === 'beside') {   // water: stand on the edge next to it, looking across
      const n = nearestOnEdge(p.poly, x, y), d = Math.hypot(n.x - c[0], n.y - c[1]) || 1;
      const under = places.find(q => q !== p && q.poly && q.floor != null && inside(q.poly, n.x, n.y));
      return spot(p, n.x + (n.x - c[0]) / d * BESIDE, n.y + (n.y - c[1]) / d * BESIDE, c, under ?? null);
    }
    if (Math.hypot(x - c[0], y - c[1]) > 1.5) return spot(p, x, y, p.look || c);
    const [ux, uy, len] = longAxis(p.poly), sign = from && (c[0] - from[0]) * ux + (c[1] - from[1]) * uy < 0 ? -1 : 1;
    return spot(p, ...within(p.poly, c[0] - sign * ux * Math.min(len * 0.2, 4), c[1] - sign * uy * Math.min(len * 0.2, 4)), p.look || [c[0] + sign * ux * len, c[1] + sign * uy * len]);
  }
  return {x, y, floor: null, eye, look: data.focus || null, name: null, id: null, kind: 'ground', sheet: sheet.id, poly: null};
}

// ---------------------------------------------------------------- the widget
export function mountMinimap(o) {
  const data = o.data, sheets = data?.sheets || [];
  if (!sheets.length) return null;
  const key = o.storageKey || 'minimap';
  const saved = (() => { try { return JSON.parse(localStorage.getItem(key)) || {}; } catch { return {}; } })();
  const save = () => { try { localStorage.setItem(key, JSON.stringify({state, sheet: sheet.id})); } catch {} };
  let variant = o.variant ?? null;
  let sheet = sheets.find(s => s.id === saved.sheet) || sheets[0];
  let state = ['open', 'big', 'closed'].includes(saved.state) ? saved.state : (o.open ?? !matchMedia(PHONE).matches) ? 'open' : 'closed';
  let scale = 1;   // screen px per map unit, for text and marker sizes

  const el = document.createElement('section');
  el.className = 'mm';
  el.setAttribute('aria-label', 'Map');
  el.innerHTML = `
<button type="button" class="mm-pill" aria-label="Open the map">Map</button>
<div class="mm-card">
  <div class="mm-head"><div class="mm-tabs" role="tablist"></div><button type="button" class="mm-size" aria-label="Bigger map" title="Bigger or smaller">⤢</button><button type="button" class="mm-close" aria-label="Close the map" title="Close">×</button></div>
  <svg class="mm-map" role="img" aria-label="Plan: tap a spot to walk there"></svg>
  <p class="mm-hint" aria-live="polite"></p>
</div>`;
  (o.parent || document.body).append(el);
  const svg = el.querySelector('svg'), tabs = el.querySelector('.mm-tabs'), hint = el.querySelector('.mm-hint');
  const live = e => isLive(e, variant);
  const pts = poly => poly.map(([x, y]) => `${x},${-y}`).join(' ');   // SVG y runs down: north is up
  const idle = 'Tap a spot to walk there';

  for (const s of sheets) {
    const b = document.createElement('button');
    b.type = 'button'; b.textContent = s.name; b.title = s.title || s.name; b.dataset.sheet = s.id;
    b.setAttribute('role', 'tab');
    b.onclick = () => setSheet(s.id);
    tabs.append(b);
  }

  let marker = null;
  function draw() {
    const [x0, y0, x1, y1] = sheet.bounds;
    svg.setAttribute('viewBox', `${x0} ${-y1} ${x1 - x0} ${y1 - y0}`);
    svg.style.aspectRatio = `${x1 - x0} / ${y1 - y0}`;
    svg.replaceChildren();
    const box = svg.getBoundingClientRect();
    scale = Math.min((box.width || 200) / (x1 - x0), (box.height || 1e9) / (y1 - y0));   // the plan fits inside the box: a capped height shrinks it
    const font = 10.5 / scale;    // about 10 px on screen, whatever the sheet's size
    const places = (data.places || []).filter(p => live(p) && onSheet(p, sheet)), rooms = (data.rooms || []).filter(r => live(r) && r.level === sheet.level);
    const labels = [];
    const label = (e, at, wide) => { if (e.label) labels.push({e, at, wide}); };
    for (const p of places) {
      if (p.poly) {
        const g = svgEl('polygon', {points: pts(p.poly), class: `mm-place mm-${p.kind || 'place'}`});
        g.append(svgEl('title', {}, p.name));
        svg.append(g);
        label(p, centroid(p.poly), widthAt(p.poly, ...centroid(p.poly)));
      }
    }
    if (data.outline?.length) svg.append(svgEl('polygon', {points: pts(data.outline), class: `mm-house${sheet.level ? '' : ' mm-solid'}`}));
    for (const r of rooms) {
      const g = svgEl('polygon', {points: pts(r.poly), class: 'mm-room'});
      g.append(svgEl('title', {}, r.name));
      svg.append(g);
      label(r, centroid(r.poly), widthAt(r.poly, ...centroid(r.poly)));
    }
    if (!sheet.level && data.outline?.length && data.focus) labels.push({e: {label: data.house_label || 'House'}, at: data.focus, wide: 1e9});
    for (const p of places) {
      if (p.poly || !p.at) continue;
      svg.append(svgEl('circle', {cx: p.at[0], cy: -p.at[1], r: 4 / scale, class: 'mm-point'}));
      if (p.label) labels.push({e: p, at: [p.at[0], p.at[1] + 11 / scale], wide: 1e9});
    }
    // a name shows where it fits; every shape still says its name on hover and takes the tap
    for (const {e, at, wide} of labels) {
      if (e.label.length * font * 0.56 > wide * 0.98) continue;
      svg.append(svgEl('text', {x: at[0], y: -at[1], 'font-size': font, class: 'mm-label', 'text-anchor': 'middle', 'dominant-baseline': 'central'}, e.label));
    }
    // which way is north, when the data says what compass bearing the map's up is
    if (Number.isFinite(data.up_bearing)) {
      const a = 9 / scale, n = svgEl('g', {class: 'mm-north', transform: `translate(${x0 + 13 / scale},${-y1 + 14 / scale}) rotate(${-data.up_bearing})`});
      n.append(svgEl('path', {d: `M0,${-a} L${a * 0.42},${a * 0.55} L0,${a * 0.25} L${-a * 0.42},${a * 0.55} Z`}), svgEl('title', {}, 'North'));
      svg.append(n);
    }
    // the camera: a dot with the wedge it looks along
    const r = 4.5 / scale, w = 16 / scale;
    marker = svgEl('g', {class: 'mm-you'});
    marker.append(svgEl('path', {d: `M0,0 L${-w * 0.55},${-w} A${w * 1.14},${w * 1.14} 0 0 1 ${w * 0.55},${-w} Z`, class: 'mm-cone'}), svgEl('circle', {r, class: 'mm-dot'}));
    svg.append(marker);
    for (const b of tabs.children) b.setAttribute('aria-selected', b.dataset.sheet === sheet.id);
    last = '';
    tick();
  }

  // Once each time you come onto a floor, so a sheet you open yourself stays.
  let onLevel = null;
  function follow(p) {
    const was = onLevel;
    onLevel = p ? levelAt(data, variant, p, was) : null;   // before the sheet changes: drawing it comes back here
    if (!onLevel || onLevel === was) return;
    const s = sheets.find(s => s.level === onLevel);
    if (s && s !== sheet) setSheet(s.id);
  }

  let last = '';
  function tick() {
    const p = o.follow || state !== 'closed' ? o.pose?.() : null;
    if (o.follow) follow(p);   // closed as well: it opens on your floor after a new walk, too
    if (state === 'closed' || !marker) return;
    if (!p || !Number.isFinite(p.x) || !Number.isFinite(p.y)) { marker.setAttribute('visibility', 'hidden'); return; }
    // off this sheet: the marker waits on the edge nearest to where you are, fainter
    const [x0, y0, x1, y1] = sheet.bounds, m = 6 / scale;
    const x = Math.min(x1 - m, Math.max(x0 + m, p.x)), y = Math.min(y1 - m, Math.max(y0 + m, p.y)), off = x !== p.x || y !== p.y;
    const now = `${x.toFixed(2)},${y.toFixed(2)},${Math.round(p.heading || 0)},${off}`;
    if (now === last) return;
    last = now;
    marker.setAttribute('visibility', 'visible');
    marker.setAttribute('transform', `translate(${x},${-y}) rotate(${p.heading || 0})`);
    marker.classList.toggle('mm-off', off);
  }

  function toMap(e) {
    const m = svg.getScreenCTM();
    if (!m) return null;
    const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse());
    return [p.x, -p.y];
  }
  svg.addEventListener('click', e => {
    const at = toMap(e);
    if (!at) return;
    const p = o.pose?.(), got = pickSpot(data, sheet, variant, at[0], at[1], p ? [p.x, p.y] : null);
    if (!got) return;
    if (got.sheet && got.x == null) { setSheet(got.sheet); return; }
    if (got.miss) { const s = `Nothing on the ${(sheet.title || sheet.name).toLowerCase()} there`; hint.textContent = s; o.say?.(s); return; }
    hint.textContent = got.name || idle;
    // where the big map covers the view, fold it back so you see where you landed
    if (state === 'big' && o.shrinkOnGo !== false && matchMedia(SMALL).matches) setState('open');
    o.go?.(got);
  });
  // a mouse says what it's over before the click
  svg.addEventListener('pointermove', e => {
    if (e.pointerType !== 'mouse') return;
    const at = toMap(e), got = at && pickSpot(data, sheet, variant, at[0], at[1]);
    hint.textContent = got?.name || (got?.sheet && got.x == null ? 'Open the floor plan' : idle);
  });
  svg.addEventListener('pointerleave', () => { hint.textContent = idle; });

  function setState(s) {
    state = s; el.dataset.state = s; save();
    el.querySelector('.mm-size').setAttribute('aria-label', s === 'big' ? 'Smaller map' : 'Bigger map');
    if (s !== 'closed') requestAnimationFrame(draw);   // sizes come from the laid-out box
    o.onState?.(s);
  }
  function setSheet(id) {
    const s = sheets.find(x => x.id === id);
    if (!s) return;
    sheet = s; save(); hint.textContent = idle; draw();
  }
  el.querySelector('.mm-pill').onclick = () => setState('open');
  el.querySelector('.mm-close').onclick = () => setState('closed');
  el.querySelector('.mm-size').onclick = () => setState(state === 'big' ? 'open' : 'big');
  const onResize = () => { if (state !== 'closed') draw(); };
  // the window, a panel beside the map, a card under it. Drawing can't set it off again: the plan's box comes from
  // the card's width, the sheet's shape and --mm-max-h, never from what is drawn in it
  const watch = new ResizeObserver(onResize);
  watch.observe(svg);

  hint.textContent = idle;
  setState(state);
  return {
    el, tick,
    setVariant(v) { if (v !== variant) { variant = v; if (state !== 'closed') draw(); } },
    setSheet, sheet: () => sheet.id,
    open: () => setState('open'), close: () => setState('closed'), isOpen: () => state !== 'closed',
    resize: onResize,
    destroy() { watch.disconnect(); el.remove(); },
  };
}
