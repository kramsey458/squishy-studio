"""Boop acts (server/range_acts.py): the poses, the held ball's pop, its energy rule, the brace's
dead stop and smash, the folded-limb rule, the play room and the Wall Kick stage. The numbers come from tests/server/range_acts_proof.py."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import range_acts_proof as proof  # noqa: E402

from server import range_acts as ract  # noqa: E402
from server import range_flight as rf  # noqa: E402
from server.toy_backend import ToyBackend  # noqa: E402

DT = 1.0 / 300.0
TICK = 1.0 / 60.0


def _nob(*_a: Any, **_k: Any) -> None:
    return None


def _held(acts: ract.Acts, name: str, ticks: int = 40) -> None:
    acts.set(name, True)
    for _ in range(ticks):
        acts.feel(0.0, TICK)
        acts.tick(TICK, True, False)


# ---- the acts' own logic (no solver) ---------------------------------------------------------


def test_one_pose_at_a_time_and_an_unknown_act_is_refused() -> None:
    a = ract.Acts()
    assert a.idle and not a.wanted
    assert not a.set("kick", True)
    assert a.set("curl", True) and a.set("brace", True)
    assert a.targets(False) == {"curl": 0.0, "brace": 1.0}  # the brace wins over the curl
    assert a.targets(True) == {"curl": 0.0, "brace": 0.0}  # the spread wins over both
    a.set("brace", False)
    assert a.targets(False) == {"curl": 1.0, "brace": 0.0}
    _held(a, "curl")
    assert a.level["curl"] > 0.99 and not a.idle
    assert a.stiff() < 1.0 and a.hold() == 0.0
    a.clear()
    assert a.idle and not a.wanted


def test_a_held_ball_pops_at_the_end_of_a_stop_with_no_release() -> None:
    a = ract.Acts()
    _held(a, "curl")
    assert a.ball and a.pop_t == 0.0 and a.wanted
    for push in (0.02, 1.2, 9.0):  # free air, the first touch, the stop
        a.feel(push, TICK)
        a.tick(TICK, True, False)
        assert a.pop_t == 0.0 and a.pops == 0
    a.feel(0.8, TICK)  # the stop is over: less than PUSH_PAST of its largest push
    assert a.pops == 1 and a.pop_t == ract.POP_S + ract.POP_FADE_S and not a.ball
    assert a.stiff() == ract.POP_STIFF and a.hold() == ract.POP_HOLD
    assert a.targets(False)["curl"] == 0.0  # in the pop the ball is open
    # His centre turns away from the surface: that is the end of a stop too
    b = ract.Acts()
    _held(b, "curl")
    b.feel(9.0, TICK, np.array([-9.0, 0.0, 0.0]), np.array([5.0, 0.0, 0.0]))
    assert b.pops == 0
    b.feel(8.0, TICK, np.array([-8.0, 0.0, 0.0]), np.array([-3.0, 0.0, 0.0]))
    assert b.pops == 1


def test_no_hit_or_a_tap_or_a_key_that_is_up_gives_no_pop() -> None:
    a = ract.Acts()
    _held(a, "curl")
    for _ in range(40):  # free air
        a.feel(0.1, TICK)
        a.tick(TICK, True, False)
    assert a.pops == 0 and a.ball
    b = ract.Acts()
    b.set("curl", True)
    b.tick(TICK, True, False)  # one tick: the level is less than POP_FROM
    assert not b.ball
    c = ract.Acts()
    _held(c, "curl")
    c.set("curl", False)  # he lets go before the surface: no pop there
    for push in (9.0, 0.8):
        c.feel(push, TICK)
        c.tick(TICK, True, False)
    assert c.pops == 0 and not c.ball


def test_the_ball_pops_again_at_the_next_surface_and_not_two_times_at_one() -> None:
    a = ract.Acts()
    _held(a, "curl")
    for push in (9.0, 0.8):
        a.feel(push, TICK)
        a.tick(TICK, True, False)
    assert a.pops == 1
    for push in (6.0, 0.5):  # the same surface, in the pop: no new pop
        a.feel(push, TICK)
        a.tick(TICK, True, False)
    assert a.pops == 1
    for _ in range(int(round((ract.POP_S + ract.POP_FADE_S + ract.POP_GAP_S) / TICK)) + 30):  # he curls again
        a.feel(0.0, TICK)
        a.tick(TICK, True, False)
    assert a.ball
    for push in (7.0, 0.5):
        a.feel(push, TICK)
        a.tick(TICK, True, False)
    assert a.pops == 2


def test_a_brace_does_not_pop_and_does_not_come_back_and_his_hit_counts_more() -> None:
    a = ract.Acts()
    assert a.smash() == 1.0
    _held(a, "brace")
    assert not a.ball and abs(a.smash() - ract.BRACE_SMASH) < 0.01
    assert a.feel(9.0, TICK, np.array([-9.0, 0.0, 0.0]), np.array([4.0, 0.0, 0.0])) is None  # he still moves in
    dead = a.feel(7.0, TICK, np.array([-7.0, 0.0, 0.0]), np.array([-3.0, 0.5, 0.0]))
    assert dead is not None and a.pops == 0
    # He keeps BRACE_BACK of his speed away from the surface. His speed along it stays.
    after = np.array([-3.0, 0.5, 0.0]) + dead
    assert abs(after[0] + 3.0 * ract.BRACE_BACK) < 0.05 and abs(after[1] - 0.5) < 1e-6
    # A ball gets no such stop
    b = ract.Acts()
    _held(b, "curl")
    assert b.feel(9.0, TICK, np.array([-9.0, 0.0, 0.0]), np.array([-3.0, 0.0, 0.0])) is None


def test_a_held_pose_soaks_the_hit_and_only_a_pop_gives_the_store_back() -> None:
    a = ract.Acts()
    _held(a, "brace")
    assert a.govern(-3000.0, DT, 60.0) == 1.0  # the squash puts work into the hold
    stored = a.store_j
    assert 0.0 < stored <= 3000.0 * DT * ract.STORE_RETURN
    f = a.govern(3000.0, DT, 60.0)  # the key is down: the hold gives only the pose's own small power
    assert abs(f - 60.0 / 3000.0) < 1e-9 and a.store_j <= stored
    a.pop_t = ract.POP_S
    before = a.store_j
    f = a.govern(1200.0, DT, 60.0)  # the pop: the store pays the rest
    assert f == 1.0 and a.store_j < before
    a.store_j = 0.0
    assert a.govern(1200.0, DT, 60.0) == 60.0 / 1200.0  # an empty store: no energy from nothing
    a.pop_j = 0.0
    a.charge(1e6)
    assert a.store_j == ract.POP_MAX_J  # one pop adds the energy of its deepest squash, with a top
    a.charge(1e6)
    assert a.store_j == ract.POP_MAX_J


def test_the_page_gets_the_state_of_the_acts_while_one_is_live_and_a_short_time_after() -> None:
    a = ract.Acts()
    a.echo(TICK)
    assert a.echo_t == 0.0  # no act: the snapshot carries nothing
    _held(a, "curl")
    a.echo(TICK)
    d = ract.unpack_ext(a.pack())
    assert len(a.pack()) == 8 and a.echo_t == ract.ECHO_S
    assert d["curl"] == 1.0 and d["brace"] == 0.0 and d["keys"] == {"curl": True, "brace": False}
    assert d["ball"] and d["pops"] == 0 and d["pop"] == 0.0  # the ball is ready: the next surface pops
    for push in (9.0, 0.8):
        a.feel(push, TICK)
    a.store_j = 0.5 * ract.SHOW_FULL_J
    d = ract.unpack_ext(a.pack())
    assert d["pops"] == 1 and d["pop"] == 1.0 and not d["ball"] and abs(d["store"] - 0.5) < 0.01
    a.set("curl", False)
    for _ in range(200):  # the pop ends, he opens, the echo ends
        a.tick(TICK, True, False)
        a.echo(TICK)
    assert a.idle and a.echo_t == 0.0


def test_a_folded_limb_passes_its_hit_to_the_part_behind_it() -> None:
    j = np.zeros((7, 3))
    j[3] = (4.0, 0.0, 0.0)  # arm_l
    j[6] = (0.0, 6.0, 0.0)  # leg_r
    out = ract.fold_back(j, 0.5)
    assert np.allclose(out[3], (2.0, 0, 0)) and np.allclose(out[1], (2.0, 0, 0))
    assert np.allclose(out[6], (0, 3.0, 0)) and np.allclose(out[2], (0, 3.0, 0))
    assert np.allclose(out.sum(axis=0), j.sum(axis=0))  # the whole hit stays the same


# ---- the body in the solver -------------------------------------------------------------------


class _Room:
    """The play room (the Range off)."""

    def __init__(self) -> None:
        self.tb = ToyBackend(repo_root=REPO_ROOT, seed=7)
        self.tb.initialize(_nob)
        self.frame = 0
        self.cmd("set_preset", {"preset": 1})
        self.step(20)

    def cmd(self, name: str, args: dict[str, Any] | None = None) -> Any:
        return self.tb.apply_command(name, args or {}, frame=self.frame, busy_cb=_nob)

    def step(self, n: int = 1) -> None:
        for _ in range(n):
            self.tb.step(5, DT, self.frame, self.frame * TICK, busy_cb=_nob)
            self.frame += 1

    @property
    def body(self) -> Any:
        return self.tb._bodies[0]

    def size(self) -> float:
        p = self.body.pos
        return float((p.max(axis=0) - p.min(axis=0)).max())

    def drop(self, act: str, speed: float = 5.0) -> float:
        """A drop on the floor at ``speed`` with the key held. Returns his largest speed up after the hit (m/s)."""
        rw = self.tb._range
        if act:
            assert self.cmd("range_act", {"act": act, "on": True}).ok
        self.step(20)
        b = self.body
        b.pos[:, 1] += 1.2
        b.vel[:] = 0.0
        b.vel[:, 1] = -speed
        rw.act_placed()
        hit = False
        best = -9.0
        for t in range(120):
            vy = float(b.vel[:, 1].mean())
            hit = hit or (t > 2 and vy > -0.5 * speed)
            if hit:
                best = max(best, vy)
            self.step(1)
        return best


def test_room_a_held_key_poses_him_with_the_range_off_and_the_body_is_as_before_with_no_key() -> None:
    r = _Room()
    rw = r.tb._range
    assert not rw.on and rw.act_body(r.body) is None
    open_size = r.size()
    out = r.cmd("range_act", {"act": "tense", "on": True})
    assert not out.ok and out.error == "no such act"
    assert r.cmd("range_act", {"act": "curl", "on": True}).ok
    r.step(30)
    assert rw.act_body(r.body) is not None
    assert r.size() < 0.8 * open_size  # a small ball
    assert r.cmd("range_act", {"act": "curl", "on": False}).ok
    r.step(150)
    assert rw.acts.idle and rw.act_body(r.body) is None
    assert r.size() > 0.9 * open_size  # he opens again


def test_room_a_held_ball_pops_up_off_the_floor_and_a_brace_lands_dead() -> None:
    ball = _Room().drop("curl")
    plain = _Room().drop("")
    brace = _Room().drop("brace")
    assert plain < 2.5 and brace < 0.8 * plain  # (measured 1.6 and 1.0 m/s)
    assert ball > 2.5 * plain  # (measured 5.1 m/s)
    # The same keys at the same ticks give the same result
    assert _Room().drop("curl") == ball


def test_room_the_snapshot_carries_the_acts_only_while_one_is_live() -> None:
    r = _Room()
    assert r.tb._range.acts.echo_t == 0.0
    assert r.cmd("range_act", {"act": "curl", "on": True}).ok
    r.step(30)
    assert r.tb._range.acts.echo_t == ract.ECHO_S
    assert ract.unpack_ext(r.tb._range.acts.pack())["curl"] > 0.9
    assert r.cmd("range_act", {"act": "curl", "on": False}).ok
    r.step(200)
    assert r.tb._range.acts.echo_t == 0.0


# ---- the Range: the same wall with each pose, and the Wall Kick --------------------------------


# The wall launch on Body 2: the middle helmet. Body 2's skin spreads a hit on his head (0.80 of the
# limit with the best helmet, where Body 1 had 1.19), so the brace's knock-out is one helmet lower.
WALL_KIT = {**proof.FULL_KIT, "helmet": 2}


@pytest.mark.body2_fit
def test_same_launch_at_one_wall_the_pose_decides_what_he_does_and_who_is_hurt() -> None:
    tuck = proof.flight("tuck", kit=WALL_KIT)
    curl = proof.flight("curl", kit=WALL_KIT)
    brace = proof.flight("brace", kit=WALL_KIT)
    spread = proof.flight("spread", kit=WALL_KIT)
    # A smaller ball (measured 0.43 m against 0.51 m). Body 2 keeps his volume: a ball of his volume
    # is 0.39 m, so the curl is near its limit (Body 1 lost volume: 0.27 m against 0.42 m)
    assert curl["size_m"] < 0.9 * tuck["size_m"]
    assert brace["lead_cos"] > 0.9  # his head leads (measured 0.98)
    assert spread["v_in"] < 0.9 * tuck["v_in"]  # the spread is the brake (measured 15.8 against 18.9 m/s)
    # The ball bounces: it pops at the wall with no release and comes back fast, with no hurt
    assert curl["pops"] >= 1 and curl["result"] == "weak"
    assert curl["back"] > 1.8 * tuck["back"]  # (measured 5.9 against 2.6 m/s)
    # The brace smashes: his hit on the wall counts more (range_acts.BRACE_SMASH), he does not come
    # back, and his head pays: 2.0 times the tuck's share, a knock-out with the middle helmet
    assert brace["force_n"] > 1.5 * tuck["force_n"]  # (measured 6565 against 3708 N)
    assert brace["force_n"] > 1.3 * curl["force_n"]  # (4305 N)
    assert brace["back"] < 0.6 * tuck["back"]  # (measured 1.1 m/s)
    assert brace["hit_share"]["head"] > 1.6 * tuck["hit_share"]["head"]
    assert (brace["result"], brace["part"]) == ("ko", "head")
    assert tuck["result"] == "weak" and spread["result"] == "weak"
    # No other pose is a multiplier on the wall's force (a soft body stops as a splat)
    assert max(tuck["force_n"], curl["force_n"]) < 1.2 * min(tuck["force_n"], curl["force_n"])


# ---- Body 2 in the room (server/body2.py) -----------------------------------------------------


def _wall_back_body2(act: str) -> tuple[float, int]:
    """A throw at 12 m/s into the room's wall with Body 2 on, Gummy, the key held: his speed back
    half a second after the throw (m/s) and the count of pops."""
    tb = ToyBackend(repo_root=REPO_ROOT, seed=3, body2=True)
    tb.initialize(_nob)
    tb.apply_command("set_preset", {"preset": 1}, frame=0, busy_cb=_nob)
    frame = 0

    def run(n: int) -> None:
        nonlocal frame
        for _ in range(n):
            frame += 1
            tb.step(5, DT, frame, frame * TICK, busy_cb=_nob)

    run(150)
    assert tb._bodies[0].b2 is not None
    if act:
        tb.apply_command("range_act", {"act": act, "on": True}, frame=0, busy_cb=_nob)
        run(30)
    tb.apply_command("test_place", {"pos": [0.4, 0.7, 0.0], "vel": [12.0, 0.0, 0.0]}, frame=0, busy_cb=_nob)
    m = tb._require_asset().vert_mass
    run(14)
    back = -float((m @ tb._bodies[0].vel)[0]) / float(m.sum())
    return back, int(tb._range.acts.pops)


def test_on_body2_in_the_room_a_ball_comes_back_faster_and_a_brace_drops_at_the_wall() -> None:
    """The room has Body 2. A held curl is a ball: it pops at the wall with no release and comes
    back faster than a body with no act (measured 4.2 against 3.6 m/s). A held brace does not come
    back (0.3 m/s)."""
    free, _ = _wall_back_body2("")
    brace, n_b = _wall_back_body2("brace")
    curl, n_c = _wall_back_body2("curl")
    assert n_b == 0 and n_c >= 1
    assert curl > 1.1 * free, (curl, free)
    assert brace < 0.4 * free, (brace, free)
