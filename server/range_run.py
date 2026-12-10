"""Runs with picks (docs/RANGE.md section 15).

A run is a chain of short challenges, drawn fresh each time from a pool, harder as it goes on.
Each challenge gives a few tries. A clear offers three powers (server/range_powers.py), and the
player takes one. The powers stack into a Boop that nobody designed. The run ends when the last
challenge is cleared (a win) or when the tries of a challenge are gone (a loss). Then it pays by how
far it got, and it unlocks new powers for the next runs.

The interface:

- ``CHALLENGES``: the pool. A row names a short stage (``level``) or a course (``course``) of the
  Range, its tier (1 easy to 4 hard), the kit that the run lends there, and for the Far Field a goal
  of its own (``goal``: a distance). A new kind of challenge (a course of another branch) is a new
  row; a new kind of goal is a new key in ``goal`` and one line in ``RunMode.judge``.
- ``RunMode``: the state of a run for one RangeWorld (server/range_world.py calls it): ``begin``,
  ``pick``, ``judge`` (a finished launch), ``quit``, ``to_json`` (SCENE.range.runmode) and the meta
  that stays between runs (``meta_json`` / ``restore``: the browser keeps it).

Pure module: the draws come from a seeded generator, so the same seed gives the same run.
"""
from __future__ import annotations

import random
from typing import Any

from . import range_flight as rf
from . import range_levels as rl
from . import range_powers as pw
from . import range_progress as rp

RUN_LENGTH_TIERS = (1, 1, 2, 2, 3, 4)  # the tier of each challenge of a run (6 challenges)
TRIES = 3  # tries at each challenge (Spare Boop adds)
OFFER = 3  # powers offered at each pick
COMBO_WEIGHT = 3.0  # a power that makes a pair with one that he has comes this many times more often
# The pay of a run ($): each cleared challenge by its tier, and a bonus for a won run. A first run
# that clears two challenges pays $24: the price of two first buys of the Shop.
PAY_TIER = {1: 15.0, 2: 30.0, 3: 55.0, 4: 90.0}
PAY_WIN = 100.0
# Each run that clears one challenge or more unlocks this many new powers for each two clears (one
# at least), in range_powers.UNLOCK_ORDER
UNLOCK_EVERY = 2
START_PICK_FROM = 3  # a best run of this many clears gives a pick at the start of each run

# The kit of the Far Field's challenges (range_progress.KIT tiers): the cannon of stage 4 and light gear
_FIELD_KIT = {"sling": 1, "cannon": 2, "helmet": 1, "kneepads": 1, "chestpad": 1}


def _stage(i: int, tier: int) -> dict[str, Any]:
    row = rl.LEVELS[i]
    band = row.get("tests", {}).get("band", ["sling"])
    return {"key": row["key"], "level": i, "course": "", "tier": tier, "kit": dict(row["tests"]["kit"]), "launcher": band[0]}


def _course(key: str, tier: int) -> dict[str, Any]:
    row = rf.LONG_COURSES[key]
    kit = dict(row.get("default_kit") or {}) if row.get("free_kit") else dict(row.get("tests", {}).get("kit") or {})
    out = {"key": key, "level": None, "course": key, "tier": tier, "kit": kit, "launcher": row.get("default_launcher", "sling")}
    if row.get("needs"):
        out["needs"] = row["needs"]
    return out


def _yard(key: str, tier: int) -> dict[str, Any]:
    """A wreck yard (server/wreck_courses.py) as a challenge: it clears at its own share of the yard.
    The run lends the kit that the yards were played with on the page (docs/worklog/wreck-1.md):
    both launchers (two yards need the cannon) and light gear (stone hurts a bare Boop)."""
    out = _course(key, tier)
    out["kit"] = {**out["kit"], **_FIELD_KIT}
    return out


def _far(dist_m: float, tier: int) -> dict[str, Any]:
    return {
        "key": f"far{int(dist_m)}", "level": None, "course": "field", "tier": tier, "kit": dict(_FIELD_KIT),
        "launcher": "cannon", "goal": {"distance_m": float(dist_m)},
        "name": f"Far Field {int(dist_m)} m", "goal_text": f"Fly {int(dist_m)} m. Stay whole.",
    }


# The pool: the Range's own stages and courses, and the Far Field with a distance to beat
CHALLENGES: tuple[dict[str, Any], ...] = (
    _stage(0, 1),  # Cardboard Door
    _stage(2, 1),  # Bullseye Bell
    _course("updraft", 1),
    _far(35.0, 1),
    _yard("w1", 1),  # Tower Row (the wreck yards: server/wreck_courses.py)
    _stage(1, 2),  # Skylight Drop
    _stage(3, 2),  # Brick Wall
    _course("gong", 2),
    _course("wallkick", 2),
    _far(80.0, 2),
    _yard("w2", 2),  # Glass Street
    _yard("w3", 2),  # Hanging Yard
    _stage(4, 3),  # Skip and Dunk
    _course("backdoor", 3),
    _course("highpad", 3),
    _course("float", 3),
    _far(160.0, 3),
    _yard("w5", 3),  # Bounce Alley
    _stage(5, 4),  # The Big Wall
    _course("rampart", 4),
    _course("longhall", 4),
    _course("viaduct", 4),
    _far(320.0, 4),
    _yard("w4", 4),  # Low Blow
    _yard("w6", 4),  # Chaos Yard
)
CHALLENGE = {c["key"]: c for c in CHALLENGES}
FIRST_CHALLENGE = "s1"  # the first challenge of a player's first run: the stage that teaches the pull


class RunMode:
    """One run, and what stays between runs (the meta)."""

    def __init__(self) -> None:
        self.state = "off"  # off | pick | play | over
        self.seed = 1
        self.chain: list[str] = []  # the challenge keys of this run
        self.index = 0  # the challenge now
        self.powers: list[str] = []  # the powers taken, in order
        self.offer: list[str] = []
        self.offer_start = False  # the offer is the start pick
        self.tries_used = 0
        self.cleared = 0
        self.breaks = 0  # goals broken in this flight (the Snowball)
        self.won = False
        self.pay_cents = 0
        self.new_powers: list[str] = []  # the powers that this run unlocked (the summary)
        self.last_judge: dict[str, Any] | None = None
        self.dmg = rp.RangeProgress()  # the cracks that a challenge keeps between its tries
        self.fx = pw.fx_of([])
        # The meta: it stays between runs (the browser keeps it)
        self.runs = 0
        self.best = 0
        self.wins = 0
        self.unlocked = 0  # how many of range_powers.UNLOCK_ORDER are open

    # -- the pool ----------------------------------------------------------

    @property
    def active(self) -> bool:
        return self.state != "off"

    def pool(self) -> list[str]:
        return [*pw.START_POOL, *pw.UNLOCK_ORDER[: self.unlocked]]

    def challenge(self) -> dict[str, Any] | None:
        if not self.chain or self.index >= len(self.chain):
            return None
        return CHALLENGE[self.chain[self.index]]

    def tries_max(self) -> int:
        return TRIES + self.fx.tries

    def tries_left(self) -> int:
        return max(0, self.tries_max() - self.tries_used)

    def _rng(self, salt: str) -> random.Random:
        return random.Random(f"{self.seed}:{self.runs}:{salt}")

    def _draw_chain(self) -> list[str]:
        rng = self._rng("chain")
        out: list[str] = []
        for i, tier in enumerate(RUN_LENGTH_TIERS):
            if i == 0 and self.runs == 0:
                out.append(FIRST_CHALLENGE)
                continue
            rows = [c["key"] for c in CHALLENGES if c["tier"] == tier and c["key"] not in out]
            # One Far Field challenge at most in a run (the others are stages and courses)
            if any(k.startswith("far") for k in out):
                rows = [k for k in rows if not k.startswith("far")] or rows
            out.append(rng.choice(rows))
        return out

    def _draw_offer(self) -> list[str]:
        have = set(self.powers)
        cand = [p for p in self.pool() if p not in have]
        rng = self._rng(f"offer{self.index}:{len(self.powers)}")
        partners = {c["b"] if c["a"] in have else c["a"] for c in pw.COMBOS if (c["a"] in have) != (c["b"] in have)}
        out: list[str] = []
        while cand and len(out) < OFFER:
            w = [COMBO_WEIGHT if p in partners else 1.0 for p in cand]
            p = rng.choices(cand, weights=w)[0]
            out.append(p)
            cand.remove(p)
        return out

    # -- the run -----------------------------------------------------------

    def begin(self, seed: int) -> None:
        """A new run: its chain, no power, and the start pick when the meta has earned it."""
        self.seed = int(seed)
        self.chain = self._draw_chain()
        self.index = 0
        self.powers = []
        self.cleared = 0
        self.tries_used = 0
        self.breaks = 0
        self.won = False
        self.pay_cents = 0
        self.new_powers = []
        self.last_judge = None
        self.dmg = rp.RangeProgress()
        self.fx = pw.fx_of([])
        if self.best >= START_PICK_FROM:
            self.offer = self._draw_offer()
            self.offer_start = True
            self.state = "pick"
        else:
            self.offer = []
            self.offer_start = False
            self.state = "play"

    def pick(self, pid: Any) -> bool:
        """Take one of the offered powers. Then the next challenge is on (play)."""
        if self.state != "pick" or not isinstance(pid, str) or pid not in self.offer:
            return False
        self.powers.append(pid)
        self.fx = pw.fx_of(self.powers)
        self.offer = []
        if not self.offer_start:
            self.index += 1
        self.offer_start = False
        self.tries_used = 0
        self.state = "play"
        return True

    def judge(self, record: dict[str, Any]) -> dict[str, Any]:
        """A launch of the challenge ended (the Range's run record). Returns what it means for the
        run: cleared or not, the tries left, and the state after it."""
        ch = self.challenge()
        if self.state != "play" or ch is None:
            return {}
        goal = ch.get("goal")
        whole = not record.get("gave")
        if goal and "distance_m" in goal:
            dist = float(record.get("measures", {}).get("distance_m", 0.0))
            ok = whole and dist >= float(goal["distance_m"])
            share = min(1.0, dist / max(1.0, float(goal["distance_m"])))
        else:
            ok = record.get("result") == "clear"
            share = float(record.get("share", 0.0))
        self.breaks = 0
        if ok:
            self.cleared += 1
            self.tries_used = 0
            if self.index + 1 >= len(self.chain):
                self.won = True
                self._end()
            else:
                self.offer = self._draw_offer()
                self.offer_start = False
                self.state = "pick"
        else:
            self.tries_used += 1
            if self.tries_left() <= 0:
                self._end()
        self.last_judge = {"cleared": ok, "share": round(share, 3), "tries_left": self.tries_left(), "state": self.state}
        return self.last_judge

    def quit(self) -> None:
        """He leaves the run: it ends here and pays what it cleared."""
        if self.state in ("play", "pick"):
            self._end()

    def close(self) -> None:
        """Back to the Range (after the summary)."""
        self.state = "off"
        self.offer = []
        self.powers = []
        self.fx = pw.fx_of([])

    def _end(self) -> None:
        self.state = "over"
        self.offer = []
        tiers = [CHALLENGE[k]["tier"] for k in self.chain[: self.cleared]]
        pay = sum(PAY_TIER[t] for t in tiers) + (PAY_WIN if self.won else 0.0)
        self.pay_cents = int(round(pay * 100))
        self.runs += 1
        self.best = max(self.best, self.cleared)
        self.wins += 1 if self.won else 0
        n = 0 if self.cleared <= 0 else max(1, self.cleared // UNLOCK_EVERY)
        before = self.unlocked
        self.unlocked = min(len(pw.UNLOCK_ORDER), self.unlocked + n)
        self.new_powers = list(pw.UNLOCK_ORDER[before: self.unlocked])

    def pay_lines(self) -> list[dict[str, Any]]:
        """The pay of the ended run, as the wallet's lines (the card and the motes)."""
        tiers = [CHALLENGE[k]["tier"] for k in self.chain[: self.cleared]]
        lines = [{"kind": "run", "key": "run", "text": f"run: {self.cleared} of {len(self.chain)}",
                  "cents": int(round(sum(PAY_TIER[t] for t in tiers) * 100)), "value": float(self.cleared)}]
        if self.won:
            lines.append({"kind": "first", "key": "run_win", "text": "run won", "cents": int(round(PAY_WIN * 100)), "value": 1.0})
        return [x for x in lines if x["cents"] > 0]

    # -- the kit that the run lends ----------------------------------------

    def kit_levels(self, owned_poses: set[str]) -> dict[str, int]:
        """The kit of the challenge now (range_progress.KIT tiers): the challenge's own kit, the poses
        that he owns, the pose that the challenge needs and the poses and wings of his powers."""
        ch = self.challenge()
        out: dict[str, int] = {k: 0 for k in rp.KIT}
        if ch is not None:
            for k, v in ch["kit"].items():
                if k in out:
                    out[k] = int(v)
            if ch.get("needs") in out:
                out[ch["needs"]] = 1
        for k in owned_poses | self.fx.lend:
            if k in out:
                out[k] = 1
        if self.fx.glide:
            out["glide"] = max(out["glide"], int(self.fx.glide))
        return out

    # -- the wire ----------------------------------------------------------

    def to_json(self) -> dict[str, Any]:
        ch = self.challenge()
        out: dict[str, Any] = {
            "state": self.state,
            "meta": self.meta_json(),
            "pool": len(self.pool()),
            "pool_max": len(pw.POWERS),
        }
        if self.state == "off":
            return out
        out.update({
            "index": self.index,
            "count": len(self.chain),
            "chain": [{"key": k, "tier": CHALLENGE[k]["tier"], "kind": self._kind(CHALLENGE[k])} for k in self.chain],
            "cleared": self.cleared,
            "tries_left": self.tries_left(),
            "tries_max": self.tries_max(),
            "powers": [pw.card_json(p) for p in self.powers],
            "combos": [{"name": c["name"], "words": c["words"], "a": c["a"], "b": c["b"]} for c in pw.combos_of(self.powers)],
            "name": pw.run_name(self.powers),
            "fx": self.fx.to_json(),
            "offer": [self._offer_card(p) for p in self.offer],
            "offer_start": self.offer_start,
            "won": self.won,
            "pay_cents": self.pay_cents,
            "new_powers": [pw.card_json(p) for p in self.new_powers],
            "judge": self.last_judge,
        })
        if ch is not None:
            out["challenge"] = {
                "key": ch["key"], "tier": ch["tier"], "kind": self._kind(ch),
                "name": ch.get("name", ""), "goal_text": ch.get("goal_text", ""),
                "goal": ch.get("goal"),
            }
        return out

    def _offer_card(self, pid: str) -> dict[str, Any]:
        """An offered power's card, with the names of the pairs that it makes with his powers."""
        out = pw.card_json(pid)
        out["pairs"] = [c["name"] for c in pw.combos_of([*self.powers, pid]) if pid in (c["a"], c["b"])]
        return out

    @staticmethod
    def _kind(ch: dict[str, Any]) -> str:
        if ch.get("goal"):
            return "far"
        return "stage"

    def meta_json(self) -> dict[str, Any]:
        return {"runs": self.runs, "best": self.best, "wins": self.wins, "unlocked": self.unlocked,
                "start_pick": self.best >= START_PICK_FROM}

    def restore(self, blob: Any) -> bool:
        """The saved meta (the larger of each number: nothing earned is lost)."""
        if not isinstance(blob, dict):
            return False
        for k in ("runs", "best", "wins", "unlocked"):
            v = blob.get(k)
            if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
                setattr(self, k, max(getattr(self, k), int(v)))
        self.unlocked = min(len(pw.UNLOCK_ORDER), self.unlocked)
        return True
