# Look, fix, look again

Checks prove the numbers. They don't see a rail that stops in the air or a wall with stripes in
it. So every change to what a model looks like goes round this loop at least twice, and the rounds
are written down.

```
make look ROUND=1        # with `make serve` running: the review set -> out/look/round-1/
  read every sheet, name every defect in model/looks/<date>-<slug>.yaml
  fix them, rebuild
make look ROUND=2        # the same set again: this round shows the fixes
make check               # the record is complete
```

It takes seconds, so there's no reason to shoot part of it. `ONLY="back top"` is for while you
work on one thing.

## Shape first, in gray

`make clay` shoots the same set with every solid in one flat gray, into `out/look/clay/`. Do it when
the walls, openings and big pieces are in and before anyone picks a color. Color hides a door that is
too short and a sofa that is too deep, and a client talks about the paint. Settle proportions and
[walkways](walkways.md) on the gray sheets, then materials, then lamps where the real fixtures are.
It is never one of the two rounds: nobody has seen the colors.

## The review set

`tools/look.py` works out every camera from the model on the page, so nobody picks flattering
ones:

| Sheet | Shots |
| --- | --- |
| outside | the four corners, front and back, neighbors hidden |
| above | the top, a plan per floor (each view with a `section`), front and back at dusk |
| rooms | every room of the mini map, from its corner at eye height |
| photos | each reference photo beside the model from the same camera |
| phone | the page itself on a phone, panels and all |

Sheets are at most 1568 px, six tiles each, every tile labelled with its name. The tool exits 1 on
what a script can see:

- the subject less than 8% from an edge of the frame (it aims for 10%, measured by projecting the
  model's own vertices)
- a subject that's nearly black, counted on its own pixels, so a bright sky can't hide it; a frame
  that's all one color
- a room shot with something right in front of the camera
- a file the page couldn't load, or an error in its console. The viewer carries on without a porch
  that didn't download, and the picture looks fine to anyone who doesn't know there's a porch
- a reference photo it couldn't shoot, or an `ONLY` name that isn't a shot

Green means the pictures are worth reading, no more.

The subject is everything except ground, streets, fences and neighbors. A material worn by both,
like concrete, counts within 2.5 m of the house. `--context`, `--mixed` and `--hide` change the
lists. **They decide what "cropped" means**: a part listed as scenery can be cut off and nothing
fails. The tool prints the scenery each round cuts near the house; if a name there is part of the
house, take it off the list. Another viewer needs `window.viewer` with `THREE, scene, camera, renderer, root, contract`,
and `display`, `applyLight`, `setState` for dusk and for the photos' era.

**The sheets go in the pull request.** Sheets with private photos never do: those are only shot
with `--private`, and land in `round-N/private/`.

## Common misses

Go down this list on every sheet. A defect record uses these names (or `other`).

- **cropped subject**: a roof, a step or a shade cut off by the frame.
- **floating part**: a gap under a post, a shelf with nothing behind it.
- **missing support**: the stem, bracket, post or end wall that would hold it. A rail that stops
  in the air.
- **faceted curve**: a round thing with corners you can count.
- **black interior**: a room, ceiling or cabinet too dark to read. A dark tile is a bug, not a
  mood.
- **z-fighting stripes**: two faces in one plane. Stripes or specks that change with the angle.
- **inside-out face**: you see through a wall from one side only.
- **part through a wall or ceiling**: a liner, a lintel, brick showing in the plaster.
- **door that cannot open**: no doorway, no swing, or a panel that hits something. `make geometry`
  sweeps the ones that move.
- **roof visible past the ceiling**: a band of roof or sky over a partition.
- **unlit night view**: lights that light nothing, windows that stay dark.
- **mirrored or buried lettering**: a sign read from behind, or sunk in its board.
- **stand-in that reads cheap**: a ball for a shrub, a green slab for a hedge.

## The record

`model/looks/<date>-<slug>.yaml`, one per piece of work. `out/look/round-N/round.yaml` is the
round, ready to paste.

```yaml
title: Porch rail, both sides
rounds:
  - round: 1
    date: 2026-12-22
    source: "1f0c9a2be771"          # what the model was built from
    views: [corner-front-left, ...] # what was shot
    looked_at: All five sheets, then the porch corner at twice the size.
defects:
  - name: side-guards-stop-short
    miss: missing support
    where: [corner-front-left, first-floor-plan]
    found: 1
    status: fixed                   # or `handed on` with `to:`, or `estimate, not fixed`
    seen_fixed: 2                   # the round that shows it
    why: The run ended a foot from the wall.
```

- **At least two rounds.** The first and the last cover the whole set; one in between may re-shoot
  only what changed. The round that shows a fix has to have shot that view.
- **A round that finds nothing says what was looked at.** "Fine" isn't an answer.
- **Three rounds on one surface, then stop** and call it an estimate, with the reason. Tuning a
  measured wall until it looks right is the failure to avoid.
- **Nothing stays open.** Fix it, hand it on with `to:` and the issue or pull request that has it
  (`"#12"` or a link; "later" is refused), or say why it stays.
- **No defects is an answer you give**: `defects: []`. A record without the key fails.
- **Write down the ones you missed, too.** If round 2 finds what round 1 should have, say so.

`make check` reads the records: rounds, coverage (the newest one against the model as built, so a
new room is a room nobody has looked at), and every defect closed or explained. It refuses a
round whose words are the last round's, and it says when the
model has changed since the last round. It can't tell whether anyone looked. A filled form proves
nothing; the sheets in the pull request are what a reviewer goes by.

The example's own record is
[2026-12-22-example-house.yaml](../model/looks/2026-12-22-example-house.yaml). Every check was
green when it was started, and it lists sixteen defects. Rounds 1 to 3 found them; round 4 shows
the last ten fixed.
