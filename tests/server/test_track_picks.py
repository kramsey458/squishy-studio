"""Picks on his track (server/track_picks.py): the marks, the pick, the save, the piece pairs."""
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server import machine as mc  # noqa: E402
from server import range_powers as pw  # noqa: E402
from server import range_progress as rp  # noqa: E402
from server import track_picks as tpk  # noqa: E402


def test_each_new_mark_gives_one_pick_and_the_powers_stack() -> None:
    t = tpk.TrackPicks()
    assert t.earn(30.0, 0.0) == [{"kind": "dist", "mark": 25.0}]
    assert len(t.offer) == tpk.OFFER and t.to_json()["pending"] == 1
    assert t.earn(30.0, 0.0) == []  # the same mark again: no pick
    first = t.offer[0]
    assert t.pick(first) and t.owned == [first] and not t.offer
    t.earn(140.0, 20.0)  # three distance marks and two smash marks
    assert [q["kind"] for q in t.queue] == ["dist", "dist", "dist", "smash", "smash"]
    while t.queue:
        assert all(p not in t.owned for p in t.offer)
        assert t.pick(t.offer[1])
    assert len(t.owned) == 6 and len(set(t.owned)) == 6
    assert "spare" not in tpk.TRACK_POOL


def test_a_power_switches_off_and_on_and_the_save_keeps_it() -> None:
    p = rp.RangeProgress()
    t = p.tpicks
    t.earn(60.0, 0.0)
    t.pick(t.offer[0])
    off = t.owned[0]
    assert t.toggle(off) and t.active() == []
    q = rp.RangeProgress.from_json(p.to_json())
    assert q.tpicks.owned == t.owned and q.tpicks.off == {off} and q.tpicks.dist_i == 2
    assert len(q.tpicks.queue) == 1 and len(q.tpicks.offer) == tpk.OFFER
    m = rp.RangeProgress.merge(rp.RangeProgress(), q)
    assert m.tpicks.owned == t.owned


def test_a_power_and_a_piece_pair_and_the_piece_acts_harder() -> None:
    assert tpk.piece_boost(["lead"], ["spring"]) == {"spring": 1.5}
    assert tpk.piece_boost(["lead"], ["fan"]) == {}
    run = mc.MachineRun()
    run.mk = {"spring": 0, "tramp": 2}
    base = run.mk_now("spring")["kick"]
    run.boost, run.boost_all, run.pinball = {"spring": 1.5}, 1.3, 0.25
    assert abs(run.mk_now("spring")["kick"] - base * 1.5 * 1.3) < 1e-9
    assert abs(run.mk_now("spring", before=2)["kick"] - base * 1.5 * 1.3 * 1.5) < 1e-9
    assert run.mk_now("tramp", before=9)["e"] <= tpk.TRAMP_E_MAX


def test_the_track_powers_sum_and_pair() -> None:
    fx = pw.fx_of(["echo", "pinball", "overdrive", "daredevil", "bigboom", "kaboom"])
    assert fx.echo == 2 and abs(fx.pinball - 0.4) < 1e-9
    assert abs(fx.overdrive - 1.3 * 1.15) < 1e-9 and abs(fx.blast_k - 1.8 * 1.3) < 1e-9
    assert {c["name"] for c in pw.combos_of(["echo", "pinball", "kaboom", "bigboom"])} == {"Pinball Wizard", "Fireworks"}
