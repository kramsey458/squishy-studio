"""The hurt zone of a launcher: the part of the pull where the launch itself hurts Boop.

The launch is a real contact, and the solver gives the load of each part (server/range_world.py).
The sim's rule for a part is: it gives out when its crush goes over its limit, or when its stretch
goes over its tear limit (``RangeWorld._body_tick``). The limits are the bare limits times the
factor of the gear that he wears (``RangeWorld.limits`` and ``tear_limits``). In the launch's window
each part holds range_levels.LAUNCH_HOLD times more (the launch is gentle on the body, the stop at a
wall is not): a load share counts against LAUNCH_HOLD here too.

This module joins two things:

- the load of the launch on each part, by pull: measured in the real sim for each launcher tier,
  each material and three aim angles (``range_launch_load.json``, made by
  tests/server/measure_launch_load.py). The gear does not change the load.
- the limits now: the world gives its own (``RangeWorld.kit_json``), so the gear and the material
  act as in the sim. For a kit that he does not wear yet (the card's offers), ``limits_of`` and
  ``tear_limits_of`` make the limits by the same rule (a test holds them equal to the world's).

``launch_zone`` gives the pull where the launch starts to hurt him (``hurt``) and the pull where a
part passes RISK_SHARE of its limit (``risk``). The page draws both on the launcher's gauge
(client/src/range_gauge.js). The card's offers use ``safe_speed``: a launcher that he cannot use
faster than his own goes after the gear that lets him (server/range_progress.py).

A launch below ``hurt`` leaves him whole at the launcher. The test
tests/server/test_range_launch.py launches the real sim at both sides of the zone's edge.
"""
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping, Sequence

from . import range_levels as rl

DATA_PATH = Path(__file__).with_name("range_launch_load.json")
DEFAULT_PRESET = 1  # the material of a new body (server/backend.py default_preset)
# The zone starts a little under the limit. Two launches with the same pull differ by up to
# 1.5 percent in the load (measured 2026-12-08: the seat is a soft contact, and it is not at the
# same rest each time). The file also holds the load at steps of the pull and at three angles, and
# the zone of an aim comes from a straight line between them. So a launch under the zone leaves
# him whole, and a launch a little in the zone can still leave him whole.
MARGIN = 0.97
# The risk band starts where a part passes this share of its limit: the share from which the sim
# makes the gear spark (range_world.LOAD_STEPS).
RISK_SHARE = 0.75
SPEED_TOL_MPS = 0.05  # a launcher's top speed is a row of the file when it is this near
# The launchers whose load follows the speed that he leaves with, whatever the tier: each coil of the
# cannon pushes with the same plate on the same stroke (at 12 and 15 m/s the four coils give the
# same crush to 1 J/kg; at 27 m/s to 5 percent, measured 2026-12-09). The sling's bands differ: at
# the same speed a stronger band loads his chest up to 15 percent less or more.
SPEED_CURVE = ("cannon",)


def gear_kind(part: str) -> str:
    """The gear that covers a part: "head", "body", "arms" or "legs" (range_levels.PART_GEAR)."""
    return rl.PART_GEAR[part].removeprefix("range_gear_")


def limits_of(gear: Mapping[str, float] | None = None) -> list[float]:
    """The crush limit of each part (J/kg) with gear factors {"head", "body", "arms", "legs"}:
    the bare limit times the factor (the rule of ``RangeWorld.limits``)."""
    g = gear or {}
    return [float(rl.PART_LIMIT_JKG[p]) * max(1.0, float(g.get(gear_kind(p), 1.0))) for p in rl.PARTS]


def tear_limits_of(gear: Mapping[str, float] | None = None, preset: int = DEFAULT_PRESET) -> list[float]:
    """The tear limit of each part (a stretch ratio, no limit for the core): the rule of
    ``RangeWorld.tear_limits``."""
    g = gear or {}
    mat = float(rl.TEAR_MAT_MUL.get(int(preset), 1.0))
    out = []
    for p in rl.PARTS:
        if p not in rl.TEAR_LIMIT:
            out.append(math.inf)
            continue
        legs = max(1.0, float(g.get("legs", 1.0))) if p.startswith("leg") else 1.0
        out.append(float(rl.TEAR_LIMIT[p]) * mat * legs)
    return out


@lru_cache(maxsize=1)
def _data() -> dict[str, Any]:
    try:
        data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"pull": [], "parts": list(rl.PARTS), "rows": []}
    if list(data.get("parts", [])) != list(rl.PARTS):
        return {"pull": [], "parts": list(rl.PARTS), "rows": []}
    return data


def load_rows(launcher: str, speed_mps: float, preset: int = DEFAULT_PRESET) -> list[dict[str, Any]]:
    """The measured load of a launcher tier (its top speed) with a material: one row for each
    measured angle, from the lowest angle up. Empty: not measured."""
    rows = [
        row
        for row in _data()["rows"]
        if "angle_deg" in row
        and row["launcher"] == launcher
        and int(row["preset"]) == int(preset)
        and abs(float(row["speed_mps"]) - float(speed_mps)) <= SPEED_TOL_MPS
    ]
    return sorted(rows, key=lambda r: float(r["angle_deg"]))


def load_shares(row: Mapping[str, Any], limits: Sequence[float], tear_limits: Sequence[float]) -> list[tuple[float, str]]:
    """At each pull of the file: the largest share of a limit that a part reaches in the launch,
    and that part. A share of 1 or more: the part gives out (the sim's rule)."""
    out = []
    for crush, tear in zip(row["crush"], row["tear"]):
        best, part = 0.0, ""
        for i, p in enumerate(rl.PARTS):
            share = float(crush[i]) / max(1e-6, float(limits[i]))
            tl = float(tear_limits[i])
            if math.isfinite(tl):
                share = max(share, (float(tear[i]) - 1.0) / max(1e-6, tl - 1.0))
            if share > best:
                best, part = share, p
        out.append((best, part))
    return out


def _first_at(pulls: Sequence[float], shares: Sequence[tuple[float, str]], level: float) -> tuple[float | None, str]:
    """The lowest pull where the share reaches ``level`` (between two pulls of the file: a straight
    line), and the part. (None, ""): it does not reach it."""
    for k, (s, part) in enumerate(shares):
        if s < level:
            continue
        if k == 0:
            return float(pulls[0]), part
        s0 = shares[k - 1][0]
        t = (level - s0) / max(1e-9, s - s0)
        return float(pulls[k - 1]) + (float(pulls[k]) - float(pulls[k - 1])) * min(1.0, max(0.0, t)), part
    return None, ""


def _first_speed(
    launcher: str,
    preset: int,
    row: Mapping[str, Any],
    pulls: Sequence[float],
    limits: Sequence[float],
    tear_limits: Sequence[float],
    level: float,
    speed_mps: float,
) -> tuple[float | None, str]:
    """The lowest pull of a tier (top speed ``speed_mps``) where the share reaches ``level`` at the
    aim of ``row``, and the part. For a launcher of SPEED_CURVE the load follows the speed that he
    leaves with, not the tier. So each tier of the launcher at that aim is a sample of one curve,
    and the lowest speed where a sample reaches the level is the edge. One tier's steps of the pull
    can step over a narrow peak of the load that another tier's steps meet (Body 2's legs in a
    launch down at -30 degrees): with all the tiers, a stronger tier never has a later zone than a
    weaker one. For another launcher: the tier's own row."""
    if launcher not in SPEED_CURVE:
        return _first_at(pulls, load_shares(row, limits, tear_limits), level)
    a = float(row["angle_deg"])
    best: float | None = None
    part = ""
    for peer in _data()["rows"]:
        if (peer.get("launcher") != launcher or int(peer.get("preset", -1)) != int(preset)
                or abs(float(peer.get("angle_deg", 1e9)) - a) > 1e-6):
            continue
        at, p = _first_at(pulls, load_shares(peer, limits, tear_limits), level)
        if at is None:
            continue
        v = at * float(peer["speed_mps"]) / float(speed_mps)  # the same speed with this tier
        if v <= 1.0 + 1e-9 and (best is None or v < best):
            best, part = min(1.0, v), p
    return best, part


def _between(angles: Sequence[tuple[float, float, float]], angle_deg: float) -> tuple[float, float]:
    """(risk, hurt) at an aim angle: a straight line between the two measured angles next to it
    (the page does the same, client/src/range_gauge.js zoneAt)."""
    a = float(angle_deg)
    if a <= angles[0][0]:
        return angles[0][1], angles[0][2]
    for (a0, r0, h0), (a1, r1, h1) in zip(angles, angles[1:]):
        if a <= a1:
            t = (a - a0) / max(1e-9, a1 - a0)
            return r0 + (r1 - r0) * t, h0 + (h1 - h0) * t
    return angles[-1][1], angles[-1][2]


def launch_zone(
    launcher: str,
    speed_mps: float,
    gear: Mapping[str, float] | None = None,
    preset: int = DEFAULT_PRESET,
    *,
    limits: Sequence[float] | None = None,
    tear_limits: Sequence[float] | None = None,
    angle_deg: float | None = None,
) -> dict[str, Any] | None:
    """The zone of a launcher with its top speed, for the limits now.

    Give the world's own ``limits`` and ``tear_limits``, or the ``gear`` factors of a kit (then the
    limits come from ``limits_of`` and ``tear_limits_of``). Returns:

    - "risk": the pull where a part passes RISK_SHARE of its limit;
    - "hurt": the pull where the launch starts to hurt him (1 when no pull does);
    - "part": the part that gives out first;
    - "safe_mps": the fastest launch that leaves him whole (m/s);
    - "whole": no pull of this launcher hurts him at the launch;
    - "angles": [[angle deg, risk, hurt], ...] for each measured angle.

    With ``angle_deg``, "risk" and "hurt" are those of that aim (a straight line between the two
    measured angles next to it). With none, they are the lowest of all the angles: a launch under
    "hurt" leaves him whole at each aim. None: the file has no row for this launcher, speed and
    material.
    """
    rows = load_rows(launcher, speed_mps, preset)
    if not rows:
        return None
    lim = list(limits) if limits is not None else limits_of(gear)
    tlim = list(tear_limits) if tear_limits is not None else tear_limits_of(gear, preset)
    pulls = _data()["pull"]
    angles: list[tuple[float, float, float]] = []
    part, part_at = "", 2.0
    hold = float(rl.LAUNCH_HOLD)
    for row in rows:
        hurt, p_hurt = _first_speed(launcher, preset, row, pulls, lim, tlim, MARGIN * hold, speed_mps)
        risk, p_risk = _first_speed(launcher, preset, row, pulls, lim, tlim, RISK_SHARE * MARGIN * hold, speed_mps)
        hurt_v = 1.0 if hurt is None else hurt
        risk_v = hurt_v if risk is None else min(risk, hurt_v)
        angles.append((float(row["angle_deg"]), risk_v, hurt_v))
        at = hurt_v if hurt is not None else 1.0 + (risk_v if risk is not None else 1.0)
        if (p_hurt or p_risk) and at < part_at:
            part, part_at = p_hurt or p_risk, at
    if angle_deg is None:
        risk_v = min(a[1] for a in angles)
        hurt_v = min(a[2] for a in angles)
    else:
        risk_v, hurt_v = _between(angles, float(angle_deg))
    return {
        "risk": round(risk_v, 4),
        "hurt": round(hurt_v, 4),
        "part": part,
        "safe_mps": round(hurt_v * float(speed_mps), 2),
        "whole": all(a[2] >= 1.0 for a in angles),
        "angles": [[a[0], round(a[1], 4), round(a[2], 4)] for a in angles],
    }


def safe_speed(launcher: str, speed_mps: float, gear: Mapping[str, float] | None = None, preset: int = DEFAULT_PRESET) -> float | None:
    """The fastest launch of a launcher tier that leaves him whole at each aim with this gear (m/s).
    None: not measured."""
    z = launch_zone(launcher, speed_mps, gear, preset)
    return None if z is None else float(z["safe_mps"])
