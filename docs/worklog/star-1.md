# star-1: the player sees Boop's body on Your Track

Branch `star-1`, from main at 9d4534e. 2026-12-10.

The owner's rule: the body is the star. On Your Track the body was mostly lost. He was about 30 px
at the sling. At the end of a run the card showed over the start of the track, because the
machine's tour panned away the moment he came to rest.

## What the player sees now

**The Boop cam** (`client/src/boop_cam.js`). A round window at the top right of the page, under
the top bar. It always shows Boop large, while the main view shows the world.

- It draws only Boop: his body, face, gear, the marks of his powers, the toys on him, a torn limb,
  and the sling while he sits in it. The world is not in it. Its ground is a still, soft backdrop
  through the same grade as the page.
- So the window has no motion of its own at any speed. No ground streams past at 40 m/s, a hit
  gives no jerk, nothing shakes. Only his body moves in it.
- Its camera looks at his middle (torso and pelvis) from a fixed angle, a little from the front and
  from above, so his face shows. It holds him at the same size: when his picture grows in flight,
  the frame grows with it.
- The window never moves on the page and never changes its size. It fades in and out (0.45 s).
  If its place must change (the top bar gets a second row when the game opens), it fades out,
  takes the new place while hidden, and fades in. It never slides.
- A big moment (a burst, a break, a wired piece that fires, a pop, a knock-out) warms its rim gold
  for about a second. No
  text, no number, no motion of the view.
- It shows from the sling to the rest after the run, and in a replay (V) with the replay's own
  size. It hides in the Shop, in the intro, and off his track.

**At the sling.** In the window he sits in the pouch, face to the player. The pull stretches him
and the band. His eyes look along the aim, out to where he will go. In flight his eyes look where
he goes (`gazePoint` in `range_mode.js`, given to the face in `main.js`).

**At the end of a run.** The view eases in to a rest frame on him (`FAR_CAM.restK`: 0.35 of the
play view, about 8 m). When a break of this run is within 14 m of him, the frame holds him and
that break with 6 m of room (`wreck_view.js` keeps the place of the last break). The card goes to
the left on his track, away from the window. The machine's tour starts only after the view has
rested on him for 4 s (`REST_HOLD_MS`).

## How each view change moves

- The window: still on the page. Fades only. Its camera follows his middle with a 0.035 s
  smoothing and its size with a 0.12 s smoothing, over a still backdrop.
- The rest frame: the Far Field camera's own critically damped spring (no overshoot), about 2 s.
- The flight camera is not changed.

## Played

The built preview in headless Chrome on the GPU, from join-3's saves. Pictures in
`.local/lab/star-1/` (not tracked).

- `t2_sheet_a.jpg`: the sling, the pull and the launch, with the window.
- `a15_end.jpg`: the first arrival in Rooftown at 196 m. The card "Rooftown!" shows over the
  town, the arch and Boop in the smash puff, then the rest frame holds him and the house front.
- `s17_sheet.jpg`: a knock-out on the water tower glass at 235 m. The window shows him limp, the
  rest view holds him in the street between the houses.
- `inset_crops.png`: the window alone: sling, pull, flight poses, the gold rim at a smash, the
  knock-out.
- `rp_sheet.jpg`: a replay of the knock-out with the window.
- `b0_02_card_later.png`: before: the card over an empty field, Boop not in the frame.

No page errors. `test_range_far.mjs` passes (15), with the rest frame's test changed to the new
rest frame and one check that a near break is in the frame.

## Cost

The page's whole render with the window on: 1.2 to 1.6 ms. Off: 0.9 to 1.3 ms (1600 x 900, pixel
ratio 1, Medium, on this PC). The window costs about 0.2 to 0.5 ms a frame. The page stays at
60 frames a second. The second draw skips the scene's matrix update and the shadow map: both come
from the main picture of the same frame.

## Not done or not seen

- His face is small in the window when he flies head first away from the camera. The camera angle
  is fixed. It does not turn to his face.
- The main view at the sling is not changed: he is still about 30 px there. The window carries his
  body.
- Not played: a wired chain on the page with the window, a long flight past 1 km, a weak GPU.
