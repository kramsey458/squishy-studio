"""The Range's goal ladders (server/range_goals.py; docs/RANGE.md section 7, "The goals")."""
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server import range_goals as rg  # noqa: E402


def run(distance: float = 0.0, air: float = 0.0, force: float = 0.0, result: str = "weak", gave: list[str] | None = None) -> dict:
    return {
        "level": "s1", "result": result, "gave": gave or [],
        "measures": {"distance_m": distance, "air_time_s": air, "peak_force_n": force},
    }


def test_six_tracks_with_four_medals_each_and_rising_values() -> None:
    assert rg.ORDER == ("distance", "far", "force", "air", "landing", "moves") and set(rg.GOALS) == set(rg.ORDER)
    # The Far Field's ladder starts past the end of the stages' ladder (the same measure)
    assert rg.GOALS["far"]["tiers"][0][0] > rg.GOALS["distance"]["tiers"][-1][0]
    assert len(rg.MEDALS) == 4
    for key, row in rg.GOALS.items():
        ats = [float(a) for a, _d in row["tiers"]]
        pays = [float(d) for _a, d in row["tiers"]]
        assert len(ats) == 4, key
        assert ats == sorted(ats) and len(set(ats)) == 4, f"{key}: the values rise: {ats}"
        assert pays == sorted(pays) and min(pays) > 0, f"{key}: the pay rises: {pays}"
        assert row["name"] and row["text"] and "{medal}" in row["more"], key


def test_a_medal_pays_one_time() -> None:
    g = rg.GoalState()
    at, pay = rg.GOALS["distance"]["tiers"][0]
    new = g.note(run(distance=at + 1.0))
    assert [(m["track"], m["tier"], m["medal"], m["dollars"]) for m in new] == [("distance", 1, "bronze", pay)]
    assert new[0]["text"] == "Bronze distance medal"
    assert g.note(run(distance=at + 2.0)) == [], "the equal medal is not paid again"
    assert g.medals == {"distance": 1} and g.best["distance"] == at + 2.0
    # A shorter run changes nothing
    assert g.note(run(distance=1.0)) == [] and g.best["distance"] == at + 2.0


def test_one_run_can_earn_medals_of_more_tracks_and_more_tiers() -> None:
    g = rg.GoalState()
    d2 = rg.GOALS["distance"]["tiers"][1][0]
    a1 = rg.GOALS["air"]["tiers"][0][0]
    new = g.note(run(distance=d2, air=a1))
    assert [(m["track"], m["tier"]) for m in new] == [("distance", 1), ("distance", 2), ("air", 1)]
    assert sum(m["dollars"] for m in new) == sum(d for _a, d in rg.GOALS["distance"]["tiers"][:2]) + rg.GOALS["air"]["tiers"][0][1]


def test_force_counts_only_when_he_stays_whole() -> None:
    g = rg.GoalState()
    f1 = rg.GOALS["force"]["tiers"][0][0]
    assert g.note(run(force=f1 * 3, result="ko")) == [], "a knock-out sets no force record"
    assert g.note(run(force=f1 * 3, result="pop")) == []
    assert g.note(run(force=f1 * 3, result="weak", gave=["leg_l"])) == [], "a torn limb sets no force record"
    assert "force" not in g.best
    new = g.note(run(force=f1, result="weak"))
    assert [(m["track"], m["tier"]) for m in new] == [("force", 1)]
    # The distance and the airtime of a hurt run count: he flew that far
    assert [m["track"] for m in g.note(run(distance=rg.GOALS["distance"]["tiers"][0][0], result="ko"))] == ["distance"]


def test_clean_landings_count_in_a_row_and_a_hurt_run_starts_the_row_again() -> None:
    g = rg.GoalState()
    far = rg.GOALS["landing"]["field_min_m"]

    def landing(rec: dict) -> list[tuple[int, str]]:
        return [(m["tier"], m["text"]) for m in g.note(rec) if m["track"] == "landing"]

    assert landing(run(result="weak")) == [], "a whole run that is not a clear is no clean landing"
    assert landing(run(result="field", distance=far - 1.0)) == [], "a short hop on the Field is no clean landing"
    assert "landing" not in g.streak and "landing" not in g.best
    assert landing(run(result="clear")) == [(1, "Bronze clean landing medal")]
    n2 = int(rg.GOALS["landing"]["tiers"][1][0])
    assert n2 >= 3
    assert landing(run(result="weak")) == [] and g.streak["landing"] == 1, "a weak run changes nothing"
    assert landing(run(result="field", distance=far)) == [] and g.streak["landing"] == 2, "a long whole flight counts"
    # A knock-out: the row starts again. The best row and its medal stay
    assert landing(run(result="ko", gave=["head"])) == [] and "landing" not in g.streak
    assert g.best["landing"] == 2 and g.medals["landing"] == 1
    assert g.next_of("landing")["more"] == n2, "what is missing counts from the row that he has now"
    got = []
    for _ in range(n2):
        got += landing(run(result="clear"))
    assert got == [(2, "Silver clean landing medal")]
    assert g.best["landing"] == n2 == g.streak["landing"]
    # A torn limb in a run that met its goal is no clear, and it ends the row
    assert landing(run(result="pop", gave=["arm_l"])) == [] and "landing" not in g.streak


def test_the_card_line_names_the_nearest_next_medal() -> None:
    g = rg.GoalState()
    assert g.nearest() is None, "no line before a track has a value"
    d1, d2 = rg.GOALS["distance"]["tiers"][0][0], rg.GOALS["distance"]["tiers"][1][0]
    g.note(run(distance=d2 - 12.0, air=0.4))
    near = g.nearest()
    assert near is not None and (near["track"], near["medal"]) == ("distance", "silver")
    assert near["text"] == "12 m more for the silver distance medal"
    assert g.next_of("distance")["at"] == d2 and 0.0 < g.next_of("distance")["share"] < 1.0
    assert d1 < g.best["distance"]
    # One more clean landing: the singular line
    g2 = rg.GoalState()
    n2 = int(rg.GOALS["landing"]["tiers"][1][0])
    for _ in range(n2 - 1):
        g2.note(run(result="clear"))
    assert g2.next_of("landing")["text"] == "1 more clean landing in a row for the silver landing medal"
    # A row that a knock-out ended is not "begun": the card does not name it
    g2.note(run(result="ko"))
    assert g2.nearest() is None
    # At the top of a track there is no next medal
    g3 = rg.GoalState()
    g3.note(run(distance=rg.GOALS["distance"]["tiers"][-1][0]))
    assert g3.medals["distance"] == 4 and g3.next_of("distance") is None


def test_the_payload_has_each_track_with_its_ladder() -> None:
    g = rg.GoalState()
    g.note(run(distance=rg.GOALS["distance"]["tiers"][0][0] + 5.0))
    p = g.payload()
    assert [t["key"] for t in p["tracks"]] == list(rg.ORDER)
    dist = p["tracks"][0]
    assert dist["medals"] == 1 and [t["got"] for t in dist["tiers"]] == [True, False, False, False]
    assert [t["medal"] for t in dist["tiers"]] == list(rg.MEDALS)
    assert dist["next"]["medal"] == "silver" and p["nearest"]["track"] == "distance"
    assert p["medals"] == 1 and p["medals_max"] == 4 * len(rg.ORDER) == 24
    land = next(t for t in p["tracks"] if t["key"] == "landing")
    assert land["count"] is True and land["streak"] is True
    assert p["tracks"][3]["best"] == 0 and p["tracks"][3]["now"] == 0


def test_the_save_keeps_the_goals_and_a_merge_loses_none() -> None:
    g = rg.GoalState()
    g.note(run(distance=200.0, air=12.0, force=2000.0, result="clear"))
    back = rg.GoalState.from_json(g.to_json())
    assert back.best == g.best and back.medals == g.medals and back.streak == {"landing": 1}
    assert back.note(run(distance=200.0, air=12.0, force=2000.0, result="clear")) == [], "a loaded save pays no medal again"
    other = rg.GoalState()
    other.note(run(distance=50.0, air=45.0))
    both = rg.GoalState.merge(g, other)
    assert both.best["distance"] == 200.0 and both.best["air"] == 45.0
    assert both.medals["air"] == max(g.medals["air"], other.medals["air"]) and both.streak == {"landing": 1}
    assert rg.GoalState.from_json({"best": {"landing": 2}, "streak": {"landing": 9, "distance": 3}}).streak == {"landing": 2}
    # A broken save gives an empty state, and a save cannot claim a medal that its best does not reach
    assert rg.GoalState.from_json("x").best == {} and rg.GoalState.from_json({"best": {"distance": "far"}}).best == {}
    d1 = rg.GOALS["distance"]["tiers"][0][0]
    lie = rg.GoalState.from_json({"best": {"distance": d1 + 1.0}, "medals": {"distance": 4, "nope": 2}})
    assert lie.medals == {"distance": 1}


def test_the_progress_pays_a_medal_with_its_run_and_saves_the_goals() -> None:
    from server import range_progress as rp

    p = rp.RangeProgress()
    d1, pay1 = rg.GOALS["distance"]["tiers"][0]
    rec = {"level": "s1", "launcher": "sling", "result": "weak", "share": 0.5, "gave": [],
           "measures": {"distance_m": d1 + 1.0, "air_time_s": 0.5, "peak_force_n": 100.0}}
    pay = p.settle(rec)
    medal = [x for x in pay.lines if x.kind == "medal"]
    assert [(x.key, x.value, x.dollars, x.text) for x in medal] == [("distance", 1.0, pay1, "Bronze distance medal")]
    assert pay.total == sum(x.dollars for x in pay.lines) and p.last_pay == pay.total - pay1, "a medal is not a run's pay"
    assert [x.kind for x in p.settle(rec).lines] == ["test"], "the equal run pays no medal again"
    back = rp.RangeProgress.from_json(p.to_json())
    assert back.goals.medals == {"distance": 1} and back.goals.best["distance"] == d1 + 1.0
    assert rp.RangeProgress.merge(back, rp.RangeProgress()).goals.medals == {"distance": 1}
    assert p.payload(0.0)["goals"]["medals"] == 1
    # A stage that the game does not have pays no medal
    assert rp.RangeProgress().settle({**rec, "level": "nope"}).lines == []


def test_the_far_field_medals_start_at_one_kilometre_and_keep_the_place_name() -> None:
    g = rg.GoalState()
    got = g.note(run(distance=900.0, result="field"))
    assert [m["track"] for m in got if m["track"] == "far"] == []
    got = g.note(run(distance=2600.0, result="field"))
    far = [m for m in got if m["track"] == "far"]
    assert [m["text"] for m in far] == ["Bronze Far Field medal", "Silver Far Field medal"]
    assert [m["dollars"] for m in far] == [d for _a, d in rg.GOALS["far"]["tiers"][:2]]
    assert g.next_of("far")["medal"] == "gold" and g.next_of("far")["at"] == rg.GOALS["far"]["tiers"][2][0]


def test_the_far_fields_odometer_feeds_the_band_crew_and_pays_no_money() -> None:
    import pytest

    from server import range_far as rfar
    from server import range_progress as rp

    g = rg.GoalState()
    at1, at2 = (1000.0 * km for km in rfar.CREW_AT_KM[:2])
    assert g.note_far(run(distance=at1 - 1000.0, result="field")) == [] and g.crew()["level"] == 0
    c = g.crew()
    assert c["more_m"] == 1000.0 and c["next_m"] == at1 and 0.9 < c["share"] < 1.0 and c["top"] == len(rfar.CREW_AT_KM)
    assert [x["got"] for x in c["levels"]] == [False] * len(rfar.CREW_AT_KM)
    # A flight that ends hurt adds a share of its distance only
    assert g.note_far(run(distance=1000.0, result="pop", gave=["arm_l"])) == []
    assert g.odo_m == pytest.approx(at1 - 1000.0 + rg.ODO_HURT_SHARE * 1000.0)
    up = g.note_far(run(distance=600.0, result="field"))
    assert [x["level"] for x in up] == [1] and up[0]["text"].startswith("Band Crew 1")
    assert g.crew()["level"] == 1 and g.crew()["levels"][0]["got"] and g.crew()["next_m"] == at2
    # One long flight can reach more than one level, and the top level has no next step
    top = len(rfar.CREW_AT_KM)
    up = g.note_far(run(distance=1000.0 * rfar.CREW_AT_KM[-1], result="field"))
    assert [x["level"] for x in up] == list(range(2, top + 1))
    c = g.crew()
    assert c["level"] == top and c["next_m"] is None and c["more_m"] == 0.0 and c["share"] == 1.0
    # The save keeps the odometer, and a merge loses none of it
    back = rg.GoalState.from_json(g.to_json())
    assert back.odo_m == pytest.approx(g.odo_m, abs=0.1)
    assert rg.GoalState.merge(back, rg.GoalState()).odo_m == back.odo_m
    assert "odo_m" not in rg.GoalState().to_json()
    # The progress: a Far Field run adds the crew's line with no money, and no other stage moves the odometer
    p = rp.RangeProgress()
    p.goals.odo_m = at1 - 500.0
    rec = {"level": "s1", "launcher": "cannon", "result": "weak", "share": 0.5, "gave": [],
           "measures": {"distance_m": 800.0, "air_time_s": 5.0, "peak_force_n": 100.0}}
    assert [x for x in p.settle(rec).lines if x.kind == "crew"] == [] and p.goals.odo_m == at1 - 500.0
    pay = p.settle({**rec, "level": "field", "result": "field", "share": 0.0})
    crew = [x for x in pay.lines if x.kind == "crew"]
    assert [(x.key, x.dollars, x.value) for x in crew] == [("crew", 0.0, 1.0)] and crew[0].text.startswith("Band Crew 1")
    assert pay.total == sum(x.dollars for x in pay.lines)
    assert p.payload(0.0)["goals"]["crew"]["level"] == 1
