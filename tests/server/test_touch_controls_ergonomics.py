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
from server.protocol import BTN_ACT, EV_REWARD, EV_TOOL, MARKER_PIN, MSG_SNAPSHOT
from server.toy_backend import ToyBackend


def _step_snap(core: ServerCore):
    msgs = core.step_tick()
    for m in msgs:
        if len(m) >= 2 and m[1] == MSG_SNAPSHOT:
            return ref.unpack_snapshot(m)
    return None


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


def test_stationary_touch_poke_earns_force_and_money() -> None:
    """A zero-hover phone tap poke (ptr_speed=0) must deliver >50 N force and earn money."""
    core = _make_core(seed=101)
    backend = core.backend
    assert isinstance(backend, ToyBackend)
    asset = backend._require_asset()

    for _ in range(10):
        core.step_tick()

    money_before = core.economy.ledger.balance_cents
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

    reward_forces: list[float] = []
    for _ in range(15):
        snap = _step_snap(core)
        assert snap is not None
        for ev in snap.events:
            if ev.type == EV_REWARD:
                reward_forces.append(float(ev.param))

    assert reward_forces and max(reward_forces) > 50.0, f"expected >50 N poke reward, got {reward_forces}"
    assert core.economy.ledger.balance_cents > money_before, "stationary touch poke must earn pay"

    # Also verify a limb tap (lightest part of Boop) earns >50 N force & pay!
    core2 = _make_core(seed=102)
    backend2 = core2.backend
    assert isinstance(backend2, ToyBackend)
    asset2 = backend2._require_asset()
    for _ in range(10):
        core2.step_tick()
    money_before2 = core2.economy.ledger.balance_cents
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
    arm_forces: list[float] = []
    for _ in range(15):
        snap = _step_snap(core2)
        assert snap is not None
        for ev in snap.events:
            if ev.type == EV_REWARD:
                arm_forces.append(float(ev.param))
    assert arm_forces and max(arm_forces) > 50.0, f"expected >50 N limb poke reward, got {arm_forces}"
    assert core2.economy.ledger.balance_cents > money_before2, "limb stationary touch poke must earn pay"


def test_nail_tap_removal_and_ripout_reward() -> None:
    """Nail removes cleanly within fat-finger ray offset and hard yank rip-out fires EV_REWARD."""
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

    # 3. Place nail on arm, then grab opposite leg and yank hard -> rip-out fires EV_REWARD!
    arm_v = int(np.nonzero(asset.surf_part == 3)[0][0])
    leg_v = int(np.nonzero(asset.surf_part == 6)[0][0])
    apos = backend._bodies[0].pos[asset.surf_vert_ids[arm_v]].copy()
    lpos = backend._bodies[0].pos[asset.surf_vert_ids[leg_v]].copy()

    seq = 5
    core.handle(_inp(seq, ray_origin=(float(apos[0]), float(apos[1]), 1.32), buttons=BTN_ACT, tool=2, view_frame=core.frame, pick_vertex=arm_v, client_ms=200))
    seq += 1
    core.handle(_inp(seq, ray_origin=(float(apos[0]), float(apos[1]), 1.32), buttons=0, tool=2, view_frame=core.frame, client_ms=210))
    core.step_tick()
    money_before_rip = core.economy.ledger.balance_cents

    ripped = False
    rip_rewarded = False
    for step in range(45):
        seq += 1
        tx = float(lpos[0]) - 0.04 * step
        ty = float(lpos[1]) + 0.015 * step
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
            if ev.type == EV_REWARD:
                rip_rewarded = True
        if ripped:
            for _ in range(10):
                snap2 = _step_snap(core)
                if snap2:
                    for ev in snap2.events:
                        if ev.type == EV_REWARD:
                            rip_rewarded = True
            break

    assert ripped, "hard yank must rip nail out"
    assert rip_rewarded, "nail rip-out must fire EV_REWARD"
    assert core.economy.ledger.balance_cents > money_before_rip, "nail rip-out must pay in force economy"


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
