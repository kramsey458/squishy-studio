"""Boop acts (server/range_acts.py): the poses, the armed pop, its energy rule, the folded-limb
rule, the play room and the Wall Kick stage. The numbers come from tests/server/range_acts_proof.py."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import numpy as np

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


def test_the_release_arms_the_pop_and_the_end_of_a_stop_starts_it() -> None:
    a = ract.Acts()
    _held(a, "curl")
    a.set("curl", False)
    assert a.arm_t == ract.ARM_S and a.pop_t == 0.0 and a.wanted
    assert a.targets(False)["curl"] == 1.0  # he holds his pose while the pop waits
    for push in (0.02, 1.2, 9.0):  # free air, the first touch, the stop
        a.feel(push, TICK)
        a.tick(TICK, True, False)
        assert a.pop_t == 0.0 and a.pops == 0
    a.feel(0.8, TICK)  # the stop is over: less than PUSH_PAST of its largest push
    assert a.pops == 1 and a.arm_t == 0.0 and a.pop_t == ract.POP_S + ract.POP_FADE_S
    assert a.stiff() == ract.POP_STIFF and a.hold() == ract.POP_HOLD


def test_a_release_with_no_hit_or_a_tap_or_a_key_down_again_gives_no_pop() -> None:
    a = ract.Acts()
    _held(a, "brace")
    a.set("brace", False)
    for _ in range(int(round(ract.ARM_S / TICK)) + 3):  # ARM_S is over with no hit
        a.feel(0.1, TICK)
        a.tick(TICK, True, False)
    assert a.pops == 0 and a.arm_t == 0.0 and a.level["brace"] < 1.0
    b = ract.Acts()
    b.set("curl", True)
    b.tick(TICK, True, False)  # one tick: the level is less than POP_FROM
    b.set("curl", False)
    assert b.arm_t == 0.0
    c = ract.Acts()
    _held(c, "curl")
    c.set("curl", False)
    c.set("curl", True)
    assert c.arm_t == 0.0


def test_a_release_soon_after_the_stop_pops_at_once_and_a_late_release_does_not() -> None:
    a = ract.Acts()
    _held(a, "curl")
    a.feel(9.0, TICK)
    a.tick(TICK, True, False)
    a.feel(0.5, TICK)
    a.tick(TICK, True, False)
    a.set("curl", False)
    a.feel(0.2, TICK)
    assert a.pops == 1
    b = ract.Acts()
    _held(b, "curl")
    b.feel(9.0, TICK)
    for _ in range(6):  # PUSH_MEM_S is over
        b.feel(0.1, TICK)
        b.tick(TICK, True, False)
    b.set("curl", False)
    b.feel(0.1, TICK)
    assert b.pops == 0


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
    assert not d["armed"] and d["pops"] == 0 and d["pop"] == 0.0
    a.set("curl", False)
    assert ract.unpack_ext(a.pack())["armed"]
    for push in (9.0, 0.8):
        a.feel(push, TICK)
    a.store_j = 0.5 * ract.SHOW_FULL_J
    d = ract.unpack_ext(a.pack())
    assert d["pops"] == 1 and d["pop"] == 1.0 and not d["armed"] and abs(d["store"] - 0.5) < 0.01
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

    def drop(self, act: str, release: bool, speed: float = 5.0) -> float:
        """A drop on the floor at ``speed``. Returns his largest speed up after the hit (m/s)."""
        rw = self.tb._range
        if act:
            assert self.cmd("range_act", {"act": act, "on": True}).ok
        self.step(20)
        b = self.body
        b.pos[:, 1] += 1.2
        b.vel[:] = 0.0
        b.vel[:, 1] = -speed
        floor = float(self.tb._room_min[1])
        hit = False
        best = -9.0
        for t in range(120):
            vy = float(b.vel[:, 1].mean())
            y = float(b.pos[:, 1].mean()) - floor
            hit = hit or (t > 2 and vy > -0.5 * speed)
            if release and not hit and y < 0.6 and rw.acts.want[act]:
                self.cmd("range_act", {"act": act, "on": False})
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


def test_room_a_release_at_the_floor_pops_him_up_and_a_held_key_does_not() -> None:
    held = _Room().drop("curl", release=False)
    popped = _Room().drop("curl", release=True)
    plain = _Room().drop("", release=False)
    assert held < 2.5 and plain < 2.5  # (measured 1.5 and 1.9 m/s)
    assert popped > 2.0 * max(held, plain)  # (measured 7.4 m/s)
    # The same keys at the same ticks give the same result
    assert _Room().drop("curl", release=True) == popped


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


def test_same_launch_at_one_wall_the_pose_decides_who_is_hurt() -> None:
    tuck = proof.flight("tuck")
    curl = proof.flight("curl")
    brace = proof.flight("brace")
    spread = proof.flight("spread")
    assert curl["size_m"] < 0.75 * tuck["size_m"]  # a small ball (measured 0.27 m against 0.42 m)
    assert brace["lead_cos"] > 0.9  # his head leads (measured 0.99)
    assert spread["v_in"] < 0.9 * tuck["v_in"]  # the spread is the brake (measured 16.0 against 18.7 m/s)
    # The brace puts the hit on his head: about 3 times the tuck's share, a knock-out with the best helmet
    assert brace["hit_share"]["head"] > 2.0 * tuck["hit_share"]["head"]
    assert (brace["result"], brace["part"]) == ("ko", "head")
    assert tuck["result"] == "weak" and curl["result"] == "weak" and spread["result"] == "weak"
    # The wall's force stays near the same (a soft body stops as a splat): no pose is a hidden multiplier
    forces = [r["force_n"] for r in (tuck, curl, brace)]
    assert max(forces) < 1.15 * min(forces)
    # The pop: a release at the wall gives a harder push and a faster way back, and no hurt
    pop = proof.flight("curl", release=0, stop_tick=curl["stop_tick"])
    assert pop["pops"] == 1 and pop["result"] == "weak"
    assert pop["rebound"] > 1.5 * curl["rebound"]  # (measured 4.7 against 2.4 m/s)
    assert pop["force_n"] > 1.05 * curl["force_n"]  # (measured 4054 against 3658 N)


def test_wall_kick_is_the_first_pop_stage_and_only_the_pop_clears() -> None:
    row = rf.LONG_COURSES["wallkick"]
    # It lends its kit and pays a small prize (it was a training stage with no pay)
    assert row["free_kit"] and not row["no_pay"] and row["goal_card"] and 0.0 < row["pay"]["first"] <= 60.0
    kw: dict[str, Any] = {"course": "wallkick", "pull": 0.7, "ang_deg": 29.0, "wall_holds": False}
    held = proof.flight("curl", **kw)
    free = proof.flight("tuck", **kw)
    assert held["result"] == "weak" and free["result"] == "weak"
    assert held["force_n"] < 0.2 * rf.WALLKICK_NEED_N and free["force_n"] < 0.2 * rf.WALLKICK_NEED_N
    for off in (-5, 0):  # the release may come early: the pop waits for the stop
        r = proof.flight("curl", release=off, stop_tick=held["stop_tick"], **kw)
        assert r["result"] == "clear" and r["pops"] == 1, (off, r)
    late = proof.flight("curl", release=6, stop_tick=held["stop_tick"], **kw)
    assert late["result"] == "weak" and late["pops"] == 0


# ---- Body 2 in the room (server/body2.py) -----------------------------------------------------


def _wall_back_body2(act: str, release: bool = False) -> tuple[float, int]:
    """A throw at 12 m/s into the room's wall with Body 2 on, Gummy: his speed back (m/s) and the
    count of pops. ``release``: the key goes up at the throw, so the pop waits for the wall."""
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
    if release:
        tb.apply_command("range_act", {"act": act, "on": False}, frame=0, busy_cb=_nob)
    m = tb._require_asset().vert_mass
    back = 0.0
    for _ in range(36):
        run(1)
        back = max(back, -float((m @ tb._bodies[0].vel)[0]) / float(m.sum()))
    return back, int(tb._range.acts.pops)


def test_on_body2_a_brace_bounces_a_curl_soaks_and_the_pop_kicks() -> None:
    """The room has Body 2. A held brace is the hard pose: it comes back faster than a body with no
    act (DAMP_BODY2: measured 5.0 against 4.0 m/s). A held curl soaks the hit (2.7 m/s). The pop of
    each pose kicks him back (6.7 m/s)."""
    free, _ = _wall_back_body2("")
    brace, n_b = _wall_back_body2("brace")
    curl, n_c = _wall_back_body2("curl")
    assert n_b == 0 and n_c == 0
    assert brace > 1.15 * free, (brace, free)
    assert curl < 0.8 * free, (curl, free)
    for act in ("brace", "curl"):
        pop, n = _wall_back_body2(act, release=True)
        assert n == 1 and pop > 1.5 * free, (act, pop, free)
