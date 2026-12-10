"""Where the four concepts meet (docs/worklog/join-1.md): his track, the wreck yards, the runs with
picks and the flight that he steers. Each test holds one fault that the first play of the joined
build found.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from range_rig import StageRig  # noqa: E402

from server import range_flight as rf  # noqa: E402
from server import range_run as rr  # noqa: E402


def test_a_wreck_yard_leaves_no_blocks_on_his_track() -> None:
    # The blocks of Tower Row stood on his track after the yard, and Boop hit them in flight
    rig = StageRig()
    rig.p.command({"cmd": "range_level", "course": "w1"})
    rig.p.wait(0.1)
    assert rig.rw.course == "w1" and rig.rw.wreck.on and rig.rw.wreck.n > 0
    rig.p.command({"cmd": "range_level", "course": "field"})
    rig.p.wait(0.1)
    assert rig.rw.course == "field"
    assert not rig.rw.wreck.on and rig.rw.wreck.n == 0


def test_a_run_lends_a_bare_track() -> None:
    # A run's Far Field challenge is on his track: his own machine stays out of it, and a run does
    # not change his machine
    rig = StageRig()
    rw = rig.rw
    rig.p.command({"cmd": "range_level", "course": "field"})
    ok, *_ = rw._machine_command("machine_place", {"key": "kicker", "x": 12.0, "h": 0.0, "a": 40.0})
    assert ok and len(rw._machine_scene()["pieces"]) == 1
    rig.p.command({"cmd": "range_run", "op": "test", "chain": ["far35"], "powers": []})
    rig.p.wait(0.1)
    assert rw.runmode.active and rw.course == "field"
    assert rw._machine_scene()["pieces"] == [] and rw._machine_scene()["trace"] is None
    ok, *_ = rw._machine_command("machine_place", {"key": "spring", "x": 20.0, "h": 0.0, "a": 0.0})
    assert not ok
    # After the run his machine is his again
    rig.p.command({"cmd": "range_run", "op": "quit"})
    rig.p.command({"cmd": "range_run", "op": "close"})
    rig.p.wait(0.1)
    assert not rw.runmode.active and len(rw._machine_scene()["pieces"]) == 1


def test_each_wreck_yard_is_a_challenge_of_the_runs() -> None:
    yards = [k for k, row in rf.LONG_COURSES.items() if row.get("wreck")]
    assert len(yards) == 6
    for k in yards:
        ch = rr.CHALLENGE[k]
        assert ch["course"] == k and ch["kit"].get("cannon", 0) >= 1  # two yards need the cannon
