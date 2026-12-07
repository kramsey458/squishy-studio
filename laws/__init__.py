"""The law kit: reference code and CPU tests of new physical laws for Boop.

Each module holds one law, its equations, its paper, and the functions that
the physics engineer wires into the GPU solver. Nothing here runs a solver.
Nothing here is adopted on a CPU number: each law enters the game behind a
switch that is OFF by default, and the gate tools on the GPU decide.

Modules (``docs/LAWS.md`` has the hooks, the shapes and the GPU experiments):

* ``time_stepping``  BDF2, SDIRK2 and a blend towards backward Euler, each as
  backward-Euler-type solves (a target, a step, a velocity rule).
* ``ring_time``      a modal velocity filter that makes the ring time a
  material constant for each preset.
* ``coarse_affine``  Boop's seven body parts as seven affine bodies: a coarse
  space of 84 unknowns under the learned solver.
* ``part_volume``    seven part-volume terms (energy, gradient, Hessian parts).
* ``rest_shape``     one rest-shape buffer and its one writer: plastic dents,
  healing, growth, and the muscle part of plan B's motor
  (``training/plan_b/motor.py``, the home of the muscle law and its governor).
* ``registry``       one record for each law (player-facing title and hint,
  switch, stage, cost, test).

Helpers: ``fem`` (Boop's mesh and a linear finite-element model, NumPy and
SciPy), ``neo_hookean`` (the solver's elastic energy, written from its
equation, PyTorch), ``mat3`` (batched 3 x 3 algebra with plain tensor
operations, so that it can run inside a captured CUDA graph).

Importing this package imports nothing heavy. ``time_stepping``, ``fem`` and
``registry`` need NumPy only; the other modules need PyTorch.
"""

__all__ = [
    "coarse_affine",
    "fem",
    "mat3",
    "neo_hookean",
    "part_volume",
    "registry",
    "rest_shape",
    "ring_time",
    "time_stepping",
]
