"""Runs with picks: the run's rules and the powers' table (server/range_run.py, server/range_powers.py).

No physics here: the powers act in the solver through server/range_world.py, and the page plays them.
"""

from __future__ import annotations

from server import range_powers as pw
from server import range_run as rr


def test_the_table_has_twenty_powers_or_more_and_each_has_a_picture():
    assert len(pw.POWERS) >= 20
    for p in pw.POWERS:
        assert p["look"], p["id"]
        assert 1 <= len(p["words"].split()) <= 5, p["words"]
    # Each power of a run is in the start pool or in the unlock order, one time (the powers of his
    # track act on his machine: server/track_picks.py)
    ids = [p["id"] for p in pw.POWERS if not p.get("track")]
    assert sorted(ids) == sorted([*pw.START_POOL, *pw.UNLOCK_ORDER])


def test_powers_stack_and_stay_in_bounds():
    fx = pw.fx_of(["puffed", "helium"])
    assert fx.air <= 2.0
    assert abs(pw.fx_of(["lead", "feather"]).mass - 2.0 * 0.6) < 1e-9
    # Some powers are good at one thing and bad at another (the tags say so on the card)
    assert sum(1 for p in pw.POWERS if any(t.startswith("-") for t in p["tags"])) >= 5


def test_five_pairs_or_more_do_what_neither_does_alone():
    names = {c["name"] for c in pw.COMBOS}
    assert len(names) >= 5
    assert [c["name"] for c in pw.combos_of(["pancake", "icy"])] == ["Hockey Puck"]
    assert pw.combos_of(["pancake"]) == []
    # The Superball pair has its own kicks: more than the Pogo alone
    assert len(pw.fx_of(["bouncy", "pogo"]).pogo) > len(pw.fx_of(["pogo"]).pogo)


def test_the_first_run_starts_at_the_first_stage_and_the_chain_gets_harder():
    rm = rr.RunMode()
    rm.begin(17)
    assert rm.state == "play" and rm.chain[0] == rr.FIRST_CHALLENGE
    tiers = [rr.CHALLENGE[k]["tier"] for k in rm.chain]
    assert tiers == sorted(tiers) and len(tiers) == len(rr.RUN_LENGTH_TIERS)
    for seed in range(40):
        rm.begin(seed)
        assert sum(1 for k in rm.chain if k.startswith("far")) <= 1


def test_a_clear_gives_three_powers_and_three_misses_end_the_run():
    rm = rr.RunMode()
    rm.begin(5)
    j = rm.judge({"result": "clear", "measures": {}})
    assert j["cleared"] and rm.state == "pick" and len(rm.offer) == rr.OFFER
    pid = rm.offer[0]
    assert rm.pick(pid) and rm.state == "play" and rm.index == 1 and rm.powers == [pid]
    for _ in range(rm.tries_max()):
        rm.judge({"result": "ko", "gave": [["head", "crush"]], "measures": {}})
    assert rm.state == "over" and rm.cleared == 1
    assert rm.pay_cents == int(rr.PAY_TIER[rr.CHALLENGE[rm.chain[0]]["tier"]] * 100)
    assert rm.runs == 1 and rm.best == 1


def test_a_far_challenge_needs_its_distance_and_a_whole_boop():
    rm = rr.RunMode()
    rm.begin(5)
    rm.chain[0] = "far35"
    assert not rm.judge({"result": "field", "measures": {"distance_m": 30.0}})["cleared"]
    assert not rm.judge({"result": "ko", "gave": [["head", "crush"]], "measures": {"distance_m": 60.0}})["cleared"]
    assert rm.judge({"result": "field", "measures": {"distance_m": 40.0}})["cleared"]


def test_what_stays_between_runs():
    rm = rr.RunMode()
    rm.begin(3)
    for _ in range(4):
        rm.judge({"result": "clear", "measures": {"distance_m": 1000.0}})  # a clear of a stage or of a far challenge
        if rm.state == "pick":
            rm.pick(rm.offer[0])
    rm.quit()
    assert rm.state == "over" and rm.cleared == 4
    assert rm.new_powers and len(rm.pool()) == len(pw.START_POOL) + rm.unlocked
    # A good best run gives a pick at the start of each run
    rm.close()
    rm.begin(4)
    assert rm.state == "pick" and rm.offer_start and len(rm.offer) == rr.OFFER
    # The browser's save brings the meta back (the larger of each number)
    other = rr.RunMode()
    assert other.restore(rm.meta_json())
    assert other.best == rm.best and other.unlocked == rm.unlocked and other.runs == rm.runs
