"""One record for each law of the kit.

This is the shape that the game-energy registry of milestone M1 takes: a law
is a name, a switch with its default (every switch is OFF by default), what
it reads and writes, where in a substep it runs, what it costs, and the test
that proves it on the CPU. Nothing here imports a law module.

A law can also be something a player buys (docs/ROADMAP.md, "The game: force
pays"). So each record also has a player-facing ``title`` and a one-line
``hint``. They describe what the player sees, never how it is computed.

Stages of a substep:
    "before_solve"   writes the target or the start of the solve
    "in_energy"      a term of the objective (energy and gradient each iteration)
    "in_solve"       a step inside the iterations (between network updates)
    "after_solve"    reads the result and writes the state or the rest shape
"""
from __future__ import annotations

from dataclasses import dataclass

STAGES = ("before_solve", "in_energy", "in_solve", "after_solve")


@dataclass(frozen=True)
class Law:
    name: str
    title: str           # player-facing name
    hint: str            # one line for the player
    module: str          # laws.<module>
    switch: str          # field name for SimSettings
    default: object      # the OFF value
    stage: tuple[str, ...]
    reads: tuple[str, ...]
    writes: tuple[str, ...]
    cost: str            # estimate for Boop (n = 3,004 vertices, T = 12,660 tets)
    test: str            # tests/laws/<file>
    gpu_item: str        # board issue 10
    paper: str


LAWS: tuple[Law, ...] = (
    Law(
        name="second-order time stepping",
        title="True bounce",
        hint="Boop keeps its swing and bounce, and the solver no longer eats it.",
        module="time_stepping",
        switch="integrator",
        default="be",
        stage=("before_solve", "after_solve"),
        reads=("positions", "velocity", "history x_{n-1}, v_{n-1}", "event flags"),
        writes=("inertial target", "effective step h", "friction reference", "velocity", "history"),
        cost="a few vector operations on (n, 3) per solve; SDIRK2 doubles the solves, BDF2 does not",
        test="tests/laws/test_time_stepping.py",
        gpu_item="G8",
        paper="Brown et al. 2018 (BDF2 as an incremental potential); Loeschner et al. 2020 (SDIRK2)",
    ),
    Law(
        name="ring time",
        title="Wobble time",
        hint="Set how long Boop wobbles after a hit, from 2 s for jelly to 0.2 s for dough.",
        module="ring_time",
        switch="ring_time",
        default=None,
        stage=("after_solve",),
        reads=("positions", "velocity", "modes (3n, k)", "gains (k,)"),
        writes=("velocity",),
        cost="6 n k + about 70 n multiply-adds per call: 0.64 M for k = 24; reads 1.7 MB of modes; once per substep",
        test="tests/laws/test_ring_time.py",
        gpu_item="G8",
        paper="Brown et al. 2018 (damping that keeps rigid momentum); the step-map design is ours",
    ),
    Law(
        name="affine coarse space",
        title="Whole-body settle",
        hint="Head, body and limbs settle as wholes, so stiff materials settle faster.",
        module="coarse_affine",
        switch="coarse",
        default="none",
        stage=("before_solve", "in_solve"),
        reads=("gradient", "coarse matrix (84, 84)", "part rotations"),
        writes=("candidate positions",),
        cost="one restriction and one prolongation (about 30 n), one 84 x 84 product with a co-rotated inverse",
        test="tests/laws/test_coarse_affine.py",
        gpu_item="G9",
        paper="Xian et al. 2019 (Galerkin multigrid, skinning-space coarsening); Lan et al. 2022 (affine bodies)",
    ),
    Law(
        name="part volume",
        title="Firm flesh",
        hint="Each body part keeps its volume when squashed, like real flesh.",
        module="part_volume",
        switch="part_volume_kappa",
        default=0.0,
        stage=("in_energy", "in_solve"),
        reads=("positions", "tet parts", "rest part volumes"),
        writes=("energy", "gradient"),
        cost="one pass over the tets for the volumes (reduction to 7 sums), one for the gradient; "
             "with the coarse law on, a rank-7 term in the 84 x 84 coarse matrix",
        test="tests/laws/test_part_volume.py",
        gpu_item="G10",
        paper="Smith et al. 2018 (the energy it complements); the part terms are ours",
    ),
    Law(
        name="plastic flow",
        title="Dents",
        hint="Hard hits leave dents that stay.",
        module="rest_shape",
        switch="plastic",
        default=None,
        stage=("after_solve",),
        reads=("positions", "Dm^-1", "plastic stretch S"),
        writes=("Dm^-1 (in place)", "plastic stretch S"),
        cost="one SVD and two 3 x 3 eigen-solves per tet (12,660 tets); the GPU time is not measured",
        test="tests/laws/test_rest_shape.py",
        gpu_item="G11",
        paper="Bargteil et al. 2007",
    ),
    Law(
        name="healing",
        title="Healing",
        hint="Dents slowly come back out.",
        module="rest_shape",
        switch="heal_tau",
        default=None,
        stage=("after_solve",),
        reads=("plastic stretch S",),
        writes=("Dm^-1 (in place)", "plastic stretch S"),
        cost="one 3 x 3 eigen-solve per tet",
        test="tests/laws/test_rest_shape.py",
        gpu_item="G11",
        paper="ours (paper card 13)",
    ),
    Law(
        name="muscles with a passivity governor",
        title="Muscles",
        hint="Boop moves itself with muscles, never faster than its power limit.",
        module="rest_shape",
        switch="muscles",
        default="off",
        stage=("before_solve",),
        reads=("activations (14,)", "BoopMotor and muscle map (training/plan_b/)", "plastic stretch S", "positions x_n"),
        writes=("Dm^-1 (in place, through RestShape)", "volume (in place)"),
        cost="one write per tet; the governor adds up to 18 energy evaluations in a frame where it binds",
        test="tests/laws/test_rest_shape.py",
        gpu_item="muscle gate (docs/STATE.md decision 2)",
        paper="Coros et al. 2012 (the rest shape as the control); law and governor: training/plan_b/motor.py",
    ),
)


def get(name: str) -> Law:
    for law in LAWS:
        if law.name == name or law.switch == name:
            return law
    raise KeyError(name)


def defaults() -> dict:
    """Switch name -> OFF value, for every law."""
    return {law.switch: law.default for law in LAWS}


OFF_VALUES = (None, False, 0, 0.0, "off", "none", "be")


def is_off(value) -> bool:
    return any(value is v or (type(value) is type(v) and value == v) for v in OFF_VALUES)
