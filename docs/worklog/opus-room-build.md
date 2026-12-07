# Work log: the room builder (branch `room-build`)

The owner's words (2026-12-07): "give the user a configurable way to expand
the room (make it side scrolling if thats possible) and the ability to place
props such as nails in the wall, walls, etc things to make the physics sim in
the room more exciting". The room pays nothing and has no felt caps
(`docs/MVP.md`). Desktop is the target. The protocol: `docs/PROTOCOL.md`
section 11.

## What a player can do

- **Build** (start of the tool bar) opens the tray. The tray has five pieces,
  the room width (1x, 2x, 4x, 8x), the ceiling (1x, 2x, 3x), a hall map
  (click it to look there) and Clear all (two clicks). Done or Escape closes it.
- A drag on empty space draws a plank, a spike board or a bouncy pad from the
  press point. A click puts a peg, a fan or a short piece. Shift gives angles
  in steps of 15 degrees. Level and upright snap within 4 degrees.
- A drag on a piece moves it. The server moves it during the drag (15 times a
  second), so a piece can push Boop. A drag on a round handle changes the
  length and the angle, or the aim of a fan.
- A right-click or the `Del` key removes a piece. Keys 1 to 5 choose a piece.
- The room size and the pieces go into `localStorage` and come back after a
  reload.
- In a larger room the view follows Boop with a calm dead zone. The wheel and
  the arrow keys move the view along the hall (Ctrl + wheel zooms). In build
  mode a middle drag moves the view with the hand, and a drag near the left or
  right edge moves it too.

## Decisions

1. **Each piece is a 2D capsule or circle through the full depth.** What the
   player sees is the contact shape. Boop cannot go round a piece in depth.
2. **The pieces live in `PieceSpace` (`server/room_build.py`).** It has its
   own bounds (up to 40 x 16 m), the pad cap as a parameter, longer planks for
   a stage, kind hooks, and a swept test. The Range can use it with no room box.
3. **The view window is the start room**, wider when the screen is wide and the
   height holds the camera fit. The camera fit does not change when the room
   grows. Only the scroll offset moves the camera. Boop stays the same size on
   the screen in each room size.
4. **The scroll has a speed limit and an acceleration limit with an exact
   discrete braking curve.** The smooth curve `sqrt(2 a d)` started to brake up
   to one frame late. The view then reached its goal at 0.29 m/s and stopped in
   one frame. With whole braking steps, each frame changes the speed by at most
   `a * dt`, also at uneven frame times (20 000 frames, 1/144 to 1/20 s).
5. **A room that gets smaller eases the view back.** It does not cut. A piece
   outside the smaller room goes off and comes back when the room is large
   again.
6. **One sound at most for each placed piece**: the `TOOL` event of
   `place_piece` and `remove_piece`. A move has no sound.
7. **The wheel scrolls only in a room larger than the view.** In the start room
   the wheel stays Depth / Zoom. The controls line under the play space tells
   which.

## Measured

- Contact: a body at 34 m/s and at the safety limit (100 and 400 m/s) does not
  go through a plank, a pad or a spike board, and no vertex goes into the core
  of a peg. A ball at 100, 300 and 400 m/s does not go through a plank or a
  peg.
- Feel (stand-in): pad bounce peaks 1.01, 1.26, 1.90, 2.45, 2.58 m (each bounce
  higher, the kick stops at 15 m/s). Spikes hold Boop about 0.75 s. A fan holds
  Boop at 1.9 to 2.5 m. A peg holds Boop at y about 1.37 m.
- Server tick with 30 pieces in the full hall (19.2 x 4.5 m): p95 5.9 to 7.7 ms
  (budget 16.7 ms). With 120 pieces: p95 about 16.4 ms.
- Browser, web preview, 30 pieces in the full hall, the view following Boop:
  60.1 fps at 1280x720 and 60.3 fps at 1920x1080 on the GPU of this PC (RTX
  4080 SUPER, ANGLE on D3D11, `--gpu`). Other programs used 31 % of the GPU.
  With software rendering (SwiftShader) it is 13.7 and 7.7 fps: that is the
  CPU renderer, not a gate number.

## Checks (desktop is the target)

- `pytest tests/server` (the soak deselected), after the merge of `room-free`:
  199 passed, 1 skipped. The 9 new tests at 100 and 400 m/s: 9 passed.
- `node --test tests/e2e/*.mjs`: 181 of 182. The one fail is the known one
  (the Python reference codec test).
- `tests/e2e/room_build_desktop.py` (with and without `--gpu`) at 1280x720
  and 1920x1080: every check
  passes (8x and 3x room, five kinds with the mouse, a drag moves a piece, a
  right-click removes it, the wheel scrolls inside the speed limit, a reload
  restores 30 pieces and the room, Clear all), 0 console errors, 0 failed
  requests. The screenshots show no text or number over the play space.

## For the owner to change

- The piece list and their numbers (`KINDS`, `PAD_*`, `SPIKE_*`, `FAN_*`).
- The scroll feel: dead zone 20 % of the view width, follow speed 1.2 view
  widths a second (`client/src/side_scroll_logic.js`).
- The room steps (8x and 3x) and the safety limit of 120 pieces.
