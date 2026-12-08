# The toy box (branch `toybox`)

The owner approved two ideas on 2026-12-08:

1. The toy box is the launch kit: one inventory of toys that work in the play room and on the Range.
2. The player builds the launch: before a run he puts toys from the box on the course, then he pulls.

His words: "increasingly absurd ways to keep boop alive while smashign through objects and completing
level objectives". His rule: high value, high impact changes first.

Homes:

- `server/toybox.py`: the toys (data), the placing rules of each stage, the build of each stage.
- `server/range_world.py`: builds the placed toys into the stage (`_toy_rows`, `_toy_command`).
- `client/src/toybox_logic.js`: the same rules in the page (pure). `client/src/toybox.js`: the tray
  and the pointer. `client/src/toybox_view.js`: the toys in 3D.
- Tests: `tests/server/test_toybox.py`, `tests/e2e/test_toybox.mjs`. Pictures: `tests/e2e/toybox_shots.py`.
- The wire: docs/PROTOCOL.md section 10.8.

## Part 1: place pieces on a course

What a player sees: at the launcher a small tray "Toy box" at the bottom left holds a Fan, a Bounce
pad and a Mattress, each with how many are left and the spots of the stage as dots. A click on a toy
makes a chalk ghost of it follow the pointer on the course. Where it may not stand, the ghost is red
and red strips on the lane show each place where no toy may stand. A click puts it down (a soft,
low knock). A drag moves a placed toy. A drop on the tray or a right click takes it back. The pan,
the wheel and the keys work while a toy is held. The pull is as before. The build stays for Again
and for each return to the stage.

Decisions:

- **A toy is a piece of the stage, not a new physics path.** A fan is a column of rising air (the
  `wind_at` hook of the Viaduct's fan). A pad is a pad of the stage's piece space. A mattress is the
  stage's foam (a rigid core under a soft shell). So the crush and the tear measure a toy's hit as
  they measure any hit, and a pad's whole-body kick is no hit (as before). The sim's contact search,
  substeps and hand-off are not touched (branch `perf2`).
- **The toy fan has a full core.** With the course fan's profile (`(1 - r^2)` across, fading over
  its height) a fan 2.8 m wide lifted a tucked Boop by 0.2 m: no reader sees that. A toy fan has a
  flat core with a soft edge, strong to half its height (`flat` in the fan's params). The Viaduct's
  and the Field's fans do not change.. At 75 m/s: a tucked pass rises about 2 m, a spread pass
  soars over a 6.5 m wall. Tucked against spread is a skill: the owner's "calibrate force".
- **A toy pad throws along its face from each side.** A kicker that slopes down toward the goal
  shows where it throws. In the first test a lob hit its tall end and the pad threw Boop back to
  the launcher. Now a toy pad kicks along its face normal wherever he touches it
  (`RangeSpace._pad_kick`): the shape never lies. The stage pads keep their own contact normal.
- **Floor only, x only.** A toy stands on the floor in the middle of the lane. The player sets one
  number (where), with one gesture. Height, angle and power are not in part 1: fewer modes over
  more hints (the owner's zero-confusion rule).
- **The placing rules come from the stage's own pieces.** No toy in the launcher (rig x -3 to 1.6),
  on the floor of a barrier, a target or a wall that stands on the floor (with 0.35 m free on each
  side), on a stage pad or mat, or past the stage's end. A piece whose low end is over 1.2 m (a
  ceiling, a lintel, a high glass) does not block: a toy may stand under it. `STAGE_BUILD` gives the
  spots of each stage (2 on stages 1 to 5, 3 on stage 6 and the Viaduct, 0 on the endless Field,
  which builds its course as he flies). A new stage needs no new rule.
- **The count of a toy is the limit in each place.** The box says "Fan x2": each stage's build can
  use two fans, and the room can too. A toy put in the room does not leave the Range short. The
  progression (branch `prog`) sets the counts and the prices later (`count`, `price_cents`).
- **The build belongs to the stage.** Each stage keeps its own build (server state, by stage key).
  Again keeps it, a return to the stage brings it back. It is not in the browser's save yet: a
  reload empties the builds. Recorded, not done: it is a small add when the owner asks.
- **Text only in the tray.** The tray is interface: names, what each toy does in three words, how
  many are left and one hint line. Over the play space there is no text and no number: the ghost,
  the red strips, the fan's rising ribbons and the pad's slope say it.
- **The toy fan has a body of its own.** The course fan's dress (three tall drums and two masts)
  read as a wall at this size in the first pictures. The toy fan is a flush grate in the blue frame
  of lift with one low blower behind the lane. Its ribbons show the reach of its air.
- **The mattress is drawn 6 cm under its soft face and not as deep as the lane.** In the first
  pictures its front edge hid Boop when he lay on it.

Measured (tests/server/test_toybox.py, stage 4, a sling lob of 0.35 at 40 deg that lands at 6.5 m):
the fan at 5.5 m lifts him 1 m or more over his first top and carries him to the wall. The pad at
6.3 m throws him on to the wall and never back. The mattress at 6.5 m stops him on it, and his legs'
crush share is lower than on the bare floor. Two runs of the same build and pull give the same path
to the bit.

Pictures (real GPU, real mouse, 1920x1080): `python tests/e2e/toybox_shots.py`.

Not proved in part 1: the reload of a build (not saved), a toy under a stage's ceiling (the fan's
air passes through planks: the stand-in's air does not know the pieces), the phone.
