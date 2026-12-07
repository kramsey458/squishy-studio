"""Shared setup of the law-kit tests. CPU only, one thread. Run inside WSL:

    source scripts/env.sh && CUDA_VISIBLE_DEVICES='' OMP_NUM_THREADS=1 python -m pytest tests/laws -q

Tests that need PyTorch skip where it is absent (the NumPy tests then still run).
"""
import os
import sys
from pathlib import Path

for _key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_key, "1")
os.environ.setdefault("CUDA_VISIBLE_DEVICES", "")

import numpy as np  # noqa: E402
import pytest  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    import torch

    torch.set_num_threads(1)
except ImportError:  # the NumPy tests still run
    torch = None


@pytest.fixture(scope="session")
def boop():
    from laws import fem

    return fem.load_boop()


@pytest.fixture(scope="session")
def basis(boop):
    from laws import ring_time

    return ring_time.boop_modal_basis(24, mesh=boop)


@pytest.fixture(scope="session")
def gummy_linear(boop):
    """Linear FEM of Boop at Gummy: (K, lumped mass (3n,))."""
    from laws import fem

    return fem.assemble(boop.verts, boop.tets, fem.PRESET_YOUNG["gummy"])


@pytest.fixture(scope="session")
def muscle_map():
    """The muscle map of plan B, the one home of Boop's muscle groups and fibres."""
    mm = pytest.importorskip("training.plan_b.muscle_map")
    return mm.load_muscle_map(ROOT / mm.DEFAULT_OUT_PATH)
