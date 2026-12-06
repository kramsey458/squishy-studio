"""Shared fixtures of the physics tests. Run inside WSL:

    source scripts/env.sh && python -m pytest tests/physics -q

Tests that need the GPU are skipped where CUDA is absent. Tests marked
``slow`` run full rollouts (about a minute together): ``-m "not slow"`` skips
them.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def pytest_configure(config):
    config.addinivalue_line("markers", "gpu: needs a CUDA device")
    config.addinivalue_line("markers", "slow: runs a full rollout")


def _cuda_available() -> bool:
    try:
        import torch
    except ImportError:
        return False
    return torch.cuda.is_available()


def pytest_collection_modifyitems(config, items):
    if _cuda_available():
        return
    skip = pytest.mark.skip(reason="no CUDA device")
    for item in items:
        if "gpu" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def warp_device():
    import physics  # noqa: F401  (quiet Warp, vendored solver on the path)
    import warp as wp

    wp.init()
    return "cuda:0"
