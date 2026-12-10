"""The Range's prices and pay, proved by a simulated player (tests/server/range_economy.py).

The rules (the progression brief of 2026-12-08, docs/RANGE.md section 7):

1. A first-time player buys the first item after 1 or 2 runs.
2. An average run pays 35 % to 60 % of the next useful item: on the track (stage 1 to the Brick
   Viaduct) a player buys an item each 1.7 to 2.9 runs.
3. No item needs more than 5 runs of saving. The 2 or 3 dream items are the last gear buys.
   (Until machine-2 they took 6 to 8 runs of saving. His track pays by distance now, and a far
   flight buys a dream item in a run or two: the long goals are the machine's dear steps,
   server/machine.py STEPS.)
4. No stage is a dead end: a player with no skill growth clears the whole track by buying.
5. A buy never makes his next try worse on the stage that he plays (2026-12-08: the play-through
   bought the Super Coil, and the pull that worked knocked Boop out at the launch). Since the hurt
   window (docs/worklog/opus-hurt-window.md) the launch is gentle and a too-hard pull hurts him at
   the wall: the model holds stage 4 to its measured wall limit (range_economy.WALL_HURT).

The poses are unlocks (the owner, 2026-12-09): each player buys the four poses and plays their
stages on his way (range_economy.POSE_STAGES). The rules above hold for that way.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import range_economy as eco  # noqa: E402

from server import range_flight as rf  # noqa: E402
from server import range_levels as rl  # noqa: E402
from server import range_progress as rp  # noqa: E402
from server.range_wallet import RangeWallet  # noqa: E402

TRACK = [*(row["key"] for row in rl.LEVELS), "viaduct"]


@pytest.fixture(scope="module")
def journeys() -> dict[str, eco.Journey]:
    return {name: eco.play(name) for name in eco.PERSONAS}


def test_a_first_time_player_buys_the_first_item_after_one_or_two_runs(journeys: dict[str, eco.Journey]) -> None:
    for name, j in journeys.items():
        assert j.buys and 1 <= j.buys[0]["run"] <= 2, f"{name}: first buy at run {j.buys[0]['run'] if j.buys else 0}"


def test_an_average_run_pays_35_to_60_percent_of_the_next_useful_item(journeys: dict[str, eco.Journey]) -> None:
    for name, j in journeys.items():
        s = eco.summary(j)
        # A buy each 1.7 to 2.9 runs is a run that pays 35 % to 60 % of an item
        assert 1.0 / 0.60 <= s["runs_per_buy"] <= 1.0 / 0.35, f"{name}: {s['runs_per_buy']} runs for each buy on the track"


def test_no_item_needs_more_than_five_runs_and_the_dream_items_come_last(journeys: dict[str, eco.Journey]) -> None:
    dream_rows = {(key, int(row["dream"])) for key, row in rp.KIT.items() if row.get("dream")}
    assert 2 <= len(dream_rows) <= 3
    for name, j in journeys.items():
        assert j.all_bought_at > 0, f"{name}: did not buy all the kit in {len(j.rows)} runs"
        for b in j.buys:
            assert b["gap"] <= 5, f"{name}: {b['name']} took {b['gap']} runs of saving"
        assert {(b["key"], b["level"]) for b in j.buys if b["dream"]} == dream_rows
        assert all(b["dream"] for b in j.buys[-len(dream_rows):]), f"{name}: a dream item came before the end"
        # Each tier of each row was a buy (none is out of reach)
        assert len(j.buys) == sum(1 for row in rp.KIT.values() for _v, p in row["tiers"][1:] if p)


def test_no_stage_is_a_dead_end_for_a_player_with_no_skill_growth(journeys: dict[str, eco.Journey]) -> None:
    j = journeys["no_growth"]
    assert [k for k in TRACK if k in j.cleared_at] == TRACK, f"cleared: {j.cleared_at}"
    assert j.track_runs <= 40
    # He never gets better: he moves on with what he buys, and with the damage that the barriers keep
    assert eco.PERSONAS["no_growth"]["learn"] == 0.0
    # No stage takes a player more than 8 runs (the detours to the Field count). The stages of the
    # poses are stages of his way: the count is from one clear to the next, in the order of his clears
    for name, jj in journeys.items():
        assert set(eco.POSE_STAGES) <= set(jj.cleared_at), f"{name}: {jj.cleared_at}"
        last = 0
        for key, at in sorted(jj.cleared_at.items(), key=lambda kv: kv[1]):
            assert at - last <= 8, f"{name}: {key} took {at - last} runs"
            last = at


def test_a_buy_never_makes_the_next_try_worse_on_the_stage_that_he_plays(journeys: dict[str, eco.Journey]) -> None:
    """The rule of a buy. Each buy of each journey: his next try on the stage that he plays, with
    the kit before the buy and with the kit after it. The try after it is never a lower result (a
    knock-out is under a weak try, a weak try is under a clear), and never less force."""
    for name, j in journeys.items():
        assert eco.worse_buys(j) == [], f"{name}: {eco.worse_buys(j)}"
        checked = [b for b in j.buys if b["before"] and b["after"]]
        assert len(checked) >= 9, f"{name}: the rule looked at {len(checked)} buys on the track"
        # He reads the gauge: no run of the journey is a knock-out at the launcher
        assert all(b["after"]["why"] != "launch" for b in checked)
    # The side stage on the way changes nothing in the rule
    for name in eco.PERSONAS:
        assert eco.worse_buys(eco.play(name, side=True)) == [], name


def test_the_rule_of_a_buy_finds_the_fault_of_the_play_through() -> None:
    """The rule has teeth. The player of the play-through: the Heavy Coil and the Puffy Vest on
    stage 5, a pull of 0.8, and no hurt zone on the gauge. The Super Coil made his pull a knock-out
    at the launch. On Body 2 (2026-12-09, docs/worklog/opus-body-2.md) it does so again, through his
    legs (Body 1 after the hurt window: the coil left that pull whole). With the gauge he keeps the
    speed that worked. The card offers the Spring Guards first, and the coil says that they hold it."""
    who = {"aim": 1.0, "learn": 0.0, "soft": False}  # the pull that the stage was built for
    s5 = rl.LEVELS[4]
    kit = {"sling": 1, "cannon": 2, "helmet": 2, "kneepads": 1, "chestpad": 1}
    before = eco.attempt(who, s5, kit, 0, gauge=False)
    assert before["result"] == "clear" and before["pull"] == pytest.approx(0.8)
    for coil in (3, 4):  # the Super Coil and the Comet Coil
        after = eco.attempt(who, s5, {**kit, "cannon": coil}, 0, gauge=False)
        assert (after["result"], after["why"]) == ("ko", "launch") and after["part"] in ("leg_l", "leg_r"), coil
        assert after["pull"] == pytest.approx(0.8), "he keeps his pull on the new launcher"
        assert eco.RANK[after["result"]] < eco.RANK[before["result"]]
        # With the hurt zone on the gauge he stops under it: the same result, at a lower pull of the new scale
        seen = eco.attempt(who, s5, {**kit, "cannon": coil}, 0, gauge=True)
        assert seen["result"] == "clear" and seen["pull"] < 0.8 and seen["f"] >= 1.0 - 1e-9, coil
    # The buy that the card offers in its place (the Spring Guards) keeps the clear
    assert eco.attempt(who, s5, {**kit, "kneepads": 2}, 0, gauge=False)["result"] == "clear"
    last = {"pull": before["pull"], "angle_deg": before["angle_deg"]}
    use = rp.launcher_use(kit, "cannon", last)
    assert use is not None and not use["use"] and use["pull_hurt"] and use["held"] == "kneepads"
    # The card of that player: the kneepads are the first offer, and the coil comes after them
    p = rp.RangeProgress(cleared={f"s{i}": 1 for i in range(1, 5)})
    p.levels.update(kit)
    p.settle({"level": "s5", "result": "weak", "share": 0.6, "launcher": "cannon", "measures": {"distance_m": 20.0}, "launch": last})
    keys = [o["key"] for o in p.next_buys(9999.0, n=9)]
    assert keys[0] == "kneepads" and keys.index("kneepads") < keys.index("cannon"), keys


def test_the_field_pays_for_distance_and_airtime() -> None:
    # The bands still pay the measures of the other courses
    bands = [[100.0, 0.5], [300.0, 0.2], [1.0e9, 0.1]]
    assert rp.band_pay(0.0, bands) == 0.0
    assert rp.band_pay(60.0, bands) == pytest.approx(30.0)
    assert rp.band_pay(250.0, bands) == pytest.approx(50.0 + 30.0)
    assert rp.band_pay(1300.0, bands) == pytest.approx(50.0 + 40.0 + 100.0)
    # His track (machine-2): $ = PAY_K * distance ^ PAY_POW, and a little for each second in the air
    from server import machine as mc

    rec = {"level": "field", "result": "field", "measures": {"distance_m": 245.0, "air_time_s": 20.0}}
    pay = rp.run_pay(rec, 0)
    assert [x.kind for x in pay.lines] == ["distance", "air"]
    assert pay.total == pytest.approx(round(mc.PAY_K * 245.0**mc.PAY_POW) + round(mc.PAY_AIR_PER_S * 20.0))
    # A longer flight pays more, and each next metre pays less
    far = rp.run_pay({**rec, "measures": {"distance_m": 900.0, "air_time_s": 90.0}}, 0).total
    assert pay.total < far < pay.total * 900.0 / 245.0
    # A flight that ends hurt pays a share. A hop under the void distance pays nothing.
    hurt = rp.run_pay({**rec, "result": "ko", "part": "pelvis"}, 0).total
    assert 0.0 < hurt < pay.total
    assert rp.run_pay({**rec, "measures": {"distance_m": 1.0, "air_time_s": 0.2}}, 0).total == 0.0
    # The Field's pay does not grow with clears (it has no goal)
    assert rp.run_pay(rec, 5).total == pay.total


def test_the_viaduct_is_stage_seven_with_a_wall_prize() -> None:
    p = rp.RangeProgress()
    # Your Track (machine-1, 2026-12-10): his track is open from the start, the Viaduct is not
    assert not p.course_open("viaduct") and p.course_open("field")
    for row in rl.LEVELS[:2]:
        p.cleared[row["key"]] = 1
    assert p.course_open("field") and not p.course_open("viaduct")
    for row in rl.LEVELS:
        p.cleared[row["key"]] = 1
    assert p.course_open("viaduct")
    pay = p.settle({"level": "viaduct", "launcher": "cannon", "result": "clear", "share": 1.0, "measures": {"distance_m": 120.0}})
    prize = sum(x.dollars for x in pay.lines if x.kind != "medal")  # the medals of the run pay apart
    assert prize == rf.LONG_COURSES["viaduct"]["pay"]["first"] and p.cleared["viaduct"] == 1
    assert p.walls == rl.level_count()  # the six stages still count the open stages
    # A failed try on the Viaduct pays more than a repeat of the Big Wall
    v = rf.LONG_COURSES["viaduct"]["pay"]
    assert v["rate"] * rp.SHARE_MIN > rl.LEVELS[-1]["pay"]["repeat"]


def test_the_card_offers_what_the_stage_needs_and_wings_only_for_a_course() -> None:
    p = rp.RangeProgress()
    for row in rl.LEVELS[:3]:
        p.cleared[row["key"]] = 1
    p.levels.update({"helmet": 1, "kneepads": 1})
    p.last_level, p.last_fail, p.last_launcher = "s4", "weak_cannon", "cannon"
    # Stage 4 was built for the Heavy Coil and the Puffy Vest: they come before the cheaper Thick Band.
    # The body comes before the power (2026-12-08): the vest first, and the coil right after it
    keys = [o["key"] for o in p.next_buys(0.0, n=3)]
    assert keys[:2] == ["chestpad", "cannon"]
    # With the vest on, the coil is the first offer
    p.levels["chestpad"] = 1
    assert p.next_buys(0.0, n=1)[0]["key"] == "cannon"
    p.levels["chestpad"] = 0
    assert "glide" not in [o["key"] for o in p.next_buys(9999.0, n=9)]  # a short stage: no wings
    # After a flight on the Field the card offers what flies farther, when the wallet holds it.
    # Wings act in a spread: the card offers them to a player who owns the Spread
    p.last_level, p.last_fail = "field", "far"
    assert not p.can_buy("glide") and p.next_buys(400.0, n=1)[0]["key"] != "glide"
    p.levels["pose_spread"] = 1
    assert p.next_buys(400.0, n=1)[0]["key"] == "glide"
    assert p.can_buy("glide")
    # No long course is open: the wings are not for sale
    assert not rp.RangeProgress().can_buy("glide")


def test_the_card_does_not_offer_a_stronger_band_on_the_skylight_stage() -> None:
    """Stage 2 was built for the plain Sling. A stronger band flies over its glass at the old pull
    (the scripted new player of range_proof.py bought it there and stayed stuck)."""
    p = rp.RangeProgress(cleared={"s1": 1})
    p.settle({"level": "s2", "result": "weak", "share": 0.5, "launcher": "sling", "measures": {"distance_m": 9.0}})
    assert "sling" not in [o["key"] for o in p.next_buys(9999.0, n=9)]
    assert p.can_buy("sling")  # the Shop still sells it
    # On stage 1 the Thick Band answers a weak run
    q = rp.RangeProgress()
    q.settle({"level": "s1", "result": "weak", "share": 0.5, "launcher": "sling", "measures": {"distance_m": 9.0}})
    assert q.next_buys(9999.0, n=1)[0]["key"] == "sling"


def test_the_wallet_sends_each_pay_line_with_its_measure() -> None:

    w = RangeWallet()
    w.progress.cleared.update({"s1": 1, "s2": 1})
    last = w.settle({"level": "field", "launcher": "cannon", "result": "field", "measures": {"distance_m": 245.0, "air_time_s": 20.0}})
    # The run's own lines first, then the new medals (kind "medal": the key is the track, the value the tier)
    assert [(x["kind"], x["value"]) for x in last["lines"] if x["kind"] != "medal"] == [("distance", 245.0), ("air", 20.0)]
    assert [(x["kind"], x["key"], x["value"]) for x in last["lines"][2:]] == [
        ("medal", "distance", 1.0), ("medal", "distance", 2.0), ("medal", "air", 1.0), ("medal", "air", 2.0), ("medal", "landing", 1.0)]
    assert last["total_cents"] == sum(x["cents"] for x in last["lines"]) == w.cents
    fail = w.settle({"level": "s3", "launcher": "cannon", "result": "weak", "share": 0.64, "measures": {"distance_m": 9.0}})
    assert fail["lines"][0]["kind"] == "test" and fail["lines"][0]["value"] == 0.64


def test_each_shelf_of_the_shop_has_four_tiers_in_rising_price_and_value() -> None:
    """The shop shows one shelf for each row (client/src/range_shop.js): yours, next, later."""
    for key, row in rp.KIT.items():
        if row["kind"] == "pose":
            assert len(row["tiers"]) == 2 and row["tiers"][1][1] > 0.0, key  # a pose is one buy
            continue
        # A launcher and the wings have four tiers. Body gear has nothing and three tiers.
        assert len(row["tiers"]) - rp.wear_min(key) == 4, key
        prices = [p for _v, p in row["tiers"][1:] if p]
        assert prices == sorted(prices) and len(set(prices)) == len(prices), f"{key}: the prices rise: {prices}"
        values = [v for v, _p in row["tiers"]]
        assert values == sorted(values) and len(set(values)) == len(values), f"{key}: each tier is more than the one before: {values}"
        assert len(row["tier_names"]) == len(row["tiers"]), key
    by = {r["key"]: r for r in RangeWallet().payload()["kit"]}
    # The payload marks the dream items for the shelf: the third tier of each body gear
    for key in ("helmet", "kneepads", "chestpad"):
        assert [t["dream"] for t in by[key]["tiers"]] == [False, False, False, True], key
    assert not any(t["dream"] for t in by["sling"]["tiers"] + by["cannon"]["tiers"] + by["glide"]["tiers"])
    assert by["cannon"]["tiers"][4]["name"] == "Comet Coil" and rp.kit_value("cannon", 4) == 37.0
    assert by["glide"]["tiers"][3]["name"] == "Comet Wing" and rf.glide_spec(3)["name"] == "Comet Wing"
    # The Comet Wing has no more parasitic drag than the Stunt Glider, and a longer wing
    g2, g3 = rf.glide_spec(2), rf.glide_spec(3)
    assert g3["S"] * g3["cd0"] <= g2["S"] * g2["cd0"] and g3["AR"] > g2["AR"] and g3["S"] > g2["S"]


def test_the_table_of_the_report_prints() -> None:
    text = eco.table(eco.play("average"))
    assert text.splitlines()[0].split()[:3] == ["run", "where", "result"]
    assert "Hard Hat" in text and "viaduct" in text and "field" in text


@pytest.mark.parametrize("persona", sorted(eco.PERSONAS))
def test_the_goal_ladders_give_a_medal_often_and_do_not_replace_the_pay(persona: str) -> None:
    """The medals of the simulated player (server/range_goals.py). A medal is news, not income: the
    first one comes in the first three runs, no long row of runs is without one on the track, and
    all the medals of the track pay less than a tenth of what the track's kit costs."""
    j = eco.play(persona)
    s = eco.summary(j)
    assert 1 <= s["first_medal_run"] <= 3, s
    assert s["medals_track"] >= 8, s
    track_medals = [r.run for r in j.rows if r.medals and r.run <= j.track_runs]
    gaps = [b - a for a, b in zip([0, *track_medals], track_medals)]
    assert max(gaps) <= 8, f"{persona}: {max(gaps)} runs on the track with no medal"
    prices = sum(b["price"] for b in j.buys if b["run"] <= j.track_runs)
    assert s["medal_pay_track"] <= 0.10 * prices, s
    # The top medals stay as far goals: he does not have all 16 at his last buy. The 16 are the
    # medals of the four tracks of before the Far Field (2026-12-09): the check on them is as it was.
    far = sum(" track medal" in m for r in j.rows for m in r.medals)  # (Your Track, 2026-12-10: was "Far Field")
    moves = sum("moves" in m for r in j.rows for m in r.medals)
    assert s["medals"] - far - moves < 16, s
    # The Moves track (the pose stages, a sixth one): he has its four medals when he cleared each stage
    assert moves == 4, s
    # The Far Field's own track (a fifth one): its top medal stays a far goal too
    assert 1 <= far < 4, s


@pytest.mark.parametrize("persona", tuple(eco.PERSONAS))
def test_a_player_who_also_clears_the_greenhouse_keeps_each_rule(persona: str) -> None:
    # The Greenhouse (the toy box) is a side stage: it opens with the clear of stage 3 and pays as a
    # stage. A player who clears it on the way keeps the rules of the track
    j = eco.play(persona, side=True)
    s = eco.summary(j)
    assert "greenhouse" in j.cleared_at and j.track_runs > 0, s
    assert 1.0 / 0.60 <= s["runs_per_buy"] <= 1.0 / 0.35, s
    assert s["gap_max"] <= 5, s
    assert s["buy_order"][-len(s["dream_gaps"]):] == list(s["dream_gaps"]), s  # the dream items last
    assert j.all_bought_at > 0, s


@pytest.mark.parametrize("side", (False, True))
@pytest.mark.parametrize("persona", tuple(eco.PERSONAS))
def test_a_player_buys_each_pose_and_clears_its_stage_and_keeps_each_rule(persona: str, side: bool) -> None:
    # The poses (2026-12-09) are unlocks: the Spread is the first buy, and the stage after each buy
    # teaches the pose. A player who clears the stages of the poses on his way, with the Greenhouse
    # or without it, keeps the rules of the track as they are written
    j = eco.play(persona, side=side)
    s = eco.summary(j)
    at = {k: j.cleared_at.get(k, 0) for k in eco.POSE_STAGES}
    assert all(at.values()), s
    # The teachers come in the order of the poses, and the two ball stages after stage 4
    assert at["updraft"] < at["wallkick"] < at["gong"] < at["float"], s
    assert j.cleared_at["s4"] < at["backdoor"] < at["highpad"], s
    bought = {b["key"]: b["run"] for b in j.buys}
    assert j.buys[0]["key"] == "pose_spread"
    for pose, stage in zip(rp.POSES, ("updraft", "wallkick", "gong", "float")):
        assert bought[pose] < at[stage], (pose, s)  # the buy opens the stage
    assert bought["pose_spread"] < bought["pose_ball"] < bought["pose_brace"] < bought["pose_air"]
    assert j.track_runs > 0, s
    assert 1.0 / 0.60 <= s["runs_per_buy"] <= 1.0 / 0.35, s
    assert s["gap_max"] <= 5, s
    assert s["buy_order"][-len(s["dream_gaps"]):] == list(s["dream_gaps"]), s  # the dream items last
    assert j.all_bought_at > 0, s
    assert eco.worse_buys(j) == [], s
    # The money of the two ball stages is a stage's money: its first clears are between stage 4 and stage 5
    firsts = [rf.LONG_COURSES[k]["pay"]["first"] for k in ("backdoor", "highpad")]
    assert firsts == sorted(firsts) and rl.LEVELS[3]["pay"]["first"] < firsts[0] and firsts[-1] < rl.LEVELS[4]["pay"]["first"]
    # A stage that teaches lends its kit: a small prize, under the prize of the wall stage 4
    teach = [rf.LONG_COURSES[k]["pay"]["first"] for k in ("updraft", "wallkick", "gong", "float")]
    assert teach == sorted(teach) and teach[-1] < rl.LEVELS[3]["pay"]["first"]
    assert rf.LONG_COURSES["wallkick"]["pay"]["first"] < rl.LEVELS[1]["pay"]["first"]


def test_a_player_who_skips_the_poses_still_clears_the_track() -> None:
    """The stages of the track need no pose. (He does not buy all the kit: the Ball, the Brace and
    the Balloon are for sale after the stages that he skips.)"""
    j = eco.play("no_growth", poses=False, end_game=False)
    assert [k for k in TRACK if k in j.cleared_at] == TRACK and not any(k in j.cleared_at for k in eco.POSE_STAGES)
