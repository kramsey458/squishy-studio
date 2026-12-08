# Worklog: the Range's look

**Owner:** the look session (branch `look`, from `main` at c8ba077)
**Date:** 2026-12-07
**Status:** in work. See "Rounds" for what the pictures show now, and "Not proved" for what is open.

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
| `far.js` | Three ridge plates and a cloud plate (three rows of heap clouds), painted by their shaders, fixed to the world far behind the land. |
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
| Cloud rows | 2 | 3 | 3 |
| One cell of the tree sheet (pixels) | 256 | 512 | 512 |
| Multisampling | 2 | 4 | 4 |
| Glow | no | yes | yes |
| Pixels for one screen point (most) | 1.0 | 1.5 | 2.0 |

The style is the same on each level. A guard steps one level down when the 95th percentile frame
is over 24 ms for 240 frames. It never steps up. `?look=low|medium|high` picks a level and stops
the guard. `window.__squishyLook` has `stats()`, `setQuality(name)` and `closeup(on)` for the
checks. There is no settings control in the page yet.

## How to prove it

Pictures and frame times come from a real GPU: `tests/tools_mac/jobs/range_look_shots.cjs`, a job
for the Mac lab (`scripts/mac_job.py`, Chromium with Metal). The job refuses a software renderer.
It enters as a player does: the play room first, then the Range.

```
python scripts/mac_job.py run --mac m6 --name look-rN --push server --push client --push assets \
  --push tests/tools_mac/jobs/range_look_shots.cjs -- \
  node tests/tools_mac/jobs/range_look_shots.cjs --python python3 --out out --mode shots --tag rN
```

`--mode times` measures frame times with no frame limit. `--mode smoke --soft` is a short pass on
a CPU renderer for page errors only. Its pictures are not evidence of the look.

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

## Frame times

`--mode times`, 1920 x 1080, one pixel for each screen point, no frame limit (the interval
between two frames is the cost of a frame). Each cell: the middle frame and the 95th percentile,
in milliseconds.

**Apple M6 (Metal), round 6:**

| | Stage 1 launcher | Stage 1 whole rig | Stage 1 flight | Stage 6 launcher | Stage 6 whole rig | Stage 6 flight |
|---|---|---|---|---|---|---|
| `main` (the old look) | 1.4 / 2.7 | 1.4 / 2.7 | 1.2 / 2.6 | 1.4 / 2.7 | 1.3 / 2.7 | 1.3 / 2.6 |
| Low | 2.9 / 3.6 | 2.8 / 3.6 | 2.6 / 3.7 | 2.7 / 3.5 | 2.7 / 3.6 | 2.5 / 3.8 |
| Medium | 3.3 / 4.8 | 3.3 / 4.5 | 3.3 / 5.2 | 3.2 / 3.9 | 3.4 / 4.2 | 3.3 / 4.7 |
| High | 3.4 / 6.1 | 3.4 / 5.9 | 3.4 / 6.4 | 3.3 / 4.2 | 3.4 / 5.2 | 3.4 / 5.8 |

Draw calls: 123 to 167. Triangles: 167,000 (Low) to 424,000 (High). The look costs about 1.5 to
2 ms more than the old look on this GPU. The job's screen has one pixel for each point, so
the timing does not show the cost of High at two pixels for each point.

The count of lights is 2 at the launcher. After a hit the read-out showed 3 for a short time: the
third is the scene's own impact pulse (a point light of 2.2 m that fades in a part of a second,
`StudioScene.impactLight`). The look keeps it, because it is a part of the hit's feel and not a
light of the place. `stats().lightNames` gives the names.

### Round 7 (Apple M6, Metal): the play room after the Range

The job now takes a picture of the play room before the Range and after it. After the Range the
room has its own four lights again, its walls and floor are the same, and Boop has his room
material. The look's two lights are off. No page error.

## Checks

- `node --test tests/e2e/*.mjs` on the Apple M6 (a Mac lab job): 239 tests, 238 pass, 1 fail. The
  one failure is the known codec fault ("Python reference codec unpacks JS-encoded INPUT and
  COMMAND").
- `python scripts/prepush_scan.py --all`: clean.

## Not proved, and not yet good

Said plainly:

- **`python -m pytest` and the Range proofs of docs/RANGE.md section 9 did not run.** The owner
  played on the PC, so the orchestrator put a hold on each test run there. The Mac lab has no
  `pytest` and no Python browser driver. The look changes no server file and no physics file.
- **A laptop with no graphics card is not measured.** No such machine was in reach.
- **High at two pixels for each screen point is not timed** (the job's screen has one).
- **Stages 3 to 6 are judged at the launcher and in the whole-rig view only**, not in a hit.
- **The landmarks are plain** (a barn of flat painted boxes). The lintel and the foam pad are plain
  blocks. A tree comes from six painted shapes for each kind, so a long pan repeats them.
- **A shadow on the grass has a spiky edge** (each blade takes the shadow by itself).
- **No control in the page for the quality level.** The level comes from the guard, from
  `?look=low|medium|high` or from `window.__squishyLook.setQuality`.
- **No hit-stop** and no ambient occlusion in screen space (see "Decisions").
- **No phone work**, by the owner's order.
