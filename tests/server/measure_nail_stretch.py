"""Measure the nail's stretch and rip-out under a Hand yank (CPU stand-in).

The owner (2026-12-07): "for the rest of the tools in general defy the limits
the absurdity is the fun". For the Nail that is the stretch: how far a nailed
limb stretches before the nail gives up. ``nail_stretch_gain`` in
``server/limits.py`` sets it from the room's width. This script measures it.

Each run: Boop hangs from a nail in one hand. The Hand grabs the lowest foot
and drags it toward the far wall at a fixed hand speed. The run records, as
measured:

- ``ripped_s``: the time of the rip-out after the yank starts (None: no rip);
- ``cord_max_m``: the longest distance between the nail and the nailed skin
  point before the rip (the cord that the client draws);
- ``load_max``: the highest nail load (1.0 is the rip);
- NaN, and the inverted tets (below -5 % of rest volume) 3 s after the
  release, with the longest time one tet stayed inverted.

Usage:
    python tests/server/measure_nail_stretch.py                  # the gain of each room
    python tests/server/measure_nail_stretch.py --gains 1,4 --speeds 3,12 --rooms phone
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import server.toy_backend as toy_backend_mod  # noqa: E402
from measure_charged_throw import Rig, _nobusy  # noqa: E402
from server.backend import ButtonEdges, PickFrame, ValidatedInput  # noqa: E402
from server.limits import nail_rip_cord_m, nail_stretch_gain  # noqa: E402
from server.protocol import BTN_ACT, EV_TOOL  # noqa: E402
from server.toy_backend import _tet_signed_volumes  # noqa: E402

FAR = 0xFFFFFFFF
Z_RAY = 1.32
INVERTED_REL = -0.05


def _pick(tb: Any, frame: int) -> PickFrame:
    asset = tb._require_asset()
    return PickFrame(frame=frame, topo_epoch=tb._topo_epoch, surf_pos=tb._bodies[0].pos[asset.surf_vert_ids].copy(), props=[])


def _press(rig: Rig, seq: int, x: float, y: float, tool: int, pick: int, edges: ButtonEdges, buttons: int = BTN_ACT) -> None:
    rig.tb.apply_input(
        ValidatedInput(seq, seq * 16, (x, y, Z_RAY), (0.0, 0.0, -1.0), (0.0, 0.0, -1.0), 0.0, buttons, 0, tool, rig.frame, pick, 1),
        edges,
        _pick(rig.tb, rig.frame),
        allowed_tool=True,
    )


def yank(room: str, preset: int, hand_speed: float, gain: float | None, seconds: float = 3.0) -> dict[str, Any]:
    """Nail one hand, yank the opposite foot toward the far wall at ``hand_speed`` m/s.

    ``gain`` None: the room's own gain (``nail_stretch_gain`` of its width).
    """
    toy_backend_mod.nail_stretch_gain = nail_stretch_gain if gain is None else (lambda _w, g=float(gain): g)
    rig = Rig(room, preset=preset, hook=False)
    if gain is None:
        gain = nail_stretch_gain(float(rig.tb._room_max[0] - rig.tb._room_min[0]))
    tb = rig.tb
    asset = rig.asset
    rest_vols = _tet_signed_volumes(asset.tet_verts, asset.tets).astype(np.float64)
    rig.step(20)
    tb.apply_command("test_place", {"body": 0, "pos": [0.0, 0.55, 0.0], "vel": [0.0, 0.0, 0.0], "rest": True}, frame=rig.frame, busy_cb=_nobusy)
    spos = tb._bodies[0].pos[asset.surf_vert_ids]
    hand_v = int(np.argmax(spos[:, 0]))
    hp = spos[hand_v].copy()
    seq = 1
    _press(rig, seq, float(hp[0]), float(hp[1]), 2, hand_v, ButtonEdges(True, True, False, False))
    rig.step(1)
    seq += 1
    _press(rig, seq, float(hp[0]), float(hp[1]), 2, FAR, ButtonEdges(False, False, True, False), buttons=0)
    rig.step(30)
    if not tb._pins:
        return {"ok": False, "why": "no nail"}
    slot, pin = next(iter(tb._pins.items()))
    v0 = int(pin.tet_verts[0])
    spos = tb._bodies[0].pos[asset.surf_vert_ids]
    foot_v = int(np.argmin(spos[:, 1]))
    fp = spos[foot_v].copy()
    lo_x = float(tb._room_min[0]) + 0.05
    seq += 1
    _press(rig, seq, float(fp[0]), float(fp[1]), 0, foot_v, ButtonEdges(True, True, False, False))
    ripped_s: float | None = None
    cord_max = 0.0
    load_max = 0.0
    nan = False
    n = int(round(seconds * 60))
    tx, ty = float(fp[0]), float(fp[1])
    for k in range(1, n + 1):
        tx = max(lo_x, float(fp[0]) - hand_speed / 60.0 * k)
        ty = max(0.06, float(fp[1]) - 0.25 * hand_speed / 60.0 * k)
        seq += 1
        _press(rig, seq, tx, ty, 0, FAR, ButtonEdges(False, True, False, False))
        out = rig.step(1)
        b = tb._bodies[0]
        if not (np.isfinite(b.pos).all() and np.isfinite(b.vel).all()):
            nan = True
            break
        if slot in tb._pins:
            cord_max = max(cord_max, float(np.linalg.norm(b.pos[v0] - pin.target)))
            load_max = max(load_max, float(pin.load))
        if any(e.type == EV_TOOL and e.a == 2 and e.b == 1 for e in out.events):
            ripped_s = round(k / 60.0, 3)
            break
    seq += 1
    _press(rig, seq, tx, ty, 0, FAR, ButtonEdges(False, False, True, False), buttons=0)
    inv_run = np.zeros(len(rest_vols), dtype=np.int32)
    longest = 0
    inv_end = 0
    for _ in range(180):
        if nan:
            break
        rig.step(1)
        b = tb._bodies[0]
        if not np.isfinite(b.pos).all():
            nan = True
            break
        rel = _tet_signed_volumes(b.pos, asset.tets).astype(np.float64) / rest_vols
        m = rel < INVERTED_REL
        inv_run = np.where(m, inv_run + 1, 0).astype(np.int32)
        longest = max(longest, int(inv_run.max()))
        inv_end = int(m.sum())
    return {
        "ok": True,
        "room": room,
        "preset": preset,
        "hand_speed": hand_speed,
        "gain": gain,
        "ripped_s": ripped_s,
        "cord_max_m": round(cord_max, 3),
        "load_max": round(load_max, 3),
        "nan": nan,
        "inverted_end": inv_end,
        "inverted_longest_s": round(longest / 60.0, 3),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--rooms", default="phone,default")
    ap.add_argument("--presets", default="1,2")
    ap.add_argument("--speeds", default="1.5,3,6,12,30")
    ap.add_argument("--gains", default="room", help="'room' (the gain of each room) or numbers")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    rows = []
    gains: list[float | None] = [None] if args.gains == "room" else [float(g) for g in args.gains.split(",") if g]
    for gain in gains:
        for room in [r for r in args.rooms.split(",") if r]:
            for preset in [int(p) for p in args.presets.split(",") if p]:
                for sp in [float(s) for s in args.speeds.split(",") if s]:
                    res = yank(room, preset, sp, gain)
                    rows.append(res)
                    print(json.dumps(res), flush=True)
    report = {"rip_cord_m_formula": {str(r["gain"]): round(nail_rip_cord_m(float(r["gain"])), 3) for r in rows if r.get("ok")}, "rows": rows}
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
