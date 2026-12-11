"""The Range's goal ladders (docs/RANGE.md section 7, "The goals"; the progression brief, 2026-12-08).

Six tracks, each with four medals. A medal pays money one time. All of it is data: change GOALS,
not the code. A track reads the record of a finished run (server/range_world.py ``_finish_run``):

- ``distance``: the distance of the run (m);
- ``far``: the same distance on the Far Field's scale (kilometres);
- ``force``: the hardest hit of a run that he ended whole (N). A hit that knocks him out or tears
  a limb sets no record: the Range is about force that his body takes;
- ``air``: the time in the air of the run (s);
- ``landing``: clean landings in a row. A clean landing is a run that he ended whole and that
  got somewhere: a clear, or a flight of ``field_min_m`` or more on a course with no goal. A
  knock-out or a torn limb starts the row again. A whole run that is not a clear changes nothing.
  The first plan was "on his feet or on a mat". His soft body does not stand after a flight, and
  a player cannot tell a Boop that sits up from one that lies flat (docs/worklog/prog.md, part 4).
- ``moves``: the count of the pose stages that he cleared (server/range_flight.py: a stage with
  ``needs``). The wallet writes the count into the record (server/range_progress.py settle).

The wallet keeps the state (server/range_progress.py RangeProgress.goals) and pays a new medal with
the run that earned it: one pay line of the kind "medal" for each (server/range_wallet.py).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Mapping

from . import range_far as rfar

# The medals of a track, lowest first
MEDALS: tuple[str, ...] = ("bronze", "silver", "gold", "platinum")

# Each track: its name, its unit, the measure of the run's record that it reads, and its tiers
# [the value to reach, the dollars that the medal pays one time]. "whole": the run counts only when
# he ended it whole. "streak": the track counts clean landings in a row ("count": whole numbers).
# "more": the card's line for the next medal ({n} what is missing, {medal} the medal's name).
GOALS: dict[str, dict[str, Any]] = {
    "distance": {
        "name": "Distance", "unit": "m", "measure": "distance_m",
        "text": "His longest flight.",
        "more": "{n} m more for the {medal} distance medal",
        "tiers": ((15.0, 3.0), (30.0, 8.0), (300.0, 20.0), (800.0, 100.0)),
    },
    # The Far Field (2026-12-09, docs/RANGE.md "The Far Field"): the same measure, far past the
    # stages' ladder. A flight on a stage does not come near its first medal.
    "far": {
        "name": "Your Track", "medal_name": "track", "unit": "m", "measure": "distance_m",
        "text": "His longest flight on Your Track.",
        "more": "{n} m more for the {medal} track medal",
        # The last two need the Band Crew (server/range_far.py): a flight with no crew ends at about
        # 8 km. Their pay is small: they come late, when the dream items are the goal.
        "tiers": ((1000.0, 20.0), (2500.0, 40.0), (10000.0, 50.0), (15000.0, 60.0)),
    },
    "force": {
        "name": "Top force", "unit": "N", "measure": "peak_force_n", "whole": True,
        "text": "The hardest hit that he took and stayed whole.",
        "more": "{n} N more for the {medal} force medal",
        "tiers": ((1500.0, 3.0), (5000.0, 8.0), (10000.0, 20.0), (20000.0, 100.0)),
    },
    "air": {
        "name": "Airtime", "unit": "s", "measure": "air_time_s",
        "text": "His longest time in the air.",
        "more": "{n} s more in the air for the {medal} airtime medal",
        "tiers": ((2.0, 3.0), (8.0, 8.0), (30.0, 20.0), (70.0, 100.0)),
    },
    "landing": {
        "name": "Clean landing", "unit": "", "count": True, "streak": True, "field_min_m": 50.0,
        "text": "Clears and long flights that he ended whole, in a row. A knock-out or a torn limb starts the row again.",
        "more": "{n} more clean landings in a row for the {medal} landing medal",
        "more_one": "1 more clean landing in a row for the {medal} landing medal",
        "tiers": ((1.0, 3.0), (3.0, 8.0), (6.0, 20.0), (12.0, 100.0)),
    },
    # The poses (2026-12-09): the stages of the poses are a part of each player's way, and a run
    # there sets no record of distance or of force. Each clear of one counts here, one time.
    "moves": {
        "name": "Moves", "unit": "", "count": True, "measure": "move_stages",
        "text": "The stages of his poses that he cleared.",
        "more": "{n} more pose stages for the {medal} moves medal",
        "more_one": "1 more pose stage for the {medal} moves medal",
        "tiers": ((1.0, 3.0), (2.0, 8.0), (4.0, 20.0), (6.0, 40.0)),
    },
}
ORDER: tuple[str, ...] = ("distance", "far", "force", "air", "landing", "moves")
BEST_MAX = 1.0e9
ODO_MAX_M = 1.0e12
# A flight that ends in a knock-out or a lost limb adds this share of its distance to the odometer
# (the share of its money, server/range_flight.py "hurt_share"): the far distances reward a whole Boop.
ODO_HURT_SHARE = 0.5

# A run ends "whole" with one of these results (server/range_world.py _result): he is not knocked
# out and no limb is torn
HURT_RESULTS = ("ko", "pop")


def is_whole(record: Mapping[str, Any]) -> bool:
    return str(record.get("result", "")) not in HURT_RESULTS and not record.get("gave")


def _measure(record: Mapping[str, Any], name: str) -> float:
    meas = record.get("measures")
    v = meas.get(name, 0.0) if isinstance(meas, Mapping) else 0.0
    try:
        v = float(v)
    except (TypeError, ValueError):
        return 0.0
    return v if math.isfinite(v) and v > 0.0 else 0.0


def clean_landing(record: Mapping[str, Any]) -> bool:
    """A clean landing: he ended the run whole, and it is a clear or a long flight on a course with
    no goal (the result "field", ``field_min_m`` or more)."""
    if not is_whole(record):
        return False
    res = str(record.get("result", ""))
    return res == "clear" or (res == "field" and _measure(record, "distance_m") >= float(GOALS["landing"]["field_min_m"]))


def run_value(key: str, record: Mapping[str, Any]) -> float:
    """What one run gives a track: its measure, or 1 for a clean landing (0: nothing)."""
    row = GOALS[key]
    if row.get("streak"):
        return 1.0 if clean_landing(record) else 0.0
    if row.get("whole") and not is_whole(record):
        return 0.0
    return _measure(record, str(row["measure"]))


def crew_text(level: int) -> str:
    """The Band Crew's line for a level: what its stretch bands do now."""
    km = rfar.crew_reach_m(level) / 1000.0
    pct = round(100.0 * rfar.CREW_DV_GAIN * level)
    wind = rfar.CREW_WIND_S * level
    return f"Band Crew {level}: the far bands fling {pct}% harder, and each band adds {wind:g} s of wind. Bands out to {km:,.0f} km"


def medals_at(key: str, value: float) -> int:
    """The count of medals of a track that ``value`` reaches."""
    return sum(1 for at, _d in GOALS[key]["tiers"] if value >= float(at) - 1e-9)


def more_text(key: str, medal: str, more: float) -> str:
    row = GOALS[key]
    n = max(1, int(math.ceil(more - 1e-9)))
    if n == 1 and row.get("more_one"):
        return str(row["more_one"]).format(medal=medal)
    return str(row["more"]).format(n=f"{n:,}", medal=medal)


@dataclass(slots=True)
class GoalState:
    """The best of each track and the medals that the wallet paid."""

    best: dict[str, float] = field(default_factory=dict)  # track -> the best value (landing: the longest row)
    medals: dict[str, int] = field(default_factory=dict)  # track -> the medals paid (0 to 4)
    streak: dict[str, int] = field(default_factory=dict)  # a "streak" track -> its row now
    # The Far Field's odometer (m): the distance of each flight there, added up. It pays no money.
    # It feeds the Band Crew (server/range_far.py CREW_AT_KM): the reward of the far distances.
    odo_m: float = 0.0

    def note_far(self, record: Mapping[str, Any]) -> list[dict[str, Any]]:
        """Add a Far Field flight to the odometer. Returns the crew's new levels, lowest first:
        [{"level", "text"}]. A hurt flight adds ODO_HURT_SHARE of its distance."""
        before = rfar.crew_level(self.odo_m)
        share = 1.0 if is_whole(record) else ODO_HURT_SHARE
        self.odo_m = min(ODO_MAX_M, self.odo_m + share * _measure(record, "distance_m"))
        return [{"level": lv, "text": crew_text(lv)} for lv in range(before + 1, rfar.crew_level(self.odo_m) + 1)]

    def crew(self) -> dict[str, Any]:
        """``SCENE.range.wallet.goals.crew``: the odometer, the crew's level and its next step."""
        lv = rfar.crew_level(self.odo_m)
        top = len(rfar.CREW_AT_KM)
        at = 1000.0 * rfar.CREW_AT_KM[lv] if lv < top else None
        base = 1000.0 * rfar.CREW_AT_KM[lv - 1] if lv > 0 else 0.0
        return {
            "odo_m": round(self.odo_m, 1), "level": lv, "top": top,
            "next_m": at, "more_m": round(max(0.0, at - self.odo_m), 1) if at is not None else 0.0,
            "share": round(max(0.0, min(1.0, (self.odo_m - base) / max(1e-9, at - base))), 4) if at is not None else 1.0,
            "levels": [{"level": i + 1, "at_m": 1000.0 * km, "text": crew_text(i + 1), "got": i < lv} for i, km in enumerate(rfar.CREW_AT_KM)],
        }

    def note(self, record: Mapping[str, Any]) -> list[dict[str, Any]]:
        """Take one finished run. Returns the new medals, lowest first:
        [{"track", "tier" (1 to 4), "medal", "dollars", "text"}]. Each medal comes one time."""
        new: list[dict[str, Any]] = []
        for key in ORDER:
            row = GOALS[key]
            v = run_value(key, record)
            if row.get("streak"):
                if not is_whole(record):
                    self.streak.pop(key, None)  # a knock-out or a torn limb: the row starts again
                    continue
                if v <= 0.0:
                    continue
                self.streak[key] = int(self.streak.get(key, 0)) + 1
                v = float(self.streak[key])
            if v <= 0.0:
                continue
            best = min(BEST_MAX, max(float(self.best.get(key, 0.0)), v))
            self.best[key] = best
            have = int(self.medals.get(key, 0))
            got = medals_at(key, best)
            for i in range(have, got):
                new.append({
                    "track": key, "tier": i + 1, "medal": MEDALS[i], "dollars": float(row["tiers"][i][1]),
                    # (a track's name is in lower case in the line, but a place keeps its capitals)
                    "text": f"{MEDALS[i].capitalize()} {row.get('medal_name') or row['name'].lower()} medal",
                })
            if got > have:
                self.medals[key] = got
        return new

    def next_of(self, key: str) -> dict[str, Any] | None:
        """The next medal of a track: {"medal", "at", "more", "share", "text"}, or None at the top."""
        row = GOALS[key]
        have = min(len(row["tiers"]), int(self.medals.get(key, 0)))
        if have >= len(row["tiers"]):
            return None
        at = float(row["tiers"][have][0])
        base = float(row["tiers"][have - 1][0]) if have > 0 else 0.0
        best = float(self.best.get(key, 0.0))
        if row.get("streak"):
            # A row counts from zero each time: what is missing is from the row that he has now
            best, base = float(self.streak.get(key, 0)), 0.0
        more = max(0.0, at - best)
        share = max(0.0, min(1.0, (best - base) / max(1e-9, at - base)))
        return {"medal": MEDALS[have], "at": at, "more": round(more, 2), "share": round(share, 4), "text": more_text(key, MEDALS[have], more)}

    def nearest(self) -> dict[str, Any] | None:
        """The next medal that is nearest (the largest share of its step done): the card's one line.
        A track with no value yet does not count: the card names a goal that he has begun."""
        rows = []
        for key in ORDER:
            nx = self.next_of(key)
            begun = float(self.streak.get(key, 0)) if GOALS[key].get("streak") else float(self.best.get(key, 0.0))
            if nx is not None and begun > 0.0:
                rows.append({"track": key, **nx})
        return max(rows, key=lambda r: r["share"]) if rows else None

    def payload(self) -> dict[str, Any]:
        """``SCENE.range.wallet.goals``: each track with its ladder, and the nearest next medal."""
        tracks = []
        for key in ORDER:
            row = GOALS[key]
            have = int(self.medals.get(key, 0))
            tracks.append({
                "key": key, "name": row["name"], "medal_name": str(row.get("medal_name") or ""), "unit": row["unit"], "text": row["text"],
                "count": bool(row.get("count")),
                "streak": bool(row.get("streak")), "now": int(self.streak.get(key, 0)),
                "best": round(float(self.best.get(key, 0.0)), 2), "medals": have,
                "tiers": [
                    {"tier": i + 1, "medal": MEDALS[i], "at": float(at), "dollars": float(d), "got": i < have}
                    for i, (at, d) in enumerate(row["tiers"])
                ],
                "next": self.next_of(key),
            })
        return {"tracks": tracks, "nearest": self.nearest(), "medals": sum(int(self.medals.get(k, 0)) for k in ORDER),
                "medals_max": sum(len(GOALS[k]["tiers"]) for k in ORDER), "crew": self.crew()}

    # -- save -------------------------------------------------------------

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "best": {k: round(float(v), 3) for k, v in sorted(self.best.items()) if k in GOALS and v > 0},
            "medals": {k: int(v) for k, v in sorted(self.medals.items()) if k in GOALS and v > 0},
        }
        streak = {k: int(v) for k, v in sorted(self.streak.items()) if GOALS.get(k, {}).get("streak") and v > 0}
        if streak:
            out["streak"] = streak
        if self.odo_m > 0.0:
            out["odo_m"] = round(float(self.odo_m), 1)
        return out

    @staticmethod
    def from_json(obj: Any) -> GoalState:
        """A broken save gives an empty state. A medal needs its best: a save cannot claim more
        medals than its best value reaches (the wallet would not pay them again, so no harm, but
        the page would show a medal with a bar that is not full)."""
        g = GoalState()
        if not isinstance(obj, dict):
            return g
        best = obj.get("best")
        if isinstance(best, dict):
            for k, v in best.items():
                if k in GOALS and isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)) and v > 0:
                    g.best[k] = min(BEST_MAX, float(v))
        medals = obj.get("medals")
        if isinstance(medals, dict):
            for k, v in medals.items():
                if k in GOALS and isinstance(v, int) and not isinstance(v, bool) and v > 0:
                    g.medals[k] = min(int(v), medals_at(k, float(g.best.get(k, 0.0))))
        streak = obj.get("streak")
        if isinstance(streak, dict):
            for k, v in streak.items():
                if GOALS.get(k, {}).get("streak") and isinstance(v, int) and not isinstance(v, bool) and v > 0:
                    g.streak[k] = int(min(v, g.best.get(k, 0.0)))  # a row is never longer than the best row
        odo = obj.get("odo_m")
        if isinstance(odo, (int, float)) and not isinstance(odo, bool) and math.isfinite(float(odo)) and odo > 0:
            g.odo_m = min(ODO_MAX_M, float(odo))
        return g

    @staticmethod
    def merge(a: GoalState, b: GoalState) -> GoalState:
        """Join two saves: no best and no paid medal is lost (a paid medal is never paid again)."""
        out = GoalState()
        for k in set(a.best) | set(b.best):
            out.best[k] = max(float(a.best.get(k, 0.0)), float(b.best.get(k, 0.0)))
        for k in set(a.medals) | set(b.medals):
            out.medals[k] = max(int(a.medals.get(k, 0)), int(b.medals.get(k, 0)))
        for k in set(a.streak) | set(b.streak):
            out.streak[k] = max(int(a.streak.get(k, 0)), int(b.streak.get(k, 0)))
        out.odo_m = max(float(a.odo_m), float(b.odo_m))
        return out
