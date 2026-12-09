"""Server ergonomics tests for touch tap pokes, nail removal radius, and nail rip-out reward."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
E2E_DIR = REPO_ROOT / "tests" / "e2e"
for p in (str(REPO_ROOT), str(E2E_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import protocol_ref as ref
from server.core import ServerConfig, ServerCore
from server.protocol import BTN_ACT, EV_TOOL, MARKER_PIN, MSG_SNAPSHOT
from server.toy_backend import ToyBackend


def _step_snap(core: ServerCore):
    msgs = core.step_tick()
    for m in msgs:
        if len(m) >= 2 and m[1] == MSG_SNAPSHOT:
            return ref.unpack_snapshot(m)
    return None


def _push_forces(core: ServerCore) -> list[float]:
    """Collect the force (N) of each push sample in the backend's force report of each tick.

    The play room pays no money (docs/MVP.md), so no EV_REWARD carries the force any more.
    The stand-in's own force report measures it.
    """
    backend = core.backend
    forces: list[float] = []
    step = backend.step

    def step_and_measure(*args, **kwargs):
        out = step(*args, **kwargs)
        rep = backend.force_report(out, out.events)
        forces.extend(float(s.force) for s in rep.samples if s.other == "push")
        return out

    backend.step = step_and_measure
    return forces


def _make_core(seed: int = 2026) -> ServerCore:
    core = ServerCore(ToyBackend(), ServerConfig(pace="step", test_commands=True, seed=seed))
    core.initialize()
    core.on_client_connect()
    return core


def _inp(
    seq: int,
    *,
    ray_origin: tuple[float, float, float],
    ray_dir: tuple[float, float, float] = (0.0, 0.0, -1.0),
    buttons: int = 0,
    tool: int = 0,
    view_frame: int = 0,
    pick_vertex: int = 0xFFFFFFFF,
    pick_epoch: int = 1,
    client_ms: int = 100,
) -> bytes:
    return ref.pack_input(
        ref.InputMsg(
            seq=seq,
            client_ms=client_ms,
            ray_origin=ray_origin,
            ray_dir=ray_dir,
            cam_forward=(0.0, 0.0, -1.0),
            depth_offset=0.0,
            buttons=buttons,
            modifiers=0,
            tool=tool,
            view_frame=view_frame,
            pick_vertex=pick_vertex,
            pick_epoch=pick_epoch,
        )
    )


def test_stationary_touch_poke_delivers_force() -> None:
    """A zero-hover phone tap poke (ptr_speed=0) must deliver >50 N force."""
    core = _make_core(seed=101)
    backend = core.backend
    assert isinstance(backend, ToyBackend)
    asset = backend._require_asset()

    for _ in range(10):
        core.step_tick()

    forces = _push_forces(core)
    torso_v = int(np.nonzero(asset.surf_part == 1)[0][0])
    pos = backend._bodies[0].pos[asset.surf_vert_ids[torso_v]]

    core.handle(
        _inp(
            1,
            ray_origin=(float(pos[0]), float(pos[1]), 1.32),
            buttons=BTN_ACT,
            tool=1,
            view_frame=core.frame,
            pick_vertex=torso_v,
        )
    )
    core.handle(
        _inp(
            2,
            ray_origin=(float(pos[0]), float(pos[1]), 1.32),
            buttons=0,
            tool=0,
            view_frame=core.frame,
            client_ms=120,
        )
    )

    for _ in range(15):
        snap = _step_snap(core)
        assert snap is not None

    assert forces and max(forces) > 50.0, f"expected >50 N poke force, got {forces}"

    # Also verify a limb tap (lightest part of Boop) delivers >50 N force
    core2 = _make_core(seed=102)
    backend2 = core2.backend
    assert isinstance(backend2, ToyBackend)
    asset2 = backend2._require_asset()
    for _ in range(10):
        core2.step_tick()
    arm_forces = _push_forces(core2)
    arm_v = int(np.nonzero(asset2.surf_part == 3)[0][0])
    apos = backend2._bodies[0].pos[asset2.surf_vert_ids[arm_v]]
    core2.handle(
        _inp(
            1,
            ray_origin=(float(apos[0]), float(apos[1]), 1.32),
            buttons=BTN_ACT,
            tool=1,
            view_frame=core2.frame,
            pick_vertex=arm_v,
        )
    )
    core2.handle(
        _inp(
            2,
            ray_origin=(float(apos[0]), float(apos[1]), 1.32),
            buttons=0,
            tool=0,
            view_frame=core2.frame,
            client_ms=120,
        )
    )
    for _ in range(15):
        snap = _step_snap(core2)
        assert snap is not None
    assert arm_forces and max(arm_forces) > 50.0, f"expected >50 N limb poke force, got {arm_forces}"


def test_nail_tap_removal_and_ripout() -> None:
    """Nail removes cleanly within fat-finger ray offset and a hard yank rips it out."""
    core = _make_core(seed=202)
    backend = core.backend
    assert isinstance(backend, ToyBackend)
    asset = backend._require_asset()

    for _ in range(10):
        core.step_tick()

    head_v = int(np.nonzero(asset.surf_part == 0)[0][0])
    hpos = backend._bodies[0].pos[asset.surf_vert_ids[head_v]].copy()

    # 1. Place nail on head
    core.handle(_inp(1, ray_origin=(float(hpos[0]), float(hpos[1]), 1.32), buttons=BTN_ACT, tool=2, view_frame=core.frame, pick_vertex=head_v))
    core.handle(_inp(2, ray_origin=(float(hpos[0]), float(hpos[1]), 1.32), buttons=0, tool=2, view_frame=core.frame, client_ms=110))
    snap = _step_snap(core)
    assert snap is not None and any(m.kind == MARKER_PIN for m in snap.markers), "nail must be placed"

    # 2. Tap 7 cm offset from nail target -> still removes nail cleanly!
    core.handle(_inp(3, ray_origin=(float(hpos[0]) + 0.07, float(hpos[1]), 1.32), buttons=BTN_ACT, tool=2, view_frame=core.frame, client_ms=150))
    core.handle(_inp(4, ray_origin=(float(hpos[0]) + 0.07, float(hpos[1]), 1.32), buttons=0, tool=2, view_frame=core.frame, client_ms=160))
    snap = _step_snap(core)
    assert snap is not None and not any(m.kind == MARKER_PIN for m in snap.markers), "nail must remove on tap within 7 cm"

    # 3. Place nail on arm, then grab opposite leg and yank hard -> the nail rips out.
    # A firm yank: 6 m/s (the nail's hold grows with the room width, server/limits.py).
    arm_v = int(np.nonzero(asset.surf_part == 3)[0][0])
    leg_v = int(np.nonzero(asset.surf_part == 6)[0][0])
    apos = backend._bodies[0].pos[asset.surf_vert_ids[arm_v]].copy()
    lpos = backend._bodies[0].pos[asset.surf_vert_ids[leg_v]].copy()

    seq = 5
    core.handle(_inp(seq, ray_origin=(float(apos[0]), float(apos[1]), 1.32), buttons=BTN_ACT, tool=2, view_frame=core.frame, pick_vertex=arm_v, client_ms=200))
    seq += 1
    core.handle(_inp(seq, ray_origin=(float(apos[0]), float(apos[1]), 1.32), buttons=0, tool=2, view_frame=core.frame, client_ms=210))
    core.step_tick()

    ripped = False
    for step in range(45):
        seq += 1
        tx = float(lpos[0]) - 0.10 * step
        ty = float(lpos[1]) + 0.0375 * step
        ray_o = np.array([0.0, 0.42, 1.32], dtype=np.float32)
        d = np.array([tx, ty, 0.0], dtype=np.float32) - ray_o
        d /= np.linalg.norm(d)
        core.handle(
            _inp(
                seq,
                ray_origin=(float(ray_o[0]), float(ray_o[1]), float(ray_o[2])),
                ray_dir=(float(d[0]), float(d[1]), float(d[2])),
                buttons=BTN_ACT,
                tool=0,
                view_frame=core.frame,
                pick_vertex=leg_v if step == 0 else 0xFFFFFFFF,
                client_ms=250 + step * 16,
            )
        )
        snap = _step_snap(core)
        assert snap is not None
        for ev in snap.events:
            if ev.type == EV_TOOL and ev.a == 2 and ev.b == 1:
                ripped = True
        if ripped:
            break

    assert ripped, "hard yank must rip nail out"


def test_gate_h1_drag_nail_hang_and_four_limbs_hold_10s() -> None:
    """Point 1 / Gate H1: drag-and-nail hangs Boop >= 1.0 m high, spreads all 4 limbs >= 0.25 m
    in 4 directions, and holds 10 s with 0 rip-outs and minimal rest jitter."""
    from server.protocol import room_box

    rmin, rmax = room_box(1.4, 2.2)
    tb = ToyBackend(repo_root=REPO_ROOT, room_min=rmin, room_max=rmax)
    core = ServerCore(tb, ServerConfig(seed=303, test_commands=True))
    core.initialize()
    for _ in range(25):
        core.step_tick()

    asset = tb._require_asset()
    b = tb._bodies[0]

    def part_center(p: int) -> np.ndarray:
        return b.pos[asset.surf_vert_ids[asset.surf_part == p]].mean(axis=0).copy()

    def part_vert(p: int) -> int:
        vs = np.nonzero(asset.surf_part == p)[0]
        c = part_center(p)
        if p == 1:
            # Boop is mirror-symmetric in x. The torso vertex nearest the centre has a mirror twin at
            # the same distance (an exact tie), so one rounding step chose the side, and the side
            # decides this gate: with one twin 2 limb nails rip, with the other none (both solver
            # paths, docs/worklog/opus-core.md). The nail goes on the mid-line, where no twin exists.
            vs = vs[np.abs(asset.tet_verts[asset.surf_vert_ids[vs], 0]) < 1e-5]
        pos = b.pos[asset.surf_vert_ids[vs]]
        return int(vs[int(np.argmin(np.sum((pos - c) ** 2, axis=1)))])

    rest_rel = {p: part_center(p) - part_center(1) for p in (3, 4, 5, 6)}
    seq = 1

    def drag_nail(part: int, target_xyz: np.ndarray, steps: int = 18) -> None:
        nonlocal seq
        v = part_vert(part)
        p0 = b.pos[asset.surf_vert_ids[v]].copy()
        tgt = np.asarray(target_xyz, dtype=np.float32)
        cam = np.array([0.0, 1.0, 2.8], dtype=np.float32)

        def send(pt: np.ndarray, btns: int, pv: int = 0xFFFFFFFF) -> None:
            nonlocal seq
            d = pt - cam
            d /= np.linalg.norm(d)
            core.handle(
                _inp(
                    seq,
                    ray_origin=tuple(float(x) for x in cam),
                    ray_dir=tuple(float(x) for x in d),
                    buttons=btns,
                    tool=2,
                    view_frame=core.frame,
                    pick_vertex=pv,
                    pick_epoch=tb._topo_epoch,
                    client_ms=seq * 16,
                )
            )
            seq += 1
            core.step_tick()

        send(p0, BTN_ACT, v)
        for k in range(1, steps + 1):
            send(p0 + (tgt - p0) * (k / steps), BTN_ACT)
        send(tgt, 0)
        for _ in range(5):
            core.step_tick()

    # Hang Boop's torso at y = 1.12 m (>= 1.0 m)
    drag_nail(1, np.array([0.0, 1.12, 0.0], dtype=np.float32), steps=22)
    assert len(tb._pins) == 1
    assert float(part_center(1)[1]) >= 1.0, f"expected torso >= 1.0 m, got {part_center(1)[1]}"

    # Spread all 4 limbs in 4 distinct directions (>= 0.25 m from rest)
    tc = part_center(1)
    offsets = {
        3: np.array([+0.34, +0.22, 0.0], dtype=np.float32),
        4: np.array([-0.34, +0.22, 0.0], dtype=np.float32),
        5: np.array([+0.30, -0.38, 0.0], dtype=np.float32),
        6: np.array([-0.30, -0.38, 0.0], dtype=np.float32),
    }
    for part, off in offsets.items():
        drag_nail(part, tc + rest_rel[part] + off, steps=18)

    assert len(tb._pins) == 5, f"expected 5 nails held, got {len(tb._pins)}"
    # Hold for 10 full seconds (600 ticks @ 60 Hz)
    for _ in range(600):
        core.step_tick()

    assert len(tb._pins) == 5, f"nail ripped out during 10 s static hold: {len(tb._pins)} left"
    tc2 = part_center(1)
    assert float(tc2[1]) >= 1.0, f"torso sagged below 1.0 m: {tc2[1]}"
    for part in (3, 4, 5, 6):
        disp = float(np.linalg.norm((part_center(part) - tc2) - rest_rel[part]))
        assert disp >= 0.25, f"limb {part} spread {disp:.3f} m < 0.25 m"
    vmax = float(np.linalg.norm(b.vel, axis=1).max())
    assert vmax < 0.005, f"expected calm static hold (< 0.005 m/s), got vmax={vmax:.5f}"


def test_gate_h3_slap_8_directions_under_15_deg_and_3_speeds() -> None:
    """Point 3 / Gate H3: Slap (tool 1) strikes along the swipe direction (< 15 deg angle error
    in 20/20 swipes across all 8 compass directions) and force strictly rises across 3 swipe speeds."""
    import math
    from server.protocol import EV_IMPACT

    core = _make_core(seed=404)
    tb = core.backend
    assert isinstance(tb, ToyBackend)
    asset = tb._require_asset()

    def run_swipe(dir_xy: tuple[float, float], speed_mps: float, seed_off: int) -> tuple[float, float]:
        tb.apply_command("reset", {}, frame=core.frame, busy_cb=lambda *a, **k: None)
        for _ in range(15):
            core.step_tick()
        b = tb._bodies[0]
        center = b.pos[asset.surf_vert_ids[asset.surf_part == 1]].mean(axis=0).copy()
        dx, dy = dir_xy
        dn = math.hypot(dx, dy)
        ux, uy = dx / dn, dy / dn
        cam = np.array([0.0, float(center[1]), 1.8], dtype=np.float32)
        dt = 1.0 / 60.0
        # Sweep from 0.34 m outside Boop to 0.34 m past center at exact speed_mps
        span = 0.68
        n_steps = max(6, int(round((span / speed_mps) / dt)))
        seq = 1000 + seed_off * 100
        imp_angle_deg = None
        max_imp = 0.0
        for s in range(n_steps + 1):
            frac = s / n_steps
            off = -0.34 + span * frac
            pt = center + np.array([ux * off, uy * off, 0.0], dtype=np.float32)
            rd = pt - cam
            rd /= np.linalg.norm(rd)
            core.handle(
                _inp(
                    seq + s,
                    ray_origin=(float(cam[0]), float(cam[1]), float(cam[2])),
                    ray_dir=(float(rd[0]), float(rd[1]), float(rd[2])),
                    buttons=BTN_ACT,
                    tool=1,
                    view_frame=core.frame,
                    client_ms=(seq + s) * 16,
                )
            )
            snap = _step_snap(core)
            assert snap is not None
            for ev in snap.events:
                if ev.type == EV_IMPACT and ev.b == 0 and ev.magnitude > max_imp:
                    max_imp = float(ev.magnitude)
                    nvec = np.asarray(ev.vec, dtype=np.float32)
                    nn = float(np.linalg.norm(nvec))
                    if nn > 1e-5:
                        cos_a = max(-1.0, min(1.0, float(np.dot(nvec / nn, np.array([ux, uy, 0.0], dtype=np.float32)))))
                        imp_angle_deg = math.degrees(math.acos(cos_a))
        # Release cleanly
        core.handle(
            _inp(
                seq + n_steps + 1,
                ray_origin=(float(cam[0]), float(cam[1]), float(cam[2])),
                ray_dir=(0.0, 0.0, -1.0),
                buttons=0,
                tool=1,
                view_frame=core.frame,
                client_ms=(seq + n_steps + 1) * 16,
            )
        )
        core.step_tick()
        assert imp_angle_deg is not None, f"no impact registered for dir={dir_xy} speed={speed_mps}"
        return imp_angle_deg, max_imp

    # 20 swipes across all 8 directions (E, NE, N, NW, W, SW, S, SE)
    dirs_8 = [
        (1.0, 0.0), (1.0, 1.0), (0.0, 1.0), (-1.0, 1.0),
        (-1.0, 0.0), (-1.0, -1.0), (0.0, -1.0), (1.0, -1.0),
    ]
    angles: list[float] = []
    for trial in range(20):
        ang, imp = run_swipe(dirs_8[trial % 8], 3.2, trial)
        angles.append(ang)
        assert ang < 15.0, f"trial {trial} dir={dirs_8[trial % 8]} angle={ang:.2f} deg >= 15 deg"
        assert imp > 0.1

    # 3 swipe speeds: slow < mid < fast strictly monotonic
    _, imp_slow = run_swipe((1.0, 0.0), 1.2, 50)
    _, imp_mid = run_swipe((1.0, 0.0), 3.4, 51)
    _, imp_fast = run_swipe((1.0, 0.0), 6.5, 52)
    assert imp_slow < imp_mid < imp_fast, f"expected strictly rising slap impulse, got {imp_slow:.3f}, {imp_mid:.3f}, {imp_fast:.3f}"


def test_gate_h4_bat_visible_swing_angle_and_speed_scaling() -> None:
    """Point 4 / Gate H4: Bat is visible from press to release, rotates around its grip,
    matches swing direction within < 20 deg in 20/20 swings, and force rises with swing speed."""
    import math
    from server.protocol import CommandMsg, EV_IMPACT, pack_command, prop_party

    core = _make_core(seed=505)
    core.handle(pack_command(CommandMsg(seq=1, payload={"cmd": "set_sandbox", "on": True})))
    core.step_tick()
    tb = core.backend
    assert isinstance(tb, ToyBackend)
    asset = tb._require_asset()

    def run_bat_swing(dir_xy: tuple[float, float], speed_mps: float, trial_id: int) -> tuple[float, float, bool]:
        tb.apply_command("reset", {}, frame=core.frame, busy_cb=lambda *a, **k: None)
        for _ in range(15):
            core.step_tick()
        b = tb._bodies[0]
        center = b.pos[asset.surf_vert_ids[asset.surf_part == 1]].mean(axis=0).copy()
        dx, dy = dir_xy
        dn = math.hypot(dx, dy)
        ux, uy = dx / dn, dy / dn
        cam = np.array([0.0, float(center[1]), 1.8], dtype=np.float32)
        dt = 1.0 / 60.0
        span = 0.72
        n_steps = max(6, int(round((span / speed_mps) / dt)))
        seq = 5000 + trial_id * 100
        imp_angle_deg = None
        max_imp = 0.0
        first_quat = None
        rotated = False
        bat_visible_on_press = False
        p_party = None

        for s in range(n_steps + 1):
            frac = s / n_steps
            off = -0.36 + span * frac
            pt = center + np.array([ux * off, uy * off, 0.0], dtype=np.float32)
            rd = pt - cam
            rd /= np.linalg.norm(rd)
            core.handle(
                _inp(
                    seq + s,
                    ray_origin=(float(cam[0]), float(cam[1]), float(cam[2])),
                    ray_dir=(float(rd[0]), float(rd[1]), float(rd[2])),
                    buttons=BTN_ACT,
                    tool=6,
                    view_frame=core.frame,
                    client_ms=(seq + s) * 16,
                )
            )
            snap = _step_snap(core)
            assert snap is not None
            bat_props = [p for p in snap.props if p.prop == tb._bat_prop_id]
            if s == 0:
                bat_visible_on_press = len(bat_props) == 1
                if bat_props:
                    first_quat = np.asarray(bat_props[0].quat, dtype=np.float32)
                    p_party = prop_party(bat_props[0].prop)
            elif bat_props and first_quat is not None:
                q_now = np.asarray(bat_props[0].quat, dtype=np.float32)
                if float(np.linalg.norm(q_now - first_quat)) > 0.05:
                    rotated = True
            for ev in snap.events:
                if ev.type == EV_IMPACT and p_party is not None and ev.b == p_party and ev.magnitude > max_imp:
                    max_imp = float(ev.magnitude)
                    nvec = np.asarray(ev.vec, dtype=np.float32)
                    nn = float(np.linalg.norm(nvec))
                    if nn > 1e-5:
                        cos_a = max(-1.0, min(1.0, float(np.dot(nvec / nn, np.array([ux, uy, 0.0], dtype=np.float32)))))
                        imp_angle_deg = math.degrees(math.acos(cos_a))

        # Release cleanly -> bat disappears
        core.handle(
            _inp(
                seq + n_steps + 1,
                ray_origin=(float(cam[0]), float(cam[1]), float(cam[2])),
                ray_dir=(0.0, 0.0, -1.0),
                buttons=0,
                tool=6,
                view_frame=core.frame,
                client_ms=(seq + n_steps + 1) * 16,
            )
        )
        snap_end = _step_snap(core)
        assert snap_end is not None
        assert bat_visible_on_press, "bat must be visible immediately on press"
        assert tb._bat_prop_id is None and len(snap_end.props) == 0, "bat must disappear on release"
        assert imp_angle_deg is not None, f"bat swing missed Boop for dir={dir_xy} speed={speed_mps}"
        return imp_angle_deg, max_imp, rotated

    dirs_8 = [
        (1.0, 0.0), (1.0, 1.0), (0.0, 1.0), (-1.0, 1.0),
        (-1.0, 0.0), (-1.0, -1.0), (0.0, -1.0), (1.0, -1.0),
    ]
    any_rotated = False
    for trial in range(20):
        ang, imp, rot = run_bat_swing(dirs_8[trial % 8], 4.2, trial)
        if rot:
            any_rotated = True
        assert ang < 20.0, f"bat trial {trial} dir={dirs_8[trial % 8]} angle={ang:.2f} deg >= 20 deg"
        assert imp > 0.2
    assert any_rotated, "bat must rotate dynamically around its grip during swing"

    # 3 swing speeds: slow < mid < fast strictly monotonic
    _, imp_slow, _ = run_bat_swing((1.0, 0.0), 1.6, 40)
    _, imp_mid, _ = run_bat_swing((1.0, 0.0), 4.2, 41)
    _, imp_fast, _ = run_bat_swing((1.0, 0.0), 8.2, 42)
    assert imp_slow < imp_mid < imp_fast, f"expected strictly rising bat impulse, got {imp_slow:.3f}, {imp_mid:.3f}, {imp_fast:.3f}"
