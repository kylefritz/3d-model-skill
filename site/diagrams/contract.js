// contract.js: the names every diagrams module shares. Data only, plus four tiny pure helpers.
// The data file (diagram.json) is described in docs/diagrams.md and checked by diagram.schema.json;
// the Drawing below is what project.js makes and dims.js, svg.js and export.js read.
// Change this file only with docs/diagrams.md, and never the meaning of an id: they are in people's URLs.

export const FORMAT = 'diagram', VERSION = 1;

// How sure a number is. Order matters: a dimension is only as good as its worse end.
export const BASIS = ['measured', 'stated', 'estimated', 'unknown'];
export const worst = (...b) => BASIS[Math.max(...b.map(x => { const i = BASIS.indexOf(x); return i < 0 ? 3 : i; }))];
export const isEstimate = b => BASIS.indexOf(b) !== 0 && b !== 'stated';   // drawn dashed, written with "±"

// item.type -> layer. An unknown type is 'other': drawn, listed under fixtures, warned about by checkModel.
export const TYPE_LAYER = {
  furniture: 'furniture',
  fixture: 'fixtures', appliance: 'fixtures', casework: 'fixtures', plumbing: 'fixtures', other: 'fixtures',
  trim: 'trim',
  slab: 'structure', ceiling: 'structure', beam: 'structure', column: 'structure', lintel: 'structure',
  roof: 'roof', chimney: 'roof', gutter: 'roof',
  deck: 'exterior', step: 'exterior', guard: 'exterior', post: 'exterior', cornice: 'exterior',
  light: 'services', electrical: 'services', mechanical: 'services', vent: 'services',
  ground: 'site', paving: 'site', fence: 'site', tree: 'site', lot: 'site',
  neighbour: 'context',
};

// Every layer, in drawing order and in the order the panel lists them. `on` is the default for each
// level of detail: f = a floor or the whole house, r = one or more rooms, o = the outside.
// `code` is the two letters used in URLs. `group` is the panel heading.
export const LAYERS = [
  {id: 'site',          code: 'si', name: 'Ground and site',      group: 'Building',   on: 'fo'},
  {id: 'context',       code: 'cx', name: 'Neighbours',           group: 'Building',   on: ''},
  {id: 'structure',     code: 'st', name: 'Floors and structure', group: 'Building',   on: 'fro'},
  {id: 'walls',         code: 'wa', name: 'Walls',                group: 'Building',   on: 'fro'},
  {id: 'roof',          code: 'ro', name: 'Roof',                 group: 'Building',   on: 'fro'},
  {id: 'exterior',      code: 'ex', name: 'Porch, deck, steps',   group: 'Building',   on: 'fo'},
  {id: 'openings',      code: 'op', name: 'Windows and doors',    group: 'Building',   on: 'fro'},
  {id: 'swings',        code: 'sw', name: 'Door swings',          group: 'Building',   on: 'fr'},
  {id: 'stairs',        code: 'sa', name: 'Stairs',               group: 'Building',   on: 'fro'},
  {id: 'trim',          code: 'tr', name: 'Trim',                 group: 'Building',   on: 'ro'},
  {id: 'fixtures',      code: 'fx', name: 'Fixtures and cabinets', group: 'Contents',  on: 'fr'},
  {id: 'furniture',     code: 'fu', name: 'Furniture',            group: 'Contents',   on: 'r'},
  {id: 'services',      code: 'sv', name: 'Lights and services',  group: 'Contents',   on: ''},
  {id: 'overhead',      code: 'oh', name: 'Overhead, dashed',     group: 'Contents',   on: 'r'},
  {id: 'dims-overall',  code: 'do', name: 'Overall',              group: 'Dimensions', on: 'fro'},
  {id: 'dims-rooms',    code: 'dr', name: 'Room sizes',           group: 'Dimensions', on: 'fr'},
  {id: 'dims-openings', code: 'dw', name: 'Openings',             group: 'Dimensions', on: 'r'},
  {id: 'dims-heights',  code: 'dh', name: 'Heights',              group: 'Dimensions', on: 'fro'},
  {id: 'dims-items',    code: 'di', name: 'Furniture and fixtures', group: 'Dimensions', on: ''},
  {id: 'dims-mine',     code: 'dm', name: 'My dimensions',        group: 'Dimensions', on: 'fro'},
  {id: 'names',         code: 'na', name: 'Room names',           group: 'Labels',     on: 'fr'},
  {id: 'areas',         code: 'ar', name: 'Areas',                group: 'Labels',     on: 'fr'},
  {id: 'tags',          code: 'ta', name: 'Window and door tags', group: 'Labels',     on: ''},
  {id: 'labels',        code: 'la', name: 'Names of things',      group: 'Labels',     on: 'r'},
  {id: 'grid',          code: 'gr', name: 'One-foot grid',        group: 'Labels',     on: ''},
  {id: 'estimated',     code: 'es', name: 'Estimated parts',      group: 'Labels',     on: 'fro'},
];
// 'grid' and 'estimated' are switches, not places a prim can be: with 'estimated' off, prims and
// dimensions whose basis isEstimate() are not drawn, and the footer says how many were left out.

const LETTER = {house: 'f', floor: 'f', room: 'r', outside: 'o', object: 'r'};
// What these groups and layers are called when the diagram is of a thing ("subject": "object"), not a building.
export const OBJECT_NAMES = {Building: 'Frame and floor', Contents: 'Parts', structure: 'Frame', fixtures: 'Parts', services: 'Lights and wiring', 'dims-items': 'Sizes of parts', labels: 'Names of parts', site: 'The floor', exterior: 'Posts, steps, guards'};
// Which layers start on. In a ceiling plan the lights are the point; furniture on the floor is not.
export function defaultLayers(kind, detail) {
  const on = new Set(LAYERS.filter(l => l.on.includes(LETTER[detail] || 'f')).map(l => l.id));
  if (kind === 'ceiling') { on.add('services'); for (const l of ['furniture', 'fixtures', 'swings', 'overhead', 'dims-items']) on.delete(l); }
  if (kind === 'wall') { on.add('trim'); on.add('dims-heights'); }
  if (kind === 'above') on.add('names');
  if (detail === 'object') for (const l of ['site', 'services', 'exterior']) on.add(l);
  return on;
}

// ---------------------------------------------------------------- views
// View: what to draw. Every field but `kind` has a default (project.js fills them in and returns the full view).
//   kind    'plan' | 'ceiling' | 'section' | 'wall' | 'side' | 'above'     above = the outside from overhead: roof and site
//   detail  'floor' | 'room' | 'house' | 'outside' | 'object'     house = a section through every storey; object = any view of a thing that is not a building
//   storey  storey id (plan, ceiling, wall; a section with rooms picked)
//   rooms   [room id, ...]     picked rooms; [] = the whole floor
//   at      plan cut height above the storey's floor (default storey.cut, else 48)
//   cut     [[x, y], [x, y]]   section: where the cut runs, model inches
//   look    'left' | 'right'   section: which side of cut[0] -> cut[1] you look toward. Flip swaps it.
//   wall    index into roomWalls(model, rooms[0])      wall
//   side    id from model.sides                        side
//   era     era id, or 'both'  (both: what goes is drawn as going, what comes as new)
export const KINDS = ['plan', 'ceiling', 'section', 'wall', 'side', 'above'];
export const FLAT = ['plan', 'ceiling', 'above'];      // looked at from overhead: they have a north, not heights

// Which of the person's own dimensions belong to a view. Moving a cut sideways keeps them; turning it doesn't.
export function viewKey(v) {
  if (v.kind === 'side') return `side/${v.side}`;
  if (v.kind === 'above') return 'above';
  if (v.kind === 'wall') return `wall/${v.rooms[0]}/${v.wall}`;
  if (v.kind === 'section') {
    const [[x0, y0], [x1, y1]] = v.cut, a = Math.atan2(y1 - y0, x1 - x0) * 180 / Math.PI + (v.look === 'right' ? 180 : 0);
    return `section/${((Math.round(a) % 360) + 360) % 360}`;
  }
  return `${v.kind}/${v.storey}`;
}

// ---------------------------------------------------------------- paper
export const PAPERS = {   // inches, landscape; portrait swaps them
  letter: {name: 'Letter', w: 11, h: 8.5}, tabloid: {name: 'Tabloid', w: 17, h: 11}, archc: {name: 'Arch C', w: 24, h: 18}, archd: {name: 'Arch D', w: 36, h: 24},
};
export const SCALES = [   // paper inches per real foot
  {id: '1-32', name: '1/32" = 1\'-0"', k: 1 / 32}, {id: '1-16', name: '1/16" = 1\'-0"', k: 1 / 16}, {id: '3-32', name: '3/32" = 1\'-0"', k: 3 / 32},
  {id: '1-8', name: '1/8" = 1\'-0"', k: 1 / 8}, {id: '3-16', name: '3/16" = 1\'-0"', k: 3 / 16}, {id: '1-4', name: '1/4" = 1\'-0"', k: 1 / 4},
  {id: '3-8', name: '3/8" = 1\'-0"', k: 3 / 8}, {id: '1-2', name: '1/2" = 1\'-0"', k: 1 / 2}, {id: '3-4', name: '3/4" = 1\'-0"', k: 3 / 4}, {id: '1', name: '1" = 1\'-0"', k: 1},
];
export const PENS = {cut: 0.5, profile: 0.35, object: 0.25, fine: 0.13, symbol: 0.18, dim: 0.13};   // mm on paper; screen px = mm * 3
export const DISCLAIMER = 'Drawn from the model. Not a survey, not a permit drawing: check on site before you build or buy.';

/* ---------------------------------------------------------------- the Drawing
One view as flat geometry, in inches on the page: u right, v up, real size. Text and arrow sizes are
not in it (they are paper sizes; the renderer picks them).

@typedef {[number, number]} P
@typedef {'measured'|'stated'|'estimated'|'unknown'} Basis
@typedef {Object} Drawing
  v:1, view: View (filled in), key: viewKey(view), title: string ('First floor plan'), subtitle: string ('Cut 4' above the floor'),
  bounds: [u0, v0, u1, v1]   the building in this view, without dimensions
  page: {right: [x,y,z], up: [x,y,z], away: [x,y,z], origin: [x,y,z]}   model point = origin + right*u + up*v (+ away*w)
  prims: Prim[]              in drawing order
  chains: Chain[]            what to dimension automatically
  levels: Level[]            floor, ceiling and roof heights (vertical views)
  notes: string[]            what is missing or assumed ("Wall thickness is not in the data")
  counts: {[basis]: number}  how many things of each basis are in it
  sure: {[opening id]: {e:P, u:Basis, sill:Basis, head:Basis, mid:number}}   openings with a part less sure than the rest; e: along the wall, on the page
  quick: boolean             true = cut only, while a line is being dragged

Every Prim has  t, layer, id (of the thing it draws, or null), basis, and optionally change: 'new' | 'gone'
  {t:'fill', loops:P[][], fill:'poche'|'room'|'glass'|'thing'|'ground', edges?:Basis[]}     NONZERO rule; edges: each edge of loops[0] when they differ (a room)
  {t:'line', pts:P[], w:'cut'|'profile'|'object'|'fine'|'symbol', close?:true, dash?:'overhead'|'centre'}
  {t:'arc', c:P, r:number, a0:number, a1:number, w}                         degrees, counterclockwise a0 -> a1
  {t:'text', at:P, text:string, size:'name'|'area'|'note'|'tag', room?:id, fit?:number}   fit: width there is, inches

@typedef {Object} Chain   stops in order along one straight line; neighbours get a dimension between them
  layer: 'dims-overall'|'dims-rooms'|'dims-openings'|'dims-heights'|'dims-items'
  dir: P                    unit vector the chain is measured along
  out: P|null               unit normal to push the chain off the drawing; null = drawn where it is, inside a room
  tier: number              0 nearest the building; bigger tiers stack further out
  stops: {p:P, basis:Basis, id?:string}[]      at least two

@typedef {{v:number, name:string, short:string, z:number, basis:Basis}} Level    short: for a narrow drawing

@typedef {Object} Dim     one dimension, laid out (dims.js makes them; the renderers draw them)
  layer, a:P, b:P           what it measures
  la:P, lb:P                the dimension line's ends
  value:number              inches along the line
  text:string               "12'-4 1/2\"", "±12'-4\"" when isEstimate(basis)
  basis:Basis, mine?:number index in the person's own list, for tap to move or remove
@typedef {{a:P, b:P, off:number, axis:'free'|'h'|'v'}} MyDim    what the URL carries
*/
