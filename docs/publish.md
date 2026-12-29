# Publish: a static site, two ways

The viewer is plain files: `index.html`, `app.js`, `style.css`, three.js vendored in
`site/vendor/` (MIT, license included), and the GLBs and `controls.json` that
`make build` writes. No server, database or keys. Anything that serves a folder works.
Here are two good ones. The viewer's comments are the one extra: on Cloudflare they add a
small Worker and a free D1 database ([comments.md](comments.md)).

| | GitHub Pages | Cloudflare Workers |
| --- | --- | --- |
| Setup | One setting, then push | A Cloudflare account and `wrangler` |
| URL | `you.github.io/repo` | Your own domain, or `name.you.workers.dev` |
| Builds | In GitHub Actions on every push | On your machine (or CI if you add it) |
| Good for | An open-source example, a demo | A real house you'll keep revising, behind your own domain |
| Comments | No (static only; the button hides) | Yes: a Worker and a free D1 database |
| Cost | Free | Free (static assets don't count as requests) |

## GitHub Pages

This repo deploys itself with `.github/workflows/pages.yml`: on every push to `main` it
builds the site, runs the checks in that file, then publishes `site/`. Pull requests
build and check without deploying.

For your own copy:

1. Push the repo to GitHub.
2. **Settings → Pages → Build and deployment → Source: GitHub Actions.** Or from a terminal:
   ```
   $ gh api -X POST repos/OWNER/REPO/pages -f build_type=workflow
   ```
3. Push to `main`. The Actions tab shows the URL when the deploy step finishes.

The built GLBs are not committed. The YAML is the source and CI builds the site, so the
deployed model is always one the checks passed.

A private repo needs a paid GitHub plan for Pages. Everything else here works on free.

Docs: [custom workflows for Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages).

## Cloudflare Workers (static assets)

`wrangler.jsonc` points Workers at the same folder, with a small script in front of `/api/*`
for the viewer's comments ([comments.md](comments.md)):

```jsonc
{
  "name": "3d-model-skill",
  "compatibility_date": "2026-10-30",
  "main": "worker/index.js",
  "workers_dev": false,
  "preview_urls": false,
  "observability": { "enabled": true,
                     "logs": { "enabled": true, "invocation_logs": true, "head_sampling_rate": 1 },
                     "traces": { "enabled": true, "head_sampling_rate": 1 },
                     "issues": { "enabled": true } },
  "assets": { "directory": "./site", "binding": "ASSETS", "not_found_handling": "none",
              "run_worker_first": ["/api/*"] },
  "d1_databases": [{ "binding": "DB", "database_name": "3d-model-comments",
                     "database_id": "<your-database-id>", "migrations_dir": "worker/migrations" }]
}
```

```
$ make check
$ npx wrangler@4 login                          # once
$ npx wrangler@4 d1 create 3d-model-comments    # once; paste the database_id into wrangler.jsonc
                                                # once; put your domain in "routes" (below)
$ make deploy-cloudflare                        # migrations, then deploy -> https://house.example.com
```

No comments wanted: delete the `d1_databases` block. Only `/api/*` runs the script, so the
static files are still served as assets (free, not counted as requests).

**Give it one address.** Put your domain in a route. Its DNS has to be on Cloudflare, which
creates the record and the certificate:

```jsonc
"routes": [{ "pattern": "house.example.com", "custom_domain": true }]
```

The hostname can't already have a CNAME record. Delete it first. No domain? Set `workers_dev`
to `true`, and the site is at `https://3d-model-skill.<you>.workers.dev`. With neither, the
deploy ends in "No targets deployed" and nobody can open it. Don't turn on `workers_dev` or
`preview_urls` beside a domain that has a sign-in: the sign-in doesn't cover those addresses.

**Logs, traces and issues are on from the first deploy**, so the record is there when something
breaks: your Worker's Observability tab in the dashboard, or `npx wrangler@4 tail 3d-model-skill`.
Keep all three keys, because `enabled` alone turns on only the logs. Static files are served
without running the script, so they don't show up there.

Running from CI or an agent's shell: create an API token with the "Edit Cloudflare
Workers" template and set `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` in the
environment. Keep the token out of git (direnv and an ignored `.envrc` work well).

Docs: [static assets](https://developers.cloudflare.com/workers/static-assets/),
[custom domains](https://developers.cloudflare.com/workers/configuration/routing/custom-domains/).

## Compression

A GLB is mostly vertex positions and normals, and flat faces repeat the same normal three
times, so it compresses very well. The demo's `model/house.glb`, measured 2026-11-04:

| | Bytes |
| --- | --- |
| As built | 512 KB |
| gzip | 57 KB |
| brotli | 28 KB |
| `gltf-transform meshopt` | 107 KB |
| meshopt, then brotli | 12 KB |

All 74 GLBs on the site are 13.7 MB as built and 2.5 MB gzipped.

Two layers, and they stack:

1. **Transfer compression** (gzip or brotli). The host does this, so you change nothing
   in the files, but you have to check that it happens:
   ```
   $ curl -sI -H 'Accept-Encoding: gzip, br' https://you.github.io/3d-model-skill/model/house.glb | grep -i content-encoding
   content-encoding: gzip
   ```
   - **GitHub Pages** gzips `model/gltf-binary`. Nothing to do.
   - **Cloudflare** compresses HTML, JS and CSS but not `model/gltf-binary`, which isn't on
     its [list of compressed types](https://developers.cloudflare.com/speed/optimization/content/compression/).
     A real house measured on Workers static assets went out raw. Add a
     [compression rule](https://developers.cloudflare.com/rules/compression-rules/) for
     that content type on your zone (custom domains only; `workers.dev` can't take rules).

2. **Geometry compression**, inside the file:
   ```
   $ bunx @gltf-transform/cli@4 meshopt in.glb out.glb
   ```
   This quantizes positions to 16 bits (under 1 mm across a 40 m site) and packs the
   buffers with [meshoptimizer](https://meshoptimizer.org/). It works on any host, and the
   output still gzips. three needs the decoder:
   ```js
   import { MeshoptDecoder } from './vendor/meshopt_decoder.module.js';
   loader.setMeshoptDecoder(MeshoptDecoder);
   ```
   [Draco](https://google.github.io/draco/) compresses a little harder, but its decoder
   is a ~300 KB WASM download. For a house made of boxes, meshopt wins.

   Use `meshopt`, not `optimize`. `optimize` also runs `dedup`, `join` and `flatten`,
   which merge same-colored materials and same-material meshes. The viewer recolors by
   material name and moves nodes by name, so those merges break the parameters without
   any error. Run the drawings-vs-GLB check on the compressed file, since quantizing
   moves vertices by up to a millimeter.

If the host won't compress `model/gltf-binary` and you can't add a rule, compress it yourself:
keep a `house.glb.br` made with `brotli -q 9` next to the GLB, and have whatever serves it
(a Worker, your app) send that copy with `Content-Encoding: br` and `Content-Type:
model/gltf-binary` to a browser whose `Accept-Encoding` has `br`, and the raw file otherwise.
Serve the `.br` only while it matches the GLB beside it (compare a hash), or a rebuild ships a
stale model.

The demo ships only layer 1. Its first load is 0.7 MB before gzip and under 100 KB after,
so layer 2 would save tens of KB at the cost of a build step and a vendored decoder. A
scanned or textured house, or a big Blender export, is where layer 2 pays off.

## The first picture sooner: say what the page needs

A page built from ES modules finds its files one layer at a time. The browser reads `index.html`,
then `app.js`, and only then learns that `app.js` imports `GLTFLoader.js`, which imports
`BufferGeometryUtils.js`. The model isn't asked for until all of that has arrived and run. On a
phone every layer is another trip to the server, 150 ms or more, before a byte of the model moves.

`tools/preload_hints.py` reads the page, follows every static `import` however deep, and writes
the list of scripts into `<head>` so all of them start at once:

```
$ python3 tools/preload_hints.py site/index.html
preload_hints: site/index.html: wrote 12 modules
```

```html
<script type="importmap">{"imports":{"three":"./vendor/three.module.js"}}</script>
<!-- preload:start (tools/preload_hints.py writes these; make build keeps them current) -->
<link rel="modulepreload" href="vendor/three.module.js">
<link rel="modulepreload" href="vendor/GLTFLoader.js">
…
<!-- preload:end -->
```

- **Modules** are found for you. `import("x.js")`, which loads later, is left out on purpose.
  The example loads its GLB exporter that way, on the first "Download this design": 19 KB that
  most visits never need.
- The block goes right after the import map. A module preloaded before the map can't have its
  `"three"` looked up, and the page stays blank; the script refuses a page laid out that way.
- `make build` rewrites it and `make check` fails when it is out of date (`--check`, which reads
  only the page and its scripts, so it runs before any build). It changes nothing outside its two
  marker comments.
- It saves trips, not bytes.

**Scripts only. Don't preload the model or data with `<link rel="preload" as="fetch">`.** It looks
like the same idea, and in Chrome it works: the model starts with the page and the later `fetch()`
picks it up. Safari never hands such a file to the `fetch()` that asks for it later. It asks the
server again, and if the first copy is still arriving, as a model on a phone is, it downloads the
whole file a second time. An earlier version of this script wrote those lines (`--fetch`); the
option is gone, and the script now refuses a page that has such a line by hand.

Measured on the example house with a slow server that counts what it sends (150 ms a trip,
9 Mbit/s, median of three first visits each, Playwright's Chromium and WebKit):

| page | Chromium | WebKit | sent, Chromium | sent, WebKit |
|---|---|---|---|---|
| no hints | 3.1 s | 3.3 s | 1.23 MB | 1.22 MB |
| scripts only (what the script writes) | 2.9 s | 3.3 s | 1.23 MB | 1.22 MB |
| scripts, model and data (`as="fetch"`, removed) | 2.4 s | 3.3 s | 1.23 MB | **1.71 MB**, three files twice |

So the script list is safe everywhere but worth little by itself on a first visit here (0.1 s in
Chromium, nothing in WebKit; on a return visit WebKit shows the model at 2.4 s instead of 3.2 s).
Most of the gain was the model starting early, and that needs a way that works in both engines:
start the `fetch()` in the page's head and hand the same response to the loader. Measure any such
change in WebKit as well as Chromium, counting requests and bytes at the server, not only time.

## Size, stats and the work log

A big model is fine. Don't decimate, simplify or split it to make it smaller: that throws away
detail someone measured. Send it compressed (above) and keep the size where people see it.
Uncompressed float geometry shrinks about 4x with brotli; one 23 MB model went out under 6 MB.

- **Stats.** `make build` ends by writing `site/stats.json`: for every GLB its bytes, gzip and
  brotli size (brotli only when the `brotli` CLI is installed), triangles, vertices, draw calls,
  materials, textures and scan points. `tools/glb_stats.py` reads only the GLB's header and JSON
  chunk, standard library only. `make stats` prints the same table.
- **The viewer shows it.** "Model details", folded at the bottom of the panel, sums the files the
  current choices load (shell, each slot, the scan layer when it's on), says what goes over the
  wire, and gives every option's total. Over 15 MB or 1,000 draw calls it adds a plain hint
  that a phone will take longer. A hint, never a cap.
- **The work log.** `model/worklog.yml` lists the Claude Code sessions that built the model and
  their tokens by model, lead and workers apart. After a session:
  ```
  $ make tokens SESSION=<id prefix> TITLE="rear door options, round 2"
  $ uv run tools/session_tokens.py --show
  ```
  It finds `~/.claude/projects/*/<session>.jsonl` (the lead) and the subagent transcripts under
  `<session>/` (the workers), counts each message once, and appends an entry (re-running replaces
  it). `--from`/`--to` keep a window of a session that also did other work. The build prices it
  into `stats.json`, and the viewer shows a table with an **API list-price equivalent**: work on
  a subscription isn't billed that way, so it's labelled an equivalent, not a cost. The prices
  are one dated dict at the top of `tools/session_tokens.py`. They go stale, so check them. A
  model it doesn't know shows its tokens and a `+` on the cost.

The worklog is published with the site when it exists. Leave it out of a public repo if the
session titles say more than you want to share.

## Startup: shaders, not megabytes

A page can be small and still freeze when it opens. Every different *kind* of material is its own shader
program: see-through or not, textured or not, shadowed or not, one-sided or two. The browser compiles
each before the first picture. One owner's
[apartment walkthrough](https://www.reddit.com/r/ClaudeCode/s/GuK6YAb5w2) (December 2026, their
figures) froze for 16.4 s at 93 MB; loading room by room (25 MB to enter) and going from 66 material
variants to about 30 brought that to 2.6 s.

```
$ uv run tools/startup.py http://localhost:8000/ https://another.example/ --phone
```

It opens each page three times in a fresh browser and counts from outside, so any three.js page works:
programs, how many came late (a stutter after the page looks ready), the longest freeze, bytes. **Hold
programs and bytes to a limit. Compare times only with each other**, on one machine, before and after.
The example compiles 6 programs on a Mac and 8 in CI, which holds it to 12: leave yours that kind of room.

When the count is high:

- Colors are free, kinds aren't. Two paints share a program; the same paint with and without a texture
  doesn't.
- Turning a shadow-casting light on, or changing how many lights there are, recompiles everything it
  shines on. Keep a fixed set and change brightness.
- `await renderer.compileAsync(scene, camera)` before the first render lets the browser compile without
  blocking, where it can.
- Load what's behind a closed door after the first picture.

**Many lamps.** Each live light is worked out again for every pixel, so a house with a lamp per fixture
crawls on a phone. The same walkthrough has no live lights: it baked 21 groups of lamps in Cycles, each as
white light, and blends the pictures (texture x color x brightness) into one, only when a switch changes.
That gives soft shadows and dimmers for almost nothing per frame. It costs a second set of UVs, a bake
after every change to a wall, and textures to download, so it suits a finished room and not a design with
options. This repo doesn't do it.

## Is the live site what you built?

Two checks close the loop after a deploy:

- **Fingerprint.** `controls.json` carries `source_sha256`: a hash of `model/*.yaml`,
  `build.py` and `drawings.py`. `make check` fails if it doesn't match today's sources, so
  you can't publish a stale export by accident.
- **Byte for byte.** `tools/verify_live.py` fetches every file of the deployed tree from
  the live URL (cache-busted, retrying while the CDN catches up) and compares hashes.
  The workflow's `verify` job runs it against the exact artifact it deployed.

```
$ uv run tools/verify_live.py https://you.github.io/3d-model-skill/
ok   121 files live and identical; sources de7963a80377
```

## Before you publish a real house

- **Strip private notes.** Correspondence, addresses, lock models, alarm panels: none of
  it belongs in a GLB anyone can download. Export only geometry and a contract.
- **Weight.** The demo's `check.py` keeps its first load under 6 MB, because a made-up house
  of boxes has no reason to be bigger. A real one may be: raise the budget rather than cut
  detail, serve it compressed, and let "Model details" say how big it is.
- **Look on a phone.** Every control should work with a thumb, and Walk should work
  with the joystick.
