"""Tests for the shared-GPU citizen protocol (BENCH_ACTIVE, TRAIN_ACTIVE, TRAIN_YIELD).

All tests operate exclusively inside pytest's ``tmp_path`` and NEVER touch the
repository's real ``runs/`` flag files.
"""
from __future__ import annotations

import os
import time

import pytest

from physics import paths as project_paths
from training.core.neighbor import (
    BenchActiveError,
    GoodNeighborWatchdog,
    NeighborPolicy,
    TrainFlag,
    YieldRequestedError,
)
from training.plan_a.run import EXIT_BENCH_ACTIVE, main as cli_main


def test_refuses_start_on_fresh_bench_active_and_allows_stale(tmp_path):
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    bench = runs_dir / "BENCH_ACTIVE"
    bench.write_text("2026-12-06T00:00:00Z pid 123 bench\n", encoding="utf-8")

    wd = GoodNeighborWatchdog(
        NeighborPolicy(runs_dir=runs_dir, bench_stale_seconds=300.0, check_nvidia_smi=False),
        log_fn=lambda _m: None,
    )
    with pytest.raises(BenchActiveError):
        wd.assert_can_start()
    # Must NOT have created TRAIN_ACTIVE when refused
    assert not (runs_dir / "TRAIN_ACTIVE").exists()

    # Age BENCH_ACTIVE beyond 300 s -> stale -> allowed to start!
    stale_time = time.time() - 600.0
    os.utime(bench, (stale_time, stale_time))
    wd.assert_can_start()


def test_train_flag_heartbeat_and_cleanup_on_exception(tmp_path):
    flag_path = tmp_path / "runs" / "TRAIN_ACTIVE"
    tf = TrainFlag(flag_path, label="unit-test", period=0.05)

    with pytest.raises(RuntimeError, match="boom"):
        with tf:
            assert flag_path.exists()
            t0 = flag_path.stat().st_mtime
            time.sleep(0.12)
            t1 = flag_path.stat().st_mtime
            assert t1 >= t0
            assert "unit-test" in flag_path.read_text(encoding="utf-8")
            raise RuntimeError("boom")

    assert not flag_path.exists()


def test_train_yield_handshake_saves_frees_removes_flag_and_resumes(tmp_path):
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    yield_file = runs_dir / "TRAIN_YIELD"
    train_flag = runs_dir / "TRAIN_ACTIVE"

    events: list[str] = []
    polls = {"count": 0}

    def fake_sleep(_sec: float) -> None:
        polls["count"] += 1
        # While TRAIN_YIELD exists, TRAIN_ACTIVE must stay absent!
        assert not train_flag.exists()
        if polls["count"] == 2:
            yield_file.unlink()
            events.append("yield_cleared")

    wd = GoodNeighborWatchdog(
        NeighborPolicy(
            runs_dir=runs_dir,
            poll_interval_seconds=0.0,
            required_clean_polls=2,
            check_nvidia_smi=False,
        ),
        sleep_fn=fake_sleep,
        log_fn=lambda _m: None,
    )

    with wd.flag:
        assert train_flag.exists()
        # No yield yet -> returns False immediately
        assert not wd.check_and_yield_if_needed()

        # Operator drops runs/TRAIN_YIELD
        yield_file.write_text("yield for benchmark\n", encoding="utf-8")
        did_yield = wd.check_and_yield_if_needed(
            on_before_yield=lambda: events.append("saved_and_freed"),
            on_after_resume=lambda: events.append("resumed"),
        )
        assert did_yield and wd.yield_count == 1
        assert train_flag.exists()
        assert events == ["saved_and_freed", "yield_cleared", "resumed"]

    assert not train_flag.exists()


def test_yields_when_other_gpu_process_exceeds_limit(tmp_path):
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    # Simulated game using 8,000 MiB for 2 polls, then exiting to 2,800 MiB desktop baseline
    readings = iter([(9500.0, 85.0), (8500.0, 80.0), (2800.0, 5.0), (2800.0, 4.0)])
    wd = GoodNeighborWatchdog(
        NeighborPolicy(
            runs_dir=runs_dir,
            poll_interval_seconds=0.0,
            required_clean_polls=2,
            other_gpu_mem_limit_mib=5500.0,
            check_nvidia_smi=True,
        ),
        gpu_probe=lambda: next(readings, (2800.0, 4.0)),
        self_mem_mib_fn=lambda: 1500.0,
        sleep_fn=lambda _s: None,
        log_fn=lambda _m: None,
    )
    with wd.flag:
        did_yield = wd.check_and_yield_if_needed()
        assert did_yield and wd.yield_count == 1
        assert (runs_dir / "TRAIN_ACTIVE").exists()


def test_cli_exits_12_on_fresh_bench_active(tmp_path, monkeypatch):
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    (runs_dir / "BENCH_ACTIVE").write_text("fresh\n", encoding="utf-8")
    monkeypatch.setattr(project_paths, "runs_dir", lambda: runs_dir)

    cfg_path = project_paths.repo_root() / "training" / "configs" / "plan_a_fast.yaml"
    rc = cli_main(["--config", str(cfg_path), "--mode", "train", "--device", "cpu"])
    assert rc == EXIT_BENCH_ACTIVE
    assert not (runs_dir / "TRAIN_ACTIVE").exists()


def test_game_detection_own_memory_calibration_and_cap(tmp_path):
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    # Pre-CUDA desktop = 3,000 MiB; post-CUDA init total = 4,200 MiB with 500 MiB PyTorch reserved -> 700 MiB static overhead
    probe_vals = iter([
        (3000.0, 8.0),   # note_pre_cuda_baseline
        (4200.0, 10.0),  # calibrate_self_overhead -> 4200 - 3000 - 500 = 700 MiB
        (4500.0, 90.0),  # training active: own = 500 + 700 = 1200 -> other = 3300 <= 4300 -> OK
        (5800.0, 95.0),  # game launches: own = 1200 -> other = 4600 > 4300 -> YIELD
    ])
    wd = GoodNeighborWatchdog(
        NeighborPolicy(runs_dir=runs_dir, other_gpu_mem_limit_mib=4300.0, check_nvidia_smi=True),
        gpu_probe=lambda: next(probe_vals),
        self_mem_mib_fn=lambda: 500.0,
        sleep_fn=lambda _s: None,
        log_fn=lambda _m: None,
    )
    assert wd.note_pre_cuda_baseline() == 3000.0
    assert wd.calibrate_self_overhead(max_overhead_mib=1500.0) == pytest.approx(700.0)
    assert wd.own_memory_mib(has_context=True) == pytest.approx(1200.0)
    assert wd.yield_reason(is_idle=False) is None
    reason = wd.yield_reason(is_idle=False)
    assert reason is not None and "4600 MiB" in reason

    # Cap check: if a game starts during CUDA init (+6,000 MiB jump), static overhead is clamped to 1,500 MiB
    probe_spoof = iter([(3000.0, 5.0), (9500.0, 80.0)])
    wd2 = GoodNeighborWatchdog(
        NeighborPolicy(runs_dir=runs_dir, other_gpu_mem_limit_mib=4300.0, check_nvidia_smi=True),
        gpu_probe=lambda: next(probe_spoof),
        self_mem_mib_fn=lambda: 500.0,
        log_fn=lambda _m: None,
    )
    wd2.note_pre_cuda_baseline()
    assert wd2.calibrate_self_overhead(max_overhead_mib=1500.0) == pytest.approx(1500.0)


def test_idle_utilization_and_sensor_failure_prevent_premature_resume(tmp_path):
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    # 1) Initial active check triggers yield (8,200 - 1,200 = 7,000 > 4,300)
    # 2) While yielded (idle): game VRAM dips to 3,600 MiB but GPU util is still 65% -> stay yielded
    # 3) Sensor temporarily fails (None, None) -> stay yielded
    # 4) Two clean readings, then one brief 42% spike -> resets streak
    # 5) Three consecutive clean readings (2,900 MiB, <=8% util) -> auto-resumes!
    readings = iter([
        (8200.0, 90.0),
        (3600.0, 65.0),
        (None, None),
        (2900.0, 6.0),
        (2900.0, 7.0),
        (2900.0, 42.0),
        (2900.0, 5.0),
        (2900.0, 6.0),
        (2900.0, 4.0),
    ])
    sleep_calls = {"n": 0}

    def fake_sleep(_s: float) -> None:
        sleep_calls["n"] += 1
        assert not (runs_dir / "TRAIN_ACTIVE").exists()

    wd = GoodNeighborWatchdog(
        NeighborPolicy(
            runs_dir=runs_dir,
            poll_interval_seconds=0.0,
            clean_poll_interval_seconds=0.0,
            required_clean_polls=3,
            other_gpu_mem_limit_mib=4300.0,
            idle_gpu_util_limit_pct=35.0,
            check_nvidia_smi=True,
        ),
        gpu_probe=lambda: next(readings),
        self_mem_mib_fn=lambda: 1200.0,
        sleep_fn=fake_sleep,
        log_fn=lambda _m: None,
    )
    resumed = {"flag": False}
    with wd.flag:
        assert wd.check_and_yield_if_needed(on_after_resume=lambda: resumed.__setitem__("flag", True))
        assert wd.yield_count == 1
        assert resumed["flag"]
        assert sleep_calls["n"] == 8  # waited through all 5 dirty/spike/sensor-fail polls + 3 clean polls
        assert (runs_dir / "TRAIN_ACTIVE").exists()


def test_pre_start_wait_until_clear_and_exit_on_yield(tmp_path):
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    # Pre-start: game running (5,500 MiB, 80% util), then low VRAM / high util (3,200, 50%), then 3 clean polls
    readings = iter([
        (5500.0, 80.0),
        (3200.0, 50.0),
        (2800.0, 10.0),
        (2800.0, 8.0),
        (2800.0, 5.0),
    ])
    wd = GoodNeighborWatchdog(
        NeighborPolicy(
            runs_dir=runs_dir,
            poll_interval_seconds=0.0,
            clean_poll_interval_seconds=0.0,
            required_clean_polls=3,
            other_gpu_mem_limit_mib=4300.0,
            idle_gpu_util_limit_pct=35.0,
            check_nvidia_smi=True,
            exit_on_yield=True,
        ),
        gpu_probe=lambda: next(readings, (7000.0, 90.0)),
        sleep_fn=lambda _s: None,
        log_fn=lambda _m: None,
    )
    assert wd.wait_until_clear(has_context=False) is True

    # Now enter active training with exit_on_yield=True -> next reading (7000, 90) triggers save, removes flag, raises
    saved = {"ok": False}
    with pytest.raises(YieldRequestedError, match="7000 MiB"):
        with wd.flag:
            assert (runs_dir / "TRAIN_ACTIVE").exists()
            wd.check_and_yield_if_needed(on_before_yield=lambda: saved.__setitem__("ok", True))
    assert saved["ok"]
    assert not (runs_dir / "TRAIN_ACTIVE").exists()
