"""Air as play, and the gas behind a taut skin (Body 2, server/body2.py).

THE AIR KEY (D). Hold the key: Boop breathes in and puffs up into a balloon. Release the key: he
blows the air out and goes flat for a moment (a pancake). Then he breathes back to his own size.

The cost and the limits. They make the air a choice, not a setting:
- His lung (0 to 1) holds a full puff for LUNG_S. A puff uses the lung. When the lung is empty, he
  blows the air out himself. The lung fills again in LUNG_REFILL_S. It does not fill while he puffs
  or while he is flat.
- A puff is slow (PUFF_RATE): he grows in about half a second. A blow-out is fast (BLOW_RATE).
- The pancake comes only from a blow-out: to go flat, he first puffs. A short puff gives a shallow
  pancake (FLAT_MIN_SHARE of the full depth), a full puff gives the full pancake.

The meaning of each air state (the stages can use them: docs/worklog/opus-body-2.md):
- Balloon (air above 1, up to PUFF_AIR). He is light: at the full puff the lift is BUOY_G of
  gravity, so he falls slowly and floats. The air holds him back (BALLOON_DRAG, a balloon is slow).
  The gas behind his taut skin gives a hit back: he bounces off a wall or the floor.
- His own size (air 1, no act). The body of before, bit for bit.
- Pancake (air below 1, down to FLAT_AIR). He is flat, low and limp (server/body2.py goal_matrix
  and limp_mul). He slides (FLAT_FRICTION of the material's grip), and a hit stops in him (a
  splat, no bounce).

THE GAS SPRING. The firmness of his body is air^2 times the tension of his muscles (the stiffness of
the act that he holds: 1.8 braced, 0.7 curled, 1 with no act; server/range_acts.py STIFF). A taut
skin over squeezed gas gives the hit back. A slack skin lets the gas move away from the hit, and
the hit stops in him. Firmness 1 is the material's own bounce (the restitution of before, bit for
bit). Above 1 the bounce rises to TAUT_E at TAUT_FIRM (the full puff). Below 1 it falls to no
bounce at LIMP_FIRM (the full pancake).

IN FLIGHT ON THE RANGE AND ON THE FAR FIELD. The same key and the same lung. Each new body at the
launcher has a full lung and his own size (server/range_world.py _fresh_body). The balloon's lift
is the same. Its drag is the Range's own air on his bigger skin (server/range_world.py air_forces),
not BALLOON_DRAG: the air of the Range moves with the wind. On the Far Field's bands
(server/range_far.py ground) the gas spring sets the band's spring back, a pancake slides (grip),
and a pancake skims the pond as a spread body does (flat_share).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from . import body2 as b2m

# The air of a full puff and of a full pancake (Body 2's air: the target volume over the rest volume)
PUFF_AIR = 1.8
FLAT_AIR = 0.45
# How long a blow-out keeps him flat (s), and the depth of the pancake after the smallest puff
FLAT_S = 0.7
FLAT_MIN_SHARE = 0.35
# The rate of the air to its goal (1/s): a puff, a blow-out, and the breath back to his own size
PUFF_RATE = 3.5
BLOW_RATE = 10.0
BACK_RATE = b2m.AIR_RATE
# The lung: a full puff for LUNG_S, and an empty lung fills again in LUNG_REFILL_S
LUNG_S = 2.5
LUNG_REFILL_S = 3.0
# The balloon: the lift at the full puff (a part of gravity) and the drag of the air (1/s)
BUOY_G = 0.7
BALLOON_DRAG = 0.9
# The pancake: his grip on a surface at the full pancake (a part of the material's own)
FLAT_FRICTION = 0.1
# A blow-out flattens him onto the floor with his own shape (his centre drops at about 1.7 m/s).
# That is no hit: from the blow-out until he is back to his own size (SLUMP_END_AIR), while his
# centre moves slower than SLUMP_SPEED_MS, the floor reports SLUMP_REPORT of that impulse to the
# page (a soft flop, no slam and no daze). The physics is the same.
SLUMP_SPEED_MS = 2.5
SLUMP_END_AIR = 0.97
SLUMP_REPORT = 0.4
# The gas spring: the bounce at the full puff, and the firmness of the full puff and of the full pancake
TAUT_E = 1.0
TAUT_FIRM = PUFF_AIR * PUFF_AIR
LIMP_FIRM = FLAT_AIR * FLAT_AIR


@dataclass
class AirPlay:
    """The air key of one Boop: the key, his lung and his blow-out."""

    want: bool = False  # the key is down
    lung: float = 1.0  # 0..1
    puffing: bool = False
    flat_t: float = 0.0  # the time left of the pancake (s)
    flat_air: float = FLAT_AIR  # the air of this pancake
    slump: bool = False  # from a blow-out until he is back to his own size

    def to_json(self) -> dict[str, Any]:
        return {"want": self.want, "lung": round(self.lung, 3), "puffing": self.puffing, "flat": self.flat_t > 0.0}


def press(ap: AirPlay, on: bool) -> None:
    """The air key goes down (True) or up (False)."""
    ap.want = bool(on)


def _blow_out(ap: AirPlay, st: b2m.Body2State) -> None:
    """He lets the air out: the pancake is as deep as the puff was big."""
    ap.puffing = False
    ap.want = False  # a new puff needs a new press of the key
    share = min(1.0, max(FLAT_MIN_SHARE, (st.air - 1.0) / (PUFF_AIR - 1.0)))
    ap.flat_air = 1.0 - (1.0 - FLAT_AIR) * share
    ap.flat_t = FLAT_S
    ap.slump = True


def step(ap: AirPlay, st: b2m.Body2State, dt: float, base_air: float) -> None:
    """Once per substep, before Body 2's pass: sets the goal and the rate of his air.
    ``base_air``: his air with no key (the settings' air, 1 by default)."""
    if ap.want and ap.lung > 0.0 and ap.flat_t <= 0.0:
        ap.puffing = True
        ap.slump = False
        ap.lung = max(0.0, ap.lung - dt / LUNG_S)
        st.air_goal = max(base_air, PUFF_AIR)
        st.air_rate = PUFF_RATE
        if ap.lung <= 0.0:
            _blow_out(ap, st)
    elif ap.puffing:
        _blow_out(ap, st)
    if ap.flat_t > 0.0:
        ap.flat_t = max(0.0, ap.flat_t - dt)
        st.air_goal = min(base_air, ap.flat_air)
        st.air_rate = BLOW_RATE
    elif not ap.puffing:
        if ap.slump and st.air >= min(base_air, SLUMP_END_AIR):
            ap.slump = False
        if st.air_goal != base_air:
            st.air_goal = base_air
            st.air_rate = BACK_RATE
        ap.lung = min(1.0, ap.lung + dt / LUNG_REFILL_S)


def slumping(ap: AirPlay, core_speed: float) -> bool:
    """True from a blow-out until he is back to his own size, while his centre moves slowly (his own
    slump, not a hit)."""
    return ap.slump and core_speed < SLUMP_SPEED_MS


def firmness(st: b2m.Body2State, tension: float) -> float:
    """Sets and returns his firmness now: air^2 times the tension of his muscles."""
    a = float(st.air)
    st.firm = a * a * float(tension)
    return st.firm


def bounce(e0: float, st: b2m.Body2State | None) -> float:
    """The restitution of a contact with the material's own ``e0``, for his firmness now."""
    if st is None:
        return e0
    f = st.firm
    if f == 1.0:
        return e0
    if f > 1.0:
        top = max(e0, TAUT_E)
        return e0 + (top - e0) * min(1.0, (f - 1.0) / (TAUT_FIRM - 1.0))
    return e0 * max(0.0, (f - LIMP_FIRM) / (1.0 - LIMP_FIRM))


def flat_share(st: b2m.Body2State | None) -> float:
    """How flat he is: 0 at his own size or puffed, 1 at the full pancake."""
    if st is None or st.air >= 1.0:
        return 0.0
    return min(1.0, (1.0 - st.air) / (1.0 - FLAT_AIR))


def grip(fric: float, st: b2m.Body2State | None) -> float:
    """The friction of a contact with the material's own ``fric``: a flat Boop slides."""
    flat = flat_share(st)
    if flat <= 0.0:
        return fric
    return fric * (1.0 - (1.0 - FLAT_FRICTION) * flat)


def contact_params(params: dict[str, Any], st: b2m.Body2State | None) -> dict[str, Any]:
    """The material's contact numbers for his air and his firmness now (the same dict at firmness 1
    and air 1: the numbers of before)."""
    if st is None or (st.firm == 1.0 and st.air >= 1.0):
        return params
    out = dict(params)
    out["restitution"] = bounce(float(params["restitution"]), st)
    out["friction"] = grip(float(params["friction"]), st)
    # The material's own numbers: a surface with a model of its own (the Far Field's bands) sets
    # the gas spring on its own answer (server/range_far.py ground)
    out["own_restitution"] = float(params.get("own_restitution", params["restitution"]))
    out["own_friction"] = float(params.get("own_friction", params["friction"]))
    return out


def lift(st: b2m.Body2State, vel: np.ndarray, grav: np.ndarray, vert_mass: np.ndarray, total_mass: float,
         dt: float, drag: bool = True) -> None:
    """Once per substep after gravity: a puffed Boop is light (BUOY_G) and the air holds him back
    (BALLOON_DRAG on the speed of his centre). ``drag`` False: a world with an air model of its own
    (the Range) gives the drag."""
    k = (st.air - 1.0) / (PUFF_AIR - 1.0)
    if k <= 0.0:
        return
    k = min(1.0, k)
    if not drag:
        vel += (-grav * np.float32(BUOY_G * k * dt)).astype(vel.dtype)[None, :]
        return
    v_c = (vert_mass @ vel) / np.float32(total_mass)
    dv = -grav * np.float32(BUOY_G * k * dt) - v_c * np.float32(min(1.0, BALLOON_DRAG * k * dt))
    vel += dv.astype(vel.dtype)[None, :]
