"""The flight that the player steers: the pitch keys, the stall and the booster (docs/RANGE.md,
"The flight you steer").

Pure simulation module: no I/O, no clock, no randomness. ``server/range_world.py`` holds one
``Pilot`` and calls it from its hooks. ``server/range_flight.py`` reads the pitch in the glide's
reflex and gives back the stall.

THE PITCH (the arrow keys Up and Down, held). While he is spread, the keys tip his nose. The level
of the tip moves to the key at PITCH_RATE, so a short press tips him a little and a long press
tips him fully: the input is graded, and no key has a moment to hit. With no key he flies at the
best angle of his wing, as before.

- Nose down: his wing meets the air at a small angle or from above. He loses height and gains
  speed (a dive).
- Nose up: his wing meets the air at a steep angle. He trades speed for height (a climb).
- Past the stall angle of his wing the flow breaks. The lift falls, the drag grows, his nose drops
  and his arms flail. He must give the nose back, gain speed and try again. The stall is the
  wing's real answer at the angle of his real body to the real air (range_flight.py).

The keys are the arrows because the Brace is on S. An arrow key also spreads him when he owns the
Spread: the pitch is a move of the spread, and a key that tips nothing would confuse the player.

THE BOOSTER (F or the Right arrow, held). A rocket on his back burns while the key is down and
stops when it comes up. Its fuel is a store of seconds of burn. The push goes along his body, from
his hips to his head, so his pitch aims it: nose up, the burn lifts him into the wind. The booster
is a row of the kit (server/range_progress.py "booster"). On the Far Field it is on his back on
each flight. On a stage the Rocket toy is the booster: it takes its spots and has its own fuel
(server/toybox.py).

All numbers are design values (dv), tuned by flights of the compiled core
(docs/worklog/flight-1.md).
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from typing import Any

# ---------------------------------------------------------------------------
# Data. Change these, not the code.
# ---------------------------------------------------------------------------

# The pitch level goes to the key at this rate (1/s): full in 0.4 s, and back to none as fast
PITCH_RATE = 2.5
PITCH_BACK_RATE = 4.0
# Nose up: the reflex holds his wing at the angle of its most lift (ALPHA_UP_UNDER_DEG under its
# stall angle), and it holds his nose high. While the key is down the nose does not fall with his
# flight path (it sags only NOSE_SAG_DEG_S). So he climbs, his speed runs out, his path falls under
# his nose, and the wing stalls: the stall is the end of a climb held too long, not a key.
# Nose down: the wing meets the air at ALPHA_DOWN_DEG (no lift): he dives.
ALPHA_UP_UNDER_DEG = 1.5
NOSE_SAG_DEG_S = 12.0
NOSE_HOLD_FROM = 0.15  # the nose-up level from which the reflex holds his nose
KEY_TRIM_FULL = 0.5  # from this key level the membrane's angle is the held nose's in full
ALPHA_DOWN_DEG = -9.0
# On the Far Field the wind pins his arms over 46 m/s of air speed (server/range_far.py). A tip key
# sweeps them half open at any speed: a swept wing that can pull him out of a fast dive.
SWEPT_SHARE = 0.35
# The pitch of his body to the horizon that the reflex may hold (deg): with no key, and at a full key
PITCH_UP_MAX_DEG = 62.0
PITCH_DOWN_MIN_DEG = -72.0
# The stall: his nose drops by this share of the way to the flight path, and his arms flail
STALL_NOSE_DROP = 0.75
STALL_FLAIL_HZ = 5.5
STALL_FLAIL_M = 0.07  # the flail of a hand at a full stall (m, a goal offset of the cluster)
STALL_SHOW_RATE = 8.0  # 1/s: the shown stall follows the wing's stall this fast

# The Glide Suit's control (server/range_flight.py GLIDE_TIERS "control" and "stall"): the couple
# that his reflex may use, as a share of the bare body's, and his wing's stall angle (deg)

# The booster: (seconds of fuel, push in m/s^2 on his whole body) of each tier of the kit row
# "booster" (server/range_progress.py). Tier 0 is none.
BOOSTER_TIERS: tuple[tuple[float, float], ...] = (
    (0.0, 0.0),
    (2.0, 22.0),
    (3.5, 27.0),
    (6.0, 32.0),
)
BOOSTER_NAMES: tuple[str, ...] = ("No booster", "Pocket Rocket", "Twin Rocket", "Comet Rocket")
TRUNK_SHARE = 0.7  # most of the push is on his trunk: the arms and the legs trail
BURN_LOW_FUEL = 0.25  # under this share of the fuel the tank blinks on the page

# The page's SNAPSHOT extension (docs/PROTOCOL.md section 10.11): the pitch level (-127..127), the
# stall (0..255), the fuel share (0..255), flags (1: the booster burns, 2: he has a booster on his
# back, 4: the pitch key is down, 8: he is spread), the booster's tier, the wing's deploy
# (0..255), 0, 0.
EXT_RANGE_PILOT = 0x0105
_EXT_FMT = "<bBBBBBBB"
FLAG_BURN = 1
FLAG_BOOSTER = 2
FLAG_PITCH_KEY = 4
FLAG_SPREAD = 8


def booster_spec(tier: int) -> tuple[float, float]:
    """(fuel s, push m/s^2) of a booster tier."""
    i = max(0, min(len(BOOSTER_TIERS) - 1, int(tier)))
    return BOOSTER_TIERS[i]


@dataclass(slots=True)
class Pilot:
    """The player's flight input and its state in one run."""

    pitch_in: float = 0.0  # the key: -1 nose down, 0 none, +1 nose up
    pitch: float = 0.0  # the level now (-1..1), eased to the key
    stall: float = 0.0  # the stall now (0..1), as the page shows it
    stall_wing: float = 0.0  # the wing's stall in the last air tick (range_flight.py)
    flail_t: float = 0.0  # the phase clock of the flail (s)
    burn_on: bool = False  # the burn key is down
    deploy: float = 0.0  # the wing's deploy in the last air tick (0..1)
    nose_mem: float | None = None  # the nose's pitch that a held nose-up keeps (rad), or None
    alpha_now: float = 0.0  # the wing's angle to the air in the last air tick (deg; tools)
    intent_deg: float = 0.0  # the angle of his wing to his flight path that the held nose gives (deg)
    gamma_deg: float = 0.0  # his flight path to the horizon in the last tick (deg; tools)
    nose_tgt: float = 0.0  # the reflex's pitch of his nose in the last tick (deg; tools)
    nose_now: float = 0.0  # his nose's pitch to the horizon in the last tick (deg; tools)

    def reset(self) -> None:
        """A new run (or the end of one): the keys stay as they are, the levels go."""
        self.pitch = 0.0
        self.stall = 0.0
        self.stall_wing = 0.0
        self.flail_t = 0.0
        self.deploy = 0.0
        self.nose_mem = None

    def release(self) -> None:
        """The run ended: each key goes up."""
        self.pitch_in = 0.0
        self.burn_on = False
        self.reset()

    def set_pitch(self, v: float) -> float:
        v = float(v)
        if not math.isfinite(v):
            v = 0.0
        self.pitch_in = max(-1.0, min(1.0, v))
        return self.pitch_in

    def tick(self, dt: float, spread: float) -> None:
        """Once per tick: the level goes to the key (only while he is spread), the shown stall follows the wing."""
        goal = self.pitch_in if spread > 0.05 else 0.0
        rate = PITCH_RATE if (goal != 0.0 and abs(goal) >= abs(self.pitch) and goal * self.pitch >= 0.0) else PITCH_BACK_RATE
        step = rate * dt
        if self.pitch < goal:
            self.pitch = min(goal, self.pitch + step)
        elif self.pitch > goal:
            self.pitch = max(goal, self.pitch - step)
        k = 1.0 - math.exp(-STALL_SHOW_RATE * dt)
        tgt = self.stall_wing if spread > 0.05 else 0.0
        self.stall += (tgt - self.stall) * k
        if self.stall < 1e-3:
            self.stall = 0.0
        self.flail_t += dt

    def alpha_deg(self, trim_deg: float, stall_deg: float) -> float:
        """The angle of his wing to the air that the reflex holds now (deg): the most lift at a
        full nose up, none at a full nose down."""
        p = self.pitch
        if p >= 0.0:
            top = max(trim_deg, stall_deg - ALPHA_UP_UNDER_DEG)
            return trim_deg + p * (top - trim_deg)
        return trim_deg + (-p) * (ALPHA_DOWN_DEG - trim_deg)

    def hold_nose(self, pitch_tgt: float, dt: float) -> float:
        """A held nose-up keeps his nose high: the reflex's pitch (rad) is the highest of now and of
        the kept pitch, which sags NOSE_SAG_DEG_S. Without the key the memory goes."""
        if self.pitch < NOSE_HOLD_FROM:
            self.nose_mem = None
            return pitch_tgt
        if self.nose_mem is None:
            self.nose_mem = pitch_tgt
        else:
            self.nose_mem = max(self.nose_mem - math.radians(NOSE_SAG_DEG_S) * dt, pitch_tgt)
        k = min(1.0, (self.pitch - NOSE_HOLD_FROM) / (0.6 - NOSE_HOLD_FROM))
        return pitch_tgt + (max(pitch_tgt, self.nose_mem) - pitch_tgt) * k

    def nose_dropped(self, pitch_tgt: float) -> None:
        """The stall dropped his nose: the kept pitch drops with it."""
        if self.nose_mem is not None:
            self.nose_mem = min(self.nose_mem, pitch_tgt)

    def wing_alpha(self, measured: float) -> float:
        """The angle of his wing to the air (rad). With a pitch key his muscles trim the membrane to
        the nose that he holds against his real flight path (``intent_deg``), so the key acts at
        once. With no key it is the angle of his body, as before."""
        k = min(1.0, abs(self.pitch) / KEY_TRIM_FULL)
        if k <= 0.0:
            return measured
        return measured + (math.radians(self.intent_deg) - measured) * k

    def flail(self) -> float:
        """The flail of his hands now (m): a stall shows on his body."""
        if self.stall < 0.05:
            return 0.0
        return STALL_FLAIL_M * self.stall * math.sin(2.0 * math.pi * STALL_FLAIL_HZ * self.flail_t)

    def pack(self, fuel_share: float, burning: bool, booster: bool, tier: int, spread: float) -> bytes:
        u8 = lambda x: int(max(0.0, min(1.0, x)) * 255.0 + 0.5)  # noqa: E731
        flags = (FLAG_BURN if burning else 0) | (FLAG_BOOSTER if booster else 0)
        flags |= (FLAG_PITCH_KEY if self.pitch_in != 0.0 else 0) | (FLAG_SPREAD if spread > 0.3 else 0)
        return struct.pack(_EXT_FMT, int(round(max(-1.0, min(1.0, self.pitch)) * 127.0)), u8(self.stall), u8(fuel_share),
                           flags, max(0, min(255, int(tier))), u8(self.deploy), 0, 0)


def unpack_ext(payload: bytes) -> dict[str, Any]:
    """The payload of ``Pilot.pack`` as numbers (the tests and the tools)."""
    pitch, stall, fuel, flags, tier, deploy, _a, _b = struct.unpack(_EXT_FMT, payload[: struct.calcsize(_EXT_FMT)])
    return {"pitch": pitch / 127.0, "stall": stall / 255.0, "fuel": fuel / 255.0, "burn": bool(flags & FLAG_BURN),
            "booster": bool(flags & FLAG_BOOSTER), "pitch_key": bool(flags & FLAG_PITCH_KEY),
            "spread": bool(flags & FLAG_SPREAD), "tier": tier, "deploy": deploy / 255.0}


def pack_pilot_ext(payload: bytes) -> Any:
    """The pilot's SNAPSHOT extension (EXT_RANGE_PILOT)."""
    from .protocol import ExtensionSection

    return ExtensionSection(ext_id=EXT_RANGE_PILOT, payload=payload)


def hello_json() -> dict[str, Any]:
    """The flight's numbers for the page (HELLO.range.pilot)."""
    return {
        "ext_id": EXT_RANGE_PILOT,
        "booster": {"tiers": [list(t) for t in BOOSTER_TIERS], "names": list(BOOSTER_NAMES), "low": BURN_LOW_FUEL},
        "pitch_rate": PITCH_RATE,
    }
