"""Barriers keep their damage (server/range_hit.py, server/range_progress.py, 2026-12-08).

A failed try leaves its crack on the barrier for the next tries of that stage, and the carried
damage lowers the barrier's need. The rules that these tests hold:

- a hit that leaves no crack carries nothing, so repetition alone never breaks a barrier that
  the player's gear cannot nearly break;
- carried damage counts for 70 % of the whole need at most;
- a clear makes the stage whole again;
- the player's progress keeps the damage (the save).
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from range_rig import StageRig  # noqa: E402

from server import range_hit as rhit  # noqa: E402
from server import range_progress as rp  # noqa: E402
from server.range_wallet import RangeWallet  # noqa: E402


def _tries_to_break(share: float, limit: int = 200) -> int | None:
    """The try that breaks a barrier of need 1000 N when each try hits with ``share`` of the whole need."""
    carry = 0.0
    for n in range(1, limit + 1):
        if share * 1000.0 >= rhit.need_with_carry(1000.0, carry):
            return n
        carry = rhit.carry_after(carry, share * 1000.0, 1000.0)
    return None


def test_the_carry_rule() -> None:
    assert rhit.CARRY_MAX == 0.70
    # A hit under the crack threshold carries nothing, however often
    assert rhit.carry_after(0.0, 0.44 * 1000.0, 1000.0) == 0.0
    assert _tries_to_break(0.44) is None
    assert _tries_to_break(0.30) is None
    # A hit that cracks the barrier brings the break nearer, the harder the sooner
    assert _tries_to_break(0.90) == 2
    assert _tries_to_break(0.70) == 3
    assert _tries_to_break(0.50) == 4
    assert _tries_to_break(1.00) == 1
    # The carried damage never counts for more than 70 % of the need
    carry = 0.0
    for _ in range(50):
        carry = rhit.carry_after(carry, 990.0, 1000.0)
    assert carry == rhit.CARRY_MAX
    assert abs(rhit.need_with_carry(1000.0, carry) - 300.0) < 1e-6
    # So a hit under 30 % of the whole need never breaks a barrier, also a fully cracked one
    assert 0.29 * 1000.0 < rhit.need_with_carry(1000.0, rhit.CARRY_MAX)


def test_progress_keeps_the_damage_and_a_clear_takes_it() -> None:
    p = rp.RangeProgress()
    hit = {"key": "door", "force_n": 900.0, "need_base": 1200.0, "mark": [0.2, 0.75, -1.0]}
    p.note_damage("s1", [hit], False)
    row = p.damage["s1/door"]
    assert abs(row["carry"] - rhit.CARRY_GAIN * 0.75) < 1e-3 and row["marks"] == [[0.2, 0.75, -1.0]]
    # A try that left no crack changes nothing
    p.note_damage("s1", [{"key": "door", "force_n": 100.0, "need_base": 1200.0}], False)
    assert p.damage["s1/door"] == row
    # The barrier keeps the strongest cracks, CARRY_MARKS_MAX at most, and the carry stops at its cap
    for i in range(12):
        p.note_damage("s1", [{**hit, "mark": [0.1 * i, 0.5 + 0.03 * i, -1.0]}], False)
    assert len(p.damage["s1/door"]["marks"]) == rhit.CARRY_MARKS_MAX
    assert p.damage["s1/door"]["carry"] == rhit.CARRY_MAX
    assert min(m[1] for m in p.damage["s1/door"]["marks"]) >= 0.68
    # The save keeps it, and a broken save entry is dropped
    p.note_damage("s4", [{"key": "bricks", "force_n": 2000.0, "need_base": 3000.0, "mark": [1.0, 0.67, -1.0]}], False)
    blob = p.to_json()
    q = rp.RangeProgress.from_json(blob)
    assert q.damage == p.damage
    blob["damage"]["nope/door"] = {"carry": 0.5, "marks": []}
    blob["damage"]["s2/glass"] = {"carry": "x"}
    blob["damage"]["s4/bricks"]["carry"] = 9.0
    q = rp.RangeProgress.from_json(blob)
    assert set(q.damage) == {"s1/door", "s4/bricks"} and q.damage["s4/bricks"]["carry"] == rhit.CARRY_MAX
    # Only the cleared stage becomes whole
    p.note_damage("s1", [], True)
    assert "s1/door" not in p.damage and "s4/bricks" in p.damage
    assert p.damage_of("s4") == {"bricks": p.damage["s4/bricks"]}


def test_a_failed_try_cracks_the_door_and_the_next_equal_try_breaks_it() -> None:
    rig = StageRig(carry=True)
    rig.stage(0, {})
    rw = rig.rw
    # Body 2 with no ring-out split (2026-12-09): 0.54 gives 0.95 of the door's need, and the second
    # try clears (820 N over 799 N). At 0.5 (Body 1 and Body 2 before) the first try gives 0.73 and
    # the second try stays short (874 N under 894 N)
    a = rig.launch("sling", 0.54, 20.0)
    assert a["result"] == "weak" and not a["gave"]
    need0 = a["goals"][0]["need_n"]
    assert need0 == 1200.0 and a["goals"][0]["force_n"] >= rhit.CRACK_MIN_SHARE * need0
    kept = rw.wallet.progress.damage["s1/door"]
    assert 0.0 < kept["carry"] <= rhit.CARRY_MAX and len(kept["marks"]) == 1
    rig.again()
    # Before the next launch the door shows its crack and needs less
    dmg = rw.scene()["damage"]["door"]
    assert dmg["carry"] == kept["carry"] and dmg["marks"] == kept["marks"] and dmg["share"] == 0.0
    assert abs(dmg["need_n"] - 1200.0 * (1.0 - kept["carry"])) < 0.1 and dmg["need_base"] == 1200.0
    b = rig.launch("sling", 0.54, 20.0)
    assert b["result"] == "clear" and b["goals"][0]["need_n"] < need0
    # The clear made the stage whole: the same launch is too weak again, as on the first try
    assert "s1/door" not in rw.wallet.progress.damage
    rig.again()
    assert "door" not in rw.scene()["damage"]
    c = rig.launch("sling", 0.54, 20.0)
    assert c["result"] == "weak" and c["goals"][0]["need_n"] == need0
    assert abs(c["goals"][0]["force_n"] - a["goals"][0]["force_n"]) < 1.0


def test_a_soft_hit_carries_nothing() -> None:
    rig = StageRig(carry=True)
    rig.stage(0, {})
    for _ in range(3):
        r = rig.launch("sling", 0.4, 20.0)
        assert r["result"] == "weak"
        assert r["goals"][0]["force_n"] < rhit.CRACK_MIN_SHARE * 1200.0, r["goals"]
    assert rig.rw.wallet.progress.damage == {}
    rig.again()
    assert rig.rw.scene()["damage"] == {}


def test_the_save_brings_the_cracks_back() -> None:
    rig = StageRig(carry=True)
    rig.stage(0, {})
    rig.launch("sling", 0.5, 20.0)
    blob = rig.rw.wallet.to_json()
    assert blob["progress"]["damage"]["s1/door"]["carry"] > 0.0
    # A new session: the wallet comes back with the damage, and the door shows it before a launch
    rig2 = StageRig(carry=True)
    r = rig2.p.command({"cmd": "range_restore", "wallet": blob})
    assert r["result"]["wallet"] is True
    rig2.p.command({"cmd": "range_level", "level": 0})
    dmg = rig2.rw.scene()["damage"]["door"]
    assert dmg["carry"] == blob["progress"]["damage"]["s1/door"]["carry"] and dmg["need_n"] < 1200.0
    # The wallet alone keeps it too
    w = RangeWallet()
    assert w.restore(blob) and w.progress.damage == rig.rw.wallet.progress.damage


def test_the_test_rig_measures_whole_barriers() -> None:
    """The stage proofs sweep many launches: with the hook ``carry: False`` each one starts whole."""
    rig = StageRig()
    rig.stage(0, {})
    a = rig.launch("sling", 0.5, 20.0)
    b = rig.launch("sling", 0.5, 20.0)
    assert a["result"] == b["result"] == "weak" and rig.rw.wallet.progress.damage == {}
