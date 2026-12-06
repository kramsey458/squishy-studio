"""Where things live. Every path comes from the environment or from the
location of this file. Nothing here is machine specific."""
from __future__ import annotations

import os
from pathlib import Path

CHECKPOINT_NAME = "2026-12-05.pt"


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def nedo_root() -> Path:
    return repo_root() / "third_party" / "nedo"


def checkpoint_path() -> Path:
    return nedo_root() / "checkpoints" / CHECKPOINT_NAME


def cache_dir() -> Path:
    """Bulk data (rollouts, sweeps, downloads). On the WSL disk, never in the repo."""
    value = os.environ.get("SQUISHY_CACHE")
    path = Path(value) if value else Path.home() / "squishy-studio-cache"
    path.mkdir(parents=True, exist_ok=True)
    return path


def examples_dir() -> Path:
    """The authors' example data (a separate download, never committed)."""
    value = os.environ.get("SQUISHY_NEDO_EXAMPLES")
    return Path(value) if value else cache_dir() / "nedo-examples"


def runs_dir() -> Path:
    path = repo_root() / "runs"
    path.mkdir(parents=True, exist_ok=True)
    return path
