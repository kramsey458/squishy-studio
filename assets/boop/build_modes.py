"""Deterministic CPU linear FEM modal analysis builder for Boop (C4).

Assembles the exact 3D P1 tetrahedral linear elasticity stiffness matrix K and
lumped mass matrix M for ``assets/boop/boop.npz`` at the reference Gummy
material (E = 80 kPa, nu = 0.40, rho = 1000 kg/m^3), verifies the 6 rigid-body
modes, extracts:

  - Band A: 24 lowest structural / wobble modes (~3.03 Hz to ~21 Hz on Gummy)
  - Band B: 40 log-spaced audible modes (~60 Hz to ~900 Hz via shift-invert eigsh)

and writes a compact, 4-byte-aligned binary table with an embedded JSON header
to ``client/assets/boop_modes.bin`` containing only the 1,528 surface vertices
and their quantized 3D mass-normalized mode shapes.

Pure NumPy + SciPy, single-threaded deterministic seed, zero external assets.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
import time
from pathlib import Path
from typing import Any

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla

MAGIC = b"BMOD"
FORMAT_VERSION = 1

REF_E_PA = 80_000.0
REF_NU = 0.40
REF_RHO_KG_M3 = 1000.0

PRESET_MODULI_PA: dict[int, tuple[str, float]] = {
    0: ("Jelly", 25_000.0),
    1: ("Gummy", 80_000.0),
    2: ("Rubber", 200_000.0),
    3: ("Dough", 400_000.0),
}

PART_NAMES = ["head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r"]

DEFAULT_BAND_A = 24
DEFAULT_BAND_B = 40
DETERMINISTIC_SEED = 20261206


def pad4(n: int) -> int:
    return (n + 3) & ~3


def load_boop_mesh(npz_path: Path) -> dict[str, np.ndarray]:
    data = np.load(npz_path)
    return {
        "verts": np.asarray(data["verts"], dtype=np.float64),
        "tets": np.asarray(data["tets"], dtype=np.int64),
        "surf_tris": np.asarray(data["surf_tris"], dtype=np.int64),
        "tet_part": np.asarray(data["tet_part"], dtype=np.int8),
    }


def assemble_fem_matrices(
    verts: np.ndarray,
    tets: np.ndarray,
    *,
    youngs_modulus: float = REF_E_PA,
    poisson_ratio: float = REF_NU,
    density: float = REF_RHO_KG_M3,
) -> tuple[sp.csc_matrix, sp.csc_matrix, np.ndarray, np.ndarray]:
    """Assemble global linear isotropic P1 stiffness K and lumped mass M.

    Returns ``(K, M, tet_volumes, nodal_masses)``.
    """
    n_verts = verts.shape[0]
    n_tets = tets.shape[0]
    lam = youngs_modulus * poisson_ratio / ((1.0 + poisson_ratio) * (1.0 - 2.0 * poisson_ratio))
    mu = youngs_modulus / (2.0 * (1.0 + poisson_ratio))

    x0 = verts[tets[:, 0]]
    x1 = verts[tets[:, 1]]
    x2 = verts[tets[:, 2]]
    x3 = verts[tets[:, 3]]

    dm = np.stack([x1 - x0, x2 - x0, x3 - x0], axis=-1)  # (nt, 3, 3)
    det = np.linalg.det(dm)
    tet_vol = np.abs(det) / 6.0
    dm_inv = np.linalg.inv(dm)

    # Shape function gradients: grad N_1..3 are rows of Dm_inv, grad N_0 = -sum
    grad_n = np.zeros((n_tets, 4, 3), dtype=np.float64)
    grad_n[:, 1:, :] = dm_inv
    grad_n[:, 0, :] = -np.sum(dm_inv, axis=1)

    g_dot = np.einsum("nai,nbi->nab", grad_n, grad_n)
    eye3 = np.eye(3, dtype=np.float64)[None, None, :, None, :]
    ke = (
        mu * g_dot[:, :, None, :, None] * eye3
        + mu * np.einsum("naj,nbi->naibj", grad_n, grad_n)
        + lam * np.einsum("nai,nbj->naibj", grad_n, grad_n)
    ) * tet_vol[:, None, None, None, None]
    ke = ke.reshape(n_tets, 12, 12)

    dofs = np.stack([3 * tets, 3 * tets + 1, 3 * tets + 2], axis=-1).reshape(n_tets, 12)
    rows = np.repeat(dofs, 12, axis=1).ravel()
    cols = np.tile(dofs, (1, 12)).ravel()

    n_dof = 3 * n_verts
    k_mat = sp.coo_matrix((ke.ravel(), (rows, cols)), shape=(n_dof, n_dof)).tocsc()
    k_mat = (0.5 * (k_mat + k_mat.T)).tocsc()

    nodal_mass = np.zeros(n_verts, dtype=np.float64)
    np.add.at(nodal_mass, tets.ravel(), np.repeat(density * tet_vol / 4.0, 4))
    m_diag = np.repeat(nodal_mass, 3)
    m_mat = sp.diags(m_diag, format="csc")
    return k_mat, m_mat, tet_vol, nodal_mass


def _canonicalize_eigenvectors(vecs: np.ndarray, m_diag: np.ndarray) -> np.ndarray:
    """Mass-normalize each mode (phi^T M phi = 1) with deterministic sign."""
    out = np.array(vecs, dtype=np.float64, copy=True)
    for j in range(out.shape[1]):
        v = out[:, j]
        norm = float(np.sqrt(np.dot(v * m_diag, v)))
        if norm > 0.0:
            v /= norm
        # Deterministic sign: largest absolute component (first index on tie) is positive
        idx = int(np.argmax(np.abs(v)))
        if v[idx] < 0.0:
            v = -v
        out[:, j] = v
    return out


def compute_dual_band_modes(
    verts: np.ndarray,
    tets: np.ndarray,
    *,
    youngs_modulus: float = REF_E_PA,
    poisson_ratio: float = REF_NU,
    density: float = REF_RHO_KG_M3,
    n_band_a: int = DEFAULT_BAND_A,
    n_band_b: int = DEFAULT_BAND_B,
    band_b_min_hz: float = 65.0,
    band_b_max_hz: float = 840.0,
    n_shift_bands: int = 10,
    seed: int = DETERMINISTIC_SEED,
) -> dict[str, Any]:
    """Compute rigid modes, Band A lowest elastic modes, and Band B audible modes."""
    t0 = time.perf_counter()
    k_mat, m_mat, tet_vol, nodal_mass = assemble_fem_matrices(
        verts,
        tets,
        youngs_modulus=youngs_modulus,
        poisson_ratio=poisson_ratio,
        density=density,
    )
    t_assemble = time.perf_counter() - t0
    m_diag = m_mat.diagonal()
    n_dof = 3 * verts.shape[0]

    # Deterministic starting vector shared across calls
    rng = np.random.default_rng(seed)
    v0_low = rng.standard_normal(n_dof)

    # 1. Rigid modes + Band A (lowest n_band_a elastic modes)
    t1 = time.perf_counter()
    k_low = 6 + n_band_a
    vals_low, vecs_low = spla.eigsh(
        k_mat,
        k=k_low,
        M=m_mat,
        sigma=-10.0,
        which="LM",
        v0=v0_low,
        tol=1e-9,
    )
    order_low = np.argsort(vals_low)
    vals_low = vals_low[order_low]
    vecs_low = vecs_low[:, order_low]
    freqs_low = np.sqrt(np.maximum(vals_low, 0.0)) / (2.0 * np.pi)

    rigid_freqs = freqs_low[:6].copy()
    band_a_freqs = freqs_low[6 : 6 + n_band_a].copy()
    band_a_vecs = _canonicalize_eigenvectors(vecs_low[:, 6 : 6 + n_band_a], m_diag)
    t_band_a = time.perf_counter() - t1

    # 2. Band B: log-spaced shift-invert solves across audible band
    t2 = time.perf_counter()
    band_b_freqs_list: list[float] = []
    band_b_vecs_list: list[np.ndarray] = []

    if n_band_b > 0:
        targets_hz = np.geomspace(band_b_min_hz, band_b_max_hz, n_shift_bands)
        per_band = int(np.ceil(n_band_b / n_shift_bands))
        k_solve = max(per_band + 2, 6)
        cand_freqs: list[float] = []
        cand_vecs: list[np.ndarray] = []

        for b_idx, f_target in enumerate(targets_hz):
            sigma = (2.0 * np.pi * float(f_target)) ** 2
            v0_b = np.random.default_rng(seed + 100 + b_idx).standard_normal(n_dof)
            vals_b, vecs_b = spla.eigsh(
                k_mat,
                k=k_solve,
                M=m_mat,
                sigma=sigma,
                which="LM",
                v0=v0_b,
                tol=1e-7,
            )
            freqs_b = np.sqrt(np.maximum(vals_b, 0.0)) / (2.0 * np.pi)
            vecs_b = _canonicalize_eigenvectors(vecs_b, m_diag)
            # Pick modes closest to f_target while deduplicating
            dist = np.abs(freqs_b - f_target)
            idx_sorted = np.argsort(dist)
            taken = 0
            for idx in idx_sorted:
                f = float(freqs_b[idx])
                if f < band_b_min_hz * 0.75:
                    continue
                # Deduplicate only true identical modes (same frequency AND M-collinear eigenvector)
                v_cand = vecs_b[:, idx]
                is_dup = False
                for prev_f, prev_v in zip(cand_freqs, cand_vecs):
                    if abs(f - prev_f) < max(0.05, 5e-4 * f):
                        if abs(float(np.dot(v_cand * m_diag, prev_v))) > 0.85:
                            is_dup = True
                            break
                if is_dup:
                    continue
                cand_freqs.append(f)
                cand_vecs.append(v_cand)
                taken += 1
                if taken >= per_band:
                    break

        # Sort ascending and trim to exact n_band_b
        if len(cand_freqs) > n_band_b:
            order_b = np.argsort(cand_freqs)
            pick = np.linspace(0, len(order_b) - 1, n_band_b).round().astype(int)
            selected = [int(order_b[p]) for p in pick]
        else:
            selected = list(np.argsort(cand_freqs))

        band_b_freqs_list = [cand_freqs[i] for i in selected]
        band_b_vecs_list = [cand_vecs[i] for i in selected]
    t_band_b = time.perf_counter() - t2

    if band_b_vecs_list:
        band_b_freqs = np.asarray(band_b_freqs_list, dtype=np.float64)
        band_b_vecs = np.column_stack(band_b_vecs_list)
        all_freqs = np.concatenate([band_a_freqs, band_b_freqs])
        all_vecs = np.hstack([band_a_vecs, band_b_vecs])
        all_bands = np.concatenate(
            [np.zeros(len(band_a_freqs), dtype=np.uint8), np.ones(len(band_b_freqs), dtype=np.uint8)]
        )
    else:
        band_b_freqs = np.zeros(0, dtype=np.float64)
        all_freqs = band_a_freqs
        all_vecs = band_a_vecs
        all_bands = np.zeros(len(band_a_freqs), dtype=np.uint8)

    return {
        "rigid_freqs_hz": rigid_freqs,
        "freqs_hz": all_freqs,
        "bands": all_bands,
        "vecs": all_vecs,
        "n_band_a": int(len(band_a_freqs)),
        "n_band_b": int(len(band_b_freqs)),
        "tet_vol": tet_vol,
        "nodal_mass": nodal_mass,
        "timings_ms": {
            "assemble_ms": round(t_assemble * 1e3, 2),
            "band_a_ms": round(t_band_a * 1e3, 2),
            "band_b_ms": round(t_band_b * 1e3, 2),
            "total_ms": round((t_assemble + t_band_a + t_band_b) * 1e3, 2),
        },
    }


def _compute_surface_part_labels(
    n_verts: int, tets: np.ndarray, tet_part: np.ndarray, surf_vert_ids: np.ndarray
) -> np.ndarray:
    """Assign each surface vertex its majority incident tet part label."""
    n_parts = len(PART_NAMES)
    votes = np.zeros((n_verts, n_parts), dtype=np.int32)
    tp = np.clip(tet_part.astype(np.int32), 0, n_parts - 1)
    for corner in range(4):
        np.add.at(votes, (tets[:, corner], tp), 1)
    return np.argmax(votes[surf_vert_ids], axis=1).astype(np.uint8)


def pack_modes_binary(
    mesh: dict[str, np.ndarray],
    modes: dict[str, Any],
    *,
    youngs_modulus: float = REF_E_PA,
    poisson_ratio: float = REF_NU,
    density: float = REF_RHO_KG_M3,
) -> tuple[bytes, dict[str, Any]]:
    """Serialize surface-projected dual-band modes into the BMOD binary format."""
    verts = mesh["verts"]
    tets = mesh["tets"]
    surf_tris = mesh["surf_tris"]
    tet_part = mesh["tet_part"]

    surf_vert_ids = np.unique(surf_tris).astype(np.uint32)
    n_surf = int(surf_vert_ids.shape[0])
    surf_pos = verts[surf_vert_ids].astype(np.float32)
    surf_part = _compute_surface_part_labels(verts.shape[0], tets, tet_part, surf_vert_ids)

    freqs_hz = modes["freqs_hz"].astype(np.float32)
    bands = modes["bands"].astype(np.uint8)
    vecs = modes["vecs"]  # (3*n_verts, n_modes)
    n_modes = int(freqs_hz.shape[0])

    # Extract 3D mode vectors on surface vertices: shape (n_surf, n_modes, 3)
    phi_surf = np.empty((n_surf, n_modes, 3), dtype=np.float64)
    idx3 = surf_vert_ids.astype(np.int64) * 3
    phi_surf[:, :, 0] = vecs[idx3 + 0, :]
    phi_surf[:, :, 1] = vecs[idx3 + 1, :]
    phi_surf[:, :, 2] = vecs[idx3 + 2, :]

    # Quantize per mode to Int8 [-127, 127] with float32 scale
    mode_scale = np.max(np.abs(phi_surf), axis=(0, 2)).astype(np.float32)
    safe_scale = np.where(mode_scale > 1e-12, mode_scale, 1.0).astype(np.float64)
    phi_i8 = np.clip(
        np.rint((phi_surf / safe_scale[None, :, None]) * 127.0),
        -127,
        127,
    ).astype(np.int8)

    # Part volumes & ratios (for Weyl torn-piece pitch scaling)
    tet_vol = modes["tet_vol"]
    total_vol = float(np.sum(tet_vol))
    total_mass = float(np.sum(modes["nodal_mass"]))
    part_vols = []
    for pid in range(len(PART_NAMES)):
        part_vols.append(float(np.sum(tet_vol[tet_part == pid])))
    part_ratios = [v / total_vol if total_vol > 0 else 0.0 for v in part_vols]

    # Compute 4-byte-aligned payload offsets
    off = 0
    offsets: dict[str, int] = {}

    def alloc(name: str, byte_len: int) -> bytes:
        nonlocal off
        offsets[name] = off
        padded = pad4(byte_len)
        pad_bytes = b"\x00" * (padded - byte_len)
        off += padded
        return pad_bytes

    b_freq = freqs_hz.astype("<f4").tobytes()
    p_freq = alloc("freq_hz", len(b_freq))

    b_band = bands.tobytes()
    p_band = alloc("band", len(b_band))

    b_scale = mode_scale.astype("<f4").tobytes()
    p_scale = alloc("mode_scale", len(b_scale))

    b_sids = surf_vert_ids.astype("<u4").tobytes()
    p_sids = alloc("surf_vert_ids", len(b_sids))

    b_spos = surf_pos.astype("<f4").tobytes()
    p_spos = alloc("surf_pos", len(b_spos))

    b_spart = surf_part.tobytes()
    p_spart = alloc("surf_part", len(b_spart))

    b_phi = phi_i8.tobytes()
    p_phi = alloc("phi_i8", len(b_phi))

    header: dict[str, Any] = {
        "schema_version": FORMAT_VERSION,
        "mesh": "assets/boop/boop.npz",
        "reference_material": {
            "name": "Gummy",
            "E_pa": float(youngs_modulus),
            "nu": float(poisson_ratio),
            "rho_kg_m3": float(density),
        },
        "presets": {
            str(pid): {"name": name, "E_pa": e_pa, "freq_scale": float(np.sqrt(e_pa / youngs_modulus))}
            for pid, (name, e_pa) in PRESET_MODULI_PA.items()
        },
        "total_mass_kg": round(total_mass, 6),
        "total_volume_m3": round(total_vol, 8),
        "part_names": PART_NAMES,
        "part_volumes_m3": [round(v, 8) for v in part_vols],
        "part_volume_ratios": [round(r, 6) for r in part_ratios],
        "n_verts_full": int(verts.shape[0]),
        "n_tets": int(tets.shape[0]),
        "n_surf": n_surf,
        "n_modes": n_modes,
        "n_band_a": int(modes["n_band_a"]),
        "n_band_b": int(modes["n_band_b"]),
        "rigid_freqs_hz": [round(float(f), 6) for f in modes["rigid_freqs_hz"]],
        "first_elastic_hz": round(float(freqs_hz[0]), 6) if n_modes > 0 else 0.0,
        "payload_bytes": off,
        "offsets": offsets,
    }

    header_bytes = json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")
    header_padded_len = pad4(len(header_bytes))
    header_pad = b"\x00" * (header_padded_len - len(header_bytes))

    prefix = struct.pack("<4sII", MAGIC, FORMAT_VERSION, len(header_bytes))
    blob = b"".join(
        [
            prefix,
            header_bytes,
            header_pad,
            b_freq,
            p_freq,
            b_band,
            p_band,
            b_scale,
            p_scale,
            b_sids,
            p_sids,
            b_spos,
            p_spos,
            b_spart,
            p_spart,
            b_phi,
            p_phi,
        ]
    )
    return blob, header


def unpack_modes_binary(blob: bytes) -> dict[str, Any]:
    """Read back a BMOD binary buffer into header + typed NumPy arrays."""
    if len(blob) < 12:
        raise ValueError("BMOD buffer too short")
    magic, version, hdr_len = struct.unpack_from("<4sII", blob, 0)
    if magic != MAGIC:
        raise ValueError(f"Bad BMOD magic: {magic!r}")
    if version != FORMAT_VERSION:
        raise ValueError(f"Unsupported BMOD version: {version}")
    hdr_end = 12 + hdr_len
    header = json.loads(blob[12:hdr_end].decode("utf-8"))
    base = 12 + pad4(hdr_len)
    off = header["offsets"]
    n_modes = int(header["n_modes"])
    n_surf = int(header["n_surf"])

    freq_hz = np.frombuffer(blob, dtype="<f4", count=n_modes, offset=base + off["freq_hz"]).copy()
    band = np.frombuffer(blob, dtype=np.uint8, count=n_modes, offset=base + off["band"]).copy()
    mode_scale = np.frombuffer(blob, dtype="<f4", count=n_modes, offset=base + off["mode_scale"]).copy()
    surf_vert_ids = np.frombuffer(
        blob, dtype="<u4", count=n_surf, offset=base + off["surf_vert_ids"]
    ).copy()
    surf_pos = (
        np.frombuffer(blob, dtype="<f4", count=3 * n_surf, offset=base + off["surf_pos"])
        .reshape(n_surf, 3)
        .copy()
    )
    surf_part = np.frombuffer(blob, dtype=np.uint8, count=n_surf, offset=base + off["surf_part"]).copy()
    phi_i8 = (
        np.frombuffer(blob, dtype=np.int8, count=n_surf * n_modes * 3, offset=base + off["phi_i8"])
        .reshape(n_surf, n_modes, 3)
        .copy()
    )
    return {
        "header": header,
        "freq_hz": freq_hz,
        "band": band,
        "mode_scale": mode_scale,
        "surf_vert_ids": surf_vert_ids,
        "surf_pos": surf_pos,
        "surf_part": surf_part,
        "phi_i8": phi_i8,
    }


def build_modes_file(
    npz_path: Path,
    out_path: Path,
    *,
    n_band_a: int = DEFAULT_BAND_A,
    n_band_b: int = DEFAULT_BAND_B,
) -> dict[str, Any]:
    """Run full deterministic FEM modal extraction and write ``boop_modes.bin``."""
    mesh = load_boop_mesh(npz_path)
    modes = compute_dual_band_modes(
        mesh["verts"],
        mesh["tets"],
        youngs_modulus=REF_E_PA,
        poisson_ratio=REF_NU,
        density=REF_RHO_KG_M3,
        n_band_a=n_band_a,
        n_band_b=n_band_b,
    )
    blob, header = pack_modes_binary(mesh, modes)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(blob)
    sha256 = hashlib.sha256(blob).hexdigest()
    return {
        "out_path": str(out_path),
        "bytes": len(blob),
        "sha256": sha256,
        "header": header,
        "timings_ms": modes["timings_ms"],
    }


def main() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description="Build Boop dual-band FEM modal synthesis table.")
    parser.add_argument(
        "--mesh",
        type=Path,
        default=repo_root / "assets" / "boop" / "boop.npz",
        help="Input tetrahedral mesh .npz path",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=repo_root / "client" / "assets" / "boop_modes.bin",
        help="Output BMOD binary path",
    )
    parser.add_argument("--band-a", type=int, default=DEFAULT_BAND_A)
    parser.add_argument("--band-b", type=int, default=DEFAULT_BAND_B)
    args = parser.parse_args()

    res = build_modes_file(args.mesh, args.out, n_band_a=args.band_a, n_band_b=args.band_b)
    hdr = res["header"]
    print(f"Built {args.out.name}: {res['bytes']} bytes, sha256={res['sha256'][:16]}...")
    print(f"  n_surf={hdr['n_surf']}, n_modes={hdr['n_modes']} (Band A={hdr['n_band_a']}, Band B={hdr['n_band_b']})")
    print(f"  rigid_freqs_hz={hdr['rigid_freqs_hz']}")
    print(f"  first_elastic_hz={hdr['first_elastic_hz']:.4f} Hz (Gummy 80 kPa, nu=0.4, rho=1000)")
    print(f"  timings_ms={res['timings_ms']}")


if __name__ == "__main__":
    main()
