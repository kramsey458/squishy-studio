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
| `world.js` | The lane (a deck with a kerb), the land as real 3D that rolls to the horizon, the ground cover, trees and props, the place's landmark. |
| `far.js` | Three ridge plates and a cloud plate, painted by their shaders, fixed to the world far behind the land. |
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
- **Nothing tall in the first 30 m behind the lane.** The lens is long (22 degrees): a tree 15 m
  behind the lane is as tall as the frame. The eye must stay on Boop and the rig.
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
