# Wreck 1: Boop is a wrecking ball

Branch `wreck-1`, from `ship-4` (1687d93). The order: the Range's chase becomes destruction.
Breakable structures stand on the wreck courses. Boop knocks them down. The pay counts what broke,
and a chain pays more than its parts.

## What it is

- **The block world** (`wreckcore/`, Rust, built by `scripts/build_wreckcore.py`). Boxes in the
  plane of the lane, with real contacts: two points with friction for each touching pair, warm
  starts, and sleep in islands. Ropes hold the hanging loads. Each block keeps its load (the
  impulse over 1/30 s, the same measure as a barrier's). A load over its strength breaks it.
  The page loads it as `client/src/wreckcore.wasm`. A native build serves the server and the tests.
- **Boop and the blocks** (`server/wreck.py` `collide_boop`). Each of his surface points pushes
  out of a block and trades impulse with it. A braced hit loads a block as it loads a goal. A hard
  block hurts a bare Boop through the same force samples as a wall (`tb._add_impact`).
- **The pieces** (`server/wreck_pieces.py`). A piece is a kind, a place and a size:
  `build_piece({"kind": "tower", "x": 12.0, "size": 1.5})`. `catalog()` lists the kinds with
  their words. The machine session (`machine-1`) can place them with this. The kinds: tower,
  glass house, crate stack, paint barrels, picket fence, stone pillar, scaffold, hanging loads
  (a crane), loaded shelf, block wall, stone on stilts.
- **The courses** (`server/wreck_courses.py`): six rows of `LONG_COURSES`, after the other
  courses. The first clear of one opens the next.

## The materials

| Material | How it breaks |
|---|---|
| Glass | Shatters into four shards at a light hit (150 N). |
| Brick | Crumbles into two halves. It holds a load (620 N). |
| Wood | Splinters into two along its length (420 N). |
| Crate | Falls apart into four boards (300 N). |
| Barrel | Bursts (380 N). The burst pushes the blocks near it and pops the next barrel. It pushes Boop too. |
| Stone | Never breaks. It topples whole and crushes what is under it. It hurts a bare Boop. |
| Steel | A fixed frame (a crane, a beam). |

A block that falls and does not break pays 0.6 of its value.

## The chain and the pay

- Boop's own hit is link 0. A block that another structure sets off takes the next link.
- A block pays its value × (1 + 0.5 × link), three links at most.
- The combo: each structure past the first that Boop hits himself adds 15% of the wreck, 45% at
  most.
- A course has a rate, as the other courses. A whole wreck pays 3 × the rate before the chain and
  the combo. The first clear pays 5 × the rate, a later clear half of it. A knock-out or a lost limb
  pays half of the wreck and no prize.
- The run card: one bar (the share wrecked, with the clear mark), one chip for each material
  ("Glass: 2 broke, 5 fell"), the chain ("Short tower → Glass house", +$), the combo. The motes fly
  from the structure that he hit and from the end of the chain. Nothing is written over the play
  space.
- The plan: before the shot, a tall structure shows a dotted quarter circle from its top to the
  ground. That is where its top lands. When the arc reaches the next structure, the player sees the
  chain. The arcs hide in flight.

## The six courses

1. **Tower Row** (clear 15%). A short tower falls on a glass house. A tall tower falls on paint
   barrels. A flat hit makes the first chain. A lob reaches the tall one.
2. **Glass Street** (30%). Stone pillars topple onto glass houses. A flat hit chains three
   structures. A lob drops into the big pillar.
3. **Hanging Yard** (35%). Loads hang from two cranes over crates and a glass house. A lob into the
   loads swings them and snaps ropes. A flat hit takes the things under them.
4. **Low Blow** (40%, cannon). A concrete beam hangs low. Heavy stone stands on wood stilts. Only a
   low hit takes the stilts out, and the stone falls into the rest (a chain of five).
5. **Bounce Alley** (30%). The structures stand far apart with pads between them. A ball that
   bounces through hits them all (the combo).
6. **Chaos Yard** (30%, cannon). A fence falls on a glass house, a big tower falls on barrels, a
   scaffold, a crane, stone on stilts. A hard flat cannon shot chains five structures.

The ramp: each course has more blocks, tougher blocks (`tough`), more stone and a higher rate.

## Real time

The page (the web preview: Pyodide with the wasm cores, Chromium on the PC's GPU, no game
running). One fresh save, played from Tower Row to the Chaos Yard: five yards cleared on the
first shot, the Bounce Alley on the third.

- Stage 1 (no blocks), in flight: 10.1 ms a tick, p95 18.5 ms.
- Tower Row (80 blocks): 8 to 10 ms a tick, 60 ticks a second.
- Chaos Yard (147 blocks, 253 with the fragments at the end): 10.9 ms, p95 19 ms, 60 ticks a second.
- Low Blow, the whole yard down at once (163 blocks): p95 24 to 27 ms, 55 ticks a second at the
  lowest.

The blocks cost little next to Boop's body. A yard holds about 150 blocks. The hard limits are
900 blocks and 420 fragments (`server/wreck.py` N_MAX, DEBRIS_MAX). Natively, one step of the block
world takes 0.03 ms for 91 awake blocks.

## Changed shared files

`server/range_world.py` (build, contacts, end wait, result, record, scene), `server/toy_backend.py`
(the step and the snapshot), `server/range_flight.py` (the courses join), `server/range_progress.py`
(the wreck pay), `server/range_readout.py` (a wreck block names the hit), `client/src/range_mode.js`
(card, motes, Stages, Next), `client/src/range_view.js` (the hook), `client/src/range_payout.js`
(the places of the wreck lines), `client/src/range_replay.js` (the replay keeps the blocks), `client/src/range_logic.js` (the log's word), `client/src/range_sound.js`
(one wreck sound), `client/src/preview_worker.js` (the wasm), `.gitignore`.
`tests/server/test_range_flight.py`: the list of course keys now names the six wreck courses (an old
rule, changed on purpose: the courses are new).

## Not done yet

- The desktop server needs the native block core (`python scripts/build_wreckcore.py --native`).
  Without it the blocks stand still: there is no NumPy path.
- The desktop server flies Boop on the NumPy body. The shots were tuned on the compiled core (the
  page), so the same shot can wreck less there.
- A new player still enters the Range at stage 1. The wreck yards come first in Stages.
- A fall arc shows only the forward fall of a tall structure. A swing, a snap and a burst show none.
- The fragments stay on the ground until the next run.
- Two old tests fail on `ship-4` too, so they are not from this change:
  `test_range_readout.py::test_short_miss_place_and_reach` and
  `test_range_open.py::...[longhall-fan and balloons]`.
