"""The air key and the gas behind Body 2's skin (server/body2_air.py): a puff, a blow-out, the lung,
a balloon that floats, a pancake that slides, and a wall that reads a bounce against a splat."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from server import body2, body2_air  # noqa: E402
from server.toy_backend import ToyBackend  # noqa: E402


def _nobusy(*_a: object) -> None:
    return None


def _backend(on: bool = True, preset: int = 1) -> ToyBackend:
    tb = ToyBackend(repo_root=REPO, seed=3, body2=on)
    tb.initialize(_nobusy)
    tb.apply_command("set_preset", {"preset": preset}, frame=0, busy_cb=_nobusy)
    return tb


def _cmd(tb: ToyBackend, cmd: str, **args: object) -> object:
    return tb.apply_command(cmd, dict(args), frame=0, busy_cb=_nobusy)


def _run(tb: ToyBackend, ticks: int, watch: object = None) -> list[object]:
    out = []
    caps = tb.capabilities()
    for _ in range(ticks):
        f = getattr(tb, "_t_frame", 0) + 1
        tb._t_frame = f  # type: ignore[attr-defined]
        tb.step(caps.substeps_per_frame, caps.dt, f, f * caps.dt * caps.substeps_per_frame, busy_cb=_nobusy)
        if watch is not None:
            out.append(watch(tb))  # type: ignore[operator]
    return out


def _air(tb: ToyBackend) -> float:
    return float(tb._bodies[0].b2.air)


def _com(tb: ToyBackend) -> np.ndarray:
    b = tb._bodies[0]
    m = tb._require_asset().vert_mass
    return (m @ b.pos) / float(m.sum())


def test_the_air_key_puffs_him_up_and_a_release_blows_him_flat() -> None:
    tb = _backend()
    _run(tb, 60)
    assert _air(tb) == 1.0
    _cmd(tb, "air_puff", on=True)
    _run(tb, 48)  # 0.8 s
    assert _air(tb) > 1.6, _air(tb)
    _cmd(tb, "air_puff", on=False)
    airs = _run(tb, 30, _air)  # 0.5 s: the blow-out is fast, and he lies flat
    assert min(airs) < 0.6, min(airs)
    _run(tb, 150)  # 2.5 s: he breathes back to his own size
    assert abs(_air(tb) - 1.0) < 0.03, _air(tb)


def test_the_lung_runs_out_and_a_new_puff_needs_a_new_press() -> None:
    tb = _backend()
    _run(tb, 30)
    _cmd(tb, "air_puff", on=True)
    airs = _run(tb, 240, _air)  # 4 s with the key down
    top = int(np.argmax(airs))
    assert airs[top] > 1.7
    # The lung holds a full puff for LUNG_S: then he blows out by himself, with the key still down
    assert top < int(body2_air.LUNG_S * 60) + 6, top
    assert min(airs[top:]) < 0.6
    assert airs[-1] < 1.05  # no new puff while the key stays down
    assert tb._air_play.lung < 0.6  # the lung fills slowly (LUNG_REFILL_S)


def test_a_short_puff_gives_a_shallow_pancake() -> None:
    tb = _backend()
    _run(tb, 30)
    _cmd(tb, "air_puff", on=True)
    _run(tb, 6)  # 0.1 s
    _cmd(tb, "air_puff", on=False)
    low_short = min(_run(tb, 40, _air))
    tb2 = _backend()
    _run(tb2, 30)
    _cmd(tb2, "air_puff", on=True)
    _run(tb2, 60)
    _cmd(tb2, "air_puff", on=False)
    low_full = min(_run(tb2, 40, _air))
    assert low_full < 0.55 < 0.7 < low_short < 0.9, (low_full, low_short)


def test_a_balloon_falls_slowly() -> None:
    def fall_time(puff: bool) -> float:
        tb = _backend()
        _run(tb, 30)
        if puff:
            _cmd(tb, "air_puff", on=True)
            _run(tb, 45)
        _cmd(tb, "test_place", pos=[0.0, 1.05, 0.0], vel=[0.0, 0.0, 0.0])
        ys = _run(tb, 90, lambda t: float(_com(t)[1]))
        y_floor = min(ys) + 0.02
        return next(i for i, y in enumerate(ys) if y <= y_floor) / 60.0

    t_own, t_balloon = fall_time(False), fall_time(True)
    assert t_balloon > 1.5 * t_own, (t_own, t_balloon)


def test_a_pancake_slides_farther() -> None:
    def slide(flat: bool) -> float:
        tb = _backend()
        _run(tb, 60)
        if flat:
            _cmd(tb, "air_puff", on=True)
            _run(tb, 60)
            _cmd(tb, "air_puff", on=False)
            _run(tb, 12)
        x0 = float(_com(tb)[0])
        b = tb._bodies[0]
        b.vel[:, 0] += np.float32(2.5)
        _run(tb, 24)  # 0.4 s, inside the pancake's time
        return float(_com(tb)[0]) - x0

    d_own, d_flat = slide(False), slide(True)
    assert d_flat > 1.2 * d_own, (d_own, d_flat)


def _wall_read(air: float) -> tuple[float, float]:
    """The same throw into the room's wall: the Range's read of the hit (the impulse in 0.10 s over
    1/30 s, server/range_pieces.py) and his rebound speed."""
    tb = _backend()
    _cmd(tb, "set_air", air=air)
    _run(tb, 150)
    asset = tb._require_asset()
    m = asset.vert_mass
    M = float(m.sum())
    _cmd(tb, "test_place", pos=[0.4, 0.7, 0.0], vel=[12.0, 0.0, 0.0])
    caps = tb.capabilities()
    dt_tick = caps.dt * caps.substeps_per_frame
    vx = []
    for _ in range(30):
        vx.append(float((m @ tb._bodies[0].vel)[0]) / M)
        _run(tb, 1)
    vx.append(float((m @ tb._bodies[0].vel)[0]) / M)
    j = [max(0.0, -M * (b - a)) for a, b in zip(vx, vx[1:])]
    n_w = int(round(0.10 / dt_tick))
    read = max(sum(j[i:i + n_w]) for i in range(len(j))) * 30.0
    return read, -min(vx)


def test_a_puffed_boop_bounces_and_a_flat_boop_splats() -> None:
    """The gas spring (body2_air.bounce): the same throw, the full puff against the full pancake.
    The aim is 1.5 times the read (docs/worklog/opus-body-2.md)."""
    r_puff, back_puff = _wall_read(body2_air.PUFF_AIR)
    r_own, back_own = _wall_read(1.0)
    r_flat, back_flat = _wall_read(body2_air.FLAT_AIR)
    assert r_flat < r_own < r_puff
    assert r_puff > 1.4 * r_flat, (r_puff, r_own, r_flat)
    assert back_puff > 1.3 * back_own and back_flat < 0.5 * back_own, (back_puff, back_own, back_flat)


def test_firmness_one_keeps_the_numbers_of_before() -> None:
    st = body2.Body2State()
    params = {"restitution": 0.48, "friction": 0.9}
    body2_air.firmness(st, 1.0)
    assert body2_air.contact_params(params, st) is params
    assert body2_air.bounce(0.15, st) == 0.15 and body2_air.bounce(0.15, None) == 0.15
    st.air = body2_air.PUFF_AIR
    body2_air.firmness(st, 1.0)
    assert body2_air.bounce(0.15, st) == body2_air.TAUT_E
    st.air = body2_air.FLAT_AIR
    body2_air.firmness(st, 1.0)
    assert body2_air.bounce(0.48, st) == 0.0
    assert abs(body2_air.grip(0.9, st) - 0.9 * body2_air.FLAT_FRICTION) < 1e-9


def test_the_air_key_does_nothing_on_body1() -> None:
    tb = _backend(on=False)
    _run(tb, 20)
    tb_ref = _backend(on=False)
    _run(tb_ref, 20)
    _cmd(tb, "air_puff", on=True)
    _run(tb, 30)
    _run(tb_ref, 30)
    assert tb._bodies[0].b2 is None
    assert np.array_equal(tb._bodies[0].pos, tb_ref._bodies[0].pos)


def test_a_blow_out_is_a_flop_not_a_slam() -> None:
    """His own blow-out flattens him onto the floor: the page hears a soft flop (under the page's
    slam of 2 N s, client/src/mind.js), and no stun."""
    from server.protocol import EV_IMPACT

    tb = _backend()
    _cmd(tb, "set_reflexes", on=True)
    _run(tb, 120)
    caps = tb.capabilities()
    top = 0.0
    for key in (True, False):
        _cmd(tb, "air_puff", on=key)
        for _ in range(90):
            f = getattr(tb, "_t_frame", 0) + 1
            tb._t_frame = f  # type: ignore[attr-defined]
            out = tb.step(caps.substeps_per_frame, caps.dt, f, f * caps.dt * caps.substeps_per_frame, busy_cb=_nobusy)
            top = max([top] + [float(e.magnitude) for e in out.events if e.type == EV_IMPACT])
    assert top < 2.0, top
    assert tb._bodies[0].mood.stun_timer == 0.0
