"""The settings of the game solver: one home for what the backend and the
measurement tools both read.

Nothing here is a taste. Each value is a ruling of M0 (the presets, the
iterations, the damping: ``physics/grids.py``) or a measured result of M1
(``docs/M1_RESULTS.md``): the strength of the springs is the strongest that
passes the spring gate, and each limit is the highest value that passed its
gates in three runs. A value that is not measured yet is ``None`` and the
backend does not report it.

This module imports no GPU library: the server reads it before the solver
starts. ``solver_settings`` loads the solver modules when it is called.
"""
from __future__ import annotations

import os

__all__ = [
    "VALID_PRESETS", "K_BURST", "GRID_ROW_RESERVE", "GRAPH_PAIR_RESERVE", "SPEED_CAP", "RUNAWAY_SPEED",
    "GRAB", "PIN", "LIMITS", "KINEMATIC_SPEED_CAP", "GUARDS", "GUARDS_ENV", "solver_settings", "preset_values",
]

# The presets that are valid at the frame budget (the ruling at the top of docs/M0_BENCHMARKS.md).
VALID_PRESETS = ("jelly", "gummy")

# Iterations of a substep in a burst (docs/M0_BENCHMARKS.md, "K_burst").
K_BURST = {"jelly": 18, "gummy": 22}

# Buffer reserves: twice the peak of T1 to T3 (section 12 item 1; the peaks are in runs/m1/gate_*.json).
GRID_ROW_RESERVE = (192, 384)
GRAPH_PAIR_RESERVE = (1 << 17, 1 << 18)

# The highest speed of the body (m/s) at which every gate of T3 passes in three runs, by preset. The backend
# caps a throw at the lowest value of the valid presets. 8.5 is the M0 ruling ("until you measure more").
SPEED_CAP = {"jelly": 8.5, "gummy": 8.5}
# Section 12 item 3, "runaway": the speed of a vertex (m/s) above which a state is restored.
RUNAWAY_SPEED = 1.5 * 45.9          # 1.5 x the formula v_max of the chosen settings

# Kinematic props (the weight of T2, a tool at the cursor) move slower than the body cap (section 7, "Rigid
# coupling"). 4.0: a kinematic ball into the front of Boop passes at 4 m/s for both presets and fails at 6 m/s
# for Jelly, with a runaway (docs/M1_RESULTS.md, section 7.3; one run, three runs are owed).
KINEMATIC_SPEED_CAP = 4.0

# Springs: stiffness N/m, force cap N, radius of the neighbourhood in rest space m. The strongest values that
# pass the spring gate (section 7; scripts/m1_measure.py spring).
GRAB = {"stiffness": 3000.0, "cap": 300.0, "radius": 0.10}
PIN = {"stiffness": 3000.0, "cap": 300.0, "radius": 0.068}

# The guards of the truncation in the game (``physics/grids.py``, ``GUARDS``: "none", "room" or "guard";
# docs/M1_RESULTS.md, section 4.1). "none" until the timed gate runs with the guards are in. For a trial, the
# environment variable SQUISHY_GUARDS chooses another one when the server or a tool starts.
GUARDS = "none"
GUARDS_ENV = "SQUISHY_GUARDS"

# What the backend reports in HELLO.limits. Measured values only: None is "not measured".
LIMITS = {
    "prop_speed_max_mps": None,
    "body_speed_max_mps": None,
    "prop_mass_max_kg": None,
}


def preset_values(preset: str) -> dict:
    """The live values of a preset: Young's modulus (Pa), iterations of a
    substep, iterations in a burst, damping rate (1/s)."""
    from . import grids
    from .bench import PRESETS

    return {"young_modulus": PRESETS[preset], "iterations": grids.CHOSEN_K[preset], "burst": K_BURST[preset],
            "damping_rate": grids.CHOSEN_DAMPING[preset]}


def solver_settings(preset: str = "gummy", **changes):
    """The ``SimSettings`` of the game for a preset: the chosen setting of M0
    with the buffer reserves. Everything that differs between presets is in
    a live buffer, so one captured graph serves all of them."""
    from . import grids

    reserves = {"grid_row_reserve": GRID_ROW_RESERVE, "graph_pair_reserve": GRAPH_PAIR_RESERVE}
    guards = grids.GUARDS[os.environ.get(GUARDS_ENV, "").strip().lower() or GUARDS]
    return grids.chosen_settings(preset, **{**reserves, **guards, **changes})
