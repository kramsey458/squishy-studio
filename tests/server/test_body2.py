"""Body 2 (server/body2.py): the room's soft body keeps its volume, takes the air, keeps the Range on
Body 1, and gives the same bits with the compiled core and with the NumPy lines."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from server import body2, soft_core  # noqa: E402
from server.toy_backend import ToyBackend, _tet_signed_volumes  # noqa: E402


def _nobusy(*_a: object) -> None:
    return None


def _backend(on: bool) -> ToyBackend:
    tb = ToyBackend(repo_root=REPO, seed=3, body2=on)
    tb.initialize(_nobusy)
    tb.apply_command("set_preset", {"preset": 1}, frame=0, busy_cb=_nobusy)
    return tb


def _cmd(tb: ToyBackend, cmd: str, **args: object) -> object:
    return tb.apply_command(cmd, dict(args), frame=0, busy_cb=_nobusy)


def _vol(tb: ToyBackend) -> float:
    a = tb._require_asset()
    return float(_tet_signed_volumes(tb._bodies[0].pos, a.tets).sum()) / a.rest_volume


def _run(tb: ToyBackend, ticks: int) -> list[float]:
    out = []
    caps = tb.capabilities()
    for _ in range(ticks):
        f = getattr(tb, "_t_frame", 0) + 1
        tb._t_frame = f  # type: ignore[attr-defined]
        tb.step(caps.substeps_per_frame, caps.dt, f, f * caps.dt * caps.substeps_per_frame, busy_cb=_nobusy)
        out.append(_vol(tb))
    return out


def test_body2_keeps_the_volume_in_a_drop() -> None:
    """A drop from 1 m at 3 m/s: Body 1 loses up to half of the volume, Body 2 keeps most of it."""
    got = {}
    for on in (False, True):
        tb = _backend(on)
        _run(tb, 20)
        _cmd(tb, "test_place", pos=[0.0, 1.0, 0.0], vel=[0.0, -3.0, 0.0])
        v = _run(tb, 120)
        got[on] = (min(v), v[-1])
    assert got[False][0] < 0.7  # the measure sees Body 1's loss
    assert got[True][0] > 0.85, got
    assert got[True][1] > 0.97, got


def test_body2_air_makes_a_balloon_and_a_flat_boop() -> None:
    tb = _backend(True)
    _run(tb, 20)
    _cmd(tb, "set_air", air=1.8)
    v = _run(tb, 200)
    assert v[-1] > 1.6, v[-1]
    ext_b = np.ptp(tb._bodies[0].pos, axis=0)
    _cmd(tb, "set_air", air=0.35)
    v = _run(tb, 240)
    assert 0.3 < v[-1] < 0.45, v[-1]
    ext_f = np.ptp(tb._bodies[0].pos, axis=0)
    assert ext_f[1] < 0.2 < ext_b[1], (ext_f, ext_b)  # flat along gravity
    _cmd(tb, "set_air", air=1.0)
    v = _run(tb, 240)
    assert 0.95 < v[-1] < 1.05, v[-1]


def test_air_out_of_range_and_body2_off() -> None:
    tb = _backend(True)
    assert not _cmd(tb, "set_air", air=5.0).ok
    assert not _cmd(tb, "set_air", air="x").ok
    assert _cmd(tb, "set_body2", on=False).ok
    _run(tb, 2)
    assert tb._bodies[0].b2 is None
    sc = tb.get_scene_state()
    assert sc.body2 is False


def test_one_body_in_the_room_and_on_the_range() -> None:
    """Body 2 is the default body in both places. The switch gives Body 1 in both places."""
    tb = _backend(True)
    _run(tb, 2)
    assert tb._bodies[0].b2 is not None
    tb._range.on = True  # the Range's own switch (server/range_world.py)
    try:
        assert tb._b2_state(tb._bodies[0], tb._require_asset()) is not None, "Body 2 on the Range"
        assert _cmd(tb, "set_body2", on=False).ok
        assert tb._b2_state(tb._bodies[0], tb._require_asset()) is None, "Body 1 on the Range"
        assert tb._bodies[0].b2 is None
    finally:
        tb._range.on = False
    assert tb._b2_state(tb._bodies[0], tb._require_asset()) is None, "Body 1 in the room"


def _native() -> soft_core.SoftCore | None:
    try:
        return soft_core._load_native()
    except (FileNotFoundError, OSError):
        return None


NATIVE = _native()


@pytest.mark.skipif(NATIVE is None, reason="no native build (python scripts/build_softcore.py --native)")
def test_old_and_new_step_side_by_side() -> None:
    """Hits, a wall, a press and the air: from each recorded state, 3 ticks with the NumPy lines and
    3 with the native core. Natively NumPy's matrix products use BLAS, so the two agree to about one
    float32 step (as in tests/server/test_soft_core.py). The same bits on the page (Pyodide, no BLAS)
    are checked by the browser bench (tests/tools_mac/jobs/core_bench, the cases room_b1 and room_b2)."""
    import copy

    tb = _backend(True)
    script = {10: ("test_spawn", dict(kind=0, size=[0.05, 0, 0], mass=1.2, pos=[-0.45, 0.2, 0.06], vel=[14.0, 0, 0])),
              40: ("test_place", dict(pos=[0.55, 0.0, 0.0])),
              41: ("test_launch", dict(vel=[9.0, 1.0, 0.0])),
              80: ("set_air", dict(air=1.6)),
              110: ("set_air", dict(air=0.5))}
    n_states = 0
    for t in range(150):
        if t in script:
            _cmd(tb, script[t][0], **script[t][1])
        if t % 10 == 5:
            a, b = copy.deepcopy(tb), copy.deepcopy(tb)
            for k in range(3):
                for x, core in ((a, None), (b, NATIVE)):
                    old = soft_core.set_core(core)
                    try:
                        _run(x, 1)
                    finally:
                        soft_core.set_core(old)
                d = np.abs(a._bodies[0].pos.astype(np.float64) - b._bodies[0].pos).max(axis=1)
                where = f"tick {t} + {k + 1}"
                assert float(np.median(d)) < 5e-5, f"{where}: median {np.median(d) * 1000:.4f} mm"
                assert float(np.percentile(d, 99)) < 3e-4, f"{where}: 99 % {np.percentile(d, 99) * 1000:.4f} mm"
                assert float(d.max()) < 1e-2, f"{where}: max {d.max() * 1000:.3f} mm"
            n_states += 1
        _run(tb, 1)
    assert n_states >= 14


def test_the_skin_is_closed_and_outward() -> None:
    from server.toy_backend import _load_boop_asset

    a = _load_boop_asset(REPO)
    a2 = body2.build_asset(a.tet_verts, a.vert_mass, a.surf_vert_ids, a.surf_tris, a.surf_edges)
    # Six times the volume in the skin is six times the volume of the tets (a closed, outward skin)
    assert abs(a2.v6_rest / 6.0 - a.rest_volume) / a.rest_volume < 1e-3
    # Each edge of a colour shares no vertex with another edge of that colour
    for lo, hi in zip(a2.color_ptr[:-1], a2.color_ptr[1:]):
        e = a2.edges_i[lo:hi].reshape(-1)
        assert len(np.unique(e)) == len(e)


def test_a_nail_holds_its_skin_in_body2() -> None:
    """The skin that a nail holds does not move in Body 2's pass (zero inverse mass). A nail moves its
    patch by the offset of its first vertex: if Body 2 moved that vertex, the nail shifted the whole
    patch by the same offset, and the far side of the patch went through a wall."""
    from server.toy_backend import _load_boop_asset

    a = _load_boop_asset(REPO)
    a2 = body2.build_asset(a.tet_verts, a.vert_mass, a.surf_vert_ids, a.surf_tris, a.surf_edges)

    class _Pin:
        tet_verts = a.surf_vert_ids[:40].astype(np.int64)
        tet_weights = np.ones(40, dtype=np.float32)

    held = body2.nail_held(a2, [_Pin()])
    assert held is not None and float(held[:40].max()) == 0.0 and float(held[40:].min()) == 1.0
    assert body2.nail_held(a2, []) is None
    pos = np.ascontiguousarray(a.tet_verts * np.float32(0.9), dtype=np.float32)
    vel = np.zeros_like(pos)
    st = body2.Body2State()
    st.waves.append([pos[a2.sid_i[0]].copy(), 0.0, 2.0])
    before = pos.copy()
    body2.project(a2, st, pos, vel, 1.0 / 300.0, pos.mean(axis=0), None, True, held)
    nailed = a2.sid_i[:40]
    assert np.array_equal(pos[nailed], before[nailed])
    assert float(np.abs(vel[nailed]).max()) == 0.0
    assert float(np.abs(pos - before).max()) > 1e-4  # the rest of the skin breathes out


def test_dough_keeps_a_dent_in_body2() -> None:
    """Dough's dent is a loss of volume that holds and creeps back: Body 2's breath fills only to the
    volume of its plastic memory. Gummy keeps its volume."""
    got = {}
    for preset in (1, 3):
        tb = _backend(True)
        _cmd(tb, "set_preset", preset=preset)
        _run(tb, 20)
        _cmd(tb, "test_place", pos=[0.0, 1.2, 0.0], vel=[0.0, -6.0, 0.0])
        v = _run(tb, 120)
        got[preset] = (v[-1], tb._bodies[0].b2.plastic_vol)
    assert got[1][1] == 1.0 and got[1][0] > 0.97, got
    assert got[3][1] < 0.99 and got[3][0] < 0.99, got
