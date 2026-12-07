"""Shared-GPU citizen watchdog implementing the ``docs/AGENTS.md`` GPU protocol.

Rules enforced:
  1. **Refuse to start** if ``runs/BENCH_ACTIVE`` is present and fresher than
     ``bench_stale_seconds`` (300 s). Never creates a CUDA context or writes
     ``runs/TRAIN_ACTIVE`` when refused.
  2. **Heartbeat** ``runs/TRAIN_ACTIVE`` every ``train_refresh_seconds`` (30 s,
     strictly <= 60 s) while holding the GPU, and remove it on clean exit,
     exception, or yield.
  3. **Polite yield** when ``runs/TRAIN_YIELD`` appears, a fresh
     ``runs/BENCH_ACTIVE`` appears, or another GPU process (e.g. a desktop game)
     exceeds ``other_gpu_mem_limit_mib``:
       - save atomic checkpoint via ``on_before_yield``,
       - release GPU memory (caller moves model to CPU & calls empty_cache),
       - delete ``runs/TRAIN_ACTIVE``,
       - wait quietly on CPU until all yield conditions clear for
         ``required_clean_polls`` consecutive checks,
       - re-create ``runs/TRAIN_ACTIVE`` and resume via ``on_after_resume``.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
import threading
import time
from typing import Callable


class BenchActiveError(RuntimeError):
    """Raised when training refuses to start because a fresh BENCH_ACTIVE flag exists."""


class YieldRequestedError(RuntimeError):
    """Raised when a stage yields and ``policy.exit_on_yield`` is enabled to free 100% VRAM."""


@dataclass
class NeighborPolicy:
    runs_dir: Path
    bench_flag_name: str = "BENCH_ACTIVE"
    train_flag_name: str = "TRAIN_ACTIVE"
    yield_flag_name: str = "TRAIN_YIELD"
    bench_stale_seconds: float = 300.0
    train_refresh_seconds: float = 30.0
    check_every_steps: int = 5
    check_every_seconds: float = 5.0
    poll_interval_seconds: float = 15.0
    clean_poll_interval_seconds: float = 2.0
    required_clean_polls: int = 3
    other_gpu_mem_limit_mib: float = 4300.0
    idle_gpu_util_limit_pct: float = 35.0
    check_nvidia_smi: bool = True
    exit_on_yield: bool = False


def flag_is_fresh(path: Path, stale_seconds: float, *, now: float | None = None) -> bool:
    try:
        age = (time.time() if now is None else now) - path.stat().st_mtime
    except OSError:
        return False
    return age < stale_seconds


def query_gpu_memory_mib() -> tuple[float | None, float | None]:
    """Return ``(memory_used_mib, utilization_pct)`` from ``nvidia-smi``, or ``(None, None)``."""
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,utilization.gpu", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10, check=True,
        ).stdout.strip().splitlines()[0]
        used_s, util_s = (p.strip() for p in out.split(","))
        return float(used_s), float(util_s)
    except Exception:
        return None, None


class TrainFlag:
    """Context manager maintaining ``runs/TRAIN_ACTIVE`` with periodic refresh."""

    def __init__(self, path: Path, label: str = "plan_a", *, period: float = 30.0):
        self.path = Path(path)
        self.label = label
        self.period = float(period)
        self._active = False
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _write_locked(self) -> None:
        if self._active:
            stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(f"{stamp} pid {os.getpid()} {self.label}\n", encoding="utf-8", newline="\n")
            os.replace(tmp, self.path)
        else:
            self.path.unlink(missing_ok=True)

    def set(self, active: bool) -> None:
        with self._lock:
            if bool(active) != self._active:
                self._active = bool(active)
                self._write_locked()

    def refresh_now(self) -> None:
        with self._lock:
            if self._active:
                self._write_locked()

    def _loop(self) -> None:
        while not self._stop.wait(self.period):
            with self._lock:
                if self._active:
                    self._write_locked()

    def __enter__(self) -> "TrainFlag":
        self._stop.clear()
        with self._lock:
            self._active = True
            self._write_locked()
        self._thread = threading.Thread(target=self._loop, name="train-flag", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc) -> bool:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None
        with self._lock:
            self._active = False
            self._write_locked()
        return False


class GoodNeighborWatchdog:
    """Guards GPU startup and handles polite yield/resume during training or data gen."""

    def __init__(
        self,
        policy: NeighborPolicy,
        *,
        label: str = "plan_a",
        gpu_probe: Callable[[], tuple[float | None, float | None]] = query_gpu_memory_mib,
        self_mem_mib_fn: Callable[[], float] | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        log_fn: Callable[[str], None] = lambda msg: print(msg, flush=True),
    ):
        self.policy = policy
        self.flag = TrainFlag(
            policy.runs_dir / policy.train_flag_name,
            label=label,
            period=policy.train_refresh_seconds,
        )
        self.gpu_probe = gpu_probe
        self.self_mem_mib_fn = self_mem_mib_fn
        self.sleep_fn = sleep_fn
        self.log_fn = log_fn
        self.yield_count = 0
        self._last_check_time = 0.0
        self._pre_cuda_mib: float | None = None
        self._static_overhead_mib: float = 0.0
        self._probe_fail_streak: int = 0

    def note_pre_cuda_baseline(self) -> float | None:
        """Record total GPU memory before this process creates a CUDA context."""
        if not self.policy.check_nvidia_smi:
            return None
        total_mib, _util = self.gpu_probe()
        self._pre_cuda_mib = total_mib
        return total_mib

    def calibrate_self_overhead(self, *, max_overhead_mib: float = 1500.0) -> float:
        """Estimate static CUDA context + Warp buffer VRAM held outside PyTorch's allocator.

        Clamped to ``[0, max_overhead_mib]`` so a game starting during CUDA init
        cannot inflate our own-memory estimate and hide itself from detection.
        """
        if not self.policy.check_nvidia_smi or self._pre_cuda_mib is None:
            return self._static_overhead_mib
        total_mib, _util = self.gpu_probe()
        if total_mib is None:
            return self._static_overhead_mib
        dyn_mib = self.self_mem_mib_fn() if self.self_mem_mib_fn is not None else 0.0
        delta = total_mib - self._pre_cuda_mib - dyn_mib
        self._static_overhead_mib = max(0.0, min(float(delta), float(max_overhead_mib)))
        return self._static_overhead_mib

    def own_memory_mib(self, *, has_context: bool = True) -> float:
        if not has_context:
            return 0.0
        dyn = self.self_mem_mib_fn() if self.self_mem_mib_fn is not None else 0.0
        return max(0.0, float(dyn) + self._static_overhead_mib)

    def bench_active_reason(self, *, now: float | None = None) -> str | None:
        bench_file = self.policy.runs_dir / self.policy.bench_flag_name
        if flag_is_fresh(bench_file, self.policy.bench_stale_seconds, now=now):
            return f"fresh {self.policy.bench_flag_name} flag present"
        return None

    def assert_can_start(self, *, now: float | None = None) -> None:
        """Refuse to start if a fresh ``BENCH_ACTIVE`` flag exists."""
        reason = self.bench_active_reason(now=now)
        if reason is not None:
            raise BenchActiveError(f"Refusing to start training: {reason}")

    def yield_reason(self, *, now: float | None = None, is_idle: bool = False, has_context: bool = True) -> str | None:
        p = self.policy
        yield_file = p.runs_dir / p.yield_flag_name
        if yield_file.exists():
            return f"yield flag present ({p.yield_flag_name})"
        bench_reason = self.bench_active_reason(now=now)
        if bench_reason is not None:
            return bench_reason
        if p.check_nvidia_smi:
            total_mib, util = self.gpu_probe()
            if total_mib is None:
                self._probe_fail_streak += 1
                if is_idle or self._probe_fail_streak >= 3:
                    return "no GPU reading (nvidia-smi unavailable)"
                return None
            self._probe_fail_streak = 0
            own_mib = self.own_memory_mib(has_context=has_context)
            other_mib = max(0.0, total_mib - own_mib)
            if other_mib > p.other_gpu_mem_limit_mib:
                return f"other GPU process using ~{other_mib:.0f} MiB (> {p.other_gpu_mem_limit_mib:.0f} MiB)"
            if is_idle and util is not None and util > p.idle_gpu_util_limit_pct:
                return f"other GPU process active ({util:.0f}% util > {p.idle_gpu_util_limit_pct:.0f}%)"
        return None

    def wait_until_clear(
        self,
        *,
        has_context: bool = False,
        max_wait_polls: int | None = None,
        deadline_monotonic: float | None = None,
    ) -> bool:
        """Wait quietly on CPU until GPU flags and load are clear for ``required_clean_polls``.

        Returns ``True`` when clear, ``False`` if ``max_wait_polls`` or ``deadline_monotonic`` expired.
        """
        p = self.policy
        clean_sleep = min(p.clean_poll_interval_seconds, p.poll_interval_seconds)
        clean_streak = 0
        polls = 0
        while True:
            reason = self.yield_reason(is_idle=True, has_context=has_context)
            if reason is None:
                clean_streak += 1
                if clean_streak >= p.required_clean_polls:
                    return True
                sleep_s = clean_sleep
            else:
                if clean_streak > 0 or polls == 0 or polls % 6 == 0:
                    self.log_fn(f"[neighbor] waiting for quiet GPU before start: {reason}")
                clean_streak = 0
                sleep_s = p.poll_interval_seconds
            polls += 1
            if max_wait_polls is not None and polls >= max_wait_polls:
                return False
            if deadline_monotonic is not None and time.monotonic() >= deadline_monotonic:
                return False
            self.sleep_fn(sleep_s)

    def should_check(self, step: int) -> bool:
        now = time.monotonic()
        if step % max(self.policy.check_every_steps, 1) == 0:
            self._last_check_time = now
            return True
        if now - self._last_check_time >= self.policy.check_every_seconds:
            self._last_check_time = now
            return True
        return False

    def check_and_yield_if_needed(
        self,
        *,
        on_before_yield: Callable[[], None] | None = None,
        on_after_resume: Callable[[], None] | None = None,
        max_wait_polls: int | None = None,
    ) -> bool:
        """Yield GPU if needed, wait until clear for ``required_clean_polls``, then resume.

        If ``policy.exit_on_yield`` is True, runs ``on_before_yield``, clears
        ``TRAIN_ACTIVE``, and raises :class:`YieldRequestedError` so the process
        can exit and release 100% of CUDA VRAM to a game or benchmark.
        """
        reason = self.yield_reason(is_idle=False, has_context=True)
        if reason is None:
            return False

        self.yield_count += 1
        self.log_fn(f"[neighbor] yielding GPU (#{self.yield_count}): {reason}")
        if on_before_yield is not None:
            on_before_yield()
        self.flag.set(False)

        if self.policy.exit_on_yield:
            raise YieldRequestedError(reason)

        clean_sleep = min(self.policy.clean_poll_interval_seconds, self.policy.poll_interval_seconds)
        clean_streak = 0
        polls = 0
        while True:
            self.sleep_fn(clean_sleep if clean_streak > 0 else self.policy.poll_interval_seconds)
            polls += 1
            reason = self.yield_reason(is_idle=True, has_context=True)
            if reason is None:
                clean_streak += 1
                if clean_streak >= self.policy.required_clean_polls:
                    self.log_fn(f"[neighbor] GPU clear for {clean_streak} checks; reclaiming TRAIN_ACTIVE")
                    self.flag.set(True)
                    if on_after_resume is not None:
                        on_after_resume()
                    return True
            else:
                clean_streak = 0
                if polls % 6 == 0:
                    self.log_fn(f"[neighbor] still waiting: {reason}")
            if max_wait_polls is not None and polls >= max_wait_polls:
                return True
