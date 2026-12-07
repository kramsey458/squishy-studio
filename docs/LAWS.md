# The law kit (`laws/`)

For the physics engineer. This kit holds new physical laws for Boop as reference code with CPU
tests. Each law here comes from a CPU prototype of paper lab B. Each law is a switch, and every
switch is off by default. This document tells you, for each law, where it goes in the solver,
the tensor shapes, what to port to Warp, the GPU experiment that judges it, and what is not proven.

**Nothing is adopted on a CPU number.** Every number in this document comes from the CPU, on one
thread, mostly in float64, with no learned optimizer and no GPU. A law enters the game only after
its GPU experiment in board issue 10 (items G8 to G11, and the muscle gate of `docs/STATE.md`
decision 2) passes the gate tools.

## 1. The kit

| Module | Law or helper | Runs on |
|---|---|---|
| `laws/time_stepping.py` | BDF2, the two-step blend, SDIRK2, the event rule, as targets of one backward-Euler-type solve | NumPy or PyTorch (only `+ - * /`) |
| `laws/ring_time.py` | ring time as a material constant: a modal velocity filter | offline NumPy/SciPy, online PyTorch |
| `laws/coarse_affine.py` | seven body parts as seven affine bodies: a coarse space of 84 unknowns | NumPy or PyTorch |
| `laws/part_volume.py` | seven part-volume energy terms, gradient, Hessian models, the coupling remedies | PyTorch |
| `laws/rest_shape.py` | one rest-shape buffer and its one writer: plastic flow (dents), healing, growth, and the muscle part from plan B's motor | PyTorch |
| `laws/registry.py` | one record per law: player-facing title and hint, switch, OFF value, stage, reads, writes, cost, test, GPU item | plain Python |
| `laws/fem.py`, `laws/mat3.py`, `laws/neo_hookean.py` | helpers: linear FEM and modes (SciPy), batched 3 x 3 algebra in plain tensor operations, the vendored energy written from its equation | |

Run the tests (WSL, from the repository root, CPU only):

```bash
source scripts/env.sh >/dev/null 2>&1
export CUDA_VISIBLE_DEVICES='' OMP_NUM_THREADS=1
python -m pytest tests/laws -q
```

Add `-s` to see the measured numbers. The NumPy and SciPy tests also run in the Windows `.venv`.
The PyTorch tests skip there.

### Rules that hold for every law

- **Vertex and tet order.** The solver runs in Morton order (`physics/sim.py`, `Sim.__init__`:
  `perm`, `inv_perm`, `tet_order`). Solver vertex `i` is original vertex `perm[i]`. Solver tet `j`
  is original tet `tet_order[j]`, and the vertex order inside each tet does not change. The kit
  uses the original order of `assets/boop/boop.npz`. Before use on the GPU:
  - per-vertex arrays (n, ...): `a[perm]`;
  - per-tet arrays (T, ...): `b[tet_order]`;
  - mode matrices (3n, k): `modes.reshape(n, 3, k)[perm].reshape(3 * n, k)`.
- **Captured graphs hold addresses.** Never replace a tensor that a captured graph reads. Write
  new values with `copy_`. This applies to the filter gains, the coarse inverse and the rest-shape
  buffers.
- **Mass.** The kit's lumped mass is density times tet volume over 4 at each corner
  (`laws/fem.py`, `assemble`). At start-up, check it against `sim.vertex_mass` (original order)
  to float32 round-off. If they differ, build the modal basis and the coarse space with the
  solver's mass.
- **Caches.** The modal basis is computed at start-up and cached under `.local/cache/laws/`
  (git ignores it). Generated data is never tracked.
- **Settings.** `SimSettings` is frozen when the graph is captured. Each switch below becomes a
  `SimSettings` field with the OFF value as its default.

| Law | Player sees | Switch | OFF value | ON values | Stage | GPU item |
|---|---|---|---|---|---|---|
| second-order time stepping | True bounce | `integrator` | `"be"` | `"bdf2"`, `"sdirk2"`, `"bdf2+sdirk2"` | before and after the solve | G8 |
| ring time | Wobble time | `ring_time` | `None` | a preset name or seconds | after the solve | G8 |
| affine coarse space | Whole-body settle | `coarse` | `"none"` | `"affine7"` | before the solve, in the solve | G9 |
| part volume | Firm flesh | `part_volume_kappa` | `0.0` | Pa (`kappa_for(E)`) | in the energy, in the solve | G10 |
| plastic flow | Dents | `plastic` | `None` | `PlasticParams(yield, rate)` | after the solve | G11 |
| healing | Healing | `heal_tau` | `None` | seconds | after the solve | G11 |
| muscles with a governor | Muscles | `muscles` | `"off"` | `"on"` | before the solve | muscle gate |

The player-facing title and the one-line hint of each law are in `laws/registry.py` (the game
can sell a law, docs/ROADMAP.md "The game: force pays").

## 2. Second-order time stepping (G8)

**The law.** The solver minimises one problem per substep:
`x = argmin |x - target|^2_M / (2 h^2) + U(x)`. Today `target = x_n + dt v_n` and `h = dt`
(backward Euler). Each scheme of the kit is one or more solves of the same problem. Each solve has
a reference `r`, a velocity `w` and a step `h`:

```
target = r + h w,      after the solve:  v = (x - r) / h
```

- BE: `r = x_n`, `w = v_n`, `h = dt`.
- BDF2: `r = (4 x_n - x_{n-1}) / 3`, `w = (4 v_n - v_{n-1}) / 3`, `h = 2 dt / 3`. So
  `target = (4 x_n - x_{n-1}) / 3 + (2 dt / 9)(4 v_n - v_{n-1})` and
  `v_{n+1} = (3 x_{n+1} - 4 x_n + x_{n-1}) / (2 dt)`.
- Blend `theta` in [0, 1]: `a0 = -(1 - theta) / 3`, `a1 = 1 - a0`, `h = (2 + theta) dt / 3`.
  `theta = 0` is BDF2, `theta = 1` is BE. The damping rises with theta.
- SDIRK2: two solves with `h = gamma dt`, `gamma = 1 - 1/sqrt(2)`. The kit gives both targets
  (`sdirk2_stage1`, `sdirk2_stage2`). It needs no history.
- Event rule: a substep with new contact, the first substep after a reset, and a substep with no
  history use BE (or SDIRK2 in `"bdf2+sdirk2"`). `step()` and `choose_theta()` apply it.

Gravity is a linear potential in the vendored energy, so no target holds a gravity term. The
vendored `damping_rate` must be 0 with these schemes. Damping comes from the ring-time filter.

**Hooks.**

| Where | Today | Change |
|---|---|---|
| `nedo/solver/graph.py` `IterationGraph.prepare`, and `nedo/solver/solver.py` `Solver.prepare` | `inertial = constrain(positions + dt * damping * velocity)` | `inertial = constrain(target)` from the kit. Write `r` into a new reference buffer. |
| same functions, predictor gravity | `candidate[:, 1] -= gravity * dt * dt` | use `h * h` |
| `nedo/energy/physical.py` `PhysicalEnergy.gradient` and `build_trajectory` | `config.dt` goes to `vertex_gradient` (inertia weight and friction), `traj.dt`, and `epsilon = friction_eps * dt` | use `h` in all three |
| `nedo/solver/graph.py` `IterationGraph.iteration` (and the `evaluate` calls in `Solver._finalize_resident`, `Solver.network_inputs`, `Solver.evaluate_update`) | passes `state.positions` as `current` (the friction reference) | pass the reference buffer `r`. For BE, `r = x_n`, so nothing changes. |
| DAT projection in `prepare` and `iteration` | starts from `state.positions` | **keep `x_n` as the start.** Never start from `r`: `r` can lie inside a collider. |
| `nedo/solver/graph.py` `_maybe_finish` (kernel) and `IterationGraph._launch_finish`; `Solver.finish`; `Solver._finalize_resident` | `velocity = (candidate - positions) / dt`, then `positions = candidate` | first `x_prev = positions`, `v_prev = velocity`; then `velocity = (candidate - r) / h`; then `positions = candidate` |
| `physics/sim.py` `Sim._advance` | `Control(body at t_n, body at t_n + dt)` | each solve gets the colliders of its window: `Solve.window` gives (begin, end) as fractions of the substep. BDF2: (1/3, 1). SDIRK2: (0, gamma) and (1 - gamma, 1). Interpolate the frame shift linearly inside the substep. |
| `physics/sim.py` `Sim._set_frame_velocity` | `state.velocity -= delta` on both copies | also `x_prev, v_prev = shift_history(x_prev, v_prev, change, dt)` on both copies |
| `physics/sim.py` `Sim.set_state` | resets the optimizer history | also drop the integrator history (the next substep has no history, so it uses BE or SDIRK2) |

`h` is a Python float that the captured graph holds (`config.dt` in the energy and in
`_launch_finish`). There are two ways:

1. One captured graph for each `h`: BE `dt`, BDF2 `2 dt / 3`, SDIRK2 `gamma dt` (two stages,
   two replays). No kernel changes. The host picks the graph, so the event rule acts on what the
   host knows: a reset, a teleport, and the contact count of the last batch. Start here.
2. `h`, `a0` and `a1` as device scalars that the kernels read. Then the event rule can act inside
   the graph. This changes vendored kernels: record each change in `third_party/nedo/PATCHES.md`.

**Shapes.** `x_n`, `v_n`, `x_prev`, `v_prev`, `r`: (n, 3) float32, solver order. Keep `x_prev`,
`v_prev` and `r` in `graph.state` (the copy the captured graph steps) and in the host `State`, like
`positions` and `velocity`.

**Warp or PyTorch.** The target is elementwise PyTorch inside `prepare` (capturable). The finish
is a change to the Warp kernel `_maybe_finish`: three more inputs (`r`, `x_prev`, `v_prev`) and `h`.

**GPU experiment (G8).** `integrator` in be, bdf2, sdirk2, with `ring_time` off and on, for each
preset. Judge each against its own time-converged reference. Measure: the ring time of mode 1
after a strike, the energy drift with `ring_time` off, the iterations to the gate residual, the
bounce and friction in contact, and the frame time.

**Measured on the CPU** (`tests/laws/test_time_stepping.py`, a linear spring model with the exact
modal solution):

- Order of convergence: BE 1.00; BDF2, SDIRK2 and `bdf2+sdirk2` 2; blend at theta 0.5 1.00.
- The BDF2 mapping equals a direct BDF2 solve to 3.1e-12. Two SDIRK2 solves equal the Butcher
  form to 5.3e-12. The frame shift of the history is exact to 4.9e-12.
- The blend's spectral radius rises monotonically with theta and stays at or below 1. Every scheme
  is stable for `h omega` from 1e-3 to 1e4.

**Not proven.**

- Nothing with the network. The network was trained with BE at `h = dt`. BDF2 makes the mass term
  2.25 times stiffer (`h = 2 dt / 3`). The network sees only the gradient, so its inputs do not
  change, but this case was not in its training data.
- The event rule in a scene with much contact. The fallback for one batch after new contact (way 1)
  was not tested.
- Friction with `current = r` and `epsilon = friction_eps * h`: derived, not run.
- Float32 history. The co-moving frame keeps coordinates small, which helps.

## 3. Ring time (G8)

**The law.** After a step, scale the velocity of each of the lowest elastic modes by a gain `c_i`:

```
v <- v - Phi diag(1 - c) Phi^T M v
```

`Phi` (3n, k) holds the M-orthonormal elastic modes. The gains come from the exact step map of
the integrator (`design_gains`), so that integrator plus filter decays at `zeta omega_i`, with
`zeta = ln(10) / (T omega_1)` and `T` the ring time of mode 1 (to 10% amplitude). Targets
(`PRESET_RING_TIME`): Jelly 2.0 s, Gummy 1.0 s, Rubber 0.6 s, Dough 0.2 s.

The online filter `filter_velocity` turns the modes with the best-fit rotation of the body
(the polar factor of `sum m (x - c)(X - c0)^T`). Then it removes the rigid part of the change about
the current positions. Linear and angular momentum stay the same to round-off. The filter is the
same in the co-moving frame: it changes no uniform velocity.

**Hook.** After every velocity write of a substep:

- `nedo/solver/graph.py` `IterationGraph.run_resident_batch`: after each `self.graph.replay()`
  that finished its substep (`do_finish` = 1), filter `graph.state.velocity` in place:
  `graph.state.velocity.copy_(filter_velocity(filt, graph.state.positions, graph.state.velocity))`.
- `Solver._finalize_resident` (the last substep when it finishes there) and `Solver.finish`
  (the path without a graph): the same, after the velocity is set.

The filter uses tensor operations only (no host sync, no solver library). It can run between
replays, or it can be captured in its own small CUDA graph.

**Run it after each step, not once a frame.** Measured with 24 modes at 1/300 s: once a frame
(5 steps) leaves 8 Dough modes unreachable (BDF2 and SDIRK2) and 2 Rubber modes (SDIRK2). After
each step, every mode of every preset reaches its target with BDF2 and SDIRK2. With BE the filter
can only add damping: BE alone already damps modes 18 to 24 of Gummy faster than the design
(`limited`).

**Shapes.** `ModalFilter`: `rest_offset` (n, 3), `mass` (n,), `modes` (3n, k), `gains` (k,),
float32, solver order (permute as in section 1). k = 24. Gains are designed offline for each
(scheme, preset, dt, theta) with `design_gains(scheme, basis.omega_of(preset), dt, T)`. The basis
is computed once at a reference Young's modulus. `omega` scales with the square root of E, and a
change of the Poisson ratio needs a new basis. To change the preset, write the new gains with
`filt.gains.copy_(...)`: `with_gains` makes a new tensor, which a captured graph does not see.

**Warp or PyTorch.** PyTorch: two products with the (3n, k) mode matrix, one 3 x 3 polar factor
(10 Newton iterations in plain operations), one rigid fit. No Warp kernel is needed.

**Cost.** 6 n k multiply-adds for the modes, about 70 n more: 0.64 million for k = 24. PyTorch's
FlopCounter counts 1,081,440 matmul flops (k = 24) and 1,946,592 (k = 48), equal to
`operation_count`. It reads the mode matrix twice: 1.7 MB in float32. Not measured on the GPU.

**GPU experiment (G8),** together with the integrator. Ring times on the GPU against 2.0, 1.0,
0.6, 0.2 s; momentum before and after the filter; the frame time.

**Measured on the CPU** (`tests/laws/test_ring_time.py`):

- BDF2 at 1/300 s: Jelly 2.040 s, Gummy 1.000 s, Rubber 0.617 s, Dough 0.213 s (the prototype:
  2.04, 1.00, 0.62, 0.21 s). Dough at 1/180 s: 0.217 s. SDIRK2: 2.04, 1.00, 0.617, 0.217 s.
- Mode 1 of Gummy: 3.03 Hz.
- Momentum change: float64 |dP| 9.9e-16, |dL| 1.5e-16; float32 1.6e-9 and 1.9e-9 (with 42% of the
  velocity removed). A rigid motion passes through unchanged.
- Full-space BDF2 (9,012 unknowns, exact linear solve) with the PyTorch filter: equal to the
  scalar design to 5.5e-7; mode 1 rings 1.000 s.

**Not proven.**

- Large deformation. The modes are those of the rest shape, turned by one rotation for the whole
  body. A limb that swings far from the torso is not turned on its own.
- Contact. In contact, friction adds damping on top of the filter.
- The network. A solve that stops before convergence adds or removes energy of its own.
- The cost on the GPU.

## 4. Affine coarse space (G9)

**The law.** Each vertex belongs to one of the seven parts (`tet_part` in the asset, by majority
vote for the vertices). The coarse space holds the fields that move each part by an affine map:
`u_v = t_p + A_p (X_v - c_p)`. That is 12 unknowns per part, 84 in all (column `12 p + 4 k + j`).
The Galerkin step for a gradient `g` is

```
delta = -A_c^-1 P^T g,      x <- x + P delta,      A_c = P^T H P
```

`A_c,rest = P^T (M / h^2 + K) P` is computed once for each preset and each `h`
(`rest_coarse_matrix`). For a body that turns, `A_c(R) = T^T A_c,rest T` with
`T = blockdiag(R_p^T (x) I_4)`. T is orthogonal, so `A_c(R)^-1 = T^T A_c,rest^-1 T`: invert once
on the host, and on the GPU one step is one einsum (`corotate`) and products
(`coarse_step(..., inverse=True)`). No factorization, no host sync.

**Hook.** `nedo/solver/graph.py` `IterationGraph.iteration`. The prototype applies the step at
the start of the solve and then every 5 iterations (iterations 1, 6, 11):

1. gradient `g` at the candidate (the iteration already computes it);
2. rotations `R = part_rotations(space, candidate, mass)` (polar factors, plain operations);
3. `d = coarse_step(space, g, corotate(Ainv_rest, R), buffers, inverse=True)`;
4. proposal `constrain(candidate + d)`, then the DAT projection from the candidate, like a
   network proposal;
5. keep it only if the energy falls (`energy.evaluate`, a device-side `torch.where`), then
   compute a new gradient for the network.

The first version can use only the start (after the predictor in `prepare`). Then the coarse step
does not move the candidate between network updates.

**Shapes.** `part` (n,) long and `functions` (n, 4) from `space.to_torch()`, permuted to solver
order; `Ainv_rest` (84, 84) for each preset and `h`; rotations (7, 3, 3); gradient (n, 3). If the
part-volume law is also on, add `PartVolume.coarse_term(space, rest)` to `A_c,rest` before the
inversion (section 5).

**Warp or PyTorch.** PyTorch: `index_add_` for the restriction, a gather for the prolongation, an
84 x 84 product, and the polar factors. All capturable. At n = 3,004 no Warp kernel is needed.

**GPU experiment (G9).** `coarse` in none, start, every 5. Iterations to the gate residual for
Rubber and Dough. Compare with the 24-mode start of P5.

**Measured on the CPU** (`tests/laws/test_coarse_affine.py`):

- Partition of unity exact. A finite rotation, a small rotation and an affine map are inside the
  space to round-off.
- One Galerkin step removes the coarse residual: 6.58e1 to 4.09e-13.
- Co-rotation exact for a global rotation to 4.2e-16. The co-rotated inverse equals the inverse
  of the co-rotated matrix to 8.9e-16.
- Iterations to 0.3 mm with a **damped-Jacobi stand-in, not NeDO** (none, start, every 5): Gummy
  28, 17, 16; Rubber 82, 41, 34; Dough 141, 84, 51. These equal the prototype. A cheap diagonal
  coarse model with an exact step length (one Hessian-vector product) gives 16, 33, 50 for every 5.

**Not proven.**

- Anything with the network. The stand-in is a local smoother. The network may already move the
  parts as wholes better than Jacobi does.
- The network's history (last update, step scale) does not see a coarse step between its updates.
- Contact. The contact stiffness is not in `A_c`. The DAT projection and the energy check guard
  the step, but this was not run.
- Large deformation. One rotation per part; the stretch of a part is not in `A_c,rest`.

## 5. Part volume (G10)

**The law.** Seven energy terms, one for each part:

```
E = sum_p  kappa / 2 * (V_p - V_p0)^2 / V_p0
```

`V_p` is the sum of the signed tet volumes of part p. `kappa = kappa_for(E)` is the bulk modulus
at Poisson 0.48 minus the bulk modulus at 0.40, at the same shear modulus: 571 kPa for Gummy.
The tets keep Poisson 0.40 (a soft top frequency), and the part terms keep the volume of 0.48.
Net force and net torque are zero, because a volume does not change under a rigid motion.

**Hook.** An energy term. Wrap the energy like `TetEnergy` does (`nedo/energy/tet.py`):
`evaluate` adds `PartVolume.energy`, `gradient` adds `PartVolume.gradient`. In M1 this is one law
of the GameEnergy registry. The network sees only the summed gradient, so it needs no change.

**The coupling.** The term couples all vertices of a part (rank 7). A local optimizer sees it
slowly. Two remedies, measured (a 3% squash, Gummy, 1/300 s; energy before the step 5.2546 J):

1. With G9 on: add `coarse_term(space, rest)` to `A_c,rest` before the inversion. One affine step
   gives 4.7935 J, and the largest part-volume error falls from 1.82% to 0.26%. The term at the
   current shape gives 4.7928 J, so the constant term at rest is enough. Without the term, the
   affine step **raises** the energy to 8.4740 J. **Never turn on G9 and G10 without the term.**
2. Without G9: `subspace_newton_step` after the network update, a Newton step in the 7 part
   directions. Exact (7 Hessian-vector products): 5.0428 J. One product (`exact=False`): 5.0467 J.
   The model step alone overshoots 2.33 times and raises the energy to 5.4207 J. Do not use it
   without the exact step length.

**Shapes.** `tets` (T, 4) solver order, `tet_part` (T,) `[tet_order]`, `V_p0` (7,), `kappa` a
scalar. Each evaluation: tet volumes (T,), 7 sums, weights (7,), gradient (n, 3).

**Warp or PyTorch.** Start with the PyTorch class (`index_add_`). For speed, two Warp passes: one
for the tet volumes with a reduction into 7 sums (accumulate in float64: `V_p - V_p0` is a small
difference of large sums), one for the gradient (volume gradient times `w[part[t]]`, atomic adds
per vertex). The second pass can join the existing `_tet_gradient` kernel as one more input.

**GPU experiment (G10),** on top of G9. Volume loss and top frequency with Poisson 0.40 plus the
part terms, against Poisson 0.48 alone. Iterations to the gate residual.

**Measured on the CPU** (`tests/laws/test_part_volume.py`):

- Gradient against finite differences 2.1e-8. Hessian-vector product 8.5e-9. Net force 3.2e-18,
  net torque 1.3e-17.
- The p04b squash: Poisson 0.40 alone -0.441% volume, 1.195 mm; Poisson 0.48 alone -0.070%,
  1.380 mm; one global term -0.031%, 1.334 mm; seven part terms -0.032%, 1.385 mm. Top frequency
  974 Hz without, 975 Hz with the part terms.
- Part volumes (L): 2.19, 1.431, 0.597, 0.381, 0.381, 0.391, 0.391.

**Not proven.** Anything with the network or contact. The top frequency comes from a linear
eigen-analysis, not from iteration counts. `kappa` was checked only for Gummy.

## 6. Rest shape: plastic flow and healing (G11)

**The law.** One rest shape for each tet, composed from parts:

```
Dm = g^(1/3) S F_a Dm0
```

`Dm0` is the original shape, `F_a` the muscle stretch (det 1, from plan B's motor, section 7),
`S` the plastic stretch (symmetric, det 1), `g` a volume ratio (1 unless a law sets it).
`RestShape.write()` writes `Dm^-1` and the rest volume into the solver's own buffers in place.
It is the only writer of those buffers.

- Plastic flow (Bargteil 2007): after a step, for each tet, `F = U diag(f) V^T`,
  `|s| = mu |dev(F F^T)|`, `gamma = clamp(rate dt (|s| - yield) / |s|, 0, 1)`,
  `P = V diag(exp(gamma log f*)) V^T`, `S <- sqrt(S P^2 S)`. No flow in inverted tets. A cap keeps
  the eigenvalues of S in [0.5, 2] (an exact bound).
- Healing: `S <- S^exp(-dt / tau)`. As time grows, S goes to I.

**Hook.** The buffers are those of the tet energy: `Solver.__init__` (`nedo/solver/solver.py`)
makes `self.energy = TetEnergy(base)`. `TetEnergy.__init__` (`nedo/energy/tet.py`) keeps
`_dm_inv` (T, 3, 3) and `_volume` (T,), and its Warp arrays alias them (`from_torch`). The captured
graph holds those addresses. So:

```python
rest = RestShape(sim.solver.energy._dm_inv, sim.solver.energy._volume, state_dtype=torch.float64)
```

- Check `_dm_inv.data_ptr()` once. `.contiguous()` returns the model's own tensor when it is
  already contiguous. Write the energy's tensor in either case.
- With a stiffness scale, `_volume` is volume times scale. Then `volume0` holds the scale, and
  the growth factor multiplies it. That is correct.
- When: plastic flow after each finished step (`dt` = the substep), or once a frame in
  `physics/sim.py` `Sim._advance` after `solver.step_many` (`dt` = the frame time). Healing once a
  frame.
- Keep the state in float64 (`state_dtype`). Measured over 60 plastic writes into a float32 buffer:
  float32 state gives rest-volume drift 2.5e-6 and |det S - 1| 1.7e-5; float64 state gives
  8.3e-10 and 6.2e-14.
- The converged reference of the gate tools must replay the same writes at the same times, or it
  compares two different materials.
- The contact filters use the original rest positions. A rest-shape write does not change them.

**Warp or PyTorch.** Port `plastic_flow` and `heal` to Warp kernels (one thread per tet:
`wp.svd3`, `wp.eig3`, the 3 x 3 inverse, the cap, the write). The PyTorch code of the kit runs on
CUDA too, but `torch.linalg.svd` and `eigh` on (T, 3, 3) sync with the host and cannot be
captured. Use it only for a first check.

**GPU experiment (G11).** Dent, hold and release; healing back to the start shape; rest-volume
drift over a long session; the frame time.

**Measured on the CPU** (`tests/laws/test_rest_shape.py`):

- 60 writes and all muscles at 0.3: volume drift 5.1e-15, |det S - 1| 2.8e-14; all 12,660 tets
  flowing.
- Energy at fixed positions falls at each write: Boop held at 70% height, 142.888 J to 0.310 J in
  30 writes.
- The p13 block (96 tets): held energy 2.2282 J to 0.1013 J, height after release 74.6%, volume
  drift 1.1e-15.
- Healing: dent energy 164.4 J to 5.3e-14 J; |log S| 8.9e-13.
- The writes are in place: the buffer addresses do not change.

**Not proven.** A dent from a real impact with the network (the CPU used quasi-static solves).
The network's history across a change of the energy. Yield and flow values for the presets (not
chosen). Extreme dents at the cap.

## 7. Muscles with a passivity governor (muscle gate)

**Where each part lives (one fact, one home).**

| Part | Home |
|---|---|
| The muscle map: 14 groups, fibres from the body plan | `training/plan_b/muscle_map.py` and `boop_muscles.npz` |
| The active-strain law: `lambda = 1 - 0.30 a`, `F_a^-1`, the muscle part `Dm0^-1 F_a^-1` | `training/plan_b/motor.py`, `BoopMotor.compute_dm_inv` |
| The passivity governor: bisection on the step so that the work is at most `P_max` times the time | `training/plan_b/motor.py`, `BoopMotor.step_governed` |
| The one writer of the rest-shape buffer: muscle part, then plastic and growth parts | `laws/rest_shape.py`, `RestShape` |

The kit keeps no second map and no second governor. Plan B's `README.md` explains the map and
the motor.

**The law** (plan B): `F_a^-1 = I + (1/lambda - 1) d d^T + (sqrt(lambda) - 1)(I - d d^T)` with
the fibre `d` in the rest frame. An internal rest-shape change gives forces with zero sum and
zero torque. The governor measures the work of an activation change at the frozen positions,
`W(new) - W(old)`, and scales the change by the largest `s` in [0, 1] it finds that keeps the
work at or below the budget. A muscle that lets go is never limited.

**One buffer, one writer.** `BoopMotor` can write the buffer itself
(`write_dm_inv_inplace`, or `step_governed` with `target_dm_inv`). That write is
`Dm0^-1 F_a^-1` alone. With dents in the buffer, two things go wrong (measured,
`test_the_motor_alone_erases_dents_and_misses_their_work`; Boop held at 75% height after 30 plastic
writes, back trunk groups to full, budget 1 W for one frame of 1/60 s = 0.0167 J):

| | step | work the governor certifies | true change of the solver's energy | dent energy at the start shape after the muscles relax |
|---|---|---|---|---|
| motor alone | 1.000 | -0.0365 J | +18.7694 J | 5.1e-15 J (the dents are gone) |
| through `RestShape.drive` | 0.102 | +0.0167 J | +0.0167 J | 20.315 J (kept) |

So: never give the motor the solver's buffer. Build it on `rest.dm_inv0` and call
`rest.drive(motor, target, positions, tets, mu, lam, frame_time)`. `drive` runs
`BoopMotor.step_governed` with the energy of the whole rest shape (`RestShape.energy_fn`), then
writes once. It refuses a `target_dm_inv`.

**Hook.** Before the solve of a frame: the policy or reflex gives activations, and `rest.drive`
limits and writes them. `docs/STATE.md` decision 2: the stand springs come first; muscles get a
muscle gate.

**Shapes.** `MuscleMap.tet_group` (T,) and `tet_fibre` (T, 3) are in the asset's tet order. Make a
copy in solver order with `dataclasses.replace(map, tet_group=map.tet_group[tet_order],
tet_fibre=map.tet_fibre[tet_order], ...)` before you build the motor on `rest.dm_inv0`.
Activations (14,).

**Warp or PyTorch.** The write is cheap: one pass per tet. The governor evaluates the tet energy
at the frozen positions for each trial (up to 18 evaluations when it binds; 16 bisection steps).
On the GPU, give `drive` an energy that uses the Warp kernel (`TetEnergy.evaluate`) on scratch
buffers, never the live buffer during the search.

**GPU experiment (the muscle gate).** Hold full activation for 3 s with the one-frame error in its
limit, no growth of kinetic energy, `I_self` = 0, and the frame time in its limit.

**Measured on the CPU** (`tests/laws/test_rest_shape.py`, plan B's map and motor through
`RestShape`):

- Net force and net torque of the muscle and dent load: at most 1.6e-17 of the summed force.
- Contraction 1e-4 against the linear active-strain load of the same fibres: relative
  difference 1.0e-4. This is an independent check of plan B's matrix.
- Plan B's two back trunk groups at `lambda = 0.7`, linear model, free body: head against feet
  bend 45.97 degrees about -x. Plan B reports 44.6 degrees with its nonlinear model. The lab's
  earlier back muscle (the torso behind its centre, fibres on the spine) gave 41.85 degrees.
- The governor on a driven block (bang-bang, 30 frames, budget 1 W): the largest work of a write
  is 0.0167 J, equal to the budget; the energy stays at least 0.0073 J below the budget line.
  Without the governor: 0.9728 J per write and 0.4008 J above the line.

**Not proven.** A policy or a reflex with the governor on the GPU. Muscles in contact. Large
activations near inversion.

## 8. Build order

1. **G8:** the BDF2 mapping (way 1: one graph per `h`) and the ring-time filter after each step.
   The integrator alone does not set the ring time: the filter does. Judge them together.
2. **G9:** the affine coarse step at the start of the solve, then every 5 iterations, with the
   co-rotated inverse.
3. **G10** on top of G9, with the part-volume coarse term in `A_c,rest`. Without G9, use the
   exact 7-part Newton step.
4. **G11** (plastic flow and healing) can run in parallel with 1 to 3. It needs no change in the
   vendored solver: only in-place writes from `physics/sim.py`.
5. **Muscles** after the stand springs, with plan B's governor, through the muscle gate. Only
   `RestShape` writes the rest-shape buffer.
