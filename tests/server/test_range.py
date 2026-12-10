"""The Range (docs/RANGE.md, docs/PROTOCOL.md section 10) on the CPU stand-in: the fast checks.

The whole proof of the stages and the scripted new player is tests/server/range_proof.py (slow).
"""
from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from range_rig import StageRig  # noqa: E402
from server import range_levels as rl  # noqa: E402
from server import range_goals as rg  # noqa: E402
from server import range_progress as rp  # noqa: E402
from server import range_world as RW  # noqa: E402
from server.range_wallet import RangeWallet  # noqa: E402
from server.toy_backend import ToyBackend, _tet_signed_volumes  # noqa: E402

DT = 1.0 / 300.0


def _nob(*_a: Any, **_k: Any) -> None:
    return None


class _Rig:
    def __init__(self, *, gravity: str = "normal", range_on: bool = True, seed: int = 1) -> None:
        self.tb = ToyBackend(repo_root=REPO_ROOT, seed=seed)
        self.tb.initialize(_nob)
        self.frame = 0
        self.t = 0.0
        self.events: list[Any] = []
        if gravity != "normal":
            self.cmd("set_gravity", {"mode": gravity})
        if range_on:
            self.cmd("range", {"on": True})
        self.m = np.asarray(self.tb._asset.vert_mass, dtype=np.float64)

    def cmd(self, name: str, args: dict[str, Any]) -> Any:
        return self.tb.apply_command(name, args, frame=self.frame, busy_cb=_nob)

    def step(self, n: int = 1) -> None:
        for _ in range(n):
            out = self.tb.step(5, DT, self.frame, self.t, busy_cb=_nob)
            self.events.extend(out.events)
            self.frame += 1
            self.t += 5 * DT

    @property
    def rw(self) -> RW.RangeWorld:
        return self.tb._range

    @property
    def body(self) -> Any:
        return self.tb._bodies[0]

    def momentum(self) -> np.ndarray:
        return self.m @ self.body.vel.astype(np.float64)

    def launch(self, speed: float, angle_deg: float) -> None:
        a = math.radians(angle_deg)
        assert self.cmd("test_place", {"pos": [0.6, 0.0, 0.0], "rest": True}).ok
        assert self.cmd("test_launch", {"vel": [speed * math.cos(a), speed * math.sin(a), 0.0]}).ok


def test_the_room_keeps_its_right_wall_when_the_range_is_off() -> None:
    r = _Rig(range_on=False)
    r.launch(15.0, 10.0)
    r.step(120)
    assert float(r.body.pos[:, 0].max()) <= float(r.tb._room_max[0]) + 1e-4


def test_leaving_the_range_puts_boop_back_in_the_room_standing_at_rest() -> None:
    """Back in the room, Boop crashed across the floor, dazed (the play-through of 2026-12-09): the
    Range's launcher body started 1.2 m out with vertex speeds of 10 m/s. Now the room's own Reset
    Boop makes him: the same place and the same rest as a reset, and no hard hit after it."""
    ref = _Rig(range_on=False)
    assert ref.cmd("reset", {"body": 0}).ok
    home = ref.body.pos.mean(axis=0).astype(np.float64)
    for stage in (None, 2):
        r = _Rig()
        if stage is not None:
            assert r.cmd("range_kit", {"open": 6}).ok  # the test hook: the stages are open
            assert r.cmd("range_level", {"level": stage}).ok
        r.step(30)
        assert r.cmd("range", {"on": False}).ok
        c = r.body.pos.mean(axis=0).astype(np.float64)
        assert np.allclose(c, home, atol=1e-3), (stage, c, home)
        assert float(np.abs(r.body.vel).max()) < 0.5, stage
        r.step(60)
        moved = float(np.linalg.norm(r.body.pos.mean(axis=0).astype(np.float64)[:2] - home[:2]))
        assert moved < 0.1, (stage, moved)


def test_air_never_adds_energy_per_face() -> None:
    r = _Rig()
    rw = r.rw
    rw.bind_asset(r.tb._asset)
    rng = np.random.default_rng(3)
    spos = r.body.pos[rw._surf_ids]
    n = len(r.body.pos)
    for _ in range(5):
        vel = (rng.normal(size=(n, 3)) * 3.0 + rng.normal(size=3) * 20.0).astype(np.float32)
        f_k, rep = rw.air_forces(spos, vel)
        # the power that the cluster forces give to the body: sum_k F_k . V_k
        assert float(np.sum(f_k * rw.cluster_vel(vel))) <= 1e-6
        assert rep.drag_n > 0.0
        assert np.allclose(f_k.sum(axis=0), rep.force, atol=1e-4)


def test_a_tuck_has_less_drag_than_a_flat_face_and_shadows_count() -> None:
    r = _Rig()
    rw = r.rw
    rw.bind_asset(r.tb._asset)
    # Measure on upright rest Boop facing +Z (in Range room phase, Boop is seated yawed in the sling)
    spos = r.tb._asset.tet_verts[rw._surf_ids]
    vel = np.zeros_like(r.body.pos)
    vel[:, 2] = 20.0  # air on Boop's face
    _f, face = rw.air_forces(spos, vel)
    vel[:] = 0.0
    vel[:, 1] = -20.0  # air from below (head first upward, feet first downward)
    _f, feet = rw.air_forces(spos, vel)
    assert face.area_m2 > feet.area_m2 > 0.0
    # Each windward face that the depth buffer keeps is at most the outline of the body
    bb = spos.max(axis=0) - spos.min(axis=0)
    assert face.area_m2 <= float(bb[0] * bb[1]) * 1.05


def test_far_from_the_origin_boop_rests_like_at_home() -> None:
    r = _Rig()
    x = r.rw.open_x + 1500.0
    assert r.cmd("test_place", {"pos": [x, 0.0, 0.0], "rest": True}).ok
    r.step(90)
    v = float(np.sqrt(np.einsum("ij,ij->i", r.body.vel, r.body.vel).max()))
    vol = float(_tet_signed_volumes(r.body.pos, r.tb._asset.tets).sum()) / float(r.tb._asset.rest_volume)
    assert v < 0.05
    assert vol > 0.98


# ---------------------------------------------------------------------------
# The stages and the wire
# ---------------------------------------------------------------------------


def test_hello_lists_six_stages_launchers_and_limits() -> None:
    r = _Rig()
    h = r.tb.range_hello()
    assert [lv["key"] for lv in h["levels"]] == [row["key"] for row in rl.LEVELS]
    assert len(h["levels"]) == 6
    assert h["launchers"] == ["sling", "cannon"]
    assert h["parts"]["limit_jkg"] == rl.PART_LIMIT_JKG
    assert len(h["parts"]["surf_part"]) == len(r.tb._asset.surf_part)
    for lv in h["levels"]:
        assert any(pc["goal"] for pc in lv["pieces"]), lv["key"]
        assert set(lv["pay"]) == {"rate", "first", "repeat"}


def test_stage_rows_are_whole() -> None:
    kit_keys = set(rp.KIT)
    for row in rl.LEVELS:
        t = row["tests"]
        assert set(t["kit"]) <= kit_keys, row["key"]
        for name in ("weak", "clear"):
            launcher, pull, ang, hold = t[name]
            assert launcher in RW.LAUNCHERS and 0.0 < pull <= 1.0 and -30.0 <= ang <= 85.0 and hold in ("", "spread")
        launcher, pull, ang, hold, change = t["hard"]
        assert launcher in RW.LAUNCHERS and set(change) <= kit_keys
        assert t["band"][0] in RW.LAUNCHERS


def test_pay_table_and_the_rule_of_no_gain_from_an_old_stage() -> None:
    table = [(12, 50, 5), (16, 80, 8), (26, 130, 14), (42, 210, 22), (66, 330, 35), (100, 500, 55)]
    assert [(r["pay"]["rate"], r["pay"]["first"], r["pay"]["repeat"]) for r in rl.LEVELS] == table
    for n in range(1, len(rl.LEVELS)):
        newest = rl.LEVELS[n]["pay"]["rate"] * rp.SHARE_MIN
        assert newest > max(r["pay"]["repeat"] for r in rl.LEVELS[:n])


def test_the_buys_in_price_order() -> None:
    """The price ladder (tests/server/test_range_economy.py proves it with a simulated player)."""
    buys = []
    for key, row in rp.KIT.items():
        for lv, (_v, price) in enumerate(row["tiers"]):
            if lv > 0 and price:
                buys.append((price, key, lv))
    assert [(k, lv) for _p, k, lv in sorted(buys)] == [
        ("pose_spread", 1),  # the first pose (2026-12-09: the poses are buys, the Spread is the first buy)
        ("helmet", 1), ("sling", 1), ("pose_ball", 1), ("kneepads", 1), ("cannon", 2), ("pose_brace", 1), ("chestpad", 1),
        ("booster", 1),  # the Pocket Rocket (the flight you steer, 2026-12-10)
        ("sling", 2), ("pose_air", 1), ("rail", 1), ("helmet", 2), ("kneepads", 2), ("chestpad", 2), ("glide", 1),  # the Hop Rail
        ("cannon", 3), ("booster", 2), ("rail", 2), ("sling", 3), ("glide", 2),  # the Twin Rocket, the Zip Rail
        ("cannon", 4), ("booster", 3), ("glide", 3),  # the Comet Coil, the Comet Rocket and the Comet Wing
        ("rail", 3),  # the Sky Rail
        ("helmet", 3), ("kneepads", 3), ("chestpad", 3),  # the dream items
    ]
    # Each class has at least 4 tiers where a tier is a real step (the wings have 3: GLIDE_TIERS)
    # (a pose has one buy: he owns it or not)
    assert {k: len(r["tiers"]) for k, r in rp.KIT.items()} == {
        "sling": 4, "cannon": 5, "helmet": 4, "kneepads": 4, "chestpad": 4, "glide": 4, "rail": 4, "booster": 4,
        "pose_spread": 2, "pose_ball": 2, "pose_brace": 2, "pose_air": 2}


def test_run_pay_rules() -> None:
    first = rp.run_pay({"level": "s2", "result": "clear", "share": 1.0, "measures": {"distance_m": 9.0}}, 0)
    again = rp.run_pay({"level": "s2", "result": "clear", "share": 1.0, "measures": {"distance_m": 9.0}}, 1)
    assert first.total == 80 and again.total == 8
    low = rp.run_pay({"level": "s2", "result": "weak", "share": 0.05, "measures": {"distance_m": 5.0}}, 0)
    assert low.total == round(16 * rp.SHARE_MIN)
    ko = rp.run_pay({"level": "s2", "result": "ko", "share": 1.0, "measures": {"distance_m": 5.0}}, 0)
    assert ko.total == 16  # a knock-out that met the goal still pays the whole rate, not the prize
    void = rp.run_pay({"level": "s2", "result": "weak", "share": 1.0, "measures": {"distance_m": 1.0}}, 0)
    assert void.total == 0


def test_the_card_offers_the_answer_first_and_skips_the_other_launcher() -> None:
    p = rp.RangeProgress(cleared={"s1": 1, "s2": 1})
    p.settle({"level": "s3", "result": "ko", "part": "pelvis", "share": 0.5, "launcher": "cannon", "measures": {"distance_m": 5.0}})
    offers = p.next_buys(100.0)
    assert offers[0]["key"] == "chestpad"
    # The card's line names the chest pad: the offer names it too, with the money still to go
    # (before: the cheapest buy that the wallet held, a hat for a hurt chest)
    poor = p.next_buys(1.0)
    assert poor[0]["key"] == "chestpad" and poor[0]["price"] > 1.0 and poor[0]["runs"] > 0
    # A weak hit with the stage's gear on and a low pull: more power is the answer
    p.levels.update({"helmet": 1, "kneepads": 1, "sling": 1, "cannon": 1})
    weak = {"level": "s3", "result": "weak", "share": 0.5, "launcher": "cannon", "measures": {"distance_m": 5.0}}
    p.settle({**weak, "launch": {"pull": 0.4, "angle_deg": 20.0}})
    offers = p.next_buys(500.0, n=len(rp.KIT))  # (each offer: the first pose is one of them now)
    assert offers[0]["key"] == "cannon"
    assert offers[-1]["key"] == "sling"  # the Sling does not help the cannon run
    # The same hit with a pull in the next coil's red zone. Since the hurt window (the launch holds
    # range_levels.LAUNCH_HOLD times the limits) the Heavy Coil's whole launch is faster than the
    # Spring Cannon's top, so the coil stays first: the gauge keeps him under its zone. The body
    # before the power (2026-12-08) holds for a coil that gives no more whole speed
    # (test_range_launch.py: the Super Coil waits for the kneepads). The Heavy Coil's red zone at
    # this aim starts at 0.94 on Body 2 (0.85 was in it on Body 1)
    p.settle({**weak, "launch": {"pull": 0.95, "angle_deg": 20.0}})
    use = rp.launcher_use(p.levels, "cannon", {"pull": 0.95, "angle_deg": 20.0})
    assert use["pull_hurt"] and use["grows"] and use["use"]
    offers = [o for o in p.next_buys(500.0, n=len(rp.KIT)) if o["kind"] != "pose"]  # (the gear and the launchers)
    assert [o["key"] for o in offers[:2]] == ["cannon", "chestpad"]
    assert offers[-1]["key"] == "sling"


def test_each_buy_sends_the_numbers_of_its_plain_line() -> None:
    """The card's line under a buy ("His head gets 60% tougher.") comes from now_v and next_v: the
    kit's own values now and after the buy (client/src/range_logic.js buyLine)."""
    for key in rp.KIT:
        for lv in range(rp.kit_top(key)):
            levels = {k: 0 for k in rp.KIT}
            levels[key] = lv
            rows = [r for r in rp.next_buys(levels, 1e6, 1.0, n=len(rp.KIT)) if r["key"] == key]
            if rp.kit_price(key, lv) is None:
                assert not rows
                continue
            (r,) = rows
            assert r["now_v"] == rp.kit_value(key, lv)
            assert r["next_v"] == rp.kit_value(key, lv + 1)
            assert r["parts"] == list(rp.KIT[key].get("parts", ()))


def test_progress_survives_a_save() -> None:
    p = rp.RangeProgress(levels={"helmet": 1, "cannon": 2}, cleared={"s1": 2, "s2": 1}, runs=9)
    q = rp.RangeProgress.from_json(p.to_json())
    assert q.levels == {"helmet": 1, "cannon": 2} and q.cleared == {"s1": 2, "s2": 1} and q.runs == 9
    assert q.walls == 2 and q.level("cannon") == 2


# ---------------------------------------------------------------------------
# Launches on the stand-in
# ---------------------------------------------------------------------------


def _key(run: dict[str, Any]) -> tuple[Any, ...]:
    g = run["goals"][0]
    return (run["result"], round(g["force_n"], 3), tuple(round(v, 3) for v in run["crush"].values()))


def test_the_same_launch_gives_the_same_run() -> None:
    rig = StageRig()
    rig.stage(0, {})
    a = rig.launch("sling", 0.5, 20.0)
    b = rig.launch("sling", 0.5, 20.0)
    assert a["result"] == "weak" and not a["gave"]
    assert _key(a) == _key(b)
    assert a["launch"]["pull"] == pytest.approx(0.5) and a["launch"]["angle_deg"] == pytest.approx(20.0)


def test_stage_one_weak_clear_and_too_hard() -> None:
    rig = StageRig()
    t = rl.LEVELS[0]["tests"]
    rig.stage(0, t["kit"])
    weak = rig.launch(*t["weak"])
    assert weak["result"] == "weak" and not weak["gave"]
    clear = rig.launch(*t["clear"])
    assert clear["result"] == "clear"
    launcher, pull, ang, hold, change = t["hard"]
    rig.stage(0, {**t["kit"], **change})
    hard = rig.launch(launcher, pull, ang, hold)
    assert hard["result"] in ("ko", "pop") and hard["gave"]
    assert rp.run_pay({**hard, "level": "s1"}, 0).total > 0
    # The sling's pouch holds his chest: a full pull knocks him out through it, at launch
    assert hard["part"] == "torso" and hard["why"] == "crush_launch"


def test_each_launcher_keeps_its_own_aim_range() -> None:
    """The sling lobs from 0 to 85 deg, the cannon fires from -30 to 45 deg (the server clamps)."""
    rig = StageRig()
    rig.stage(2, {"cannon": 1})
    low = rig.launch("sling", 0.5, -20.0)
    assert low["launcher"] == "sling" and low["launch"]["angle_deg"] == pytest.approx(0.0)
    high = rig.launch("cannon", 0.5, 80.0)
    assert high["launcher"] == "cannon" and high["launch"]["angle_deg"] == pytest.approx(45.0)


def test_stage_selection_and_the_launcher_pick() -> None:
    r = _Rig()
    assert not r.cmd("range_level", {"level": 3}).ok  # not open
    assert r.cmd("range_kit", {"open": 6, "cannon": 1}).ok
    assert r.cmd("range_level", {"level": 3, "launcher": "cannon"}).ok
    assert r.rw.level_idx == 3 and r.rw.launcher == "cannon"
    assert r.cmd("range_kit", {"cannon": 0}).ok
    assert r.rw.launcher == "sling"
    assert not r.cmd("range_level", {"launcher": "cannon"}).ok


def test_the_kit_tells_the_page_each_tier() -> None:
    """The page draws the gear and the tier marks from kit.tiers (the tier values live in KIT only)."""
    r = _Rig()
    # (the poses are rows of the kit, 2026-12-09: a new player owns none, and the test hook gives
    # each pose that its command does not name)
    no_pose = {"pose_spread": 0, "pose_ball": 0, "pose_brace": 0, "pose_air": 0}
    each_pose = {k: 1 for k in no_pose}
    assert r.rw.kit_json()["tiers"] == {"sling": 0, "cannon": 0, "helmet": 0, "kneepads": 0, "chestpad": 0, "glide": 0, "rail": 0, "booster": 0, **no_pose}
    assert r.cmd("range_kit", {"sling": 2, "cannon": 3, "helmet": 1, "kneepads": 1, "chestpad": 2}).ok
    assert r.rw.kit_json()["tiers"] == {"sling": 2, "cannon": 3, "helmet": 1, "kneepads": 1, "chestpad": 2, "glide": 0, "rail": 0, "booster": 0, **each_pose}


# ---------------------------------------------------------------------------
# The wallet: the Range carries all pay; the room pays nothing
# ---------------------------------------------------------------------------


def _rec(level: str, result: str, share: float = 0.5, dist: float = 6.0, launcher: str = "sling") -> dict[str, Any]:
    return {"level": level, "result": result, "share": share, "launcher": launcher, "measures": {"distance_m": dist}}


def test_the_wallet_pays_a_run_and_sells_the_kit() -> None:
    w = RangeWallet()
    last = w.settle(_rec("s1", "weak", 0.5))
    assert last["total_cents"] == 600 and w.cents == 600  # $12 x 0.5
    hat = int(round(rp.kit_price("helmet", 0) * 100))  # the Hard Hat: the first buy ($12)
    assert hat == 1200
    assert w.buy("helmet") == (False, "funds", {"range": "helmet", "level": 0, "price": hat / 100.0, "money_cents": 600})
    w.settle(_rec("s1", "clear", 1.0))
    # The first clear is also the first clean landing: its bronze medal pays one time (server/range_goals.py)
    medal = int(round(rg.GOALS["landing"]["tiers"][0][1] * 100))
    assert [(x["kind"], x["key"]) for x in w.last["lines"]] == [("first", "s1"), ("medal", "landing")]
    assert w.cents == 5600 + medal and w.walls == 1
    ok, err, res = w.buy("helmet")
    assert ok and err is None and res["level"] == 1 and w.cents == 5600 + medal - hat
    assert w.boosts()["range_gear_head"] == pytest.approx(1.6)
    assert not w.buy("nothing")[0]
    assert w.settle(_rec("s1", "weak", 0.5, dist=1.0))["total_cents"] == 0  # under 2 m: no pay


def test_the_wallet_save_comes_back_once_and_loses_nothing() -> None:
    a = RangeWallet()
    a.settle(_rec("s1", "clear", 1.0))
    a.buy("helmet")
    blob = a.to_json()
    b = RangeWallet()
    b.settle(_rec("s1", "weak", 0.5))  # this session earned $6 before the restore
    assert b.restore(blob)
    assert b.cents == a.cents + 600 and b.progress.level("helmet") == 1 and b.walls == 1
    assert not b.restore(blob)  # once per server session
    c = RangeWallet()
    for bad in (None, 3, {}, {"format": "squishy-range-wallet"}, {"format": "x", "version": 1}, {"format": "squishy-range-wallet", "version": 1, "cents": -5}):
        assert not c.restore(bad) or c.cents == 0


def test_the_shop_sees_each_ladder_and_wears_an_owned_tier() -> None:
    """The shop (client/src/range_shop.js): the wallet's kit rows carry each whole ladder (prices
    from KIT, their one home), the tier owned and the tier worn. A buy wears the new tier; equip
    wears any owned tier (gear: 0 takes it off; a launcher keeps its first real tier); no money moves."""
    w = RangeWallet()
    w.cents = 100_000
    kit = {r["key"]: r for r in w.payload()["kit"]}
    for key, row in rp.KIT.items():
        ladder = kit[key]["tiers"]
        assert [t["level"] for t in ladder] == list(range(len(row["tiers"])))
        assert [t["value"] for t in ladder] == [float(v) for v, _p in row["tiers"]]
        assert [t["price"] for t in ladder[1:]] == [None if p is None else float(p) for _v, p in row["tiers"][1:]]
        assert ladder[0]["price"] is None and kit[key]["worn"] == kit[key]["level"]
    assert kit["cannon"]["tiers"][1]["free_at"] == rp.FREE_CANNON_AT and kit["cannon"]["wear_min"] == 1
    assert kit["sling"]["wear_min"] == 0 and kit["helmet"]["wear_min"] == 0
    # Buy twice: the top tier is worn; wear the first, then none; the physics follows; no money moves
    assert w.buy("helmet")[0] and w.buy("helmet")[0]
    money = w.cents
    assert w.progress.worn_level("helmet") == 2 and w.boosts()["range_gear_head"] == pytest.approx(2.4)
    assert w.equip("helmet", 1) == (True, None, {"range": "helmet", "worn": 1, "level": 2})
    assert w.boosts()["range_gear_head"] == pytest.approx(1.6) and w.cents == money
    assert w.equip("helmet", 0)[0] and w.boosts()["range_gear_head"] == pytest.approx(1.0)
    row = {r["key"]: r for r in w.payload()["kit"]}["helmet"]
    assert row["level"] == 2 and row["worn"] == 0
    # Not owned, not a tier, not a row, or under a launcher's first tier: refused
    for key, lv in (("helmet", 3), ("kneepads", 1), ("cannon", 1), ("cannon", 0), ("nothing", 0), ("helmet", True), ("helmet", "1")):
        assert w.equip(key, lv) == (False, "range", {}), (key, lv)
    # The save keeps the worn tier; a buy wears the new top again
    back = rp.RangeProgress.from_json(w.progress.to_json())
    assert back.worn == {"helmet": 0} and back.boosts()["range_gear_head"] == pytest.approx(1.0)
    w.progress.cleared = {"s1": 1, "s2": 1}  # the Spring Cannon comes free
    assert w.equip("cannon", 1)[0] and not w.equip("cannon", 0)[0]
    assert w.buy("cannon")[0] and w.progress.worn_level("cannon") == 2
    assert w.equip("cannon", 1)[0] and w.boosts()["range_cannon_mps"] == pytest.approx(18.0)
    assert w.buy("cannon")[0] and w.progress.worn_level("cannon") == 3 and "cannon" not in w.progress.worn


def test_range_equip_sets_the_kit_on_the_stage() -> None:
    rig = StageRig()
    t = rl.LEVELS[0]["tests"]
    rig.stage(0, t["kit"])
    run = rig.launch(*t["clear"])
    assert run["result"] == "clear"
    assert rig.p.command({"cmd": "range_buy", "key": "helmet"})["result"]["level"] == 1
    assert rig.rw.kit["range_gear_head"] == pytest.approx(1.6)
    r = rig.p.command({"cmd": "range_equip", "key": "helmet", "level": 0})
    assert r["result"] == {"range": "helmet", "worn": 0, "level": 1}
    assert rig.rw.kit["range_gear_head"] == pytest.approx(1.0) and rig.rw.kit_tiers()["helmet"] == 0
    assert rig.p.command({"cmd": "range_equip", "key": "helmet", "level": 2}).get("ok") is False


def test_the_room_pays_nothing_and_the_range_wallet_pays_its_runs() -> None:
    from economy_sim import Player, make_core

    p = Player(make_core(seed=7))
    scene = p.core.scene_payload()
    assert "economy" not in scene and scene["range"]["wallet"]["money_cents"] == 0
    assert p.command({"cmd": "buy", "tool": 3}).get("ok") is False  # the room sells nothing
    rig = StageRig()
    t = rl.LEVELS[0]["tests"]
    rig.stage(0, t["kit"])
    run = rig.launch(*t["clear"])
    lines = run["pay"]["lines"]
    medals = [x for x in lines if x["kind"] == "medal"]
    assert run["result"] == "clear" and sum(x["cents"] for x in lines if x["kind"] != "medal") == 5000
    # The goal ladders (server/range_goals.py): a new medal pays with its run. A clear is a clean landing
    assert ("landing", 1.0) in [(x["key"], x["value"]) for x in medals]
    money = 5000 + sum(x["cents"] for x in medals)
    assert run["pay"]["total_cents"] == money
    wallet = rig.p.core.scene_payload()["range"]["wallet"]
    assert wallet["money_cents"] == money and wallet["walls_broken"] == 1
    goals = wallet["goals"]
    assert [t["key"] for t in goals["tracks"]] == ["distance", "far", "force", "air", "landing", "moves"]
    assert goals["medals"] == len(medals) and sorted(x["key"] for x in medals) == sorted(
        t["key"] for t in goals["tracks"] for _ in range(t["medals"]))
    force = next(t for t in goals["tracks"] if t["key"] == "force")
    assert force["best"] == pytest.approx(run["measures"]["peak_force_n"], abs=0.01), "a whole run sets the force record"
    assert wallet["save"]["progress"]["goals"]["medals"] == {t["key"]: t["medals"] for t in goals["tracks"] if t["medals"]}
    r = rig.p.command({"cmd": "range_buy", "key": "helmet"})
    assert r.get("ok", True) is not False and r["result"]["money_cents"] == money - 1200  # the Hard Hat: $12
    assert rig.rw.kit["range_gear_head"] == pytest.approx(1.6)
    r = rig.p.command({"cmd": "range_restore", "best": {}, "best_goal": {}, "wallet": {"format": "squishy-range-wallet", "version": 1, "cents": 99}})
    assert r["result"]["wallet"] is True and r["result"]["money_cents"] == money - 1200 + 99


def test_the_room_limits_never_change_a_range_launch() -> None:
    from server.limits import BODY_SPIN_SAFETY_RADS, SAFETY_SPEED_MS

    r = _Rig(range_on=False)
    assert r.rw.vertex_speed_limit(SAFETY_SPEED_MS) == SAFETY_SPEED_MS
    assert r.rw.spin_limit(BODY_SPIN_SAFETY_RADS) == BODY_SPIN_SAFETY_RADS
    r.cmd("range", {"on": True})
    assert r.rw.vertex_speed_limit(SAFETY_SPEED_MS) == RW.VERTEX_SPEED_LIMIT_MPS == 60.0
    assert r.rw.rollback_speed(SAFETY_SPEED_MS * 1.5) == RW.ROLLBACK_SPEED_MPS == 80.0
    assert r.rw.spin_limit(BODY_SPIN_SAFETY_RADS) == RW.SPIN_KEEP_RADS == 14.0
    assert r.rw.test_speed_cap(SAFETY_SPEED_MS) == RW.BODY_SPEED_MAX_MPS == 40.0
    assert r.tb.capabilities().limits_dict()["range_launch_max_mps"] == 40.0


def test_a_knock_out_in_the_launcher_rings_no_bell() -> None:
    """Stage 3 too hard: the cannon's push knocks Boop out, and his limp flight counts no goal."""
    rig = StageRig()
    t = rl.LEVELS[2]["tests"]
    launcher, pull, ang, hold, change = t["hard"]
    rig.stage(2, {**t["kit"], **change})
    run = rig.launch(launcher, pull, ang, hold)
    assert run["result"] == "ko" and str(run["why"]).endswith("_launch"), (run["result"], run["why"])
    assert all(not g["met"] and g["hits"] == 0 and g["force_n"] == 0.0 for g in run["goals"]), run["goals"]
    assert rig.rw.wallet.walls == 0


@pytest.mark.parametrize(("launcher", "pull", "angle"), [("sling", 0.7, 20.0), ("sling", 1.0, 60.0), ("cannon", 0.8, 14.0), ("cannon", 0.5, -20.0)])
def test_the_launch_starts_in_the_seat_the_page_shows(launcher: str, pull: float, angle: float) -> None:
    """The run starts from Boop's exact soft-body seated shape (range_aim -> range_launch: 0.000 m,
    0.000 deg hand-off, zero velocity) inside the seat envelope of seat_pose, bit-equal across runs."""
    starts = []
    for _ in range(2):
        r = _Rig()
        assert r.cmd("range_kit", {"open": 6, "cannon": 1}).ok
        assert r.cmd("range_level", {"level": 2}).ok
        r.step(2)
        assert r.cmd("range_aim", {"launcher": launcher, "angle_deg": angle, "pull": pull}).ok
        r.step(1)
        aim_pos = r.body.pos.copy()
        aim_rot = r.body.core_rot.copy()
        a = math.radians(angle)
        out = r.cmd("range_launch", {"dir": [math.cos(a), math.sin(a)], "pull": pull, "launcher": launcher})
        assert out.ok and out.result["launched"], out
        rw = r.rw
        pos = r.body.pos.astype(np.float64)
        # Zero swap: launch start state matches last aim frame within <= 0.02 m and <= 3 deg (exact 0!)
        assert float(np.linalg.norm(pos - aim_pos.astype(np.float64), axis=1).max()) <= 1e-5
        tr = max(-1.0, min(1.0, (float(np.trace(aim_rot @ r.body.core_rot.T)) - 1.0) * 0.5))
        assert math.degrees(math.acos(tr)) <= 0.5
        assert float(np.max(np.abs(r.body.vel))) == 0.0
        # Physical soft-body sag stays centered inside the launcher's seat envelope
        com = rw._w_com @ pos
        sx, sy, _rot = RW.seat_pose(launcher, angle, pull, rw.com_h, rw.stroke_m(launcher, 1.0))
        lp = rw.launch_point()
        assert math.hypot(com[0] - (float(lp[0]) + sx), com[1] - (float(lp[1]) + sy)) <= 0.08
        starts.append(r.body.pos.copy())
    assert np.array_equal(starts[0], starts[1])


@pytest.mark.parametrize("idx", [0, 2])
def test_a_knock_out_at_launch_shows_at_once(idx: int) -> None:
    """The too-hard launch of stage 1 (sling) and stage 3 (cannon): the give event (the page's stars
    and its knock-out sound) comes in the launcher's stroke, within 0.1 s of the release."""
    r = _Rig()
    t = rl.LEVELS[idx]["tests"]
    launcher, pull, ang, _hold, change = t["hard"]
    assert r.cmd("range_kit", {"open": 6, **t["kit"], **change}).ok
    assert r.cmd("range_level", {"level": idx, "launcher": launcher}).ok
    r.step(2)
    a = math.radians(ang)
    assert r.cmd("range_launch", {"dir": [math.cos(a), math.sin(a)], "pull": pull, "launcher": launcher}).ok
    t0, n0 = r.t, len(r.events)
    gave = None
    while gave is None and r.t - t0 < 0.5:
        r.step(1)
        if any(getattr(ev, "a", None) == RW.RANGE_EV_GAVE for ev in r.events[n0:]):
            gave = r.t - t0
        n0 = len(r.events)
    assert gave is not None and gave <= 0.1, gave
    assert r.rw.run is not None and r.rw.run.ko


def test_a_part_that_gives_out_says_where_and_boop_stays_limp() -> None:
    """The too-hard launch of stage 4: just before the give event of a part comes where that part was
    hit (RANGE_EV_WHERE: a place near Boop, a direction of length 1 or no direction). A knocked-out
    Boop stays dazed until the next launch. The run's result does not change."""
    idx = 3
    r = _Rig()
    t = rl.LEVELS[idx]["tests"]
    launcher, pull, ang, _hold, change = t["hard"]
    assert r.cmd("range_kit", {"open": 6, **t["kit"], **change}).ok
    assert r.cmd("range_level", {"level": idx, "launcher": launcher}).ok
    r.step(2)
    a = math.radians(ang)
    assert r.cmd("range_launch", {"dir": [math.cos(a), math.sin(a)], "pull": pull, "launcher": launcher}).ok
    t0, n0 = r.t, len(r.events)
    pair = None
    while pair is None and r.t - t0 < 6.0:
        r.step(1)
        evs = [ev for ev in r.events[n0:] if getattr(ev, "type", None) == RW.EV_RANGE]
        for k, ev in enumerate(evs):
            if ev.a == RW.RANGE_EV_GAVE:
                assert k > 0 and evs[k - 1].a == RW.RANGE_EV_WHERE, [e.a for e in evs]
                pair = (evs[k - 1], ev)
                break
        n0 = len(r.events)
    assert pair is not None
    where, gave = pair
    assert int(round(where.vec[0])) == int(round(gave.vec[0]))
    com = np.asarray(r.rw._com, dtype=np.float64)
    assert float(np.linalg.norm(np.asarray(where.pos) - com)) <= 0.6
    d = math.hypot(where.vec[1], where.vec[2])
    assert (where.magnitude == 1.0 and d <= 1.0 + 1e-6) or (where.magnitude == 0.0 and d == 0.0)
    if r.rw.run is not None and r.rw.run.ko:
        r.step(120)  # 2 s later, past the stand-in's own stun
        assert r.rw.limp and r.body.dazed_timer > 0.0


def _stretched_s1(width: float) -> dict[str, Any]:
    """Stage 1 at the far end of a stage ``width`` m wide: the same door 8 m from the launcher."""
    from server.range_pieces import seg

    x0 = width - 20.0
    base = rl.LEVELS[0]
    return {
        **base,
        "size": [width, base["size"][1]],
        "launch": [x0, 0.0],
        "pieces": [
            seg("barrier", (x0 + 8.0, 0.0), (x0 + 8.0, 2.3), key="door", need_n=1200.0, mat="cardboard"),
            seg("plank", (x0 + 8.0, 2.46), (x0 + 8.0, 6.0), key="lintel", mat="concrete", w=0.3),
            seg("foam", (width + 0.6, 0.0), (width + 0.6, 6.0), key="foam", soft=0.7, mat="foam"),
        ],
    }


def test_a_stage_of_60_to_300_m_runs_like_a_short_one(monkeypatch: pytest.MonkeyPatch) -> None:
    """The stage width is a free value: stage 1's door moved 40 m and 280 m down the stage gives the
    same run (the pieces act there: the Range space is not held to the room builder's 40 m). A
    shifted stage is not bit for bit the same run (float32 positions round differently far from the
    origin, and the soft contact is chaotic): the hit force stays within the spread of a pull change."""
    runs = {}
    for width in (20.0, 60.0, 300.0):
        row = _stretched_s1(width)
        monkeypatch.setattr(rl, "level", lambda _i, row=row: row)
        rig = StageRig()
        rig.stage(0, {})
        run = rig.launch("sling", 0.7, 20.0)
        assert run["result"] == "clear", (width, run["result"])
        runs[width] = run
    f0 = runs[20.0]["goals"][0]["force_n"]
    for width in (60.0, 300.0):
        assert runs[width]["goals"][0]["force_n"] == pytest.approx(f0, rel=0.15), width


def test_launch_bit_equal_across_again_and_waits() -> None:
    """The same pull gives bit-equal pos/vel after Again, after KO, mid-flight Again, and waits."""
    def _setup(r: _Rig) -> None:
        assert r.cmd("range_kit", {"open": 6, "cannon": 2, "helmet": 1, "kneepads": 1}).ok
        assert r.cmd("range_level", {"level": 2, "launcher": "cannon"}).ok
        r.step(2)

    def _run_pull(r: _Rig, n_ticks: int = 80) -> tuple[np.ndarray, np.ndarray]:
        a = math.radians(20.0)
        assert r.cmd("range_launch", {"dir": [math.cos(a), math.sin(a)], "pull": 0.70, "launcher": "cannon"}).ok
        r.step(n_ticks)
        b = r.tb._bodies[0]
        return b.pos.copy(), b.vel.copy()

    r_ref = _Rig()
    _setup(r_ref)
    ref_pos, ref_vel = _run_pull(r_ref)

    # 1. Again after a completed flight
    assert r_ref.cmd("range_again", {}).ok
    p1, v1 = _run_pull(r_ref)
    assert np.array_equal(p1, ref_pos) and np.array_equal(v1, ref_vel)

    # 2. Again after a mid-flight abort
    a = math.radians(20.0)
    assert r_ref.cmd("range_again", {}).ok
    assert r_ref.cmd("range_launch", {"dir": [math.cos(a), math.sin(a)], "pull": 0.90, "launcher": "cannon"}).ok
    r_ref.step(10)
    assert r_ref.cmd("range_again", {}).ok
    p2, v2 = _run_pull(r_ref)
    assert np.array_equal(p2, ref_pos) and np.array_equal(v2, ref_vel)

    # 3. Again after a hard KO run
    assert r_ref.cmd("range_again", {}).ok
    assert r_ref.cmd("range_launch", {"dir": [math.cos(a), math.sin(a)], "pull": 1.0, "launcher": "cannon"}).ok
    r_ref.step(20)
    assert r_ref.cmd("range_again", {}).ok
    p3, v3 = _run_pull(r_ref)
    assert np.array_equal(p3, ref_pos) and np.array_equal(v3, ref_vel)

    # 4. Different idle wait lengths and random aim drags before launch
    for wait_ticks in (1, 3, 7, 33):
        rw = _Rig()
        _setup(rw)
        rw.cmd("range_aim", {"launcher": "cannon", "angle_deg": -15.0, "pull": 0.9})
        rw.step(wait_ticks)
        rw.cmd("range_aim", {"launcher": "cannon", "angle_deg": 20.0, "pull": 0.70})
        rw.step(1)
        pw, vw = _run_pull(rw)
        assert np.array_equal(pw, ref_pos), f"pos differed after wait={wait_ticks}"
        assert np.array_equal(vw, ref_vel), f"vel differed after wait={wait_ticks}"


def test_seat_deform_material_sag_zero_penetration_and_gear() -> None:
    """Soft-body seat solver: Jelly sags/compresses more than Rubber, zero collider penetration,
    zero velocity, and gear stiffness/weight visibly changes the seated deformation."""
    from server.range_seat import pouch_inner_u

    r = _Rig()
    assert r.cmd("range_kit", {"open": 6, "sling": 2, "cannon": 2}).ok
    assert r.cmd("range_level", {"level": 2}).ok
    r.step(1)
    asset = r.tb._asset
    assert asset is not None and r.rw._vpart is not None

    # Sling: Jelly (0) sinks deeper into the leather cradle than Rubber (2), with zero penetration
    u_com = {}
    for preset in (0, 2):
        assert r.cmd("set_preset", {"preset": preset}).ok
        assert r.cmd("range_aim", {"launcher": "sling", "angle_deg": 45.0, "pull": 1.0}).ok
        r.step(1)
        pos = r.body.pos.astype(np.float64)
        assert float(np.max(np.abs(r.body.vel))) == 0.0
        lp = r.rw.launch_point()
        fr = RW.sling_rig_frame(45.0, 1.0, r.rw.com_h, r.rw.stroke_m("sling", 1.0))
        rel = pos - np.array([lp[0] + fr["origin"][0], lp[1] + fr["origin"][1], 0.0])
        u = rel[:, 0] * fr["eu"][0] + rel[:, 1] * fr["eu"][1]
        v = rel[:, 0] * fr["ev"][0] + rel[:, 1] * fr["ev"][1]
        z = rel[:, 2]
        prm = fr["params"]
        in_r = (np.abs(z) <= prm["w_z"]) & (v >= -prm["h_bot"]) & (v <= prm["h_top"])
        u_req, _, _ = pouch_inner_u(v[in_r], z[in_r], prm)
        assert float(np.max(u_req - u[in_r])) <= 5e-4
        com = r.rw._w_com @ pos
        u_com[preset] = float((com[0] - lp[0] - fr["origin"][0]) * fr["eu"][0] + (com[1] - lp[1] - fr["origin"][1]) * fr["eu"][1])
    assert u_com[0] < u_com[2] - 0.015, f"Jelly must sag deeper than Rubber: {u_com}"

    # Cannon: Jelly compresses shorter onto the piston plate than Rubber, with zero plate penetration
    lens = {}
    for preset in (0, 2):
        assert r.cmd("set_preset", {"preset": preset}).ok
        assert r.cmd("range_aim", {"launcher": "cannon", "angle_deg": 10.0, "pull": 1.0}).ok
        r.step(1)
        pos = r.body.pos.astype(np.float64)
        lp = r.rw.launch_point()
        fr = RW.cannon_rig_frame(10.0, 1.0, r.rw.com_h, r.rw.stroke_m("cannon", 1.0))
        rel = pos - np.array([lp[0] + fr["pivot"][0], lp[1] + fr["pivot"][1], 0.0])
        xb = rel[:, 0] * fr["eu"][0] + rel[:, 1] * fr["eu"][1]
        assert float(np.max(fr["plate_x"] - xb)) <= 5e-4
        lens[preset] = float(xb.max() - xb.min())
    assert lens[0] < lens[2] - 0.015, f"Jelly must compress more than Rubber in cannon: {lens}"

    # Gear changes seated shape deterministically
    p_bare = r.body.pos.copy()
    assert r.cmd("range_kit", {"helmet": 2, "chestpad": 2, "kneepads": 2}).ok
    r.step(1)
    p_gear = r.body.pos.copy()
    assert float(np.max(np.abs(p_bare - p_gear))) > 0.005
