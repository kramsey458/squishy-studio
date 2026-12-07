"""The player's size and strength in the play room, and throws that hit (docs/worklog/room-tune.md).

The owner (2026-12-07): "i want some ability to scale/control the size and magnitude of
forces for like fans. i now ball can control force but size would be nice. also aiming in a
3d space is hard sometimes and it misses boop when i would expect a collision".

These tests check that:

- each room piece takes a size, and a fan and a pad take a power, inside the safety limits;
- an old save (no size, no power) loads with both at 1, and a new save comes back whole;
- a larger fan blows farther and wider, a stronger fan and a stronger pad push harder;
- a thrown prop takes a size: its radius scales, its mass scales with the cube;
- the server moves a slingshot throw to where the aimed part of a moving Boop is, and
  leaves a throw at a still Boop as the client sent it;
- HELLO and SCENE carry what the client's aim line and handles need;
- a Range launch is the same as before this work (the Range does not change).
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import server.prop_throw as ptm  # noqa: E402
import server.room_build as rbm  # noqa: E402
from range_rig import StageRig  # noqa: E402
from server import range_levels as rl  # noqa: E402
from server.toy_backend import _PROP_DEFAULTS, PROP_DRAG, ToyBackend  # noqa: E402
from test_room_build import _backend, _com, _Run  # noqa: E402


def _room(width: float, height: float) -> _Run:
    """A stand-in in a room of this size (the builder's room may grow past the start room)."""
    r = _Run(_backend((2.4, 2.6)))
    if (width, height) != (2.4, 2.6):
        r.cmd("set_room", width=width, height=height)
    return r


def _piece(r: _Run, pid: int) -> dict[str, Any]:
    return next(p for p in r.tb._build.pieces_json() if p["id"] == pid)


# ---------------------------------------------------------------------------
# Size and power of a piece
# ---------------------------------------------------------------------------


def test_a_piece_takes_a_size_and_a_fan_and_a_pad_take_a_power() -> None:
    r = _Run(_backend())
    fan = r.cmd("place_piece", kind="fan", pos=[0.0, 0.1], size=2.5, power=12.0)["id"]
    pj = _piece(r, fan)
    assert pj["size"] == 2.5 and pj["power"] == 12.0
    pc = r.tb._build.pieces[fan]
    assert pc.r == pytest.approx(rbm.KINDS["fan"]["r"] * 2.5)
    assert pc.reach == pytest.approx(rbm.FAN_RANGE * 2.5) and pc.mouth_w == pytest.approx(rbm.FAN_MOUTH_W * 2.5)
    plank = r.cmd("place_piece", kind="plank", pos=[0.5, 0.8], length=0.7, size=3.0, power=50.0)["id"]
    pj = _piece(r, plank)
    assert pj["size"] == 3.0 and "power" not in pj, "a plank has no power"
    pc = r.tb._build.pieces[plank]
    assert pc.hl == pytest.approx(0.35), "the ends of a plank set its length at any size"
    assert pc.r == pytest.approx(rbm.KINDS["plank"]["r"] * 3.0), "the size sets its thickness"
    peg = r.cmd("place_piece", kind="peg", pos=[-0.5, 0.8], size=2.0)["id"]
    assert r.tb._build.pieces[peg].r == pytest.approx(rbm.KINDS["peg"]["r"] * 2.0)


def test_size_and_power_hold_inside_the_safety_limits_and_bad_values_fail() -> None:
    r = _Run(_backend())
    lo_f, hi_f = rbm.POWER_RANGE["fan"]
    lo_p, hi_p = rbm.POWER_RANGE["pad"]
    big = r.cmd("place_piece", kind="fan", pos=[0.0, 0.1], size=999.0, power=1e9)["id"]
    assert _piece(r, big)["size"] == rbm.SIZE_MAX and _piece(r, big)["power"] == hi_f
    small = r.cmd("place_piece", kind="pad", pos=[0.5, 0.05], size=1e-4, power=1e-6)["id"]
    assert _piece(r, small)["size"] == rbm.SIZE_MIN and _piece(r, small)["power"] == lo_p
    pad = r.cmd("place_piece", kind="pad", pos=[-0.5, 0.05], power=1e9)["id"]
    assert _piece(r, pad)["power"] == hi_p
    assert lo_f > 0.0 and hi_f >= 100.0, "a storm is far past the fan of before (no felt cap)"
    for bad in ({"size": float("nan")}, {"size": 0.0}, {"size": -2.0}, {"power": float("inf")}, {"power": -1.0},
                {"size": "big"}, {"power": [3]}):
        assert not r.try_cmd("place_piece", kind="fan", pos=[0.0, 0.5], **bad).ok, bad


def test_move_piece_changes_only_what_it_names() -> None:
    r = _Run(_backend())
    pid = r.cmd("place_piece", kind="fan", pos=[0.0, 0.1], angle=0.2, size=2.0, power=5.0)["id"]
    r.cmd("move_piece", id=pid, size=3.0)
    pj = _piece(r, pid)
    assert (pj["size"], pj["power"], pj["angle"]) == (3.0, 5.0, 0.2)
    r.cmd("move_piece", id=pid, power=40.0)
    pj = _piece(r, pid)
    assert (pj["size"], pj["power"]) == (3.0, 40.0)
    r.cmd("move_piece", id=pid, pos=[0.3, 0.1])
    pj = _piece(r, pid)
    assert (pj["size"], pj["power"]) == (3.0, 40.0), "a move keeps the size and the power"
    assert not r.try_cmd("move_piece", id=pid, size=float("nan")).ok
    assert _piece(r, pid)["size"] == 3.0, "a bad change does no harm"


def test_an_old_save_loads_with_size_and_power_one_and_a_new_save_comes_back_whole() -> None:
    old = {
        "room": {"width": 4.8, "height": 2.6},
        "pieces": [
            {"kind": "fan", "pos": [0.0, 0.1], "angle": 0.0, "length": 0.32},
            {"kind": "pad", "pos": [1.0, 0.05], "angle": 0.0, "length": 0.6},
            {"kind": "plank", "pos": [-1.0, 1.0], "angle": 0.3, "length": 1.0},
        ],
    }
    a = _Run(_backend())
    assert a.cmd("restore_build", **old)["placed"] == 3
    for p in a.tb._build.pieces_json():
        assert p["size"] == 1.0 and p.get("power", 1.0) == 1.0, p
    a.cmd("place_piece", kind="fan", pos=[1.8, 0.1], size=4.0, power=80.0)
    a.cmd("place_piece", kind="pad", pos=[-1.8, 0.05], size=0.5, power=3.0)
    keys = ("kind", "pos", "angle", "length", "size", "power")
    saved = json.loads(json.dumps({
        "room": {"width": 4.8, "height": 2.6},
        "pieces": [{k: p[k] for k in keys if k in p} for p in a.tb._build.pieces_json()],
    }))
    b = _Run(_backend())
    assert b.cmd("restore_build", **saved)["placed"] == 5
    got = [{k: p[k] for k in keys if k in p} for p in b.tb._build.pieces_json()]
    assert got == saved["pieces"]


def test_scene_room_carries_the_limits_and_the_fan_air() -> None:
    tb = _backend()
    tune = tb._build.room_json(tb)["tune"]
    assert tune["size"] == [rbm.SIZE_MIN, rbm.SIZE_MAX]
    assert tune["power"] == {k: list(v) for k, v in rbm.POWER_RANGE.items()}
    fan = tune["fan"]
    assert fan["reach"] == rbm.FAN_RANGE and fan["mouth_w"] == rbm.FAN_MOUTH_W and fan["spread"] == rbm.FAN_SPREAD
    assert fan["force_prop"] == rbm.FAN_FORCE_PROP and fan["centre_k"] == rbm.FAN_CENTRE_K
    assert fan["lat_damp"] == rbm.FAN_LAT_DAMP


# ---------------------------------------------------------------------------
# What a player sees: a larger fan blows farther, a stronger fan or pad pushes harder
# ---------------------------------------------------------------------------


def _side_fan_push(size: float, power: float = 1.0) -> float:
    """Boop rests 1.5 fan reaches (of size 1) right of a fan that blows to the right.

    Returns how far (m) Boop's centre moves to the right in 1.5 s.
    """
    r = _room(9.6, 2.6)
    fan_x = -4.2
    r.cmd("place_piece", kind="fan", pos=[fan_x, 0.3], angle=-math.pi / 2, size=size, power=power)
    r.place_boop(fan_x + 1.5 * rbm.FAN_RANGE, 0.0)
    r.step(20)
    x0 = float(_com(r.tb)[0])
    r.step(90)
    return float(_com(r.tb)[0]) - x0


def test_a_larger_fan_blows_farther() -> None:
    near = _side_fan_push(1.0)
    far = _side_fan_push(3.0)
    assert abs(near) < 0.05, f"Boop is past the reach of a size 1 fan: moved {near:.3f} m"
    assert far > 0.3, f"a size 3 fan reaches him and blows him away: moved {far:.3f} m"


def _ball_beside_jet(size: float) -> float:
    """A ball falls 0.5 m beside the axis of an upward fan. Returns its lowest height (m)."""
    r = _Run(_backend((2.4, 2.6)))
    r.place_boop(-0.9, 0.0)
    r.cmd("place_piece", kind="fan", pos=[0.3, 0.1], angle=0.0, size=size)
    pid = r.ball(0.8, 1.2)
    lowest = 9.0
    for _ in range(90):
        r.step()
        lowest = min(lowest, float(r.tb._props[pid].pos[1]))
    return lowest


def test_a_larger_fan_blows_wider() -> None:
    narrow = _ball_beside_jet(1.0)
    wide = _ball_beside_jet(3.0)
    assert narrow < 0.15, f"0.5 m beside a size 1 jet the ball falls to the floor: {narrow:.3f} m"
    assert wide > 0.5, f"a size 3 jet is wide enough to hold it up: {wide:.3f} m"


def _fan_under_boop(power: float) -> np.ndarray:
    r = _Run(_backend((2.4, 2.6)))
    r.cmd("place_piece", kind="fan", pos=[0.0, 0.08], angle=0.0, power=power)
    r.place_boop(0.0, 0.35)
    ys = []
    for _ in range(240):
        r.step()
        ys.append(float(_com(r.tb)[1]))
    return np.asarray(ys)


def test_a_weak_fan_is_a_breeze_and_a_strong_fan_pins_boop_to_the_ceiling() -> None:
    breeze = _fan_under_boop(rbm.POWER_RANGE["fan"][0])
    normal = _fan_under_boop(1.0)
    storm = _fan_under_boop(30.0)
    assert breeze.max() < 0.6, f"a breeze does not lift Boop: {breeze.max():.2f} m"
    assert normal.max() > 1.5
    top = 2.6
    assert storm[120:].min() > top - 0.45, f"a storm holds Boop at the ceiling: {storm[120:].min():.2f} m"


def _first_bounce_peak(power: float) -> float:
    r = _room(2.4, 4.5)
    r.cmd("place_piece", kind="pad", pos=[0.0, 0.05], angle=0.0, length=0.6, power=power)
    r.place_boop(0.0, 0.8)
    low = 9.0
    peak = 0.0
    for _ in range(300):
        r.step()
        y = float(_com(r.tb)[1])
        low = min(low, y)
        if low < 0.4 and y > low + 0.05:  # he has bounced off the pad: the peak after it
            peak = max(peak, y)
            if y < peak - 0.02:
                break
    return peak


def test_pad_power_sets_the_kick() -> None:
    dead = _first_bounce_peak(rbm.POWER_RANGE["pad"][0])
    normal = _first_bounce_peak(1.0)
    strong = _first_bounce_peak(2.5)
    assert dead < normal < strong, (dead, normal, strong)
    assert strong > normal * 1.5


# ---------------------------------------------------------------------------
# The size of a thrown prop
# ---------------------------------------------------------------------------


def _throw(r: _Run, **args: Any) -> Any:
    return r.try_cmd("throw_prop", **args)


def test_a_thrown_prop_takes_a_size_with_radius_and_mass() -> None:
    r = _room(4.8, 2.6)
    for kind in (0, 1, 2):
        d = _PROP_DEFAULTS[kind]
        out = _throw(r, kind=kind, pos=[-1.5, 1.2, 0.0], vel=[0.0, 0.0, 0.0], size=2.0)
        assert out.ok and out.result["size"] == 2.0
        ps = r.tb._props[int(out.result["prop"])]
        n = 1 if d["shape"] == "sphere" else 3  # a sphere keeps its radius in the first slot
        assert np.allclose(ps.size[:n], np.asarray(d["size"][:n], dtype=np.float32) * 2.0)
        assert float(ps.mass) == pytest.approx(float(d["mass"]) * 8.0, rel=1e-5)
    out = _throw(r, kind=0, pos=[1.0, 1.2, 0.0], vel=[0.0, 0.0, 0.0])
    assert out.ok and out.result["size"] == 1.0, "no size: the prop of before"


def test_prop_size_holds_inside_its_kind_limit_and_bad_values_fail() -> None:
    r = _room(4.8, 2.6)
    for kind, s_max in ptm.PROP_SIZE_MAX_BY_KIND.items():
        out = _throw(r, kind=kind, pos=[0.0, 1.5, 0.0], vel=[0.0, 0.0, 0.0], size=99.0)
        assert out.ok and out.result["size"] == pytest.approx(s_max), (kind, out.result)
    out = _throw(r, kind=0, pos=[0.0, 1.5, 0.0], vel=[0.0, 0.0, 0.0], size=0.01)
    assert out.result["size"] == pytest.approx(ptm.PROP_SIZE_MIN)
    for bad in (float("nan"), 0.0, -1.0, "x", True):
        assert not _throw(r, kind=0, pos=[0.0, 1.5, 0.0], vel=[0.0, 0.0, 0.0], size=bad).ok, bad
    # The live room also limits a boulder: it never fills a low room.
    lo = np.array([-1.0, 0.0, -0.8])
    hi = np.array([1.0, 0.5, 0.8])
    s = ptm.prop_scale_for_room(4.0, 0.065, lo, hi, 0)
    assert s * 0.065 == pytest.approx(ptm.PROP_ROOM_SHARE * 0.5, abs=1e-4)


def test_hello_gives_the_aim_line_the_prop_sizes_and_the_flight() -> None:
    tb = ToyBackend(repo_root=REPO_ROOT, seed=1)
    ct = tb.capabilities().charged_throw
    assert ct["prop_size"] == [ptm.PROP_SIZE_MIN, ptm.PROP_SIZE_MAX]
    assert ct["flight"] == {"drag": PROP_DRAG}
    for p in ct["props"]:
        kind = int(p["kind"])
        d = _PROP_DEFAULTS[kind]
        assert p["size_max"] == ptm.PROP_SIZE_MAX_BY_KIND[kind]
        assert p["mass"] == float(d["mass"])
        want_r = float(d["size"][0]) if d["shape"] == "sphere" else max(float(v) for v in d["size"])
        assert p["radius"] == pytest.approx(want_r)


# ---------------------------------------------------------------------------
# A throw at a moving Boop goes where he is
# ---------------------------------------------------------------------------


def _right_vertex(tb: ToyBackend) -> tuple[int, np.ndarray]:
    """The surface index and position of Boop's rightmost surface vertex at his centre height."""
    asset = tb._require_asset()
    pos = tb._bodies[0].pos[asset.surf_vert_ids]
    c = _com(tb)
    score = pos[:, 0] - 3.0 * np.abs(pos[:, 1] - c[1]) - 3.0 * np.abs(pos[:, 2])
    i = int(np.argmax(score))
    return i, pos[i].astype(np.float64)


def _aimed_throw(boop_vel: tuple[float, float, float], *, with_aim: bool, flight_t: float = 0.25) -> tuple[float, float]:
    """Throw a ball from the right at a vertex of Boop as the client saw it.

    The client's aim is the vertex where it is now (as if Boop were still). Returns the
    nearest distance of the ball's centre to Boop's skin minus its radius (m), and the
    size of the server's re-aim (m).
    """
    r = _room(4.8, 2.6)
    r.place_boop(-0.6, 0.9 if boop_vel != (0.0, 0.0, 0.0) else 0.0, vel=boop_vel)
    if boop_vel == (0.0, 0.0, 0.0):
        r.step(40)
    v_idx, target = _right_vertex(r.tb)
    start = np.array([1.6, 1.0, 0.0])
    g = np.array([0.0, -9.81, 0.0])
    # The client's velocity: reach the target in flight_t (with the drag of the flight).
    n = int(round(flight_t / r.dt))
    gain = r.dt * PROP_DRAG * (1.0 - PROP_DRAG**n) / (1.0 - PROP_DRAG)
    vel = (target - start - 0.5 * g * flight_t**2) / gain
    args: dict[str, Any] = {"kind": 0, "pos": start.tolist(), "vel": vel.tolist()}
    if with_aim:
        args["aim"] = {"vertex": v_idx, "epoch": int(r.tb._topo_epoch), "target": target.tolist(), "t": flight_t}
    r.tb._throw.last_reaim = None
    out = r.cmd("throw_prop", **args)
    pid = int(out["prop"])
    reaim = r.tb._throw.last_reaim
    rad = float(r.tb._props[pid].size[0])
    asset = r.tb._require_asset()
    nearest = 9.0
    for _ in range(int(flight_t * 60) + 12):
        r.step()
        if pid not in r.tb._props:
            break
        pp = r.tb._props[pid].pos.astype(np.float64)
        skin = r.tb._bodies[0].pos[asset.surf_vert_ids].astype(np.float64)
        nearest = min(nearest, float(np.linalg.norm(skin - pp[None, :], axis=1).min()) - rad)
    return nearest, (0.0 if reaim is None else float(np.linalg.norm(reaim)))


def test_a_throw_at_a_moving_boop_goes_where_he_is() -> None:
    miss, _ = _aimed_throw((0.0, 0.0, 1.5), with_aim=False)
    hit, moved = _aimed_throw((0.0, 0.0, 1.5), with_aim=True)
    assert miss > 0.1, f"without the aim the ball flies to where Boop was: {miss:.3f} m"
    assert moved > 0.2, f"the server moves the aim with Boop: {moved:.3f} m"
    assert hit < 0.02, f"with the aim the ball reaches Boop: {hit:.3f} m"


def test_a_throw_at_a_still_boop_is_not_changed() -> None:
    hit, moved = _aimed_throw((0.0, 0.0, 0.0), with_aim=True)
    assert moved < 0.01, f"a still Boop: no re-aim ({moved:.4f} m)"
    assert hit < 0.02


def test_a_broken_aim_leaves_the_throw_as_sent() -> None:
    r = _room(4.8, 2.6)
    r.place_boop(-0.6, 0.9, vel=(1.5, 0.0, 0.0))
    v_idx, target = _right_vertex(r.tb)
    vel = [-10.0, 1.0, 0.0]
    ep = int(r.tb._topo_epoch)
    for aim in (
        {"vertex": v_idx, "epoch": ep + 1, "target": target.tolist(), "t": 0.25},  # another topology
        {"vertex": v_idx, "epoch": ep, "target": [0.0, float("nan"), 0.0], "t": 0.25},
        {"vertex": v_idx, "epoch": ep, "target": target.tolist(), "t": 0.0},
        {"vertex": v_idx, "epoch": ep, "target": target.tolist(), "t": 5.0},
        {"vertex": 10**9, "epoch": ep, "target": target.tolist(), "t": 0.25},
        {"vertex": v_idx, "epoch": ep, "target": (target + [3.0, 0.0, 0.0]).tolist(), "t": 0.25},  # too far
        {"vertex": "x"},
    ):
        out = r.cmd("throw_prop", kind=0, pos=[1.6, 1.0, 0.0], vel=vel, aim=aim)
        got = r.tb._props[int(out["prop"])].vel
        assert np.allclose(got, vel, atol=1e-5), (aim, got)
    assert not r.try_cmd("throw_prop", kind=0, pos=[1.6, 1.0, 0.0], vel=vel, aim=[1, 2]).ok


# ---------------------------------------------------------------------------
# The Range does not change
# ---------------------------------------------------------------------------

# The reference is the code of before, not stored numbers: Range part A moved the launch start, so
# numbers stored from an older main go stale. The room-tune numbers act only on a tuned piece
# (Piece.tuned: a size or a power not 1). "off" forces each piece untuned, so the whole Range runs the
# code of before. "on" forces each stage piece through the room-tune numbers at size 1 and power 1.
# The launch as shipped and the "on" launch must each be the same as the "off" launch, to the bit, at
# each tick. Skip and Dunk bounces on its pad. The third launch flies under a fan added to stage 0.

STAGE_FAN = {"kind": "fan", "pos": [2.3, 2.0], "angle": math.pi, "length": 0.24, "key": "fan"}  # it blows down on the flight


def _range_launch(case: str) -> dict[str, Any]:
    """One Range launch. Boop's positions and velocities in bytes at each tick, the result, the force."""
    rig = StageRig()
    if case == "skip_and_dunk":
        idx = [lv["name"] for lv in rl.LEVELS].index("Skip and Dunk")
        lv = rl.LEVELS[idx]
        launcher, pull, angle, _hold = lv["tests"]["clear"][:4]
        rig.stage(idx, lv["tests"]["kit"])
    else:
        launcher, pull, angle = "sling", 0.5, 20.0
        rig.stage(0, {})
    rw = rig.rw
    tb = rig.p.core.backend
    a = math.radians(angle)
    rig.p.command({"cmd": "range_kit", **rig.kit, "open": 6})
    rig.p.command({"cmd": "range_launch", "dir": [math.cos(a), math.sin(a)], "pull": float(pull), "launcher": launcher})
    ticks = []
    while rw.phase == "flight" and len(ticks) < 1800:
        rig.p.tick(1)
        b = tb._bodies[0]
        ticks.append(np.ascontiguousarray(b.pos).tobytes() + np.ascontiguousarray(b.vel).tobytes())
    run = dict(rw.last_run or {})
    return {
        "result": run.get("result"),
        "force_n": [float(g.get("force_n", 0.0)) for g in run.get("goals") or [{}]],
        "ticks": ticks,
    }


def _same_to_the_bit(got: dict[str, Any], want: dict[str, Any], label: str) -> None:
    assert got["result"] == want["result"], label
    assert got["force_n"] == want["force_n"], label
    assert len(got["ticks"]) == len(want["ticks"]), label
    first = next((i for i, (g, w) in enumerate(zip(got["ticks"], want["ticks"])) if g != w), None)
    assert first is None, f"{label}: Boop differs from tick {first + 1 if first is not None else 0}"


@pytest.mark.parametrize("case", ["stage0", "skip_and_dunk", "fan"])
def test_a_range_launch_is_the_same_with_the_room_numbers_on_and_off(case: str, monkeypatch: pytest.MonkeyPatch) -> None:
    if case == "fan":
        bare = _range_launch(case)
        lv0 = rl.LEVELS[0]
        monkeypatch.setattr(rl, "LEVELS", ({**lv0, "pieces": [*lv0["pieces"], dict(STAGE_FAN)]}, *rl.LEVELS[1:]))
    shipped = _range_launch(case)
    with monkeypatch.context() as m:
        m.setattr(rbm.Piece, "tuned", property(lambda pc: False))
        off = _range_launch(case)
    with monkeypatch.context() as m:
        m.setattr(rbm.Piece, "tuned", property(lambda pc: True))
        on = _range_launch(case)
    assert off["result"] is not None and len(off["ticks"]) > 30, off["result"]
    _same_to_the_bit(shipped, off, f"{case}: shipped against off")
    _same_to_the_bit(on, off, f"{case}: on against off")
    if case == "fan":
        # The fan acts on the flight, so the case is not empty.
        assert bare["ticks"] != off["ticks"]
