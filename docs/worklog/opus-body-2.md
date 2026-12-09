# Worklog: Body 2, first milestone (branch `body-2`)

The job: a major step of the in-house soft body that a player sees in the first ten seconds. The
test of each part: does it make Boop's body more fun before the owner's next play.

## The method, and why

The present body (Body 1) pulls each of the 3,004 vertices to the goal of 11 shape-matching
clusters, with a stiff spring (omega 56 to 86 rad/s). The local shape is the clusters' shape: a
press dents only the vertices under it, a hard hit loses volume (a drop loses up to half of it), and
the old error blur (`err_smooth`) smooths each dent away.

Body 2 keeps the skeleton (the clusters, the bones, the reflexes, the moods and the hurt read it)
and adds a physical skin and breath on the 1,528 skin vertices, after the elastic step of each
substep and before the contacts (`server/body2.py`):

1. Breath: the volume inside the closed skin is one XPBD constraint for the whole body (the
   closed-mesh volume; Mueller et al. 2007, XPBD of Macklin et al. 2016). Its force is his pressure.
   The skin that a wall or the floor holds does not move in it: the free skin bulges.
2. Skin: each of the 4,578 skin edges is a distance constraint (soft in stretch, firmer in
   compression), two passes in colour order. It replaces the error blur: a dent pulls the skin
   round it, and a deflated Boop folds.
3. Soft skin, firm core: the clusters' pull on each vertex goes with its depth under the skin
   (0.42, 0.66, 0.86, 1.0 by tet edges), softer still on the belly and the cheeks (x 0.68). The skin
   dents and jiggles; the skeleton holds the pose.
4. Air: a body state, 0.3 to 2.0 of the rest volume. The rest shape of the clusters and the bones
   follows it: above 1 he grows in each direction (a balloon), below 1 he goes flat along gravity
   and limp (a pancake on the floor, whichever way he lies). The skin keeps its length, so a
   deflated Boop has skin to spare.
5. Pressure waves: a hard contact (a skin speed change over 2.2 m/s) or a slap starts a ring at the
   hit that runs over the skin at 1.9 m/s and pushes it out as it passes.

Not a full tetrahedral layer: measured on this PC (WebAssembly in Node), a stable Neo-Hookean XPBD
pass costs 43 ns a tet (0.56 ms for 12,660 tets, 2.4 ms for 4.5 times as many). At 5 substeps a
tick that fits the room, but not the Range's launch (25 substeps a tick). The skin and breath cost
the same in both and take the visible part of the gain.

Not more elements: the visible gain comes from another method (the orchestrator's "or an equal
visible gain"). The elements that now carry the body's local shape went from 11 clusters to 4,578
skin edges, one volume over 3,052 skin triangles and 3,004 vertex springs graded by depth.

## Compiled core and same bits

Two kernels in `softcore/src/body2.rs`: `vol_grad` (the volume, its gradient at each skin vertex in
a fixed order, and the sum of `winv |grad|^2`) and `edge_pass` (one pass over the skin edges in
colour order). Every sum adds its terms one by one in index order (`np.cumsum` in the NumPy lines).
The rest of Body 2 is NumPy that both paths share.

- `tests/server/test_soft_core.py`: the two kernels on three states (rest, noisy, torn) give the
  bits of their NumPy lines natively, and the page's WebAssembly gives the bits of the native build.
- In Pyodide in real Chrome on this PC and in Chromium on the Mac: the room script (a slap, a wall
  hit at 9 m/s, a drop from 0.8 m, a 16 kg press, air 2.0, air 0.3, air 1, a throw) for 15 s, with
  the core and with the NumPy path: the same hash of all positions and speeds at each 2 s, Body 1
  and Body 2.

## Numbers

Volume of the tets over the rest volume (headless, preset 1):

| event | Body 1 | Body 2 |
|---|---|---|
| a drop from 1 m at 3 m/s, lowest | 0.50 | 0.93 |
| the same, 2 s later | 0.97 | 0.995 |
| a wall hit at 9 m/s, the impact frame | 0.28 | 0.32 |
| the wall hit, the next 8 frames | 0.77 to 1.30 (it wobbles) | 0.97 to 1.01 |
| air 1.8, after 3 s | - | 1.78 (20 % wider, 22 % deeper) |
| air 0.35, after 4 s | - | 0.35 (0.11 m high, from 0.40) |

Room tick on the page (Pyodide and the compiled core; 900 ticks of the room script):

| machine | Body 1 mean | Body 2 mean | Body 2 p95 | Body 2 max | Body 2 worst 1 s | real time |
|---|---|---|---|---|---|---|
| this PC, real Chrome, quiet (2 runs) | 3.42, 3.44 ms | 5.12, 5.07 ms | 7.3, 7.4 ms | 10, 11 ms | 7.15, 7.19 ms | 1.0 |
| Mac lab, Chromium (2 runs) | 1.97, 1.96 ms | 3.36, 3.37 ms | 4.6 ms | 7.0, 7.2 ms | 4.67, 4.68 ms | 1.0 |

The soft step costs 0.53 ms a substep with Body 1 and 0.88 ms with Body 2 on this PC. Without the
core (the NumPy fallback) Body 2 costs 16.1 ms (PC) and 12.6 ms (Mac): the fallback is at the edge
of real time.

## Pictures

Real GPU (RTX 4080 SUPER), the server paused and stepped, so both bodies get the same event at the
same tick: a 7 kg crate dropped on him, a 1.2 kg ball at 14 m/s into his side (the slap), a launch
at 9 m/s into the wall, and the air states. Under the press Body 2's belly swells and the limbs
spread out; at the wall Body 1's head becomes a flat plate and stays thin for several frames, Body
2's head stays round and he comes off the wall as a full body; the balloon and the pancake read at
a glance.

## The page's gates

`tests/e2e/perf_check.py` on this PC (RTX 4080 SUPER, 163.9 Hz screen, no game, GPU under 20 %),
with Body 2 on in the room: all gates pass. Cold first frame 4.80 s, warm 3.59 s, the Range opens
in 0.35 s. The room throw: 2.9 % of frames stall (the gate is 10 %), the longest frame 54.6 ms, one
frame over 33 ms, real time 1.0. Range launches at real time: stage 1 0.997, stage 5 KO 0.993,
viaduct 0.998, field 0.989.

After the merge of Boop acts (main b732eeb), one gate fails on and off: `range_open`, p95 frame
12.1 ms = 1.98 screen frames (the gate is 1.5). It fails on main too. Runs of the same check:

| build | runs | `range_open` fails | long frames (over 9.2 ms) |
|---|---|---|---|
| main b732eeb (no Body 2) | 3 | 1 | 13, 11, 22 |
| body-2 after the merge, Body 2 off on the page | 3 | 1 | 11, 11, 20 |
| body-2 after the merge, Body 2 on | 4 | 3 | 21, 21, 8, 20 |
| body-2 before the merge, Body 2 on | 1 | 0 | 14 |
| body-2b, Body 2 on, the warm reads its programs back | 3 | 0 | 15, 13, 9 |

The cause (measured with a Chrome trace of the Range's opening): the first use of 52 new GPU
programs after `compileAsync`. three.js reads each program's uniforms and attributes at its first
draw, and each read is a blocking call to the GPU process (644 `GetProgramiv` and 104
`GetShaderiv` in one frame of 77 ms at about 1.0 s). After that frame the GPU process's swap chain
waits 10 to 14 ms a frame: the row of 2-frame frames. The repair (`client/src/shader_warm.js`
`touchPrograms`): the Range's warm reads each new program back after its compile, with 1 ms a
frame at most, so that the first draw finds them read. A budget of 3 ms made new 2-frame frames
(3.5 ms of frame work + 3 ms > the 6.1 ms of a frame). The gate is the same. The runs of the last
row were on a quiet PC (CPU 24 to 30 % in two runs, 74 % at the start of the first; GPU under 15 %;
no game).

A failing run has a row of about nine 2-frame frames 1.1 s after the click. They are not script
time (the frame callbacks take 3 to 4 ms), and the server's Range opening costs the same with Body
2 on and off (headless: 23 ms for the command, the same ticks after it). The other gates pass in
every run.

## The suite with Body 2 on

The tests run with Body 1 (the default of `ToyBackend`), and they pass as before. To see what Body
2 changes, the whole server suite ran once more with Body 2 forced on. 6 of 424 tests failed:

| test | cause | now |
|---|---|---|
| 60 s of violent play: a vertex 117 mm through a wall | a bug: a nail moves its whole patch by the offset of its first vertex, and Body 2's skin pass moved that skin vertex | fixed: nailed skin has zero inverse mass in Body 2 (`nail_held`); Body 2 reads contacts after the nails |
| drag, nail and hang: 3 of 5 nails held | the same bug | fixed |
| Dough holds a dent (volume 0.80 to 0.95 at 3 s) | Body 2 kept Dough's volume (0.997) | fixed: Dough's breath fills only to its plastic memory (`plastic_volume`, `b2_dent`); Gummy and the rest keep their volume |
| the spikes hold Boop 0.5 to 1.0 s | not a bug: Body 2 comes off the floor on another path, rolls back into the board and is caught a second time | open (a test of Body 1's path) |
| a poke's change of shape grows 2.5 times from 0.5 to 10 m/s | Body 2: 26, 35, 47, 57 % (it grows at each step; Body 1: 22.5, 18.5, 35, 91 %). He keeps his volume, so the hardest poke changes his extents less | open (a feel question, not a bug) |
| the memory soak | fails on main too | not Body 2 |

## The wall push: braced against limp

The Range reads a hit as the impulse in 0.10 s over 1/30 s (`server/range_pieces.py`). That read
follows his momentum, not his stiffness: 5.76 kg x (18.8 m/s in + 3.8 m/s back) x 30 = 3,905 N, the
3,900 N of Brace. A pose changes the read only through his rebound. A full bounce against a full
splat gives at most 2 times.

The aim: braced (or inflated) against limp (or deflated), the same launch, 1.5 times the read. The
reason: the read cannot pass 2 times, and 1.5 times needs a rebound of half his speed against a
splat. A splat against a bounce is the part that a player sees.

Measured (the room, 12 m/s into the wall, the Range's read): Body 1 2,768 N; Body 2 2,732 N; air
0.4 2,903 N; air 1.6 2,665 N. A trial firmness (the skin and the breath up to 4 times stiffer, or 4
times softer) changed the read by less than 2 %, and it is not in the code. The clusters give the
bounce. Body 2's breath is a volume projection: it puts the squash into a bulge at the side (a
water balloon), and it does not push back off the wall. The next step is a compressible breath
behind a taut skin (a gas with a pressure law, and the wall's push on the held skin), so that a
tense or inflated Boop stores the squash and bounces, and a slack one splats. The same pressure
feeds the pop of Boop acts: the work of the squash on the breath goes into its store.

## Body 2 in the Range

The Range keeps Body 1 (a switch): its force windows and its crush limits are fitted to Body 1. A
measure with Body 2 let into the Range (`_b2_range`, off): in the acts' wall launch a leg pops at
the launch in 3 of 4 poses (Brace holds, 3,758 N). Body 2's soft skin moves the parts' crush that
the Range reads. The plan: re-fit the crush read and the force windows on the stage matrix with
Body 2, fuse Body 2's pass into one kernel, and run the skin and the breath at each fifth substep
in a launch (25 substeps a tick).

## Body 2 in the Range: the second milestone

Two faults of Body 2 showed in the Range. Both are repaired:

1. The skin and the breath gave back a fixed part of their error in each substep. The Range cuts a
   fast tick into more substeps (up to 8), so the skin was up to 64 times stiffer in time. At a
   launch the skin pulled the legs after the trunk, and the load of the legs grew after the push:
   2.3 times the leg limit at a sling pull of 0.87 with no gear (Body 1: 0.5). Now each compliance
   goes with (DT_NOM / dt)^2, as in XPBD (`server/body2.py` DT_NOM). The room has no split, so it
   keeps its numbers bit for bit.
2. The crush read took the pull of the clusters as equal on each vertex. Body 2 pulls the skin with
   0.42 of it (DEPTH_K). The strain energy now uses the pull of each vertex
   (`server/toy_backend.py`, `err2_strain`).

After the two repairs, that launch reads like Body 1: the legs at 0.57 of the limit (Body 1: 0.50),
and 4 to 6 substeps a tick (Body 1: 4 to 5).

The windows do not hold. With Body 2 in the Range, 28 Range tests fail in 8 files (the tests as
written): some launches hurt him more, and some wall hits hurt him less. The cause: Body 2 is
another body at a launch and at a wall, and its load against Body 1's changes from one launch to
the next. 72 launches (2 materials, both launchers, 3 angles, 3 pulls), the top crush of Body 2 over
Body 1, the mean and the spread (one standard deviation, as a factor):

| part | Body 2 / Body 1 | spread |
|---|---|---|
| head | 1.15 | x1.24 |
| torso | 0.92 | x1.08 |
| pelvis | 0.92 | x1.36 |
| arms | 1.58 to 1.83 | x1.34 to x1.38 |
| legs | 1.10 to 1.15 | x1.16 to x1.18 |

One factor for each part cannot re-fit the read: a zone's edge needs the load to a few percent. The
launch table measured with Body 2 (the grid of `tests/server/measure_launch_load.py`, written to a
scratch file) moves the hurt zone of 12 of the 16 test kits by more than the tests' step of 0.04:

| kit (preset 1) | hurt pull, Body 1 | Body 2 |
|---|---|---|
| sling, no gear, 20 deg | 0.914 | 1.000 (no zone) |
| sling 1, helmet, 65 deg | 0.789 | 0.879 |
| cannon 2, 20 deg | 0.777 | 0.842 |
| cannon 2, helmet, chestpad, -6 deg | 0.899 | 0.790 |
| cannon 3, play-through gear, -6 deg | 0.840 | 0.701 |
| cannon 4, gear, 5 deg | 0.779 | 0.681 |
| stage 5's kit, -6 deg | none | 0.919 |
| stage 6's kit, 5 deg | none | 0.874 |

The sling's zones go up: the soft trunk takes the pouch's push. The cannon's zones go down: the
plate pushes the trunk and the pelvis, and the skin pulls the legs after them. Thus no window was
moved. The Range keeps Body 1 (`_b2_range` off). To put Body 2 in the Range, measure the launch
table again with Body 2 and fit the stage windows again. That moves the windows above: the
orchestrator decides. The fused kernel and the launch cadence are not done: they make the Range
faster, and Body 2 is not in the Range.

## The gas spring: a bounce against a splat

`server/body2_air.py`. The firmness of his body is air^2 times the tension of his muscles (the
stiffness of the act that he holds: 1.8 braced, 0.7 curled, 1 with no act). A taut skin over
squeezed gas gives a hit back. A slack skin lets the gas move away from the hit, and the hit stops
in him. Firmness 1 keeps the material's own restitution (the numbers of before, bit for bit). Above
1 the bounce rises to 1.0 at the full puff (firmness 3.24). Below 1 it falls to no bounce at the
full pancake (firmness 0.20). The rule works on each contact: the room's planes, the pieces of the
room builder (a piece's own bounce too) and the props.

The same throw at 12 m/s into the room's wall, the Range's read (`tests/server/test_body2_air.py`):

| state | read | rebound |
|---|---|---|
| Body 1 | 2,768 N | 4.26 m/s |
| Body 2, air 1 | 2,732 N | 4.03 m/s |
| full puff, held from the throw | 3,064 N | 6.31 m/s |
| full puff, the same speed at the wall | 3,298 N | 7.33 m/s |
| full pancake | 2,226 N | 1.25 m/s |
| brace (act), air 1 | 2,765 N | 4.22 m/s |
| brace on a full puff | 2,638 N | 3.84 m/s |

Puffed against flat: 1.48 times at the same speed at the wall (the aim: 1.5), and 1.38 times when
the puff is held from the throw (the air holds a balloon back: a puff just before the hit gives the
full bounce). A brace gives no bounce with Body 2: its damping (`server/range_acts.py` DAMP 3.0)
takes the rebound. That number is the acts session's.

The pop: the energy of the squeezed gas (`Body2State.gas_j`, C^2 / 2 alpha of the breath's
compliance) goes into the pop's charge (`server/range_world.py`, one term in the line of
`acts.charge`). With Body 1 the term is 0.

## The air key: the meaning of each air state

For the stages (the acts session can build on these). The key is D: hold it to puff up, release it
to blow the air out (`server/body2_air.py`, command `air_puff`, docs/PROTOCOL.md 7.3). The room has
it now. The Range has it when Body 2 is in the Range.

| state | air | what he does | what a stage can ask of it |
|---|---|---|---|
| balloon | 1 to 1.8 | light (lift 0.7 g at the full puff), slow in the air (drag 0.9 /s), a taut skin bounces | float over a gap, a slow fall, a bounce off a wall or the floor |
| own size | 1 | the body of before | |
| pancake | 0.45 to 1 | flat, low and limp; he slides (grip 0.1 of the material's) and a hit stops in him | slide under a low gap, a skim, a soft landing |

The cost and the limits. The lung holds a full puff for 2.5 s, then he blows out by himself. A
new puff needs a new press. The lung fills again in 3 s, not while he puffs or lies flat. A puff
takes about 0.5 s, a blow-out about 0.1 s. A pancake comes only from a blow-out and lasts 0.7 s: a
short puff gives a shallow pancake (0.35 of the full depth), a full puff gives the full one.

A blow-out flattens him onto the floor with his own shape: his centre drops at about 1.7 m/s, and
the floor took it as a slam (3.4 N s; the page's slam is 2 N s: stars and a dizzy face). That is no
hit. From a blow-out until he is back to his own size, while his centre moves slower than 2.5 m/s,
the floor reports 0.4 of that impulse to the page: a soft flop (1.4 N s at most). The physics is
the same, and a prop's hit on him reports in full.

## Two open tests: what the new body does

Body 2 is not the default of the tests. These two tests fail only with Body 2 forced on:

- The spikes. Body 2 is caught for 0.75 s, as Body 1. Then he rolls back into the board and is
  caught again for 0.12 s, 2.4 s later. The test measures from the first catch to the last (2.37 s).
  A true behaviour: a round body that keeps its volume rolls. The line that follows: the first
  catch holds 0.5 to 1.0 s (`test_spikes_catch_hold_and_release_boop`).
- The poke. Body 2's change of shape grows at each speed (26, 35, 47, 57 %); Body 1's does not
  (22.5, 18.5, 35, 91 %). Body 2 keeps his volume, so the hardest poke changes his extents less. A
  true behaviour. The line that follows: the change of shape grows at each speed and the top is 2
  times the first (`test_goal3_hand_power_scales_monotonically_with_cursor_speed`, now 2.5 times).

## Open

- Tearing: the Range tears, the room does not. On a torn skin, Body 2 keeps the skin edges of the
  live triangles and drops the breath (an open skin has no volume): a torn Boop goes limp.
- Self-contact (an arm into the belly) is not in this milestone.
- The fallback with no core is slow for Body 2 (16 ms a tick on this PC).
- The air key in the Range: wait for Body 2 in the Range.
