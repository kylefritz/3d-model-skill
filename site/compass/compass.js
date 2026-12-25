// compass.js: which way is north. A dial that turns as the camera orbits or walks: the needle
// points at true north as it lies on the screen, and the N rides the rim, always upright.
// Plain JS, no framework, no three.js import: it only reads the camera's matrix.
//
//   import {mountCompass} from './compass.js';       // and link compass.css
//   const compass = mountCompass({
//     camera,                      // any three.js camera, in a Y-up scene
//     bearing: 300,                // compass bearing of the model's +Y, degrees clockwise from true north
//     parent: document.body,       // where the dial goes; optional
//     at: {top: '12px', left: '12px'},   // top, left, right, bottom; optional (or --cp-top ... in your CSS)
//     el: null,                    // an element of your own to draw the dial in, instead of a new one in `parent`
//     note: '',                    // how good north is, when it isn't surveyed: added to the label
//   });
//   compass.tick();                // every frame, after the camera moved; does nothing if it didn't turn
//
// The axes: the model is Z up, and three's (x, y, z) is the model's (X, Z, -Y), as glTF export
// gives it. So +X is 90 degrees CLOCKWISE of +Y seen from above (+Y north puts +X east). If you
// know +X's bearing instead, bearing = X's bearing - 90. One known direction checks the sign.
//
// The mini map's north arrow comes from `up_bearing`, the bearing of the map's up. Where the
// map's up is +Y (the usual case) that is the same number: pass it, so the two always agree.
//
// It returns {el, tick, heading, setBearing, destroy}. Styles are in compass.css (--cp-*).

const POINTS = ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW'];
export const point = deg => POINTS[Math.round((((deg % 360) + 360) % 360) / 22.5) % 16];

// The bearing the camera faces, 0 to 360 clockwise from north. Looking straight down (a plan) or
// up, forward has no direction on the ground, so the top of the screen stands in for it. Without
// that the needle spins on rounding noise in the plan views.
export function facing(camera, bearing = 0) {
  camera.updateWorldMatrix?.(true, false);
  const e = camera.matrixWorld.elements;                 // columns: right, up, back
  let x = -e[8], z = -e[10];
  if (Math.abs(e[9]) > 0.99 * Math.hypot(e[8], e[9], e[10])) { const s = e[9] > 0 ? 1 : -1; x = s * e[4]; z = s * e[6]; }
  return (((bearing + Math.atan2(x, -z) * 180 / Math.PI) % 360) + 360) % 360;
}

export function mountCompass({camera, bearing = 0, parent = document.body, at = {}, el = null, note = ''}) {
  const own = !el;
  if (own) { el = document.createElement('div'); parent.append(el); }
  el.classList.add('cp');
  el.setAttribute('role', 'img');
  el.innerHTML = '<span></span><i>N</i>';
  for (const side of ['top', 'left', 'right', 'bottom']) if (at[side] != null) el.style.setProperty(`--cp-${side}`, at[side]);
  // given only a right or a bottom, let go of the default left or top, or the dial would stay there
  if (at.right != null && at.left == null) el.style.setProperty('--cp-left', 'auto');
  if (at.bottom != null && at.top == null) el.style.setProperty('--cp-top', 'auto');
  let last = null;
  function tick() {
    const h = facing(camera, bearing), key = h.toFixed(1);
    if (key === last) return;
    last = key;
    const says = `Facing ${point(h)} (${Math.round(h) % 360}°). The needle points north.${note ? ' ' + note : ''}`;
    el.style.setProperty('--north', `${-h}deg`);         // north is `h` counter-clockwise from the top of the screen
    el.dataset.heading = key;
    el.title = says;
    el.setAttribute('aria-label', says);
  }
  tick();
  return {
    el, tick,
    heading: () => facing(camera, bearing),
    setBearing(deg) { bearing = deg; last = null; tick(); },
    destroy() { if (own) el.remove(); else el.replaceChildren(); },
  };
}
