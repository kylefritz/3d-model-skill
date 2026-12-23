# The example house: instructions for an AI agent

You have been pointed at a measured, parametric 3D model of a house and asked to work with it: a
furniture plan, a new opening, another cladding, a cost estimate, a drawing. This file says what
the model is and how to build on it without breaking it. It is served at {{url}}/agents.md and is
`AGENTS.md` in the kit ([{{kit}}]({{kit}})). Built from {{version}}.

This house is made up (no real address). It is the working example of
[kylefritz/3d-model-skill](https://github.com/kylefritz/3d-model-skill); copy this file's shape for
a real model and replace every fact.

## What this is

- **The house.** A two-storey brick rowhouse, 16 ft wide and 32 ft deep, with a rear wing against
  the east party wall, a front porch and a small back yard.
- **The model.** Real forms built by code from numbers: walls with thickness, openings cut and
  filled, floors, stairs, roofs, a porch. It is not a scan mesh.
- **The options.** Four claddings, eight paints, porch colours and sliders (depth, roof pitch,
  guard height), three sliding doors at their makers' sizes; an existing and a proposed state.
- **The viewer.** {{url}}: orbit, Walk, a mini map, reference photos laid over the model,
  construction drawings for whatever is on screen, and (on the Cloudflare host) a Comment button.

## Getting the data

Every file below is at {{url}}/ plus its path, and all of it is one zip, [{{kit}}]({{kit}}). The
site is public, so a plain fetch works. `kit/manifest.json` lists each file with its size and
SHA-256. The whole source is in the repository above.

## Frame and units

- **Origin**: the outside face of the front wall, at the west party line, at first-floor finished
  floor.
- **+x** along the facade (project east). **+y** from the front wall toward the yard. **+z** up.
- **In the YAML**: feet and inches as written on a tape sketch (`16'`, `2' 6"`). The build
  converts to inches once on read and to metres once on export.
- **In `controls.json` and the GLBs**: metres. The GLBs are Y up, as glTF requires: glTF
  (x, y, z) = model (x, z, -y). Blender's importer turns them back to Z up.
- **North**: `controls.json` `site.y_bearing` is the compass bearing of +y in degrees (300 here),
  and `site.anchor` is the latitude and longitude the sun is computed for.
- Nominal lumber is not actual: a 2x6 is 1.5 x 5.5 in. The data uses actual sizes.

## Files

{{files}}

Where to look: a dimension and where it came from, `data/house.yaml`; what a parameter changes,
`data/options.yaml` then `controls.json` `sections` and `slots`; rooms and their floors,
`controls.json` `minimap`; rooms, walls and openings in inches with how sure each one is,
`data/diagram.json`; the house on paper, `drawings/` (one PDF at true scale, DXFs in inches); lumber
quantities, `drawings/takeoff.json`.

The drawings are prepared for permit review: not a survey, not engineered, not sealed. A size marked
± is an estimate. Don't pass one on as ready to build from.

## Measured and estimated

Every block in `data/house.yaml` has a `source`: **tape** (measured by hand), **scan** (read off a
LiDAR scan, good to about 1 in), **drawing**, **spec** (a manufacturer's sheet) or **estimate**
(judged, not measured). Carry the source with any number you quote, and do not turn an estimate
into a fact. If a plan depends on a clearance, say which tape measurement confirms it and do not
call the plan buildable until it is taken. Paint colours are the makers' published RGB: a screen
is not a paint chip.

## Making a drawing

{{url}}/diagrams/ draws any room, floor, section or side with its dimensions, and the address holds the whole
drawing, so you can hand your person a link instead of a picture. Coordinates are inches in the model frame.

- `{{url}}/diagrams/#r=kitchen`: the kitchen, from overhead. `r=living,dining` for two rooms, `s=second` for a floor.
- `#v=section&c=96,-60,96,560`: a section along that line. `f=1` looks the other way. `v=wall&r=kitchen&w=1`: one wall.
  `v=side&e=front`: a side. `v=above`: the roof and the yard.
- `&d=plan/first:72,540,180,540,18,h`: a dimension of your own between two points, 18 in off, horizontal.

Ids are in `data/diagram.json`. The rest is in `docs/diagrams.md`, "URL state". It is not a survey and not a permit
drawing: an estimated size is dashed and starts with ±, so say so when you quote one.

## Comments

On the Cloudflare host the viewer has a Comment button: people tap parts to drop numbered pins,
draw, write a note and send it; the model's keeper answers under the note.

- `GET api/comments?model=example-house` lists the notes and their replies.
- `POST api/comments` leaves one (the JSON the viewer sends is in the repository's
  `docs/comments.md`). Ask the person you work for before you post, and say an AI wrote it.
- On GitHub Pages there is no server, so there are no comments: open an issue on the repository.

## Conventions

- **Data first.** The house is the YAML; the GLBs, the drawings and the viewer are built from it.
  Nothing is hand-edited in the outputs.
- **A source for every value.** New numbers say who measured them, with what, and when.
- **Real forms, not scan meshes.** Scans and photographs are for measuring and checking.
- **Colours come from a maker's chip or a sampled photograph**, never a colour name.
- **One contract.** `controls.json` is what the generator and the viewer both read; an option is
  added in `data/options.yaml`, never in the viewer alone.
- **No people, no private detail** in anything published.

## Building on it

- Work in the model frame and say which units you use in every file you make.
- **Layer, do not edit.** Put a furniture plan or a proposed wall in its own file with
  `kind: proposed` and who asked for it, and its own GLB or SVG over the base. Leave the base files
  as they are, so your work survives the next rebuild.
- Refer to parts by their ids and node names; they are stable across rebuilds.
- To add geometry to the scene, load `model/house.glb` plus the option GLBs the chosen values name
  in `controls.json` `slots`, and add nodes of your own.

## Proposing changes

You cannot change the published model; its keeper rebuilds it from the YAML.

- **A wrong number, or a new measurement**: leave a comment on the part (or open an issue) with
  the value, how it was measured and when. A tape measurement beats an estimate.
- **A bigger change**: edit a copy of the YAML, keeping a `source` on every value, and send the
  changed file or a diff with the version you started from (`kit/manifest.json` `built_from`). With
  access to the repository, open a pull request: `make check` must pass.
- **A proposal, not a correction**: send it as its own layer; it is shown as an option beside the
  existing house, not drawn into it.
