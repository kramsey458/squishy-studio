"""The play room's limits: no felt caps, one safety limit (docs/MVP.md).

The owner (2026-12-07): "no caps on ball/throwing etc it feels lame i want the
absurdity to be felt and experienced", and "for the rest of the tools in
general defy the limits the absurdity is the fun".

So no tool of the play room has a ceiling that a player can reach in normal
play. A long slingshot pull or a fast swipe goes far past 30 m/s. One internal
safety limit stays, very high, so that a number never becomes NaN. Its value
comes from a measurement of the CPU stand-in (tests/server/measure_absurd.py).

Pure module. No I/O.
"""
from __future__ import annotations

import math

# The one internal safety limit on any speed in the room (props, Boop's
# vertices, the hand, the bat), m/s. Measured: see SAFETY_NOTE.
SAFETY_SPEED_MS: float = 400.0
SAFETY_NOTE = (
    "measured with tests/server/measure_absurd.py: each prop and Boop at 30 to 400 m/s "
    "in the 4 materials keep their shape and come back; the first breaks are at 1000 m/s "
    "(a crate tunnels, Gummy stays out of shape for 5.8 s) and Boop leaves the room at 2000 m/s"
)

# Past this speed a throw is "absurd": the aim arrow shows the danger. It is
# the full-pull speed of before (the old cap of the bowling ball).
SANE_SPEED_MS: float = 32.0

# A rip-out of a nail and the stretch before it: the safety limit of the
# stretch, m (the room is 2.4 m wide, so this is never reached in play).
SAFETY_STRETCH_M: float = 6.0

# A Hand yank away from a nail: the nail rips at this many times the pull of
# before. The room stops Boop before a long stretch in a narrow room, so the
# hold grows with the room's width (measured, tests/server/measure_nail_stretch.py):
# - 1.3 m (the phone room): the old hold (1.0) rips when the cord between the
#   nail and the skin is about 0.33 m long. The room stops Boop at a cord of
#   0.36 m: with a hold of 3, no yank at 1.5 to 30 m/s rips (load 0.40 to 0.49).
# - 2.4 m (the default room): with a hold of 2, a yank at 6 to 30 m/s rips at a
#   cord of 0.48 to 0.57 m. A slow 3 m/s pull stretches Boop to the wall and
#   holds. With a hold of 2.5, no yank rips.
# The cord has no cap of its own any more (was 0.14 m of slip): at the rip it
# is 0.16 * (gain - 0.15) m of slip, plus the stretch of the skin.
NAIL_STRETCH_GAIN: float = 2.0  # at NAIL_STRETCH_WIDE_M
NAIL_STRETCH_NARROW_M: float = 1.3  # the room width with the old hold (1.0)
NAIL_STRETCH_WIDE_M: float = 2.4


def nail_stretch_gain(room_width_m: float) -> float:
    """The nail's hold under a Hand yank, as a multiple of the old hold, for this room width."""
    w = max(NAIL_STRETCH_NARROW_M, float(room_width_m)) if math.isfinite(float(room_width_m)) else NAIL_STRETCH_WIDE_M
    k = (NAIL_STRETCH_GAIN - 1.0) / (NAIL_STRETCH_WIDE_M - NAIL_STRETCH_NARROW_M)
    return 1.0 + (w - NAIL_STRETCH_NARROW_M) * k


def nail_rip_cord_m(gain: float = NAIL_STRETCH_GAIN) -> float:
    """The length of the cord between a nail and the skin at the rip, m."""
    return min(SAFETY_STRETCH_M, 0.16 * (float(gain) - 0.15))


# The speed at which Boop's shape may change, per vertex, relative to the
# body's mean velocity, m/s. It is the old vertex cap (1.4 x 15 m/s). The body
# as a whole has no cap but the safety limit. This one stays because the
# stand-in breaks without it: a 400 m/s bowling ball threw single vertices
# across the room (skin edges 207 times their rest length for one frame,
# measured with tests/server/measure_absurd.py).
BODY_SHAPE_SPEED_MS: float = 21.0

# The most of Boop's mean velocity that the shape clamp may take away in one
# substep of a hit, m/s. The old vertex cap lost the momentum of the fast
# vertices. Measured (the clamp's change of the mean velocity in one substep):
# a sane hit (a prop at 30 to 32 m/s, the 4 materials) 0.05 to 0.21, a crate at
# 60 m/s 0.5, a prop at 120 to 400 m/s 1.4 to 6.8. So a sane hit keeps the old
# loss (tests/server/test_recovery.py), and an absurd hit gives the rest back to
# the whole body: Boop flies clear and is not crushed in a wall by the prop.
BODY_SHAPE_LOSS_MS: float = 0.3

# The spin of Boop's whole body that the damping keeps, rad/s (was 14 rad/s, a
# felt cap: a faster spin was damped away like a wobble). The shape speed
# above holds a spin of a 0.4 m body below about 100 rad/s anyway.
BODY_SPIN_SAFETY_RADS: float = 100.0


def clamp_speed(speed: float, limit: float = SAFETY_SPEED_MS) -> float:
    """A finite speed no larger than the safety limit (NaN and inf give 0 and the limit)."""
    s = float(speed)
    if math.isnan(s) or s <= 0.0:
        return 0.0
    return min(s, float(limit))


def boost_past_sane(speed: float, sane: float, gain: float) -> float:
    """A hand speed with no ceiling: unchanged up to ``sane``, then it grows fast.

    Past ``sane`` the excess grows quadratically: ``sane + x * (1 + x / gain)``
    with ``x = speed - sane``. A fast swipe so goes far past the old caps
    (with sane 12 and gain 4: 20 m/s gives 36, 30 gives 111, 40 gives 236),
    and a slow hand is as before. The result never passes the safety limit.
    """
    s = clamp_speed(speed, math.inf)
    if s <= sane:
        return s
    x = s - sane
    return clamp_speed(sane + x * (1.0 + x / max(1e-6, gain)))
