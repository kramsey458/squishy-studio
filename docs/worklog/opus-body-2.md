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

## What broke, and what is open

See the report of the milestone for the test counts. Open items:

- The Range keeps Body 1 (a switch): its force windows are fitted to Body 1.
- Tearing: the Range tears, the room does not. On a torn skin, Body 2 keeps the skin edges of the
  live triangles and drops the breath (an open skin has no volume): a torn Boop goes limp.
- Self-contact (an arm into the belly) is not in this milestone.
- The fallback with no core is slow for Body 2 (16 ms a tick on this PC).
