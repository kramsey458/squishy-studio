# Work log: the Range's progression (branch `prog`)

The owner approved this job on 2026-12-08 with the words "go progression".
His prime goal: "an addicting, exciting, progress-filled core loop". The base
is two private studies of the structure of classic launch games. Only ideas
of structure carry over. No name, text, art, level or price table of another
game is in this work.

Each decision below has its reason. A number with the mark (dv) is a design
value.

## Part 1: barriers keep their damage

What a player sees: a try that did not break the barrier leaves a crack on
it. The crack is still there after "Again". Each more failed try adds a crack
and all the cracks grow. The barrier's bar starts with a dark red part. The
same launch that failed three times breaks the barrier on the next try. After
a clear the barrier is whole on the next visit.

Decisions:

- **The kept damage is a share of the whole need** (`carry`), and the barrier
  needs `need x (1 - carry)` on the next try. Reason: one number is the
  physics, the bar and the save.
- **A try keeps 0.35 times its share of the whole need (dv).** Reason: a near
  miss at 90 % breaks on the next equal try, a middle hit at 50 % on the
  fourth. Each failed run is a step forward, and a better hit is a larger
  step.
- **A hit under 45 % of the need keeps nothing.** This is the crack threshold
  that the sim had already. Reason: the owner's limit, "repetition alone
  never breaks a barrier that the player's gear cannot nearly break". A
  player who cannot crack the whole barrier gets no gain from repetition.
- **The cap is 70 % of the need** (the owner's number).
- **What cracks, stays.** The threshold is 45 % of the need of that run, not
  of the whole need. Reason: a crack that showed in the run and was gone
  after "Again" would be a lie of the read-out.
- **A barrier that broke in a failed run stands again** with one full step of
  damage. Reason: stage 6 asks for three breaks in one launch. A barrier that
  stayed broken would make that stage three small stages.
- **A target keeps no damage.** A bell does not crack. Stage 3 stays a stage
  of aim and of the launcher choice.
- **The cracks spread along the barrier.** The same launch hits the same
  place. Cracks at the same place would hide each other. The page draws the
  crack of each kept try beside the last one (`range_slabs.js` CARRY.spread).
- **The bar shows this run's hit only, over the kept damage.** Before, the
  bar showed the best hit of all tries. Now the kept damage is that memory.
  A hit that left no crack leaves no memory, which is true.
- **The stage proofs measure whole barriers.** The test hook
  `range_kit {"carry": false}` makes each try start whole. `StageRig` and
  the flight proof use it by default. The game's default is on.

Checked: `tests/server/test_range_carry.py` (6 tests), one more test in
`tests/e2e/test_range_hit.mjs`, and real-GPU pictures at 1920x1080 by
`tests/e2e/range_prog_shots.py --mode carry`. On the page, an equal weak
launch at stage 1 (47 % of the need) failed four times and broke the door on
try 5. At stage 4 (66 % of the need) it broke the bricks on try 3.

Not proved: no person has played it. The look of six cracks on a narrow
barrier is heavy (black bands). It reads at once, but it is not pretty.
