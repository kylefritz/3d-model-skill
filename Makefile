.PHONY: build hints-check geometry drawings diagram-data test-diagrams break-diagrams sheets test-sheets scan-sheets kit check check-drawings serve shots look tours test-viewer test-controls test-minimap test-photos refs render-refs demo-scan deploy-cloudflare stats sheet tokens comments dev

# what site/index.html always loads with fetch(), so the browser can start on it with the page (docs/publish.md)
PRELOAD = --fetch controls.json --fetch stats.json --fetch model/house.glb

build:            ## model/*.yaml -> site/model, site/options, site/controls.json, site/refs (the reference photos)
	uv run model/build.py
	python3 -B tools/preload_hints.py site/index.html $(PRELOAD)

hints-check:      ## is the committed page's preload list current? Runs first in `make check`, before `build` rewrites it
	python3 -B tools/preload_hints.py site/index.html --check $(PRELOAD)

geometry: build   ## do the parts fit: overlaps, floating parts, doors that hit something, faces that flicker (docs/geometry-check.md)
	uv run model/geometry.py

.PHONY: walkways startup clay
walkways: build   ## can you walk through it: the widest way between rooms, furniture in and out (docs/walkways.md)
	uv run model/walk.py

startup:          ## with `make serve` running: shader programs, freezes and bytes before the first picture (docs/publish.md)
	uv run tools/startup.py http://localhost:8000/ --max-programs 12

clay:             ## with `make serve` running: the review set in flat gray, for shape alone (docs/look.md)
	uv run tools/look.py http://localhost:8000/ --clay

drawings: build   ## site/drawings: SVG sheets, cut list, buy list (same numbers as the model)
	uv run model/drawings.py

diagram-data: build ## site/data/diagram.json: the house as data, rooms, walls, openings and how sure (docs/diagrams.md)
	uv run model/diagram.py

sheets: drawings diagram-data ## site/drawings/set: the drawing set, cover to schedules, SVG, PDF and DXF (docs/drawings.md)
	uv run tools/drawing_set.py model/sheets.yaml

test-sheets: sheets ## the drawing set's check, then the check checked: break a copy fifty ways
	uv run tools/drawing_set.py model/sheets.yaml --check
	uv run tools/test_drawing_set.py

scan-sheets: build ## site/scan/sheets: the scan beside the model, linked from the viewer
	uv run tools/scan_sheets.py --out site/scan/sheets

kit: sheets scan-sheets   ## site/agents.md, llms.txt and kit/<name>-agent-kit.zip from handoff.json: what another person's AI needs to build on the model
	python3 tools/agent_kit.py handoff.json

check: hints-check kit test-sheets ## spec sanity, door fit, option files, size budget, drawn = cut = bought, the key map, the mini map's picks, the camera solve, the agent handoff, the parts against each other
	uv run model/check.py
	uv run model/geometry.py
	uv run tools/test_geometry_check.py
	uv run model/walk.py
	uv run tools/test_walkways.py
	uv run tools/test_trace_plan.py
	node tools/check_keymap.mjs
	node --test tools/check_minimap.mjs
	node --test tools/check_compass.mjs
	node --test tools/check_diagram_*.mjs
	node --test tools/check_camera_link.mjs tools/check_map_walk.mjs tools/check_footing.mjs
	python3 -B tools/test_diagrams_sync.py
	python3 -B tools/diagrams_sync.py site/diagrams --check --data site/data/diagram.json --page site/index.html
	uv run tools/check_refs.py
	uv run tools/test_look.py
	uv run tools/look.py --check
	python3 tools/agent_kit.py handoff.json --check
	python3 -m unittest tools/test_agent_kit.py
	python3 -B tools/test_preload_hints.py

check-drawings:   ## with `make serve` running: readable labels, then PDFs
	uv run tools/check_drawings.py http://localhost:8000/drawings/ --pdf

serve: sheets scan-sheets   ## http://localhost:8000
	python3 -m http.server 8000 --directory site

shots:            ## README images from a running `make serve`
	uv run tools/screenshots.py http://localhost:8000/ docs/img

look:             ## with `make serve` running: the review set, tiled into sheets to read, in out/look/round-N (ROUND=2, ONLY="back top")
	uv run tools/look.py http://localhost:8000/ $(if $(ROUND),--round $(ROUND)) $(if $(ONLY),--only $(ONLY))

test-viewer:      ## drive a running `make serve` on an emulated iPhone
	uv run tools/check_viewer.py http://localhost:8000/

test-controls:    ## the shared controls on a running `make serve`: keys, walk, view angle, help, joystick
	uv run tools/check_controls.py http://localhost:8000/

test-minimap:     ## the mini map on a running `make serve`: tap rooms and places, land in Walk on that floor (desktop and phone)
	uv run tools/check_minimap.py http://localhost:8000/

.PHONY: test-links
test-links:       ## the camera in the link on a running `make serve`: move or walk, reload, stand in the same place (desktop and phone)
	uv run tools/check_links.py http://localhost:8000/

test-photos:      ## reference photos on a running `make serve`: stand in one, the photo over the model, slider, prev/next, ?photo=; and the north indicator
	uv run tools/check_photos.py http://localhost:8000/

test-diagrams:    ## the diagrams: the math in node, then on a running `make serve` as a person uses them (desktop and phone)
	node --test tools/check_diagram_*.mjs
	uv run tools/check_diagrams.py http://localhost:8000/

break-diagrams:   ## does that check fail when it should? breaks the page eleven ways, one at a time, on its own server
	uv run tools/test_check_diagrams.py

refs:             ## list the reference photos in model/refs/*.yaml and what is refused (writes nothing)
	uv run tools/refs.py --check

render-refs:      ## with `make serve` running: re-render the example's stand-in photos from their cameras, then `make build`
	uv run tools/render_refs.py http://localhost:8000/

tours:            ## with `make serve` running: record every tour to docs/img
	uv run tools/record_tour.py http://localhost:8000/ 0 docs/img/tour-front-to-back
	uv run tools/record_tour.py http://localhost:8000/ 1 docs/img/tour-porch-options

demo-scan:        ## register a fake scan to the model, no phone needed
	uv run tools/register_scan.py --demo --out out/demo

stats:            ## size (raw, gzip, brotli) and counts of every built GLB; the build writes site/stats.json too
	python3 tools/glb_stats.py site/model/*.glb site/options/*.glb site/scan/*.glb

sheet:            ## one contact sheet of stills: make sheet OUT=out/sheet.jpg STILLS="street-dusk inside"
	uv run tools/contact_sheet.py $(OUT) --dir $(or $(DIR),docs/img) $(STILLS)

tokens:           ## log a session in model/worklog.yml: make tokens SESSION=<id prefix> TITLE="what it did"
	uv run tools/session_tokens.py --session $(SESSION) --title "$(TITLE)"

deploy-cloudflare: check   ## migrations first, so the comments table exists before the code that writes it
	npx wrangler@4 d1 migrations apply 3d-model-comments --remote
	npx wrangler@4 deploy

dev: sheets scan-sheets   ## the site plus the comments API and a local D1 on http://localhost:8787 (PORT=… to move it; `make serve` has no /api)
	npx wrangler@4 d1 migrations apply 3d-model-comments --local
	npx wrangler@4 dev --port $(or $(PORT),8787)

comments:         ## open notes from the viewer's Comment button (ALL=1 for every note, LOCAL=1 for `make dev`'s)
	uv run tools/comments.py $(if $(ALL),--all) $(if $(LOCAL),--local)
