"""Tool 2: count inverted tetrahedra.

DAT keeps surfaces from crossing. It does not stop a tet from turning inside
out. A tet is *inverted* when its signed volume, divided by its rest volume,
is at or below ``threshold`` (default 0: flat or flipped).

``J = volume / rest_volume`` is the volume ratio of a tet. ``J = 1`` at rest.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

__all__ = ["InvertedTetCounter", "InversionReport", "signed_volumes", "orient_tets"]


def signed_volumes(vertices, tets):
    """Signed volume of each tet: dot(cross(b - a, c - a), d - a) / 6.

    Works on NumPy arrays and on torch tensors (any device).
    """
    if hasattr(vertices, "detach"):
        import torch

        corners = vertices[tets.long()]
        a = corners[:, 0]
        edges = corners[:, 1:] - a[:, None]
        return torch.linalg.det(edges.double()).to(vertices.dtype) / 6.0
    vertices = np.asarray(vertices, dtype=np.float64)
    corners = vertices[np.asarray(tets, dtype=np.int64)]
    edges = corners[:, 1:] - corners[:, :1]
    return np.linalg.det(edges) / 6.0


def orient_tets(vertices, tets):
    """Return a copy of ``tets`` (NumPy) where every tet has positive volume.

    A negative tet gets two corners swapped. A zero-volume tet is an error.
    """
    tets = np.array(tets, dtype=np.int64, copy=True)
    volume = signed_volumes(np.asarray(vertices), tets)
    if (volume == 0).any():
        raise ValueError(f"{int((volume == 0).sum())} tets have zero volume")
    flip = volume < 0
    tets[flip] = tets[flip][:, [0, 2, 1, 3]]
    return tets


@dataclass(frozen=True)
class InversionReport:
    inverted: int       # tets with J <= threshold
    min_j: float        # smallest volume ratio among the counted tets
    worst_tet: int      # index of that tet, or -1 when no tet is active
    active_tets: int

    def __int__(self):
        return self.inverted


class InvertedTetCounter:
    """Counts inverted tets of one mesh with fixed topology.

    rest: (N, 3) rest positions. tets: (M, 4) indices, positive rest volume.
    Inputs may be NumPy arrays or torch tensors. ``count`` accepts either and
    stays on the device of its input.
    """

    def __init__(self, rest, tets):
        self._tets_np = _to_numpy(tets).astype(np.int64)
        rest_np = _to_numpy(rest).astype(np.float64)
        self._rest_volume_np = signed_volumes(rest_np, self._tets_np)
        if (self._rest_volume_np <= 0).any():
            bad = int((self._rest_volume_np <= 0).sum())
            raise ValueError(f"{bad} rest tets have non-positive volume. Run orient_tets first.")
        self._torch_cache = {}

    @property
    def num_tets(self):
        return len(self._tets_np)

    def _torch_arrays(self, device, dtype):
        import torch

        key = (str(device), dtype)
        if key not in self._torch_cache:
            self._torch_cache[key] = (
                torch.as_tensor(self._tets_np, device=device),
                torch.as_tensor(self._rest_volume_np, device=device, dtype=dtype),
            )
        return self._torch_cache[key]

    def volume_ratio(self, positions):
        """J for every tet, in the array type of ``positions``."""
        if hasattr(positions, "detach"):
            tets, rest_volume = self._torch_arrays(positions.device, positions.dtype)
            return signed_volumes(positions.detach(), tets) / rest_volume
        return signed_volumes(np.asarray(positions), self._tets_np) / self._rest_volume_np

    def count(self, positions, active=None, threshold=0.0) -> InversionReport:
        """Count tets with ``J <= threshold`` among the active tets.

        active: optional (M,) bool mask (NumPy or torch). Parked tets are not
        counted.
        """
        ratio = self.volume_ratio(positions)
        if hasattr(ratio, "detach"):
            import torch

            if active is not None:
                mask = torch.as_tensor(active, device=ratio.device).bool()
            else:
                mask = torch.ones_like(ratio, dtype=torch.bool)
            total = int(mask.sum())
            if total == 0:
                return InversionReport(0, float("nan"), -1, 0)
            bad = bool(torch.isnan(ratio[mask]).any())
            guarded = torch.where(mask, ratio, torch.full_like(ratio, float("inf")))
            guarded = torch.nan_to_num(guarded, nan=float("-inf"))
            worst = int(torch.argmin(guarded))
            inverted = int((guarded <= threshold).sum())
            min_j = float("nan") if bad else float(guarded[worst])
            return InversionReport(inverted, min_j, worst, total)

        ratio = np.asarray(ratio, dtype=np.float64)
        mask = np.ones(len(ratio), dtype=bool) if active is None else _to_numpy(active).astype(bool)
        total = int(mask.sum())
        if total == 0:
            return InversionReport(0, float("nan"), -1, 0)
        bad = bool(np.isnan(ratio[mask]).any())
        guarded = np.where(mask, ratio, np.inf)
        guarded = np.where(np.isnan(guarded), -np.inf, guarded)
        worst = int(np.argmin(guarded))
        inverted = int((guarded <= threshold).sum())
        min_j = float("nan") if bad else float(guarded[worst])
        return InversionReport(inverted, min_j, worst, total)


def _to_numpy(value):
    if hasattr(value, "detach"):
        return value.detach().cpu().numpy()
    return np.asarray(value)
