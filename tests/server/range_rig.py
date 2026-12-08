"""A scripted Range player for the measure scripts and the stage proofs (no test of its own).

``StageRig`` drives one core: it picks a stage and a kit (the ``range_kit`` test hook), and
``launch`` fires one launch and steps the core until the run card, holding the spread over
the time spans of ``hold``. It returns the run's ``last_run`` (server/range_world.py).

hold: ``""`` (a tuck all the way), ``"spread"`` (the whole flight), or a list of
[t_on, t_off] spans in seconds after the launch.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from economy_sim import Player, make_core  # noqa: E402

TICK_S = 1.0 / 60.0


class StageRig:
    def __init__(self, seed: int = 7, preset: int = 0, carry: bool = False) -> None:
        """``carry``: False (the default here) makes each launch start on whole barriers, so a
        sweep measures the stage's own window. True keeps the damage of failed tries, as the game."""
        self.p = Player(make_core(seed=seed))
        self.rw = self.p.core.backend._range
        if preset:
            self.p.command({"cmd": "set_preset", "preset": int(preset)})
        self.p.command({"cmd": "range", "on": True})
        self.p.command({"cmd": "range_kit", "open": 6, "carry": bool(carry)})
        self.p.wait(0.2)

    def stage(self, index: int, kit: dict[str, int] | None = None) -> None:
        levels = {"sling": 0, "cannon": 0, "helmet": 0, "kneepads": 0, "chestpad": 0}
        levels.update(kit or {})
        self.kit = levels
        self.p.command({"cmd": "range_kit", **levels, "open": 6})
        r = self.p.command({"cmd": "range_level", "level": int(index)})
        assert r.get("ok", True) is not False, r
        self.p.wait(0.1)

    def launch(self, launcher: str, pull: float, angle_deg: float, hold: Any = "", max_s: float = 30.0) -> dict[str, Any]:
        rw = self.rw
        if rw.phase == "tally":
            self.again()
        if getattr(self, "kit", None):
            self.p.command({"cmd": "range_kit", **self.kit, "open": 6})  # a clear may set the wallet's own kit
        a = math.radians(angle_deg)
        r = self.p.command({"cmd": "range_launch", "dir": [math.cos(a), math.sin(a)], "pull": float(pull), "launcher": launcher})
        if not r.get("result", {}).get("launched", True):
            return {}
        t = 0.0
        held = False
        while rw.phase == "flight" and t < max_s:
            want = self._hold_at(hold, t)
            if want != held:
                self.p.command({"cmd": "range_hold", "on": bool(want)})
                held = want
            self.p.tick(1)
            t += TICK_S
        run = dict(rw.last_run or {})
        run["_void"] = rw.phase == "room"
        return run

    def again(self) -> None:
        self.p.command({"cmd": "range_again"})
        self.p.tick(2)

    @staticmethod
    def _hold_at(hold: Any, t: float) -> bool:
        if hold == "spread":
            return True
        if isinstance(hold, (list, tuple)):
            return any(float(a) <= t < float(b) for a, b in hold)
        return False


def summary(run: dict[str, Any]) -> str:
    """One line: result, why, goals (force / need), the parts nearest their limits."""
    if not run:
        return "no launch"
    if run.get("_void"):
        return "void (under 2 m)"
    goals = " ".join(f"{g['key']} {g['force_n'] / 1000:.2f}/{g['need_n'] / 1000:.1f}{'*' if g['met'] else ''}" for g in run.get("goals", []))
    cs = run.get("crush_share", {})
    ts = run.get("tear_share", {})
    top = sorted(cs.items(), key=lambda kv: -kv[1])[:3]
    crush = " ".join(f"{k} {v:.2f}" for k, v in top)
    tear = " ".join(f"{k} {v:.2f}" for k, v in sorted(ts.items(), key=lambda kv: -kv[1])[:2])
    res = run.get("result", "")
    if run.get("part"):
        res += f" {run['part']} ({run.get('why', '')})"
    elif run.get("why"):
        res += f" ({run['why']} {run.get('piece', '')})"
    m = run.get("measures", {})
    return (
        f"{res:28s} share {run.get('share', 0):.2f} | {goals} | crush {crush} | tear {tear} | "
        f"launch {run.get('launch_crush', 0):.2f} | dist {m.get('distance_m', 0):.1f} m top {m.get('top_speed_mps', 0):.1f} m/s"
    )
