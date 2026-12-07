"""Boop's mesh and a linear finite-element model of it (NumPy and SciPy).

This is the CPU reference model of the law kit. It is the same model as
``assets/boop/build_modes.py`` (P1 tets, isotropic linear elasticity, lumped
mass), written again here so that the law kit owns its own copy.

Units: metres, kilograms, seconds, pascals. Vertex order: the order of
``assets/boop/boop.npz`` (the solver runs in Morton order: see
``docs/LAWS.md`` for the permutation).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla

ROOT = Path(__file__).resolve().parents[1]
BOOP_MESH = ROOT / "assets" / "boop" / "boop.npz"
# Private cache for computed data (git ignores .local/).
CACHE_DIR = ROOT / ".local" / "cache" / "laws"

# The four presets of physics/bench.py (PRESETS): Young's modulus in Pa.
PRESET_YOUNG = {"jelly": 25.0e3, "gummy": 80.0e3, "rubber": 200.0e3, "dough": 400.0e3}
POISSON = 0.4
DENSITY = 1000.0
PART_NAMES = ("head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r")  # assets/boop/sdf.py


@dataclass(frozen=True)
class Mesh:
    verts: np.ndarray      # (n, 3) float64, rest positions
    tets: np.ndarray       # (T, 4) int64, positive orientation
    surf_tris: np.ndarray  # (F, 3) int64, outward winding
    tet_part: np.ndarray   # (T,) int64, body part of each tet (PART_NAMES)

    @property
    def n_verts(self) -> int:
        return len(self.verts)


def load_boop(path: Path | str = BOOP_MESH) -> Mesh:
    data = np.load(path)
    return Mesh(
        np.asarray(data["verts"], np.float64),
        np.asarray(data["tets"], np.int64),
        np.asarray(data["surf_tris"], np.int64),
        np.asarray(data["tet_part"], np.int64),
    )


def lame(young: float, poisson: float) -> tuple[float, float]:
    """Linear Lame parameters (lambda, mu)."""
    lam = young * poisson / ((1.0 + poisson) * (1.0 - 2.0 * poisson))
    mu = young / (2.0 * (1.0 + poisson))
    return lam, mu


def edge_matrices(x: np.ndarray, tets: np.ndarray) -> np.ndarray:
    """Ds = [x1 - x0, x2 - x0, x3 - x0] as columns, (T, 3, 3). At rest this is Dm."""
    c = x[tets]
    return np.stack([c[:, 1] - c[:, 0], c[:, 2] - c[:, 0], c[:, 3] - c[:, 0]], axis=-1)


def shape_gradients(dm_inv: np.ndarray) -> np.ndarray:
    """Gradients of the four linear shape functions of each tet, (T, 4, 3)."""
    g = np.zeros((len(dm_inv), 4, 3))
    g[:, 1:, :] = dm_inv
    g[:, 0, :] = -dm_inv.sum(1)
    return g


def assemble(verts: np.ndarray, tets: np.ndarray, young: float = 80.0e3, poisson: float = POISSON,
             density: float = DENSITY):
    """Linear stiffness K (csc, 3n x 3n) and lumped mass diagonal (3n,)."""
    n, nt = len(verts), len(tets)
    lam, mu = lame(young, poisson)
    dm = edge_matrices(verts, tets)
    vol = np.abs(np.linalg.det(dm)) / 6.0
    g = shape_gradients(np.linalg.inv(dm))
    gd = np.einsum("nai,nbi->nab", g, g)
    eye3 = np.eye(3)[None, None, :, None, :]
    ke = (mu * gd[:, :, None, :, None] * eye3
          + mu * np.einsum("naj,nbi->naibj", g, g)
          + lam * np.einsum("nai,nbj->naibj", g, g)) * vol[:, None, None, None, None]
    ke = ke.reshape(nt, 12, 12)
    dofs = np.stack([3 * tets, 3 * tets + 1, 3 * tets + 2], -1).reshape(nt, 12)
    K = sp.coo_matrix((ke.ravel(), (np.repeat(dofs, 12, 1).ravel(), np.tile(dofs, (1, 12)).ravel())),
                      shape=(3 * n, 3 * n)).tocsc()
    K = (0.5 * (K + K.T)).tocsc()
    m = np.zeros(n)
    np.add.at(m, tets.ravel(), np.repeat(density * vol / 4.0, 4))
    return K, np.repeat(m, 3)


def vertex_parts(tets: np.ndarray, tet_part: np.ndarray, n_verts: int, n_parts: int = 7) -> np.ndarray:
    """Part of each vertex: majority vote of the tets that hold it (ties: lowest part index)."""
    votes = np.zeros((n_verts, n_parts), np.int64)
    for corner in range(4):
        np.add.at(votes, (tets[:, corner], tet_part), 1)
    return votes.argmax(1)


def rigid_modes(verts: np.ndarray, mass3: np.ndarray) -> np.ndarray:
    """The six rigid modes (3 translations, 3 rotations about the centre of mass), M-orthonormal, (3n, 6)."""
    m = mass3[0::3]
    c = (verts * m[:, None]).sum(0) / m.sum()
    r = verts - c
    cols = []
    for k in range(3):
        t = np.zeros_like(verts)
        t[:, k] = 1.0
        cols.append(t.ravel())
    for k in range(3):
        e = np.zeros(3)
        e[k] = 1.0
        cols.append(np.cross(e, r).ravel())
    return m_orthonormalize(np.column_stack(cols), mass3)


def m_orthonormalize(V: np.ndarray, mass3: np.ndarray, against: np.ndarray | None = None) -> np.ndarray:
    """Gram-Schmidt in the inner product <a, b> = a^T M b (twice, for round-off). Columns of
    ``against`` must already be M-orthonormal; the result is M-orthogonal to them."""
    V = np.array(V, dtype=np.float64, copy=True)
    for _ in range(2):
        if against is not None:
            V -= against @ (against.T @ (mass3[:, None] * V))
        for j in range(V.shape[1]):
            for i in range(j):
                V[:, j] -= V[:, i] * (V[:, i] @ (mass3 * V[:, j]))
            V[:, j] /= np.sqrt(V[:, j] @ (mass3 * V[:, j]))
    return V


def elastic_modes(K, mass3: np.ndarray, k: int = 24, verts: np.ndarray | None = None):
    """Lowest ``k`` elastic modes, M-orthonormal, with a fixed sign (largest entry positive).

    Returns (omega (k,), Phi (3n, k)). With ``verts`` the modes are made exactly M-orthogonal to
    the six rigid modes (then a filter built on them cannot touch linear or angular momentum).
    """
    M = sp.diags(mass3).tocsc()
    w2, V = spla.eigsh(K, k=k + 6, M=M, sigma=-1.0, which="LM", v0=np.ones(K.shape[0]))
    order = np.argsort(w2)
    w2, V = w2[order][6:], V[:, order][:, 6:]
    rigid = rigid_modes(verts, mass3) if verts is not None else None
    V = m_orthonormalize(V, mass3, against=rigid)
    for j in range(V.shape[1]):
        if V[np.argmax(np.abs(V[:, j])), j] < 0.0:
            V[:, j] = -V[:, j]
    return np.sqrt(np.maximum(w2, 0.0)), V
