"""Physical barrier slabs, real momentum exchange, slab-Boop re-hits & near-miss barrier damage.

Pure simulation module (no I/O, no wall clock, no randomness): safe for both the desktop server
and Pyodide in the web preview (`scripts/build_preview.py`).

Design:
- When a barrier's accumulated normal impulse meets `need_n` (unchanged whole-body push measure,
  zero hidden caps in either direction), it decomposes into real material-specific rigid slabs:
    * cardboard (0): 4 tall corrugated panels that fold along an impact crease & flutter
    * glass     (1): 4 fractured main panes + 4 light tumbling shards
    * wood      (2): 4 sturdy splintered shutter/timber planks
    * brick     (3): 4 heavy brick-course blocks + 6 individual tumbling bricks (10 pieces)
- Exact momentum exchange: the spawned slabs receive the exact normal impulse `J_transfer` that
  the barrier took from Boop during the smash (`sum_k m_k * v_k . s_dir == J_transfer`), plus
  zero-net-momentum scatter and torque about Boop's actual impact point.
- Every substep, slabs integrate gravity, material air drag, angular spin, collisions with the
  floor, lane walls, and all enabled `RangeRig` solid pieces (backstops, dividers, ledges, foam),
  slab-to-slab separation, and two-way momentum-conserving collisions back against Boop's soft-body
  vertices (so a rebounding brick or shutter plank can physically hit him again).
- Near-miss damage: any non-breaking hit reaching >= CRACK_MIN_SHARE (0.45) of `need_n` records
  exact impact height, side, and severity on the barrier so the client draws material-specific
  cracks/dents/loose bricks.
- Barriers keep their damage (2026-12-08): a failed try leaves its crack on the barrier for the
  next tries of that stage, and the carried damage lowers the barrier's need (`carry_after`,
  `need_with_carry`). A clear makes the stage whole again. The player's progress keeps it
  (`server/range_progress.py` RangeProgress.damage). The same launch on the same carried damage
  still gives the same result.
- Wire stream: additive Protocol v1 SNAPSHOT extension `EXT_RANGE_SLABS = 0x0102` (0 bytes when no
  slabs exist -> zero overhead and 100% bit-equality on non-breaking launches).
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from typing import Any

import numpy as np

from .protocol import ExtensionSection, plane_party, soft_party

# ---------------------------------------------------------------------------
# Protocol v1 additive SNAPSHOT extension: EXT_RANGE_SLABS (0x0102)
# ---------------------------------------------------------------------------

EXT_RANGE_SLABS = 0x0102

MAT_TO_ID: dict[str, int] = {
    "cardboard": 0,
    "glass": 1,
    "wood": 2,
    "brick": 3,
}
ID_TO_MAT: tuple[str, ...] = ("cardboard", "glass", "wood", "brick")

SLAB_FLAG_SHARD = 1 << 0
SLAB_FLAG_FOLDED = 1 << 1
SLAB_FLAG_ASLEEP = 1 << 2
SLAB_FLAG_HIT_BOOP = 1 << 3

_SLAB_HDR = struct.Struct("<HH")
_SLAB_REC = struct.Struct("<HBB11f")  # 48 bytes per slab

# Near-miss barrier crack threshold (share of need_n).
CRACK_MIN_SHARE = 0.45

# Barriers keep their damage (design values, the progression study, 2026-12-08).
# - A hit under CRACK_MIN_SHARE of the barrier's need now leaves no crack and carries nothing. So a
#   player whose gear cannot nearly break a whole barrier gets no gain from repetition.
# - A hit that cracks the barrier carries CARRY_GAIN times its share of the WHOLE need: a hit at 90 %
#   breaks the barrier on the next equal try, a hit at 50 % on the fourth.
# - Carried damage counts for CARRY_MAX of the whole need at most: the last 30 % is always one hit.
# - A barrier shows CARRY_MARKS_MAX cracks at most (the strongest stay).
CARRY_GAIN = 0.35
CARRY_MAX = 0.70
CARRY_MARKS_MAX = 6


def carry_after(carry: float, force_n: float, need_base_n: float) -> float:
    """The carried damage of a barrier (0 to CARRY_MAX, a share of its whole need) after a failed
    try whose hardest hit was ``force_n``. A hit that leaves no crack changes nothing."""
    c = max(0.0, min(CARRY_MAX, float(carry)))
    base = max(1.0, float(need_base_n))
    if float(force_n) < CRACK_MIN_SHARE * need_with_carry(base, c):
        return c
    return min(CARRY_MAX, c + CARRY_GAIN * min(1.0, float(force_n) / base))


def need_with_carry(need_base_n: float, carry: float) -> float:
    """The force that a barrier needs now (N): its whole need less the carried damage."""
    return float(need_base_n) * (1.0 - max(0.0, min(CARRY_MAX, float(carry))))

# Post-spawn grace (s) before a freshly broken slab can re-collide with Boop so his trailing limbs
# clear the shattered doorway without double-counting the break impulse (well under backstop rebound ~0.35s).
SLAB_BOOP_GRACE_S = 0.10

# Material physical parameters (mass in kg, restitution, floor grip, air drag 1/s, scatter m/s).
MATERIAL_SPECS: dict[str, dict[str, float]] = {
    "cardboard": {
        "total_mass_kg": 3.2,
        "restitution": 0.16,
        "grip": 0.84,
        "air_drag": 1.05,
        "scatter_tan": 1.6,
        "scatter_z": 0.45,
        "spin_gain": 3.6,
        "boop_restit": 0.22,
    },
    "glass": {
        "total_mass_kg": 2.6,
        "restitution": 0.34,
        "grip": 0.90,
        "air_drag": 0.28,
        "scatter_tan": 3.4,
        "scatter_z": 1.25,
        "spin_gain": 6.5,
        "boop_restit": 0.28,
    },
    "wood": {
        "total_mass_kg": 4.8,
        "restitution": 0.24,
        "grip": 0.86,
        "air_drag": 0.22,
        "scatter_tan": 2.6,
        "scatter_z": 0.55,
        "spin_gain": 4.2,
        "boop_restit": 0.32,
    },
    "brick": {
        "total_mass_kg": 6.8,
        "restitution": 0.50,
        "grip": 0.84,
        "air_drag": 0.14,
        "scatter_tan": 2.3,
        "scatter_z": 0.42,
        "spin_gain": 5.0,
        "boop_restit": 0.44,
    },
}

# Plane party offset for slab-to-Boop impacts (distinct from room planes 0..5 and rig pieces 64..).
SLAB_PARTY_BASE = 1024


def _quat_from_z_and_xy(ang_z: float, tilt_x: float = 0.0, yaw_y: float = 0.0) -> tuple[float, float, float, float]:
    """Deterministic unit quaternion (x, y, z, w) from Rz(ang_z) * Ry(yaw_y) * Rx(tilt_x)."""
    cz = math.cos(0.5 * ang_z)
    sz = math.sin(0.5 * ang_z)
    cy = math.cos(0.5 * yaw_y)
    sy = math.sin(0.5 * yaw_y)
    cx = math.cos(0.5 * tilt_x)
    sx = math.sin(0.5 * tilt_x)
    w = cz * cy * cx + sz * sy * sx
    x = cz * cy * sx - sz * sy * cx
    y = cz * sy * cx + sz * cy * sx
    z = sz * cy * cx - cz * sy * sx
    n = math.hypot(x, y, z, w) or 1.0
    return (x / n, y / n, z / n, w / n)


@dataclass(slots=True)
class RangeSlab:
    """One physically simulated slab/brick/shard spawned when a Range barrier breaks."""

    slab_id: int
    barrier_pid: int
    mat: str
    mat_id: int
    flags: int
    mass: float
    inv_mass: float
    inertia_z: float
    inv_inertia_z: float
    # World center (m)
    x: float
    y: float
    z: float
    # Half-extents in slab local frame: hx along slab thickness, hy along slab length, hz across lane
    hx: float
    hy: float
    hz: float
    # Linear velocity (m/s)
    vx: float
    vy: float
    vz: float
    # Orientation (primary Z rotation + deterministic 3D tumble pitch/yaw)
    ang: float
    omega: float
    tilt_x: float
    omega_x: float
    yaw_y: float
    omega_y: float
    # Cardboard fold crease angle (rad, 0 for rigid materials)
    fold_rad: float
    fold_vel: float
    # Material dynamics
    restitution: float
    grip: float
    air_drag: float
    boop_restit: float
    # State tracking
    age_s: float = 0.0
    asleep: bool = False
    sleep_s: float = 0.0
    hit_boop_count: int = 0
    boop_cool_s: float = 0.0

    @property
    def bound_r(self) -> float:
        return math.hypot(self.hx, self.hy)


def pack_range_slabs_ext(slabs: list[RangeSlab]) -> ExtensionSection | None:
    """Pack active physical barrier slabs into Protocol v1 EXT_RANGE_SLABS (None when empty)."""
    n = len(slabs)
    if n <= 0:
        return None
    buf = bytearray(_SLAB_HDR.size + n * _SLAB_REC.size)
    _SLAB_HDR.pack_into(buf, 0, n, 0)
    off = _SLAB_HDR.size
    for s in slabs:
        fl = int(s.flags)
        if s.asleep:
            fl |= SLAB_FLAG_ASLEEP
        else:
            fl &= ~SLAB_FLAG_ASLEEP
        if s.hit_boop_count > 0:
            fl |= SLAB_FLAG_HIT_BOOP
        qx, qy, qz, qw = _quat_from_z_and_xy(s.ang, s.tilt_x, s.yaw_y)
        _SLAB_REC.pack_into(
            buf,
            off,
            s.slab_id & 0xFFFF,
            s.mat_id & 0xFF,
            fl & 0xFF,
            float(s.x),
            float(s.y),
            float(s.z),
            float(s.hx),
            float(s.hy),
            float(s.hz),
            qx,
            qy,
            qz,
            qw,
            float(s.fold_rad),
        )
        off += _SLAB_REC.size
    return ExtensionSection(ext_id=EXT_RANGE_SLABS, payload=bytes(buf))


def unpack_range_slabs_ext(payload: bytes) -> list[dict[str, Any]]:
    """Decode EXT_RANGE_SLABS payload (round-trip helper for tests and tools)."""
    if len(payload) < _SLAB_HDR.size:
        raise ValueError("EXT_RANGE_SLABS payload too short")
    n, _res = _SLAB_HDR.unpack_from(payload, 0)
    if len(payload) < _SLAB_HDR.size + n * _SLAB_REC.size:
        raise ValueError("EXT_RANGE_SLABS truncated slab records")
    out: list[dict[str, Any]] = []
    off = _SLAB_HDR.size
    for _ in range(n):
        sid, mid, fl, x, y, z, hx, hy, hz, qx, qy, qz, qw, fold = _SLAB_REC.unpack_from(payload, off)
        off += _SLAB_REC.size
        out.append(
            {
                "id": int(sid),
                "mat_id": int(mid),
                "mat": ID_TO_MAT[mid] if 0 <= mid < len(ID_TO_MAT) else "brick",
                "flags": int(fl),
                "pos": [x, y, z],
                "half": [hx, hy, hz],
                "quat": [qx, qy, qz, qw],
                "fold_rad": fold,
            }
        )
    return out


class RangeSlabWorld:
    """Manages all live physical slabs spawned by broken barriers in one Range run."""

    def __init__(self) -> None:
        self.slabs: list[RangeSlab] = []
        self._next_id: int = 1
        self.boop_hits_total: int = 0
        self.last_break_momentum: dict[int, dict[str, float]] = {}

    def reset(self) -> None:
        self.slabs.clear()
        self._next_id = 1
        self.boop_hits_total = 0
        self.last_break_momentum.clear()

    def spawn_from_barrier(
        self,
        pc: Any,
        j_transfer: float,
        hit_at: tuple[float, float, float],
        com: tuple[float, float, float],
        v_com: tuple[float, float, float],
    ) -> list[RangeSlab]:
        """Decompose broken barrier `pc` into real slabs receiving exact normal impulse `j_transfer`.

        Momentum conservation:
            sum_k m_k * (vx_k * sx + vy_k * sy) == j_transfer
            sum_k m_k * (vx_k * ux + vy_k * uy) == M_total * v_tan_carry
            sum_k m_k * vz_k == 0
        """
        prm = pc.params or {}
        mat = str(prm.get("mat", "brick"))
        if mat not in MATERIAL_SPECS:
            mat = "brick"
        mat_id = MAT_TO_ID[mat]
        spec = MATERIAL_SPECS[mat]

        # Normal into the barrier from Boop's side (matches RangeRig._give_back exactly)
        side_val = (float(com[0]) - float(pc.x)) * float(pc.nx) + (float(com[1]) - float(pc.y)) * float(pc.ny)
        sign = -1.0 if side_val >= 0.0 else 1.0
        sx = sign * float(pc.nx)
        sy = sign * float(pc.ny)
        ux = float(pc.ux)
        uy = float(pc.uy)
        hl = float(pc.hl)
        half_thick = max(0.05, float(pc.r) * 0.85)
        # Orientation angle aligning slab local +y along barrier tangent (u) and +x along smash normal
        base_ang = math.atan2(uy, ux) - 0.5 * math.pi

        # Clamp hit projection along barrier length
        t_hit = (float(hit_at[0]) - float(pc.x)) * ux + (float(hit_at[1]) - float(pc.y)) * uy
        t_hit = max(-hl, min(hl, t_hit))

        # Explicit slab_mass_kg (e.g. Viaduct brick wall 3.2 kg) overrides default material mass.
        # For punch-through barriers where Boop exits moving fast (e.g. S6 glass -> timber -> bricks),
        # bound effective debris mass so the struck slabs leave at least as fast as Boop's post-break
        # nose (exact Newton 3rd-law sum m_k v_k . s_dir == J_transfer, zero double-payment).
        explicit_kg = float(prm.get("slab_mass_kg", 0.0))
        total_mass = explicit_kg if explicit_kg > 0.0 else float(spec["total_mass_kg"])
        j_eff = max(0.0, float(j_transfer))
        v_boop_n = max(0.0, float(v_com[0]) * sx + float(v_com[1]) * sy)
        if explicit_kg <= 0.0 and v_boop_n > 2.0 and j_eff > 1e-6:
            total_mass = max(0.45, min(total_mass, j_eff / (1.08 * v_boop_n)))

        # Build deterministic piece layout (offset_t, offset_n, offset_z, hx, hy, hz, rel_mass, flags)
        # Centered around t_hit when barrier is very long (e.g. 8 m glass skylight or 11 m viaduct wall)
        # while still covering the full opening when short (e.g. 2.3 m cardboard door).
        layout: list[tuple[float, float, float, float, float, float, float, int]] = []
        full_len = 2.0 * hl

        if mat == "cardboard":
            # 4 tall folded corrugated door panels covering the full doorway
            n_pan = 4
            span = min(full_len, 3.2)
            t0 = max(-hl + 0.5 * span, min(hl - 0.5 * span, t_hit))
            seg_len = span / n_pan
            for k in range(n_pan):
                tk = (t0 - 0.5 * span) + (k + 0.5) * seg_len
                zk = (-0.06 if k % 2 == 0 else 0.06)
                layout.append((tk, 0.02, zk, min(0.085, half_thick), 0.48 * seg_len, 0.46, 1.0, SLAB_FLAG_FOLDED))
        elif mat == "glass":
            # 4 main fractured pane slabs + 4 sharper tumbling shards
            span = min(full_len, 3.8)
            t0 = max(-hl + 0.5 * span, min(hl - 0.5 * span, t_hit))
            seg_len = span / 4.0
            for k in range(4):
                tk = (t0 - 0.5 * span) + (k + 0.5) * seg_len
                zk = -0.18 + 0.12 * k
                layout.append((tk, 0.02, zk, 0.045, 0.44 * seg_len, 0.34, 0.72, 0))
            for k in range(4):
                tk = t_hit + (-0.65 + 0.43 * k) * min(1.0, 0.5 * span)
                tk = max(-hl + 0.15, min(hl - 0.15, tk))
                zk = 0.28 * (-1.0 if k % 2 == 0 else 1.0)
                layout.append((tk, 0.08, zk, 0.032, 0.22, 0.18, 0.28, SLAB_FLAG_SHARD))
        elif mat == "wood":
            # 4 sturdy timber/shutter planks
            span = min(full_len, 4.0)
            t0 = max(-hl + 0.5 * span, min(hl - 0.5 * span, t_hit))
            seg_len = span / 4.0
            for k in range(4):
                tk = (t0 - 0.5 * span) + (k + 0.5) * seg_len
                zk = -0.05 if k % 2 == 0 else 0.05
                layout.append((tk, 0.03, zk, min(0.095, half_thick), 0.46 * seg_len, 0.45, 1.0, 0))
        else:
            # Brick: 4 main masonry course blocks + 6 individual staggered bricks (10 pieces)
            span = min(full_len, 4.4)
            t0 = max(-hl + 0.5 * span, min(hl - 0.5 * span, t_hit))
            seg_len = span / 4.0
            for k in range(4):
                tk = (t0 - 0.5 * span) + (k + 0.5) * seg_len
                zk = -0.16 if k % 2 == 0 else 0.16
                layout.append((tk, 0.02, zk, min(0.11, half_thick), min(0.42, 0.42 * seg_len), 0.30, 0.85, 0))
            brick_offs = (-0.95, -0.55, -0.18, 0.20, 0.58, 0.96)
            brick_zs = (-0.12, 0.12, -0.04, 0.08, -0.08, 0.04)
            for k in range(6):
                tk = max(-hl + 0.18, min(hl - 0.18, t_hit + brick_offs[k] * min(1.3, 0.45 * span)))
                layout.append((tk, 0.09, brick_zs[k], 0.095, 0.18, 0.22, 0.55, SLAB_FLAG_SHARD))

        rel_sum = sum(row[6] for row in layout)
        masses = [total_mass * (row[6] / rel_sum) for row in layout]
        v_cm_n = j_eff / max(1e-6, total_mass)
        # Tangential carry from Boop's velocity along barrier tangent (small friction share)
        v_boop_u = float(v_com[0]) * ux + float(v_com[1]) * uy
        v_tan_base = 0.22 * v_boop_u

        # Build zero-net-momentum per-slab speed profile: slabs near t_hit blast faster forward,
        # outer slabs lag slightly and fan outward along +-u and +-z!
        n_slabs = len(layout)
        prox = []
        raw_tan = []
        raw_z = []
        for idx, row in enumerate(layout):
            tk = row[0]
            dt_h = tk - t_hit
            # Proximity weight: 1.0 right at Boop's nose, tapering down away from hit
            p = math.exp(-0.5 * (dt_h / max(0.45, 0.28 * min(full_len, 4.0))) ** 2)
            prox.append(p)
            # Outward fan away from hit point
            dir_u = 1.0 if dt_h >= 0.0 else -1.0
            if abs(dt_h) < 0.05:
                dir_u = 1.0 if (idx % 2 == 0) else -1.0
            raw_tan.append(dir_u * spec["scatter_tan"] * (0.45 + 0.55 * (1.0 - p)))
            # Deterministic symmetric z spread
            sz_dir = -1.0 if (idx % 2 == 0) else 1.0
            raw_z.append(sz_dir * spec["scatter_z"] * (0.35 + 0.65 * ((idx % 3) / 2.0)))

        # Enforce exact zero-net-momentum offsets so sum(m_k * v_k) == J_transfer * s_dir + M * v_tan_base * u
        p_mean = sum(m * p for m, p in zip(masses, prox)) / total_mass
        tan_mean = sum(m * vt for m, vt in zip(masses, raw_tan)) / total_mass
        z_mean = sum(m * vz for m, vz in zip(masses, raw_z)) / total_mass

        # Brick walls concentrate smash momentum near the breach while upper courses topple & rain down.
        prox_grad = 0.78 if mat == "brick" else 0.42
        spawned: list[RangeSlab] = []
        p_check_n = 0.0
        for idx, (row, m) in enumerate(zip(layout, masses)):
            tk, off_n, zk, hx, hy, hz, _rm, flags = row
            dt_h = tk - t_hit
            # Normal speed with zero-sum proximity gradient (center blasts faster, edges peel slower)
            vn = v_cm_n * (1.0 + prox_grad * (prox[idx] - p_mean))
            vn = max(0.18 * v_cm_n, vn)
            vt = v_tan_base + (raw_tan[idx] - tan_mean)
            vz = raw_z[idx] - z_mean
            # Small final exact scaling on vn below after clamping if needed
            vx = vn * sx + vt * ux
            vy = vn * sy + vt * uy

            # World position pushed slightly ahead of barrier face so slabs start clear of solid neighbors
            wx = float(pc.x) + tk * ux + off_n * sx
            wy = float(pc.y) + tk * uy + off_n * sy
            # Never spawn below floor
            wy = max(wy, hy + 0.02)

            # Spin from off-center hit torque (top tilts back, bottom kicks forward)
            lever = dt_h / max(0.30, hy)
            omega = -lever * spec["spin_gain"] * min(2.2, max(0.35, v_cm_n / 8.0))
            if abs(omega) < 1.2:
                omega = (1.8 if idx % 2 == 0 else -1.8) * min(1.8, max(0.4, v_cm_n / 8.0))
            omega_x = (1.6 if idx % 2 == 0 else -1.6) * (1.2 if (flags & SLAB_FLAG_SHARD) else 0.35)
            omega_y = (2.1 if (idx % 3 == 0) else -1.5) * (1.1 if (flags & SLAB_FLAG_SHARD) else 0.40)

            inertia_z = max(1e-3, (1.0 / 3.0) * m * (hx * hx + hy * hy))
            fold_rad = (0.20 + 0.32 * prox[idx]) if (flags & SLAB_FLAG_FOLDED) else 0.0
            fold_vel = (2.4 * prox[idx] * min(2.0, v_cm_n / 8.0)) if (flags & SLAB_FLAG_FOLDED) else 0.0

            s = RangeSlab(
                slab_id=self._next_id,
                barrier_pid=int(pc.pid),
                mat=mat,
                mat_id=mat_id,
                flags=flags,
                mass=m,
                inv_mass=1.0 / max(1e-6, m),
                inertia_z=inertia_z,
                inv_inertia_z=1.0 / inertia_z,
                x=wx,
                y=wy,
                z=max(-0.55, min(0.55, zk)),
                hx=hx,
                hy=hy,
                hz=hz,
                vx=vx,
                vy=vy,
                vz=vz,
                ang=base_ang,
                omega=omega,
                tilt_x=0.0,
                omega_x=omega_x,
                yaw_y=0.0,
                omega_y=omega_y,
                fold_rad=fold_rad,
                fold_vel=fold_vel,
                restitution=float(spec["restitution"]),
                grip=float(spec["grip"]),
                air_drag=float(spec["air_drag"]),
                boop_restit=float(spec["boop_restit"]),
            )
            self._next_id += 1
            spawned.append(s)

        # Exact momentum re-normalization along smash normal (cancels any floor clamping)
        p_raw = sum(s.mass * (s.vx * sx + s.vy * sy) for s in spawned)
        if p_raw > 1e-6 and j_eff > 1e-6:
            dv_fix = (j_eff - p_raw) / total_mass
            for s in spawned:
                s.vx += dv_fix * sx
                s.vy += dv_fix * sy
        p_check_n = sum(s.mass * (s.vx * sx + s.vy * sy) for s in spawned)

        self.slabs.extend(spawned)
        self.last_break_momentum[int(pc.pid)] = {
            "j_transfer_ns": round(j_eff, 4),
            "slab_momentum_ns": round(p_check_n, 4),
            "total_mass_kg": round(total_mass, 4),
            "n_slabs": float(n_slabs),
            "v_cm_mps": round(v_cm_n, 3),
        }
        return spawned

    def step(
        self,
        dt: float,
        grav: np.ndarray,
        room_min: np.ndarray,
        room_max: np.ndarray,
        space: Any | None,
    ) -> None:
        """Advance all active slabs one substep against gravity, floor, lane walls, rig pieces & each other."""
        if not self.slabs or dt <= 0.0:
            return
        gx = float(grav[0])
        gy = float(grav[1])
        gz = float(grav[2])
        y_floor = float(room_min[1])
        x_left = float(room_min[0])
        z_min = float(room_min[2]) + 0.06
        z_max = float(room_max[2]) - 0.06
        active_pcs = space._active if space is not None else ()

        for s in self.slabs:
            s.age_s += dt
            if s.boop_cool_s > 0.0:
                s.boop_cool_s = max(0.0, s.boop_cool_s - dt)
            if s.asleep:
                continue

            # Gravity + quadratic/linear material air drag (cardboard flutters, brick cuts air)
            drag = math.exp(-s.air_drag * dt)
            s.vx = (s.vx + gx * dt) * drag
            s.vy = (s.vy + gy * dt) * drag
            s.vz = (s.vz + gz * dt) * drag

            # Cardboard fold crease dynamics (creases open then settles with damping)
            if s.flags & SLAB_FLAG_FOLDED:
                s.fold_rad = max(0.08, min(1.18, s.fold_rad + s.fold_vel * dt))
                s.fold_vel *= math.exp(-5.0 * dt)

            s.x += s.vx * dt
            s.y += s.vy * dt
            s.z += s.vz * dt
            s.ang += s.omega * dt
            s.tilt_x += s.omega_x * dt
            s.yaw_y += s.omega_y * dt

            # Effective half-height in world Y for oriented box (hx, hy) rotated by ang
            ca = abs(math.cos(s.ang))
            sa = abs(math.sin(s.ang))
            ey = s.hx * sa + s.hy * ca
            ex = s.hx * ca + s.hy * sa

            # 1. Floor collision with angular toppling & realistic friction
            on_floor = False
            if s.y - ey < y_floor:
                on_floor = True
                s.y = y_floor + ey
                if s.vy < 0.0:
                    vn = -s.vy
                    s.vy = vn * s.restitution if vn > 0.45 else 0.0
                    # Landing corner torque settles slab flat instead of balancing on a corner
                    sin2 = math.sin(2.0 * s.ang)
                    s.omega += sin2 * min(6.0, 2.8 + 0.4 * vn) * (1.0 if s.hy >= s.hx else -1.0) * dt * 15.0
                    if s.flags & SLAB_FLAG_FOLDED:
                        s.fold_vel += min(2.5, vn * 0.25)
                keep = s.grip ** min(dt * 300.0, 3.0)
                s.vx *= keep
                s.vz *= keep
                s.omega *= math.exp(-4.5 * dt)
                s.omega_x *= math.exp(-6.0 * dt)
                s.omega_y *= math.exp(-6.0 * dt)
                s.tilt_x *= math.exp(-5.0 * dt)
                # Settle flat along floor when slow
                if abs(s.vx) < 0.5 and abs(s.vy) < 0.2:
                    # Target angle where broad face (hy along x) lies flat: ang = k*pi + pi/2
                    k_flat = round((s.ang - 0.5 * math.pi) / math.pi)
                    want = k_flat * math.pi + 0.5 * math.pi
                    s.ang += (want - s.ang) * min(1.0, 8.0 * dt)
                    s.omega *= math.exp(-10.0 * dt)

            # 2. Left room wall
            if s.x - ex < x_left:
                s.x = x_left + ex
                if s.vx < 0.0:
                    s.vx = -s.vx * s.restitution

            # 3. Lane Z walls (keep slabs readable inside the play lane)
            ez = min(0.35, s.hz)
            if s.z - ez < z_min:
                s.z = z_min + ez
                if s.vz < 0.0:
                    s.vz = -s.vz * 0.35
            elif s.z + ez > z_max:
                s.z = z_max - ez
                if s.vz > 0.0:
                    s.vz = -s.vz * 0.35

            # 4. Enabled solid RangeRig pieces (concrete backstops, dividers, ledges, foam)
            r_eff = max(s.hx, min(s.hy, 0.5 * (s.hx + s.hy)))
            for pc in active_pcs:
                if not pc.on or pc.kind == "fan":
                    continue
                if s.x + r_eff < pc.x0 or s.x - r_eff > pc.x1 or s.y + r_eff < pc.y0 or s.y - r_eff > pc.y1:
                    continue
                dx = s.x - pc.x
                dy = s.y - pc.y
                t = max(-pc.hl, min(pc.hl, dx * pc.ux + dy * pc.uy))
                cx = pc.x + t * pc.ux
                cy = pc.y + t * pc.uy
                rx = s.x - cx
                ry = s.y - cy
                dist = math.hypot(rx, ry)
                min_d = pc.r + r_eff
                if dist < min_d:
                    if dist > 1e-6:
                        nx = rx / dist
                        ny = ry / dist
                    else:
                        nx, ny = pc.nx, pc.ny
                    pen = min_d - dist
                    s.x += nx * pen
                    s.y += ny * pen
                    vn = s.vx * nx + s.vy * ny
                    if vn < 0.0:
                        if pc.kind == "foam":
                            rest = 0.05
                            tkeep = 0.65
                        elif pc.kind == "pad":
                            rest = 0.85
                            tkeep = 0.96
                        else:
                            rest = max(s.restitution, 0.54 if s.mat == "brick" else s.restitution)
                            tkeep = s.grip
                        imp_n = -(1.0 + rest) * vn
                        s.vx += imp_n * nx
                        s.vy += imp_n * ny
                        # Tangential grip + spin kick off backstop wall
                        vtx = s.vx - (s.vx * nx + s.vy * ny) * nx
                        vty = s.vy - (s.vx * nx + s.vy * ny) * ny
                        s.vx = (s.vx * nx + s.vy * ny) * nx + vtx * tkeep
                        s.vy = (s.vx * nx + s.vy * ny) * ny + vty * tkeep
                        s.omega += (-ny * vtx + nx * vty) * 0.45

            # Sleep check (zero jitter once settled on floor/piece)
            sp2 = s.vx * s.vx + s.vy * s.vy + s.vz * s.vz
            if on_floor and sp2 < 0.025 and abs(s.omega) < 0.25:
                s.sleep_s += dt
                if s.sleep_s >= 0.35:
                    s.vx = s.vy = s.vz = 0.0
                    s.omega = s.omega_x = s.omega_y = 0.0
                    s.asleep = True
            else:
                s.sleep_s = 0.0

        # 5. Light pairwise slab-to-slab separation (keeps brick piles physical, O(N^2) with N<=12)
        n = len(self.slabs)
        for i in range(n):
            a = self.slabs[i]
            ra = 0.55 * (a.hx + a.hy)
            for j in range(i + 1, n):
                b = self.slabs[j]
                if a.asleep and b.asleep:
                    continue
                if abs(a.z - b.z) > (a.hz + b.hz) * 0.65:
                    continue
                dx = b.x - a.x
                dy = b.y - a.y
                rsum = ra + 0.55 * (b.hx + b.hy)
                d2 = dx * dx + dy * dy
                if d2 >= rsum * rsum or d2 < 1e-10:
                    continue
                d = math.sqrt(d2)
                nx = dx / d
                ny = dy / d
                pen = 0.5 * (rsum - d)
                w_sum = a.inv_mass + b.inv_mass
                if w_sum <= 0.0:
                    continue
                wa = a.inv_mass / w_sum
                wb = b.inv_mass / w_sum
                a.x -= nx * pen * wa
                a.y -= ny * pen * wa
                b.x += nx * pen * wb
                b.y += ny * pen * wb
                rvn = (b.vx - a.vx) * nx + (b.vy - a.vy) * ny
                if rvn < 0.0:
                    jn = -(1.0 + 0.25) * rvn / w_sum
                    a.vx -= jn * a.inv_mass * nx
                    a.vy -= jn * a.inv_mass * ny
                    b.vx += jn * b.inv_mass * nx
                    b.vy += jn * b.inv_mass * ny
                    a.asleep = False
                    b.asleep = False

    def collide_body(
        self,
        tb: Any,
        body: Any,
        asset: Any,
        pos: np.ndarray,
        vel: np.ndarray,
        dt: float,
        impact_acc: Any,
        up_vec: np.ndarray,
    ) -> tuple[int, bool]:
        """Two-way momentum-conserving collision between live physical slabs and Boop's soft body."""
        if not self.slabs or body.body_id != 0:
            return 0, False
        px = pos[:, 0]
        py = pos[:, 1]
        pz = pos[:, 2]
        bx0 = float(px.min())
        bx1 = float(px.max())
        by0 = float(py.min())
        by1 = float(py.max())
        hurt = body.hurt
        alive_mask = hurt.alive_mask if (hurt is not None and hurt.detached_parts) else None
        soft_p = soft_party(body.body_id, body.piece_id)
        mass_v = asset.vert_mass

        contacts = 0
        support = False
        sup_y_max = float(body.support_y)

        for s in self.slabs:
            if s.age_s < SLAB_BOOP_GRACE_S:
                continue
            r_b = s.bound_r + 0.02
            if bx1 < s.x - r_b or bx0 > s.x + r_b or by1 < s.y - r_b or by0 > s.y + r_b:
                continue

            # Transform candidate vertices into slab 2D oriented box frame (local +x = hx, +y = hy)
            ca = math.cos(s.ang)
            sa = math.sin(s.ang)
            cand = np.nonzero(
                (np.abs(px - np.float32(s.x)) <= np.float32(r_b))
                & (np.abs(py - np.float32(s.y)) <= np.float32(r_b))
                & (np.abs(pz - np.float32(s.z)) <= np.float32(s.hz + 0.08))
            )[0]
            if alive_mask is not None and len(cand):
                cand = cand[alive_mask[cand]]
            if len(cand) == 0:
                continue

            dx = px[cand] - np.float32(s.x)
            dy = py[cand] - np.float32(s.y)
            lx = dx * np.float32(ca) + dy * np.float32(sa)
            ly = -dx * np.float32(sa) + dy * np.float32(ca)
            px_pen = np.float32(s.hx) - np.abs(lx)
            py_pen = np.float32(s.hy) - np.abs(ly)
            inside = (px_pen > 0.0) & (py_pen > 0.0)
            if not np.any(inside):
                continue

            idx = cand[inside]
            lx_i = lx[inside]
            ly_i = ly[inside]
            px_i = px_pen[inside]
            py_i = py_pen[inside]
            contacts += len(idx)

            # Outward normal from slab face with minimum penetration
            use_x = px_i <= py_i
            nlx = np.where(use_x, np.where(lx_i >= 0.0, np.float32(1.0), np.float32(-1.0)), np.float32(0.0))
            nly = np.where(use_x, np.float32(0.0), np.where(ly_i >= 0.0, np.float32(1.0), np.float32(-1.0)))
            pen = np.where(use_x, px_i, py_i)

            nwx = nlx * np.float32(ca) - nly * np.float32(sa)
            nwy = nlx * np.float32(sa) + nly * np.float32(ca)

            # Separate Boop vertices out of slab (split gently by relative mass when slab is airborne)
            sep_boop = np.float32(0.75 if not s.asleep else 1.0)
            pos[idx, 0] += nwx * pen * sep_boop
            pos[idx, 1] += nwy * pen * sep_boop

            # Support check when Boop lands on top of a fallen slab
            ndu = nwx * np.float32(up_vec[0]) + nwy * np.float32(up_vec[1])
            up_hit = ndu > 0.6
            if np.any(up_hit) and np.any(asset.support_vert_mask[idx[up_hit]]):
                support = True
                sup_y_max = max(sup_y_max, float(pos[idx[up_hit], 1].mean()))

            # Compute patch average contact point & normal for exact two-way rigid-soft momentum exchange
            m_i = mass_v[idx]
            m_patch = float(m_i.sum())
            if m_patch <= 1e-6:
                continue
            rx_i = pos[idx, 0] - np.float32(s.x)
            ry_i = pos[idx, 1] - np.float32(s.y)
            # Slab surface velocity at each vertex contact point
            vsx = np.float32(s.vx) - np.float32(s.omega) * ry_i
            vsy = np.float32(s.vy) + np.float32(s.omega) * rx_i
            rvn = (vel[idx, 0] - vsx) * nwx + (vel[idx, 1] - vsy) * nwy
            closing = rvn < 0.0
            if not np.any(closing):
                continue

            c_idx = idx[closing]
            rel_v = -rvn[closing]
            cnx = nwx[closing]
            cny = nwy[closing]
            m_c = mass_v[c_idx]
            m_c_sum = float(m_c.sum())
            if m_c_sum <= 1e-6:
                continue

            # Effective two-body reduced mass ratio so neither light shards nor heavy bricks explode
            # while conserving total linear momentum p_boop + p_slab EXACTLY!
            e = float(s.boop_restit)
            share_boop = s.mass / (s.mass + m_c_sum)
            new_vn = np.where(rel_v > 0.35, rel_v * np.float32(e), np.float32(0.0))
            dv_boop = (rel_v + new_vn) * np.float32(share_boop)
            vel[c_idx, 0] += cnx * dv_boop
            vel[c_idx, 1] += cny * dv_boop

            # Equal-and-opposite impulse applied to the slab (linear + angular!)
            jx_v = m_c * cnx * dv_boop
            jy_v = m_c * cny * dv_boop
            jx_tot = float(jx_v.sum())
            jy_tot = float(jy_v.sum())
            s.vx -= jx_tot * s.inv_mass
            s.vy -= jy_tot * s.inv_mass
            crx = pos[c_idx, 0] - np.float32(s.x)
            cry = pos[c_idx, 1] - np.float32(s.y)
            tau_z = float(np.sum(crx * (-jy_v) - cry * (-jx_v)))
            s.omega += tau_z * s.inv_inertia_z
            s.asleep = False
            s.sleep_s = 0.0

            # Tangential contact friction
            vn_now = (vel[c_idx, 0] - np.float32(s.vx)) * cnx + (vel[c_idx, 1] - np.float32(s.vy)) * cny
            vtx = (vel[c_idx, 0] - np.float32(s.vx)) - vn_now * cnx
            vty = (vel[c_idx, 1] - np.float32(s.vy)) - vn_now * cny
            dv_tx = vtx * np.float32(-0.18 * share_boop)
            dv_ty = vty * np.float32(-0.18 * share_boop)
            vel[c_idx, 0] += dv_tx
            vel[c_idx, 1] += dv_ty
            s.vx -= float(np.sum(m_c * dv_tx)) * s.inv_mass
            s.vy -= float(np.sum(m_c * dv_ty)) * s.inv_mass

            # Record real impact event & slab-hit-Boop counter
            imp_v = m_c * dv_boop
            total_imp = float(imp_v.sum())
            v_close_mean = float(np.sum(m_c * rel_v) / max(1e-6, m_c_sum))
            if total_imp > 0.08 and v_close_mean > 0.65:
                if s.boop_cool_s <= 0.0:
                    s.hit_boop_count += 1
                    self.boop_hits_total += 1
                    s.boop_cool_s = 0.14
                w_pos = (pos[c_idx] * imp_v[:, None]).sum(axis=0) / max(1e-6, total_imp)
                n_avg = np.array([float(np.sum(cnx * imp_v)), float(np.sum(cny * imp_v)), 0.0], dtype=np.float32)
                nn = float(np.linalg.norm(n_avg))
                n_avg = n_avg / nn if nn > 1e-6 else np.array([1.0, 0.0, 0.0], dtype=np.float32)
                tb._add_impact(
                    impact_acc,
                    soft_p,
                    plane_party(SLAB_PARTY_BASE + (s.slab_id & 0x3FF)),
                    body.body_id,
                    total_imp,
                    w_pos.astype(np.float32),
                    n_avg,
                    v_close_mean,
                    False,
                    peak_force=total_imp / max(1e-5, dt),
                )

        if support:
            body.support_y = max(float(body.support_y), sup_y_max)
        return contacts, support
