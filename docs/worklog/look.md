# Worklog: the Range's look

**Owner:** the look session (branch `look`, with `main` at 9448560 merged in as 7ab9088)
**Date:** 2026-12-07
**Status:** ready for a read. "Rounds" says what the pictures show, "Checks" what is measured, and
"Not proved" what is open. "After the merge" has the second pass: the merge, the art notes, the
Settings control and the CPU renderer.

## The job

The owner's words: "graphics for the range need a better design and art style and fidelity. I want
AAA graphic quality with our 2d sidescroll/background plan". The far world is a painted film world.
Everything that Boop can hit is clean, solid, stylised 3D with real scale and readable materials.
Boop is tactile clay and silicone. No papercraft and no toy diorama. No camera shake, roll or zoom
that the player did not cause. No text over the play space.

The style guide is `.local/research/look-design/BRIEF.md` with `04-big-dawg-round2.md` (not in the
repo). This work follows it: two lights and one sky reflection, a palette of three tones for each
hue, Neutral tone mapping, one grade for a stage, a fine grain, a glow only above white.

## Where the look is

All of it is in new modules in `client/src/range_look/`. The physics, the server, the camera's
motion and the controls are unchanged.

| File | What it does |
|---|---|
| `index.js` | `RangeLook`: the one entry. The view tells it: the Range shows, a stage is built, a barrier broke, a frame passes. |
| `palette.js` | The six places (sun, sky, fill, haze, ground, far ridges, clouds, grade, land shape, set pieces) and the physical materials (base hues that no stage changes). |
| `materials.js` | One shader patch for every look material: the wrapped sun, the haze by depth behind the lane, a triad ramp, a box projection in metres. The painted luminance pictures. Bevelled boxes and cylinders. |
| `lighting.js` | One sun with a shadow, one hemisphere fill, one sky reflection (a PMREM of the stage's own sky). It turns off every other light while the Range shows. The shadow box follows the view in whole texels. |
| `sky.js` | The sky's gradient. |
| `post.js` | The frame goes to a float target, then one pass: glow, Neutral tone curve, the stage's grade (a 32 x 32 x 32 table), a still vignette, grain. |
| `world.js` | The lane (a deck with a kerb), the land as real 3D that rolls to the horizon, the ground cover, the props, the place's landmark, and where the trees and hedgerows stand. |
| `flats.js` | The painted trees and bushes. A baker paints each kind in code, one time, into a sheet (form, tone and cover). Each tree is a flat that the stage's sun lights each frame. |
| `far.js` | Three ridge plates and a cloud plate (three rows of heap clouds), painted by their shaders, fixed to the world far behind the land. On Low each plate is painted one time into a picture. |
| `rigs.js` | The near lane: bevelled barriers in their materials, the sling, the cannon, the frames that hold a floating piece, contact shade, debris with the shape of its material. |
| `fx.js` | A break's dust and the ring of air in the ground cover. |
| `boop.js` | Boop's material family and the three terms it adds to his skin shader. |
| `quality.js` | Low, Medium and High, the level for a CPU renderer, the start measure of Auto, the kept choice, and the guard that steps down. |
| `settings.js` | The "Range Graphics" group in the Settings panel: Auto, Low, Medium, High. |
| `marks.js` | The guide marks as one family, chalk on ink: the aim arrow, the ghost of the last pull, the "Back to Boop" control. |

## Existing functions that changed

Only these, each by one line or a few:

- `client/src/range_view.js`
  - the imports: `createRangeLook`.
  - `RangeView.constructor`: makes the look (`this.look`), after the view's own parts.
  - `RangeView.setOn`: `this.look?.setOn(on)` at its end.
  - `RangeView.setLevel`: `this.look?.setLevel(level)` at its end.
  - `RangeView._spawnDebris`: `this.look?.debris(it, slots, chunks.length, v)` at its end.
  - `RangeView.update`: `this.look?.update(dt, com)` at its end.
- `client/src/scene.js`
  - `StudioScene.render`: draws through `this.renderHook` when one is set (the look sets it while
    the Range shows, and removes it when the Range hides).

The look takes these objects of the view out of the scene and draws its own: `ground`, `lane`,
`far`, `mids`, `clouds`, `hemi`, `sun`. The view still moves them, with no effect. The look
changes the shape and the material of these and keeps the objects (the view moves them): the
pieces' meshes, the sling's straps and pouch, the cannon's post, plate, coil, rim and marks, the
tier marks, the height poles, the pennants, the gear, the debris pool.

From its own modules, with no change in an existing file, the look also does this:

- It sets the colour and the surface of the view's aim arrow (`view.aimFill`, `view.aimRim`) and
  of the ghost's dots. The view still builds and moves them, and a dot keeps the colour that the
  view gives it.
- It adds one style block for `#btn-range-home` (the "Back to Boop" control). The control's own
  code and its place are the same.
- It adds one group to `#settings-panel` ("Range Graphics").

`?look=off` in the page's address gives the old look (for a comparison).

**A page that draws on the CPU gets the level "soft"** when the computer has 8 processor cores
or more (`softCapable` in `quality.js`). With fewer cores it keeps the old look, and
`window.__squishyLookOff` says why. See "The CPU renderer" in "After the merge" for the numbers.
`?look=soft` (or a level) in the address turns the look on there all the same.

## Decisions

- **Haze by depth behind the lane, not by distance from the camera.** The play plane has no haze
  at any camera distance, so the lane stays crisp in the widest view.
- **The wrapped sun is on the diffuse term only.** Round 1 had it on the gloss too. The gloss term
  has no bound at an edge on the shade side then: white lines and a false glow (stage 2).
- **The sky reflection gives gloss only.** The hemisphere light is the one ambient.
- **Nothing tall in the first 40 m behind the lane.** The lens is long (22 degrees): a tree 15 m
  behind the lane is as tall as the frame. The eye must stay on Boop and the rig.
- **A tree is a painted flat, not a 3D model.** The camera never turns, so a flat is always seen
  square on. Two rounds of 3D trees read as toys. The sheet holds the form and not the colour, so
  the stage's sun, sky, tones, cloud shade and haze act on a flat as on the 3D set pieces.
- **The sky's gradient is slow.** The view shows 11 degrees of sky and the far range hides the
  lowest 6, so the sky over the range is still pale. The clouds stand up from behind the range.
- **The start wall, the frames and the sling's straps cast no shadow.** Each made a dark shape on
  the grass with no clear cause in the picture.
- **The far plates are painted live by their shaders** (no baked picture): the outline stays sharp
  at every view, and the cost is small (three plates and one cloud plate).
- **Pieces are seen edge-on.** A floating piece hangs from an iron mast behind the lane, with
  arms and steel collars, so nothing floats with no cause. The mast stands behind the play plane
  and in its haze, so it does not read as an obstacle.
- **The goal has one paint.** The piece to break or to hit has signal red on it (the frame of the
  glass, a band round each end of a slab, the bell's gallows), and a target board stands behind
  it. No other thing on a stage has this hue. The board turns grey when the goal is done.
- **The guide marks are chalk on ink.** They are the lightest and the darkest things in the
  frame, so the arrow is plain on each of the six stages.
- **No screen-space ambient occlusion.** Contact shade is a soft dark strip on the floor under a
  piece, and the shadow map. This is cheap and holds on Low.
- **No hit-stop.** It needs the physics or the server, which this job does not change.

## Quality levels

| | Soft (a CPU renderer) | Low | Medium | High |
|---|---|---|---|---|
| Shadow map | none | 1024 | 2048 | 4096 |
| Ground cover tufts | none | 3500 | 12000 | 30000 |
| Set pieces | 35 % | 55 % | all | all |
| Paint layers on far plates | 2 | 2 | 4 | 4 |
| Far plates | one picture, 2048 wide | one picture, 4096 wide | painted each frame | painted each frame |
| Cloud rows | 2 | 2 | 3 | 3 |
| One cell of the tree sheet (pixels) | 256 | 256 | 512 | 512 |
| Multisampling | none | 2 | 4 | 4 |
| Glow | no | no | yes | yes |
| Grain | no | yes | yes | yes |
| Pixels for one screen point (most) | 0.6 | 1.0 | 1.5 | 2.0 |

**Settings.** The Settings panel has a group "Range Graphics" with Auto, Low, Medium and High.
The choice is kept in the browser (`squishy.range.look`). A level from Settings stays (no guard).
**Auto** is the default. At the first show of the Range, Auto draws 24 frames of Medium (the
shaders are built then). Then it draws 4 frames one after the other and reads one pixel, which
waits until the GPU has ended them. The time for one of these frames is the true cost of a frame,
with no wait for the screen in it. Over 12 ms gives Low, 4 ms or less gives High, and each other
cost gives Medium. Then the guard below watches. On a CPU renderer Auto gives "soft" with no
measure.

The style is the same on each level. A guard steps one level down when the 95th percentile frame
is over 24 ms. Its window is 240 frames, or 5 s with 10 frames or more, so that a slow machine
does not wait. Three intervals over 1.5 s one after the other also count as slow frames (one such
interval is a hidden page). It never steps up. `?look=low|medium|high` picks a level for that
visit and stops the guard. `tests/e2e/test_range_look_quality.mjs` covers the guard, Auto, the kept
choice and the CPU rule with no WebGL. `window.__squishyLook` has `stats()`, `setQuality(name)`,
`choose(choice)`, `closeup(on)` and `part(name, on)` for the checks.

**The far plates on Low.** The cost by part (see "Frame times") showed that the four plate shaders
were 1.0 ms of the 1.5 ms that the look added to a frame on Low. So on Low a plate is painted one
time into a picture of its own, by the same shader, at the screen's own fineness (4096 pixels
wide, about 400 m of the world at 1920 pixels). The picture is fixed to the world as the plate
was, so the parallax is the same. A plate is painted again when the stage changes, or when the
view leaves its picture (the clouds drift 0.45 m/s, so their picture lasts some minutes).
Round 9 compared the two: no difference that the eye finds, and no fringe at an edge.

## How to prove it

Pictures and frame times come from a real GPU: `tests/tools_mac/jobs/range_look_shots.cjs`, a job
for the Mac lab (`scripts/mac_job.py`, Chromium with Metal). The job refuses a software renderer.
It enters as a player does: the play room first, then the Range.

```
python scripts/mac_job.py run --mac m6 --name look-rN --push server --push client --push assets \
  --push tests/tools_mac/jobs/range_look_shots.cjs -- \
  node tests/tools_mac/jobs/range_look_shots.cjs --python python3 --out out --mode shots --tag rN
```

`--mode all` (the default) does the pictures and then the times. `--mode times` measures frame
times with no frame limit. `--mode parts` measures the frame with each part of the look hidden in
turn (the cost by part), for the levels in `--levels`. `--mode cpu --soft --looks off,soft`
measures the old look and the level "soft" on a CPU renderer, each on a page of its own.
`--mode smoke --soft` is a short pass on a CPU renderer for page errors only. A picture from a CPU
renderer is not evidence of the look on a GPU.

The Python suites run on the lab too, because the owner's PC was not free:

- `tests/tools_mac/jobs/py_checks.sh [pytest] [proof2] [proof1]` makes a venv in the job's own temp
  folder (the lab has no `pytest` and no Python browser driver) and runs the suites.
- `tests/tools_mac/jobs/py_probe.sh [sizes] [gpu]` runs proof 2 through `proof2_probe.py`: the same
  run and the same checks, with one line for each launch. With `gpu` the browser draws on the
  Mac's real GPU. Proof 2 itself asks for the CPU renderer, where the look has the level "soft"
  on a computer with 8 cores or more.

## Rounds

(Each round: what the real-GPU pictures showed, and what changed.)

### Round 1 (Apple M6, Metal)

The job had no page error. The count of lights was 2. The pictures were not good enough.

- **A false glow in stage 2.** White lines at the edges of the glass frame, with a large glow.
  Cause: the wrapped sun was on the gloss term. Fix: the wrap is on the diffuse term only.
- **Toy trees.** The crowns were faceted balls, 15 m behind the lane, as tall as the frame.
- **Streaks on the land** from the brush picture. The land has no picture now.
- **Tall, noisy grass.** Loud height poles. A dark, heavy frame post. Foam like bathroom tiles.
  White dust blobs. The close view missed Boop. The barn was too near.
- Good: the lane's boards, the sling's timber, iron and brass, Boop's colour, the cardboard flaps.

### Round 2 (Apple M6, Metal)

No page error. Two lights. The glow fault is gone. Boop's silicone and the sling hold in the close
view. The cardboard debris reads as cardboard. The far world was still wrong:

- **The trees were still toys**: a ball crown on a long bare trunk, pale from the haze. The whole
  midground read as a toy farm, which is the vibe that the owner refused.
- **The clouds were soft blobs** with holes of hard blue. No cloud had a shape.
- **The grass was dark and spiky.** Cause: a blade is seen from both sides, and three.js turns the
  normal of a back face down, so half of the blades took no sun.
- **The near ridge had a row of equal domes** for its trees. The hedge of stage 2 was a row of
  cushions. The land was pale and flat from too much haze.

Changes for round 3:

- **Painted trees** (`flats.js`). A baker paints each kind of tree in code, one time, into a sheet:
  the foliage's normal, its painted tone and its cover. A tree is then a flat that faces the camera
  (the camera never turns), lit each frame by the stage's sun and sky with the same rule as the 3D
  set pieces. Hedgerows of painted bushes divide the fields. The 3D ball trees are gone.
- **Heap clouds** in three rows: each cloud is seven rounded heaps on a level base, with a lit
  crown, a shaded base and billows on its edge.
- **The grass** keeps the land's normal on both faces of a blade.
- **Less haze** (0.62 of the old density, from 10 m behind the lane): the midground keeps its colour.
- The near ridge has a line of woodland with crowns of many widths. The hedge is one clipped run.

### Round 3 (Apple M6, Metal)

No page error. The painted trees and hedgerows read as a painted backdrop, and the grass takes the
sun. Open faults: the clouds were white stickers with no shade, the far range was a flat pale band
with a hard top under a dark blue sky, the crowns showed the discs of their clumps, the cypresses
were ragged, the hedge had large dark blots.

### Round 4 (Apple M6, Metal)

Changes: a slow sky gradient, cloud banks with a shaded base behind the far range, clumps with no
exact outline in a crown, dense cypresses, a quiet hedge. No page error. Stage 2 is clean: an
avenue of cypresses, a clipped hedge, the glass roof. Stages 3 to 6 each have their own place and
hour (a hazy harbour, a brickworks at sunset, firs in snow, a desert arch). The four materials of
Boop read as one family: satin silicone, matte clay, rubber with a soft sheen, glossy gel. Open
faults: the far range was still one flat band (its waves were longer than the view), and the start
wall threw a large dark shadow over the grass behind the sling.

### Round 5 (Apple M6, Metal)

Changes: the three ranges have relief at the view's scale, and the start wall casts no shadow. No
page error. Stage 1 holds at the launcher, in the whole-rig view and in the hit: blue hills with
clouds behind them, painted trees, a hedgerow, the barn, the fence, bright grass, the deck, and
Boop as the one warm colour. Low, Medium and High show the same style. Open fault: the thin frame
post under the lintel made a dark tuft in the grass. Its shadow is off in round 6.

### Round 6 (Apple M6, Metal): the pictures of record

No page error in the pictures or in the timing. The door hit has no dark tuft. The glass hit of
stage 2 shows thin shards, the cypress avenue, the hedge and the glass house.

### Round 8 (Apple M6, Metal): the landmark

The landmark's walls have boards and its roof has courses. The barn reads as board siding under a
slate roof. No page error. The times were the same as in round 6.

### Round 9 and round 10 (Apple M6, Metal): Low paints its far plates one time

Round 9 showed the new Low beside the old one: the ridges and the clouds are the same to the eye.
Its timing run found a fault (a stage change on Low sent the stage's colours to the wrong
material, a page error). Round 10 has the fix: no page error in the pictures or in the timing,
and a plate is painted one time for each stage (8 paintings for 2 stages of 4 plates). **The
pictures of round 10 are the pictures of record.**

## Frame times

`--mode times`, 1920 x 1080, one pixel for each screen point, no frame limit (the interval
between two frames is the cost of a frame). Each cell: the middle frame and the 95th percentile,
in milliseconds.

**Apple M6 (Metal), round 10** (`main` from the round 6 baseline):

| | Stage 1 launcher | Stage 1 whole rig | Stage 1 flight | Stage 6 launcher | Stage 6 whole rig | Stage 6 flight |
|---|---|---|---|---|---|---|
| `main` (the old look) | 1.4 / 2.7 | 1.4 / 2.7 | 1.2 / 2.6 | 1.4 / 2.7 | 1.3 / 2.7 | 1.3 / 2.6 |
| Low | 1.9 / 3.0 | 1.9 / 2.9 | 1.4 / 3.3 | 1.7 / 2.8 | 1.6 / 2.8 | 1.5 / 3.2 |
| Medium | 3.3 / 5.2 | 3.3 / 4.5 | 3.3 / 5.1 | 3.2 / 3.8 | 3.4 / 4.4 | 3.2 / 4.8 |
| High | 3.4 / 6.2 | 3.4 / 5.8 | 3.4 / 6.5 | 3.3 / 4.1 | 3.4 / 5.4 | 3.4 / 6.0 |

Draw calls: 127 to 173. Triangles: 168,000 (Low) to 424,000 (High). On this GPU the look costs
about 0.5 ms more than the old look on Low and about 2 ms more on Medium and High. Before round 9
Low was 2.9 / 3.6 at the stage 1 launcher. The job's screen has one pixel for each point, so the
timing does not show the cost of High at two pixels for each point.

**The cost by part** (`--mode parts`, Apple M6, stage 1 launcher, the middle frame in ms). Before
round 9, on Low: 2.9 with all parts, 1.9 with no far plates, 2.6 with no clouds. Each other part
(the sky, the painted trees, the ground cover, the land and its props, the shadows) changed the
frame by 0.2 ms or less. On Medium: 3.3 with all parts, 2.6 with no far plates. After round 9, on
Low: 1.9 with all parts and 1.9 with no far plates.

**A CPU renderer** (Chromium's software renderer on the M6's CPU, 1280 x 720, from the probe of
proof 2): 8.3 frames a second at the launcher and 7.3 in a flight with the look on Low. The old
look gives 43.5 and 34.9 there. This is why the look was off on a CPU renderer before the merge.
"The CPU renderer" in "After the merge" has the level that replaced this rule.

**No other GPU is measured.** The lab's second Mac (`mac1`) is not set up for jobs and gave no
slot in each try (its load and swap were over the lab's limits). No laptop with no graphics card
was in reach.

The count of lights is 2 at the launcher. After a hit the read-out showed 3 for a short time: the
third is the scene's own impact pulse (a point light of 2.2 m that fades in a part of a second,
`StudioScene.impactLight`). The look keeps it, because it is a part of the hit's feel and not a
light of the place. `stats().lightNames` gives the names.

### Round 7 (Apple M6, Metal): the play room after the Range

The job now takes a picture of the play room before the Range and after it. After the Range the
room has its own four lights again, its walls and floor are the same, and Boop has his room
material. The look's two lights are off. No page error.

## Checks before the merge

All of these ran on the Mac lab (Apple M6), because the owner's PC was not free. Each line gives
the result on the look and on `main` (c8ba077) by the same job. "After the merge" has the checks
against `main` at 9448560.

- **`node --test tests/e2e/*.mjs`**: 244 tests, 243 pass, 1 fail. The one failure is the known
  codec fault ("Python reference codec unpacks JS-encoded INPUT and COMMAND"). The 5 new tests are
  the guard's.
- **`python -m pytest`** (with `--continue-on-collection-errors`): the look and `main` give the
  same result, name for name: 8 failed, 482 passed, 34 skipped, 14 collection errors. The
  collection errors are modules that the lab does not have (`warp` and others). The 8 failures are
  not from the look. They are: `test_boop_mesh` (2), `test_mock_and_launcher`, `test_range`
  (far from the origin), `test_soak`, `test_touch_controls_ergonomics`, `test_visceral_and_nail`,
  `test_mac_job`.
- **Proof 1** (`tests/server/range_proof.py`): FAILED on the look and on `main`, with the same log
  line for line. One visible cause is the materials part (stage 6 with Jelly gets no clear). The
  look changes no server file.
- **Proof 2 as it is written** (`tests/e2e/range_page_proof.py`, a CPU renderer, so the look is
  off and the page is `main`'s page): three runs on the look. Each check but the camera check
  passed in each run at both sizes. The camera check: run 1 passed at both sizes, run 2 failed at
  1280 x 720 (1 shake on the y axis) and run 3 failed at 1920 x 1080 (1 shake on the y axis).
  `main` gave the same in its two runs: one failed at 1280 x 720 with the shake of run 2 at the
  same place, one passed.
- **Proof 2 with the look on, on the real GPU** (`py_probe.sh 1280x720,1920x1080 gpu`, Metal, 60
  frames a second, Medium): three runs. Each check but the camera check passed in each run at
  both sizes, with no page error. The camera check: run 2 passed at both sizes. Runs 1 and 3
  failed at 1280 x 720 (2 shakes and 1 shake on the x axis), and run 3 failed at 1920 x 1080 too
  (1 shake on the y axis). `main` on the real GPU passed at both sizes in its one run.
- **The camera check is not stable, with the look and with no look.** The samples show two
  causes, and neither is a motion that the look makes (the look moves no camera, and each frame
  of these runs took 16.7 ms):
  - *The x axis.* A launch by the test hook began in the frame in which the sampling began, so
    no sample at the launcher lay between the end of one run and the start of the next. The
    check took the cut back to the launcher (5.7 m in one step, 2.25 s after the sample before)
    for a turn of the camera. A split of the runs at a gap in the sample time would close this
    hole in `camera_check`.
  - *The y axis.* In the flat launch of stage 1 the view turns down 0.17 s after the launch in
    each run, on `main` too. Its next turn comes 0.38 s to 0.45 s later (0.45 s on `main`, 0.38 s
    and 0.41 s with the look, and in one run not at all), and the check counts two turns inside
    0.40 s as a shake. The time of the second turn follows Boop's bounce, which is not the same
    in each run.
  The proof and the camera's follow are not this job's files, so they are not changed.
- **Before the look was off on a CPU renderer**, proof 2 stopped with the look on: the page ran
  at 8 frames a second, the clear launch of stage 3 gave a knock-out in two runs of three (the
  same launch, gear and wallet clear on `main`), and at 1920 x 1080 the page showed the
  connection message before the Range opened. The launch that the server got was the same in each
  run (pull 0.8, 20 degrees, 14.4 m/s). The cause of the knock-out on a slow page is not found.
  It is in the launch code, which this job does not change.
- `python scripts/prepush_scan.py --all`: clean.

## After the merge (rounds 11 to 14)

The orchestrator's second order: merge `main` first, hold the look in the wide view and in the
planning view, six art notes, a quality control in Settings with a working Low on a CPU renderer,
and the proof again on the real GPU.

### The merge

`main` at 9448560 went into `look` as 7ab9088 with no text conflict. Main's behaviour wins: the
look's hooks in existing files are the same six lines in `range_view.js` and the one in `scene.js`
(`git diff 9448560 -- client/src/range_view.js client/src/scene.js` shows only them).

Round 11 was the merge with no other change. No page error. The sling shows the drawn-back pouch
and the stretched bands at a half pull and at a full pull: main's seat pose moves them, and the
look only gives them their material. The cannon shows Boop on the plate in the barrel with the
coil. A real mouse drag gave a pull of 0.5 and of 1.0 with the arrow on stages 1, 2 and 3, in each
round from 11 to 14.

### The wide view and the planning view

The job takes each stage in the whole-rig view, in the planning view with the wheel out to the
stage's limit, and in the planning view at the play size at three places: the stage's end, its top
there, and the top over the launcher. The widest view is stage 6: 38.9 m of lane and 21.9 m of
height in one frame. Round 14 at 1920 x 1080, read picture by picture for all six stages: no edge
of a far plate, no end of the ground, no gap in a hedgerow, and the far world fills the frame at
each place. The merge needed no change for this: the far plates and the land reach past the frame
in each of these views.

### The art notes (rounds 12 and 13)

| The note | The change |
|---|---|
| The aim arrow, the ghost and "Back to Boop" must fit the look. | `marks.js`: one family, chalk on ink. The arrow is warm chalk with a slow change of value, in an ink outline. A ghost dot keeps the view's colour, drawn as chalk of that colour. The control is a chalk pill with an ink border. |
| The height poles read as prototype markers. | `rigs.js` `_dressMarkers`: thin tapered canes with a dark node each metre and a pair at 5 m. A cane fades to the haze colour with height and casts no shadow. |
| The grey block on a pale post above the door reads as a placeholder. | `rigs.js` `_mast`, `_column`: each floating piece hangs from an iron mast with arms, steel collars and knee braces, on a base plate with bolts. A long piece (the beam, the skylight, the ceiling) lies on a rail on a row of masts. A piece that lies on another piece gets no mast. |
| The grass is one even green. | `world.js`: bare, worn earth in patches near the lane (the land's paint and the blades' size use one rule, so no blade stands on a bare patch). The ground gets lighter and cooler with distance, and takes some of the haze colour. |
| The goal of stage 2 does not read as the goal. | `rigs.js` `_slab`, `_bell`, `_board`: signal red on the goal only (the glass's frame, a band round each end of a slab, the bell's gallows), and a target board behind each goal. The board turns grey when the goal is done. The stage 2 hedge has a deeper tone, so the red frame stands against it. |
| Cardboard debris reads as brown boxes. | `rigs.js` `sheet`, `_debrisCard`: a piece of debris is a torn sheet with a folded flap, thickness, fluted cut faces and a paler inner liner. |

Round 12 found three faults of the first try: the worn earth did not show under the blades, the
canes read as dark lines, and the stage 2 hedge was a lime band. Round 13 has the fixes. Also from
round 11: the dark shape in the air on stage 3 was the look's own bollard in the roof tone with no
shade. A bollard is pale stone on a plinth now, and each set piece has a shade under it.

### Settings and Auto

"Quality levels" has the rule. On the M6 in round 14: Auto measured 5.3 ms for a frame of Medium
and kept Medium. A click on Low, High, Auto and Medium in Settings gave that level and kept the
choice. The picture `settings` shows the group in the panel.

### The CPU renderer

Ordinary Low is too slow on a CPU renderer: the page stalls, and the server closes a connection
that does not read for 5 s. So a CPU renderer has a level of its own, "soft": 0.6 of the pixels in
each direction, no shadow map, no multisampling, no ground cover, far plates as pictures of 2048
pixels, no grain. The style is the same (the palette, the two lights, the grade, the painted far
world, the rigs).

Measured on Chromium's software renderer on the M6's 12 cores, 1280 x 720, no frame limit, the
middle frame and the 95th percentile in ms:

| | Launcher | Stage 4 |
|---|---|---|
| The old look | 25.1 / 43.8 | 26.1 / 44.8 |
| "soft" | 27.0 / 35.5 | 25.7 / 41.2 |

So "soft" holds about 37 frames a second there, the same as the old look. The page is ready 2 s
later (12.7 s against 10.7 s), and a stage change takes 4.3 s against 3.0 s (wall time with the
job's waits). With the ground cover on, "soft" was 35.0 / 52.2, and the cost by part showed the
cover as the largest part that could go (34.3 with all parts, 28.1 with no cover).

**The rule.** A CPU renderer with 8 processor cores or more gets "soft". With fewer cores the page
keeps the old look. The limit is a judgement, not a measure: a software renderer's speed follows
the count of cores, and no machine with fewer cores was in reach. On 4 cores "soft" would be at
about 12 frames a second by that scale, which is not usable.

### Frame times after the merge

Apple M6 (Metal), round 14, 1920 x 1080, no frame limit, the middle frame and the 95th percentile
in ms:

| | Stage 1 launcher | Stage 1 whole rig | Stage 1 flight | Stage 6 launcher | Stage 6 whole rig | Stage 6 flight |
|---|---|---|---|---|---|---|
| Low | 2.1 / 3.1 | 2.0 / 2.9 | 1.5 / 3.3 | 1.9 / 3.0 | 1.5 / 2.8 | 1.6 / 3.3 |
| Medium | 3.3 / 5.0 | 3.3 / 4.9 | 3.4 / 5.7 | 3.3 / 4.3 | 3.4 / 4.5 | 3.3 / 5.3 |
| High | 3.4 / 6.1 | 3.4 / 6.2 | 3.5 / 7.0 | 3.4 / 5.8 | 3.4 / 5.8 | 3.4 / 6.5 |

Draw calls: 155 to 160 at the stage 1 launcher. Triangles: 187,000 (Low), 264,000 (Medium),
427,000 (High). The art changes cost about 0.2 ms on Low against round 10, and nothing that the
measure shows on Medium and High.

### Checks after the merge

All on the Mac lab (Apple M6), the look against `main` at 9448560 by the same job.

- **`node --test tests/e2e/*.mjs`**: the look 260 tests, 259 pass. `main` 251 tests, 250 pass. The
  one failure is the same on both: "Python reference codec unpacks JS-encoded INPUT and COMMAND".
  The 9 more tests are the look's quality tests.
- **`python -m pytest`** (with `--continue-on-collection-errors`): the same on both, name for
  name. 7 failed, 486 passed, 34 skipped, 14 collection errors (modules that the lab does not
  have). The 7: `test_boop_mesh` `test_generator_reproducibility` (2), `test_mock_and_launcher`
  `test_launcher_auto_restarts_dead_server`, `test_range`
  `test_far_from_the_origin_boop_rests_like_at_home`, `test_soak` `test_free_mode_memory_soak`,
  `test_touch_controls_ergonomics` `test_gate_h1_drag_nail_hang_and_four_limbs_hold_10s`,
  `test_mac_job` `test_run_sends_quoted_command_and_the_push`.
- **Proof 2 as it is written** (a CPU renderer, so the look is on at "soft" on the lab's 12
  cores): PASS in 2 runs of 2, each check at both sizes. The page gave 40.9 frames a second at
  the launcher and 36.8 in a flight at 1280 x 720, and 21.8 and 18.1 at 1920 x 1080.
- **Proof 2 with the look on, on the real GPU** (`py_probe.sh 1280x720,1920x1080 gpu`, Metal, 60
  frames a second, Medium): 4 runs. 3 runs pass each check at both sizes. One run passes
  1920 x 1080 and fails only the camera check at 1280 x 720 (1 shake on the x axis). `main` by the
  same job passes in 3 runs of 3.
- **The one failure is a hole in the check's samples, not a motion of the camera.** In that run
  the fifth launch began in the frame in which `startSampling` ran, so its first sample was in
  the flight phase already. `camera_check` splits the launches at a sample in the room phase. With
  none between them, the samples of two launches became one run: the last sample of the fourth
  launch at 19.57 s (the view 10.6 m down the lane), then the first of the fifth at 21.82 s (the
  view at the launcher, 6.6 m). The check counted this cut as a turn of the camera. Each other
  launch in each run has one room sample or more before its flight, and no other run has such a
  join (a script counted them in each run's samples). The look moves no camera and each frame of
  these runs took 16.7 ms. The race is in the proof's own sampling and can happen with no look
  too. It did not happen in main's 3 runs. A split of the launches at a gap in the sample time
  would close the hole. The proof is not this job's file, so it is not changed.
- `python scripts/prepush_scan.py --all`: clean.

## Third pass: what a player sees first (rounds 15 to 19)

The order: only things that a player notices in the first minute. The camera's width and motion
stay as they are. All pictures are from the Apple M6 (Metal) at 1920x1080, through the play room.

### The eye finds Boop first

In the 10 m view Boop is about 75 px tall. He was lost against the grass. Art makes him read:

- **Boop** takes 1.22 times the sun that other things take (`KEY` in `boop.js`). His sky rim is
  stronger. A second, warm rim lies on the sun's side. His mesh does not change.
- **A soft contact shade** lies under him (`BoopShade` in `boop.js`). It is darkest at the contact
  and is gone 2.6 m over the ground. It lies on the highest plank, pad or floor under him and never
  on a thing over him (`supportUnder`, tested in `tests/e2e/test_range_look_shade.mjs`).
- **The band behind the lane** is darker, cooler and has less colour: the land, the blades and the
  bushes from 5 m to 22 m behind the lane, and one more step in the first 10 m (`lookNear` and
  `lookNear2` in `world.js`). In the launcher view this ground lies right behind his outline.
- **The far world** gives up 30 % of its colour between 3 m and 60 m behind the lane, and the sky
  too (`uLookQuiet` in `materials.js`). Boop and the pieces on the lane keep all of theirs.
- **A shadow on the ground keeps a half tone** (`FILL_GLSL` in `world.js`). A tower's shadow was a
  near-black hole in the dark band and took the eye (round 17, stage 6).

### The squint check

`tests/tools_mac/squint.py` makes a small copy of a picture (240 px wide) and blurs it. It then
measures how much each place differs from the places round it, in value and in colour. The four
strongest places are where the eye lands. The picture job writes where Boop, each goal's board and
the goal's sign are, so the tool names each place. It measures contrast, not meaning. I read each
copy too.

| Stage | Round 14 (before) | Round 19 | What the eye finds |
|-------|-------------------|----------|--------------------|
| 1 | Boop not in the first four | goal 0.71, Boop 0.63, board 0.51 | The door at the frame's edge, then Boop |
| 2 | Boop not in the first four | goal 1.16, Boop 0.84 | The red frame of the skylight at the edge, then Boop |
| 3 | no true picture | Boop 0.74, next 0.56 | Boop in the cannon |
| 4 | no true picture | Boop 0.71, next 0.37 | Boop in the cannon |
| 5 | no true picture | Boop 0.86, next 0.53 | Boop on the ledge |
| 6 | no true picture | Boop 0.79, next 0.60 | Boop on the tower |

- On stages 1 and 2 the goal measures stronger than Boop. The goal's signal paint is the game's
  language for "hit this" and keeps its force. Boop is the second place and is clear in the copy.
- On stages 3 to 6 the goal is out of the launcher's frame (the lane is longer than 10 m). The
  goal's sign at the frame's edge is small and is not in the first four places. The second places
  there are a shadow or a pile at the fence.
- "No true picture": in rounds 11 to 14 the job's "launcher" picture of stages 3 to 6 was the
  stage's opening overview. The job did not wait for the new level. It now waits for the level and
  for the home frame (10 m wide, no overview).

### The other notes

- **The canes are gone.** The view's posts are low timber kerb posts on the lane, each 5 m, 0.3 m
  tall with a pale top. The ticks are hidden. The pennant poles are 3 m tall.
- **Nothing floats.** The stack of logs under the platform of stage 5 was the look's own prop. The
  man-made piles (logs, bricks, crates, bales, urns) now stand at the fence line on the ground. The
  bell's need gauge hangs from an iron bracket on the gallows. I read the planning view of each of
  the six stages in rounds 18 and 19: each plank, wall and barrier stands on a mast, on a post or on
  the lane.
- **Stage 5:** snow has no blades, so no blue streaks. Its shadows are softer.
- **Stage 6:** the rocks stand 16 m and more behind the lane and have the ground's tone. No set
  piece stands in front of a board.
- **The goal's sign** at the frame's edge has a chalk face, an ink line and the signal's red.
- **Stage 2:** the hedge behind the lane is deep and quiet. Stage 3 has a rope rail in place of a
  row of large bollards.

### A hit

One clear hit on each stage, with Dough (round 19). All six stages clear in one run:

- **Stage 3 (bell):** the bell does not break. The page's ring and the gauge show the hit. The
  picture is from the end of the run.
- **Stage 4 (bricks):** brick chunks, red dust at the hit place, a warm pulse.
- **Stage 5 (shutter):** long wood splinters, brown dust, a warm pulse.
- **Stage 6 (glass, timber, bricks):** shards, splinters and chunks, each with its dust.
- Chunks are 1.35 times as large as before. Three of five dust puffs start at the hit place and go
  Boop's way. The pulse is an additive sprite: 0.2 s, about 1.7 m across at its largest, in the sun's
  warm colour. The page's own `impact-pulse` light shows too on some hits.
- The look moves no camera. Proof 2's camera check is in "Checks of the third pass".
- In the first picture of a hit the pulse covers Boop at the hit place.

### Checks of the third pass

All on the Mac lab, the look at `73b03e1` against `main` at `910393c`:

- **Round 19:** no page error. All six stages clear in one run.
- **Client tests:** 261 of 262 pass on the look, 259 of 260 on `main`. The one failure is the same
  test on each (the Python reference codec). The 2 new tests are the shade's.
- **Server suite:** 7 failed, 486 passed, 14 errors on the look and on `main`, with the same names.
- **Proof 2, CPU renderer, look "soft":** pass at 1280x720 and at 1920x1080.
- **Proof 2 through the probe on the real GPU with the look:** 2 runs of 3 pass at each size, with
  60 frames a second in flight. In the third run the camera check fails at 1280x720 and each other
  check passes. Its samples show the join from "Checks after the merge" again: the first sample
  after a gap of 4.2 s is in flight. The camera's x is 6.6 m for 0.28 s and then follows with no
  turn back. `main` passed in its 1 run. A second run on `main` did not start: the batch reached
  its limit.
- **Frame times (median and 95 % point, launcher view, stage 1 and stage 6):** Low 2.0 and 3.2 ms,
  1.7 and 3.0 ms. Medium 3.4 and 5.4 ms, 3.4 and 4.8 ms. High 3.5 and 6.2 ms, 3.5 and 6.2 ms. They
  are the same as before the pass.
- **Weak machines:** not measured again. The Mac has one GPU, and it is strong. The CPU renderer
  is the one number for a machine with no GPU (see "The CPU renderer").
- `python scripts/prepush_scan.py --all`: clean.
- **Existing functions:** this pass changes none. The look still has only its six hook lines in
  `client/src/range_view.js` and `StudioScene.render` in `client/src/scene.js`.

## The injury is the message (rounds h1 to h6)

The owner's words: "if i fail because boop breaks something i should see and feel it, it should not
be the game telling me i failed cause he is hurt". And: "injury is visceral". Before this job a
failed run showed three stars or a white puff, and a card that named the part.

### What a player sees now

- **The moment of the break.** The picture holds for 0.1 s on the frame of the break. The hurt part
  flashes. His own material bursts from the place in globs and lumps (40 globs and 4 lumps for a
  knock-out). A low thud with a wet crunch replaces the two-tone tune, and a creak with a low snap
  replaces the pop. The camera does not move.
- **The body after it.** The hurt place stays dark, wet and caved in for the rest of the run. He
  leaks: drops fall from the place along his flight and stick where they land. A pool of his
  material grows under him when he rests. A knocked-out Boop stays limp until the next launch, and
  his face goes from a wince to a slack face. A torn limb leaves his body as its own piece. Strands
  of his material stretch between the stump and the limb, get thin and snap. The stump shows his
  inside, and his face stays in pain.
- **The reason.** A smear of his material stays on the thing that hit him, at the contact point: on
  the floor, on the top of a plank, or on the face of a wall. A break in the launcher bursts in the
  launcher.
- **The card.** It waits until he rests (1.8 s at the least, 4.5 s at the most) and then fades in.
  In the pictures it came 2.2 to 3.8 s after the break. Its line no longer names the part. It gives
  only the advice ("Pull less, or wear a chest pad."). R is one key away at any moment.
- **A near miss.** A hit with a contact from 75 % of a part's limit gives the same beat, smaller:
  a short flash, 4 to 12 globs, a small smear, a faint mark that stays, and a wince. It has no
  hold. A strain with no contact (the push of a launcher) gives only the faint mark.
- The old stars and the old white puff do not show while the look is on.

No text and no number is in the play space. The colours are his own: the skin colour and the
inside colour of his material (`PRESET_STYLES` in `client/src/scene.js`).

### The signal from the server

The page did not know where a part was hit. `server/range_world.py` now sends one more RANGE event,
`RANGE_EV_WHERE` (9), just before each load step and each give-out of a part. It has the contact
point on the part, the direction of the push, and a flag: 1 with a contact in the last 0.12 s, 0
with none. `_note_hits` measures it from the contacts that the crush measure already reads. The
second change keeps a knocked-out Boop limp until the next launch (`LIMP_HOLD_S`). No launch result
changes: the server suite has the same failures as `main`, and one new test
(`test_a_part_that_gives_out_says_where_and_boop_stays_limp`).

### Where the code is

- `client/src/range_look/hurt.js` (new): all of the injury. Its pure parts have a test,
  `tests/e2e/test_range_look_hurt.mjs`.
- `client/src/range_look/boop.js`: the skin's shader gets the bruise, the wet gloss, the dent (the
  vertices move inward), the flash, and it drops the pixels of a torn limb.
- `client/src/range_look/post.js`: `hold(seconds)`. The hold is a time, so it is the same on each
  screen.
- `client/src/range_look/marks.js`: the card's wait and its fade.
- **Hook lines.** `client/src/range_mode.js`: 1 new line in `state.onEvent`
  (`view.look?.event(ev)`). `client/src/range_view.js`: the hook line in `update` now gives `pos`
  also, and 1 new line in `resetRun()`.
- **Existing functions changed.** `causeLine` in `client/src/range_logic.js` (the line of a hurt
  run is only the advice). `ko()` and `pop()` in `client/src/range_sound.js`. In
  `server/range_world.py`: `__init__`, `contacts_end`, `_body_tick`, `_reset_loads`, `tick_end`,
  and the new `_note_hits` and `_where`.

### Pictures

`tests/tools_mac/jobs/range_look_shots.cjs --mode hurt` enters through the play room, then
launches. For each kind of result it keeps six frames from the hit to rest (from the page's
screencast at 1920x1080, JPEG quality 95, so that the frame of the hit is not missed), the card and
a clip. Round h6 is the record:

| Kind | Launch | Result |
|---|---|---|
| Torso knock-out | stage 1, sling, full pull | the sling's push crushes his chest |
| Pelvis knock-out | stage 4, cannon 0.9, no chest pad | the cannon's push crushes his hips |
| Torn limbs | stage 4, clear launch, no kneepads | the cannon's push tears off the two legs |
| Survived hard hit | stage 3, clear launch, limbs spread | 91 % of a limit at the landing |
| Head knock-out in flight | stage 6, clear launch, no helmet | his head breaks on the barrier |

No page error in each round. Frame times with the injury (median and 95 % point of a whole launch,
no frame limit, round h4): Low 1.3 and 3.5 ms, Medium 2.9 and 5.0 ms, High 3.2 and 6.2 ms. They are
the times of a clear flight. One frame of 50 to 60 ms comes at the break, in the hold.

### Checks of the injury job

All on the Mac lab, the look against `main` at `cee52aa`:

- **Client tests:** 276 of 277 pass on the look, 270 of 271 on `main`. The one failure is the same
  test on each (the Python reference codec). The 6 new tests are the injury's.
- **Server suite:** 6 failed, 489 passed, 14 errors on the look. 6 failed, 488 passed, 14 errors on
  `main`, with the same names. The 1 new test is the signal's.
- **Proof 2, CPU renderer:** pass at 1280x720 and at 1920x1080, on each. It has a knock-out launch.
- **Proof 2 through the probe on the real GPU:** pass at each size, on each, 60 frames a second.
- `python scripts/prepush_scan.py --all`: clean.
- Two small changes came after these checks: the strands pull a torn limb along, and a smear
  goes when its thing breaks. After them: the client tests on this PC, and round h6 with no page
  error.

## The injury with the pan, the Shop and the long flight (rounds t1 to t5, f1 to f3)

Main got the pan, the aim gauge and the Shop screen from the Range session, and then the long
flight (the Brick Viaduct and the Open Field). Git merged them with the injury with no conflict of
its own. These rounds are the first look at all of them together, on the Apple M6 through the Room
entry, at 1920 by 1080. Each round had zero console errors.

### What the rounds show

- **A knock-out and a tear on a short stage.** The beat and the hurt body are as in round h6. The
  card comes 3.1 s after a knock-out and 2.3 s after a tear, with Again, Next and the Shop offer.
  The pan after rest moves the view, and the hurt body and the pool stay. The Shop opens from the
  offer and closes back to the card. R starts a new run from the card, 0.35 s after the break, and
  while he lies there before the card. A clear run after the hurt runs gets its card as usual.
- **A knock-out and a tear on the Viaduct and on the Field.** The beat shows at the cannon, the
  torn legs go with their strands, and the drops make a trail behind him along the flight. His
  material has his colour there (Rubber is blue).
- **The flight after a hurt run.** Clean Field flights went 288 m and 640 m, with the fan lift, the
  bounce pads and the wings. Clean Viaduct flights gave a clear at 133 m and a short run at 104 m.
  No frame was longer than 40 ms on a 640 m Field run.

### What changed

- **The card on a long course.** The card came at most 4.5 s after the break. A long course ends a
  hurt run 1.0 s after the break, and a limp Boop still flew at 26 to 28 m/s then. The card now
  waits while he is faster than 2.5 m/s (`cardSlowMps`), to a hard limit of 14 s (`cardLastS`).
  Measured: 4.6 s on the Field and 4.6 to 7.1 s on the Viaduct, with Boop at 0.6 to 2.2 m/s.
- **The small yellow marks over his head.** They were the play room's three dizzy stars
  (`vfx.js`, `dizzyStarMesh`), not a left-over of the look. Each is 17 mm, which is about 5 pixels
  in the Range. The look hides them while the Range is on, as it hides the view's own stars.
- **A warm-up of the injury's shaders** (`HurtLook.warm`). The first knock-out builds three shader
  programs in the frame of the beat, and the first tear two. The injury's materials are now drawn
  for three frames, a tenth of a millimetre large, when the Range starts, at a new stage and at a
  new quality level. On the M6 the frame of the beat was 16.8 ms with and without it, so the
  warm-up is for a slower GPU. It is not measured there.

### The frame of 50 to 60 ms

It is not in the game as a player has it. At 60 frames a second no frame was longer than 16.8 ms
in 14 hurt launches, from the launch to the card, the first knock-out and the first tear of a new
page included.

The long frames come only on the page with no frame limit, which the time measure of the hurt mode
uses. They are three or four frames of 45 to 58 ms, 0.2 to 0.4 s after the beat, in the render of
the scene. No new shader comes in them. With the injury's objects not drawn they stay. With no
hold of the picture they go (the longest frame is then 20 ms). So the cause is the hold on a page
with no frame limit: while the picture holds, the page draws only a copy of it, about 1000 times a
second. The queue of the GPU fills, and the first frames of the scene after the hold wait for it.
A display's frame rate never fills the queue.

### What the flight code does to the feel (read, not changed)

The question was only: does a thing break the game or kill the feel.

- **The bar and the card give two distances.** A hurt run ends 1.0 s after the break, at 28 m.
  The limp body flies on, and the bar counts on to 88 m. The card then says 28 m. A knocked-out
  run also sets the best distance ("Best 28 m").
- **The hurt body is very small at the card.** The frame of a long course shows about 80 m of the
  course. Boop is about 12 pixels there. On the Field pictures at the card he is not found by eye.
  The body is the message of a failed run, so the frame must close in on him after rest. That is
  a camera decision of the owner, because the camera must not zoom by itself.
- **The Field's window stops when the run ends.** The server builds the pieces of the Field round
  Boop only while the phase is the flight. After a break the phase is the tally, and a limp body can
  still be carried by pads and bouncers. The window reaches at least 180 m ahead of him, so no
  run of these rounds left it. It is not proved that none can.
- **The server builds the window again each 80 m.** No long frame came from it (no frame over
  40 ms).
- **The wings and the steer stop for a limp Boop.** That is right: he does not glide knocked out.
- **Each break of these rounds is at the launch**, because the long courses give all the kit. One
  clean Viaduct flight of round f1 ended in a head knock-out at 127 m, after the bricks broke.

### The picture job

- `flightcheck` and `hurtcheck` are two new modes of `tests/tools_mac/jobs/range_look_shots.cjs`.
- **Each wait with the text of a function was no wait.** Playwright reads a text as an expression,
  and the text of a function is true at once. Sleeps and loops hid it in all rounds before t4. Two
  results of round t1 came from it and were wrong: "the card shows 1.3 s after the beat" and "no
  card after a clear run". The helper `waitFor` calls the text now.
- **The stage step's check of the launcher frame's width was never true** on main with the pan and
  the aim gauge. Each stage step lost 12 s. The step now waits for the end of the opening frame.
- "R just after the break does not start a new run" in round t1 was also the job: it set a new
  stage first, and a key in a stage's opening frame only skips that frame.

### Checks

- Client tests on the Mac: 282 pass, 1 fails (the Python reference codec, as on main).
- `python scripts/prepush_scan.py --all`: clean.
- The server suite and the proofs did not run again: no server file and no file of the engine
  changed after the merge.

## The flight pieces and the two long courses (rounds d1 to d5)

The pieces of the long flight were plain blocks, and the Viaduct and the Field had the world of a
short stage. Now each piece has the Range's look and each course has its own painted world. The
rounds ran on the Apple M6 at 1920 by 1080 and on the CPU renderer at 1280 by 720. Each round had
zero console errors.

### What a player sees now

- **Each piece tells its job by its colour.** Blue lifts: a fan is a flush grate in a blue frame,
  with three blower drums and their ducts behind the lane and two masts. Teal skips: a bouncer is
  a pair of rubber pillows. Orange bounces: a pad is the stages' pad, and a kicker is an orange
  ramp on an oak trestle with a steel lip. The view's own faint air column and its ribbons stay.
- **The Viaduct** is a brick wall with nine arches, stone copings and a gate, in a world of
  poplars with a water tower. The pier is a brick pier of the same wall.
- **The Field** is an airfield: open grass, a hangar, a wind sock on a mast, bales and a wire
  fence. Its sky has few, large clouds.
- **The wings** are a swept sail with battens and a spar, on a leather pack. Tier 2 is a blue
  sail with brass. Tier 1 is canvas with oak. The sun shows through the cloth, so the underside
  is never a dark flag.
- **The endless lane** of the Field has the deck and the kerbs of the stages.

### Where the code is

- `range_look/flight.js` (`LookFlight`) is new. It keeps its own meshes in the group
  `look-flight`, follows `view.flight` each frame and hides the plain meshes. It changes no
  file of the flight view. A piece has the size of its physics: a test holds the top of a
  bouncer and the fan's grate, which must be flush with the lane.
- `palette.js` has the two course looks (`COURSES`, `lookOfLevel`) and the tones of the pieces
  (`FLIGHT_TONES`). `far.js` has the two far worlds. `world.js` has the open flora, the tower, the
  hangar and the wire fence.
- Functions of `RangeLook` that changed: the constructor, `_applyQuality`, `setOn`, `_setStage`,
  `setLevel`, `update`, `setCloseup` and `stats`. No function outside `range_look` changed.
- The wing shaders are drawn for three frames, a tenth of a millimetre large, at each new level.
  Before that the first launch with wings had one frame of 167 ms.

### Checks of the flight pieces

- Look tests: 28 of 28 pass. `tests/e2e/test_range_look_flight.mjs` is new (9 tests).
- Client tests on the Mac: 291 pass, 1 fails (the Python reference codec, as on main).
- Clean flights on both courses: no frame over 16.8 ms. Low, Medium, High and the CPU renderer
  all draw the pieces: 86 to 174 draw calls, 190,000 triangles on Low to 461,000 on High.
- The picture job has the new mode `flightlook`.

## The injury with the sim's limbs (rounds h1 to h4, hp1)

Main got the sim half of the injury (`server/range_hurt.py`): a torn limb is its own soft body,
and a knocked-out torso and a broken leg lose their stiffness. The question was only: does a thing
break the game or kill the feel. The rounds ran on the Apple M6, and main's own picture tool
(`tests/e2e/range_hurt_shots.py`) ran one time on the PC's GPU with the look on top.

- **One limb only.** Each torn part draws the sim's limb and nothing else. The hidden part of
  Boop does not draw, and the look's old copy (`_tear`) is never called. It is dead code now.
- **The sim's limb shows 34 to 64 ms after the break.** The burst covers that time.
- **The stump, the strands and the drops** are on the hip or the shoulder from 0.24 s and follow
  the limp body. The pool forms where he rests. R clears all of it.
- **The torn limb's raw end was too large.** It took the sim's seam radius, which is 70 mm for a
  leg just after the tear, as wide as the limb. The end is now between 20 and 50 mm
  (`limbEndR` in `hurt.js`, used in `_attachSimLimb` and `_syncSimLimbs`). The limbs lie on the
  lane with a raw red end.
- **The broken leg stays on him** (a crush). He rolls with it, the burst is at the break, and the
  drops and the marks follow him along the lane.
- **The knock-out flies limp**, with no limb of its own.

The picture job has the new mode `limbcheck`. It takes its frames from the page's screencast,
because a screenshot takes 0.3 s and the tear is faster.

## The interface of the Range (rounds u0 to u5, h5 to h7)

The world looked finished and the interface on it looked like a developer tool. This job gives the
bar, the Shop, the card, the gauge, the ring on Boop, the edge tabs and "Back to Boop" one family.
The family is "chalk on ink", from the marks of the world (`MARKS` in `palette.js`): an ink band,
chalk paper panels, gold for go and money, green for done and worn, red for hurt. The flight pieces
keep their play colours on the map (blue lift, teal skip, orange bounce). No outside font, picture
or texture is in it.

### What a player sees now

- **One calm bar.** The band is 52 px. During a run it holds Room, Stages, the name or the
  distance, the map and "Back to Boop". Before a launch it also holds Shop, the launcher, Loadout
  and the money. The page's sound, settings and help buttons are three marks at the right end of
  the same band.
- **What left the bar.** Power, wings, armor and the four materials are in the Loadout panel (one
  button, `#btn-range-loadout`). Open Field is in the stage list with the Viaduct. The volume
  slider and the frame-rate switch are in Settings. The keys M and F3 still work. Each button
  keeps its id and its action.
- **The map is a strip.** It shows the ground with a mark each 25 m (50 m on the Field), the
  launcher, the fans as blue columns, the pads and bouncers in their colours, the goal, his last
  flight as a dashed line and this flight as a chalk line with a gold dot. Main's logic for the
  short stages and their goals is the same.
- **The Shop.** A rail at the left has one button for each class with a count and a gold dot when
  a buy is possible. A new class of items adds a button and a group, and the panel scrolls. Each
  item has a picture drawn in code for each tier (`itemArt` in `ui_icons.js`). The states are:
  worn (green row with a tick), owned (a Wear or Fit button), can buy (gold button), cannot afford
  yet (faint button, "$X more" and a bar of the progress), locked or later (a lock and the price).
  The money pill is the bar's pill.
- **The card** has a stripe in the colour of its result, the pay with a coin, the Shop's offer
  with the item's picture, and the same buttons and keys.
- **The gauge** is chalk with an ink edge, so it reads on each of the eight backgrounds. The ring
  on Boop and the edge tabs have the same two colours. The tab's pulse from main is the same, in
  gold.

### The hold of a tear (point 1)

The hold fell on the cannon's squash: his body pale and flat, the limb a pale shape beside it. The
pale colour is the flash, which goes with a time of 0.11 s. The head-to-hips measure of round h6
did not catch the squash (0.93 at the hold). The rule now waits for the launcher: a tear holds the
picture when the limb is apart, 0.1 s or more after the break, and 0.3 s or more after the
launcher let him go (`TEAR_HOLD` and `tearReads` in `hurt.js`, from the events START and
LAUNCHED). Round h7 on the M6: a leg tear at the cannon holds 0.25 to 0.27 s after the break, with
his body in its colour and shape, the raw faces at the hips and the legs behind him. An arm tear
at a barrier holds 0.10 to 0.12 s after the break, as before.

### Where the code is

- `client/src/range_look/ui_css.js`: the colours and all CSS of the bar, the card, the stage list
  and the Loadout panel. `ui_icons.js`: the line marks and the item pictures. `ui.js`:
  `dressRangeUi` puts the marks on the controls and makes the Loadout panel.
- `client/src/range_mode.js` (existing): the CSS block is now `RANGE_CSS` from `ui.js`. In
  `mountRange` one call of `dressRangeUi`. In `refreshUi` one call of `lookUi.sync()`. In the
  press on the canvas and in the Escape branch one call of `lookUi.closePanels()`. A constant
  `MATERIAL_COLOURS` for the material buttons.
- `client/src/range_flight_ui.js` (existing): the map's drawing (`_drawViaductMap`,
  `_drawFieldScanner`, `_fit`, `_ground`, `_fan`, `_dot`, `_line`) and the loadout's words (Low,
  Mid, High and None, Light, Heavy).
- `client/src/range_shop.js` (existing): the CSS and `createShop`. New: `heroLevel`. `SHOP`,
  `tierLine` and `shopModel` are the same.
- `client/src/range_gauge.js`, `range_pan.js` (existing): colours only. `range_look/marks.js`: the
  ring on Boop in chalk and ink.
- `tests/e2e/range_fly_proof_mac.cjs`: the material is now in the Loadout panel and Open Field is
  in the stage list, so the proof opens them first. `tests/e2e/test_range_logic.mjs`: the two
  colour values of the gauge.

### Checks of the interface

- Round u5 on the Apple M6 at 1920x1080 and 1366x768, through the Room entry: the bar on stages
  1, 3 and 6, on the Viaduct and on the Field (before a launch and in flight), the Shop in four
  states (new game, some bought, after buys, free loadout), the card for a clear and for a failed
  run and on both long courses, and the gauge on the eight backgrounds. No console error. No part
  of the bar goes over its end or under the page's marks.
- The Range client tests pass (102). All client tests on the Mac: 297 of 298 pass. The one failure
  is the Python reference codec test, which fails on `main` on that Mac too. The picture job has
  the new mode `uilook`.

## The playtest list (rounds r1 to r3, u6 to u8)

The Range session played the live build from $0 through all stages as a new player. Its list had
five points. This section records the answer to each point.

### A hurt Boop at rest (point 1)

A hurt Boop at rest was small, and red or orange on orange boards. Four parts now find him
(`HURT_FIND` in `hurt.js`). They come when he is slower than 0.9 m/s for 0.3 s, in 0.55 s. They
go when he moves or a new run starts.

- **A spotlight, as the iris of an old film.** The grade pass (`post.js`, `spot`) makes the
  picture round him 40 percent darker and his place 24 percent lighter. The lit place ends just
  outside the ring (`spotRadius`). It does not move the camera. When the player pans away from
  him, the picture gets its full light again (`spotStrength`).
- **The ring on Boop.** The aim's ring (ink and chalk) closes on him one time and stays. It is
  full when the view is 1.45 times the play view's width or wider, and it is off in a close view.
- **A light rim** on his body (`uHurtRim` in `boop.js`), in a warm white.
- **A dark soft patch on the ground under him**, 1.7 m wide. It is the value break between him
  and a light board.
- **The pool's colour** is the inner colour with 30 percent of the skin colour, at 55 percent
  light. It was the inner colour only, which is orange on the orange boards for Gummy and Dough.

The picture job has the mode `restfind`: eight backgrounds, four materials, two page sizes (a
broken leg at 1920x1080, a knock-out at 1366x768). The page hook `injure` of
`window.__squishyLook` gives the look an injury for these pictures. It does not change the sim.

The squint check on the Apple M6, 64 pictures for each round. The card and the edge tabs are
interface, so this count is of the world's places only:

| Round | What finds him | Boop is the first place | First or second | In the first three |
|-------|----------------|-------------------------|-----------------|--------------------|
| r1 | ring, rim, patch, pool colour | 1 | 11 | 16 |
| r2 | and a wide, soft spotlight | 7 | 22 | 26 |
| r3 | and the iris at the ring | 34 | 45 | 54 |

- With the interface in the count, the card and the edge tabs are the first places in most
  pictures. They are chalk paper on a darker picture. The card is the run's result, and it is at
  the page's corner.
- Where Boop is not first in round r3, the first place is the red frame of the skylight (stage
  2), a goal's signal paint, or the flag of the Field. I read the 64 crops of round r3: the eye
  finds him at once in each.
- A first, wide spotlight (round r2) did little for the measure. A soft change of light over a
  large place is no shape. The iris has an edge of his size.

### The pink block (point 2)

The pink block was the foam backstop (`foam` in `range_world.py`) at the end of stages 1 and 2. It
was a plain box. `_foam` in `rigs.js` now draws it as crash mats of 1 m in two tones, each with a
grip, and two straps over them. `_foamFrame` puts a steel cap and two columns behind the lane.
The sim's box stays for the measures and is not drawn. Read in full pictures of stage 1 on this
PC's GPU.

### The launcher switch (point 3)

"Sling 1 / Cannon 2" read like tiers. Each button now has a mark of its device and its name, and
no number. The keys 1 and 2 still pick them, and each button's tip names its key.

### The cues (point 4)

- A gold dot with two pulses shows on Loadout when the button first shows. It goes when the player
  opens the panel.
- The same dot shows on Stages when the six stages are clear. It goes when the player is on a long
  stage. The stage list has a group "Long stages" with the line "All gear is free here." (Changed
  on 2026-12-08: "More stages" and "Play them at any time.", because the gear is not free there.)
- The card of the last stage's clear has the line "Next: the long stages. All gear is free there."
  (Changed on 2026-12-08: "Next: the first long stage.")
  and its second button opens the first long stage (Enter).
- The browser keeps the seen cues under `squishy_range_look_cues_v1`, apart from the game's save.

Behaviour lines in `range_mode.js` (few, for the card's offer): `longOffer`, the branch for it in
`next()` and in the Enter key, `card.dataset.long` and the second button's label in `renderCard`,
and the argument of `lookUi.sync` (`allClear`, `course`). `dressRangeUi` gets `card` and `stageBox`.

### The small ones (point 5)

- **One money form.** `formatMoney` in `range_money.js` gives a whole amount with no cents ("$0",
  "$65", "$12.40"). The bar, the Shop, the card and the log use it (`dollars` in `range_logic.js`
  calls it). The pill counts in whole dollars when the target is whole. The money test has the
  new form.
- **The stage name stays whole.** The stage box is never narrower than its name and its own
  edges (`keepName` in `ui.js`). The goal's line gives way. Round u7 still cut 2 px of the name
  on stage 6 at 1366x768 during the aim, because the box's width has its padding in it.
- **The Loadout's material swatches have the body colours** (`MATERIAL_COLOURS` in
  `range_mode.js`). They had four colours that no body has.

### Checks of the playtest list

- Round u7 on the Apple M6 at 1920x1080 and 1366x768, through the Room entry: the cue on Loadout
  on stage 6, the card of the last stage's clear with its offer, the stage list with the long
  group and its cue, and the bar on the Viaduct after Enter. No console error. No part of the bar
  goes over its end. The money reads "$0", "$65", "$87" and "$587".
- Round u8 after the fix of the stage box: no name is cut, at both sizes, at rest and in the aim.
- Round r3 on the Apple M6: 64 pictures, no console error.
- The Range client tests pass (107). All client tests on the Mac: 302 of 303 pass. The one
  failure is the Python reference codec test, which fails on `main` on that Mac too.

## The hit step: pieces, cracks and the replay (rounds b1 to b5, c1 to c4, x1)

The sim team's hit step gives a broken barrier real pieces (`server/range_hit.py`,
`client/src/range_slabs.js`), a mark for a near miss and a replay (`client/src/range_replay.js`).
The look dresses them. It changes no place, no size and no physics.

### The check of the mechanics step

The question was only: does something break the game or kill the feel. The runs were on this
PC's GPU and on the Apple M6, through the Room entry.

- Each of the four barrier types breaks into real pieces. A piece hits Boop. The run ends with its
  card in 1.5 s to 4.5 s.
- A Jelly Boop tears at a full pull of the cannon. The beat of the injury plays.
- A near miss on the brick wall and on the cardboard door shows its crack.
- Stage 6 clears with the recipe of the sim team. The Viaduct cleared one time in two runs, and the
  Field flew more than 600 m (round k1).
- The replay plays the injury and the pieces with a still camera. The card comes back after it.
- No run gave a console error.

The reading of `range_hit.py` and of the changed parts of `range_world.py` found no fault that
breaks the game. One thing is not exact: a piece hits Boop as a box that turns about one axis
only, and the picture turns the piece about three axes.

**One fault in the replay, in the mode file.** The SCENE handler of `range_mode.js` set the goals
from the live state in a replay too (`view.setGoals`, `view.setDamage`). The live state has the
barrier as broken. Thus, near the replay's start, small debris fell from a wall that stood, before
Boop came to it, and the break sound played again. Round x1 shows it on the M6 at both sizes. A
guard is there now: these two calls do not run in a replay. Two things stay for the session that
owns the replay. The small debris and the dust of the live break do not play at the replayed
break (the real pieces do). The wall's gauge is green from the replay's start.

One note for the feel: a near miss on glass and on timber is rare. On stage 2 a pull of 0.58 gave
30 % of the need (no crack) and a pull of 0.61 broke the glass. On stage 5 a pull of 0.66 did not
reach the shutter and a pull of 0.69 broke it.

### What the look did wrong with the hit step, and the fix

- **`post.clear()` did not exist.** `range_mode.js` calls it at each replay and at Again. It was a
  call with no effect. It exists now: it stops the hold and the spotlight.
- **The marks of the end showed in the replay before their time.** A smear and the pool were on
  the floor when the replay started. `hurt.replay(on, durationS)` hides the marks that came in the
  clip, and puts each mark back as it was at the replay's end. The injury itself stays.
- **The rest read (rim, patch, ring, spotlight) is off in a replay.** The replay has its own frame.
- **The pool stayed and grew at a place that Boop left.** A piece can push a body that leaks. The
  pool stays there as a mark now, and a new pool starts under him.
- **A smear on a barrier that breaks** goes with the barrier (this was true before the hit step,
  and the sim team added a guard for a barrier that broke in the same frame). No smear is on a
  piece: the look has no contact place for a hit of a piece.

### The pieces (`range_look/pieces.js`)

`RangeSlabsView` makes one entry for each piece of the sim. The look dresses the entry one time
(`look.slab(entry, s)`) and hides the plain meshes.

- **Cardboard:** two leaves of board on their crease, each with a torn edge and the board's flutes
  on the cut faces. The fold angle is the sim's.
- **Glass:** a pane with broken corners, or a pointed shard. Each has two bright edges and one
  glint.
- **Timber:** a plank with pale splinters at both broken ends.
- **Brick:** a block of bricks in two or three courses with mortar joints, or one brick with
  mortar on its bed face.

The dust at the break was there before (`fx.breakAt`): it takes the stage's light.

### The cracks

A barrier is a strip of 24 cm at the start zoom, which is about 30 px. A crack across that strip
cannot be seen. The crack goes along the strip, with corners, and the hit pushes pieces out of the
far side so that the outline changes.

- **Brick:** an ink fissure in steps along the joints, with a pale chipped edge, and three to six
  bricks pushed out of the far side.
- **Timber:** a split in a zigzag along the grain, and two to four splinters out of the far side.
- **Cardboard:** one V-shaped fold, and a flap out of the far side.
- **Glass:** white frost at the hit, and six to ten chalk rays.

The far side is the side away from Boop (`_farSide` reads his place). The crack grows from 45 %
of the need to 95 % (`PIECES`).

A crack on the stage 5 shutter, on the stage 6 timber and on the stage 6 bricks came from a test
value in the browser (round c4), because no run of the rounds gave a near miss there.

### The replay's frame

A replay has a calm frame of its own, with no text over the play space and no camera motion:

- The picture loses half of its colour and gets a warm tone.
- An ink bar is at the top (under the interface band) and at the bottom, each 7 % of the height.
- A thin gold line on the lower bar shows how much of the replay is over.

The frame comes in 0.25 s and goes in 0.2 s (`post.js` `uReplay`, `look.replay`).

The card has a quiet control **Replay** with the key cap V, under the card's two actions. Before
this, nothing on the page told the player that V plays a replay.

### Hooks in files of other sessions

- `range_slabs.js`: `this.view.look?.slab?.(entry, s)` after `_makeSlabMesh`, and
  `this.view.look?.crack?.(overlay, it, share, hitT, side)` after `_buildCrackOverlay`.
- `range_mode.js`: `view.look?.runEnd?.()` after `replay.freeze()`,
  `view.look?.replay?.(true, replay.durationS)` in `startReplay`, `view.look?.replay?.(false, 0)`
  in `stopReplay`, and `replay: () => startReplay()` in the call of `dressRangeUi`.
- `range_mode.js`, the SCENE handler: `if (!replay.active) { ... }` around `view.setGoals` and
  `view.setDamage` (the replay fault above).

`hurt.reset()`, which `startReplay` calls, does not exist. That is as it must be: the injury stays in a
replay.

### The crash mats

In a real run on stage 1 the pink foam at the end is the stack of the look's crash mats.

### Checks of the hit step

- **Pictures:** `--mode hitlook` of `tests/tools_mac/jobs/range_look_shots.cjs` plays eight real
  runs at 1920 by 1080 and at 1366 by 768 through the Room entry: the four breaks, two near
  misses, the Jelly tear and stage 6. Two runs play the replay from the card's control. Round x1
  on the Apple M6: each of the 16 runs gave its pieces or its crack and its card, the replay's
  frame came and went, the card came back, and no run gave a console error.
- **Tests:** `tests/e2e/test_range_look_pieces.mjs` (the crack's start and size, the crack stays
  on its barrier, the shape of each piece, the replay control's words and mark).
- A short run gives a short replay: the Jelly tear at the cannon ends in 1.3 s, and its replay is
  2.4 s long.
- **Round x2 on the M6, with the guard:** the brick replay shows no debris before the hit at both
  sizes. The wall's gauge is green from the start (see the fault above).
- **Node tests on the M6:** 309 of 310 pass. The one failure is the protocol test that needs the
  Python environment of the PC. It failed the same way in each earlier round. On the PC the result
  is the same, for the same cause (the worktree has no environment of its own).

## Two freezes in the look's modules (rounds pg1 to pg3, bk1, perf1)

The performance session found two places where the look held the page (`docs/worklog/opus-perf.md`).

### The trees' sheet

`flats.js` painted the sheet at once in `setStage`. That draw built the paint's shader on the main
thread: 0.33 s at a first visit. The paint waits now (`prepare`), and the look starts it in its own
frame. The Range's first frame is a warm-up pass (`shader_warm.js`): the renderer builds the
program in the background and draws nothing. `_bake` sees that no frame was drawn, and the sheet
keeps waiting. The next real frame paints it.

The paint's material stays. Before, each paint made a new material and freed it, so a new kind of
tree built the program again. The look paints a new kind into the same target. A new size (a quality
level) gets a new target.

Round bk1, a new browser profile on this PC: the warm-up pass took 0.6 ms and the paint 0.7 ms.
Each of three more stages took 0.1 ms.

### The first break

The first break of each material built its programs in the flight: three for the door (the debris
chunks, a leaf of a piece, the crease), one for glass, two for timber, four for brick. The door
break held one frame for 121 ms (round pg1). The quiet face of a goal's board was one more program
at the first goal that Boop met.

`pieces.warm(parent)` makes one piece of each shape, one crack of each material, one debris chunk
of each material and one quiet board. The set stays under the view's group, hidden and very small.
The warm-up pass builds the programs of each mesh in the scene, the hidden ones too. The set also
shows for three frames at each stage and at each change of quality, as the injury's set does: that
is for a GPU with no background build, and for a change of the light.

The set uses the real code (`dressSlab`, `dressCrack`, `dressDebris`, `_boardMat`), so its programs
are the programs of the real pieces. Round pg2: each first break built 0 programs.

The first try put the set under the rig's group. The view empties that group at each stage, so the
set was not in the scene, and nothing changed. The view's own group is the correct parent.

### Checks

- `tests/e2e/perf_check.py` on this PC (RTX 4080 SUPER, Chrome, 164 Hz), one run: PASS. Stage 1
  flight with the door's break: the longest frame 18.2 ms, 0 programs linked, 0 long tasks. The
  Range opens in 0.55 s (0.8 to 1.1 s on the perf branch), and the longest frame of the open is
  309 ms (594 to 643 ms on the perf branch).
- The longest frame of the open is 170 ms of the worker's message and 132 ms of the frame's
  script. They are not a shader build of these two places. Their cause is not found.
- `tests/e2e/test_range_look_warm.mjs`: the sheet is not painted in `setStage`, a warm-up pass
  leaves it waiting, one material serves each kind and size, and the warm set has each shape.
- Pictures of stage 1, stage 5 and stage 5 at Low: the trees are there.

## The play-through of the three features (2026-12-08, sessions p1 to p3)

The progression, the toy box and the performance repairs went to main on one day. This session
played them together as a new player: real Chrome on this PC (RTX 4080 SUPER), 1920 x 1080, a new
save, real pointer drags and keys. The path: the room with toys, stages 1 to 6, the Greenhouse, the
Open Field, the Viaduct, with each buy that a card offered. The play found seven faults. This session
repaired each one.

1. **The room's pieces stood on the Range.** A fan and a pad that the player put in the room showed
   beside the launcher of each stage, with the fan's air on, and the server let them act. Repair:
   `room_build.js` hides the room's pieces while the Range is on (1 line). `toy_backend.py` does not
   run the room's air and contacts on the body while the Range is on (2 conditions). Test:
   `test_the_rooms_pieces_stay_in_the_room_when_the_range_is_on`.
2. **The Build step did not show the track on a tower stage.** On stage 6 and the Viaduct the play
   view has no floor: a picked toy had no ghost in view. On stage 5 the tray lay over the track.
   Repair: a toy picked from the tray eases the plan view down to the floor frame
   (`PlanView.toFloor` in `range_logic.js`, the hook `onPick` in `toybox.js`, 1 line in
   `range_mode.js`). The player caused the move, it has no overshoot and no zoom, and "Back to Boop"
   is the way back. A view that is on the floor frame does not move.
3. **A click on a pan arrow moved nothing.** The arrow panned only while held: a click moved the
   view 0.1 m. Repair: a click counts as a hold of 0.3 s (`PAN_TAB.tapS` in `range_pan.js`): the
   view moves about a quarter of its width.
4. **The Stages list said "All gear is free here."** That was true before the progression. Each
   stage past the track now uses the player's own kit. Repair: the group is "More stages" with the
   line "Play them at any time.", and the last card says "Next: the first long stage."
   (`LONG_WORDS` in `range_look/ui.js`).
5. **The Greenhouse and the Viaduct did not say their goal.** The bar showed only the name. The
   Greenhouse needs a toy under the glass: a pull alone fails, and nothing said so. Repair: the
   bar shows the `goal_text` of a stage past the track (`range_mode.js`, 2 lines).
6. **The Range's pan arrow and goal sign stayed on the room.** The frame step that sets them stops
   when the Range goes off. Repair: the Range-off block hides the two (`range_mode.js`, 2 lines).
7. **The chosen tool of the room went blank under the pointer.** The hover rule of `styles.css`
   made the button white, with white text. Repair: one rule that keeps the colour.

The existing functions that changed:

- `onScene` of `room_build.js`.
- The body step of `toy_backend.py` (steps 1b and 7b).
- `ToyBox.pick` of `toybox.js`.
- In `range_mode.js`: the `ToyBox` context, the title of the bar and the Range-off block.
- `createPanTabs` of `range_pan.js`.

New: `PlanView.toFloor` and `PAN_TAB.tapS`.

Pictures: the sessions wrote numbered pictures (not tracked). The checks after the repairs are in
session p2 (the track view of stage 6 and the Viaduct, the Stages list, the bar of the Greenhouse)
and session p3 (the room after the Range).

## Not proved, and not yet good

From the play-through of 2026-12-08:

- No torn limb showed in the play. Each pull that was too hard ended as a knock-out in the launcher
  (`crush_launch`), before a wall. The picture of a torn limb with the three features together is
  not proved.
- The Viaduct is not cleared: one flight only. The Open Field has one flight.
- The buy of the two body toys (Balloons, Rocket) and of a second toy of a kind is not played.
- The sound is not judged: the session has no ears. No sound code changed.
- `tests/e2e/perf_check.py` on this branch: the first run failed, the second run passed. In the
  first run, jobs of a different project used about 46 % of the CPU. The sim of the stage 1 flight
  ran at 0.575 of real time in its slowest second, and Boop held still in 13.9 % of the frames.
  The frame times were good. The base `311dabf` passed minutes later (0.911). The second run on
  this branch, with about 22 % CPU load, passed (0.843, stall 8.1 %, the Range's open with a
  longest frame of 400 ms against 255 ms on the base). One run each: the difference between this
  branch and the base is not proved to be only the PC load.
- Node tests: 349 of 350 pass. The one failure needs `.venv` in the worktree. Server tests: 360
  pass and 2 fail (`test_recovery.py`, `test_soak.py`). The same two fail on the base on this PC.

- **No person judged the replay's frame in motion.** The pictures are stills.
- **The cracks on the stage 5 shutter and on the stage 6 timber and bricks are from a test
  value.** No run gave a near miss there.
- **The Viaduct cleared in one run of two** with the flight check's recipe, which is older than
  the Viaduct's new layout. The other run ended short of the bricks.
- **The pool that a piece pushes Boop away from** is tested by reading only. No run of the rounds
  gave that case.
- **The hit step in the web preview** (the stand-in physics) is not in these checks.

- **The injury of the rest matrix is the look's only** (the page hook). The sim's own tears at
  rest are in two pictures of stage 1 and 2 on this PC's GPU, and they read the same way.
- **No person judged the spotlight in motion.** It comes in 0.55 s and goes in 0.15 s. The
  pictures show its end state.
- **A Boop that walks faster than 0.9 m/s after the break gets no rest read** until he slows
  (one Dough on stage 4 in round r3).
- **The Loadout cue and the Shop's dot can show at the same time**, and the Stages cue with them
  after the last clear. Each has its own meaning, but three gold dots are many.
- **On the last stage's card the gold button is still "Again".** The offer of the long stage is
  the second button (Enter). A swap changes which key does what, and that is the Range session's.

Said plainly:

- **The Shop writes "$0" and the bar writes "$0.00".** The two pills have the same look. The Shop's
  own proof (`tests/e2e/range_shop_shots.py`) reads the short form, so the number format stays.
- **The interface is not judged by a person in motion.** The pictures are stills on the Apple M6
  at 1920x1080 and 1366x768, and the same pages on the PC's GPU.
- **The hold of a launcher tear comes 0.25 s after the break.** The frame reads as a tear in the
  pictures. A person did not feel the timing yet.
- **The broken-leg launch of main's tool gave "Short" with no break on the Mac**, in ten launches.
  On the PC the same launch broke the leg. The cause is not found.
- **Two of five clean Viaduct flights with all the kit ended in a knock-out at the far wall**, at
  127 m. The card then says "Pull less, or wear a helmet.", and he wears one.
- **The gate of the Viaduct and the pieces of the Field are not judged by a person in motion.**
  The pictures are stills and one clean flight for each course.
- **Each break in the pictures is at the launcher or at a barrier.** No launch of the list tore one
  limb alone in the flight. The two legs go together at the cannon.
- **The warm-up of the injury's shaders is not measured on a slow GPU.** On the M6 the frame of
  the beat is in time with and without it.
- **No limb tore alone in a long flight**, and no knock-out came late on the Field. Each break of
  the flight rounds is at the launch.
- **The sounds of the injury are not heard by a person yet.** They are numbers only.
- **A laptop with no graphics card is not measured.** No such machine was in reach. The only real
  GPU measured is the Apple M6, which is strong: Low costs 2.1 ms a frame there. The start measure
  of Auto and the guard are the answer for a weak GPU, and they are tested by numbers only.
- **The limit of 8 cores for a CPU renderer is a judgement.** The only CPU renderer measured has
  12 cores.
- **The camera check of proof 2 failed in 1 run of 4 with the look on the real GPU**, and in no
  run of 3 on `main`. The samples show a join of two launches in the check and no motion of the
  camera (see "Checks after the merge"). That is a reading of the samples. A fix of the check
  would prove it.
- **Proof 2 with the look on the real GPU is not a test in the repo.** It ran through the probe.
- **Proof 1 did not run after the merge.** Before the merge it failed on the Mac lab on the look
  and on `main` with the same log.
- **High at two pixels for each screen point is not timed** (the job's screen has one).
- **On stages 1 and 2 the goal measures stronger than Boop** in the squint check. Boop is second.
- **On stages 3 to 6 the goal is not in the launcher's frame.** Its sign at the edge is small.
- **The small orange pointer at the left edge of the frame** is main's own and has no dress.
- **The hedge of stage 2 is a plain dark box**, and the piles at the fence are simple shapes.
- **A shadow on the ground is lighter than the light gives.** It is a painter's choice.
- **The landmarks are simple** (a barn of painted boxes with boards). A tree comes from six
  painted shapes for each kind, so a long pan repeats them.
- **A shadow on the grass has a spiky edge** (each blade takes the shadow by itself).
- **No hit-stop** and no ambient occlusion in screen space (see "Decisions").
- **No phone work**, by the owner's order.
