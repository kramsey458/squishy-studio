"""The grids of the M0 settings search (section 11), in the order they ran.

Each entry of ``GRIDS`` is a function that returns a list of grid specs for
``physics.bench.expand_grid``. A grid is data: change a grid here and its
configurations get new keys, so finished results are never mixed up.

Fixed for every grid: the passive proxies of T1, T2 and T3 on Boop, density
1000 kg/m3, Poisson ratio 0.4, ``dat``, ``predictor_gravity``, ``cuda_graph``
and ``reuse_contacts`` on (section 7). T3 launches at 0.85 x the speed target
(8.5 m/s) for every candidate, and a combination whose formula ``v_max`` is
below the target is not run (decision in docs/STATE.md, 2026-12-06).

The T2 proxy squashes each preset by the amount that gives the load of the
real test, a weight of 10 buddy masses (``T2_SQUASH``, measured by
``scripts/m0_measure.py squash``).
"""
from __future__ import annotations

from . import scenes as S
from .bench import PRESETS, SPEED_TARGET, T3_SPEED
from .sim import SimSettings

__all__ = ["GRIDS", "SCENES", "T2_SQUASH", "T1_DURATION", "base_settings", "scenes_for", "chosen_settings"]

# Squash of the T2 proxy per preset: the fraction of the lying body's height
# at which the plate carries 10 buddy masses (565 N), capped at 0.85.
# Measured 2026-12-06 (runs/m0/squash.json); see docs/M0_BENCHMARKS.md, "Scenes".
T2_SQUASH = {"jelly": 0.59, "gummy": 0.43, "rubber": 0.30, "dough": 0.23}

# Seconds of the T1 proxy: long enough for the reference to come to rest.
T1_DURATION = 3.0

SCENES = {
    "T0": {},
    "T1": {"duration": T1_DURATION},
    "T2": {},
    "T3": {"speed": T3_SPEED},
}

TESTS = ["T1", "T2", "T3"]


def base_settings(preset: str = "gummy", **changes) -> dict:
    return {"young_modulus": PRESETS[preset], "poisson_ratio": 0.4, "density": 1000.0, **changes}


def scenes_for(preset: str) -> dict:
    scenes = {test: dict(options) for test, options in SCENES.items()}
    scenes["T2"]["squash"] = T2_SQUASH[preset]
    return scenes


def _spec(label, axes, *, preset="gummy", tests=None, base=None, mode="full", states=None, scene=None,
          v_max=True, mesh="boop") -> dict:
    scenes = scenes_for(preset)
    for test, options in (scene or {}).items():
        scenes[test] = {**scenes.get(test, {}), **options}
    spec = {"tests": tests or TESTS, "mesh": mesh, "label": label or preset,
            "base": base_settings(preset, **(base or {})), "axes": axes, "scene": scenes, "mode": mode}
    if states is not None:
        spec["states"] = states
    if v_max:
        spec["v_max_min"] = SPEED_TARGET
    return spec


def look() -> list:
    """A first look at Boop on Gummy: no reference, no timing. It gives depth
    and I_self per substep, buffer peaks and the growth events of default
    buffers, at the two ends of the query radius and of the contact stiffness."""
    return [_spec("look", {"query_radius": [0.005, 0.020], "body_contact_stiffness": [1.0e3, 1.0e4],
                           "iterations": [15]}, tests=["T0", "T1", "T2", "T3"], mode="physics")]


def feasible() -> list:
    """Can the solver do T3 at all, at any cost? T3 at 8.5 m/s on every preset
    with many iterations (no reference, no timing). If I_self or depth fails
    here, no cheaper setting can pass, and the cause is the scene or the
    release, not the iteration count."""
    return [_spec(preset, {"query_radius": [0.005, 0.020], "iterations": [15, 30, 60, 120],
                           "body_contact_stiffness": [1.0e4]}, preset=preset, tests=["T3"], mode="physics")
            for preset in PRESETS]


def feasible2() -> list:
    """``feasible`` again after the step-scale floor (third_party/nedo/PATCHES.md):
    in ``feasible`` K = 120 blew up on three presets, because the step scale
    sat at a floor below float32 resolution. Attempt 1 on the gate "T3,
    I_self = 0" of the soft presets: do more iterations remove the folds?"""
    return [_spec(preset, {"query_radius": [0.005, 0.020], "iterations": [30, 60, 120],
                           "body_contact_stiffness": [1.0e4]}, preset=preset, tests=["T3"], mode="physics")
            for preset in PRESETS]


SOFT = ("jelly", "gummy")


def rings1() -> list:
    """Attempt 2 on "T3, I_self = 0" of the soft presets. The crossing pairs of
    ``feasible2`` are all neighbours on the surface, and the solver's contact
    filter (two rings) never tests those. One ring: a vertex is tested against
    every face that does not hold it."""
    return [_spec(preset, {"query_radius": [0.005, 0.020], "iterations": [30, 60], "filter_rings": [1],
                           "body_contact_stiffness": [1.0e4]}, preset=preset, tests=["T3"], mode="physics")
            for preset in SOFT]


def _by_dt(label, preset, table, axes=None, **options) -> list:
    """One spec for each time step. ``table``: {substeps a second: [iterations]}."""
    return [_spec(label, {"dt": [1.0 / rate], "iterations": list(iterations), **(axes or {})}, preset=preset,
                  **options) for rate, iterations in table.items()]


# Fixed after the feasibility runs (docs/M0_BENCHMARKS.md, "Feasibility"): the one-ring contact filter (the
# soft presets fold in the creases of the body without it) and a body-contact stiffness of 1e4.
FOUND = {"filter_rings": 1, "body_contact_stiffness": 1.0e4}


def probe_time() -> list:
    """What does an iteration cost on Boop? Frame time only (no reference),
    Gummy, T1 and T3, two iteration counts at each time step, and both ends of
    the query radius at 1/300 s. It sets the range of K of the search."""
    options = {"tests": ["T1", "T3"], "mode": "timing", "base": FOUND}
    return (_by_dt("probe", "gummy", {300: [15, 30]}, {"query_radius": [0.005, 0.020]}, **options)
            + _by_dt("probe", "gummy", {180: [25, 50], 120: [38, 75]}, {"query_radius": [0.020]}, **options))


RADII = [0.005, 0.010, 0.015, 0.020]
# Iterations by time step: 75 to 225 iterations a frame (5, 3 and 2 substeps a frame).
COARSE_K = {300: [15, 20, 30, 45], 180: [25, 35, 50, 75], 120: [38, 50, 75, 110]}


def coarse() -> list:
    """Stage 1 of the search, on Gummy: every time step, query radius and
    iteration count, T1 to T3, physics gates only (depth, I_self, launch
    speed, step scale; no reference, no timing). The settings that pass go on
    to the full measurement."""
    return _by_dt("coarse", "gummy", COARSE_K, {"query_radius": RADII}, mode="physics", base=FOUND)


def pilot() -> list:
    """One setting, measured in full (reference, one-frame error, statistics,
    frame time): what does a complete measurement cost, and what is K_ref?"""
    return _by_dt("pilot", "gummy", {300: [15]}, {"query_radius": [0.005]}, base=FOUND)


# Iterations by time step for the search: about 25, 45 and 75 iterations a frame.
SEARCH_K = {300: [5, 9, 15], 180: [8, 15, 25], 120: [12, 22, 38]}


def search() -> list:
    """The coarse grid of section 11 on Gummy, every gate but the frame time
    (mode ``gates``: a game loads the GPU, so the frame time of the settings
    that pass comes from ``search_time``, on a quiet GPU): every time step
    and query radius, three iteration counts each. A combination whose
    formula v_max is below 10 m/s is not run. (``coarse`` showed that the
    physics gates pass down to the cheapest setting, and ``pilot`` that the
    one-frame error at K = 15 is a tenth of its limit, so the grid reaches
    down to 25 iterations a frame.)"""
    return _by_dt("search", "gummy", SEARCH_K, {"query_radius": RADII}, base=FOUND, mode="gates")


def refine() -> list:
    """Between the two iteration counts of ``search`` that matter. Only
    dt = 1/300 s passed the convergence gate there (1/180 and 1/120 s lose 41%
    and 64% of the first bounce). K = 9 passed at r_q 20 mm only, K = 15 at
    every radius: where is the edge?"""
    return _by_dt("refine", "gummy", {300: [10, 11, 12, 13]}, {"query_radius": [0.010, 0.015, 0.020]},
                  base=FOUND, mode="gates")


def contact() -> list:
    """The other search settings, one at a time around the base (body-contact
    stiffness 1e4, self-contact stiffness 1e3, no damping), at dt 1/300 s,
    r_q 20 mm, K = 9 and 12: a softer and a harder body contact, a harder self
    contact, and damping."""
    changes = [{"body_contact_stiffness": 3.0e3}, {"body_contact_stiffness": 3.0e4},
               {"self_contact_stiffness": 1.0e4}, {"damping_rate": 1.0}]
    return [spec for change in changes
            for spec in _by_dt("contact", "gummy", {300: [9, 12]}, {"query_radius": [0.020]},
                               base={**FOUND, **change}, mode="gates")]


OTHERS = ("jelly", "rubber", "dough")


def presets() -> list:
    """The settings that pass on Gummy, on the other presets (dt 1/300 s; the
    cheapest of ``search`` and ``refine``: K = 9 at r_q 20 mm, K = 10, 12, 15
    at r_q 10, 15 and 20 mm). It gives the lowest K of each preset at each
    radius: the radius must be one value for all presets, K may differ."""
    specs = []
    for preset in OTHERS:
        specs += _by_dt(preset, preset, {300: [10, 12, 15]}, {"query_radius": [0.010, 0.015, 0.020]},
                        base=FOUND, mode="gates")
        specs += _by_dt(preset, preset, {300: [9]}, {"query_radius": [0.020]}, base=FOUND, mode="gates")
    return specs


# --------------------------------------------------------------------------
# After the review of step 2 (tool version m0-4). The grids above are the
# SEARCH: they ran before the frame was chosen once a rendered frame on every
# path and before the states held the whole first contact episode. Every
# number of the chosen settings comes from the grids below.
# --------------------------------------------------------------------------

# Decided so far (docs/M0_BENCHMARKS.md, "Chosen settings"). One query radius
# and one frame rule for all presets; K_base and damping for each preset.
# None: no valid K_base yet. Change these when a grid below decides them:
#   CHOSEN_RADIUS, CHOSEN_FRAME   grid ``frame``
#   CHOSEN_K, CHOSEN_DAMPING      grids ``final`` and ``times``
CHOSEN_RADIUS = 0.020
CHOSEN_FRAME = "mean"
# Chosen from the three runs of ``confirm`` (tool m0-5): the settings that pass every gate in every run, and of
# those the lowest worst sim_p99. Dough has no valid setting at the M0 limit of 10 ms.
CHOSEN_K = {"jelly": 10, "gummy": 10, "rubber": 15, "dough": None}
CHOSEN_DAMPING = {"jelly": 0.0, "gummy": 1.0, "rubber": 1.0, "dough": 1.0}

# The iteration counts around K_base that decide it, and the damping rates.
FINAL_K = {"jelly": [9, 10, 11, 12], "gummy": [9, 10, 11, 12], "rubber": [15, 16, 17, 18, 20],
           "dough": [18, 20, 22, 25]}
FINAL_DAMPING = {"jelly": [0.0, 1.0], "gummy": [0.0, 1.0], "rubber": [0.0, 1.0], "dough": [0.0, 1.0]}

# The candidates of grid ``confirm``: (K, damping rate) by preset. Each one
# passed every gate, or missed the frame time by less than the spread between
# runs, in ``final`` and ``times``.
CONFIRM = {"jelly": [(10, 0.0), (10, 1.0)], "gummy": [(9, 0.0), (10, 0.0), (10, 1.0)], "rubber": [(15, 1.0)],
           "dough": []}

# Spin about the z axis (rad/s) at which the farthest vertex of Boop moves at
# 8.5 m/s relative to the centre (0.2185 m from the axis).
SPIN_Z = 38.9


def _base(preset: str, **changes) -> dict:
    return {**FOUND, "frame_velocity": CHOSEN_FRAME, "damping_rate": CHOSEN_DAMPING[preset], **changes}


def _timing(specs: list) -> list:
    """The same settings (the same setting keys) in mode ``timing``."""
    return [{**spec, "mode": "timing"} for spec in specs]


def _at_chosen(tests, mode, *, base=None, scene=None, v_max=True) -> list:
    """One spec for each preset that has a K_base, at the chosen setting."""
    return [spec for preset, k in CHOSEN_K.items() if k is not None
            for spec in _by_dt(preset, preset, {300: [k]}, {"query_radius": [CHOSEN_RADIUS]},
                               base=_base(preset, **(base or {})), mode=mode, tests=tests, scene=scene,
                               v_max=v_max)]


def frame() -> list:
    """Attempt 2 on the frame-time gate, and the choice of the query radius.
    The frames of an impact cost up to 2.5 x a frame at rest (T3 wall hit, T1
    floor impact). Hypothesis: in an impact a part of the body has stopped
    while the frame still moves with the mean velocity, so the stopped
    vertices cross the DAT bound again and again. Change: the frame follows
    the middle of the range of the vertex velocities ("midrange"; "robust" is
    the same without the fastest 2% on each side). Frame time of T1 and T3,
    Gummy, K = 10, at r_q 10, 15 and 20 mm, for each frame rule."""
    return _by_dt("frame", "gummy", {300: [10]},
                  {"query_radius": [0.010, 0.015, 0.020], "frame_velocity": ["mean", "midrange", "robust"]},
                  base=FOUND, mode="timing", tests=["T1", "T3"])


def final() -> list:
    """Every gate but the frame time on the final solver path, at the chosen
    radius and frame rule: the K around K_base of each preset, with and
    without a damping of 1 /s (in the search it lowered the one-frame error
    of the wall hit by a quarter on Gummy, and on Rubber it lowers the frame
    time of the wall hit by 0.5 to 1.3 ms)."""
    return [spec for preset in PRESETS for damping in FINAL_DAMPING[preset]
            for spec in _by_dt(preset, preset, {300: FINAL_K[preset]}, {"query_radius": [CHOSEN_RADIUS]},
                               base=_base(preset, damping_rate=damping), mode="gates")]


def times() -> list:
    """The frame time of every setting of ``final``. Its folder goes to
    ``summarise(..., timing_dir=...)`` with the ``gates`` results."""
    return _timing(final())


def confirm() -> list:
    """Step 2 review S8: runs are not deterministic (float atomics), and a
    gate can sit inside the spread. Every gate of the candidate settings
    (``CONFIRM``), the frame time with them (mode ``full``), to run three
    times on a quiet GPU (``--name confirm1``, ``confirm2``, ``confirm3``).
    The worst run decides (``scripts/m0_report.py --worst``)."""
    return [spec for preset, candidates in CONFIRM.items() for k, damping in candidates
            for spec in _by_dt(preset, preset, {300: [k]}, {"query_radius": [CHOSEN_RADIUS]},
                               base=_base(preset, damping_rate=damping), mode="full")]


def ctimes() -> list:
    """The frame time of the candidates of ``confirm`` in mode ``timing``, to
    run three times (``--name ctimes1`` to ``ctimes3``). In mode ``full`` the
    first 20 frames of the timed pass are 1.4 x slower than in the later
    repetitions (a start effect after the pass with the checks: 1.01 x in mode
    ``timing``), so the frame-time gate is read from mode ``timing``, as for
    grid ``times``."""
    return _timing(confirm())


def world() -> list:
    """Step 2 review S2: with the co-moving frame the solver sees a thrown
    body at rest, so T3 no longer shows that DAT allows 8.5 m/s. The T3 of
    each chosen setting in the WORLD frame: the launch speed held, ``I_self``
    0, depth under 5 mm and no NaN must pass. Its one-frame error is
    reported."""
    return _at_chosen(["T3"], "gates", base={"comoving": False})


def spin() -> list:
    """Step 2 review S2: a speed RELATIVE to the frame. T3 with a spin at
    which the farthest vertex moves at 8.5 m/s about the centre (a fling).
    Reported, not a gate of section 11."""
    return _at_chosen(["T3"], "gates", scene={"T3": {"spin": [0.0, 0.0, SPIN_Z]}})


# Iterations of the burst ladder (dt 1/300 s: 5 substeps a frame).
BURST_K = [15, 17, 18, 20, 22, 25, 30, 35, 40, 50]


def burst() -> list:
    """K_burst: the frame time over a ladder of K on the dense-contact scene
    (the T2 squash) and on the throw (T3: the frames that get K_burst in play
    are the frames of an impact, the slowest ones). K_burst is the highest K
    whose frames stay under the hitch limit of 16.67 ms with margin on both
    (docs/M0_BENCHMARKS.md, "K_burst")."""
    return [spec for preset in PRESETS
            for spec in _by_dt(preset, preset, {300: BURST_K}, {"query_radius": [CHOSEN_RADIUS]},
                               base=_base(preset), mode="timing", tests=["T2", "T3"])]


def chosen_settings(preset: str, **changes) -> SimSettings:
    """The chosen setting of a preset (docs/M0_BENCHMARKS.md, "Chosen settings"), with ``changes``."""
    values = base_settings(preset, **_base(preset), dt=1.0 / 300.0, iterations=CHOSEN_K[preset],
                           query_radius=CHOSEN_RADIUS)
    return SimSettings().with_(**{**values, **changes})


_chosen = chosen_settings


def t0() -> list:
    """T0 at the chosen setting of each preset: Boop upright, no pose springs,
    dropped 0.8 m. It runs clean or not, and the slump is recorded
    (information, no gate)."""
    return _at_chosen(["T0"], "physics", v_max=False)


def literal() -> list:
    """The literal throw of T3 at the chosen setting: launched at 0.85 x the
    setting's own formula v_max (information, no gate; the gated T3 launches
    at 8.5 m/s for every candidate)."""
    return [spec for preset, k in CHOSEN_K.items() if k is not None
            for spec in _by_dt(preset, preset, {300: [k]}, {"query_radius": [CHOSEN_RADIUS]}, base=_base(preset),
                               mode="physics", tests=["T3"], v_max=False,
                               scene={"T3": {"speed": S.SPEED_FRACTION * _chosen(preset).v_max}})]


# ----- M1 -----------------------------------------------------------------

# The presets that are valid after M0 (the ruling at the top of docs/M0_BENCHMARKS.md).
M1_PRESETS = ("jelly", "gummy")
M1_LIMIT_MS = 12.0
# The solver of the game: the analytic room and the kinematic box (physics/game_sim.py).
M1_SCENE = {test: {"analytic": True} for test in ("T0", "T1", "T2", "T3")}


def m1gate() -> list:
    """The M1 gate: the M0 settings on the solver of the game. Every gate of
    section 11 but the frame time, with the analytic room and with the plate
    of T2 as a kinematic box. To run three times (``--name m1gate1`` to
    ``m1gate3``): the worst run decides."""
    return [{**spec, "sim_p99_max_ms": M1_LIMIT_MS} for preset in M1_PRESETS
            for spec in _by_dt(preset, preset, {300: [CHOSEN_K[preset]]}, {"query_radius": [CHOSEN_RADIUS]},
                               base=_base(preset), mode="gates", scene=M1_SCENE)]


def m1times() -> list:
    """The frame time of the settings of ``m1gate`` (limit 12 ms), frames
    back to back on a quiet GPU. To run three times. The frame time at the
    pace of play is measured by ``scripts/m1_measure.py pace``."""
    return _timing(m1gate())


# Launch speeds of the body, m/s. 8.5 is the M0 cap. 19 is the body speed after the charged throw of the
# stand-in (the parity target of 2026-12-06).
M1_SPEEDS = (8.5, 10.0, 12.0, 14.0, 16.0, 19.0)


def m1speed() -> list:
    """The speed cap (M1 item D): T3 on the solver of the game over a ladder
    of launch speeds, every gate of section 11 but the frame time. To run
    three times (``--name m1speed1`` to ``m1speed3``). The cap of a preset
    is the highest speed at which every run passes every gate, with every
    lower speed passing too."""
    return [{**spec, "sim_p99_max_ms": M1_LIMIT_MS} for preset in M1_PRESETS for speed in M1_SPEEDS
            for spec in _by_dt(f"{preset}-v{speed:g}", preset, {300: [CHOSEN_K[preset]]},
                               {"query_radius": [CHOSEN_RADIUS]}, base=_base(preset), mode="gates", tests=["T3"],
                               scene={"T3": {"analytic": True, "speed": speed}})]


# The smallest and the tallest room of the web preview (width, height, depth in metres; board issue 2).
M1_ROOMS = ((1.3, 1.5, 1.6), (1.3, 2.6, 1.6))


def m1rooms() -> list:
    """T3 at the chosen settings in rooms that are not the room of M0: every
    gate of section 11 but the frame time. An extra check, not a gate of M1."""
    return [{**spec, "sim_p99_max_ms": M1_LIMIT_MS} for preset in M1_PRESETS for room in M1_ROOMS
            for spec in _by_dt(f"{preset}-room{room[0]:g}x{room[1]:g}", preset, {300: [CHOSEN_K[preset]]},
                               {"query_radius": [CHOSEN_RADIUS]}, base=_base(preset), mode="gates", tests=["T3"],
                               scene={"T3": {"analytic": True, "room": list(room)}})]


def m1roomtimes() -> list:
    """The frame time of the throws of ``m1rooms`` (limit 12 ms), on a quiet GPU."""
    return _timing(m1rooms())


def m1speedtimes() -> list:
    """The frame time of the throws of ``m1speed`` (limit 12 ms), on a quiet GPU. To run three times."""
    return _timing(m1speed())


# Attempt 4 of M1 on ``sim_p99``: the cheaper grid build of a self-contact refresh (third_party/nedo/PATCHES.md).
GRID_BUILDS = {"release": {"grid_side": 64, "grid_sort": "stable"}, "scatter32": {"grid_side": 32, "grid_sort": "scatter"}}
# (preset, K, damping): the two valid presets of M0, and the two that the ruling of M0 names for this attempt
# (Gummy with no damping, Rubber).
M1B_CANDIDATES = (("jelly", 10, 0.0), ("gummy", 10, 1.0), ("gummy", 10, 0.0), ("rubber", 15, 1.0))


def _m1b(mode: str, builds, scene=None, limit=None) -> list:
    specs = [spec for preset, k, damping in M1B_CANDIDATES for build in builds
             for spec in _by_dt(f"{preset}-d{damping:g}-{build}", preset, {300: [k]},
                                {"query_radius": [CHOSEN_RADIUS]},
                                base=_base(preset, damping_rate=damping, **GRID_BUILDS[build]), mode=mode,
                                scene=scene)]
    return [{**spec, "sim_p99_max_ms": limit} for spec in specs] if limit else specs


def m1b() -> list:
    """Attempt 4: every gate of section 11 but the frame time on the M0
    proxies (collider meshes), with the new grid build. To run three times."""
    return _m1b("gates", ("scatter32",))


def m1btimes() -> list:
    """Attempt 4: the frame time on the M0 proxies (limit 10 ms) with the grid
    build of the release and with the new one, side by side in one sweep, on
    a quiet GPU. To run three times (``--name m1btimes1`` to ``m1btimes3``)."""
    return _m1b("timing", ("release", "scatter32"))


def m1bgame() -> list:
    """Attempt 4 on the solver of the game: every gate but the frame time,
    with the new grid build (limit of M1: 12 ms)."""
    return _m1b("gates", ("scatter32",), scene=M1_SCENE, limit=M1_LIMIT_MS)


def m1bgametimes() -> list:
    """Attempt 4 on the solver of the game: the frame time with both grid
    builds, on a quiet GPU. To run three times."""
    return _m1b("timing", ("release", "scatter32"), scene=M1_SCENE, limit=M1_LIMIT_MS)


# The guards of the game's truncation (physics/game_dat.py): the hard room, and the tets as DAT pairs.
GUARDS = {"none": {}, "room": {"hard_room": True}, "guard": {"hard_room": True, "tet_dat": True},
          # "range": both guards, and a predictor that goes on while a cut vertex makes progress (for fast hits).
          "range": {"hard_room": True, "tet_dat": True, "predictor_rounds": 48, "predictor_progress": True}}
# Launch speeds of T3 with the guards, m/s: the ladder of ``m1speed`` and three speeds above it.
M1_GUARD_SPEEDS = (*M1_SPEEDS, 25.0, 30.0, 40.0)


def _m1guard(mode: str, guards, *, builds=("release",), tests=None, speeds=(None,)) -> list:
    specs = []
    for preset in M1_PRESETS:
        for guard in guards:
            for build in builds:
                for speed in speeds:
                    scene = M1_SCENE if speed is None else {"T3": {"analytic": True, "speed": speed}}
                    label = f"{preset}-{guard}-{build}" + ("" if speed is None else f"-v{speed:g}")
                    specs.extend(_by_dt(label, preset, {300: [CHOSEN_K[preset]]}, {"query_radius": [CHOSEN_RADIUS]},
                                        base=_base(preset, **GUARDS[guard], **GRID_BUILDS[build]), mode=mode,
                                        tests=tests, scene=scene))
    return [{**spec, "sim_p99_max_ms": M1_LIMIT_MS} for spec in specs]


def m1guard() -> list:
    """The guards on the solver of the game: every gate of section 11 but the
    frame time, T1 to T3 at the chosen settings. To run three times."""
    return _m1guard("gates", ("guard",))


def m1guardb() -> list:
    """The candidate default of the game: "guard" with the grid build 32 with
    scatter (the one set with both guards that passes the frame time). Every
    gate of section 11 but the frame time, T1 to T3. To run three times."""
    return _m1guard("gates", ("guard",), builds=("scatter32",))


def m1guardtimes() -> list:
    """The price of the guards in frame time (limit 12 ms): no guard, the
    room, the room and the tets, and both with the new grid build, side by
    side in one sweep on a quiet GPU. To run three times."""
    return (_m1guard("timing", ("none", "room", "guard")) + _m1guard("timing", ("guard",), builds=("scatter32",)))


def m1guardspeed() -> list:
    """The speed ladder of T3 with the guards: every gate but the frame time.
    To run three times."""
    return _m1guard("gates", ("guard",), tests=["T3"], speeds=M1_GUARD_SPEEDS)


def m1guardspeedtimes() -> list:
    """The frame time of the throws of ``m1guardspeed`` (limit 12 ms), on a quiet GPU."""
    return _timing(m1guardspeed())


def m1range() -> list:
    """The guard set "range" (both guards and the predictor rule for fast hits): every gate of section 11 but
    the frame time, T1 to T3 at the chosen settings. To run three times."""
    return _m1guard("gates", ("range",))


def m1rangetimes() -> list:
    """The frame time of "range" (limit 12 ms), with both grid builds, on a quiet GPU. To run three times."""
    return _m1guard("timing", ("range",), builds=("release", "scatter32"))


def m1rangespeed() -> list:
    """The speed ladder of T3 with "range": every gate but the frame time. To run three times."""
    return _m1guard("gates", ("range",), tests=["T3"], speeds=M1_GUARD_SPEEDS)


GRIDS = {
    "m1gate": m1gate,
    "m1guard": m1guard,
    "m1guardb": m1guardb,
    "m1guardtimes": m1guardtimes,
    "m1guardspeed": m1guardspeed,
    "m1guardspeedtimes": m1guardspeedtimes,
    "m1range": m1range,
    "m1rangetimes": m1rangetimes,
    "m1rangespeed": m1rangespeed,
    "m1b": m1b,
    "m1btimes": m1btimes,
    "m1bgame": m1bgame,
    "m1bgametimes": m1bgametimes,
    "m1times": m1times,
    "m1speed": m1speed,
    "m1speedtimes": m1speedtimes,
    "m1rooms": m1rooms,
    "m1roomtimes": m1roomtimes,
    "frame": frame,
    "final": final,
    "times": times,
    "confirm": confirm,
    "ctimes": ctimes,
    "world": world,
    "spin": spin,
    "burst": burst,
    "t0": t0,
    "literal": literal,
    "presets": presets,
    "refine": refine,
    "contact": contact,
    "search": search,
    "pilot": pilot,
    "coarse": coarse,
    "probe_time": probe_time,
    "look": look,
    "rings1": rings1,
    "feasible": feasible,
    "feasible2": feasible2,
}
