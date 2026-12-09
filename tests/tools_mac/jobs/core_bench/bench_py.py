# Runs inside Pyodide (bench_worker.js): Range flights from one source tree, timed per tick, with the
# compiled soft-body core or with the NumPy path (BENCH_ARGS "core"). The result of each flight has
# the sums of the positions of Boop and of each torn limb: the same sums mean the same bits.
# A Far Field flight (the cases "far_..."): a rail, the wind, the catchers and the moving origin,
# with the keys of a player who plays the body. Its result has a hash of all positions and speeds
# at each 10 s of the flight and at its end ("bits"): the same hashes are the same bits.
import collections, cProfile, hashlib, io, json, math, pstats, sys, time, types
A = json.loads(BENCH_ARGS)
TREE = A["tree"]
for k in [k for k in sys.modules if k == "server" or k.startswith("server.") or k == "economy_sim" or k == "softcore_js"]:
    del sys.modules[k]
_seen = globals().setdefault("_BENCH_TREES", set())
sys.path[:] = [p for p in sys.path if not any(p == t or p.startswith(t + "/") for t in _seen)]
_seen.add(TREE)
sys.path.insert(0, TREE + "/tests/server")
sys.path.insert(0, TREE)
_pkg = types.ModuleType("server"); _pkg.__path__ = [TREE + "/server"]; sys.modules["server"] = _pkg
from economy_sim import Player, make_core
from server import toy_backend as tbm, range_hurt as rhm, range_world as rwm, range_hit as rhit

LOW = {"helmet": 0, "kneepads": 0, "chestpad": 0}
CASES = {
    "s3ko": (2, {"cannon": 3, **LOW}, "cannon", 1.0, 20.0, None),
    "s5ko": (4, {"cannon": 3, **LOW}, "cannon", 0.9, -6.0, None),
    "s5ko2": (4, {"cannon": 2, **LOW}, "cannon", 1.0, -6.0, None),
    "s6ko": (5, {"cannon": 3, **LOW}, "cannon", 1.0, 5.0, None),
    "viaduct": ("viaduct", None, "cannon", 0.85, 24.0, [[0.6, 30.0]]),
    "field": ("field", None, "cannon", 0.95, 30.0, None),
    "s1sling": (0, {"sling": 1}, "sling", 0.9, 20.0, None),
}
# The Far Field: (the rail's tier, the Band Crew's level, the pull, the aim)
FAR_KIT = {"sling": 2, "cannon": 3, "helmet": 2, "kneepads": 2, "chestpad": 2, "glide": 2}
FAR_CASES = {
    "far_low": (0, 0, 0.85, 26.0),
    "far_hop": (1, 0, 0.85, 40.0),
    "far_sky": (3, 0, 0.85, 40.0),
    "far_crew": (3, 2, 0.85, 40.0),
}


def far_keys(t, d, h, vx, vy, sup, far):
    """The keys of a player who plays the body (tests/server/measure_far.py "sailor"): (spread, TENSE)."""
    if far.in_updraft or h > 55.0:
        return (not sup), False
    tense = (h < 2.2 + max(0.0, -vy) * 0.22) and vy < 0.5 and d > 100.0
    return ((not tense) and t > 1.0 and vy < 2.0 and not sup), tense


def bits_of(body, far):
    """A hash of each bit of his positions and speeds, and of the origin of the solver's frame."""
    h = hashlib.sha256()
    h.update(body.pos.tobytes()); h.update(body.vel.tobytes())
    h.update(repr((float(far.x0), float(far.y0))).encode())
    return h.hexdigest()[:16]


def run_far(name):
    from server import range_flight as rfl
    rail, crew, pull, ang = FAR_CASES[name]
    p = Player(make_core(seed=7))
    rw = p.core.backend._range
    p.command({"cmd": "set_preset", "preset": 1})
    p.command({"cmd": "range", "on": True}); p.wait(0.2)
    p.command({"cmd": "range_kit", **rfl.VIADUCT_DEFAULT_KIT, **FAR_KIT, "rail": rail, "crew": crew, "open": 6, "carry": False})
    p.command({"cmd": "range_level", "course": "field", "launcher": "cannon"})
    p.wait(0.3)
    assert rw.far.on, "the Far Field did not open"
    a = math.radians(ang)
    p.command({"cmd": "range_launch", "dir": [math.cos(a), math.sin(a)], "pull": pull, "launcher": "cannon"})
    core, far = p.core, rw.far
    body = core.backend._bodies[0]
    ms, marks = [], []
    t, n, hold, tense, tail = 0.0, 0, False, False, 0
    while t < A.get("max_s", 30.0):
        if rw.phase != "flight":
            tail += 1
            if tail > 120: break
        else:
            d, h = far.dist(rw._com[0]), far.height(rw._com[1])
            want_h, want_t = far_keys(t, d, h, float(rw._vcom[0]), float(rw._vcom[1]), bool(body.touching_support), far)
            if want_h != hold:
                p.command({"cmd": "range_hold", "on": want_h}); hold = want_h
            if want_t != tense:
                p.command({"cmd": "range_tense", "on": want_t}); tense = want_t
        t0 = time.perf_counter()
        b = core.step_tick_bundle()
        if b.snapshot is not None:
            core.encode_snapshot(b.snapshot)
        ms.append((time.perf_counter() - t0) * 1000)
        t += 1 / 60; n += 1
        if n % 600 == 0:
            marks.append(bits_of(body, far))
    marks.append(bits_of(body, far))
    run = rw.last_run or {}
    srt = sorted(ms)
    return {"case": name, "ticks": n, "mean": round(sum(ms) / len(ms), 2), "p95": round(srt[int(0.95 * (len(srt) - 1))], 2),
            "launch20_mean": round(sum(ms[:20]) / 20, 2), "rt_worst_1s": None,
            "result": run.get("result"), "why": run.get("why"), "dist": run.get("measures", {}).get("distance_m", 0),
            "catches": int(far.catches), "x0": float(far.x0),
            "pos_sum": float(abs(body.pos).sum()), "limb_sum": [float(abs(dl.pos).sum()) + float(abs(dl.vel).sum()) for dl in (body.hurt.detached.values() if body.hurt is not None else [])],
            "bits": marks}


TW = collections.Counter(); TN = collections.Counter()
def _wrap(cls, name, label):
    f = getattr(cls, name)
    def w(*a, **k):
        t0 = time.perf_counter()
        try:
            return f(*a, **k)
        finally:
            TW[label] += time.perf_counter() - t0; TN[label] += 1
    setattr(cls, name, w)
if A.get("wrap"):
    _wrap(tbm.ToyBackend, "_step_soft_body", "soft_step")
    _wrap(rhm.BodyHurtState, "step_detached", "detached")
    _wrap(rwm.RangeWorld, "tick_begin", "tick_begin")
    _wrap(rwm.RangeWorld, "tick_end", "tick_end")
    _wrap(rwm.RangeWorld, "flush", "flush")
    _wrap(rhit.RangeSlabWorld, "step", "slabs")
    _wrap(tbm.ToyBackend, "_update_body_mood_and_reflexes", "mood")
    _wrap(tbm.ToyBackend, "step", "backend_step")

def run(name, prof):
    lv, kit, launcher, pull, ang, hold = CASES[name]
    p = Player(make_core(seed=7))
    rw = p.core.backend._range
    p.command({"cmd": "set_preset", "preset": 1})
    p.command({"cmd": "range", "on": True}); p.wait(0.2)
    if isinstance(lv, str):
        p.command({"cmd": "range_level", "course": lv, "launcher": launcher})
    else:
        p.command({"cmd": "range_kit", "sling": 0, "cannon": 0, **(kit or {}), "open": 6})
        p.command({"cmd": "range_level", "level": lv})
        p.command({"cmd": "range_kit", "sling": 0, "cannon": 0, **(kit or {}), "open": 6})
    p.wait(0.3)
    a = math.radians(ang)
    TW.clear(); TN.clear()
    bt = getattr(tbm, "_BT", None)
    if bt is not None:
        bt.clear(); tbm._BTN.clear()
    p.command({"cmd": "range_launch", "dir": [math.cos(a), math.sin(a)], "pull": pull, "launcher": launcher})
    core = p.core
    tb = core.backend
    body = tb._bodies[0]
    pr = cProfile.Profile() if prof else None
    rows = []
    t, held, tail = 0.0, False, 0
    snaps = {}
    while t < A.get("max_s", 30.0):
        if rw.phase != "flight":
            tail += 1
            if tail > 120: break
        want = bool(hold) and any(x <= t < y for x, y in hold)
        if want != held:
            p.command({"cmd": "range_hold", "on": want}); held = want
        n0 = TN["soft_step"]
        t0 = time.perf_counter()
        if pr: pr.enable()
        b = core.step_tick_bundle()
        if b.snapshot is not None:
            core.encode_snapshot(b.snapshot)
        if pr: pr.disable()
        ms = (time.perf_counter() - t0) * 1000
        TW["tick"] += ms / 1000; TN["tick"] += 1
        h = getattr(body, "hurt", None)
        rows.append([round(ms, 2), len(rw.slabs.slabs), len(h.detached) if h is not None else 0, rw.last_split, TN["soft_step"] - n0])
        t += 1 / 60
        if len(rows) == 20:
            snaps["launch"] = (dict(TW), dict(TN), dict(bt) if bt is not None else {}, dict(tbm._BTN) if bt is not None else {})
    ms = sorted(r[0] for r in rows)
    q = lambda f: round(ms[min(len(ms) - 1, int(f * (len(ms) - 1)))], 2)
    run = rw.last_run or {}
    w1 = max(sum(r[0] for r in rows[i:i + 60]) / 60 for i in range(0, max(1, len(rows) - 59), 10))
    out = {"case": name, "ticks": len(rows), "mean": round(sum(ms) / len(ms), 2), "p50": q(.5), "p95": q(.95), "max": round(ms[-1], 1),
           "launch20_mean": round(sum(r[0] for r in rows[:20]) / 20, 2),
           "worst_1s_mean": round(w1, 2), "rt_worst_1s": round(min(1.0, 16.667 / w1), 3) if w1 > 0 else 1.0,
           "rt": round(min(1.0, 16.667 * len(ms) / sum(ms)), 3),
           "slabs_max": max(r[1] for r in rows), "det_max": max(r[2] for r in rows),
           "result": run.get("result"), "why": run.get("why"), "gave": run.get("gave"),
           "dist": run.get("measures", {}).get("distance_m", 0),
           "com": [float(x) for x in rw._com], "pos_sum": float(abs(body.pos).sum()), "limb_sum": [float(abs(dl.pos).sum()) + float(abs(dl.vel).sum()) for dl in (body.hurt.detached.values() if body.hurt is not None else [])],
           "TW": {k: round(v * 1000, 1) for k, v in TW.items()}, "TN": dict(TN)}
    if bt is not None:
        out["BT"] = {k: round(v * 1000, 1) for k, v in sorted(bt.items(), key=lambda kv: -kv[1])}
        out["BTN"] = dict(tbm._BTN)
    if "launch" in snaps:
        tw, tn, b0, bn0 = snaps["launch"]
        out["L_TW"] = {k: round(v * 1000, 1) for k, v in tw.items()}; out["L_TN"] = tn
        if bt is not None:
            out["L_BT"] = {k: round(v * 1000, 1) for k, v in sorted(b0.items(), key=lambda kv: -kv[1])}
            out["L_BTN"] = bn0
    if A.get("ticks"):
        out["rows"] = rows
    if pr:
        st = io.StringIO(); ps = pstats.Stats(pr, stream=st)
        ps.sort_stats("tottime").print_stats(35); ps.sort_stats("cumulative").print_stats(45)
        out["prof"] = st.getvalue().replace(TREE, "")
    return out

try:
    from server import soft_core as _sc
    print_core = _sc.CORE.kind if _sc.CORE is not None else None
except ImportError:  # a tree from before the core (main)
    print_core = None
# The play room (Body 1 or Body 2, server/body2.py): a script of hits, a drop, a press and the air,
# (second, command). Its result has a hash of all positions and speeds at each 2 s ("bits").
ROOM_CASES = {"room_b1": False, "room_b2": True}
ROOM_SCRIPT = [
    (0.0, {"cmd": "test_place", "body": 0, "pos": [0.0, 0.0, 0.0], "rest": True}),
    (1.0, {"cmd": "test_spawn", "kind": 0, "size": [0.05, 0, 0], "mass": 1.2, "pos": [-0.45, 0.2, 0.06], "vel": [14.0, 0, 0]}),
    (2.0, {"cmd": "test_place", "body": 0, "pos": [0.55, 0.0, 0.0], "rest": True}),
    (2.5, {"cmd": "test_launch", "body": 0, "vel": [9.0, 1.0, 0.0]}),
    (4.5, {"cmd": "test_place", "body": 0, "pos": [0.0, 0.8, 0.0], "rest": True}),
    (6.0, {"cmd": "clear_props"}),
    (6.5, {"cmd": "test_spawn", "kind": 1, "size": [0.24, 0.04, 0.16], "mass": 16.0, "pos": [0.0, 0.47, 0.0], "vel": [0, -0.6, 0]}),
    (8.0, {"cmd": "clear_props"}),
    (8.0, {"cmd": "set_air", "air": 2.0}),
    (10.0, {"cmd": "set_air", "air": 0.3}),
    (12.0, {"cmd": "set_air", "air": 1.0}),
    (12.5, {"cmd": "test_launch", "body": 0, "vel": [-6.0, 4.0, 0.0]}),
]


def run_room(name):
    from server.protocol import CommandMsg, pack_command
    p = Player(make_core(seed=7))
    core = p.core
    tb = core.backend
    p.command({"cmd": "set_preset", "preset": 1})
    p.command({"cmd": "set_body2", "on": ROOM_CASES[name]})
    p.wait(0.3)
    body = tb._bodies[0]
    TW.clear(); TN.clear()
    rows, marks, todo, seq = [], [], list(ROOM_SCRIPT), 1000
    n_ticks = int(A.get("max_s", 15.0) * 60)
    for k in range(n_ticks):
        t = k / 60
        while todo and todo[0][0] <= t:
            seq += 1
            core.handle(pack_command(CommandMsg(seq=seq, payload=todo.pop(0)[1])))
        t0 = time.perf_counter()
        b = core.step_tick_bundle()
        if b.snapshot is not None:
            core.encode_snapshot(b.snapshot)
        rows.append(round((time.perf_counter() - t0) * 1000, 3))
        if k % 120 == 119:
            h = hashlib.sha256(); h.update(body.pos.tobytes()); h.update(body.vel.tobytes())
            marks.append([round(t, 2), h.hexdigest()[:16]])
    ms = sorted(rows)
    q = lambda f: round(ms[min(len(ms) - 1, int(f * (len(ms) - 1)))], 2)
    w1 = max(sum(rows[i:i + 60]) / 60 for i in range(0, max(1, len(rows) - 59), 10))
    out = {"case": name, "ticks": len(rows), "mean": round(sum(ms) / len(ms), 2), "p50": q(.5), "p95": q(.95),
           "max": round(ms[-1], 1), "worst_1s_mean": round(w1, 2), "rt": round(min(1.0, 16.667 * len(ms) / sum(ms)), 3),
           "pos_sum": float(abs(body.pos).sum()), "limb_sum": [], "bits": marks,
           "TW": {k: round(v * 1000, 1) for k, v in TW.items()}, "TN": dict(TN)}
    if A.get("ticks"):
        out["rows"] = rows
    return out


res = [run_far(n) if n in FAR_CASES else (run_room(n) if n in ROOM_CASES else run(n, A.get("prof", False))) for n in A["cases"]]
for r in res: r["core"] = print_core
json.dumps(res)
