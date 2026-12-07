#!/usr/bin/env python3
"""Record four scripted play sessions from the stand-in physics for the sound measurement.

The ToyBackend (the CPU stand-in that the web preview also runs) gets scripted
pointer input, tick by tick at 60 Hz, as a player would give it. Each tick we
keep what the client's sound code reads from a SNAPSHOT: the events, the body
records, the anchors, the props, the surface positions, the gravity, and the
tool and button state of the pointer. `sound_render.html` then plays the
recording through the real client sound code (AudioManager) in an
OfflineAudioContext.

Sessions (docs/FEEL.md, "Sound"):
  A  20 s with no input: Boop stands.
  B  30 s of gentle play: taps, a slow drag, a slow slide, a lift and a drop.
  C  30 s of violent play: hard throws at walls, the bowling ball at full
     charge, slaps, the bat, fast drags and shakes.
  D  30 s of nail and stretch: Boop nailed in the air by one hand, a limb
     pulled far, held, released, a fast yank.
  E  20 s of absurd hits at the safety limit (400 m/s, server/limits.py): a
     bowling ball, a ball and a crate into Boop and the wall, Boop flung into
     a wall, a bowling ball overcharged by a long hold, and five bowling balls
     in one second.

Output: out/sound/sessions/<name>.json (frames) and <name>.pos.f32 (surface
positions of every frame, float32), plus topology.json. `out/` is not tracked.

Usage:
    python tests/e2e/sound_sessions.py [--only A,B,C,D,E] [--preset 1]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Callable

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.backend import ButtonEdges, PickFrame, ValidatedInput  # noqa: E402
from server.limits import SAFETY_SPEED_MS  # noqa: E402
from server.protocol import BTN_ACT  # noqa: E402
from server.toy_backend import ToyBackend  # noqa: E402

OUT_DIR = REPO_ROOT / "out" / "sound" / "sessions"
NO_PICK = 0xFFFFFFFF
CAM_Z = 1.32

TOOL_GRAB = 0
TOOL_POKE = 1
TOOL_NAIL = 2
TOOL_BOWLING = 5
TOOL_BAT = 6


def _noop(*_a: Any) -> None:
    return None


class Driver:
    """Drive a ToyBackend with pointer input at 60 Hz and record what the client hears."""

    def __init__(self, preset: int = 1, seed: int = 1) -> None:
        self.tb = ToyBackend(repo_root=REPO_ROOT, seed=seed)
        self.tb.initialize(lambda _p, _m: None)
        self.tb.apply_command("set_preset", {"preset": preset}, frame=0, busy_cb=_noop)
        caps = self.tb.capabilities()
        self.dt = caps.dt
        self.sub = caps.substeps_per_frame
        self.dt_tick = self.dt * self.sub
        self.frame = 0
        self.sim_t = 0.0
        self.seq = 0
        self.buttons = 0
        self.tool = TOOL_GRAB
        self.ptr = (0.0, 0.3)
        self.frames: list[dict[str, Any]] = []
        self.pos_chunks: list[np.ndarray] = []
        self.topologies: list[dict[str, Any]] = []
        self._record_topology()

    # ---- topology -------------------------------------------------------
    def _record_topology(self) -> None:
        topo = self.tb.get_topology()
        self.topologies.append(
            {
                "frame": self.frame,
                "tri": np.asarray(topo.tri, dtype=np.uint32).reshape(-1).tolist(),
                "restPos": np.round(np.asarray(topo.rest_pos, dtype=np.float32).reshape(-1), 5).tolist(),
                "piece": np.asarray(topo.piece).reshape(-1).astype(int).tolist(),
                "body": np.asarray(topo.body).reshape(-1).astype(int).tolist(),
                "part": np.asarray(topo.part).reshape(-1).astype(int).tolist(),
                "triMaterial": np.asarray(topo.tri_material).reshape(-1).astype(int).tolist(),
                "nVerts": int(np.asarray(topo.rest_pos).shape[0]),
                "nTris": int(np.asarray(topo.tri).shape[0]),
            }
        )

    # ---- input ----------------------------------------------------------
    def surf_pos(self) -> np.ndarray:
        asset = self.tb._require_asset()
        return self.tb._bodies[0].pos[asset.surf_vert_ids].copy()

    def pick_near(self, x: float, y: float) -> int:
        """Front-facing surface vertex nearest to (x, y), as a mouse ray from the camera would pick."""
        sp = self.surf_pos()
        d2 = (sp[:, 0] - x) ** 2 + (sp[:, 1] - y) ** 2 - 0.25 * sp[:, 2]
        return int(np.argmin(d2))

    def part_point(self, which: str) -> tuple[float, float, int]:
        sp = self.surf_pos()
        if which == "top":
            v = int(np.argmax(sp[:, 1]))
        elif which == "bottom":
            v = int(np.argmin(sp[:, 1]))
        elif which == "left":
            v = int(np.argmax(sp[:, 0]))
        elif which == "right":
            v = int(np.argmin(sp[:, 0]))
        else:  # centre (belly, front)
            com = sp.mean(axis=0)
            d2 = (sp[:, 0] - com[0]) ** 2 + (sp[:, 1] - com[1]) ** 2 - 0.5 * sp[:, 2]
            v = int(np.argmin(d2))
        return float(sp[v, 0]), float(sp[v, 1]), v

    def com(self) -> np.ndarray:
        return self.tb._bodies[0].pos.mean(axis=0)

    def _pick_frame(self) -> PickFrame:
        return PickFrame(frame=self.frame, topo_epoch=self.tb._topo_epoch, surf_pos=self.surf_pos(), props=[])

    def send(self, x: float, y: float, buttons: int, tool: int, pick: int = NO_PICK) -> None:
        prev = self.buttons
        edges = ButtonEdges(
            act_pressed=bool(buttons & BTN_ACT) and not bool(prev & BTN_ACT),
            act_held=bool(buttons & BTN_ACT),
            act_released=bool(prev & BTN_ACT) and not bool(buttons & BTN_ACT),
            cancel_pressed=False,
        )
        self.seq += 1
        inp = ValidatedInput(
            self.seq,
            int(self.sim_t * 1000),
            (float(x), float(y), CAM_Z),
            (0.0, 0.0, -1.0),
            (0.0, 0.0, -1.0),
            0.0,
            int(buttons),
            0,
            int(tool),
            self.frame,
            int(pick),
            int(self.tb._topo_epoch),
        )
        self.tb.apply_input(inp, edges, self._pick_frame(), allowed_tool=True)
        self.buttons = int(buttons)
        self.tool = int(tool)
        self.ptr = (float(x), float(y))

    def command(self, cmd: str, args: dict[str, Any]) -> None:
        self.tb.apply_command(cmd, args, frame=self.frame, busy_cb=_noop)

    # ---- ticks ----------------------------------------------------------
    def tick(self) -> None:
        self.frame += 1
        self.sim_t += self.dt_tick
        out = self.tb.step(self.sub, self.dt, self.frame, self.sim_t, busy_cb=_noop)
        if out.topology is not None or out.topo_diff is not None:
            self._record_topology()
        pos = np.asarray(out.pos, dtype=np.float32).reshape(-1, 3)
        self.pos_chunks.append(pos.reshape(-1))
        g = self.tb._gravity_vec()
        self.frames.append(
            {
                "f": self.frame,
                "t": round(self.sim_t, 6),
                "nVerts": int(pos.shape[0]),
                "events": [
                    [
                        int(e.type), int(e.body), int(e.a), int(e.b),
                        round(float(e.pos[0]), 5), round(float(e.pos[1]), 5), round(float(e.pos[2]), 5),
                        round(float(e.vec[0]), 5), round(float(e.vec[1]), 5), round(float(e.vec[2]), 5),
                        round(float(e.magnitude), 6), round(float(e.param), 6),
                    ]
                    for e in out.events
                ],
                "bodies": [
                    {
                        "body": int(b.body),
                        "state": int(b.state),
                        "preset": int(b.preset),
                        "flags": int(b.flags),
                        "tear_progress": round(float(b.tear_progress), 5),
                        "core_speed": round(float(b.core_speed), 5),
                        "n_pieces": int(b.n_pieces),
                        "core_piece": int(b.core_piece),
                    }
                    for b in out.bodies
                ],
                "anchors": [round(float(v), 5) for v in np.asarray(out.anchors, dtype=np.float32).reshape(-1)[:6]],
                "props": [
                    {"prop": int(p.prop), "kind": int(p.kind), "flags": int(p.flags),
                     "pos": [round(float(v), 4) for v in p.pos]}
                    for p in out.props
                ],
                "discontinuity": bool(out.discontinuity),
                "gravity": [round(float(v), 4) for v in g],
                "tool": self.tool,
                "buttons": self.buttons,
                "cursor": [round(self.ptr[0], 4), round(self.ptr[1], 4), 0.0],
            }
        )

    def idle(self, seconds: float) -> None:
        for _ in range(int(round(seconds / self.dt_tick))):
            self.tick()

    def stroke(
        self,
        seconds: float,
        path: Callable[[float], tuple[float, float]],
        tool: int,
        buttons: int = BTN_ACT,
        pick: int = NO_PICK,
        release: bool = True,
    ) -> None:
        """Press at path(0), move along path(u) for `seconds` with the button held, then release."""
        n = max(1, int(round(seconds / self.dt_tick)))
        x0, y0 = path(0.0)
        self.send(x0, y0, buttons, tool, pick)
        self.tick()
        for k in range(1, n + 1):
            x, y = path(k / n)
            self.send(x, y, buttons, tool)
            self.tick()
        if release:
            x, y = path(1.0)
            self.send(x, y, 0, tool)
            self.tick()

    def hover(self, seconds: float, path: Callable[[float], tuple[float, float]], tool: int) -> None:
        n = max(1, int(round(seconds / self.dt_tick)))
        for k in range(n):
            x, y = path(k / n)
            self.send(x, y, 0, tool)
            self.tick()

    def run_to(self, t_end: float) -> None:
        while self.sim_t + 1e-9 < t_end:
            self.tick()

    def save(self, name: str, meta: dict[str, Any]) -> dict[str, Any]:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        pos_all = np.concatenate(self.pos_chunks).astype(np.float32) if self.pos_chunks else np.zeros(0, np.float32)
        pos_all.tofile(OUT_DIR / f"{name}.pos.f32")
        doc = {
            "name": name,
            "meta": meta,
            "tickSec": self.dt_tick,
            "room": {
                "min": [float(v) for v in self.tb._room_min],
                "max": [float(v) for v in self.tb._room_max],
            },
            "durationSec": round(self.sim_t, 6),
            "frames": self.frames,
            "topologies": self.topologies,
        }
        (OUT_DIR / f"{name}.json").write_text(json.dumps(doc, separators=(",", ":")), encoding="utf-8")
        n_ev = sum(len(f["events"]) for f in self.frames)
        return {"name": name, "frames": len(self.frames), "events": n_ev, "durationSec": round(self.sim_t, 3)}


def lerp_path(a: tuple[float, float], b: tuple[float, float], ease: bool = True) -> Callable[[float], tuple[float, float]]:
    def f(u: float) -> tuple[float, float]:
        s = 0.5 - 0.5 * math.cos(math.pi * u) if ease else u
        return a[0] + (b[0] - a[0]) * s, a[1] + (b[1] - a[1]) * s

    return f


def hold_path(p: tuple[float, float]) -> Callable[[float], tuple[float, float]]:
    return lambda _u: p


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------


def session_a(d: Driver) -> dict[str, Any]:
    d.run_to(20.0)
    return {"desc": "20 s with no input"}


def session_b(d: Driver) -> dict[str, Any]:
    d.idle(1.0)
    # Gentle taps: press and release with the pointer still (poke tool)
    for which in ("centre", "top", "left", "right"):
        x, y, v = d.part_point(which)
        d.stroke(0.06, hold_path((x, y)), TOOL_POKE, pick=v)
        d.idle(1.2)
    # A slow drag of the belly to one side and back (about 0.1 m/s)
    x, y, v = d.part_point("centre")
    d.stroke(3.0, lerp_path((x, y), (x + 0.30, y)), TOOL_GRAB, pick=v)
    d.idle(1.0)
    x, y, v = d.part_point("centre")
    d.stroke(3.0, lerp_path((x, y), (x - 0.30, y)), TOOL_GRAB, pick=v)
    d.idle(1.5)
    # A lift by the head, a short hold, and a let-go (a drop of about 0.4 m)
    x, y, v = d.part_point("top")
    d.stroke(1.6, lerp_path((x, y), (x, y + 0.40)), TOOL_GRAB, pick=v, release=False)
    d.stroke(1.0, hold_path((x, y + 0.40)), TOOL_GRAB)
    d.idle(2.5)
    # A gentle tap and a slow slide along the floor by the foot
    x, y, v = d.part_point("centre")
    d.stroke(0.06, hold_path((x, y)), TOOL_POKE, pick=v)
    d.idle(1.0)
    x, y, v = d.part_point("bottom")
    d.stroke(2.5, lerp_path((x, y + 0.02), (x - 0.25, y + 0.02)), TOOL_GRAB, pick=v)
    d.run_to(30.0)
    return {"desc": "30 s of gentle play: taps, slow drags, a slide, a lift and a drop"}


def _throw(d: Driver, to_x: float, to_y: float, seconds: float = 0.14) -> None:
    x, y, v = d.part_point("centre")
    d.stroke(0.25, lerp_path((x, y), (x, y + 0.15)), TOOL_GRAB, pick=v, release=False)
    d.stroke(seconds, lerp_path((x, y + 0.15), (to_x, to_y), ease=False), TOOL_GRAB)


def _charged_bowling(d: Driver) -> None:
    x, y, v = d.part_point("centre")
    # Press with the bowling ball aimed at Boop, hold still to full charge (1.05 s), let go
    d.stroke(1.15, hold_path((x, y)), TOOL_BOWLING, pick=v)


def _slap(d: Driver, direction: float) -> None:
    x, y, _v = d.part_point("centre")
    a = (x - 0.45 * direction, y + 0.05)
    b = (x + 0.45 * direction, y + 0.05)
    d.hover(0.05, hold_path(a), TOOL_POKE)
    d.stroke(0.12, lerp_path(a, b, ease=False), TOOL_POKE)


def _bat(d: Driver, direction: float) -> None:
    x, y, _v = d.part_point("centre")
    a = (x - 0.55 * direction, y + 0.15)
    b = (x + 0.55 * direction, y - 0.05)
    d.stroke(0.35, hold_path(a), TOOL_BAT, release=False)
    d.stroke(0.16, lerp_path(a, b, ease=False), TOOL_BAT)


def session_c(d: Driver) -> dict[str, Any]:
    rmin = d.tb._room_min
    rmax = d.tb._room_max
    d.idle(0.8)
    _throw(d, float(rmax[0]) + 0.6, 0.8)  # hard throw at the right wall
    d.idle(1.6)
    _throw(d, float(rmin[0]) - 0.6, 0.9)  # and at the left wall
    d.idle(1.6)
    _charged_bowling(d)
    d.idle(1.8)
    _slap(d, 1.0)
    d.idle(0.6)
    _slap(d, -1.0)
    d.idle(0.8)
    _bat(d, 1.0)
    d.idle(1.2)
    _bat(d, -1.0)
    d.idle(1.0)
    # Fast drag shake: grab the belly and shake at 6 Hz for 2 s
    x, y, v = d.part_point("centre")
    d.stroke(
        2.0,
        lambda u: (x + 0.40 * math.sin(2 * math.pi * 12.0 * u), y + 0.25 + 0.20 * math.cos(2 * math.pi * 10.0 * u)),
        TOOL_GRAB,
        pick=v,
    )
    d.idle(1.2)
    _throw(d, float(rmax[0]) + 0.8, 1.6, seconds=0.10)  # up into the right wall
    d.idle(1.4)
    _charged_bowling(d)
    d.idle(1.2)
    _throw(d, float(rmin[0]) - 0.8, 0.2, seconds=0.10)  # low into the left wall
    d.idle(1.0)
    _slap(d, 1.0)
    d.idle(0.4)
    _slap(d, -1.0)
    d.idle(0.4)
    _slap(d, 1.0)
    d.run_to(30.0)
    return {"desc": "30 s of violent play: wall throws, full-charge bowling balls, slaps, the bat, a fast shake"}


def session_d(d: Driver) -> dict[str, Any]:
    d.command("test_place", {"body": 0, "pos": [0.0, 0.55, 0.0], "vel": [0.0, 0.0, 0.0], "rest": True})
    # Nail the left hand in the air
    x, y, v = d.part_point("left")
    d.stroke(0.04, hold_path((x, y)), TOOL_NAIL, pick=v)
    d.idle(2.0)
    # Grab the foot and pull it far down and away, slowly, then hold, then let go
    fx, fy, fv = d.part_point("bottom")
    d.stroke(3.0, lerp_path((fx, fy), (fx - 0.55, max(0.05, fy - 0.25))), TOOL_GRAB, pick=fv, release=False)
    d.stroke(3.0, hold_path((fx - 0.55, max(0.05, fy - 0.25))), TOOL_GRAB)
    d.idle(2.5)
    # Grab the free arm and pull it far, hold, let go
    ax, ay, av = d.part_point("right")
    d.stroke(2.0, lerp_path((ax, ay), (ax - 0.60, ay + 0.10)), TOOL_GRAB, pick=av, release=False)
    d.stroke(2.5, hold_path((ax - 0.60, ay + 0.10)), TOOL_GRAB)
    d.idle(2.5)
    # Grab the head and stretch up, hold, let go
    hx, hy, hv = d.part_point("top")
    d.stroke(1.5, lerp_path((hx, hy), (hx - 0.2, hy + 0.45)), TOOL_GRAB, pick=hv, release=False)
    d.stroke(2.0, hold_path((hx - 0.2, hy + 0.45)), TOOL_GRAB)
    d.idle(2.0)
    # A fast yank of the foot (may rip the nail out)
    fx, fy, fv = d.part_point("bottom")
    d.stroke(0.6, lerp_path((fx, fy), (fx - 1.0, max(0.05, fy - 0.4)), ease=False), TOOL_GRAB, pick=fv)
    d.idle(1.5)
    d.command("clear_pins", {})
    d.run_to(30.0)
    return {"desc": "30 s of nail and stretch: nailed in the air, limbs pulled far and held, a yank, the drop"}


def _sling(d: Driver, kind: int, speed: float, target: str) -> None:
    """Throw prop ``kind`` at ``speed`` m/s into Boop or into the right wall (as the slingshot does)."""
    b = d.tb._bodies[0]
    com = b.pos.mean(axis=0).astype(np.float64)
    lo = np.asarray(d.tb._room_min, dtype=np.float64)
    hi = np.asarray(d.tb._room_max, dtype=np.float64)
    if target == "boop":
        start = np.array([lo[0] + 0.2, com[1], com[2]])
        aim = com
    else:
        y = min(hi[1] - 0.2, float(b.pos[:, 1].max()) + 0.25)
        start = np.array([com[0] + 0.3, y, com[2]])
        aim = np.array([hi[0], y, com[2]])
    v = (aim - start) / np.linalg.norm(aim - start) * speed
    d.command("throw_prop", {"kind": kind, "pos": start.tolist(), "vel": v.tolist()})


def session_e(d: Driver) -> dict[str, Any]:
    v = SAFETY_SPEED_MS
    d.idle(0.8)
    _sling(d, 2, v, "boop")  # the bowling ball into Boop
    d.idle(2.2)
    _sling(d, 0, v, "boop")  # the ball into Boop
    d.idle(2.0)
    _sling(d, 1, v, "wall")  # the crate into the wall
    d.idle(2.0)
    d.command("test_launch", {"body": 0, "vel": [v, 0.0, 0.0]})  # Boop into the right wall
    d.idle(2.5)
    # The bowling ball tool held 3.2 s: the overcharge reaches the safety limit
    x, y, pv = d.part_point("centre")
    d.stroke(3.2, hold_path((x, y)), TOOL_BOWLING, pick=pv)
    d.idle(2.0)
    for _ in range(5):  # five bowling balls in one second
        _sling(d, 2, v, "boop")
        d.idle(0.2)
    d.run_to(20.0)
    return {"desc": "20 s of absurd hits at the 400 m/s safety limit: props into Boop and the wall, Boop into a wall, an overcharge, five balls in a second"}


SESSIONS: dict[str, Callable[[Driver], dict[str, Any]]] = {
    "A": session_a,
    "B": session_b,
    "C": session_c,
    "D": session_d,
    "E": session_e,
}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", default="A,B,C,D")
    ap.add_argument("--preset", type=int, default=1)
    args = ap.parse_args()
    results = []
    for name in [s.strip().upper() for s in args.only.split(",") if s.strip()]:
        d = Driver(preset=args.preset, seed=1)
        meta = SESSIONS[name](d)
        meta["preset"] = args.preset
        res = d.save(name, meta)
        print(json.dumps(res), flush=True)
        results.append(res)
    return 0


if __name__ == "__main__":
    sys.exit(main())
