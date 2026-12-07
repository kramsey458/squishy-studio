"""Tests of the force economy (server/economy.py, docs/GAME.md).

Two kinds of test:

- Pure tests feed hand-made force reports to ``Economy.apply_report``. They
  are fast and exact.
- Stand-in tests drive the real ``ServerCore`` with the CPU stand-in through
  the wire messages (``economy_sim.Player``). They check the hook, the
  commands, the exploits and the fake-tool rule end to end.
"""
from __future__ import annotations

import dataclasses
import math
import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(REPO_ROOT / "tests" / "e2e"), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import protocol_ref as ref  # noqa: E402
from economy_sim import Player, make_core  # noqa: E402

from server.ramp import BOOK  # noqa: E402

from server.economy import (  # noqa: E402
    ECONOMY_VERSION,
    FEATS,
    RECORDS,
    SHOP,
    TUNING,
    BodySample,
    Catalog,
    Economy,
    ForceReport,
    ForceSample,
    TearSample,
    discovery_catalogue,
    discovery_name,
    load_save,
    make_save,
    reward_event,
)
from server.protocol import (  # noqa: E402
    ALL_TOOLS,
    BTN_ACT,
    EV_REWARD,
    EV_UNLOCK,
    REWARD_AIR,
    REWARD_COMBO,
    REWARD_COMBO_SHIFT,
    REWARD_TIER_SHIFT,
    REWARD_FRESH_SHIFT,
    REWARD_HIT,
    REWARD_IDLE,
    REWARD_NEW_WAY,
    REWARD_PUSH,
    REWARD_RECORD,
    REWARD_STRETCH,
    REWARD_TEAR,
    REWARD_TIRED,
    pack_snapshot,
    plane_party,
    prop_party,
)

DT = 1.0 / 60.0
WALL = plane_party(2)
FLOOR = plane_party(0)


# ---------------------------------------------------------------------------
# A hand-made physics stream
# ---------------------------------------------------------------------------


def hit(
    other: str = "wall",
    code: int = WALL,
    *,
    force: float = 2000.0,
    speed: float = 4.0,
    part: str = "head",
    normal: tuple[float, float, float] = (1.0, 0.0, 0.0),
) -> ForceSample:
    return ForceSample(
        body=0,
        other=other,
        other_code=code,
        impulse=force * DT,
        force=force,
        speed=speed,
        point=(0.0, 0.6, 0.0),
        normal=normal,
        part=part,
    )


@dataclasses.dataclass
class Sim:
    """A player and a body, one tick at a time, with no physics engine."""

    eco: Economy = dataclasses.field(default_factory=lambda: Economy(ALL_TOOLS))
    t: float = 0.0
    frame: int = 0
    seq: int = 0
    rewards: list = dataclasses.field(default_factory=list)

    def tick(
        self,
        samples=(),
        *,
        supported: bool = True,
        grabbed: bool = False,
        stretch: float = 0.0,
        active: bool = True,
        pinned: bool = False,
        gravity=(0.0, -9.81, 0.0),
        time_scale: float = 1.0,
        tears=(),
    ):
        self.frame += 1
        self.t += DT
        if active:
            self.seq += 1
        body = BodySample(
            body=0,
            mass=5.76,
            speed=1.0,
            centre=(0.0, 0.5, 0.0),
            grabbed=grabbed,
            supported=supported,
            stretch=stretch,
        )
        rep = ForceReport(
            frame=self.frame,
            sim_time=self.t,
            dt=DT,
            samples=tuple(samples),
            bodies=(body,),
            tears=tuple(tears),
            gravity=gravity,
            time_scale=time_scale,
            pinned=pinned,
            input_seq=self.seq,
        )
        got = self.eco.apply_report(rep).rewards
        self.rewards.extend(got)
        return got

    def wait(self, seconds: float, **kw):
        got = []
        for _ in range(int(round(seconds / DT))):
            got += self.tick(**kw)
        return got

    def strike(self, sample: ForceSample, **kw):
        """One short contact, then a quiet 0.25 s. Returns the rewards it paid."""
        got = self.tick([sample], **kw)
        got += self.wait(0.25, **kw)
        return got

    @property
    def money(self) -> float:
        return self.eco.ledger.balance_cents / 100.0


# ---------------------------------------------------------------------------
# The reward function
# ---------------------------------------------------------------------------


def test_same_reports_give_the_same_money():
    def play() -> list[tuple[int, int]]:
        s = Sim()
        for k in range(30):
            part = ("head", "torso", "arm")[k % 3]
            s.strike(hit(force=500.0 + 97.0 * k, part=part, normal=(1.0, 0.0, 0.0) if k % 2 else (0.0, 1.0, 0.0)))
        return [(r.amount_cents, r.reasons) for r in s.rewards]

    a, b = play(), play()
    assert a == b
    assert len(a) == 30


def test_the_same_hit_again_pays_less_and_recovers_with_time():
    s = Sim()
    pays = []
    for _ in range(8):
        s.wait(1.0)
        pays.append(s.strike(hit())[0])
    fresh = [r.fresh for r in pays]
    assert all(b < a for a, b in zip(fresh, fresh[1:]))
    assert pays[-1].amount_cents < 0.25 * pays[1].amount_cents
    assert pays[-1].reasons & REWARD_TIRED
    # Ten minutes of other play later, the old trick is fresh again.
    s.wait(600.0)
    again = s.strike(hit())[0]
    assert again.fresh > 0.9


def test_a_new_way_pays_more_than_a_repeat():
    def history() -> Sim:
        s = Sim()
        for _ in range(6):
            s.strike(hit())
            s.wait(0.5)
        return s

    same = history().strike(hit())[0]
    other = history().strike(hit("ball", prop_party(1), part="arm"))[0]
    assert other.fresh > 2.0 * same.fresh
    assert other.amount_cents > 2 * same.amount_cents
    assert other.reasons & REWARD_NEW_WAY


def test_a_discovery_pays_once_and_has_a_name():
    s = Sim()
    first = s.strike(hit())[0]
    s.wait(0.5)
    second = s.strike(hit())[0]
    assert "hit:wall:head" in first.discoveries
    assert first.reasons & REWARD_NEW_WAY
    assert not (second.reasons & REWARD_NEW_WAY)
    assert s.eco.profile.discoveries.count("hit:wall:head") == 1
    assert discovery_name("hit:wall:head") == "Head vs a wall"
    assert discovery_name("hit:push:leg") == "A push to the leg"
    assert discovery_name("ctx:air") == "A hit in mid-air"
    assert discovery_name("x:unknown") == "x:unknown"
    assert all(discovery_name(k) for k in discovery_catalogue())


def test_records_pay_by_how_much_they_improve():
    s = Sim()
    a = s.strike(hit(force=2000.0))[0]
    s.wait(0.5)
    b = s.strike(hit(force=1000.0, part="torso"))[0]
    s.wait(0.5)
    c = s.strike(hit(force=4000.0, part="arm"))[0]
    assert "force_n" in a.records
    assert "force_n" not in b.records
    assert "force_n" in c.records
    assert s.eco.profile.records["force_n"] == pytest.approx(4000.0)
    # Records of one act pay at most record_max_dollars_per_act.
    huge = Sim()
    r = huge.strike(hit(force=60000.0, speed=11.0))[0]
    base = TUNING["base_dollars"] * (60000.0 / TUNING["force_ref_n"]) ** TUNING["force_exponent"]
    cap = TUNING["record_max_dollars_per_act"]
    disc = TUNING["discovery_hit_dollars"]
    # A measure no longer pays a challenge: the record book's stars do (one prize event each act).
    assert r.amount_cents <= round((base + cap + disc) * 100) + 1


def test_one_act_gives_every_star_it_reaches_once():
    s = Sim()
    s.tick([hit(force=25000.0)])
    s.wait(0.25)
    stars = s.eco.ramp.state.stars
    # 2, 5, 10, 15 and 20 times force_ref_n: five stars from one hit of 25 kN
    assert stars.get("force_n") == 5
    before = s.eco.ledger.balance_cents
    acts = s.strike(hit(force=25000.0, part="torso"))
    assert s.eco.ramp.state.stars.get("force_n") == 5  # the same value again gives no star
    # The money is the act's own pay and no star prize (a goal or a rank may still come)
    assert not [n for n in s.eco.last_news if n.kind == "star"]
    assert s.eco.ledger.balance_cents - before >= sum(r.amount_cents for r in acts)


def test_combo_grows_caps_and_landings_are_not_part_of_it():
    s = Sim()
    others = [("wall", plane_party(2)), ("ball", prop_party(1)), ("crate", prop_party(2)), ("wall", plane_party(3))]
    combos = []
    for k in range(10):
        o, c = others[k % 4]
        combos.append(s.strike(hit(o, c, part=("head", "arm", "leg", "torso", "pelvis")[k % 5]), supported=False))
    got = [r[0] for r in combos if r]
    counts = [r.combo for r in got]
    assert counts[:4] == [1, 2, 3, 4]
    assert all(r.reasons & REWARD_COMBO for r in got[1:])
    mult_cap = TUNING["combo_max"]
    assert 1.0 + TUNING["combo_step"] * (max(counts) - 1) >= mult_cap  # the cap is reached
    # A landing keeps no combo: count 1 and no combo flag.
    s.wait(0.3, supported=False)
    land = s.strike(hit("floor", FLOOR, normal=(0.0, 1.0, 0.0)), supported=False)
    assert land and land[0].combo == 1 and not (land[0].reasons & REWARD_COMBO)


def test_airtime_before_a_hit_multiplies_it_and_finds_the_air_context():
    ground = Sim()
    g = ground.strike(hit())[0]
    air = Sim()
    air.wait(1.0, supported=False)
    a = air.strike(hit(), supported=False)[0]
    assert a.reasons & REWARD_AIR
    assert "ctx:air" in a.discoveries
    assert a.amount_cents > g.amount_cents


def test_resting_on_the_floor_never_pays():
    s = Sim()
    got = []
    for _ in range(600):  # 10 s of resting contact, a sample every tick
        got += s.tick([hit("floor", FLOOR, force=60.0, speed=0.9, normal=(0.0, 1.0, 0.0))])
    assert got == []


def test_a_landing_after_flight_pays():
    s = Sim()
    s.wait(0.5, supported=False)
    got = s.strike(hit("floor", FLOOR, force=900.0, speed=3.0, normal=(0.0, 1.0, 0.0)), supported=False)
    assert len(got) == 1 and got[0].reasons & REWARD_HIT


def test_exploit_holding_against_a_wall_pays_once():
    s = Sim()
    got = []
    for _ in range(600):  # 10 s pressed on a wall while held
        got += s.tick([hit(force=800.0, speed=1.0)], grabbed=True)
    assert len(got) == 1


def test_exploit_a_prop_stuck_inside_pays_once_even_when_its_contact_flickers():
    s = Sim()
    got = []
    for k in range(600):  # a contact on 2 ticks of 3, for 10 s
        got += s.tick([hit("crate", prop_party(4), force=900.0, speed=1.0, part="torso")] if k % 3 else [])
    assert len(got) == 1


def test_exploit_a_contact_that_repeats_by_itself_decays_to_nothing():
    s = Sim()
    for _ in range(150):  # a hit every 0.2 s for 30 s, the same way each time
        s.tick([hit(force=900.0)])
        s.wait(0.2)
    first = s.rewards[0].amount_cents
    late = sum(r.amount_cents for r in s.rewards if r.amount_cents and s.rewards.index(r) > 60)
    assert late < first * 0.05


def test_exploit_an_idle_fan_does_not_print_money():
    """Pushes keep coming, the player gives no input: pay fades out after the grace time."""
    s = Sim()
    by_window = []
    for w in range(9):  # 90 s, in windows of 10 s
        before = s.eco.ledger.earned_cents
        for k in range(20):  # a push every 0.5 s, from a turning fan
            ang = 0.3 * (w * 20 + k)
            n = (math.cos(ang), 0.0, math.sin(ang))
            s.tick([hit("push", 0, force=300.0, speed=1.6, part="torso", normal=n)], active=False)
            s.wait(0.5 - DT, active=False)
        by_window.append(s.eco.ledger.earned_cents - before)
    assert by_window[-1] <= max(1, by_window[0] // 50)
    assert s.eco.engine.attention(s.t) < 0.01
    # One input brings full attention back at once.
    s.tick(active=True)
    assert s.eco.engine.attention(s.t) == 1.0


def test_a_hit_with_no_player_input_for_long_pays_less_and_says_why():
    awake, idle = Sim(), Sim()
    awake.wait(40.0)
    idle.wait(40.0, active=False)
    a = awake.strike(hit("ball", prop_party(1), part="arm"))[0]
    b = idle.strike(hit("ball", prop_party(1), part="arm"), active=False)[0]
    assert b.reasons & REWARD_IDLE and not (a.reasons & REWARD_IDLE)
    assert b.amount_cents < a.amount_cents / 2


def test_stretch_pays_once_per_stretch_and_rest_pays_nothing():
    s = Sim()
    assert s.wait(5.0, stretch=0.2) == []  # the stand-in's rest level
    got = []
    for k in range(60):
        got += s.tick(stretch=min(3.0, 0.3 + 0.05 * k), grabbed=True)  # past the limit
    got += s.wait(0.5, stretch=0.1)
    assert len(got) == 1
    r = got[0]
    assert r.reasons & REWARD_STRETCH
    assert r.stretch == pytest.approx(TUNING["stretch_cap"])
    assert s.eco.ramp.state.stars.get("stretch") == 2  # 90 and 100 % of the tear limit


def test_a_tear_pays_by_area():
    s = Sim()
    small = s.tick(tears=[TearSample(body=0, area=1e-4, point=(0.0, 0.5, 0.0))])[0]
    s.wait(60.0)
    big = s.tick(tears=[TearSample(body=0, area=4e-4, point=(0.0, 0.5, 0.0))])[0]
    assert small.reasons & REWARD_TEAR and small.reasons & REWARD_NEW_WAY
    assert big.amount_cents > small.amount_cents - round(TUNING["discovery_feat_dollars"] * 100)


def test_the_force_report_has_no_tool_in_it():
    names = {f.name for f in dataclasses.fields(ForceSample)}
    names |= {f.name for f in dataclasses.fields(ForceReport)}
    names |= {f.name for f in dataclasses.fields(BodySample)}
    assert not any("tool" in n for n in names)


def test_unknown_tuning_keys_are_refused_and_tuning_is_data():
    with pytest.raises(ValueError):
        Economy(ALL_TOOLS, tuning={"base_dolars": 3.0})
    rich = Sim(eco=Economy(ALL_TOOLS, tuning={"base_dollars": TUNING["base_dollars"] * 10}))
    poor = Sim()
    assert rich.strike(hit())[0].amount_cents > poor.strike(hit())[0].amount_cents


def test_sandbox_pays_nothing_and_a_fault_never_stops_the_tick():
    report = ForceReport(frame=1, sim_time=1.0, dt=DT, samples=(hit(),), bodies=(BodySample(0, 5.76, 1.0, (0, 0, 0)),))
    eco = Economy(ALL_TOOLS, report_fn=lambda out, events: report)
    kw = dict(frame=1, sim_time=1.0, dt=DT, gravity=(0, -9.81, 0), time_scale=1.0, parts=(), input_seq=1)
    assert eco.on_tick(None, [], sandbox=True, **kw).events == []
    assert eco.ledger.earned_cents == 0

    def broken(out, events):
        raise RuntimeError("solver went away")

    bad = Economy(ALL_TOOLS, report_fn=broken)
    res = bad.on_tick(None, [], sandbox=False, **kw)
    assert res.events == [] and bad.errors == 1 and "solver went away" in bad.last_error


def test_reward_event_fields():
    s = Sim()
    s.wait(0.6, supported=False)
    r = s.strike(hit(force=3000.0, speed=5.0), supported=False)[0]
    ev = reward_event(r, 12345)
    assert ev.type == EV_REWARD
    assert ev.b == 12345
    assert ev.magnitude == pytest.approx(r.amount_cents / 100.0)
    assert ev.param == pytest.approx(3000.0)
    assert ev.vec[0] == pytest.approx(3000.0 * DT) and ev.vec[1] == pytest.approx(5.0)
    assert ev.a & 0x1FFF == r.reasons
    assert (ev.a >> REWARD_TIER_SHIFT) & 0x7 == r.size == 4  # 3 kN: a "Big hit" (2 to 4 times force_ref_n)
    assert (ev.a >> REWARD_COMBO_SHIFT) & 0xFF == r.combo
    assert (ev.a >> REWARD_FRESH_SHIFT) & 0xFF == round(r.fresh * 255)


# ---------------------------------------------------------------------------
# Shop, ledger, save
# ---------------------------------------------------------------------------


def test_every_tool_is_in_the_shop_with_a_price_and_a_one_line_hint():
    cat = Catalog.from_tools(ALL_TOOLS)
    assert {int(t["id"]) for t in ALL_TOOLS} <= set(cat.items)
    assert all(it.available for it in cat.items.values() if it.id < 100)
    for it in cat.items.values():
        assert it.hint and "\n" not in it.hint and len(it.hint) <= 70, it.name
        assert it.price >= 0
    laws = {it.name for it in cat.items.values() if it.category == "law"}
    assert {"gravity_flip", "zero_g", "slow_motion"} <= laws
    assert cat.free_ids() == {0, 1, 2, 3, 4}
    prices = [it.price for it in cat.ordered()]
    assert prices == sorted(prices)


def test_a_new_tool_gets_a_price_from_its_tier_and_no_reward_code():
    tools = list(ALL_TOOLS) + [{"id": 40, "name": "test_hammer", "tier": 3, "kind": "pointer"}]
    cat = Catalog.from_tools(tools)
    assert cat.items[40].price == 200 and cat.items[40].category == "tool"
    assert "test_hammer" not in SHOP


def test_buy_rules():
    eco = Economy(ALL_TOOLS)
    free = sorted(eco.catalog.free_ids())
    res = eco.buy(5, free)
    assert not res.ok and res.error == "funds" and res.result["price"] == SHOP["bowling_ball"]["price"]
    eco.ledger.credit(5000)
    res = eco.buy(5, free)
    assert res.ok and res.unlocked == sorted(set(free) | {5})
    assert eco.ledger.balance_cents == 5000 - SHOP["bowling_ball"]["price"] * 100
    assert [e.type for e in res.events] == [EV_UNLOCK] and res.events[0].a == 5
    again = eco.buy(5, res.unlocked)
    assert again.ok and again.result["owned"] and again.unlocked is None
    assert eco.ledger.balance_cents == 5000 - SHOP["bowling_ball"]["price"] * 100
    for bad in (99, -1, "5", True, None, 5.0):
        r = eco.buy(bad, free)
        assert not r.ok and r.error == "range"


def test_the_next_thing_to_buy_is_always_shown_and_the_end_keeps_meaning():
    eco = Economy(ALL_TOOLS)
    owned = set(eco.catalog.free_ids())
    pay = eco.scene_payload(owned, False)
    assert pay["next"] == 5 and pay["active"] is True and pay["version"] == ECONOMY_VERSION
    eco.ledger.credit(10**9)
    while True:
        nxt = eco.scene_payload(owned, False)["next"]
        if nxt is None:
            break
        res = eco.buy(nxt, owned)
        assert res.ok
        owned = set(res.unlocked or owned)
    pay = eco.scene_payload(owned, False)
    assert pay["next"] is None and all(i["owned"] for i in pay["shop"] if i["available"])
    assert [i["name"] for i in pay["shop"] if not i["available"]] == ["law_lab"]
    # After the shop is empty, records and discoveries still count and still pay.
    s = Sim(eco=eco)
    r = s.strike(hit(force=9000.0))[0]
    assert r.records and r.discoveries
    pay = eco.scene_payload(owned, False)
    assert pay["records"]["force_n"] == pytest.approx(9000.0)
    assert pay["discoveries"]["found"] and pay["discoveries"]["total"] >= len(discovery_catalogue())
    assert set(pay["record_units"]) == set(RECORDS)


def test_save_round_trip_keeps_every_field_and_never_writes_an_older_version():
    eco = Economy(ALL_TOOLS)
    s = Sim(eco=eco)
    s.strike(hit(force=3000.0))
    blob = eco.save()
    blob["future_field"] = {"bond": 0.4}
    blob["v"] = ECONOMY_VERSION + 1
    blob["records"]["future_record"] = 7.0
    blob["discoveries"].append("future:kind")
    loaded = load_save(blob)
    assert loaded is not None
    ledger, profile = loaded
    again = make_save(ledger, profile)
    assert again["future_field"] == {"bond": 0.4}
    assert again["v"] == ECONOMY_VERSION + 1
    assert again["records"]["future_record"] == 7.0
    assert "future:kind" in again["discoveries"]
    assert again["money_cents"] == blob["money_cents"]
    for k in blob:
        assert k in again


def test_restore_adds_once_and_an_import_replaces():
    eco = Economy(ALL_TOOLS)
    free = sorted(eco.catalog.free_ids())
    eco.ledger.credit(300)  # earned in this run before the restore came
    saved = {"format": "squishy-economy", "v": 1, "money_cents": 7000, "earned_cents": 9000, "owned": [5],
             "records": {"force_n": 2500.0}, "discoveries": ["hit:wall:head"], "pet_name": "Boop"}
    res = eco.restore(saved, free)
    assert res.ok and res.result["applied"] and 5 in res.unlocked
    assert eco.ledger.balance_cents == 7300
    assert eco.profile.extra["pet_name"] == "Boop"
    second = eco.restore(saved, free)
    assert second.ok and not second.result["applied"] and eco.ledger.balance_cents == 7300
    imported = {"format": "squishy-economy", "v": 1, "money_cents": 100, "owned": [], "records": {}}
    res = eco.restore(imported, free + [5], replace=True)
    assert res.ok and eco.ledger.balance_cents == 100
    assert res.unlocked == free + [5] and 5 in eco.profile.owned  # a bought thing is never taken away
    assert eco.profile.records == {}
    for bad in (None, [], "text", {"format": "other"}, {"v": 0}, {"v": "1"}):
        r = eco.restore(bad, free, replace=True)
        assert not r.ok and r.error == "range"


def test_a_save_with_bad_values_loads_what_it_can():
    blob = {"money_cents": float("inf"), "owned": [5, "x", -2, True, 70000, 6], "records": {"force_n": "big", "a": 2},
            "discoveries": ["ok", 5, "ok", "y" * 65]}
    ledger, profile = load_save(blob)
    assert ledger.balance_cents == 0
    assert profile.owned == [5, 6]
    assert profile.records == {"a": 2.0}
    assert profile.discoveries == ["ok"]


def test_feats_and_records_tables_are_consistent():
    for key, (name, measure, _thr) in FEATS.items():
        assert name
        assert measure == "" or measure in RECORDS, key
    for name, (unit, floor, rate) in RECORDS.items():
        assert unit and floor > 0 and rate >= 0, name
    # Every measure that the reward function records has a page in the record book.
    assert set(RECORDS) <= set(BOOK)


def test_a_planned_top_prize_is_shown_and_cannot_be_bought():
    eco = Economy(ALL_TOOLS)
    top = max(eco.catalog.items.values(), key=lambda it: it.price)
    assert top.name == "law_lab" and not top.available and top.category == "law"
    eco.ledger.credit(10**8)
    r = eco.buy(top.id, eco.catalog.free_ids())
    assert not r.ok and r.error == "range" and r.result["planned"]
    # A backend that offers the tool makes it a normal entry at its price.
    cat = Catalog.from_tools(list(ALL_TOOLS) + [{"id": 30, "name": "law_lab", "tier": 5, "kind": "command"}])
    assert cat.items[30].available and cat.items[30].price == SHOP["law_lab"]["price"] and 100 not in cat.items


def test_a_combination_of_two_things_is_a_new_way():
    s = Sim()
    a = s.strike(hit("ball", prop_party(1), part="arm"), pinned=True)[0]
    b = s.strike(hit("crate", prop_party(2), part="arm"), pinned=True)[0]
    c = s.strike(hit("ball", prop_party(1), part="arm"), pinned=True)[0]
    assert "with:ball:pinned" in a.discoveries and "ctx:pinned" in a.discoveries
    assert "with:crate:pinned" in b.discoveries
    assert not [d for d in c.discoveries if not d.startswith("feat:")]
    assert discovery_name("with:ball:pinned") == "A ball while pinned"
    assert discovery_name("with:push:zero_g") == "A push in zero gravity"


def test_the_record_book_is_shown_from_the_start_and_judged_by_the_physics():
    s = Sim()
    pay = s.eco.scene_payload(s.eco.catalog.free_ids(), False)
    book = {row["key"]: row for row in pay["ramp"]["book"]}
    assert set(BOOK) == set(book) and not any(row["stars"] for row in book.values())
    assert all(row["label"] and row["next"] for row in book.values())
    s.wait(1.0)
    s.wait(2.5, supported=False)  # a flight of 2.5 s, then a landing
    got = s.wait(0.1)
    assert got and got[0].reasons & REWARD_AIR and "flight_s" in got[0].records
    assert s.eco.ramp.state.stars.get("flight_s") == 2  # 1.5 s and 2 s
    s.wait(1.0)
    for _ in range(5):  # five hits of 60 N·s in under 3 s
        s.strike(hit("ball", prop_party(1), force=3600.0, part="torso"))
    assert s.eco.ramp.state.stars.get("impulse_3s", 0) >= 2  # 150 and 250 N·s
    pay = s.eco.scene_payload(s.eco.catalog.free_ids(), False)
    book = {row["key"]: row for row in pay["ramp"]["book"]}
    assert book["flight_s"]["stars"] == 2 and book["impulse_3s"]["stars"] >= 2
    # The lifetime totals have stars with no end
    assert book["total_hits"]["of"] is None and book["total_hits"]["next"] == 100.0
    assert not any(f["key"].startswith("feat:") for f in pay["discoveries"]["found"])


# A save as version 1 wrote it (2026-12-06). It must load in every later version.
SAVE_V1 = {
    "format": "squishy-economy",
    "v": 1,
    "money_cents": 4250,
    "earned_cents": 9250,
    "spent_cents": 5000,
    "owned": [5],
    "records": {"force_n": 4422.66, "speed_ms": 11.43, "combo": 4.0},
    "discoveries": ["hit:wall:leg", "ctx:air", "feat:force_2k", "with:ball:pinned"],
    "buddy": {"mood": 0.7, "memory": ["was thrown at the wall"]},
}


def test_a_version_1_save_loads_with_no_loss():
    ledger, profile = load_save(SAVE_V1)
    again = make_save(ledger, profile)
    assert again["v"] == ECONOMY_VERSION  # the version goes up, nothing else changes
    for k, v in SAVE_V1.items():
        if k != "v":
            assert again[k] == v, k


def test_a_save_of_version_n_loads_in_version_n_plus_1_with_no_loss(monkeypatch):
    import server.economy as econ

    def v1_to_v2(blob):
        blob["records"] = dict(blob.get("records", {}), flight_s=blob.get("records", {}).get("air_s", 0.0))
        return blob

    monkeypatch.setattr(econ, "ECONOMY_VERSION", 2)
    monkeypatch.setattr(econ, "MIGRATIONS", {1: v1_to_v2})
    ledger, profile = econ.load_save(SAVE_V1)
    again = econ.make_save(ledger, profile)
    assert again["v"] == 2
    for k, v in SAVE_V1.items():
        if k == "v":
            continue
        if k == "records":
            assert all(again["records"][rk] == rv for rk, rv in v.items())
            continue
        assert again[k] == v, k
    assert "flight_s" in again["records"]


# ---------------------------------------------------------------------------
# The stand-in, end to end through the wire
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def core_player():
    core = make_core()
    p = Player(core)
    p.wait(1.0)
    yield core, p
    core.shutdown()


def _reset(core, p: Player) -> None:
    assert p.command({"cmd": "test_seed", "seed": 7}).get("ok")
    p.rewards.clear()
    p.wait(1.0)


def test_stand_in_a_fling_earns_money_and_the_wire_carries_it(core_player):
    core, p = core_player
    _reset(core, p)
    rest = list(p.rewards)
    assert rest == []  # a body at rest earns nothing
    snaps = []
    orig = p.tick

    def tick_keep(n: int = 1) -> None:
        for _ in range(n):
            bundle = core.step_tick_bundle()
            if bundle.snapshot is not None:
                snaps.append(bundle.snapshot)
                for ev in bundle.snapshot.events:
                    if ev.type == EV_REWARD:
                        p.rewards.append((bundle.snapshot.sim_time, ev))
            p.last_pos = None if bundle.snapshot is None else np.asarray(bundle.snapshot.pos).reshape(-1, 3)
            for raw in bundle.reliable_frames:
                pass

    p.grab_fling("head", (0.9, 0.35, 0.0))
    p.tick = tick_keep  # type: ignore[method-assign]
    try:
        p.wait(2.0)
    finally:
        p.tick = orig  # type: ignore[method-assign]
    assert core.economy.ledger.balance_cents > 0
    assert core.economy.errors == 0
    with_reward = [s for s in snaps if any(e.type == EV_REWARD for e in s.events)]
    if with_reward:  # the reward came in the 2 s after the fling: check its bytes
        snap = with_reward[0]
        dec = ref.unpack_snapshot(pack_snapshot(snap))
        mine = [e for e in snap.events if e.type == EV_REWARD]
        theirs = [e for e in dec.events if e.type == EV_REWARD]
        assert len(mine) == len(theirs)
        for a, b in zip(mine, theirs):
            assert int(b.a) == int(a.a) and int(b.b) == int(a.b)
            assert b.magnitude == pytest.approx(a.magnitude, rel=1e-6)
            assert b.param == pytest.approx(a.param, rel=1e-6)
    scene = core.scene_payload()
    assert scene["economy"]["next"] == 5
    assert scene["economy"]["money_cents"] == core.economy.ledger.balance_cents


def test_stand_in_a_player_who_does_nothing_earns_nothing(core_player):
    core, p = core_player
    _reset(core, p)
    before = core.economy.ledger.earned_cents
    p.wait(20.0)
    assert core.economy.ledger.earned_cents == before


def test_stand_in_pressing_boop_on_a_wall_pays_almost_nothing(core_player):
    core, p = core_player
    _reset(core, p)
    v, pos = p.part_vertex("torso")
    p.send_input(pos, buttons=BTN_ACT, tool=0, pick_vertex=v)
    p.tick(2)
    p.send_input(pos + np.array([2.5, 0.0, 0.0]), buttons=BTN_ACT, tool=0)  # past the right wall
    p.wait(2.0)
    held_from = core.economy.ledger.earned_cents
    p.wait(6.0)  # still pressed, no new input
    assert core.economy.ledger.earned_cents - held_from <= 50  # at most $0.50 in 6 s
    p.send_input(pos, buttons=0, tool=0)
    p.tick(1)


def test_stand_in_a_prop_stuck_inside_boop_pays_almost_nothing(core_player):
    core, p = core_player
    _reset(core, p)
    _v, pos = p.part_vertex("torso")
    rep = p.command({"cmd": "test_spawn", "kind": 1, "pos": [float(x) for x in pos], "kinematic": True})
    assert rep.get("ok"), rep
    p.wait(2.0)
    from_t = core.economy.ledger.earned_cents
    p.wait(6.0)
    mid = core.economy.ledger.earned_cents
    p.wait(6.0)
    # A new contact (a first discovery) may pay once. Then it stops.
    assert mid - from_t <= 300
    assert core.economy.ledger.earned_cents - mid <= 25


def test_stand_in_a_bought_tool_stays_after_restore_unlocks(core_player):
    core, p = core_player
    _reset(core, p)
    assert p.command({"cmd": "restore_economy", "save": {"money_cents": 10000}, "replace": True}).get("ok")
    rep = p.command({"cmd": "buy", "tool": 5})
    assert rep.get("ok"), rep
    assert 5 in core.unlocked_tools and 5 in p.unlocks
    p.command({"cmd": "restore_unlocks", "tools": [0, 1]})
    assert 5 in core.unlocked_tools
    rep = p.command({"cmd": "buy", "tool": 18})
    assert not rep.get("ok") and rep.get("error") == "funds"


def test_stand_in_an_idle_fan_does_not_print_money():
    core = make_core()
    p = Player(core)
    try:
        p.wait(1.0)
        assert p.command({"cmd": "restore_unlocks", "tools": [0, 1, 2, 3, 4, 10]}).get("ok")
        p.place_at(10, (-0.6, 0.4, 0.0))  # a fan by Boop, then no more input
        windows = []
        for _ in range(4):  # 40 s in windows of 10 s
            before = core.economy.ledger.earned_cents
            p.wait(10.0)
            windows.append(core.economy.ledger.earned_cents - before)
        assert sum(windows) <= 2000  # $20 at most in 40 s of no input
        assert windows[-1] <= max(10, windows[0] // 4)
        assert core.economy.errors == 0
    finally:
        core.shutdown()


class HammerBackend:
    """The stand-in plus a tool that no reward code knows: test_hammer (id 40).

    It launches Boop up and to the side. The economy pays for the physics,
    not for the tool, so this tool earns money with no change to economy.py.
    """

    HAMMER = {"id": 40, "name": "test_hammer", "tier": 2, "kind": "pointer"}

    @staticmethod
    def make():
        from server.toy_backend import ToyBackend

        class _Hammer(ToyBackend):
            def __init__(self, *a, **kw):
                super().__init__(*a, **kw)
                self._caps = dataclasses.replace(self._caps, tools=tuple(self._caps.tools) + (HammerBackend.HAMMER,))

            def apply_input(self, inp, edges, pick_frame, *, allowed_tool):
                if inp.tool == 40:
                    if edges.act_pressed and allowed_tool:
                        self.apply_command(
                            "test_launch", {"body": 0, "vel": [3.0, 5.0, 0.0]}, frame=0, busy_cb=lambda *a, **k: None
                        )
                    return
                super().apply_input(inp, edges, pick_frame, allowed_tool=allowed_tool)

        return _Hammer(repo_root=REPO_ROOT, seed=7)


def test_a_fake_tool_earns_money_with_no_reward_code():
    core = make_core(HammerBackend.make())
    p = Player(core)
    try:
        p.wait(1.0)
        shop = {it["id"]: it for it in core.scene_payload()["economy"]["shop"]}
        assert shop[40]["price"] == 60 and not shop[40]["owned"]
        p.wait(1.0)
        v, pos = p.part_vertex("torso")
        # Locked: the tool does nothing and earns nothing.
        locked_from = core.economy.ledger.earned_cents
        p.send_input(pos, buttons=BTN_ACT, tool=40, pick_vertex=v)
        p.tick(1)
        p.send_input(pos, buttons=0, tool=40)
        p.wait(2.0)
        assert core.economy.ledger.earned_cents == locked_from
        rep = p.command({"cmd": "buy", "tool": 40})
        assert rep.get("error") == "funds"
        assert p.command({"cmd": "restore_economy", "save": {"money_cents": 6000}}).get("ok")
        rep = p.command({"cmd": "buy", "tool": 40})
        assert rep.get("ok"), rep
        assert 40 in core.unlocked_tools
        p.rewards.clear()
        start = core.economy.ledger.earned_cents
        p.send_input(pos, buttons=BTN_ACT, tool=40, pick_vertex=v)
        p.tick(1)
        p.send_input(pos, buttons=0, tool=40)
        p.wait(3.0)
        assert core.economy.ledger.earned_cents > start
        kinds = {int(ev.a) & (REWARD_HIT | REWARD_PUSH) for _t, ev in p.rewards}
        assert kinds & {REWARD_HIT, REWARD_PUSH}
        assert core.economy.errors == 0
    finally:
        core.shutdown()


def test_measure_script_runs_short():
    import measure_economy

    summary = measure_economy.run(6.0, verbose=False)
    assert summary["economy_errors"] == 0
    assert summary["earned_dollars"] > 0
