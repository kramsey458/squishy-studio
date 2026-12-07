"""The progress ramp (docs/GAME.md §10, server/ramp.py): upgrades, ranks, goals,
the record book, runs of a mode with measures (the Range), and the play log."""
from __future__ import annotations

import math
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from server.economy import CALIBRATION, Economy, load_save, make_save, parse_run_record  # noqa: E402
from server.ramp import (  # noqa: E402
    UPGRADES,
    Ramp,
    RampState,
    series_125,
    short_number,
    stars_125,
    upgrade_price,
)
from server.protocol import ALL_TOOLS  # noqa: E402

RANGE = {"distance_m": 42.0, "max_height_m": 3.1, "top_speed_mps": 9.5, "air_time_s": 2.2, "bounces": 4, "peak_force_n": 1800.0}


def test_short_numbers_stay_short_with_no_end():
    assert short_number(7) == "7"
    assert short_number(950) == "950"
    assert short_number(1234) == "1.2k"
    assert short_number(34_000) == "34k"
    assert short_number(5.6e6) == "5.6M"
    assert short_number(1.2e9) == "1.2B"
    assert short_number(3.4e12) == "3.4T"
    assert short_number(1.2e18) == "1.2e18"
    assert all(len(short_number(10.0**k * 1.37)) <= 6 for k in range(0, 30))


def test_the_125_scale_has_no_end():
    assert series_125(10.0, 7) == [10, 25, 50, 100, 250, 500, 1000]
    assert stars_125(10.0, 9.9) == 0
    assert stars_125(10.0, 10.0) == 1
    assert stars_125(10.0, 42.0) == 2
    assert stars_125(10.0, 500.0) == 6
    assert stars_125(10.0, 1e9) == 25


def test_prices_rise_and_read_short():
    for key in UPGRADES:
        prices = [upgrade_price(key, lv) for lv in range(40)]
        assert all(b > a for a, b in zip(prices, prices[1:]))
        assert all(math.isfinite(p) for p in prices)


def test_a_physical_upgrade_is_on_sale_only_when_the_backend_can_apply_it():
    r = Ramp(CALIBRATION, boosts=("prop_mass_scale",))
    keys = {row["key"] for row in r.upgrade_rows()}
    assert "mass" in keys and "pay" in keys and "combo" in keys
    assert "speed" not in keys and "gravity" not in keys and "spring" not in keys


def test_upgrades_never_pass_the_backend_limits():
    limits = {"prop_mass_max_kg": 15.0, "gravity_scale_min": 0.8, "spring_scale_max": 1.3}
    r = Ramp(CALIBRATION, limits=limits, boosts=("prop_mass_scale", "gravity_scale", "spring_scale"))
    r.state.levels = {"mass": 8, "gravity": 6, "spring": 6}
    b = r.boosts_now()
    assert b["gravity_scale"] == 0.8  # 1 - 0.05 * 6 = 0.7, clamped by the limit
    assert b["spring_scale"] == 1.3  # 1 + 0.1 * 6 = 1.6, clamped by the limit
    assert "Never more than 15 kg." in r.upgrade_hint("mass")
    assert "Never less than 0.8 times." in r.upgrade_hint("gravity")


def test_a_run_record_of_any_measure_gives_a_book_entry_goals_and_pay():
    e = Economy(ALL_TOOLS)
    # A failed try on stage 1 (docs/RANGE.md section 7: it pays the stage's rate times its share)
    rec = {"mode": "range", "level": "s1", "result": "weak", "share": 0.5, "measures": RANGE, "point": [3.0, 0.2, 0.0]}
    out = e.on_run(rec, sim_time=1.0, act_seq=1)
    assert out.rewards and out.rewards[0].kind == "run" and out.rewards[0].amount_cents > 0
    book = {row["key"]: row for row in e.ramp.book_rows(e.profile.records)}
    assert book["range.distance_m"]["stars"] == 2 and book["range.distance_m"]["next"] == 50
    assert book["range.distance_m"]["unit"] == "m" and book["range.distance_m"]["group"] == "range"
    # A name with no row in MEASURES works with no code: unit from its name, label from its words
    e.on_run({"mode": "range", "measures": {"wobble_hz": 12.0}}, sim_time=2.0, act_seq=2)
    book = {row["key"]: row for row in e.ramp.book_rows(e.profile.records)}
    assert book["range.wobble_hz"]["unit"] == "Hz" and book["range.wobble_hz"]["label"] == "Wobble"
    # A unit given in the record wins
    e.on_run({"mode": "range", "measures": {"spins": [3, "turns"]}}, sim_time=3.0, act_seq=3)
    assert e.ramp.book_unit("range.spins") == "turns"
    # A goal of the run slot asks for the next star of a measure
    run_goals = [g for g in e.ramp.state.goals if g.slot == "run"]
    assert len(run_goals) == 1
    text = e.ramp.goal_text(run_goals[0])
    assert "reach" in text


def test_a_run_goal_asks_for_the_next_distance_milestone_and_pays_when_reached():
    e = Economy(ALL_TOOLS)
    try1 = {"mode": "range", "level": "s1", "result": "weak", "share": 0.5}
    e.on_run({**try1, "measures": {"distance_m": 12.0}}, sim_time=1.0, act_seq=1)
    g = next(g for g in e.ramp.state.goals if g.slot == "run")
    assert g.thing == "range.distance_m" and e.ramp.reach_target(g) == 25.0
    assert e.ramp.goal_text(g) == "Farthest flight: reach 25 m"
    before = e.ledger.balance_cents
    out = e.on_run({**try1, "measures": {"distance_m": 30.0}}, sim_time=2.0, act_seq=2)
    assert any(n.kind == "goal" for n in out.news)
    # The Range carries all pay (docs/RANGE.md section 7): the goal is news, the run pays
    assert e.ledger.balance_cents > before


def test_one_act_pays_one_run_and_sandbox_pays_nothing():
    e = Economy(ALL_TOOLS)
    rec = {"mode": "range", "level": "s1", "result": "weak", "share": 0.5, "measures": RANGE}
    assert e.on_run(rec, sim_time=1.0, act_seq=5).rewards
    assert not e.on_run(rec, sim_time=2.0, act_seq=5).rewards
    money = e.ledger.balance_cents
    assert not e.on_run(rec, sim_time=3.0, act_seq=6, sandbox=True).events
    assert e.ledger.balance_cents == money


def test_a_bad_run_record_is_refused_and_pays_nothing():
    for bad in (
        None,
        {"mode": "Range!", "measures": {"distance_m": 3}},
        {"mode": "range", "measures": {}},
        {"mode": "range", "measures": {"distance_m": float("nan")}},
        {"mode": "range", "measures": {"distance_m": True}},
        {"mode": "range", "measures": {"Distance": 3}},
    ):
        assert parse_run_record(bad) is None
    e = Economy(ALL_TOOLS)
    assert not e.on_run({"mode": "range", "measures": {"distance_m": "far"}}, sim_time=1.0, act_seq=1).events
    assert e.ledger.balance_cents == 0


def test_runs_go_far_with_no_overflow():
    e = Economy(ALL_TOOLS)
    for i in range(200):
        e.on_run({"mode": "range", "measures": {"distance_m": 10.0 * 1.2**i}}, sim_time=float(i), act_seq=i + 1)
    assert e.ledger.balance_cents <= 10**15
    assert all(math.isfinite(v) for v in e.ramp.state.best.values())
    pay = e.ramp.scene_payload(e.profile.records)
    assert pay["runs"] == 200 and pay["modes"] == {"range": "The Range"}


def test_the_ramp_state_of_runs_survives_a_save():
    e = Economy(ALL_TOOLS)
    e.on_run({"mode": "range", "measures": {"spins": [3, "turns"], "distance_m": 60}}, sim_time=1.0, act_seq=1)
    blob = e.save()
    f = Economy(ALL_TOOLS)
    assert f.restore(blob, []).ok
    assert f.ramp.state.runs == 1
    assert f.ramp.book_unit("range.spins") == "turns"
    assert f.ramp.state.stars.get("range.distance_m") == 3
    assert RampState.from_json(blob["ramp"]).to_json() == blob["ramp"]
    ledger, profile = load_save(blob)
    assert make_save(ledger, profile)["money_cents"] == blob["money_cents"]


def test_the_play_log_has_one_line_per_active_minute_and_the_reader_prints_it():
    import base64
    import json

    from read_play_log import parse_save_text, table

    r = Ramp(CALIBRATION)
    t = 0.0
    for _ in range(int(150 / 0.1)):
        t += 0.1
        r.on_time(t, True)
    assert [int(line[0]) for line in r.state.log] == [1, 2]
    e = Economy(ALL_TOOLS)
    e.ramp.state.log = [[1.0, 12.5, 30.0, 1.0, 1.0], [2.0, 20.0, 41.0, 0.0, 2.0]]
    blob = e.save()
    text = "SQUISHY-SAVE-1 " + base64.b64encode(json.dumps(blob).encode()).decode()
    out = table(parse_save_text(text))
    assert out[1].split() == ["1", "12.50", "30", "1", "1"]
    assert "minute 2 $20.00" in out[3]
    # idle time adds no line
    r2 = Ramp(CALIBRATION)
    for k in range(1, 2000):
        r2.on_time(k * 0.1, False)
    assert r2.state.log == []


# A save as the build before the ramp wrote it (version 1, 2026-12-06).
TODAY_V1 = {
    "format": "squishy-economy",
    "v": 1,
    "money_cents": 4250,
    "earned_cents": 9250,
    "spent_cents": 5000,
    "owned": [5],
    "records": {"force_n": 4422.66, "speed_ms": 11.43, "combo": 4.0, "flight_s": 2.4},
    "discoveries": ["hit:wall:leg", "ctx:air", "feat:force_2k", "with:ball:pinned"],
    "buddy": {"mood": 0.7, "memory": ["was thrown at the wall"]},
    "pet_name": "Boop",
}


def test_todays_save_loads_with_no_loss_and_its_old_records_do_not_pay_twice():
    e = Economy(ALL_TOOLS)
    free = sorted(e.catalog.free_ids())
    res = e.restore(dict(TODAY_V1), free)
    assert res.ok and 5 in res.unlocked
    blob = e.save()
    for k, v in TODAY_V1.items():
        if k != "v":
            assert blob[k] == v, k
    assert blob["v"] == 2 and "ramp" in blob
    # The stars that the old records reach count as given, with no pay
    assert e.ramp.state.stars.get("force_n") == 1  # 4.4 kN reaches the tier of 2 kN
    assert e.ramp.state.stars.get("flight_s") == 2  # 2.4 s reaches 1.5 s and 2 s
    # The ways it found count toward "Ways found in all" (the feat key is not a way)
    assert e.ramp.state.best.get("total_ways") == 3.0
    assert e.ledger.balance_cents == 4250
    assert len(e.ramp.state.goals) == 3


def test_export_then_import_gives_the_same_state():
    e = Economy(ALL_TOOLS)
    free = sorted(e.catalog.free_ids())
    e.restore(dict(TODAY_V1), free)
    e.ledger.credit(12345)
    e.ramp.state.levels["pay"] = 3
    e.ramp.state.push = 777.0
    e.on_run({"mode": "range", "measures": {"distance_m": 60}}, sim_time=1.0, act_seq=1)
    blob = e.save()
    f = Economy(ALL_TOOLS)
    assert f.restore(blob, free, replace=True).ok
    assert f.save() == blob
    assert f.ramp.pay_factor() == e.ramp.pay_factor()
