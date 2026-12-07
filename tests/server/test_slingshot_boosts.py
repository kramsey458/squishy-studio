"""The ramp's throw upgrades reach the slingshot (`throw_prop`, docs/PROTOCOL.md §8.5 and §9.5).

The controls pass throws a toy with the command `throw_prop`, not with a held
press. "Heavier toys" must raise its mass, and its speed cap must follow "Faster
throws" as for the held throw (server/prop_throw.py::launch_speed).
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.core import ServerConfig, ServerCore  # noqa: E402
from server.prop_throw import launch_speed  # noqa: E402
from server.protocol import CommandMsg, pack_command, room_box  # noqa: E402
from server.toy_backend import _PROP_DEFAULTS, ToyBackend  # noqa: E402


def _throw(core: ServerCore, tb: ToyBackend, seq: int, kind: int, speed: float) -> tuple[float, float]:
    payload = {"cmd": "throw_prop", "kind": kind, "pos": [-0.6, 0.5, 0.0], "vel": [speed, 0.0, 0.0]}
    core.handle(pack_command(CommandMsg(seq=seq, payload=payload)))
    core.step_tick()
    last = tb._throw.last_throw
    assert last is not None
    ps = tb._props[int(last["prop"])]
    return float(last["speed"]), float(ps.mass)


def test_throw_prop_takes_the_speed_and_mass_upgrades() -> None:
    lo, hi = room_box(2.4, 1.5)
    tb = ToyBackend(repo_root=REPO_ROOT, seed=5, room_min=lo, room_max=hi)
    core = ServerCore(tb, ServerConfig(pace="step", test_commands=True, seed=5))
    core.initialize()
    try:
        core.handle(pack_command(CommandMsg(seq=1, payload={"cmd": "set_sandbox", "on": True})))
        core.step_tick()
        kind = 0  # ball
        base_cap = launch_speed(kind, 1.0)
        base_mass = float(_PROP_DEFAULTS[kind]["mass"])

        sp, mass = _throw(core, tb, 2, kind, 100.0)
        assert abs(sp - base_cap) < 1e-3
        assert abs(mass - base_mass) < 1e-6

        tb.set_boosts({"prop_speed_scale": 3.0, "prop_mass_scale": 1.4})
        sp2, mass2 = _throw(core, tb, 3, kind, 100.0)
        # "Faster throws" raises the low end of the range (the client aims with it);
        # the cap is the boosted full-charge speed and the limit holds.
        assert abs(sp2 - launch_speed(kind, 1.0, 3.0, tb._caps.prop_speed_max_mps)) < 1e-3
        assert sp2 <= float(tb._caps.prop_speed_max_mps) + 1e-6
        assert np.isclose(mass2, min(tb._caps.prop_mass_max_kg, base_mass * 1.4))

        # A slow throw stays as the player aimed it: the upgrade raises the cap, not the aim.
        sp3, _ = _throw(core, tb, 4, kind, 2.0)
        assert abs(sp3 - 2.0) < 1e-3
    finally:
        core.shutdown()
