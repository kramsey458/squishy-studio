"""Tool 3: wall time of one full 60 Hz frame.

The frame time is wall time between two ``torch.cuda.synchronize()`` calls:
one before the frame starts and one after it ends. It therefore includes
Python, the solver, MuJoCo, coupling and readback, and it cannot be fooled by
work that is still queued on the GPU.

    timer = FrameTimer()
    for _ in range(600):
        with timer.frame():
            sim.advance_frame()
    stats = timer.summary()      # stats["sim_p99"], stats["hitches"], ...

``sim_p99`` is the 99th percentile of frame wall time in milliseconds
(section 10). A *hitch* is a frame longer than the frame budget (16.67 ms).

Per-stage breakdown (``timer.stage("detect")``) uses CUDA events. It is for
profiling only and adds no synchronisation until ``summary`` reads it.
"""
from __future__ import annotations

from contextlib import contextmanager
import time

import numpy as np

__all__ = ["FrameTimer", "FRAME_BUDGET_MS"]

FRAME_BUDGET_MS = 1000.0 / 60.0


def _cuda_sync():
    import torch

    if torch.cuda.is_available():
        torch.cuda.synchronize()


class FrameTimer:
    """Collects frame wall times and reports percentiles and hitches.

    budget_ms: a frame longer than this is a hitch.
    sync: called at both ends of a frame. Default: ``torch.cuda.synchronize``.
    clock: returns seconds. Default: ``time.perf_counter``.
    """

    def __init__(self, budget_ms: float = FRAME_BUDGET_MS, *, sync=None, clock=None):
        self.budget_ms = float(budget_ms)
        self._sync = _cuda_sync if sync is None else sync
        self._clock = time.perf_counter if clock is None else clock
        self._frames_ms: list[float] = []
        self._start = None
        self._stage_events: dict[str, list] = {}

    # ----- frames ----------------------------------------------------------

    def begin(self):
        if self._start is not None:
            raise RuntimeError("frame already started")
        self._sync()
        self._start = self._clock()

    def end(self) -> float:
        if self._start is None:
            raise RuntimeError("no frame started")
        self._sync()
        elapsed_ms = (self._clock() - self._start) * 1000.0
        self._start = None
        self._frames_ms.append(elapsed_ms)
        return elapsed_ms

    @contextmanager
    def frame(self):
        self.begin()
        try:
            yield self
        finally:
            self.end()

    def record(self, elapsed_ms: float):
        """Add a frame time measured elsewhere (milliseconds)."""
        self._frames_ms.append(float(elapsed_ms))

    def reset(self):
        self._frames_ms.clear()
        self._stage_events.clear()
        self._start = None

    @property
    def frames_ms(self) -> np.ndarray:
        return np.asarray(self._frames_ms, dtype=np.float64)

    def __len__(self) -> int:
        return len(self._frames_ms)

    # ----- stages (profiling only) ----------------------------------------

    @contextmanager
    def stage(self, name: str):
        """Time a GPU stage with CUDA events on the current stream."""
        import torch

        start = torch.cuda.Event(enable_timing=True)
        stop = torch.cuda.Event(enable_timing=True)
        start.record()
        try:
            yield
        finally:
            stop.record()
            self._stage_events.setdefault(name, []).append((start, stop))

    def stage_summary(self) -> dict:
        """Mean and total milliseconds per stage. Synchronises the device."""
        if not self._stage_events:
            return {}
        self._sync()
        result = {}
        for name, events in self._stage_events.items():
            times = np.array([start.elapsed_time(stop) for start, stop in events])
            result[name] = {"calls": int(len(times)), "mean_ms": float(times.mean()),
                            "total_ms": float(times.sum()), "max_ms": float(times.max())}
        return result

    # ----- report ----------------------------------------------------------

    def summary(self, *, skip: int = 0) -> dict:
        """Statistics over the recorded frames, after dropping the first ``skip``
        (warm-up) frames. Times are milliseconds."""
        frames = self.frames_ms[skip:]
        if not len(frames):
            return {"frames": 0, "budget_ms": self.budget_ms, "hitches": 0}
        hitches = int((frames > self.budget_ms).sum())
        worst = np.argsort(frames)[::-1][:3]
        return {
            "frames": int(len(frames)),
            "budget_ms": self.budget_ms,
            "mean_ms": float(frames.mean()),
            "p50_ms": float(np.percentile(frames, 50)),
            "p95_ms": float(np.percentile(frames, 95)),
            "sim_p99": float(np.percentile(frames, 99)),
            "max_ms": float(frames.max()),
            "min_ms": float(frames.min()),
            "hitches": hitches,
            "hitches_per_600": float(hitches * 600.0 / len(frames)),
            "worst_frames": [int(i) + skip for i in worst],
            "worst_ms": [float(frames[i]) for i in worst],
        }
