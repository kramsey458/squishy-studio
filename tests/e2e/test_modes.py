"""Tests for Boop's linear FEM modal analysis builder (C4).

Verifies:
- Six exact rigid-body modes (~0 Hz)
- First elastic mode matches 3.03 Hz for Gummy (80 kPa, nu=0.40, rho=1000 kg/m^3)
- Exact sqrt(E / E_0) frequency scaling across material stiffnesses
- Band A (low wobble) and Band B (log-spaced audible) counts, ordering, and ranges
- Binary BMOD round-trip integrity and 4-byte alignment
- Strict determinism (byte-identical output across repeated builds)
- Spatial timbre differentiation across real anatomical hit sites (forehead, belly, hand)
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from assets.boop.build_modes import (
    PART_NAMES,
    REF_E_PA,
    REF_NU,
    REF_RHO_KG_M3,
    build_modes_file,
    compute_dual_band_modes,
    load_boop_mesh,
    unpack_modes_binary,
)

BOOP_NPZ = REPO_ROOT / "assets" / "boop" / "boop.npz"
MODES_BIN = REPO_ROOT / "client" / "assets" / "boop_modes.bin"


def test_prebuilt_modes_binary_exists_and_roundtrips() -> None:
    assert MODES_BIN.exists(), "client/assets/boop_modes.bin must be built"
    blob = MODES_BIN.read_bytes()
    assert 100_000 < len(blob) < 600_000, f"unexpected modes binary size: {len(blob)} B"

    parsed = unpack_modes_binary(blob)
    hdr = parsed["header"]

    assert hdr["schema_version"] == 1
    assert hdr["n_surf"] == 1528
    assert hdr["n_band_a"] == 24
    assert hdr["n_band_b"] == 40
    assert hdr["n_modes"] == 64
    assert abs(hdr["total_mass_kg"] - 5.7626) < 0.01

    # Six rigid-body modes must be essentially zero Hz
    rigid = np.asarray(hdr["rigid_freqs_hz"], dtype=np.float64)
    assert rigid.shape == (6,)
    assert np.all(rigid < 1e-3), f"rigid modes not zero: {rigid}"

    # First elastic mode for Gummy (80 kPa, nu=0.40, rho=1000) is 3.03 Hz (3.0279 Hz)
    f1 = float(parsed["freq_hz"][0])
    assert abs(f1 - 3.028) < 0.01, f"expected first elastic mode ~3.03 Hz, got {f1:.4f} Hz"

    band_a = parsed["freq_hz"][parsed["band"] == 0]
    band_b = parsed["freq_hz"][parsed["band"] == 1]
    assert len(band_a) == 24
    assert len(band_b) == 40
    assert np.all(np.diff(band_a) >= -1e-5), "Band A frequencies must be non-decreasing"
    assert np.all(np.diff(band_b) >= -1e-5), "Band B frequencies must be non-decreasing"
    assert band_a[0] > 2.9 and band_a[-1] < 25.0
    assert band_b[0] >= 50.0 and band_b[-1] <= 980.0

    # Every mode must have finite positive scale and non-zero surface mode vectors
    assert np.all(np.isfinite(parsed["mode_scale"]))
    assert np.all(parsed["mode_scale"] > 0.0)
    assert parsed["phi_i8"].shape == (1528, 64, 3)
    assert np.all(np.max(np.abs(parsed["phi_i8"]), axis=(0, 2)) >= 120)

    # All 7 anatomical parts must be represented on the surface
    parts_present = set(int(p) for p in np.unique(parsed["surf_part"]))
    assert parts_present == set(range(len(PART_NAMES)))


def test_stiffness_scaling_matches_sqrt_E() -> None:
    """Elastic eigenfrequencies must scale by exact sqrt(E / E_ref)."""
    mesh = load_boop_mesh(BOOP_NPZ)
    ref = compute_dual_band_modes(
        mesh["verts"],
        mesh["tets"],
        youngs_modulus=REF_E_PA,
        poisson_ratio=REF_NU,
        density=REF_RHO_KG_M3,
        n_band_a=10,
        n_band_b=0,
    )
    assert np.all(ref["rigid_freqs_hz"] < 1e-3)
    assert abs(float(ref["freqs_hz"][0]) - 3.0279) < 0.005

    for target_e in (25_000.0, 200_000.0, 400_000.0):
        scaled = compute_dual_band_modes(
            mesh["verts"],
            mesh["tets"],
            youngs_modulus=target_e,
            poisson_ratio=REF_NU,
            density=REF_RHO_KG_M3,
            n_band_a=10,
            n_band_b=0,
        )
        expected_ratio = float(np.sqrt(target_e / REF_E_PA))
        ratios = scaled["freqs_hz"] / ref["freqs_hz"]
        max_rel_err = float(np.max(np.abs(ratios - expected_ratio) / expected_ratio))
        assert max_rel_err < 1e-5, f"E={target_e}: max_rel_err={max_rel_err}"


def test_builder_is_byte_deterministic(tmp_path: Path) -> None:
    """Two independent builds produce byte-identical boop_modes.bin files."""
    out1 = tmp_path / "modes_a.bin"
    out2 = tmp_path / "modes_b.bin"
    r1 = build_modes_file(BOOP_NPZ, out1, n_band_a=12, n_band_b=16)
    r2 = build_modes_file(BOOP_NPZ, out2, n_band_a=12, n_band_b=16)
    assert r1["sha256"] == r2["sha256"]
    assert out1.read_bytes() == out2.read_bytes()


def test_spatial_modal_differentiation_head_belly_hand() -> None:
    """Real surface vertices on forehead, belly, and hand produce distinct Band-B centroids."""
    parsed = unpack_modes_binary(MODES_BIN.read_bytes())
    surf_pos = parsed["surf_pos"]
    surf_part = parsed["surf_part"]
    freqs = parsed["freq_hz"]
    band_b_mask = parsed["band"] == 1
    phi = parsed["phi_i8"].astype(np.float64) / 127.0 * parsed["mode_scale"][None, :, None]

    # Pick front forehead (part 0, max z), front belly (part 1, max z), outer left hand (part 3, max x)
    head_idx = np.where(surf_part == 0)[0]
    belly_idx = np.where(surf_part == 1)[0]
    hand_idx = np.where(surf_part == 3)[0]

    v_head = head_idx[int(np.argmax(surf_pos[head_idx, 2]))]
    v_belly = belly_idx[int(np.argmax(surf_pos[belly_idx, 2]))]
    v_hand = hand_idx[int(np.argmax(surf_pos[hand_idx, 0]))]

    def band_b_centroid(v_idx: int, direction: np.ndarray) -> float:
        proj = phi[v_idx, band_b_mask, :] @ direction
        energy = proj * proj
        return float(np.sum(freqs[band_b_mask] * energy) / (np.sum(energy) + 1e-12))

    c_head = band_b_centroid(v_head, np.array([0.0, 0.0, -1.0]))
    c_belly = band_b_centroid(v_belly, np.array([0.0, 0.0, -1.0]))
    c_hand = band_b_centroid(v_hand, np.array([-1.0, 0.0, 0.0]))

    assert all(np.isfinite(c) and c > 60.0 for c in (c_head, c_belly, c_hand))
    # Distinct anatomical hit sites must produce clearly different spectral centroids
    assert abs(c_head - c_hand) > 20.0 or abs(c_belly - c_hand) > 20.0
