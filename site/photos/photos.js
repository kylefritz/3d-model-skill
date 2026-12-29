// photos.js: reference photos over the model. Each photo has a solved camera: where it was
// taken, which way it looked, how wide the lens was (docs/photos.md; tools/refs.py writes the
// list into the contract from model/refs/*.yaml). This lists them with thumbnails, pins them in
// the model, and for one photo offers "Stand here": the viewer's camera takes the photo's place
// and angle of view, and the photo is laid over the model at an opacity you slide, so the two
// can be compared. Self-contained, like viewer-controls/ and minimap/: it knows nothing about
// any one house.
//
//   const refs = mountPhotos({
//     THREE, scene, camera, orbit, controls, canvas,
//     photos: contract.photos,           // [{id, era, title, source, note, weak, at: [x, y, z], heading, pitch, roll, vfov, aspect, img, thumb, fit_px}]
//     eras: {existing: 'Existing'},      // labels for `era`; two or more with photos get a filter
//     era: 'existing',                   // only for a model whose states each have photos of their own: the state on screen.
//                                        // The list opens on that state's photos and only its pins show
//     area: () => ({w, h, cx, cy, maxH}), // where the picture goes: free width, the window's height, its centre, and
//                                        // optionally a smaller height to fit the photo in (px)
//     matchEra: async photo => {},       // show the model as it was when the photo was taken
//     beforeStand() {}, onChange() {}, onPins(on) {}, blocked: () => bool,
//     pins: true,                        // show the pins to begin with
//     pinColor: 0xc4561a,                // or one for each era: {existing: 0x2f5d62}
//     pinMin: 0.7,                       // how small a pin gets close up (1 is 60 cm long); 0.15 suits photos taken in the rooms
//   });
//   panel.append(refs.section());        // the list, for the site's panel
//   refs.tick(); refs.layout();          // every frame; on resize
//   refs.setEra('proposed');             // with `era`: when the state on screen changes
//   hooks.baseFov: () => refs.standing() ? {fov: refs.fov(), fitted: true} : ...
//
// Photo coordinates are the model's (meters, x and y in plan, z up; heading in degrees clockwise
// from the model's +y seen from above, pitch up positive, roll clockwise seen from behind the
// camera). The viewer is glTF Y-up, so (x, y, z) is drawn at (x, z, -y).

const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));

export function mountPhotos(o) {
  const {THREE, scene, camera, orbit, controls, canvas} = o;
  const photos = o.photos || [], eras = o.eras || {};
  const byId = new Map(photos.map(p => [p.id, p]));
  const rad = Math.PI / 180;
  const web = ([x, y, z]) => new THREE.Vector3(x, z, -y);
  const dirOf = p => { const h = p.heading * rad, t = (p.pitch || 0) * rad; return new THREE.Vector3(Math.sin(h) * Math.cos(t), Math.sin(t), -Math.cos(h) * Math.cos(t)); };

  let selected = null, standing = null, overlayOn = true, opacity = 0.6;
  // the state on screen, whose photos the list shows, and whether the list goes along with the state (until someone picks another)
  let era = o.era ?? null, filter = eras[era] ? era : 'all', follow = true, listEl = null;
  let pinsOn = o.pins ?? true, pinsHidden = false;
  let lensBefore = null, polarBefore = null;
  const shown = () => photos.filter(p => filter === 'all' || p.era === filter);

  // ---------------------------------------------------------------- pins in the model
  // A cone at each camera, pointing the way the photo looks. Not part of the model's root: walk
  // doesn't collide with them and a saved GLB doesn't include them.
  const pins = new THREE.Group();
  pins.name = 'photo-pins';
  scene.add(pins);
  const cone = new THREE.ConeGeometry(0.22, 0.6, 14);
  cone.rotateX(-Math.PI / 2);   // the tip leads along -Z, the way lookAt aims an object
  cone.translate(0, 0, -0.3);
  const tint = e => { const c = o.pinColor ?? 0xc4561a; return c.constructor === Object ? c[e] ?? 0xc4561a : c; };
  const picked = new THREE.MeshBasicMaterial({color: 0xffffff}), mats = {};
  const matOf = p => mats[p.era] ??= new THREE.MeshBasicMaterial({color: tint(p.era)});
  for (const p of photos) {
    const m = new THREE.Mesh(cone, matOf(p));
    m.position.copy(web(p.at));
    m.lookAt(m.position.clone().add(dirOf(p)));
    m.userData.photo = p;
    pins.add(m);
  }
  function showPins() {
    for (const m of pins.children) {
      const p = m.userData.photo;
      m.visible = pinsOn && !pinsHidden && !standing && (era == null || p.era === era);
      m.material = p === selected ? picked : matOf(p);
    }
  }
  const ray = new THREE.Raycaster();
  function pinAt(cx, cy) {
    const b = canvas.getBoundingClientRect();
    ray.setFromCamera(new THREE.Vector2((cx - b.left) / b.width * 2 - 1, -(cy - b.top) / b.height * 2 + 1), camera);
    return ray.intersectObjects(pins.children.filter(m => m.visible), false)[0]?.object.userData.photo || null;
  }

  // ---------------------------------------------------------------- the photo over the model
  // Right after the canvas, so it is over the picture and under every panel, the map and the dock.
  const over = document.createElement('div');
  over.className = 'ph-over';
  over.hidden = true;
  over.innerHTML = '<img alt="">';
  canvas.after(over);
  const overImg = over.querySelector('img');
  // The photo is shown as large as fits the free part of the window; the camera's angle is then
  // whatever makes the model the same size as the photo (not the photo's own angle: on a phone
  // held upright a landscape photo fills the width and the model carries on above and below).
  function fitted(p) {
    const a = o.area?.() || {w: innerWidth, h: innerHeight, cx: innerWidth / 2};
    const h = Math.min(a.maxH ?? a.h, a.w / p.aspect);   // a.h is the window's height (the camera's); maxH may hold the photo smaller
    return {h, w: h * p.aspect, cx: a.cx, cy: a.cy ?? a.h / 2, fov: 2 * Math.atan(a.h / h * Math.tan(p.vfov * rad / 2)) / rad};
  }
  function layout() {
    if (!standing) return;
    const f = fitted(standing);
    Object.assign(overImg.style, {width: f.w + 'px', height: f.h + 'px', left: f.cx - f.w / 2 + 'px', top: f.cy - f.h / 2 + 'px',
      transform: standing.roll ? `rotate(${standing.roll}deg)` : ''});
  }
  function showOver() {
    over.hidden = !(standing && overlayOn);
    over.style.opacity = opacity;
  }

  // ---------------------------------------------------------------- stand here
  async function stand(p, {instant = false} = {}) {
    if (!p) return;
    select(p, {quiet: true});
    await o.matchEra?.(p);
    if (selected !== p) return;                      // another photo was picked while the model loaded
    o.beforeStand?.();
    if (!standing) {
      lensBefore = {lens: controls.fov.lens, diag: controls.fov.diagonal};
      polarBefore = orbit.maxPolarAngle;
      orbit.maxPolarAngle = Math.PI - 0.01;          // a photo can look up; the usual orbit can't
    }
    standing = p;
    overImg.src = p.img;
    showOver(); showPins(); card();                  // the card first: a page may centre the picture above it (area())
    const eye = web(p.at), target = eye.clone().addScaledVector(dirOf(p), 2);
    controls.flyTo(eye.toArray(), target.toArray(), {instant});
    o.onChange?.();
    controls.fov.set('auto');                        // the view's own angle is ours now (fov())
    layout();
  }
  // Moving away ends it: the photo no longer lines up, so it comes off and the lens goes back.
  function leave() {
    if (!standing) return;
    standing = null;
    over.hidden = true;
    // back under the usual orbit limit without the camera swinging: aim at a point ahead, dropped
    // just enough (the same thing viewer-controls does when a walk ends looking up)
    const d = new THREE.Vector3();
    camera.getWorldDirection(d);
    orbit.target.copy(camera.position).addScaledVector(d, 3);
    orbit.maxPolarAngle = polarBefore ?? orbit.maxPolarAngle;
    const drop = 3 * Math.cos(orbit.maxPolarAngle) + 0.02;
    if (camera.position.y - orbit.target.y < drop) orbit.target.y = camera.position.y - drop;
    o.onChange?.();
    if (lensBefore) controls.fov.set(lensBefore.lens, lensBefore.lens === 'custom' ? lensBefore.diag : null);
    lensBefore = null;
    controls.fov.apply();
    showPins(); card();
  }
  const onOrbit = () => { if (standing) leave(); };   // a drag, a pinch, the wheel
  orbit.addEventListener('start', onOrbit);

  const want = new THREE.Vector3(), look = new THREE.Vector3();
  function tick() {
    // pins keep about the same size on screen, near or far
    for (const m of pins.children) if (m.visible) m.scale.setScalar(Math.min(5, Math.max(o.pinMin ?? 0.7, camera.position.distanceTo(m.position) * 0.022)));
    if (!standing) return;
    want.copy(web(standing.at));
    camera.getWorldDirection(look);
    const there = camera.position.distanceTo(want) < 0.03 && look.angleTo(dirOf(standing)) < 0.006;
    if (!there && !controls.moving()) leave();   // not flying there and not there: keys, a walk or a view moved the camera
  }

  // ---------------------------------------------------------------- the card
  const cardEl = document.createElement('section');
  cardEl.className = 'ph-card';
  cardEl.hidden = true;
  cardEl.setAttribute('aria-label', 'Reference photo');
  document.body.append(cardEl);
  function card() {
    const p = selected;
    cardEl.hidden = !p;
    document.body.classList.toggle('photo-open', !!p);
    document.body.classList.toggle('photo-standing', !!standing);
    if (!p) return;
    const list = shown(), i = list.indexOf(p), here = standing === p;
    // how far to trust it: the solve's residual, and "weak fit" when the solve leaned on the photo itself
    const fit = p.fit_px != null ? `fit\u00a0±${Math.round(p.fit_px)}\u00a0px` : null;
    const facts = [p.source, eras[p.era] || p.era, fit].filter(Boolean).map(esc).join(' · ') + (p.weak ? ' · <em>weak fit</em>' : '');
    cardEl.innerHTML = `
<div class="ph-top"><a class="ph-pic" href="${esc(p.img)}" target="_blank" rel="noopener" title="Open the photo"><img src="${esc(p.thumb)}" alt=""></a>
  <div class="ph-what"><b>${esc(p.title)}</b><span>${facts}</span>${p.note ? `<span class="ph-note">${esc(p.note)}</span>` : ''}</div>
  <button type="button" class="ph-x" data-act="close" aria-label="Close">×</button></div>
<div class="ph-acts"><button type="button" class="ph-go" data-act="stand" aria-pressed="${here}">${here ? 'Standing here' : 'Stand here'}</button>
  <label class="ph-switch"><input type="checkbox" data-act="over" ${overlayOn ? 'checked' : ''} ${here ? '' : 'disabled'}> Photo<span> over model</span></label>
  <span class="ph-step"><button type="button" data-act="prev" aria-label="Previous photo" ${list.length > 1 ? '' : 'disabled'}>‹</button><i>${i >= 0 ? `${i + 1}/${list.length}` : ''}</i><button type="button" data-act="next" aria-label="Next photo" ${list.length > 1 ? '' : 'disabled'}>›</button></span></div>
<label class="ph-fade"${here && overlayOn ? '' : ' hidden'}><span>Model</span><input type="range" min="0" max="100" step="1" value="${Math.round(opacity * 100)}" aria-label="Photo opacity"><span>Photo</span></label>`;
    const act = a => cardEl.querySelector(`[data-act=${a}]`);
    act('close').onclick = () => { leave(); select(null); };
    act('stand').onclick = () => stand(p);
    act('over').onchange = e => { overlayOn = e.target.checked; showOver(); card(); };
    const step = d => { const l = shown(); if (l.length) stand(l[((i < 0 ? 0 : i + d) + l.length) % l.length]); };
    act('prev').onclick = () => step(-1);
    act('next').onclick = () => step(1);
    cardEl.querySelector('input[type=range]').oninput = e => { opacity = Number(e.target.value) / 100; showOver(); };
  }
  function select(p, {quiet = false} = {}) {
    if (standing && standing !== p) leave();
    selected = p;
    for (const b of document.querySelectorAll('.ph-thumb')) b.setAttribute('aria-current', String(b.dataset.id === p?.id));
    showPins();
    if (!quiet) { card(); o.onChange?.(); }
  }

  // ---------------------------------------------------------------- the list (for the site's panel)
  function listEra(e, el) { filter = e; el?.replaceWith(section()); if (selected) card(); }
  function section() {
    const fs = listEl = document.createElement('fieldset');
    fs.className = 'photos';
    const count = e => photos.filter(p => p.era === e).length;
    const used = Object.keys(eras).filter(e => count(e) || e === filter);
    const opts = used.length > 1 ? [...used.map(e => [e, `${eras[e]} (${count(e)})`]), ['all', 'All']] : [];
    fs.innerHTML = `<legend>Reference photos <span>${photos.length}</span></legend>` +
      (photos.length ? `<p class="note">The photos the model was checked against. Pick one to stand where it was taken and lay it over the model.</p>` +
        (opts.length ? `<div class="seg" role="group" aria-label="Photos from">${opts.map(([k, l]) => `<button type="button" data-era="${esc(k)}" aria-pressed="${filter === k}">${esc(l)}</button>`).join('')}</div>` : '') +
        (shown().length ? '' : '<p class="note ph-none">None from this era yet.</p>') +
        `<div class="ph-grid">${shown().map(p => `<button type="button" class="ph-thumb" data-id="${esc(p.id)}" title="${esc(p.title)}" aria-label="${esc(p.title)}" aria-current="${selected === p}"><img src="${esc(p.thumb)}" alt="" loading="lazy"></button>`).join('')}</div>
<label class="label ph-pins"><input type="checkbox" ${pinsOn ? 'checked' : ''}> Pins in the model</label>`
        : '<p class="note">None yet: they appear here as each part of the model is matched to its photos.</p>');
    for (const b of fs.querySelectorAll('[data-era]')) b.onclick = () => { follow = b.dataset.era === era; listEra(b.dataset.era, fs); };
    for (const b of fs.querySelectorAll('.ph-thumb')) b.onclick = () => stand(byId.get(b.dataset.id));
    const pin = fs.querySelector('.ph-pins input');
    if (pin) pin.onchange = e => { pinsOn = e.target.checked; showPins(); o.onPins?.(pinsOn); };
    return fs;
  }

  showPins();
  return {
    section, tick, layout, stand, leave, select,
    card: cardEl, over,
    byId: id => byId.get(id) || null,
    standing: () => standing, selected: () => selected,
    fov: () => (standing ? fitted(standing).fov : null),
    opacity: () => (standing && overlayOn ? opacity : 0),
    // a tap on the model: a pin under it opens that photo's card
    tap(x, y) { if (o.blocked?.()) return false; const p = pinAt(x, y); if (p) select(p); return !!p; },
    setPins(on) { pinsOn = on; showPins(); },
    setEra(e) { era = e; if (follow && eras[e] && filter !== e) listEra(e, listEl); showPins(); },   // the state on screen, with the `era` option
    hide(on) { pinsHidden = on; showPins(); },   // a tour or a recording: no pins in the picture
    destroy() { leave(); orbit.removeEventListener('start', onOrbit); scene.remove(pins); over.remove(); cardEl.remove(); document.body.classList.remove('photo-open', 'photo-standing'); },
  };
}
