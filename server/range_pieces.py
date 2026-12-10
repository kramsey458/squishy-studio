"""The rig of a Range stage on the shared piece engine (docs/RANGE.md section 4).

A stage is data in the piece schema of the room builder: ``kind``, ``pos`` [x, y],
``angle`` (radians), ``length`` and ``params``, plus a ``key`` that names the piece. The
pieces load into a ``PieceSpace`` of the stage's own (``server/room_build.py``): its
contacts, its swept test for fast vertices and its pads are the room's. This module adds
what the Range needs on top of them:

- three kinds, registered with ``register_kind``: ``barrier`` (rigid until the normal
  impulse of the whole body into it, summed over the last ``BREAK_WINDOW_S``, reaches
  ``need_n`` x ``BREAK_TAU_S``: it breaks in that substep and ``set_enabled`` switches it off.
  It takes no more than its need: the part of the substep's impulse past the need goes back
  to the whole body, along the hit), ``target`` (rigid: it rings when the same
  impulse reaches its need) and ``foam`` (a rigid core of the kind's radius under a soft
  shell of depth ``params["soft"]``: a spring and a damper on the depth of each vertex);
- the goal state of each barrier and target in a run (met, best force, hits).

The room kinds keep their own numbers: a plank is 5 cm thick and a pad kicks Boop back up
to the space's ``pad_speed_max``. A piece's ``params`` may carry ``mat`` (the look),
``w`` and ``side`` (a drawn block behind the face, for the client; physics ignores them).

Units: metres, newtons, seconds. Rig coordinates: ``x`` from the launcher, ``y`` from the
floor. ``RangeWorld`` uses only this interface: ``RangeRig.build``, ``reset``, ``tick``,
``air_body``, ``collide``, ``end_tick``, ``near_body``, ``goals`` and ``to_json``.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np

from . import range_hit as rhit
from . import room_build as rbm
from .protocol import plane_party
from .room_build import PIECE_PLANE_BASE, PieceSpace, register_kind

GOAL_KINDS = frozenset({"barrier", "target"})

# The Range's kinds in the shared engine (design values). r: the half thickness of the rigid
# shape; lo, hi, d: the length range; restitution and grip: as the room's kinds (grip = the
# tangential speed kept per substep on the face).
RANGE_KINDS: dict[str, dict[str, float]] = {
    "barrier": {"r": 0.12, "lo": 0.2, "hi": 12.0, "d": 2.0, "restitution": 0.15, "grip": 0.92},
    "target": {"r": 0.30, "lo": 0.0, "hi": 2.0, "d": 0.6, "restitution": 0.30, "grip": 0.90},
    "foam": {"r": 0.20, "lo": 0.2, "hi": 12.0, "d": 4.0, "restitution": 0.0, "grip": 0.85},
    # A steel plate: a hard, dead face, as a barrier that never breaks. A soft body stops on it. A
    # stiff body (a brace, server/range_acts.py) comes back off it.
    "plate": {"r": 0.12, "lo": 0.2, "hi": 12.0, "d": 2.0, "restitution": 0.15, "grip": 0.92},
}
SPACE_LENGTH_MAX_M = 16.0  # a stage piece can be this long (a ceiling, a tall wall)
SPACE_MARGIN_M = (3.0, 1.0, 3.0, 3.0)  # the space's bounds round the rig: left, bottom, right, top
# A stage can be this wide (m, with the margins): the stage width is a free value from 60 to 300 m
# (docs/RANGE.md). The room builder keeps its own 40 m (server/room_build.py).
RANGE_SPACE_WIDTH_MAX_M = 320.0
RANGE_SPACE_HEIGHT_MAX_M = 48.0
PAD_SPEED_MAX = 9.0  # the Range's pads kick Boop back up to this speed (m/s, dv)

# A barrier or a target counts the normal impulse of the whole body into it over the last
# BREAK_WINDOW_S; its force is that impulse over BREAK_TAU_S (Boop's own squash lasts 2 to 3 ticks).
BREAK_WINDOW_S = 0.10
BREAK_TAU_S = 1.0 / 30.0

# Foam's shell: acceleration of a vertex K x depth - C x closing speed (never a pull).
FOAM_K = 900.0  # 1/s^2 per m of depth
FOAM_C = 60.0  # 1/s
FOAM_SOFT_M = 0.6
FOAM_SLIP_KEEP = 0.80  # tangential speed kept per nominal substep inside the shell


def ensure_kinds() -> None:
    """Register the Range's kinds in the shared engine (again, if a test or a host changed them)."""
    for name, spec in RANGE_KINDS.items():
        if rbm.KINDS.get(name) != spec:
            register_kind(name, **spec)


@dataclass(slots=True)
class Goal:
    """A barrier or a target of the rig, and its state in a run."""

    pid: int
    key: str
    kind: str
    need_n: float  # the force that it needs now (N): the whole need less the carried damage
    x1: float = 0.0  # world x of the far side of the piece (a launch that ends past it went over)
    y0: float = 0.0  # world y of the piece's low and high sides (a launch that passes it went over or under)
    y1: float = 0.0
    need_base: float = 0.0  # the whole need (N), with no carried damage
    carry: float = 0.0  # carried damage of the failed tries before this run (share of need_base)
    marks: list = field(default_factory=list)  # the cracks of those tries: [t (m), share, side]
    met: bool = False
    broken: bool = False
    best_n: float = 0.0  # the hardest hit of the run (N)
    hits: int = 0
    touch: bool = False  # touched in this tick
    was_touch: bool = False
    t_met: float = -1.0
    ring: deque = field(default_factory=deque)  # (time, impulse) of each substep with a contact
    j_win: float = 0.0
    damage_share: float = 0.0  # near-miss crack severity (>= CRACK_MIN_SHARE, < 1.0)
    damage_t: float = 0.0  # local position along barrier segment where hit struck (m)
    damage_side: float = -1.0  # normal side Boop struck from
    hit_at: tuple[float, float, float] | None = None
    j_transfer: float = 0.0  # exact normal impulse transferred to spawned slabs at break (N s)
    broken_pc: Any = None
    damaged_now: bool = False

    def set_carry(self, carry: float, marks: list | None = None) -> None:
        """The damage that the barrier keeps from the failed tries (server/range_hit.py)."""
        self.carry = max(0.0, min(rhit.CARRY_MAX, float(carry)))
        self.marks = [list(m) for m in (marks or [])]
        self.need_n = rhit.need_with_carry(self.need_base, self.carry)

    def reset(self) -> None:
        """A fresh run. The carried damage stays (set_carry)."""
        self.met = False
        self.broken = False
        self.best_n = 0.0
        self.hits = 0
        self.touch = False
        self.was_touch = False
        self.t_met = -1.0
        self.ring.clear()
        self.j_win = 0.0
        self.damage_share = 0.0
        self.damage_t = 0.0
        self.damage_side = -1.0
        self.hit_at = None
        self.j_transfer = 0.0
        self.broken_pc = None
        self.damaged_now = False


class RangeSpace(PieceSpace):
    """The stage's piece space. It keeps the sum of the pads' whole-body kicks: a pad throws all of
    Boop at once, so the crush measure takes the kick out (server/range_world.py)."""

    width_max = RANGE_SPACE_WIDTH_MAX_M
    height_max = RANGE_SPACE_HEIGHT_MAX_M

    def __init__(self, *args: Any, width_max: float | None = None, **kwargs: Any) -> None:
        if width_max is not None:
            self.width_max = float(width_max)
        super().__init__(*args, **kwargs)
        self.kick_total = np.zeros(3)
        # A toy spring (server/toybox.py) fires once in each run: after its kick it is a plain plate
        # until the next launch. Under a low ceiling a spring that fired each touch threw Boop up
        # and down between them until the run's time ran out.
        self.spent: set[int] = set()  # the pids of the springs that fired in this run
        self.spent_new = False  # the set changed (the scene shows it)

    def _pad_kick(self, tb: Any, body: Any, asset: Any, *args: Any) -> None:
        pc = args[0]
        spring = bool(pc.params) and pc.params.get("toy") == "spring"
        if spring and pc.pid in self.spent:
            return
        before = asset.Wm_norm_T[-1] @ body.vel
        super()._pad_kick(tb, body, asset, *args)
        dv = (asset.Wm_norm_T[-1] @ body.vel - before).astype(np.float64)
        if body.body_id == 0:
            self.kick_total += dv
        if spring and float(np.abs(dv).max()) > 1e-6:
            self.spent.add(pc.pid)
            self.spent_new = True

    def reset_state(self) -> None:
        super().reset_state()
        if self.spent:
            self.spent.clear()
            self.spent_new = True


class RangeRig:
    """The pieces of one stage in a ``PieceSpace`` of their own, and the goals among them."""

    def __init__(self) -> None:
        self.space: RangeSpace | None = None
        self.x_origin = 0.0
        self.y_origin = 0.0
        self.keys: dict[int, str] = {}
        self._goals: dict[int, Goal] = {}
        self._foam: list[int] = []
        self._t_now = 0.0
        # The gain of his hit on a goal in this tick (the brace's smash, server/range_acts.py)
        self.hit_gain = 1.0
        self._count = False
        self._met_now: list[Goal] = []
        self.on_met: Callable[[Goal], None] | None = None

    # ------------------------------------------------------------------
    # The rig
    # ------------------------------------------------------------------

    def build(
        self,
        rows: list[dict[str, Any]],
        x_origin: float,
        y_origin: float,
        size: list[float],
        *,
        x_lo: float | None = None,
        pad_speed_max: float | None = None,
        length_max: float | None = None,
        width_max: float | None = None,
    ) -> None:
        """Load a stage's rows (rig coordinates) into a fresh space (world coordinates)."""
        ensure_kinds()
        self.x_origin = float(x_origin)
        self.y_origin = float(y_origin)
        ml, mb, mr, mt = SPACE_MARGIN_M
        w_cap = float(width_max) if width_max is not None else RangeSpace.width_max
        w = min(float(size[0]) + ml + mr, w_cap)
        h = min(float(size[1]) + mb + mt, RangeSpace.height_max)
        x_start = (self.x_origin + float(x_lo)) if x_lo is not None else (self.x_origin - ml)
        lo = (x_start, self.y_origin - mb)
        self.space = RangeSpace(
            lo,
            (lo[0] + w, lo[1] + h),
            pad_speed_max=PAD_SPEED_MAX if pad_speed_max is None else float(pad_speed_max),
            length_max=SPACE_LENGTH_MAX_M if length_max is None else float(length_max),
            width_max=w_cap,
        )
        self.space.body_hooks = {"barrier": self._goal_hook, "target": self._goal_hook}
        self.keys = {}
        self._goals = {}
        self._foam = []
        for i, row in enumerate(rows):
            pos = row["pos"]
            item = {**row, "pos": [self.x_origin + float(pos[0]), self.y_origin + float(pos[1])]}
            pc = self.space.make_piece(item, pid=i + 1)
            if pc is None:
                raise ValueError(f"bad stage piece {row!r}")
            self.space.put(pc)
            key = str(row.get("key", f"p{pc.pid}"))
            self.keys[pc.pid] = key
            if pc.kind in GOAL_KINDS:
                need = float((pc.params or {}).get("need_n", 0.0))
                _ex0, ey0, _ex1, ey1 = pc.ends()
                half = float(RANGE_KINDS[pc.kind]["r"])
                self._goals[pc.pid] = Goal(pc.pid, key, pc.kind, need, x1=pc.x1, y0=min(ey0, ey1) - half, y1=max(ey0, ey1) + half,
                                           need_base=need)
            elif pc.kind == "foam":
                self._foam.append(pc.pid)

    def set_damage(self, damage: dict[str, dict[str, Any]] | None) -> None:
        """The carried damage of this stage's barriers: {piece key: {"carry", "marks"}}. A barrier
        with no entry is whole. A target carries none."""
        dmg = damage or {}
        for g in self._goals.values():
            row = dmg.get(g.key) if g.kind == "barrier" else None
            if row:
                g.set_carry(float(row.get("carry", 0.0)), row.get("marks"))
            else:
                g.set_carry(0.0)

    def tries_json(self, cleared: bool) -> list[dict[str, Any]]:
        """What each barrier took in the run that just ended, for the player's progress
        (RangeProgress.note_damage): the hardest hit, and the crack that it left."""
        out: list[dict[str, Any]] = []
        for g in self.goals():
            if g.kind != "barrier":
                continue
            item: dict[str, Any] = {"key": g.key, "force_n": float(g.best_n), "need_base": float(g.need_base)}
            if g.broken and not cleared:
                # It broke, but the run failed: it stands again, as cracked as a barrier can be
                item["mark"] = [round(float(g.damage_t), 3), 0.99, float(g.damage_side)]
                item["force_n"] = max(item["force_n"], float(g.need_base))
            elif not g.broken and g.damage_share >= rhit.CRACK_MIN_SHARE:
                item["mark"] = [round(float(g.damage_t), 3), round(float(g.damage_share), 3), float(g.damage_side)]
            out.append(item)
        return out

    def reset(self) -> None:
        """A fresh run: every barrier stands again, every goal forgets. The carried damage stays."""
        for g in self._goals.values():
            g.reset()
        if self.space is not None:
            for pid in self._goals:
                self.space.set_enabled(pid, True)
            self.space.reset_state()

    def kick_total(self) -> np.ndarray:
        """The sum of the pads' whole-body kicks on Boop since the stage was built (m/s)."""
        return np.zeros(3) if self.space is None else self.space.kick_total.copy()

    def goals(self) -> list[Goal]:
        return [self._goals[k] for k in sorted(self._goals)]

    def take_damaged(self) -> list[Goal]:
        """Return and clear goals whose near-miss crack state increased since last tick."""
        out: list[Goal] = []
        for g in self._goals.values():
            if g.damaged_now:
                g.damaged_now = False
                out.append(g)
        return out

    def damage_json(self) -> dict[str, dict[str, Any]]:
        """The damage of each barrier, by its key (none for a whole or a broken barrier).

        ``share``, ``t``, ``side``: the crack of this run's hardest hit (share 0: none yet).
        ``carry``: the damage of the failed tries before this run (a share of ``need_base``),
        ``marks``: their cracks ([t, share, side] each), ``need_n``: the force that it needs now.
        """
        out: dict[str, dict[str, Any]] = {}
        for g in self._goals.values():
            if g.kind != "barrier" or g.broken:
                continue
            live = g.damage_share >= rhit.CRACK_MIN_SHARE
            if not live and g.carry <= 0.0 and not g.marks:
                continue
            item: dict[str, Any] = {
                "pid": int(g.pid),
                "share": round(float(g.damage_share), 3) if live else 0.0,
                "t": round(float(g.damage_t), 3),
                "side": float(g.damage_side),
            }
            if g.carry > 0.0 or g.marks:
                item["carry"] = round(float(g.carry), 4)
                item["marks"] = [list(m) for m in g.marks]
                item["need_n"] = round(float(g.need_n), 1)
                item["need_base"] = round(float(g.need_base), 1)
            out[g.key] = item
        return out

    def to_json(self) -> list[dict[str, Any]]:
        """The pieces in rig coordinates, with the radius of the kind (the client draws the capsule)."""
        if self.space is None:
            return []
        out = []
        for pid in sorted(self.space.pieces):
            pc = self.space.pieces[pid]
            item: dict[str, Any] = {
                "id": pid,
                "key": self.keys.get(pid, ""),
                "kind": pc.kind,
                "pos": [round(pc.x - self.x_origin, 4), round(pc.y - self.y_origin, 4)],
                "angle": round(pc.angle, 5),
                "length": round(pc.length, 4),
                "r": round(pc.r, 4),
                "goal": pid in self._goals,
            }
            if pc.params:
                item["params"] = dict(pc.params)
            out.append(item)
        return out

    # ------------------------------------------------------------------
    # Each tick and substep
    # ------------------------------------------------------------------

    def tick(self, tb: Any, dt_tick: float, sim_time: float) -> None:
        if self.space is None:
            return
        self.space.tick(tb, dt_tick, sim_time)
        for g in self._goals.values():
            g.touch = False

    def air_body(self, tb: Any, body: Any, asset: Any, dt: float, force_scale: float) -> None:
        """Before the substep moves the body: the space keeps the start positions (its swept test)."""
        if self.space is not None:
            self.space.air_body(tb, body, asset, dt, force_scale)

    def near_body(self, pos: np.ndarray, vel: np.ndarray, t: float) -> bool:
        """True when Boop can touch a piece (or a foam shell) in the next ``t`` seconds."""
        if self.space is None:
            return False
        soft = 0.0
        for pid in self._foam:
            pc = self.space.pieces.get(pid)
            if pc is not None:
                soft = max(soft, float((pc.params or {}).get("soft", FOAM_SOFT_M)))
        return bool(self.space.near_body(pos, vel, t, margin=0.05 + soft))

    def collide(
        self,
        tb: Any,
        body: Any,
        asset: Any,
        dt: float,
        impact_acc: Any,
        params: dict[str, float],
        grabbed: bool,
        up_vec: np.ndarray,
        com: np.ndarray,
        v_lim: float,
        t_now: float,
        count: bool,
    ) -> tuple[int, bool, list[Goal]]:
        """One substep of contacts with the rig. Returns (vertex contacts, support, goals met now).

        ``count``: the barriers and targets count the impulse (a run is on). With False they are
        rigid and never break.
        """
        if self.space is None:
            return 0, False, []
        ensure_kinds()
        self._t_now = float(t_now)
        self._count = bool(count)
        self._met_now = []
        pairs = self._foam_shell(tb, body, asset, dt, impact_acc)
        cp, sup = self.space.collide_body(tb, body, asset, dt, impact_acc, params, grabbed, up_vec, com, v_lim)
        return pairs + cp, sup, self._met_now

    def end_tick(self, t_now: float) -> list[Goal]:
        """Close the hits that ended this tick. Returns the goals whose hit ended (soft or met)."""
        ended: list[Goal] = []
        for g in self.goals():
            if g.touch and not g.was_touch:
                g.hits += 1
            if g.was_touch and not g.touch:
                ended.append(g)
            g.was_touch = g.touch
            while g.ring and g.ring[0][0] <= t_now - BREAK_WINDOW_S:
                g.j_win -= g.ring.popleft()[1]
            if not g.ring:
                g.j_win = 0.0
        return ended

    # ------------------------------------------------------------------
    # The Range's kinds
    # ------------------------------------------------------------------

    def _goal_hook(self, tb: Any, body: Any, asset: Any, pc: Any, imp: float, v_close: float, dt: float) -> None:
        """A body hook of the shared engine: the impulse into a barrier or a target in this substep."""
        g = self._goals.get(pc.pid)
        if g is None or body.body_id != 0:
            return
        if not self._count:  # no run on, or the run ended in a knock-out or a pop: a touch is no hit
            return
        g.touch = True
        if g.met or imp <= 1e-9:
            return
        imp *= self.hit_gain
        t = self._t_now
        g.ring.append((t, imp))
        g.j_win += imp
        while g.ring and g.ring[0][0] <= t - BREAK_WINDOW_S:
            g.j_win -= g.ring.popleft()[1]
        force = g.j_win / BREAK_TAU_S
        g.best_n = max(g.best_n, force)
        if g.kind == "barrier" and force < g.need_n:
            share = force / max(1.0, g.need_n)
            if share >= rhit.CRACK_MIN_SHARE and share > g.damage_share + 0.01:
                com = asset.Wm_norm_T[-1] @ body.pos
                t_hit = max(-pc.hl, min(pc.hl, (float(com[0]) - pc.x) * pc.ux + (float(com[1]) - pc.y) * pc.uy))
                side_v = (float(com[0]) - pc.x) * pc.nx + (float(com[1]) - pc.y) * pc.ny
                g.damage_share = min(0.99, float(share))
                g.damage_t = float(t_hit)
                g.damage_side = -1.0 if side_v >= 0.0 else 1.0
                g.hit_at = (
                    float(pc.x + t_hit * pc.ux),
                    float(pc.y + t_hit * pc.uy),
                    float(com[2]),
                )
                g.damaged_now = True
            return
        if force < g.need_n:
            return
        g.met = True
        g.t_met = t
        if g.kind == "barrier":
            g.broken = True
            com = asset.Wm_norm_T[-1] @ body.pos
            t_hit = max(-pc.hl, min(pc.hl, (float(com[0]) - pc.x) * pc.ux + (float(com[1]) - pc.y) * pc.uy))
            g.hit_at = (
                float(pc.x + t_hit * pc.ux),
                float(pc.y + t_hit * pc.uy),
                float(com[2]),
            )
            g.broken_pc = pc
            side_v = (float(com[0]) - pc.x) * pc.nx + (float(com[1]) - pc.y) * pc.ny
            g.damage_t = float(t_hit)
            g.damage_side = -1.0 if side_v >= 0.0 else 1.0
            slab_kg = float((pc.params or {}).get("slab_mass_kg", 0.0))
            if slab_kg > 0.0:
                mass = float(asset.vert_mass.sum())
                target_loss = min(g.j_win, slab_kg / (mass + slab_kg) * (g.j_win * 1.45))
                excess = max(0.0, g.j_win - target_loss)
                self._give_back(body, asset, pc, excess)
            else:
                excess = min(imp, max(0.0, g.j_win - g.need_n * BREAK_TAU_S))
                self._give_back(body, asset, pc, excess)
            g.j_transfer = max(0.0, float(g.j_win - excess))
            if self.space is not None:
                self.space.set_enabled(g.pid, False)
        self._met_now.append(g)

    @staticmethod
    def _give_back(body: Any, asset: Any, pc: Any, excess: float) -> None:
        """A barrier that breaks resists no more than its need: the impulse of its last substep past
        the need goes back to the whole body, along Boop's path through the piece."""
        mass = float(asset.vert_mass.sum())
        if excess <= 1e-9 or mass <= 0.0:
            return
        com = asset.Wm_norm_T[-1] @ body.pos
        side = (float(com[0]) - pc.x) * pc.nx + (float(com[1]) - pc.y) * pc.ny
        s = -1.0 if side >= 0.0 else 1.0  # into the piece, from Boop's side
        dv = excess / mass
        body.vel[:, 0] += np.float32(s * pc.nx * dv)
        body.vel[:, 1] += np.float32(s * pc.ny * dv)

    def _foam_shell(self, tb: Any, body: Any, asset: Any, dt: float, impact_acc: Any) -> int:
        """The soft shell of each foam piece (the shared engine holds its rigid core)."""
        if not self._foam or self.space is None:
            return 0
        return foam_shell(tb, body, asset, dt, impact_acc, self.space, self._foam)


def foam_shell(tb: Any, body: Any, asset: Any, dt: float, impact_acc: Any, space: Any, foam: list[int]) -> int:
    """The soft shell of each foam piece ``foam`` (ids in ``space``) on one body, for one substep.

    The shared engine holds the rigid core. The Range's stage foam and the room's mattress use it.
    """
    pos = body.pos
    vel = body.vel
    mass = asset.vert_mass
    px = pos[:, 0]
    xlo = float(px.min())
    xhi = float(px.max())
    ylo: float | None = None
    yhi = 0.0
    pairs = 0
    for pid in foam:
        pc = space.pieces.get(pid)
        if pc is None or not pc.on:
            continue
        soft = float((pc.params or {}).get("soft", FOAM_SOFT_M))
        reach = pc.r + soft
        ex = abs(pc.ux) * pc.hl + reach
        if xhi < pc.x - ex or xlo > pc.x + ex:
            continue
        ey = abs(pc.uy) * pc.hl + reach
        if ylo is None:
            py = pos[:, 1]
            ylo = float(py.min())
            yhi = float(py.max())
        if yhi < pc.y - ey - 1e-3 or ylo > pc.y + ey + 1e-3:
            continue  # no vertex passes the filter below (1 mm for float32 rounding)
        cand = np.nonzero((np.abs(px - pc.x) < ex) & (np.abs(pos[:, 1] - pc.y) < ey))[0]
        if len(cand) == 0:
            continue
        p = pos[cand, :2].astype(np.float64)
        rx = p[:, 0] - pc.x
        ry = p[:, 1] - pc.y
        t = np.clip(rx * pc.ux + ry * pc.uy, -pc.hl, pc.hl)
        dx = rx - t * pc.ux
        dy = ry - t * pc.uy
        dist = np.sqrt(dx * dx + dy * dy)
        inside = (dist < reach) & (dist > 1e-6)
        if not np.any(inside):
            continue
        idx = cand[inside]
        dist = dist[inside]
        nxv = dx[inside] / dist
        nyv = dy[inside] / dist
        v2 = vel[idx, :2].astype(np.float64)
        vn = v2[:, 0] * nxv + v2[:, 1] * nyv  # < 0: moving in
        depth = reach - dist
        dvn = np.maximum(0.0, FOAM_K * depth - FOAM_C * vn) * dt
        vel[idx, 0] += (dvn * nxv).astype(vel.dtype)
        vel[idx, 1] += (dvn * nyv).astype(vel.dtype)
        keep = 1.0 - (1.0 - FOAM_SLIP_KEEP) * min(1.0, dt * 300.0)
        vn2 = vel[idx, 0].astype(np.float64) * nxv + vel[idx, 1].astype(np.float64) * nyv
        vel[idx, 0] = (vn2 * nxv + (vel[idx, 0] - vn2 * nxv) * keep).astype(vel.dtype)
        vel[idx, 1] = (vn2 * nyv + (vel[idx, 1] - vn2 * nyv) * keep).astype(vel.dtype)
        vel[idx, 2] *= np.float32(keep)
        pairs += len(idx)
        imp = mass[idx].astype(np.float64) * dvn
        total = float(imp.sum())
        if total <= 1e-6:
            continue
        w = imp / total
        point = np.array([float((pos[idx, 0] * w).sum()), float((pos[idx, 1] * w).sum()), float((pos[idx, 2] * w).sum())])
        normal = np.array([float((nxv * w).sum()), float((nyv * w).sum()), 0.0])
        nn = float(np.linalg.norm(normal))
        normal = normal / nn if nn > 1e-9 else np.array([pc.nx, pc.ny, 0.0])
        v_close = float((np.maximum(0.0, -vn) * w).sum())
        tb._add_impact(
            impact_acc,
            (0x30000000) | ((body.body_id & 0xFFFF) << 16) | (body.piece_id & 0xFFFF),
            plane_party(PIECE_PLANE_BASE + pid),
            body.body_id,
            total,
            point.astype(np.float32),
            normal.astype(np.float32),
            v_close,
            False,
            peak_force=total / dt,
        )
    return pairs


def rows_json(rows: list[dict[str, Any]], *, length_max: float | None = None) -> list[dict[str, Any]]:
    """A stage's pieces as ``RangeRig.to_json`` gives them, without a space (HELLO lists every stage).

    It registers no kind: the room builder's kinds stay as they are until a stage is built.
    """
    lmax = SPACE_LENGTH_MAX_M if length_max is None else float(length_max)
    out = []
    for i, row in enumerate(rows):
        kind = str(row["kind"])
        spec = RANGE_KINDS.get(kind) or rbm.KINDS[kind]
        hi = spec["hi"]
        if spec["hi"] > spec["lo"] > 0.0:
            hi = max(hi, lmax)
        item: dict[str, Any] = {
            "id": i + 1,
            "key": str(row.get("key", f"p{i + 1}")),
            "kind": kind,
            "pos": [round(float(row["pos"][0]), 4), round(float(row["pos"][1]), 4)],
            "angle": round(math.remainder(float(row.get("angle", 0.0)), 2.0 * math.pi), 5),
            "length": round(min(hi, max(spec["lo"], float(row.get("length", spec["d"])))), 4),
            "r": round(spec["r"], 4),
            "goal": kind in GOAL_KINDS,
        }
        params = rbm.clean_params(row.get("params"))
        if params:
            item["params"] = params
        out.append(item)
    return out


def seg(kind: str, a: tuple[float, float], b: tuple[float, float], key: str = "", **params: Any) -> dict[str, Any]:
    """A piece row from the two ends of its segment (rig coordinates)."""
    ax, ay = float(a[0]), float(a[1])
    bx, by = float(b[0]), float(b[1])
    row: dict[str, Any] = {
        "kind": kind,
        "pos": [round(0.5 * (ax + bx), 4), round(0.5 * (ay + by), 4)],
        "angle": round(math.atan2(by - ay, bx - ax), 6) if (bx != ax or by != ay) else 0.0,
        "length": round(math.hypot(bx - ax, by - ay), 4),
    }
    if params:
        row["params"] = params
    if key:
        row["key"] = key
    return row
