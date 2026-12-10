"""The breakables on his track (wreck-track-1): server/machine.py, server/wreck.py, server/range_world.py.

The player places glass walls, crate stacks, blast barrels and brick towers on his track. They are
structures of the block world. These tests need no compiled core: the blocks stand still without
it, and the rules here (the pieces, the build, the moving origin, the kick, the pay) do not move them.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from server import machine as mc  # noqa: E402
from server import range_progress as rp  # noqa: E402
from server import wreck as wk  # noqa: E402
from server.wreck import X, Y  # noqa: E402

KEYS = ("w_glass", "w_crates", "w_barrels", "w_tower")


def test_the_breakables_are_pieces_of_his_machine_with_no_act() -> None:
    for key in KEYS:
        assert key in mc.PIECES and key in mc.PIECE_ORDER and key in mc.STEPS and key in mc.WRECK_KEYS
        assert mc.PIECES[key]["where"] == "ground"
        assert key not in mc.ACT_KINDS  # the act's wire numbers do not change
        # Each step is bigger, and the shape fits the piece's half length on the track
        shapes = [mc.wreck_shape(key, i) for i in range(3)]
        assert [len(s["blocks"]) for s in shapes] == sorted(len(s["blocks"]) for s in shapes)
        assert all(0.5 * s["w"] <= mc.PIECES[key]["half_x"] + 1e-6 for s in shapes)
    # One glass wall is in a new player's box; the others are in the Shop
    m = mc.Machine()
    assert m.count("w_glass") == 1 and all(m.count(k) == 0 for k in KEYS[1:])
    assert m.price("m_w_crates") is not None
    # Only the barrels kick
    assert [mc.mk_of(k, 0).get("kick", 0.0) > 0.0 for k in KEYS] == [False, False, True, False]


def test_the_build_has_his_breakables_a_floor_under_them_and_a_slab_on_a_platform() -> None:
    m = mc.Machine()
    assert mc.wreck_build(m) is None
    for k in KEYS:
        m.steps[k] = 1
    m.steps["deck"] = 1
    assert m.place("w_glass", 20.0) and m.place("w_barrels", 30.0)
    deck = m.place("deck", 45.0, 3.0)
    assert deck and m.place("w_tower", 45.0, 3.0)
    b = mc.wreck_build(m)
    assert [r["kind"] for r in b["pieces"]] == ["wall", "barrels", "tower"]
    glass = b["pieces"][0]
    assert math.isclose(glass["x"] + 0.5 * mc.wreck_shape("w_glass", 0)["w"], 20.0)  # its centre is the piece's place
    assert b["pieces"][1]["kick"] > 0.0 and b["pieces"][2]["y"] == 3.0
    x0, x1 = b["floor"]
    assert x0 < 20.0 - mc.WRECK_FLOOR_BACK_M + 1.0 and x1 > 45.0 + mc.WRECK_FLOOR_ON_M - 1.0
    assert len(b["slabs"]) == 1 and math.isclose(b["slabs"][0][0], 45.0)


def test_the_act_tick_passes_a_breakable() -> None:
    m = mc.Machine()
    assert m.place("w_glass", 10.0)
    run = mc.MachineRun()
    run.start(m, True)
    for i in range(40):
        run.tick(5.0 + 0.25 * i, 0.8, 15.0, 0.0, 1.0 / 60.0, True, False)
    assert run.acted == 0 and run.act is None


def _world(frame: tuple[float, float] = (0.0, 0.0)) -> wk.WreckWorld:
    m = mc.Machine()
    m.steps["w_barrels"] = 1
    assert m.place("w_glass", 20.0) and m.place("w_barrels", 30.0)
    b = mc.wreck_build(m)
    w = wk.WreckWorld()
    w.build(b["pieces"], 3.0 - frame[0], 0.0 - frame[1], floor=b["floor"], slabs=b["slabs"], frame=frame)
    return w


def test_the_moving_origin_shifts_the_blocks_and_keeps_their_true_places() -> None:
    w = _world()
    assert w.on and w.n > 2
    x_before = w.st[: w.n, X].copy()
    scene0 = w.scene()
    rep0 = w.report(k_dollars=mc.WRECK_K)
    w.shift(512.0, 0.0)
    w.shift(512.0, 128.0)
    assert np.allclose(w.st[: w.n, X], x_before - 1024.0)
    assert w.frame == (1024.0, 128.0)
    # The scene and the report give the same true places
    s1 = w.scene()
    assert [round(s["x0"], 2) for s in s1["structs"]] == [round(s["x0"], 2) for s in scene0["structs"]]
    assert math.isclose(s1["floor_y"], scene0["floor_y"], abs_tol=1e-6)
    rep1 = w.report(k_dollars=mc.WRECK_K)
    assert [r["x"] for r in rep1["structs"]] == [r["x"] for r in rep0["structs"]]
    # A world built in a moved frame stands at the same true places
    w2 = _world((1024.0, 128.0))
    assert np.allclose(w2.st[: w2.n, X], w.st[: w.n, X]) and np.allclose(w2.st[: w2.n, Y], w.st[: w.n, Y])


def test_a_block_that_falls_off_the_floor_goes() -> None:
    w = _world()
    i = w.static_until
    w.st[i, Y] = -wk.KILL_DROP_M - 1.0
    w.tick()
    assert not (w.fl[i] & wk.ALIVE)
    assert w.fl[0] & wk.ALIVE  # the floor stays


def test_the_barrels_kick_once_in_full_then_less() -> None:
    w = _world()
    si = next(k for k, s in enumerate(w.structs) if s["kick"] > 0.0)
    first = w.structs[si]["first"]
    for _ in range(3):
        w._burst(first, float(w.st[first, X]), float(w.st[first, Y]))
    kicks = [(k, kick) for (_x, _y, k, kick) in w.take_bursts()]
    assert [k for k, _ in kicks] == [1.0, wk.KICK_LATER, wk.KICK_LATER]
    assert all(kick == w.structs[si]["kick"] for _, kick in kicks)
    # A barrel of a yard has no kick: the old push away from it
    gi = next(k for k, s in enumerate(w.structs) if s["kick"] == 0.0)
    w._burst(w.structs[gi]["first"], 0.0, 0.0)
    assert w.take_bursts()[0][3] == 0.0


def test_what_he_smashes_on_his_track_pays_beside_the_distance_and_half_when_hurt() -> None:
    wrep = {"pay_base": 20.0, "pay_chain": 5.0, "pay_combo": 3.0, "share": 0.5, "track": True}
    rec = {"level": "field", "result": "field", "measures": {"distance_m": 50.0, "air_time_s": 2.0}, "wreck": wrep}
    kinds = {line.kind: line.dollars for line in rp.run_pay(rec, 0).lines}
    assert kinds["wreck"] == 20.0 and kinds["chain"] == 5.0 and kinds["combo"] == 3.0 and kinds["distance"] > 0.0
    hurt = {line.kind: line.dollars for line in rp.run_pay({**rec, "result": "ko"}, 0).lines}
    assert hurt["wreck"] == 10.0
    # No breakables: the pay of his track is as before
    plain = {line.kind for line in rp.run_pay({**rec, "wreck": None}, 0).lines}
    assert plain <= {"distance", "air"}


def test_his_track_builds_his_breakables_and_a_run_lends_a_bare_track() -> None:
    from range_rig import StageRig

    rig = StageRig()
    rw = rig.rw
    rig.p.command({"cmd": "range_level", "course": "field"})
    rig.p.wait(0.1)
    # The block world is on with no piece: the world's houses come into it (server/range_smash.py)
    assert rw.wreck.on and not rw.wreck.structs
    ok, *_ = rw._machine_command("machine_place", {"key": "w_glass", "x": 12.0, "h": 0.0})
    assert ok and rw.wreck.on and rw.track_wreck_on() and rw.wreck.structs[0]["name"] == "Glass wall"
    hello = mc.hello_json()
    assert hello["pieces"]["w_glass"]["wreck"]["mk"][0]["blocks"]
    # A run's challenge is on a bare track: no breakables
    rig.p.command({"cmd": "range_run", "op": "test", "chain": ["far35"], "powers": []})
    rig.p.wait(0.1)
    assert rw.runmode.active
    rw._build_level()
    assert not rw.wreck.on
