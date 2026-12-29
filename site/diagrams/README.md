# diagrams

Pick a room, several rooms, a floor or the outside; look from overhead or in profile; turn layers on
and off; put a dimension on anything; share the link or save SVG, PNG, PDF to scale or DXF. Plain
JavaScript, no libraries, no build step, no server, no Blender. It draws from one file,
**`diagram.json`**, that a project's own exporter writes: walls, openings, rooms and solids in inches,
each with how sure it is. The contract is [docs/diagrams.md](https://github.com/kylefritz/3d-model-skill/blob/main/docs/diagrams.md).

A drawing from it is not a survey and not a permit drawing, and every page and file says so.

## Add it to a site

1. **Copy the module**, the same way as the other parts. A repo with a `sitekit.json` lists it there, `{"into": "shared/diagrams",
   "from": "3d-model-skill", "files": {"site/diagrams/": "."}}`, and runs `python3 tools/sitekit.py sync`. Without one, take
   `tools/diagrams_sync.py` from the skill repo and run `python3 tools/diagrams_sync.py shared/diagrams`. Either pins a commit in
   `VERSION`. (With one site, copy straight into `site/diagrams`.) A site gets it at build time: `cp -R shared/diagrams <site>/diagrams`.
2. **Write the data.** In the project's generator, import `diagram_data.py` from the copy and write
   `<site>/data/diagram.json` from the same numbers the model is built from. `diagram_data.write()` refuses a wrong file.
3. **Open the page.** `<site>/diagrams/` works now: it reads `../data/diagram.json` and links back to `../`.
   Elsewhere: `diagrams/?data=/other/diagram.json&home=/viewer/` (same site only).
4. **Put the button in the viewer**, a link that opens the panel:

```html
<a id="plans" href="diagrams/">2D diagrams</a>
```
```js
import {diagramsPanel} from './diagrams/panel.js';
const plans = diagramsPanel({
  url: 'data/diagram.json', page: 'diagrams/',
  // where the camera stands, in the model's own frame in INCHES, and which version is on screen; both optional.
  // This is a Y-up scene in meters whose model frame is (x, -z, y); on foot it opens on that room.
  where() { const {x, y, z} = camera.position, k = 1 / 0.0254; return {at: walking ? [x * k, -z * k, (y - 1.6) * k] : undefined, era: state}; },
});
document.getElementById('plans').onclick = e => { e.preventDefault(); plans.open(); };
```
   Say `plans.isOpen` in the viewer's `hooks.blocked`, and skip its render loop while it is true.
5. **Check it** in the site's check, whichever way it was copied (take `tools/diagrams_sync.py` for this too):
   `python3 tools/diagrams_sync.py <site>/diagrams --check --data <site>/data/diagram.json --page <site>/index.html`.
   Then look at a plan, a room, a section and a side beside the 3D model, on a phone too.

**Say what is a guess.** `basis` is for the whole thing; `basis_of` marks one field as less sure (`"basis_of": {"ceiling":
"estimated"}`), and it reaches every line, number and file. A size the generator worked out from an allowance or a rule
of thumb is `estimated`, even when the rest came off a tape. `tol` (inches) becomes a note under the drawing. Misspelt
fields, missing corners and walls with no thickness are refused, not drawn.

**A machine or a chair** is `"subject": "object"`: items only, no rooms or walls. It gets views from above, from its sides
and cut, with overall sizes and the heights you name in `levels`. See "A thing, not a building" in the contract.

One drawing takes at most 40 sheets of PDF: past that it is a mistake, and the page says to pick a smaller scale.

## Never edit a copy

Same rule as `viewer-controls` and `minimap`: improve it here, with a test, then sync. `--check` compares every
file with the sha256 in `VERSION`. Colours are the site's to set: put `--dg-paper`, `--dg-ink`, `--dg-accent`,
`--dg-warm` and the rest (top of `diagrams.css`) on `.dg` in the site's own stylesheet.

## Files

| File | |
| --- | --- |
| `index.html` | the full page |
| `panel.js` | the same over a viewer, loaded when it is opened |
| `diagrams.js`, `diagrams.css`, `state.js` | the interface, and the link that holds everything a person set |
| `model.js`, `project.js`, `hlr.js`, `worker.js` | reading the data, cutting it, leaving out hidden lines, off the main thread |
| `dims.js`, `svg.js`, `export.js` | feet and inches, where dimensions go, SVG PNG PDF DXF. They run in node too |
| `contract.js`, `diagram.schema.json` | the names everything shares, and the data's schema |
| `diagram_data.py` | what an exporter calls to write the data, and `python3 diagram_data.py file.json` to check one |

A drawing without a browser: `drawView(loadModel(json), {kind: 'plan', rooms: ['kitchen']})`, then `exportPDF`,
`exportSVG` or `exportDXF`, in node.

## Mounting it yourself

`mountDiagrams({parent, url | data, …})` fills any box; under 860 px wide it is the phone layout. Options and
methods are at the top of `diagrams.js`. Keys work only while something in it has the focus.
