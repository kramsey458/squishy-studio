# Work log: the charged throw

Agent: opus (implementation sub-agent of the orchestrator). Date: 2026-12-06.
Question of the owner: is there a better way to aim and throw a bowling ball,
so that it hits Boop with very large force? Answer: a charged throw, on the
server only. CPU only, one core. Git: read-only. All numbers are from the CPU
stand-in (`ToyBackend`), not from the real solver.

## The gesture

- Press a prop tool (ball, crate, bowling ball) on Boop. The prop spawns as
  before.
- Hold the pointer still. After 0.15 s the charge starts. It is full at
  1.05 s.
- Let go. The prop flies at the aimed point. The speed rises with the charge.
- A release before 0.15 s is the tap of before, bit for bit.
- A press that moves the prop more than 0.06 m on the drag plane is the carry
  and fling of before. 0.06 m is about 0.9 degrees of view at the default
  camera distance (3.9 m), about 30 px at 1280 x 720. In the phone room it is
  about 0.5 degrees.
- The hold counts real seconds (game time over the time scale). It counts
  ticks only, so replay gives the same charge.

There is no new message and no new command. The constants go out in
`HELLO.charged_throw`. The live charge goes out as marker kind 6. See
`docs/PROTOCOL.md` §8. The protocol version stays 1.

## Constants

| Prop | Tap and charge 0 (m/s) | Charge 1 (m/s) |
|---|---|---|
| ball | 6.2 | 30 |
| crate | 5.4 | 26 |
| bowling ball | 5.8 | 32 |

Why 32 m/s for the bowling ball: the gate asks for 30 m/s or more. 32 m/s
gives a peak force 8 to 16 times the tap. It stays under the stand-in's
runaway limit (37.5 m/s vertex speed), so no hit needs a rollback.

## How the server makes it real

- `server/prop_throw.py` (new) has the data and the logic.
- Aim: the aimed point follows the pressed part of Boop. At the release, the
  server predicts the first touch of the prop on the real arc. If the centre
  aim touches more than 5 cm from the aimed point, it tries 12 other centre
  lines within one prop radius. It keeps the best one if it is 1 cm better.
  A line that touches the floor first is not used.
- Swept contact: only a prop faster than the normal cap (15 m/s) is swept.
  Each substep finds the first touch with a surface point of Boop (sphere or
  box against points) and moves the prop back to it, plus a skin of 0.25
  radius. The normal contact then gives the reduced-mass impulse. Slower props
  and the tap are not changed.
- The room box keeps a fast prop inside. The cap of a fast prop only goes down.
- Boop's vertex speed is clamped to the stand-in limit (21 m/s) after the prop
  contact, only while a fast prop exists.

## Gates (measured with `tests/server/measure_charged_throw.py`)

| Gate | Result | Numbers |
|---|---|---|
| T1 launch | pass | full charge: bowling ball 32.0, ball 30.0, crate 26.0 m/s, both rooms |
| T1 aim, charge 0.5 and 1 | pass | 20/20 each, both rooms. Worst miss 5.5, 5.9 cm (default), 5.1, 7.2 cm (1.3 m room) |
| T1 aim, charge 0 | fail | 18/20 in each room. The 2 misses are 8.3 and 8.6 cm, on the two hands |
| T2 | pass | 600 throws: 0 tunnelling, 0 outside the room, 0 non-finite, 0 with no contact, 0 rollbacks |
| T3 force | pass | full charge 2.6 to 6.4 kN, tap 0.16 to 0.76 kN, lowest ratio 8.4 |
| T3 Boop speed | info | full charge 3.6 to 19.0 m/s, tap 0.4 to 3.7 m/s. After a full charge Boop goes limp on 5 of 5 points and hits a wall on 3 of 5 |
| T3 volume in 3 s | fail | full charge 0.89 to 0.93 of rest at 3 s |
| T3 stretch | pass | full charge peak edge stretch 2.4 to 4.7, tap 3.3 to 4.7, a fling of today at 14 m/s 7.2 |
| T4 | pass | flight ticks +5.4 % (2.54 to 2.68 ms). New code 0.039 ms a tick. Paced real-time ratio 1.012, 0 hitches |
| T5 | pass | 134 passed, 1 skipped (119 before, plus 15 new). Tap and fling tests not changed. Replay bit-equal with charged throws in 3 rooms |
| T6 | no finding | full-charge bowling player 73.60 dollars in 60 s, varied player 89.04 (0.83 times) |
| T7 | pass | moved 0.042 m: charged. Moved 0.090 m: no charge marker, no charge, carry of before |

### T1 at charge 0: why the hands fail

The two failed points are on Boop's hands. At charge 0 the ball needs 0.11 s
to arrive. The brace reflex starts when the ball closes in. It pulls the arm
about 16 cm before the ball arrives. The ball then touches the side of the
body. With the reflexes off, the same two throws touch 2.3 cm from the aimed
point. The tap of today misses the same points by 8.5 cm. At charge 0.5 and
more the ball arrives before the arm moves. The aim cannot lead a reflex that
has not started, so this stays a failure of the gate.

### T3 volume: the stand-in recovers slowly after any hard hit

Boop goes limp after a full-charge hit. At 3 s its volume is 0.89 to 0.93 of
rest. It is back within 3 % at 7.9 to 8.9 s, or not within 10 s (2 of 5
points). Hits of today do the same: a tap of the bowling ball leaves 0.62 to
0.65 at 3 s on 3 of 5 points, and a fling at 14 m/s into the wall leaves 0.93
at 3 s (back at 8.4 s). Many tets are inverted after a hard hit, and the
cluster shape matching restores them slowly. This is a property of the
stand-in. It is not changed here.

## T5

Command: `python -m pytest tests/server -q --deselect
tests/server/test_soak.py::test_free_mode_memory_soak`, with the project
virtual environment and one thread. Result: 134 passed, 1 skipped, in 117 s.

## Files

| File | Change |
|---|---|
| `server/prop_throw.py` | new: constants, charge, aim, swept contact |
| `server/toy_backend.py` | 15 short blocks, listed below |
| `server/protocol.py` | `MARKER_CHARGE = 6` |
| `server/backend.py` | `BackendCapabilities.charged_throw` |
| `server/core.py` | `HELLO.charged_throw`, when the backend has it |
| `tests/server/test_charged_throw.py` | new: 15 tests |
| `tests/server/measure_charged_throw.py` | new: the gate tool |
| `tests/server/measure_economy.py`, `tests/server/economy_sim.py` | player `charged_bowling`, `Player.charge_toy` |
| `docs/PROTOCOL.md` | §8, and marker kind 6 in §2.4 |

Blocks in `server/toy_backend.py`: the import; `charged_throw=hello_info()` in
the capabilities; `self._throw = PropThrow(self)` in `__init__` and in
`_reset_world`; `on_press` at the fresh spawn in `apply_input`; the hold radius
`0.06` became `HOLD_RADIUS_M` (3 places) and the release calls `release_vel`
in `apply_input`; `self._throw.tick` in `step`; `sweep_start.clear`, `cap_for`
and `keep_in_room` in `_step_props`; `clamp_body_speed` in `_step_soft_body`;
`sweep` in `_collide_body_prop`.

## Not verified

- Only the CPU stand-in. No real solver, no GPU.
- No client: the client does not show the charge yet. The marker and the HELLO
  field are ready for it.
- The camera angles of the hold radius are estimates from the fitted still
  view, not measured in a browser.
