"""His machine on his track (server/machine.py): the rules of machine-2 that need no flight.

The platforms and the pieces on them, the trace of a run and its first landing, the sign of a
machine, the full track, and the pay by distance. The flights themselves are in the scratch tools
of docs/worklog/machine-2.md.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server import machine as mc  # noqa: E402


def _machine(**steps: int) -> mc.Machine:
    m = mc.Machine()
    m.steps = {"kicker": 2, "spring": 2, "deck": 2, **steps}
    m.track = 2
    return m


def test_a_ground_piece_stands_on_the_floor_or_on_a_platform() -> None:
    m = _machine()
    assert m.place("kicker", 30.0, 3.0) is None  # up high with nothing under it
    assert m.place("deck", 30.0, mc.DECK_MIN_H - 0.5) is None  # a platform too low to pass under
    deck = m.place("deck", 30.0, 4.0)
    assert deck is not None and deck.h == 4.0
    k = m.place("kicker", 31.0, 4.0)
    assert k is not None and k.h == 4.0
    assert m.place("spring", 30.0 + mc.DECK_HALF_M + 2.0, 4.0) is None  # past the platform's end
    s = m.place("spring", 40.0, 0.0)
    assert s is not None and s.h == 0.0
    assert [q.pid for q in m.riders(deck)] == [k.pid]


def test_a_platform_takes_its_pieces_along_and_back_to_the_box() -> None:
    m = _machine()
    deck = m.place("deck", 30.0, 4.0)
    k = m.place("kicker", 31.0, 4.0)
    assert m.move(deck.pid, 50.0, 6.0) is not None
    assert (k.x, k.h) == (51.0, 6.0)
    # A move that would not fit changes nothing
    other = m.place("deck", 30.0, 4.0)
    assert m.move(other.pid, 50.5, 6.5) is None and (other.x, other.h) == (30.0, 4.0)
    assert m.take(deck.pid)
    assert [q.pid for q in m.pieces] == [other.pid]  # the kicker went back with its platform


def test_a_piece_up_high_with_no_platform_goes_back_at_a_trim() -> None:
    m = _machine()
    deck = m.place("deck", 30.0, 4.0)
    m.place("kicker", 31.0, 4.0)
    m.pieces = [q for q in m.pieces if q.pid != deck.pid]  # (an old save with no platform)
    assert m.trim() and m.pieces == []


def test_the_sign_of_a_machine_changes_with_each_change() -> None:
    m = _machine()
    s0 = m.sig()
    k = m.place("kicker", 20.0)
    s1 = m.sig()
    assert s1 != s0
    m.move(k.pid, 21.0)
    assert m.sig() != s1
    m.move(k.pid, 20.0)
    assert m.sig() == s1  # the same machine: the same sign
    mk = m.strength("kicker")
    while m.strength("kicker") == mk:
        m.buy(mc.Machine.shop_key("kicker"))  # (a step gives one more kicker or a stronger one)
    assert m.sig() != s1  # a stronger kicker is another machine


def test_the_trace_keeps_the_flight_and_its_first_landing_on_a_platform() -> None:
    m = _machine()
    m.place("deck", 30.0, 4.0)
    run = mc.MachineRun()
    run.start(m, True)
    dt = 1.0 / 60.0
    vx, vy, d, h = 17.0, 10.0, 0.0, 1.0  # (he comes down at 4 m over the platform's middle)
    while h > 0.0:
        run.tick(d, h, vx, vy, dt, True, False)
        d += vx * dt
        vy -= 9.81 * dt
        h += vy * dt
        if 26.0 < d < 34.0 and h < 4.0 and vy < 0.0:
            h = 4.0  # (he stands on the platform)
            vy = 0.0
            vx *= 0.9
            if vx < 1.0:
                break
    run.stop()
    t = run.last_trace
    assert t is not None and len(t["pts"]) > 20 and t["sig"] == m.sig()
    assert 26.0 < t["land"] < 34.0 and t["land_h"] == 4.0  # on the platform, not on the floor under it
    assert t["end"] == t["pts"][-1][0] or t["end"] >= t["land"]


def test_the_track_is_full_when_he_flies_past_three_quarters_of_it() -> None:
    m = _machine()
    L = m.length()
    assert not m.full(0.7 * L) and m.full(0.8 * L)
    offers = m.next_buys(10000.0, 50.0, n=2, dist_m=0.8 * L)
    assert offers[0]["key"] == mc.TRACK_KEY  # more track first
    cheap = m.next_buys(10000.0, 50.0, n=2, dist_m=0.1 * L)
    assert [o["price"] for o in cheap] == sorted(o["price"] for o in cheap)
    m.track = len(mc.TRACK_STEPS) - 1
    assert not m.full(10.0 * m.length())  # no more track for sale


def test_the_pay_grows_with_each_metre_and_far_metres_pay_less() -> None:
    ds = [10.0, 32.0, 100.0, 500.0, 3000.0]
    pays = [mc.distance_pay(d) for d in ds]
    assert pays == sorted(pays)
    per_m = [p / d for p, d in zip(pays, ds)]
    assert per_m == sorted(per_m, reverse=True)
    assert mc.distance_pay(100.0, 20.0) > mc.distance_pay(100.0)  # air time pays a little
    assert math.isclose(mc.distance_pay(100.0, 1e6), mc.distance_pay(100.0, mc.PAY_AIR_MAX_S))


def test_each_new_piece_is_in_the_order_the_shop_and_the_acts() -> None:
    for key in ("deck", "pump", "press", "wobbler", "tube"):
        assert key in mc.PIECES and key in mc.PIECE_ORDER and key in mc.ACT_KINDS and key in mc.STEPS
    assert set(mc.STRANGE) >= {"pump", "press", "wobbler", "tube"}
    # The act kinds keep their wire numbers: new kinds come at the end only
    assert mc.ACT_KINDS[:12] == ("", "kicker", "spring", "ramp", "fan", "tramp", "balloons", "rocket", "cannon", "rollers", "stretcher", "whirler")
