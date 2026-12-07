"""Keep the GPU at its full clock between two frames of play.

The game steps one frame every 16.67 ms and a frame takes 5 to 9 ms. In the
free time the GPU has no work, and a GPU with no work lowers its clock: the
next frame then costs up to 40% more, and the first hard frame after a rest
can miss the frame budget (docs/M1_RESULTS.md, section 1). ``KeepWarm`` runs
small pieces of GPU work in that free time, from a thread of its own, and
stops at once when a frame starts.

    warm = KeepWarm()
    ...
    with warm.frame():          # the solver works: the thread waits
        sim.step(5)
    ...
    warm.close()

Rules:

* The thread works only while frames arrive. After ``idle_after`` seconds
  with no frame it stops by itself, so a paused game or a server with no
  player does not heat the GPU. ``frame()`` says how long the pause was
  (``last_gap``): after a pause the caller can run ``burst`` first.
* One piece of work is short (about 0.1 ms), so a frame that starts waits
  for at most one piece.
* The work is on the default stream of PyTorch. The solver's graph replays on
  its own stream. The two never run at the same time: the thread checks the
  flag before every piece.

Host-only parts (the flag logic) are tested without a GPU with ``work=``.
"""
from __future__ import annotations

import threading
import time
from contextlib import contextmanager

__all__ = ["KeepWarm"]

PIECE_ELEMENTS = 1 << 18        # the work between two frames: light, it only holds the clock
BURST_ELEMENTS = 1 << 23        # the work after a pause: heavy, it brings the clock up


def _gpu_piece(elements: int = PIECE_ELEMENTS):
    """One piece of GPU work: two passes over a buffer, then wait for it."""
    import torch

    buffer = torch.zeros(int(elements), dtype=torch.float32, device="cuda")

    def piece():
        buffer.add_(1.0)
        buffer.mul_(0.5)
        torch.cuda.synchronize()

    return piece


class KeepWarm:
    def __init__(self, *, idle_after: float = 0.5, work=None, enabled: bool = True,
                 piece_elements: int = PIECE_ELEMENTS, burst_elements: int = BURST_ELEMENTS, burst_work=None):
        self.idle_after = float(idle_after)
        self.enabled = bool(enabled)
        self.last_gap = 0.0                 # seconds from the end of the frame before to the start of this one
        self.pieces = 0                     # pieces of work done (a read-out for tests and telemetry)
        self._work = work
        self._burst_work = burst_work if burst_work is not None else work
        self._piece_elements = int(piece_elements)
        self._burst_elements = int(burst_elements)
        self._free = threading.Event()      # set: the GPU is free for the thread
        self._stop = threading.Event()
        self._last_frame_end = None
        self._thread = None
        if self.enabled:
            self._thread = threading.Thread(target=self._run, name="keep-warm", daemon=True)
            self._thread.start()

    def _run(self):
        work = self._work
        while not self._stop.is_set():
            if not self._free.wait(0.25):
                continue
            last = self._last_frame_end
            if last is None or time.perf_counter() - last > self.idle_after:
                self._free.clear()          # no frame for a while: rest until the next one
                continue
            if work is None:
                work = self._work = _gpu_piece(self._piece_elements)
            work()
            self.pieces += 1

    @contextmanager
    def frame(self):
        """Around the GPU work of one frame: the thread waits meanwhile."""
        now = time.perf_counter()
        self.last_gap = 0.0 if self._last_frame_end is None else now - self._last_frame_end
        self._free.clear()
        try:
            yield self
        finally:
            self._last_frame_end = time.perf_counter()
            if self.enabled:
                self._free.set()

    def burst(self, seconds: float) -> int:
        """Heavy GPU work for ``seconds``, in this thread: brings a rested GPU
        back to its full clock before a frame. Returns the number of pieces."""
        if not self.enabled or seconds <= 0.0:
            return 0
        if self._burst_work is None:
            self._burst_work = _gpu_piece(self._burst_elements)
        self._free.clear()
        end = time.perf_counter() + seconds
        done = 0
        while time.perf_counter() < end:
            self._burst_work()
            done += 1
        return done

    def close(self):
        self._stop.set()
        self._free.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
