"""The pieces of a Range stage and their contacts with Boop (docs/RANGE.md section 4).

A stage is data in the piece schema of the room builder: ``kind``, ``pos`` [x, y],
``angle`` (radians), ``length`` and ``params``. A piece is a capsule in the x-y plane:
the segment of ``length`` through ``pos`` at ``angle``, with the radius ``params["r"]``,
across the whole lane in z. The kinds:

- ``plank``: a rigid board (a divider, a beam, a ledge, a backstop). params: ``r``, ``mat``.
- ``pad``: a sprung board. It gives back ``PAD_RESTITUTION`` of the closing speed and adds
  no energy.
- ``barrier``: rigid until the normal impulse of the whole body into it, summed over the
  last ``BREAK_WINDOW_S``, reaches ``need_n`` x ``BREAK_TAU_S``. It breaks in that substep,
  and Boop keeps the speed that the contact left him. params: ``r``, ``need_n``, ``mat``.
- ``target``: rigid. It rings (its goal is met) when the same impulse reaches its need.
- ``foam``: a soft shell of depth ``params["soft"]`` over a rigid core: a spring and a
  damper on the depth of each vertex (a penalty contact). Past the shell it bottoms out.

The shared piece engine of the room builder (``PieceSpace``) will take over the
collision. ``RangeWorld`` uses only this interface: ``PieceSet.build``, ``reset``,
``collide``, ``near``, ``goals`` and ``to_json``.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Any

import numpy as np

KINDS = ("plank", "pad", "barrier", "target", "foam")
GOAL_KINDS = frozenset({"barrier", "target"})

# Defaults of the params of each kind (design values)
DEFAULT_R = {"plank": 0.10, "pad": 0.08, "barrier": 0.12, "target": 0.25, "foam": 0.8}
RESTITUTION = {"plank": 0.25, "pad": 0.85, "barrier": 0.15, "target": 0.30, "foam": 0.0}
SLIP_KEEP = {"foam": 0.80}  # foam: tangential speed kept per substep inside it
FRICTION = {"plank": 0.6, "pad": 0.05, "barrier": 0.5, "target": 0.4}  # Coulomb mu of the rigid kinds (dv)
REST_FRICTION_MPS = 0.01  # a body at rest on a piece slows by this much per substep (stiction)
REST_FROM_MPS = 0.30  # a slower closing speed does not bounce

# A barrier or a target counts the normal impulse of the whole body into it over the last
# BREAK_WINDOW_S; its force is that impulse over BREAK_TAU_S (Boop's own squash lasts 2 to 3 ticks).
BREAK_WINDOW_S = 0.10
BREAK_TAU_S = 1.0 / 30.0

# Foam: acceleration of a vertex K x depth - C x closing speed (never a pull), critically damped.
FOAM_K = 900.0  # 1/s^2 per m of depth
FOAM_C = 60.0  # 1/s
FOAM_SOFT_M = 0.6


@dataclass(slots=True)
class Piece:
    pid: int
    kind: str
    x: float  # world centre of the segment
    y: float
    angle: float
    length: float
    params: dict[str, Any]
    key: str = ""
    goal: bool = False
    need_n: float = 0.0
    r: float = 0.1
    ux: float = 1.0
    uy: float = 0.0
    nx: float = 0.0
    ny: float = 1.0
    hl: float = 0.0
    x0: float = 0.0
    y0: float = 0.0
    x1: float = 0.0
    y1: float = 0.0
    # The state of a run
    broken: bool = False
    met: bool = False
    best_n: float = 0.0  # the hardest hit of the run (N)
    hits: int = 0
    touch: bool = False  # touched in this tick
    was_touch: bool = False
    t_met: float = -1.0
    ring: deque = field(default_factory=deque)  # (time, impulse) of each substep with a contact
    j_win: float = 0.0
    imp_tick: float = 0.0  # normal impulse into the piece in this tick (N s)

    def derive(self) -> None:
        c = math.cos(self.angle)
        s = math.sin(self.angle)
        self.ux, self.uy = c, s
        self.nx, self.ny = -s, c
        self.hl = 0.5 * self.length
        ex = abs(c) * self.hl + self.r
        ey = abs(s) * self.hl + self.r
        self.x0, self.x1 = self.x - ex, self.x + ex
        self.y0, self.y1 = self.y - ey, self.y + ey

    def reset(self) -> None:
        self.broken = False
        self.met = False
        self.best_n = 0.0
        self.hits = 0
        self.touch = False
        self.was_touch = False
        self.t_met = -1.0
        self.ring.clear()
        self.j_win = 0.0
        self.imp_tick = 0.0

    def to_json(self, x_origin: float, y_origin: float) -> dict[str, Any]:
        """The piece in rig coordinates (x from the launcher, y from the floor)."""
        return {
            "id": self.pid,
            "key": self.key,
            "kind": self.kind,
            "pos": [round(self.x - x_origin, 4), round(self.y - y_origin, 4)],
            "angle": round(self.angle, 5),
            "length": round(self.length, 4),
            "params": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in self.params.items()},
            "goal": self.goal,
        }


@dataclass(slots=True)
class Impact:
    """One contact of a substep, for the sound and the force read-out of the backend."""

    pid: int
    impulse: float  # N s
    point: np.ndarray
    normal: np.ndarray
    v_close: float


def piece_from_row(pid: int, row: dict[str, Any], x_origin: float, y_origin: float) -> Piece:
    kind = str(row["kind"])
    if kind not in KINDS:
        raise ValueError(f"unknown piece kind {kind!r}")
    params = dict(row.get("params", {}))
    pos = row["pos"]
    pc = Piece(
        pid=pid,
        kind=kind,
        x=x_origin + float(pos[0]),
        y=y_origin + float(pos[1]),
        angle=float(row.get("angle", 0.0)),
        length=max(0.0, float(row.get("length", 0.0))),
        params=params,
        key=str(row.get("key", f"p{pid}")),
        goal=kind in GOAL_KINDS and bool(row.get("goal", True)),
        need_n=float(params.get("need_n", 0.0)),
        r=float(params.get("r", DEFAULT_R[kind])),
    )
    pc.derive()
    return pc


class PieceSet:
    """The pieces of one stage (world coordinates) and their contacts with Boop's vertices."""

    def __init__(self) -> None:
        self.pieces: list[Piece] = []
        self.x_origin = 0.0
        self.y_origin = 0.0

    def build(self, rows: list[dict[str, Any]], x_origin: float, y_origin: float) -> None:
        self.x_origin = float(x_origin)
        self.y_origin = float(y_origin)
        self.pieces = [piece_from_row(i + 1, row, self.x_origin, self.y_origin) for i, row in enumerate(rows)]

    def reset(self) -> None:
        for pc in self.pieces:
            pc.reset()

    def goals(self) -> list[Piece]:
        return [pc for pc in self.pieces if pc.goal]

    def to_json(self) -> list[dict[str, Any]]:
        return [pc.to_json(self.x_origin, self.y_origin) for pc in self.pieces]

    def near(self, lo: np.ndarray, hi: np.ndarray, reach: float) -> bool:
        """True when a standing piece is within ``reach`` of the box lo..hi (x and y)."""
        for pc in self.pieces:
            if pc.broken:
                continue
            if (
                float(hi[0]) > pc.x0 - reach and float(lo[0]) < pc.x1 + reach
                and float(hi[1]) > pc.y0 - reach and float(lo[1]) < pc.y1 + reach
            ):
                return True
        return False

    def begin_tick(self) -> None:
        for pc in self.pieces:
            pc.touch = False
            pc.imp_tick = 0.0

    def collide(
        self,
        pos: np.ndarray,
        vel: np.ndarray,
        mass: np.ndarray,
        dt: float,
        t_now: float,
        count: bool = True,
    ) -> tuple[int, bool, list[Impact], list[Piece]]:
        """One substep of contacts. Returns (vertex contacts, support, impacts, goals met now).

        ``count``: the barriers and targets count the impulse (a run is on). With False they are
        rigid and never break.
        """
        pairs = 0
        support = False
        impacts: list[Impact] = []
        met_now: list[Piece] = []
        if not self.pieces:
            return 0, False, impacts, met_now
        px = pos[:, 0]
        py = pos[:, 1]
        xlo = float(px.min())
        xhi = float(px.max())
        for pc in self.pieces:
            if pc.broken or pc.x1 < xlo or pc.x0 > xhi:
                continue
            cand = np.nonzero((px > pc.x0) & (px < pc.x1) & (py > pc.y0) & (py < pc.y1))[0]
            if len(cand) == 0:
                continue
            p = pos[cand, :2].astype(np.float64)
            rx = p[:, 0] - pc.x
            ry = p[:, 1] - pc.y
            t = np.clip(rx * pc.ux + ry * pc.uy, -pc.hl, pc.hl)
            dx = rx - t * pc.ux
            dy = ry - t * pc.uy
            dist = np.sqrt(dx * dx + dy * dy)
            inside = dist < pc.r
            if not np.any(inside):
                continue
            idx = cand[inside]
            dx = dx[inside]
            dy = dy[inside]
            dist = dist[inside]
            t = t[inside]
            # The normal: away from the segment (on the segment itself: the side of the piece's normal)
            tiny = dist < 1e-6
            side = np.where(rx[inside] * pc.nx + ry[inside] * pc.ny >= 0.0, 1.0, -1.0)
            nxv = np.where(tiny, side * pc.nx, dx / np.maximum(dist, 1e-6))
            nyv = np.where(tiny, side * pc.ny, dy / np.maximum(dist, 1e-6))
            qx = pc.x + t * pc.ux
            qy = pc.y + t * pc.uy
            pairs += len(idx)
            if np.any(nyv > 0.5):
                support = True
            m = mass[idx].astype(np.float64)
            v2 = vel[idx, :2].astype(np.float64)
            vn = v2[:, 0] * nxv + v2[:, 1] * nyv  # < 0: moving into the piece
            if pc.kind == "foam":
                soft = float(pc.params.get("soft", FOAM_SOFT_M))
                core = max(0.0, pc.r - soft)
                depth = pc.r - dist
                in_core = dist < core
                a_n = np.maximum(0.0, FOAM_K * depth - FOAM_C * vn)
                dvn = a_n * dt
                if np.any(in_core):
                    # Bottomed out: the core is rigid
                    dvn = np.where(in_core, np.maximum(dvn, -vn), dvn)
                    rad = np.where(in_core, core, dist)
                    pos[idx, 0] = (qx + nxv * rad).astype(pos.dtype)
                    pos[idx, 1] = (qy + nyv * rad).astype(pos.dtype)
                vel[idx, 0] += (dvn * nxv).astype(vel.dtype)
                vel[idx, 1] += (dvn * nyv).astype(vel.dtype)
                keep = np.float32(1.0 - (1.0 - SLIP_KEEP["foam"]) * min(1.0, dt * 300.0))
                vt_x = vel[idx, 0] - (vel[idx, 0] * nxv + vel[idx, 1] * nyv) * nxv
                vt_y = vel[idx, 1] - (vel[idx, 0] * nxv + vel[idx, 1] * nyv) * nyv
                vel[idx, 0] -= ((1.0 - keep) * vt_x).astype(vel.dtype)
                vel[idx, 1] -= ((1.0 - keep) * vt_y).astype(vel.dtype)
                vel[idx, 2] *= keep
                imp = m * dvn
            else:
                pos[idx, 0] = (qx + nxv * pc.r).astype(pos.dtype)
                pos[idx, 1] = (qy + nyv * pc.r).astype(pos.dtype)
                closing = vn < 0.0
                v_in = np.where(closing, -vn, 0.0)
                e = float(pc.params.get("restitution", RESTITUTION[pc.kind]))
                v_out = np.where(v_in > REST_FROM_MPS, v_in * e, 0.0)
                dvn = np.where(closing, v_in + v_out, 0.0)
                vel[idx, 0] += (dvn * nxv).astype(vel.dtype)
                vel[idx, 1] += (dvn * nyv).astype(vel.dtype)
                # Coulomb friction: the tangential speed drops by at most mu x the normal speed change
                mu = float(pc.params.get("mu", FRICTION[pc.kind]))
                vx = vel[idx, 0].astype(np.float64)
                vy = vel[idx, 1].astype(np.float64)
                vz = vel[idx, 2].astype(np.float64)
                vn2 = vx * nxv + vy * nyv
                tx = vx - vn2 * nxv
                ty = vy - vn2 * nyv
                vt = np.sqrt(tx * tx + ty * ty + vz * vz)
                cut = np.minimum(vt, mu * dvn + REST_FRICTION_MPS * (dt * 300.0))
                k = np.where(vt > 1e-9, 1.0 - cut / np.maximum(vt, 1e-9), 1.0)
                vel[idx, 0] = (vn2 * nxv + tx * k).astype(vel.dtype)
                vel[idx, 1] = (vn2 * nyv + ty * k).astype(vel.dtype)
                vel[idx, 2] = (vz * k).astype(vel.dtype)
                imp = m * dvn
            total = float(imp.sum())
            pc.touch = True
            if total <= 1e-9:
                continue
            pc.imp_tick += total
            w = imp / total
            point = np.array([float((pos[idx, 0] * w).sum()), float((pos[idx, 1] * w).sum()), float((pos[idx, 2] * w).sum())])
            normal = np.array([float((nxv * w).sum()), float((nyv * w).sum()), 0.0])
            nn = float(np.linalg.norm(normal))
            normal = normal / nn if nn > 1e-9 else np.array([pc.nx, pc.ny, 0.0])
            v_close = float((np.maximum(0.0, -vn) * w).sum())
            impacts.append(Impact(pc.pid, total, point, normal, v_close))
            if pc.goal and count and not pc.met:
                pc.ring.append((t_now, total))
                pc.j_win += total
                while pc.ring and pc.ring[0][0] <= t_now - BREAK_WINDOW_S:
                    pc.j_win -= pc.ring.popleft()[1]
                force = pc.j_win / BREAK_TAU_S
                pc.best_n = max(pc.best_n, force)
                if force >= pc.need_n:
                    pc.met = True
                    pc.t_met = t_now
                    if pc.kind == "barrier":
                        pc.broken = True
                    met_now.append(pc)
        return pairs, support, impacts, met_now

    def end_tick(self, t_now: float) -> list[Piece]:
        """Close the hits that ended this tick. Returns the goals whose hit ended (soft or met)."""
        ended: list[Piece] = []
        for pc in self.pieces:
            if not pc.goal:
                continue
            if pc.touch and not pc.was_touch:
                pc.hits += 1
            if pc.was_touch and not pc.touch:
                ended.append(pc)
            pc.was_touch = pc.touch
            while pc.ring and pc.ring[0][0] <= t_now - BREAK_WINDOW_S:
                pc.j_win -= pc.ring.popleft()[1]
            if not pc.ring:
                pc.j_win = 0.0
        return ended


def seg(kind: str, a: tuple[float, float], b: tuple[float, float], key: str = "", **params: Any) -> dict[str, Any]:
    """A piece row from the two ends of its segment (rig coordinates)."""
    ax, ay = float(a[0]), float(a[1])
    bx, by = float(b[0]), float(b[1])
    row: dict[str, Any] = {
        "kind": kind,
        "pos": [0.5 * (ax + bx), 0.5 * (ay + by)],
        "angle": math.atan2(by - ay, bx - ax) if (bx != ax or by != ay) else 0.0,
        "length": math.hypot(bx - ax, by - ay),
        "params": params,
    }
    if key:
        row["key"] = key
    return row
