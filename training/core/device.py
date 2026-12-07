"""Device-agnostic helpers supporting CUDA, Apple MPS, and CPU backends."""
from __future__ import annotations

import random
from typing import Any

import numpy as np
import torch


def resolve_device(requested: str = "auto") -> torch.device:
    """Resolve ``'auto'``, ``'cuda'``, ``'mps'``, or ``'cpu'`` to a valid torch.device."""
    req = str(requested).strip().lower()
    if req == "auto":
        if torch.cuda.is_available():
            return torch.device("cuda", torch.cuda.current_device())
        if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
            return torch.device("mps")
        return torch.device("cpu")
    dev = torch.device(req)
    if dev.type == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA device requested, but torch.cuda.is_available() is False")
    if dev.type == "mps" and not (hasattr(torch.backends, "mps") and torch.backends.mps.is_available()):
        raise RuntimeError("MPS device requested, but torch.backends.mps.is_available() is False")
    return dev


def synchronize(device: torch.device) -> None:
    if device.type == "cuda":
        torch.cuda.synchronize(device)
    elif device.type == "mps" and hasattr(torch, "mps") and hasattr(torch.mps, "synchronize"):
        torch.mps.synchronize()


def empty_cache(device: torch.device) -> None:
    if device.type == "cuda":
        torch.cuda.empty_cache()
    elif device.type == "mps" and hasattr(torch, "mps") and hasattr(torch.mps, "empty_cache"):
        torch.mps.empty_cache()


def allocated_memory_mib(device: torch.device) -> float:
    if device.type == "cuda":
        return float(torch.cuda.memory_allocated(device)) / (1024.0 * 1024.0)
    if device.type == "mps" and hasattr(torch, "mps") and hasattr(torch.mps, "current_allocated_memory"):
        return float(torch.mps.current_allocated_memory()) / (1024.0 * 1024.0)
    return 0.0


def reserved_memory_mib(device: torch.device) -> float:
    """Memory currently reserved by PyTorch's allocator (closer to nvidia-smi than allocated)."""
    if device.type == "cuda":
        return float(torch.cuda.memory_reserved(device)) / (1024.0 * 1024.0)
    return allocated_memory_mib(device)


def seed_everything(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)
    if hasattr(torch, "mps") and hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
        torch.mps.manual_seed(seed)


def get_rng_state(device: torch.device) -> dict[str, Any]:
    state: dict[str, Any] = {
        "python": random.getstate(),
        "numpy": np.random.get_state(),
        "torch": torch.get_rng_state(),
        "cuda": None,
    }
    if device.type == "cuda" and torch.cuda.is_available():
        state["cuda"] = torch.cuda.get_rng_state_all()
    return state


def set_rng_state(state: dict[str, Any] | None, device: torch.device) -> None:
    if not state:
        return
    if "python" in state and state["python"] is not None:
        random.setstate(state["python"])
    if "numpy" in state and state["numpy"] is not None:
        np.random.set_state(state["numpy"])
    if "torch" in state and state["torch"] is not None:
        torch.set_rng_state(state["torch"].cpu())
    if device.type == "cuda" and torch.cuda.is_available() and state.get("cuda") is not None:
        torch.cuda.set_rng_state_all([t.cpu() for t in state["cuda"]])
