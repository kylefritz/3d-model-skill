// panel.js: the diagrams over a viewer, full screen, opened by one button. Small: diagrams.js and its
// styles load the first time it opens. The full page (index.html) is the same thing with an address of its own.
//
//   import {diagramsPanel} from './diagrams/panel.js';
//   const plans = diagramsPanel({
//     url: 'data/diagram.json',            // the diagram.json, and
//     page: 'diagrams/',                   // the page a shared link opens
//     where: () => ({at: [x, y, z], era}), // optional: where the camera stands, model INCHES, and which version is on screen
//     title: 'Example house',              // optional
//     onToggle(open) {},                   // stop the viewer's keys and drawing while it is open
//   });
//   button.onclick = e => { e.preventDefault(); plans.open(); };   // make the button a link to the page: it works without this too
//   plans.isOpen; plans.close(); plans.destroy();
//
// It opens on the room you are standing in. Opened again from the same spot it is as you left it.

export function diagramsPanel({url, page, where, title, onToggle, parent = document.body}) {
  let box = null, dg = null, last = null, back = null;
  const here = new URL('.', import.meta.url);
  function styles() {
    const href = new URL('diagrams.css', here).href;
    if ([...document.styleSheets].some(s => s.href === href)) return;
    return new Promise(done => { const l = Object.assign(document.createElement('link'), {rel: 'stylesheet', href, onload: done, onerror: done}); document.head.append(l); });
  }
  const spot = () => { try { return where?.() || {}; } catch (e) { console.warn('diagrams: where() failed', e); return {}; } };
  const moved = (a, b) => !a !== !b || (a && b && Math.hypot(a[0] - b[0], a[1] - b[1], (a[2] ?? 0) - (b[2] ?? 0)) > 24);
  async function open() {
    if (box) return;
    back = document.activeElement;
    box = Object.assign(document.createElement('dialog'), {className: 'dg-panel'});
    box.setAttribute('aria-label', '2D diagrams');
    box.style.cssText = 'position:fixed;inset:0;width:100%;height:100%;max-width:none;max-height:none;margin:0;padding:0;border:0;background:#f6f4ef';
    box.addEventListener('cancel', e => e.preventDefault());           // Escape lets go of one thing at a time; the module closes last
    box.addEventListener('close', () => close());                       // however it was closed
    parent.append(box); box.showModal(); onToggle?.(true);
    const mine = box;
    let mod; try { [mod] = await Promise.all([import('./diagrams.js'), styles()]); }
    catch (e) { console.error(e); if (box === mine) { close(); location.href = page; } return; }
    if (box !== mine) return;                                           // closed while it was loading
    const s = spot(), again = last && !moved(last.at, s.at) && last.era === s.era;
    dg = mod.mountDiagrams({parent: box, url, page, title, hash: false, at: s.at, era: s.era, ...(again ? {state: last.state} : {}), onClose: close});
    last = {at: s.at, era: s.era, state: again ? last.state : ''};
    if (await dg.ready && box === mine) dg.focus();
  }
  function close() {
    if (!box) return;
    if (dg?.get()) last.state = dg.link().split('#')[1] || '';
    const b = box; box = null; dg?.destroy(); dg = null;
    if (b.open) b.close(); b.remove(); onToggle?.(false);
    if (back?.isConnected) back.focus({preventScroll: true});
  }
  return {open, close, destroy: close, get isOpen() { return !!box; }, get diagrams() { return dg; }};
}
