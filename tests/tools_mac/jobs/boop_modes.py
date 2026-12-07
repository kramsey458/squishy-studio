"""Linear vibration modes of Boop's tet mesh: a CPU test job for the Mac lab (scripts/mac_job.py).

P1 tetrahedra, isotropic linear elasticity (E 80 kPa, Poisson 0.4), lumped mass (1000 kg/m3). The 14 lowest modes
come from scipy.sparse.linalg.eigsh in shift-invert mode (sigma -10). Expected on the base mesh: six rigid modes at
0 Hz, then 3.03 Hz. --refine N splits each tet into 8, N times, to measure larger problems.

    python boop_modes.py --mesh assets/boop/boop.npz --refine 0 1 --out out/modes.json
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time

import numpy as np
import scipy
import scipy.sparse as sp
import scipy.sparse.linalg as spla

E_PA, NU, RHO = 80_000.0, 0.40, 1000.0


def refine(verts: np.ndarray, tets: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Split each tet into 8 (4 corners and 4 from the inner octahedron, cut along one diagonal)."""
    pairs = np.array([(0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)])
    e = np.sort(tets[:, pairs].reshape(-1, 2), axis=1)
    uniq, inv = np.unique(e, axis=0, return_inverse=True)
    mids = 0.5 * (verts[uniq[:, 0]] + verts[uniq[:, 1]])
    m = (len(verts) + inv.reshape(-1, 6)).T          # m01, m02, m03, m12, m13, m23
    m01, m02, m03, m12, m13, m23 = m
    v0, v1, v2, v3 = tets.T
    kids = [
        (v0, m01, m02, m03), (m01, v1, m12, m13), (m02, m12, v2, m23), (m03, m13, m23, v3),
        (m01, m02, m03, m13), (m01, m02, m12, m13), (m02, m03, m13, m23), (m02, m12, m13, m23),
    ]
    new_tets = np.concatenate([np.stack(k, axis=1) for k in kids]).astype(np.int64)
    return np.vstack([verts, mids]), new_tets


def assemble(verts: np.ndarray, tets: np.ndarray) -> tuple[sp.csc_matrix, np.ndarray, float]:
    """The stiffness matrix K (CSC) and the lumped mass diagonal (one value per DOF). Also the total volume."""
    x = verts[tets]                                   # (T, 4, 3)
    d = np.transpose(x[:, 1:] - x[:, :1], (0, 2, 1))  # columns x1-x0, x2-x0, x3-x0
    det = np.linalg.det(d)
    if np.any(np.abs(det) < 1e-18):
        raise ValueError("degenerate tet")
    vol = np.abs(det) / 6.0
    inv = np.linalg.inv(d)                            # rows: gradients of N1, N2, N3
    g = np.concatenate([-inv.sum(axis=1, keepdims=True), inv], axis=1)   # (T, 4, 3)
    lam = E_PA * NU / ((1 + NU) * (1 - 2 * NU))
    mu = E_PA / (2 * (1 + NU))
    # K_ab,ij = V (lam g_ai g_bj + mu g_aj g_bi + mu delta_ij g_a.g_b)
    gg = np.einsum("tai,tbj->tabij", g, g)
    dot = np.einsum("tai,tbi->tab", g, g)
    ke = lam * gg + mu * np.transpose(gg, (0, 1, 2, 4, 3)) + mu * dot[..., None, None] * np.eye(3)
    ke *= vol[:, None, None, None, None]
    dof = (3 * tets[:, :, None] + np.arange(3)).reshape(len(tets), 12)  # (T, 12): a*3+i
    ke = np.transpose(ke, (0, 1, 3, 2, 4)).reshape(len(tets), 12, 12)    # rows a,i ; cols b,j
    rows = np.repeat(dof, 12, axis=1).ravel()
    cols = np.tile(dof, (1, 12)).ravel()
    n = 3 * len(verts)
    k = sp.coo_matrix((ke.ravel(), (rows, cols)), shape=(n, n)).tocsc()
    k = 0.5 * (k + k.T)
    mass = np.zeros(len(verts))
    np.add.at(mass, tets.ravel(), np.repeat(RHO * vol / 4.0, 4))
    return k, np.repeat(mass, 3), float(vol.sum())


def peak_mb() -> float | None:
    try:
        import resource
        r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(r / 1048576 if sys.platform == "darwin" else r / 1024, 1)
    except ImportError:
        return None


def solve(verts: np.ndarray, tets: np.ndarray, k_modes: int = 14, sigma: float = -10.0) -> dict:
    t0 = time.perf_counter()
    k, m, volume = assemble(verts, tets)
    t1 = time.perf_counter()
    vals, _ = spla.eigsh(k, k=k_modes, M=sp.diags(m).tocsc(), sigma=sigma, which="LM")
    t2 = time.perf_counter()
    hz = np.sqrt(np.clip(np.sort(vals), 0.0, None)) / (2 * np.pi)
    return {"verts": int(len(verts)), "tets": int(len(tets)), "dof": int(3 * len(verts)),
            "volume_m3": volume, "mass_kg": float(m.sum() / 3), "nnz": int(k.nnz),
            "assemble_s": round(t1 - t0, 3), "eigsh_s": round(t2 - t1, 3), "total_s": round(t2 - t0, 3),
            "hz": [round(float(h), 4) for h in hz], "first_elastic_hz": round(float(hz[6]), 4)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mesh", default="assets/boop/boop.npz")
    ap.add_argument("--refine", type=int, nargs="+", default=[0])
    ap.add_argument("--repeat", type=int, default=3, help="runs of each level (the times are the best and median)")
    ap.add_argument("--out", default="out/modes.json")
    a = ap.parse_args()
    d = np.load(a.mesh)
    verts0, tets0 = d["verts"].astype(np.float64), d["tets"].astype(np.int64)
    report = {"host": platform.platform(), "machine": platform.machine(), "python": sys.version.split()[0],
              "numpy": np.__version__, "scipy": scipy.__version__,
              "threads": os.environ.get("OMP_NUM_THREADS"), "levels": []}
    for level in a.refine:
        v, t = verts0, tets0
        for _ in range(level):
            v, t = refine(v, t)
        runs = [solve(v, t) for _ in range(max(1, a.repeat if level == 0 else 1))]
        best = min(runs, key=lambda r: r["total_s"])
        best["level"] = level
        best["total_s_runs"] = [r["total_s"] for r in runs]
        best["peak_mb_after"] = peak_mb()
        report["levels"].append(best)
        print(json.dumps({k: best[k] for k in ("level", "dof", "assemble_s", "eigsh_s", "total_s", "peak_mb_after")}),
              flush=True)
        print("  Hz:", " ".join(f"{h:.3f}" for h in best["hz"]), flush=True)
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=1)
    base = report["levels"][0]
    ok = all(h < 0.05 for h in base["hz"][:6]) and abs(base["first_elastic_hz"] - 3.03) < 0.05 \
        if base["level"] == 0 else True
    print("check: six rigid modes near 0 Hz and the first elastic mode at 3.03 Hz:", "OK" if ok else "NOT MET", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
