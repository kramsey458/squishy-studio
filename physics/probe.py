"""Counts the host-side events of the vendored solver, without changing it.

A frame-time spike has one of a few causes (section 12 item 4): a contact
buffer that grew (a new ``GridQuery`` and its captured graph), a recapture of
the iteration graph, a fall-back from the resident graph to the host loop, or
plain extra work (a refresh storm, a stretched primitive). The first three are
host events. ``SolverProbe`` wraps the three entry points at class level and
records each call with the frame it happened in and its wall time.

    with SolverProbe() as probe:
        probe.frame = 1
        sim.step(5)
        probe.events        # [{"kind": "graph_capture", "frame": 1, "ms": 61.2}, ...]

The wrappers do nothing on the fast path: a resident step calls
``run_resident_batch`` once and the wrapper only looks at its return value.
"""
from __future__ import annotations

import time

import torch

from . import paths  # noqa: F401  (puts third_party/nedo on sys.path)

from nedo.collision.hash import GridQuery  # noqa: E402
from nedo.solver.graph import IterationGraph  # noqa: E402
from nedo.solver.solver import Solver  # noqa: E402

__all__ = ["SolverProbe", "EVENT_KINDS"]

EVENT_KINDS = ("graph_capture", "grid_query_build", "overflow_fallback", "host_detect")


class SolverProbe:
    """Records graph captures, contact-grid rebuilds, overflow fall-backs and
    host detections of every solver in this process while it is installed."""

    _active = None

    def __init__(self, *, time_events: bool = True):
        self.events: list[dict] = []
        self.frame = 0
        self.time_events = bool(time_events)
        self._saved = {}

    # ----- recording -------------------------------------------------------

    def _record(self, kind: str, ms: float | None = None, **extra):
        self.events.append({"kind": kind, "frame": int(self.frame), "ms": None if ms is None else float(ms), **extra})

    def count(self, kind: str | None = None, *, first_frame: int = 0) -> int:
        return sum(1 for e in self.events if (kind is None or e["kind"] == kind) and e["frame"] >= first_frame)

    def by_frame(self, *, first_frame: int = 0) -> dict:
        frames = {}
        for event in self.events:
            if event["frame"] >= first_frame:
                frames.setdefault(event["frame"], []).append(event)
        return frames

    def summary(self, *, first_frame: int = 0) -> dict:
        """Counts and total milliseconds per kind, from ``first_frame`` on."""
        result = {}
        for kind in EVENT_KINDS:
            events = [e for e in self.events if e["kind"] == kind and e["frame"] >= first_frame]
            timed = [e["ms"] for e in events if e["ms"] is not None]
            result[kind] = {"count": len(events), "total_ms": float(sum(timed)) if timed else None,
                            "max_ms": float(max(timed)) if timed else None,
                            "frames": sorted({e["frame"] for e in events})[:50]}
        return result

    def clear(self):
        self.events.clear()

    # ----- install ---------------------------------------------------------

    def _timed(self, kind, original, extra=None):
        probe = self

        def wrapper(obj, *args, **kwargs):
            if probe.time_events:
                torch.cuda.synchronize()
            started = time.perf_counter()
            try:
                return original(obj, *args, **kwargs)
            finally:
                if probe.time_events:
                    torch.cuda.synchronize()
                probe._record(kind, (time.perf_counter() - started) * 1000.0, **(extra(obj) if extra else {}))

        return wrapper

    def install(self):
        if SolverProbe._active is not None:
            raise RuntimeError("a SolverProbe is already installed")
        probe = self
        self._saved = {"graph": IterationGraph.__init__, "query": GridQuery.__init__,
                       "batch": IterationGraph.run_resident_batch, "detect": Solver.detect}

        IterationGraph.__init__ = self._timed(
            "graph_capture", self._saved["graph"],
            lambda graph: {"pair_capacity": [len(graph.pairs.vertex_ids), len(graph.pairs.edge_a)]}
            if hasattr(graph, "pairs") else {})
        GridQuery.__init__ = self._timed(
            "grid_query_build", self._saved["query"],
            lambda query: {"row_capacity": list(query.capacities), "captured": query.graph is not None}
            if hasattr(query, "capacities") else {})

        original_batch = self._saved["batch"]

        def run_resident_batch(graph, controls, **kwargs):
            overflowed = original_batch(graph, controls, **kwargs)
            if overflowed:
                status = list(graph.last_status)
                probe._record("overflow_fallback", None, status=status, steps=len(controls))
            return overflowed

        IterationGraph.run_resident_batch = run_resident_batch

        original_detect = self._saved["detect"]

        def detect(solver, reference):
            probe._record("host_detect", None)
            return original_detect(solver, reference)

        Solver.detect = detect
        SolverProbe._active = self
        return self

    def uninstall(self):
        if SolverProbe._active is not self:
            return
        IterationGraph.__init__ = self._saved["graph"]
        GridQuery.__init__ = self._saved["query"]
        IterationGraph.run_resident_batch = self._saved["batch"]
        Solver.detect = self._saved["detect"]
        SolverProbe._active = None

    def __enter__(self):
        return self.install()

    def __exit__(self, *exc):
        self.uninstall()
        return False
