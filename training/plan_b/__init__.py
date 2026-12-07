"""Plan B: Boop as an active volumetric soft ragdoll (CPU nonlinear lab & GPU handover).

Everything in this subpackage is self-contained under ``training/plan_b/``:
- ``muscle_map``: deterministic 14-group anatomical muscle map from ``assets/boop/boop.npz``
- ``motor``: ``BoopMotor`` (volume-preserving active-strain ``Dm_inv`` updates + C14 passivity governor)
- ``energy``: differentiable pure-PyTorch Stable Neo-Hookean + gravity + penalty floor model
- ``reflex``: zero-training autograd reflex controller (head height, COM-over-feet, threat shoulder turn)
- ``experiments``: nonlinear quasi-static preset sweeps and damped-dynamics reflex rollouts
"""
from __future__ import annotations

from .muscle_map import MuscleMap, build_muscle_map, load_muscle_map
from .motor import BoopMotor, GovernorResult
from .energy import BoopNonlinearEnergy, PRESETS_PA

__all__ = [
    "MuscleMap",
    "build_muscle_map",
    "load_muscle_map",
    "BoopMotor",
    "GovernorResult",
    "BoopNonlinearEnergy",
    "PRESETS_PA",
]
