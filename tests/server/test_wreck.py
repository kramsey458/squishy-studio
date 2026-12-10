"""The wrecking courses (server/wreck.py, server/wreck_pieces.py, server/wreck_courses.py).

The block world needs the compiled core (wreckcore/, scripts/build_wreckcore.py --native). Without
it the tests of the world skip: the catalog, the courses and the pay still run.
"""

from __future__ import annotations

import numpy as np
import pytest

from server import range_flight as rf
from server import range_progress as rp
from server import wreck as wk
from server import wreck_courses as wc
from server import wreck_pieces as wp
from server.wreck import ALIVE, AWAKE, VX, Y

G = np.array([0.0, -9.81, 0.0])
CORE = wk.wreck_core.core() is not None
needs_core = pytest.mark.skipif(not CORE, reason="the wreck core is not built (scripts/build_wreckcore.py --native)")


def test_each_kind_builds_blocks_with_a_known_material() -> None:
    for kind in [c["kind"] for c in wp.catalog()]:
        p = wp.build_piece({"kind": kind, "x": 3.0, "size": 1.0})
        assert p["blocks"], kind
        assert p["x1"] > p["x0"] and p["y1"] > 0.0
        for b in p["blocks"]:
            assert b["mat"] in wp.MATERIALS
            assert b["hx"] > 0.0 and b["hy"] > 0.0


def test_six_wreck_courses_join_the_track_in_order() -> None:
    assert list(wc.WRECK_ORDER) == ["w1", "w2", "w3", "w4", "w5", "w6"]
    assert list(rf.COURSE_ORDER[-6:]) == list(wc.WRECK_ORDER)
    for i, key in enumerate(wc.WRECK_ORDER):
        row = rf.LONG_COURSES[key]
        assert row["wreck"]["pieces"] and 0.0 < row["wreck"]["clear"] < 1.0
        assert row["opens_with"] == ("" if i == 0 else wc.WRECK_ORDER[i - 1])


def test_the_wreck_pay_counts_the_wreck_the_chain_and_the_combo() -> None:
    row = rf.LONG_COURSES["w1"]
    rec = {"level": "w1", "result": "clear", "wreck": {"share": 0.5, "pay_base": 20.0, "pay_chain": 11.0, "pay_combo": 4.0}}
    out = rp.run_pay(rec, 0)
    kinds = [ln.kind for ln in out.lines]
    assert kinds == ["wreck", "chain", "combo", "first"]
    # A knock-out pays half of the wreck and no prize
    hurt = rp.run_pay({**rec, "result": "ko"}, 0)
    assert [ln.kind for ln in hurt.lines] == ["wreck", "chain", "combo"]
    assert sum(ln.dollars for ln in hurt.lines) < sum(ln.dollars for ln in out.lines[:3])
    assert row["pay"]["hurt_share"] == 0.5


@needs_core
def test_the_structures_stand_until_something_hits_them() -> None:
    w = wk.WreckWorld()
    w.build([{"kind": "tower", "x": 2.0, "size": 2.0}, {"kind": "glass_house", "x": 4.2, "size": 1.0}], 0.0, 0.0, [])
    n0 = w.n
    y0 = w.st[:n0, Y].copy()
    w.fl[:n0] |= np.where((w.fl[:n0] & 4) == 0, AWAKE, 0).astype(np.uint32)
    for _ in range(600):
        w.step(1 / 300, G)
    assert np.all((w.fl[:n0] & ALIVE) != 0)
    assert float(np.abs(w.st[:n0, Y] - y0).max()) < 0.03


@needs_core
def test_a_tower_that_falls_on_the_glass_house_makes_a_chain() -> None:
    w = wk.WreckWorld()
    w.build([{"kind": "tower", "x": 2.0, "size": 2.0}, {"kind": "glass_house", "x": 4.2, "size": 1.0}], 0.0, 0.0, [])
    t = w.structs[0]["first"]
    w.st[t : t + 4, VX] = 12.0
    w.fl[t : t + 4] |= AWAKE
    w.src[t : t + 4] = wk.SRC_BOOP
    for k in range(1500):
        w.step(1 / 300, G)
        if k % 5 == 0:
            w.tick()
    w.tick()
    r = w.report(1.0)
    assert r["structs"][1]["share"] > 0.0  # the glass house took damage
    assert r["structs"][1]["link"] >= 1  # from the tower, not from Boop
    assert r["pay_chain"] > 0.0
