"""Tool 3: the frame timer."""
import numpy as np
import pytest

from tools.frame_timer import FRAME_BUDGET_MS, FrameTimer


class FakeClock:
    """A clock that advances only when told, and a log of sync/clock calls."""

    def __init__(self):
        self.now = 100.0
        self.log = []

    def clock(self):
        self.log.append("clock")
        return self.now

    def sync(self):
        self.log.append("sync")


def timed(durations_ms, budget_ms=FRAME_BUDGET_MS):
    fake = FakeClock()
    timer = FrameTimer(budget_ms, sync=fake.sync, clock=fake.clock)
    for duration in durations_ms:
        with timer.frame():
            fake.now += duration / 1000.0
    return timer, fake


def test_sync_at_both_ends_before_each_clock_read():
    timer, fake = timed([5.0, 7.0])
    assert fake.log == ["sync", "clock", "sync", "clock"] * 2
    assert timer.frames_ms == pytest.approx([5.0, 7.0])


def test_percentiles_and_hitches():
    rng = np.random.default_rng(5)
    durations = rng.uniform(4.0, 9.0, 600)
    durations[[17, 250, 599]] = [16.8, 30.0, 16.6]     # two hitches, one near miss
    timer, _ = timed(durations)
    stats = timer.summary()
    assert stats["frames"] == 600
    assert stats["hitches"] == 2
    assert stats["hitches_per_600"] == pytest.approx(2.0)
    assert stats["sim_p99"] == pytest.approx(np.percentile(durations, 99))
    assert stats["p50_ms"] == pytest.approx(np.percentile(durations, 50))
    assert stats["p95_ms"] == pytest.approx(np.percentile(durations, 95))
    assert stats["max_ms"] == pytest.approx(30.0)
    assert stats["mean_ms"] == pytest.approx(durations.mean())
    assert stats["worst_frames"][:2] == [250, 17]


def test_skip_drops_warm_up_frames():
    timer, _ = timed([500.0, 400.0, 5.0, 5.0, 5.0, 5.0])
    assert timer.summary()["hitches"] == 2
    stats = timer.summary(skip=2)
    assert (stats["frames"], stats["hitches"], stats["max_ms"]) == (4, 0, pytest.approx(5.0))


def test_budget_is_configurable_and_empty_summary():
    timer, _ = timed([11.0, 9.0, 13.0], budget_ms=10.0)
    assert timer.summary()["hitches"] == 2
    assert FrameTimer(sync=lambda: None).summary() == {"frames": 0, "budget_ms": FRAME_BUDGET_MS, "hitches": 0}


def test_misuse_is_an_error():
    timer = FrameTimer(sync=lambda: None)
    with pytest.raises(RuntimeError):
        timer.end()
    timer.begin()
    with pytest.raises(RuntimeError):
        timer.begin()
    timer.end()
    timer.record(3.0)
    assert len(timer) == 2
    timer.reset()
    assert len(timer) == 0


def test_frame_is_recorded_when_the_body_raises():
    timer, fake = timed([])
    with pytest.raises(KeyError):
        with timer.frame():
            fake.now += 0.004
            raise KeyError("boom")
    assert timer.frames_ms == pytest.approx([4.0])


@pytest.mark.gpu
def test_default_sync_waits_for_the_gpu():
    """Queued GPU work must be inside the frame time. Without the synchronise
    at the end, the call returns long before the GPU has finished."""
    import time

    import torch

    x = torch.randn(3000, 3000, device="cuda")

    def work():
        y = x
        for _ in range(40):
            y = (y @ x) * 1e-3
        return y

    work()
    torch.cuda.synchronize()

    # Truth: the time with an explicit synchronise.
    start = time.perf_counter()
    work()
    torch.cuda.synchronize()
    truth_ms = (time.perf_counter() - start) * 1000.0

    # Launch only: the queue is not drained.
    start = time.perf_counter()
    work()
    launch_ms = (time.perf_counter() - start) * 1000.0
    torch.cuda.synchronize()

    timer = FrameTimer()
    with timer.frame():
        work()
    measured = timer.frames_ms[0]
    assert measured > 0.6 * truth_ms
    assert measured > 2.0 * launch_ms, (measured, launch_ms, truth_ms)


@pytest.mark.gpu
def test_stage_breakdown_uses_cuda_events():
    import torch

    x = torch.randn(3000, 3000, device="cuda")

    def heavy():
        y = x
        for _ in range(10):
            y = (y @ x) * 1e-3
        return y

    heavy() + 1.0                      # warm-up: library start-up is not a stage
    torch.cuda.synchronize()
    timer = FrameTimer()
    for _ in range(3):
        with timer.frame():
            with timer.stage("matmul"):
                y = heavy()
            with timer.stage("add"):
                y = y + 1.0
    stages = timer.stage_summary()
    assert stages["matmul"]["calls"] == 3 and stages["add"]["calls"] == 3
    assert stages["matmul"]["total_ms"] > 5.0 * stages["add"]["total_ms"] > 0.0
    # The stages are inside the frames, so their sum cannot exceed the frame time by much.
    assert stages["matmul"]["total_ms"] + stages["add"]["total_ms"] < 1.2 * timer.frames_ms.sum()
