# Which model, which tool

The rules are in the skill, "Keep it cheap". This page has the reasons and the figures, which
date.

## Route by who can check the result

| The job | Send it to | Because |
| --- | --- | --- |
| Exact numbers in, and a script that passes or fails what comes out | the cheaper model | The check catches a bad result, so all you risk is a retry |
| Batch edits, renames, pulling facts out of spec sheets into YAML | the cheaper model | Same, once the check exists. Write the check first |
| Hard drawings, old or hand-drawn plans | the larger model | A misread dimension passes every check downstream |
| An ambiguous brief, a design judgment | the larger model, after the [brief](brief.md) | No script knows what the owner meant |
| Long jobs, and anything that edits a master file or deletes | the larger model | Mistakes compound, and some can't be undone |

A cheaper model that needs three retries isn't cheaper. Log both (`make tokens`) and compare cost
per finished part.

**Limits that must hold go in permissions and gates, not prose.** "Don't touch the scans" in a
brief is a request. A deny rule, a read-only folder, a branch that needs review, a check that
fails the build: those hold whichever model runs.

**Checks finish in about a minute.** One that takes ten gets skipped, or keeps a session waiting.
Split it, or run the slow part once at the end.

**Check the file you ship.** Open the exported GLB, STEP or PDF and measure that. A model that's
right in memory can be wrong on disk: colors rounded, normals dropped, units off by 25.4.

**Prove the check on something broken.** Reverse the slider, lift a post an inch, crop the frame.
A check that has never failed hasn't been tested.

## A standalone CAD tool, or this

[Claude 3D Builds](https://support.claude.com/en/articles/19151300) (beta, December 2026) and
tools like it make a part you can print or send out: a bracket, a hook, a template. It opens STEP,
STL, 3MF and OBJ and exports STL, 3MF and STEP.

- **Good for** one small part that stands alone, with its dimensions known. Model the part there,
  then place it here with its size and its source.
- **Not for measured house geometry.** Walls, openings and porches need sources, options, drawings
  and a frame shared with the scans, and one set of numbers behind all of it.
- **A scan can't become STEP.** Meshes don't export to it. A STEP file for a shop is rebuilt from
  the numbers as real boxes, extrusions and holes, and it can keep traces of parts you deleted, so
  read it before you send it.

## December 2026: the figures behind the routing

These will date. None of them measured a building, a scan or a web viewer, so they support the
habit of checking, not a claim that a model will get your house right.

- **BenchCAD 2.1, with tools, Max effort:** Opus 5.6 91.4, Sonnet 5.6 82.0, Opus 5.5 65.3. Mean
  partial credit over 100 problems and five runs, so not a pass rate. Run by Anthropic with the
  benchmark's scorer ([system
  card](https://www.anthropic.com/document/claude-opus-5-6-sonnet-5-6-system-card), 8.13.2).
  Without tools the gap is wider: 89.5, 64.5, 49.0.
- **Exact specs:** 36 of 36 runs passed, four parts by three models by three runs, and Sonnet 5.6
  cost least on every part (median $0.24 to $0.45, against $0.30 to $0.98 for Opus 5.6). Run by
  [Digital Applied](https://www.digitalapplied.com/blog/claude-opus-5-6-3d-modeling-agentic-work),
  an agency, which says three runs can't rank models that all pass. Nothing was printed, and vague
  briefs weren't tested.
- **Checks that find things:** in the same article's one scene, a script for intersecting objects
  found four, and Opus 5.6 fixed them.
- **Limits crossed:** about 3.9% of replayed sessions for Opus 5.6, 3.1% for Sonnet 5.6, 2.9% for
  Opus 5.5. Around 20,000 internal agent sessions, graded by a model; most cases were soft limits
  a user had set (system card, 6.5.3.1). That's the case for gates over prose.
- **Polish costs:** Anthropic's [prompting
  guide](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-5-6)
  says adding "Make visuals look better." to the request improves most visuals from Opus 5.6, for
  15 to 40% more output tokens and a longer wait. Use it on the last round, not the first.
- **Prices** are in `tools/session_tokens.py`, with the date they were checked.
