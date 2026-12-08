"""CPU tests for the overnight training ladder (training/night.py) and Night 1 configs.

All tests run on a single CPU thread with zero CUDA, touching only pytest's
``tmp_path`` and never real ``runs/`` flags or ``.local/`` outputs.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest
import torch
import yaml

from physics import paths as project_paths
from training.core.config import PlanAConfig
from training.core.neighbor import GoodNeighborWatchdog, NeighborPolicy
from training.night import (
    LadderConfig,
    NightLadderRunner,
    StageExecResult,
    StageSpec,
    extract_stage_error,
    main as night_cli_main,
)
from training.plan_a.dataset import BoopStateBank, BoopStateBankWriter, split_train_val_indices
from training.plan_a.run import EXIT_YIELDED, compute_rest_diag_stiffness, make_cauchy_wakeup_fn


def _write_mini_plan_cfg(path: Path, name: str, out_dir: Path, ds_dir: Path) -> Path:
    data = {
        "experiment_name": name,
        "variant": "a0",
        "seed": 42,
        "device": "cpu",
        "paths": {
            "base_checkpoint": "third_party/nedo/checkpoints/2026-12-05.pt",
            "dataset_dir": str(ds_dir),
            "output_dir": str(out_dir),
        },
        "materials": {
            "jelly": {"young_modulus": 25000.0, "poisson_ratio": 0.4, "density": 1000.0, "sample_weight": 0.25},
            "dough": {"young_modulus": 400000.0, "poisson_ratio": 0.4, "density": 1000.0, "sample_weight": 0.75},
        },
    }
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def _make_clean_watchdog(runs_dir: Path) -> GoodNeighborWatchdog:
    return GoodNeighborWatchdog(
        NeighborPolicy(
            runs_dir=runs_dir,
            poll_interval_seconds=0.0,
            clean_poll_interval_seconds=0.0,
            required_clean_polls=1,
            check_nvidia_smi=False,
        ),
        sleep_fn=lambda _s: None,
        log_fn=lambda _m: None,
    )


def test_night_1_yaml_and_all_stage_configs_dry_run(capsys):
    repo_root = project_paths.repo_root()
    ladder_path = repo_root / "training" / "configs" / "night_1.yaml"
    ladder = LadderConfig.from_yaml(ladder_path)

    assert ladder.name == "night_1"
    assert ladder.summary_dir == ".local/training/night_1"
    assert ladder.stop_by_local == "07:00"
    assert ladder.stages[0].id == "stage1_plan_a_fast"
    assert ladder.stages[0].config == "training/configs/plan_a_fast.yaml"
    assert len(ladder.stages) >= 5
    total_min = sum(s.time_budget_minutes for s in ladder.stages)
    assert 180.0 <= total_min <= 540.0

    # Every referenced stage config loads cleanly and enforces the shared-GPU rules
    for spec in ladder.stages:
        cfg = PlanAConfig.from_yaml(repo_root / spec.config)
        assert cfg.model.width == 96 and cfg.model.depth == 1
        assert cfg.neighbor.train_refresh_seconds <= 60.0
        assert cfg.neighbor.other_gpu_mem_limit_mib == pytest.approx(6000.0)
        assert cfg.neighbor.idle_gpu_util_limit_pct == pytest.approx(35.0)
        assert cfg.neighbor.required_clean_polls >= 3

    rc = night_cli_main(["--ladder", str(ladder_path), "--dry-run"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "NIGHT DRY-RUN OK" in out and "stage1_plan_a_fast" in out


def test_ladder_stage_order_and_summary_written_after_each_stage(tmp_path):
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    summary_dir = tmp_path / "summary"

    cfg1 = _write_mini_plan_cfg(tmp_path / "c1.yaml", "s1", tmp_path / "out1", tmp_path / "ds1")
    cfg2 = _write_mini_plan_cfg(tmp_path / "c2.yaml", "s2", tmp_path / "out2", tmp_path / "ds2")
    cfg3 = _write_mini_plan_cfg(tmp_path / "c3.yaml", "s3", tmp_path / "out3", tmp_path / "ds3")

    ladder = LadderConfig(
        name="test_night",
        summary_dir=str(summary_dir),
        stop_by_local=None,
        stages=[
            StageSpec(id="s1", title="Stage 1 Fast", config=str(cfg1), mode="all", time_budget_minutes=25),
            StageSpec(id="s2", title="Stage 2 Full", config=str(cfg2), mode="train", time_budget_minutes=60),
            StageSpec(id="s3", title="Stage 3 Wakeup", config=str(cfg3), mode="train", time_budget_minutes=45),
        ],
    )

    executed: list[str] = []
    summaries_seen: list[str] = []
    clock = {"t": 100.0}

    def fake_mono() -> float:
        clock["t"] += 12.5
        return clock["t"]

    def fake_stage(spec: StageSpec, **_kwargs) -> StageExecResult:
        executed.append(spec.id)
        out_dir = tmp_path / f"out{spec.id[-1]}"
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "train_log.jsonl").write_text(
            json.dumps({"step": 50, "loss": 2.5, "l_energy": 1.1, "rms_mm": 4.2, "cos_desc": 0.45}) + "\n"
            + json.dumps({"step": 1000, "loss": 0.42, "l_energy": 0.19, "rms_mm": 1.15, "cos_desc": 0.78}) + "\n",
            encoding="utf-8",
        )
        (out_dir / "held_out_eval.json").write_text(
            json.dumps({
                "step": 1000,
                "best_metric": 1.45,
                "metrics": {
                    "val_states": 40.0,
                    "val_rms_mm": 1.45,
                    "val_max_rms_mm": 2.70,
                    "val_pct_le_3mm": 100.0,
                    "val_l_energy": 0.21,
                    "val_cos_desc": 0.76,
                    "val_rms_mm_jelly": 0.95,
                    "val_rms_mm_dough": 1.85,
                },
            }),
            encoding="utf-8",
        )
        (out_dir / "best_inference.pt").write_bytes(b"fake-ckpt")
        if (summary_dir / "SUMMARY.md").is_file():
            summaries_seen.append((summary_dir / "SUMMARY.md").read_text(encoding="utf-8"))
        return StageExecResult(exit_code=0)

    runner = NightLadderRunner(
        ladder,
        repo_root=tmp_path,
        cache_root=tmp_path / "cache",
        runs_dir=runs_dir,
        device="cpu",
        watchdog=_make_clean_watchdog(runs_dir),
        stage_runner=fake_stage,
        monotonic_fn=fake_mono,
        log_fn=lambda _m: None,
    )
    state = runner.run()

    assert executed == ["s1", "s2", "s3"]
    assert len(summaries_seen) == 3  # summary existed & updated before/during every stage
    for sid in ("s1", "s2", "s3"):
        assert state["stages"][sid]["status"] == "done"

    final_md = (summary_dir / "SUMMARY.md").read_text(encoding="utf-8")
    assert "2.5000 -> 0.4200" in final_md
    assert "1.45 mm" in final_md
    assert "dough=1.85 mm" in final_md
    assert "out1/best_inference.pt" in final_md
    assert "accepted by the M0 gate tools:** not yet run" in final_md


def test_ladder_resumes_at_right_stage_after_kill_or_reboot(tmp_path):
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    summary_dir = tmp_path / "summary"

    cfgs = [
        _write_mini_plan_cfg(tmp_path / f"c{i}.yaml", f"s{i}", tmp_path / f"out{i}", tmp_path / f"ds{i}")
        for i in (1, 2, 3)
    ]
    ladder = LadderConfig(
        name="resume_test",
        summary_dir=str(summary_dir),
        stages=[
            StageSpec(id="s1", title="S1", config=str(cfgs[0]), mode="train", time_budget_minutes=20),
            StageSpec(id="s2", title="S2", config=str(cfgs[1]), mode="train", time_budget_minutes=20),
            StageSpec(id="s3", title="S3", config=str(cfgs[2]), mode="train", time_budget_minutes=20),
        ],
    )

    # First session: s1 succeeds, then process crashes abruptly (KeyboardInterrupt) inside s2!
    run1_executed: list[str] = []

    def crash_on_s2(spec: StageSpec, **_kwargs) -> StageExecResult:
        run1_executed.append(spec.id)
        if spec.id == "s2":
            raise KeyboardInterrupt("simulated reboot / kill")
        return StageExecResult(exit_code=0)

    r1 = NightLadderRunner(
        ladder, repo_root=tmp_path, cache_root=tmp_path / "cache", runs_dir=runs_dir,
        device="cpu", watchdog=_make_clean_watchdog(runs_dir), stage_runner=crash_on_s2, log_fn=lambda _m: None,
    )
    with pytest.raises(KeyboardInterrupt):
        r1.run()
    assert run1_executed == ["s1", "s2"]

    saved_state = json.loads((summary_dir / "state.json").read_text(encoding="utf-8"))
    assert saved_state["stages"]["s1"]["status"] == "done"
    assert saved_state["stages"]["s2"]["status"] == "running"
    assert saved_state["stages"]["s3"]["status"] == "pending"

    # Second session after reboot: skips s1, resumes directly at s2, then runs s3!
    run2_executed: list[str] = []

    def finish_all(spec: StageSpec, **_kwargs) -> StageExecResult:
        run2_executed.append(spec.id)
        return StageExecResult(exit_code=0)

    r2 = NightLadderRunner(
        ladder, repo_root=tmp_path, cache_root=tmp_path / "cache", runs_dir=runs_dir,
        device="cpu", watchdog=_make_clean_watchdog(runs_dir), stage_runner=finish_all, log_fn=lambda _m: None,
    )
    final_state = r2.run()
    assert run2_executed == ["s2", "s3"]
    assert all(final_state["stages"][sid]["status"] == "done" for sid in ("s1", "s2", "s3"))


def test_failed_stage_is_recorded_and_does_not_stop_chain(tmp_path):
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    summary_dir = tmp_path / "summary"

    cfgs = [
        _write_mini_plan_cfg(tmp_path / f"c{i}.yaml", f"s{i}", tmp_path / f"out{i}", tmp_path / f"ds{i}")
        for i in (1, 2, 3)
    ]
    ladder = LadderConfig(
        name="fail_test",
        summary_dir=str(summary_dir),
        stages=[
            StageSpec(id="s1", title="S1", config=str(cfgs[0]), mode="train", time_budget_minutes=20),
            StageSpec(id="s2", title="S2", config=str(cfgs[1]), mode="train", time_budget_minutes=20),
            StageSpec(id="s3", title="S3", config=str(cfgs[2]), mode="train", time_budget_minutes=20),
        ],
    )

    executed: list[str] = []

    def fail_on_s2(spec: StageSpec, **_kwargs) -> StageExecResult:
        executed.append(spec.id)
        if spec.id == "s2":
            return StageExecResult(exit_code=1, error="CUDA OOM simulated")
        return StageExecResult(exit_code=0)

    runner = NightLadderRunner(
        ladder, repo_root=tmp_path, cache_root=tmp_path / "cache", runs_dir=runs_dir,
        device="cpu", watchdog=_make_clean_watchdog(runs_dir), stage_runner=fail_on_s2, log_fn=lambda _m: None,
    )
    state = runner.run()
    assert executed == ["s1", "s2", "s3"]
    assert state["stages"]["s1"]["status"] == "done"
    assert state["stages"]["s2"]["status"] == "failed"
    assert "CUDA OOM simulated" in state["stages"]["s2"]["error"]
    assert state["stages"]["s3"]["status"] == "done"

    md = (summary_dir / "SUMMARY.md").read_text(encoding="utf-8")
    assert "**failed**" in md and "CUDA OOM simulated" in md


def test_ladder_yields_to_game_and_auto_resumes_stage(tmp_path):
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    summary_dir = tmp_path / "summary"
    cfg1 = _write_mini_plan_cfg(tmp_path / "c1.yaml", "s1", tmp_path / "out1", tmp_path / "ds1")
    ladder = LadderConfig(
        name="yield_test",
        summary_dir=str(summary_dir),
        stages=[StageSpec(id="s1", title="S1", config=str(cfg1), mode="train", time_budget_minutes=20)],
    )

    # Probe sequence:
    # - 3 clean polls before attempt 1
    # - After attempt 1 exits with EXIT_YIELDED (13): game active (7,500 MiB, 85% util), then 3 clean polls -> auto-resume!
    readings = iter([
        (2800.0, 5.0), (2800.0, 5.0), (2800.0, 5.0),
        (7500.0, 85.0), (7200.0, 80.0),
        (2900.0, 6.0), (2900.0, 4.0), (2900.0, 5.0),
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
        ),
        gpu_probe=lambda: next(readings, (2900.0, 5.0)),
        sleep_fn=lambda _s: None,
        log_fn=lambda _m: None,
    )

    attempts = {"n": 0}

    def yield_once(spec: StageSpec, **_kwargs) -> StageExecResult:
        attempts["n"] += 1
        if attempts["n"] == 1:
            return StageExecResult(exit_code=EXIT_YIELDED)
        return StageExecResult(exit_code=0)

    runner = NightLadderRunner(
        ladder, repo_root=tmp_path, cache_root=tmp_path / "cache", runs_dir=runs_dir,
        device="cpu", watchdog=wd, stage_runner=yield_once, log_fn=lambda _m: None,
    )
    state = runner.run()
    assert attempts["n"] == 2
    assert state["stages"]["s1"]["status"] == "done"
    assert state["stages"]["s1"]["yields"] == 1
    assert state["stages"]["s1"]["attempts"] == 2


def test_clean_stop_flag_halts_ladder_between_stages(tmp_path):
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    summary_dir = tmp_path / "summary"
    cfgs = [
        _write_mini_plan_cfg(tmp_path / f"c{i}.yaml", f"s{i}", tmp_path / f"out{i}", tmp_path / f"ds{i}")
        for i in (1, 2)
    ]
    ladder = LadderConfig(
        name="stop_test",
        summary_dir=str(summary_dir),
        stages=[
            StageSpec(id="s1", title="S1", config=str(cfgs[0]), mode="train", time_budget_minutes=20),
            StageSpec(id="s2", title="S2", config=str(cfgs[1]), mode="train", time_budget_minutes=20),
        ],
    )
    executed: list[str] = []

    def stop_after_s1(spec: StageSpec, **_kwargs) -> StageExecResult:
        executed.append(spec.id)
        (runs_dir / "TRAIN_STOP").write_text("stop cleanly\n", encoding="utf-8")
        return StageExecResult(exit_code=0)

    runner = NightLadderRunner(
        ladder, repo_root=tmp_path, cache_root=tmp_path / "cache", runs_dir=runs_dir,
        device="cpu", watchdog=_make_clean_watchdog(runs_dir), stage_runner=stop_after_s1, log_fn=lambda _m: None,
    )
    state = runner.run()
    assert executed == ["s1"]
    assert state["stages"]["s1"]["status"] == "done"
    assert state["stages"]["s2"]["status"] == "pending"
    assert "TRAIN_STOP" in (summary_dir / "SUMMARY.md").read_text(encoding="utf-8")


def test_stratified_val_split_and_cauchy_wakeup_on_cpu(tmp_path):
    torch.set_num_threads(1)
    from nedo.state import History

    # 1) Stratified train/val split has zero leakage
    w = BoopStateBankWriter(tmp_path / "bank", num_verts=4, materials=["jelly", "dough"], regimes=["impact_wall"], shard_size=32)
    for i in range(20):
        x = np.zeros((4, 3), dtype=np.float32)
        w.add({
            "x0": x, "v0": x, "x_tilde": x, "x_init": x, "last_grad": x, "last_update": x,
            "log_scale": np.full((3,), math.log(1.0e-6), dtype=np.float32),
            "x_ref": x, "e_ref": np.array(0.0, dtype=np.float32), "plate_y": np.array(1.0e6, dtype=np.float32),
            "material_id": np.array(i % 2, dtype=np.int32), "regime_id": np.array(0, dtype=np.int32),
            "collider_id": np.array(0, dtype=np.int32), "time": np.array(0.0, dtype=np.float32),
        })
    w.close()
    bank = BoopStateBank(tmp_path / "bank")
    tr, va = split_train_val_indices(bank, val_fraction=0.20, seed=42)
    assert len(tr) + len(va) == 20 and len(va) == 4
    assert len(set(tr.tolist()) & set(va.tolist())) == 0

    # 2) Cauchy step-scale wake-up raises log_scale on impact gradient, leaves rest untouched
    cfg = PlanAConfig.from_yaml(project_paths.repo_root() / "training" / "configs" / "plan_a_wakeup.yaml")
    rest = torch.tensor([[0.0, 0.0, 0.0], [0.02, 0.0, 0.0], [0.0, 0.02, 0.0], [0.0, 0.0, 0.02]], dtype=torch.float32)
    tets = torch.tensor([[0, 1, 2, 3]], dtype=torch.long)
    diags = compute_rest_diag_stiffness(rest, tets, cfg, torch.device("cpu"))
    assert diags.shape == (4, 4, 3) and (diags > 0.0).all()

    wakeup = make_cauchy_wakeup_fn(diags, s_min=1.0e-6, s_cap=5.0e-4)
    batch = bank.get_batch([0, 1])
    h0 = History(batch.last_grad.clone(), batch.last_update.clone(), batch.log_scale.clone())

    # Zero gradient (rest): stays at 1e-6 floor
    h_rest = wakeup(batch, torch.zeros(2, 4, 3), h0)
    assert torch.allclose(h_rest.log_scale.exp(), torch.full_like(h_rest.log_scale, 1.0e-6), rtol=1e-5)

    # Large impact gradient: wakes up and clamps at s_cap = 5e-4 m
    h_hit = wakeup(batch, torch.full((2, 4, 3), 1.0e6), h0)
    assert torch.allclose(h_hit.log_scale.exp(), torch.full_like(h_hit.log_scale, 5.0e-4), rtol=1e-5)


def test_extract_stage_error_prefers_traceback_over_trailing_warp_module_loads():
    noisy_output = [
        "Traceback (most recent call last):",
        '  File "/workspace/training/plan_a/run.py", line 503, in _step_net',
        "    return model(gradient=gradient, history=history, pinned=pinned, graph=batched_graph)",
        '  File "/workspace/third_party/nedo/nedo/nn/network.py", line 61, in neighbor_mean',
        "    return mean.to(values.dtype).reshape_as(values)",
        "           ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~^^^^^^^^",
        "RuntimeError: shape '[12016, 96]' is invalid for input of size 288384",
        "Warp 1.18.0 initialized:",
        "   CUDA Toolkit 12.9, Driver 13.5",
        "   Devices:",
        '     "cpu"      : "CPU"',
        '     "cuda:0"   : "NVIDIA GeForce RTX 4080 SUPER" (16 GiB, sm_89, mempool enabled)',
        "   Kernel cache:",
        "     /tmp/cache/kernels/warp/1.18.0",
        "Module nedo.energy.kernels a63a6e3 load on device 'cuda:0' took 0.75 ms  (cached)",
        "Module _tet_energy_176e54c7 176e54c load on device 'cuda:0' took 0.61 ms  (cached)",
        "Module vertex_gradient_4f06422d 4f06422 load on device 'cuda:0' took 0.52 ms  (cached)",
    ]
    err = extract_stage_error(noisy_output, exit_code=1)
    assert "RuntimeError: shape '[12016, 96]' is invalid for input of size 288384" in err
    assert "network.py:61" in err
    assert "Module _tet_energy" not in err

    # Fallback when no Python traceback exists still skips Warp load noise
    err_no_tb = extract_stage_error(
        [
            "fatal kernel launch failure",
            "Module _tet_energy_176e54c7 176e54c load on device 'cuda:0' took 0.61 ms  (cached)",
        ],
        exit_code=134,
    )
    assert err_no_tb == "fatal kernel launch failure"


def test_ladder_resume_refreshes_expired_deadline(tmp_path):
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    summary_dir = tmp_path / "summary"
    summary_dir.mkdir()
    cfg1 = _write_mini_plan_cfg(tmp_path / "c1.yaml", "s1", tmp_path / "out1", tmp_path / "ds1")
    cfg2 = _write_mini_plan_cfg(tmp_path / "c2.yaml", "s2", tmp_path / "out2", tmp_path / "ds2")

    # Saved state from a prior night whose deadline (t=1000) is already in the past at now=5000.
    prior_state = {
        "ladder_name": "resume_dl",
        "started_utc": "2026-12-07T06:00:00Z",
        "updated_utc": "2026-12-07T07:05:00Z",
        "stop_by_local": "07:00",
        "deadline_epoch": 1000.0,
        "stopped_reason": None,
        "stages": {
            "s1": {"status": "done", "attempts": 1, "yields": 0, "elapsed_seconds": 10.0, "exit_code": 0, "error": ""},
            "s2": {"status": "pending", "attempts": 0, "yields": 0, "elapsed_seconds": 0.0, "exit_code": None, "error": ""},
        },
    }
    (summary_dir / "state.json").write_text(json.dumps(prior_state), encoding="utf-8")

    ladder = LadderConfig(
        name="resume_dl",
        summary_dir=str(summary_dir),
        stop_by_local="07:00",
        stages=[
            StageSpec(id="s1", title="S1", config=str(cfg1), mode="train", time_budget_minutes=20),
            StageSpec(id="s2", title="S2", config=str(cfg2), mode="train", time_budget_minutes=20),
        ],
    )
    executed: list[str] = []
    runner = NightLadderRunner(
        ladder,
        repo_root=tmp_path,
        cache_root=tmp_path / "cache",
        runs_dir=runs_dir,
        device="cpu",
        watchdog=_make_clean_watchdog(runs_dir),
        stage_runner=lambda spec, **_kw: (executed.append(spec.id) or StageExecResult(exit_code=0)),
        now_fn=lambda: 1_796_664_500.0,
        log_fn=lambda _m: None,
    )
    state = runner.run()
    assert executed == ["s2"]
    assert state["stages"]["s2"]["status"] == "done"
    assert state["deadline_epoch"] > 1_796_664_500.0
