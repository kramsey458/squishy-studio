"""Free-mode memory soak test for ServerCore + ToyBackend + OutboundMailbox.

Can be run either:
- Directly for a full 10-minute soak (when ``runs/BENCH_ACTIVE`` is absent/stale):
    ``python tests/server/test_soak.py --seconds 600``
- Via pytest (runs a fast 2-second smoke soak by default, or ``SQUISHY_SOAK_SECONDS``
  when set; automatically skips if ``runs/BENCH_ACTIVE`` is fresh < 5 min).

Continuously checks ``runs/BENCH_ACTIVE`` every 5 seconds and aborts cleanly
if another benchmark starts, never competing for CPU during timed GPU runs.
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import sys
import time
import tracemalloc
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.core import ServerConfig, ServerCore
from server.protocol import (
    BTN_ACT,
    CommandMsg,
    InputMsg,
    pack_command,
    pack_input,
)
from server.runtime import OutboundMailbox
from server.toy_backend import ToyBackend

BENCH_FLAG = REPO_ROOT / "runs" / "BENCH_ACTIVE"


def bench_flag_is_fresh() -> tuple[bool, float]:
    if not BENCH_FLAG.exists():
        return False, 0.0
    age = time.time() - BENCH_FLAG.stat().st_mtime
    return age < 300.0, age


def _rss_mb() -> float | None:
    try:
        import psutil  # type: ignore[import-not-found]

        return psutil.Process(os.getpid()).memory_info().rss / (1024.0 * 1024.0)
    except Exception:
        return None


def run_free_soak(seconds: float, *, encoding: str = "f32") -> dict[str, object]:
    fresh, age = bench_flag_is_fresh()
    if fresh:
        raise RuntimeError(f"runs/BENCH_ACTIVE is fresh ({age:.0f}s old); refusing to run soak")

    backend = ToyBackend(repo_root=REPO_ROOT, seed=101)
    cfg = ServerConfig(
        pace="free",
        test_commands=True,
        seed=101,
        position_encoding=encoding,
        pid_file=None,
        sessions_dir=None,
        log_file=None,
    )
    core = ServerCore(backend, cfg)
    core.initialize()
    core.on_client_connect()
    core.handle(pack_command(CommandMsg(1, {"cmd": "set_sandbox", "on": True})))
    core.step_tick()

    mailbox = OutboundMailbox(max_reliable=2048)
    rng = np.random.default_rng(101)
    seq = 2

    # Start tracemalloc before warmup so ring buffers are included in baseline
    tracemalloc.start()

    # Warm up ring buffers (pick_history=16, healthy_ring=16, frame_ms_window=300)
    for _ in range(320):
        bundle = core.step_tick_bundle()
        mailbox.push_tick(bundle.reliable_frames, bundle.snapshot)
        rel, snap, _ = mailbox.drain_batch()
        if snap is not None:
            _ = core.encode_snapshot(snap)
    gc.collect()

    base_py_cur, _ = tracemalloc.get_traced_memory()
    base_rss = _rss_mb()

    t_start = time.monotonic()
    last_check = t_start
    ticks = 0
    aborted_for_bench = False
    rss_samples: list[float] = []
    py_samples_kb: list[float] = []

    try:
        while True:
            now = time.monotonic()
            elapsed = now - t_start
            if elapsed >= seconds:
                break

            if now - last_check >= 5.0:
                last_check = now
                fresh_now, _ = bench_flag_is_fresh()
                if fresh_now:
                    aborted_for_bench = True
                    break
                cur_py, _ = tracemalloc.get_traced_memory()
                py_samples_kb.append(cur_py / 1024.0)
                cur_rss = _rss_mb()
                if cur_rss is not None:
                    rss_samples.append(cur_rss)

            # Inject periodic realistic play actions (poke, prop spawn/clear, preset, grab)
            phase = ticks % 300
            if phase == 10:
                seq += 1
                core.handle(
                    pack_input(
                        InputMsg(
                            seq=seq,
                            client_ms=ticks * 16,
                            ray_origin=(0.0, 0.35, 1.2),
                            ray_dir=(float(rng.uniform(-0.15, 0.15)), -0.08, -1.0),
                            cam_forward=(0.0, -0.08, -1.0),
                            depth_offset=0.0,
                            buttons=BTN_ACT,
                            modifiers=0,
                            tool=1,
                            view_frame=core.frame,
                            pick_vertex=int(rng.integers(0, 1528)),
                            pick_epoch=1,
                        )
                    )
                )
            elif phase == 12:
                seq += 1
                core.handle(
                    pack_input(
                        InputMsg(
                            seq=seq,
                            client_ms=ticks * 16,
                            ray_origin=(0.0, 0.35, 1.2),
                            ray_dir=(0.0, -0.08, -1.0),
                            cam_forward=(0.0, -0.08, -1.0),
                            depth_offset=0.0,
                            buttons=0,
                            modifiers=0,
                            tool=1,
                            view_frame=core.frame,
                        )
                    )
                )
            elif phase == 60:
                seq += 1
                core.handle(
                    pack_command(
                        CommandMsg(
                            seq,
                            {
                                "cmd": "test_spawn",
                                "kind": int(rng.integers(0, 3)),
                                "pos": [float(rng.uniform(-0.4, 0.4)), 0.5, 0.0],
                                "vel": [float(rng.uniform(-1.0, 1.0)), 0.0, 0.0],
                            },
                        )
                    )
                )
            elif phase == 180:
                seq += 1
                core.handle(pack_command(CommandMsg(seq, {"cmd": "set_preset", "preset": int(rng.integers(0, 4))})))
            elif phase == 290:
                seq += 1
                core.handle(pack_command(CommandMsg(seq, {"cmd": "clear_props"})))

            bundle = core.step_tick_bundle()
            mailbox.push_tick(bundle.reliable_frames, bundle.snapshot)
            # Drain every 2nd tick to exercise 1-slot snapshot dropping + event merging too
            if (ticks & 1) == 1:
                _rel, snap, _ovf = mailbox.drain_batch()
                if snap is not None:
                    _ = core.encode_snapshot(snap)
            ticks += 1
    finally:
        gc.collect()
        end_py_cur, peak_py = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        end_rss = _rss_mb()
        core.shutdown()

    elapsed_total = time.monotonic() - t_start
    py_growth_kb = (end_py_cur - base_py_cur) / 1024.0
    rss_growth_pct = (
        ((end_rss - base_rss) / base_rss) * 100.0
        if (base_rss is not None and end_rss is not None and base_rss > 0)
        else None
    )
    return {
        "elapsed_s": round(elapsed_total, 2),
        "ticks": ticks,
        "ticks_per_sec": round(ticks / max(1e-6, elapsed_total), 1),
        "dropped_snapshots": mailbox.dropped_snapshots,
        "aborted_for_bench": aborted_for_bench,
        "py_base_kb": round(base_py_cur / 1024.0, 1),
        "py_end_kb": round(end_py_cur / 1024.0, 1),
        "py_growth_kb": round(py_growth_kb, 1),
        "py_peak_kb": round(peak_py / 1024.0, 1),
        "rss_base_mb": round(base_rss, 2) if base_rss is not None else None,
        "rss_end_mb": round(end_rss, 2) if end_rss is not None else None,
        "rss_growth_pct": round(rss_growth_pct, 2) if rss_growth_pct is not None else None,
    }


def test_free_mode_memory_soak() -> None:
    fresh, age = bench_flag_is_fresh()
    if fresh:
        pytest.skip(f"runs/BENCH_ACTIVE is fresh ({age:.0f}s old)")
    duration = float(os.environ.get("SQUISHY_SOAK_SECONDS", "2.0"))
    rep = run_free_soak(duration)
    assert not rep["aborted_for_bench"]
    assert int(rep["ticks"]) >= 50
    # Zero unbounded Python heap growth (allow small GC/buffer headroom < 2 MiB)
    assert float(rep["py_growth_kb"]) < 2048.0, f"Memory grew by {rep['py_growth_kb']} KiB: {rep}"
    if rep["rss_growth_pct"] is not None:
        assert float(rep["rss_growth_pct"]) < 5.0, f"RSS grew by {rep['rss_growth_pct']}%: {rep}"


def main() -> int:
    ap = argparse.ArgumentParser(description="Free-mode memory soak test for Squishy Studio server")
    ap.add_argument("--seconds", type=float, default=600.0)
    ap.add_argument("--encoding", choices=("f32", "u16"), default="f32")
    ap.add_argument("--out", type=str, default="")
    args = ap.parse_args()

    rep = run_free_soak(args.seconds, encoding=args.encoding)
    text = json.dumps(rep, indent=2)
    print(text, flush=True)
    if args.out:
        p = Path(args.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text + "\n", encoding="utf-8")
    if rep["aborted_for_bench"]:
        return 2
    if float(rep["py_growth_kb"]) >= 2048.0:
        return 1
    if rep["rss_growth_pct"] is not None and float(rep["rss_growth_pct"]) >= 5.0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
