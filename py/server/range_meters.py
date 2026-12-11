"""What his speed and a hit's force mean on a stage: the marks of the Range's meters, and each hit.

The owner (2026-12-09, while he played): "need some way to see speed and force/impact on the UI.
22m/s means nothing if i have no way of discerning it". So the page shows his speed and the force
of each hit against marks that mean something on the stage (client/src/range_meters.js):

- the speed at which a hit on a wall can start to hurt him (with the gear that he wears, and bare);
- the speed that breaks the stage's next goal;
- for each hit: its force, the need of the goal that he hit, and the force that the struck part
  could take in that hit.

The marks of speed come from a measured table, ``range_impact_load.json``
(tests/server/measure_impact_load.py): the real sim at each speed into a rigid wall, the force of
the hit (the goals' own measure) and the top load of each part. The sim has no formula for them.
Each pose has a table of its own ("poses": the same hits with the pose's key down). A pose changes
the part that leads into a wall and how stiff he is: a brace puts his whole hit through his head,
and counts more on a goal. So the marks of each pose are its own (``marks`` "poses"), and the page
shows the marks of the pose that the player holds now, in the pull and in flight.

A hit's force is the goals' own measure (server/range_pieces.py): the impulse of the last
BREAK_WINDOW_S from one surface over BREAK_TAU_S. A goal breaks when that force meets its need, so
"enough to break it" on the meter is the game's own rule. The struck part's share is the game's own
hurt rule (``RangeWorld._body_tick``: load over limit, with the gear and the launch's hold). The
force that the part could take in that hit is ``force / share ** (1 / LOAD_EXP)``: a part's load
grows with the hit's force to the power LOAD_EXP (measured in the table). So the meter's fill passes
the part's mark exactly when the share passes 1: when the hit hurt him.

Pure Python, no I/O but the table's one read, no clock.
"""
from __future__ import annotations

import json
import math
from collections import deque
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from . import range_levels as rl
from . import range_readout as rro
from .range_pieces import BREAK_TAU_S, BREAK_WINDOW_S

TABLE_PATH = Path(__file__).with_name("range_impact_load.json")

HIT_MIN_N = 600.0  # a hit with less force than this is no hit of the meter (a landing, a roll) ...
HIT_MIN_SHARE = 0.5  # ... unless the struck part took this share of its limit ...
HIT_MIN_NEED = 0.15  # ... or it is a hit on a goal with this share of the goal's need
GAP_S = 0.15  # no touch of a surface for this long: its next touch is a new hit
SHARE_LAG_S = 0.06  # the crush is a mean of 3 ticks: a hit's loads come this long after its touch
MIN_IMPULSE_NS = rro.MIN_IMPULSE_NS
GROUP_PARTS = {"head": ("head",), "torso": ("torso",), "pelvis": ("pelvis",), "arm": ("arm_l", "arm_r"), "leg": ("leg_l", "leg_r")}

_TABLE: dict[str, Any] | None = None


def table() -> dict[str, Any]:
    """The measured table (read once)."""
    global _TABLE
    if _TABLE is None:
        with open(TABLE_PATH, encoding="utf-8") as fh:
            _TABLE = json.load(fh)
    return _TABLE


# The poses with a table (range_progress.POSES, by the name of server/range_world.py pose_ok)
POSES: tuple[str, ...] = ("spread", "ball", "brace", "air")


def _rows(preset: int, pose: str = "") -> dict[str, Any]:
    """The rows of a preset, with no pose or with the key of ``pose`` down (no table of that pose:
    the rows with no pose)."""
    t = table()
    pre = t["presets"]
    if pose:
        pp = (t.get("poses") or {}).get(pose, {}).get("presets") or {}
        if str(int(preset)) in pp:
            return pp[str(int(preset))]
    return pre.get(str(int(preset))) or pre.get("1") or next(iter(pre.values()))


def poses_known() -> tuple[str, ...]:
    """The poses that the table has rows for."""
    have = table().get("poses") or {}
    return tuple(p for p in POSES if p in have)


def _envelope(xs: Sequence[float]) -> list[float]:
    """The running largest value: a load that a slower hit reached, a faster hit can reach too."""
    out: list[float] = []
    top = -math.inf
    for x in xs:
        top = max(top, float(x))
        out.append(top)
    return out


def _interp(x: float, xs: Sequence[float], ys: Sequence[float]) -> float:
    """y at x, a straight line between the rows; past the ends, the line of the two end rows."""
    if len(xs) == 1:
        return float(ys[0])
    if x <= xs[0]:
        i = 0
    elif x >= xs[-1]:
        i = len(xs) - 2
    else:
        i = max(0, min(len(xs) - 2, next(k for k in range(len(xs) - 1) if xs[k + 1] >= x)))
    x0, x1, y0, y1 = float(xs[i]), float(xs[i + 1]), float(ys[i]), float(ys[i + 1])
    t = (x - x0) / max(1e-9, x1 - x0)
    return y0 + (y1 - y0) * t


def force_at(v: float, preset: int = 1, pose: str = "") -> float:
    """The force (N) of a hit on a rigid wall at speed ``v`` (m/s): the table's middle hit."""
    r = _rows(preset, pose)
    return max(0.0, _interp(float(v), r["v"], _envelope(r["force_n"])))


def speed_for_force(force_n: float, preset: int = 1, pose: str = "") -> float:
    """The speed (m/s) of a hit that gives ``force_n`` on a rigid wall: the inverse of force_at."""
    r = _rows(preset, pose)
    return max(0.0, _interp(float(force_n), _envelope(r["force_n"]), r["v"]))


def _first_reach(v: Sequence[float], load: Sequence[float], limit: float) -> float | None:
    """The speed where the load (a running largest) first reaches the limit; None: not in the table."""
    env = _envelope(load)
    if env[0] >= limit:
        return float(v[0])
    for k in range(1, len(v)):
        if env[k] >= limit:
            t = (limit - env[k - 1]) / max(1e-9, env[k] - env[k - 1])
            return float(v[k - 1]) + t * (float(v[k]) - float(v[k - 1]))
    return None


def hurt_speed(
    limits: Sequence[float], tear_limits: Sequence[float], preset: int = 1, pose: str = "",
) -> tuple[float | None, str]:
    """The speed (m/s) at which a hit on a wall can start to hurt him, and the part that it hurts
    first, for these limits (J/kg, and the stretch ratio of each limb). (None, ""): no hit up to the
    table's top speed hurts him. ``pose``: with the key of that pose down."""
    r = _rows(preset, pose)
    best: tuple[float, str] | None = None
    for i, p in enumerate(rl.PARTS):
        cands = [_first_reach(r["v"], r["crush"][p], float(limits[i]))]
        if p in r.get("tear", {}) and math.isfinite(float(tear_limits[i])):
            cands.append(_first_reach(r["v"], r["tear"][p], float(tear_limits[i])))
        for c in cands:
            if c is not None and (best is None or c < best[0]):
                best = (c, p)
    return (None, "") if best is None else (round(best[0], 2), best[1])


def load_exp() -> float:
    """How a part's load grows with the hit's force: load ~ force ** LOAD_EXP (the table's median
    log-log slope over the parts that each hit loads, in the speeds before the gear's limits)."""
    t = table()
    if "load_exp" in t:
        return float(t["load_exp"])
    slopes: list[float] = []
    for r in t["presets"].values():
        f = r["force_n"]
        for p in ("head", "torso", "pelvis"):
            c = r["crush"][p]
            for k in range(1, len(f)):
                if f[k] > f[k - 1] * 1.05 and c[k] > c[k - 1] > 0.5:
                    slopes.append(math.log(c[k] / c[k - 1]) / math.log(f[k] / f[k - 1]))
    slopes.sort()
    exp = slopes[len(slopes) // 2] if slopes else 2.0
    t["load_exp"] = max(0.8, min(2.5, exp))
    return float(t["load_exp"])


def lim_force(force_n: float, share: float) -> float | None:
    """The force that the struck part could take in a hit of ``force_n`` that loaded it to ``share``
    of its limit. None: the hit hardly loaded it (the mark is far off the meter)."""
    if share < 0.02 or force_n <= 0.0:
        return None
    return float(force_n) / share ** (1.0 / load_exp())


def marks(
    limits: Sequence[float], tear_limits: Sequence[float], bare_limits: Sequence[float], bare_tear: Sequence[float],
    preset: int, goal: Any = None, gain: float = 1.0, poses: Iterable[str] = (), pose_gain: dict[str, float] | None = None,
) -> dict[str, Any]:
    """The marks of the meters on a stage: SCENE.range.meters.marks.

    - hurt_mps, hurt_part: where a wall hit can start to hurt him, with his gear;
    - bare_mps, bare_part: the same with no gear (the play room's mark);
    - goal, need_n, break_mps: the next goal, its need (N, with its carried damage) and the speed
      of a hit that meets it (None: no goal). ``gain``: how many times his hit counts on a goal
      now (a brace: server/range_acts.py BRACE_SMASH). The speed is that of a hit with this gain;
    - v, force_n: the table's speeds and forces (the page maps a force to its speed with them);
    - poses: for each pose of ``poses`` that the table has, the marks with its key down: hurt_mps,
      hurt_part, break_mps, v and force_n (the page takes them while the player holds the pose).
      ``pose_gain``: how many times the hit of a pose counts on a goal (the brace: BRACE_SMASH).
      A pose's hurt marks come from its own table: the loads of each part with its key down. Its goal
      marks come from the table with no pose and its gain. The goal's measure is the impulse of the
      hit in a short window, and the pose does not change it much: on the Gong a braced hit at
      14.3 m/s read 5210 N (with the gain 2), and the table with no pose gives 2 x 2760 N there.
      The brace's own table (the peak on a rigid wall) gives 6660 N at 14 m/s with no gain. So
      ``v`` and ``force_n`` of a pose are the force that its hit on a goal reads at each speed.
    """
    hurt, part = hurt_speed(limits, tear_limits, preset)
    bare, bpart = hurt_speed(bare_limits, bare_tear, preset)
    r = _rows(preset)
    out: dict[str, Any] = {
        "hurt_mps": hurt,
        "hurt_part": part,
        "bare_mps": bare,
        "bare_part": bpart,
        "goal": "",
        "need_n": 0.0,
        "break_mps": None,
        "v": list(r["v"]),
        "force_n": _envelope(r["force_n"]),
    }
    if goal is not None:
        need = float(goal.need_n)
        out["goal"] = str(goal.key)
        out["need_n"] = round(need, 1)
        out["break_mps"] = round(speed_for_force(need / max(1.0, float(gain)), preset), 2)
    have = poses_known()
    pm: dict[str, Any] = {}
    for pose in poses:
        if pose not in have:
            continue
        ph, ppart = hurt_speed(limits, tear_limits, preset, pose)
        g = max(1.0, float((pose_gain or {}).get(pose, 1.0)))
        pm[pose] = {
            "hurt_mps": ph,
            "hurt_part": ppart,
            "break_mps": round(speed_for_force(float(goal.need_n) / g, preset), 2) if goal is not None else None,
            "v": list(r["v"]),
            "force_n": [round(g * f, 1) for f in out["force_n"]],
        }
    if pm:
        out["poses"] = pm
    return out


class HitMeter:
    """The hits of a run that matter, with the force of each (the goals' measure) and the share of
    the part that it struck. ``RangeWorld`` feeds it each tick."""

    def __init__(self) -> None:
        self.n = 0  # the count of hits since the server started (the page sees a new hit by it)
        self.pose = ""  # the pose that he holds now (RangeWorld sets it each tick): each new hit keeps it
        self.start()

    def start(self) -> None:
        self.t = 0.0
        self._eps: dict[int, dict[str, Any]] = {}
        self._gbest: dict[int, float] = {}  # each goal's best force (N) when its last hit ended (a run starts at 0)
        self.last: dict[str, Any] | None = None  # the newest hit
        self.hits: dict[int, dict[str, Any]] = {}  # each hit of the run, by its n
        self.changed = False
        self._prev: list[float] = [0.0] * len(rl.PARTS)  # each part's share in the tick before

    def note_tick(
        self, t: float, samples: Iterable[Any], shares: Sequence[float],
        goal_of: Callable[[int], Any], rig: Any = None, far_band: Callable[[float], str] | None = None,
        rig_x: Callable[[float], float] | None = None,
    ) -> None:
        """One tick: this tick's contacts on Boop (ForceSample) and each part's share now.
        ``goal_of(party)``: the goal of a party (a Goal of server/range_pieces.py) or None."""
        self.t = float(t)
        for s in samples:
            if int(getattr(s, "body", 0)) != 0 or getattr(s, "other", "") == "push":
                continue
            imp = float(s.impulse)
            if imp < MIN_IMPULSE_NS:
                continue
            code = int(s.other_code)
            by = rro.describe_party(code, rig, far_band, rig_x(float(s.point[0])) if rig_x else 0.0)
            if by is None:
                continue
            ep = self._eps.get(code)
            if ep is None or self.t - ep["last"] > GAP_S:
                ep = {
                    "t0": self.t, "last": self.t, "ring": deque(), "peak": 0.0, "win": 0.0, "votes": {}, "share": {}, "by": by,
                    "hit": None, "best0": self._gbest.get(code, 0.0),
                    # a part that gave out before this hit is no part of it (the tick before: a
                    # hit's first tick can already put a part over its limit)
                    "pre": {p for i, p in enumerate(rl.PARTS) if self._prev[i] >= 1.0},
                    "pose": str(self.pose),
                }
                self._eps[code] = ep
            ep["last"] = self.t
            ep["ring"].append((self.t, imp))
            grp = str(getattr(s, "part", "") or "")
            ep["votes"][grp] = ep["votes"].get(grp, 0.0) + imp
            while ep["ring"] and ep["ring"][0][0] <= self.t - BREAK_WINDOW_S:
                ep["ring"].popleft()
            ep["win"] = max(ep["win"], sum(x[1] for x in ep["ring"]) / BREAK_TAU_S)
            ep["peak"] = ep["win"]
            g = goal_of(code)
            if g is not None:
                ep["goal"] = True
                ep.setdefault("need", float(g.need_n))
                best = float(g.best_n)
                if best > ep["best0"] + 1e-6:
                    # This hit raised the goal's own measure: the meter shows that number (the goal
                    # breaks when it meets its need)
                    ep["peak"] = best
                self._gbest[code] = best
                if g.met and not ep.get("met") and best > ep["best0"] + 1e-6:
                    ep["met"] = True
        # The loads of this tick go to the hit that gave the most impulse in the last SHARE_LAG_S: a
        # landing just after a wall hit does not take the wall's loads (the crush is a mean of 3 ticks)
        live = [ep for ep in self._eps.values() if self.t - ep["last"] <= SHARE_LAG_S + 1e-9]
        if live:
            def recent(ep: dict[str, Any]) -> tuple[float, float]:
                return (sum(x[1] for x in ep["ring"] if x[0] >= self.t - SHARE_LAG_S - 1e-9), ep["last"])
            top = max(live, key=recent)
            for i, p in enumerate(rl.PARTS):
                top["share"][p] = max(top["share"].get(p, 0.0), float(shares[i]))
        for code, ep in list(self._eps.items()):
            if self.t - ep["last"] > GAP_S:
                del self._eps[code]
                continue
            self._publish(ep)
        self._prev = [float(x) for x in shares]

    def _struck(self, ep: dict[str, Any]) -> tuple[str, float]:
        """The part that the hit put nearest to its limit, and that share: the part that gives out
        first when the hit is harder, so its mark is the force that the hit could have had. A part that
        gave out before the hit does not count. When the hit hardly loaded a part, the part group of
        its largest impulse (of a pair, the side that took more)."""
        sh = {p: v for p, v in ep["share"].items() if p not in ep["pre"]}
        part = max(sh, key=sh.get) if sh else ""
        if not part or sh[part] < 0.02:
            votes = ep["votes"]
            grp = max(votes, key=votes.get) if votes else ""
            cands = [p for p in (GROUP_PARTS.get(grp) or tuple(rl.PARTS)) if p not in ep["pre"]] or list(rl.PARTS)
            part = max(cands, key=lambda p: ep["share"].get(p, 0.0))
        return part, float(ep["share"].get(part, 0.0))

    def _publish(self, ep: dict[str, Any]) -> None:
        part, share = self._struck(ep)
        on_goal = bool(ep.get("goal")) and ep["peak"] >= HIT_MIN_NEED * float(ep.get("need", 0.0))
        if ep["peak"] < HIT_MIN_N and share < HIT_MIN_SHARE and not on_goal:
            return
        force = float(ep["peak"])
        lim = lim_force(force, share)
        by = ep["by"]
        hit = ep["hit"]
        if hit is None:
            self.n += 1
            hit = ep["hit"] = {"n": self.n}
        new = {
            "n": hit["n"],
            "t": round(ep["t0"], 3),
            "force_n": round(force, 1),
            "need_n": round(float(ep.get("need", 0.0)), 1),
            "broke": bool(ep.get("met")),
            "kind": str(by.get("kind", "")),
            "key": str(by.get("key", "")),
            "part": part,
            "share": round(share, 3),
            "lim_n": round(lim, 1) if lim is not None else None,
            "pose": str(ep.get("pose", "")),
        }
        if new != hit:
            hit.clear()
            hit.update(new)
            self.last = dict(new)
            self.hits[new["n"]] = dict(new)
            self.changed = True

    def run_hit(self) -> dict[str, Any] | None:
        """The hit of the run for its card: the hardest hit that hurt him; else the hardest hit on a
        goal (the force against its need); else the hardest hit. A landing after a goal hit is
        often harder than the goal hit: the card shows the hit that decided the run."""
        hits = list(self.hits.values())
        for pick in (
            [h for h in hits if h["share"] >= 1.0],
            [h for h in hits if h["need_n"] > 0.0],
            hits,
        ):
            if pick:
                return dict(max(pick, key=lambda h: (h["force_n"], -h["n"])))
        return None

    def take_changed(self) -> bool:
        ch = self.changed
        self.changed = False
        return ch
