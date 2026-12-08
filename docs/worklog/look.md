# Worklog: the Range's look

**Owner:** the look session (branch `look`, from `main` at c8ba077)
**Date:** 2026-12-07
**Status:** ready for a read. "Rounds" says what the pictures show, "Checks" what is measured, and
"Not proved" what is open.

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
| `quality.js` | Low, Medium and High, and the guard that steps down. |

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

`?look=off` in the page's address gives the old look (for a comparison).

**A page that draws on the CPU keeps the old look.** A software renderer (no graphics driver)
gave 8 frames a second with the look on Low at 1280 x 720, against 43 with the old look (the
lab's CPU renderer, see "Frame times"). The page stalled so long there that the connection to the
server closed. So `createRangeLook` makes no look on a CPU renderer. `?look=low` in the address
turns it on there all the same.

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
- **Pieces are seen edge-on.** A floating piece gets a light frame behind the lane, so nothing
  floats with no cause. The frame is pale and thin, so it does not read as an obstacle.
- **No screen-space ambient occlusion.** Contact shade is a soft dark strip on the floor under a
  piece, and the shadow map. This is cheap and holds on Low.
- **No hit-stop.** It needs the physics or the server, which this job does not change.

## Quality levels

| | Low | Medium | High |
|---|---|---|---|
| Shadow map | 1024 | 2048 | 4096 |
| Ground cover tufts | 3500 | 12000 | 30000 |
| Set pieces | 55 % | all | all |
| Paint layers on far plates | 2 | 4 | 4 |
| Far plates | painted one time into a picture | painted each frame | painted each frame |
| Cloud rows | 2 | 3 | 3 |
| One cell of the tree sheet (pixels) | 256 | 512 | 512 |
| Multisampling | 2 | 4 | 4 |
| Glow | no | yes | yes |
| Pixels for one screen point (most) | 1.0 | 1.5 | 2.0 |

The style is the same on each level. A guard steps one level down when the 95th percentile frame
is over 24 ms. Its window is 240 frames, or 5 s with 10 frames or more, so that a slow machine
does not wait. Three intervals over 1.5 s one after the other also count as slow frames (one such
interval is a hidden page). It never steps up. `?look=low|medium|high` picks a level and stops the
guard. `tests/e2e/test_range_look_quality.mjs` covers the guard with no WebGL.
`window.__squishyLook` has `stats()`, `setQuality(name)`, `closeup(on)` and `part(name, on)` for
the checks. There is no settings control in the page yet.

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

`--mode times` measures frame times with no frame limit. `--mode parts` measures the frame with
each part of the look hidden in turn (the cost by part). `--mode smoke --soft` is a short pass on
a CPU renderer for page errors only (it asks for the look with `?look=low`). Its pictures are not
evidence of the look.

The Python suites run on the lab too, because the owner's PC was not free:

- `tests/tools_mac/jobs/py_checks.sh [pytest] [proof2] [proof1]` makes a venv in the job's own temp
  folder (the lab has no `pytest` and no Python browser driver) and runs the suites.
- `tests/tools_mac/jobs/py_probe.sh [sizes] [gpu]` runs proof 2 through `proof2_probe.py`: the same
  run and the same checks, with one line for each launch. With `gpu` the browser draws on the
  Mac's real GPU. Proof 2 itself asks for the CPU renderer, where the look is off.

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
look gives 43.5 and 34.9 there. This is why the look is off on a CPU renderer. It is not a
measure of a laptop.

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

## Checks

All of these ran on the Mac lab (Apple M6), because the owner's PC was not free. Each line gives
the result on the look and on `main` (c8ba077) by the same job.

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

## Not proved, and not yet good

Said plainly:

- **A laptop with no graphics card is not measured.** No such machine was in reach, and the only
  real GPU measured is the Apple M6, which is strong. Low now costs 0.5 ms more than the old look
  there. What that is on a weak GPU is not known.
- **Proof 1 fails on the Mac lab, on `main` too.** It did not run on the owner's PC in this job.
- **Proof 2 with the look on is not a test in the repo.** It ran through the probe on the real
  GPU. Proof 2 as written draws on the CPU, where the look is off.
- **The camera check of proof 2 is not stable** (see "Checks"). It failed in 2 of 3 runs with the
  look off, in 2 of 3 runs with the look on, and in 1 of 3 runs on `main`. The samples point at
  the check and at the camera's own follow, not at the look. That is a reading of the samples,
  not a proof: `main` has fewer runs on the real GPU (one) than the look (three).
- **On a slow page the stage 3 clear launch can give a knock-out.** Seen at 8 frames a second
  only. The cause is not found.
- **High at two pixels for each screen point is not timed** (the job's screen has one).
- **Stages 3 to 6 are judged at the launcher and in the whole-rig view only**, not in a hit.
- **The landmarks are simple** (a barn of painted boxes with boards). The lintel and the foam pad
  are plain blocks. A tree comes from six painted shapes for each kind, so a long pan repeats them.
- **A shadow on the grass has a spiky edge** (each blade takes the shadow by itself).
- **No control in the page for the quality level.** The level comes from the guard, from
  `?look=low|medium|high` or from `window.__squishyLook.setQuality`.
- **No hit-stop** and no ambient occlusion in screen space (see "Decisions").
- **No phone work**, by the owner's order.
