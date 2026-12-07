"""Tests for sharded atomic BoopStateBank write/read, crash resume, and StratifiedStateSampler."""
from __future__ import annotations

import math

import numpy as np

from training.plan_a.dataset import BoopStateBank, BoopStateBankWriter, StratifiedStateSampler


def _dummy_record(n_verts: int, mat_id: int, reg_id: int, val: float) -> dict[str, np.ndarray]:
    x = np.full((n_verts, 3), val, dtype=np.float32)
    return {
        "x0": x,
        "v0": x * 0.1,
        "x_tilde": x + 0.01,
        "x_init": x + 0.005,
        "last_grad": np.zeros_like(x),
        "last_update": np.zeros_like(x),
        "log_scale": np.full((3,), math.log(1.0e-4), dtype=np.float32),
        "x_ref": x + 0.002,
        "e_ref": np.array(val, dtype=np.float32),
        "plate_y": np.array(1.0e6, dtype=np.float32),
        "material_id": np.array(mat_id, dtype=np.int32),
        "regime_id": np.array(reg_id, dtype=np.int32),
        "collider_id": np.array(0, dtype=np.int32),
        "time": np.array(val, dtype=np.float32),
    }


def test_sharded_write_resume_and_read(tmp_path):
    ds_dir = tmp_path / "bank"
    mats = ["jelly", "gummy"]
    regs = ["impact_wall", "squash_heavy"]

    # First session writes scene A and finishes it, then "crashes" before scene B
    w1 = BoopStateBankWriter(ds_dir, num_verts=6, materials=mats, regimes=regs, shard_size=4, resume=True)
    for i in range(5):
        w1.add(_dummy_record(6, mat_id=0, reg_id=0, val=float(i)))
    w1.mark_completed("jelly:scene_a")

    # Second session resumes, skips scene A, appends scene B
    w2 = BoopStateBankWriter(ds_dir, num_verts=6, materials=mats, regimes=regs, shard_size=4, resume=True)
    assert w2.is_completed("jelly:scene_a")
    assert not w2.is_completed("gummy:scene_b")
    for i in range(3):
        w2.add(_dummy_record(6, mat_id=1, reg_id=1, val=float(10 + i)))
    w2.mark_completed("gummy:scene_b")
    w2.close()

    bank = BoopStateBank(ds_dir)
    assert len(bank) == 8
    assert bank.manifest["completed_keys"] == ["jelly:scene_a", "gummy:scene_b"]
    batch = bank.get_batch([0, 5, 7])
    assert batch.x0.shape == (3, 6, 3)
    assert batch.material_id.tolist() == [0, 1, 1]
    assert batch.plate_y.shape == (3,)


def test_stratified_sampler_priority_and_state_roundtrip(tmp_path):
    ds_dir = tmp_path / "bank"
    w = BoopStateBankWriter(ds_dir, num_verts=4, materials=["jelly", "dough"], regimes=["impact_wall"], shard_size=16)
    for i in range(10):
        w.add(_dummy_record(4, mat_id=0 if i < 8 else 1, reg_id=0, val=float(i)))
    w.close()
    bank = BoopStateBank(ds_dir)

    sampler = StratifiedStateSampler(
        bank, material_weights={"jelly": 0.2, "dough": 0.8}, hard_alpha=1.0, seed=7,
    )
    # Raise priority of state 9 strongly
    sampler.update_priorities(np.array([9]), np.array([0.5]))
    saved = sampler.state_dict()

    draw1 = sampler.sample_indices(20)
    # Restore state and confirm exact same draw
    sampler2 = StratifiedStateSampler(
        bank, material_weights={"jelly": 0.2, "dough": 0.8}, hard_alpha=1.0, seed=999,
    )
    sampler2.load_state_dict(saved)
    draw2 = sampler2.sample_indices(20)
    assert np.array_equal(draw1, draw2)
    assert (draw1 == 9).sum() >= 2
