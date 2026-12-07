"""Deterministic 14-group anatomical muscle map for Boop (Plan B / C14).

Builds a disjoint partition of Boop's 12,660 tets from ``tet_part`` in
``assets/boop/boop.npz`` with unit fibre directions defined explicitly from
Boop's body plan (``assets/boop/sdf.py``: spine ``+Y``, shoulder-to-hand arm
axes, ankle-to-hip leg axes, and crisscross helical obliques in the pelvis).

Why body-plan axes instead of PCA (P4 finding):
  Boop's head, torso, and pelvis are wider along ``X`` than tall along ``Y``,
  so a PCA principal-axis fit picks sideways ``X`` and bends the wrong way.
  Using the body-plan spine and limb axes guarantees anatomically faithful
  flexion, extension, lateral roll, and axial shoulder yaw.

Usage (single-threaded CPU):
  CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 python -m training.plan_b.muscle_map
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import numpy as np

# Default relative paths (repository-root relative, no absolute paths).
DEFAULT_MESH_PATH = Path("assets/boop/boop.npz")
DEFAULT_OUT_PATH = Path("training/plan_b/boop_muscles.npz")

# Boop part IDs from assets/boop/boop.json and assets/boop/sdf.py.
PART_HEAD = 0
PART_TORSO = 1
PART_PELVIS = 2
PART_ARM_L = 3
PART_ARM_R = 4
PART_LEG_L = 5
PART_LEG_R = 6

# Body-plan endpoints from assets/boop/sdf.py (BoopParams, metres).
_ARM_SHOULDER_L = np.array([0.058, 0.204, -0.002], dtype=np.float64)
_ARM_HAND_L = np.array([0.152, 0.174, 0.012], dtype=np.float64)
_LEG_HIP_L = np.array([0.055, 0.104, -0.002], dtype=np.float64)
_LEG_ANKLE_L = np.array([0.076, 0.035, -0.001], dtype=np.float64)

# Upper cut for neck tets inside part 0 (head spans y in [0.259, 0.398]; neck_b = 0.274).
NECK_Y_MAX = 0.290

# Vertebrate trunk anatomy for simultaneous pitch AND axial yaw authority:
# - Medial trunk (|x| <= 0.035 m: rectus abdominis & erector spinae) runs pure
#   vertical spine +Y, avoiding the P4 sideways-contraction penalty on the midline.
# - Lateral flanks (|x| > 0.035 m: external/internal obliques) wrap helically at
#   42 deg, cancelling twist during symmetric front/back firing (~44 deg back arch)
#   while adding coherently during diagonal firing (front_l+back_r) for shoulder yaw.
FLANK_X_MIN_M = 0.035
FLANK_OBLIQUE_RAD = float(np.deg2rad(42.0))

GROUP_NAMES: tuple[str, ...] = (
    "neck_front",      # 0: head neck band, front (+Z), spine +Y
    "neck_back",       # 1: head neck band, back (-Z), spine +Y
    "trunk_front_l",   # 2: torso+pelvis front-left (+Z,+X), spine +Y / +oblique
    "trunk_front_r",   # 3: torso+pelvis front-right (+Z,-X), spine +Y / -oblique
    "trunk_back_l",    # 4: torso+pelvis back-left (-Z,+X), spine +Y / -oblique
    "trunk_back_r",    # 5: torso+pelvis back-right (-Z,-X), spine +Y / +oblique
    "arm_l_upper",     # 6: left arm upper half, left shoulder->hand axis
    "arm_l_lower",     # 7: left arm lower half, left shoulder->hand axis
    "arm_r_upper",     # 8: right arm upper half, right shoulder->hand axis
    "arm_r_lower",     # 9: right arm lower half, right shoulder->hand axis
    "leg_l_front",     # 10: left leg front half, left ankle->hip axis
    "leg_l_back",      # 11: leg_l back half, left ankle->hip axis
    "leg_r_front",     # 12: right leg front half, right ankle->hip axis
    "leg_r_back",      # 13: right leg back half, right ankle->hip axis
)

GROUP_INDEX: dict[str, int] = {name: i for i, name in enumerate(GROUP_NAMES)}

GROUP_ROLES: tuple[str, ...] = (
    "Head pitch flexion (chin tuck / sit-up lead)",
    "Head pitch extension (head lift from prone / back arch)",
    "Front-left abs + CW oblique (sit-up, left roll, CW yaw)",
    "Front-right abs + CCW oblique (sit-up, right roll, CCW yaw)",
    "Back-left erector + CCW oblique (back arch, left roll, CCW yaw)",
    "Back-right erector + CW oblique (back arch, right roll, CW yaw)",
    "Left arm raise / abduct (guard head, wave)",
    "Left arm adduct / push down (floor push-off, brace)",
    "Right arm raise / abduct (guard head, wave)",
    "Right arm adduct / push down (floor push-off, brace)",
    "Left hip flexion (lean forward, swing leg forward)",
    "Left hip extension (lean back, stance stabilization)",
    "Right hip flexion (lean forward, swing leg forward)",
    "Right hip extension (lean back, stance stabilization)",
)


def _unit(v: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(v))
    if n < 1.0e-12:
        raise ValueError(f"Cannot normalize near-zero vector {v!r}")
    return v / n


def _mirror_x(v: np.ndarray) -> np.ndarray:
    return np.array([-v[0], v[1], v[2]], dtype=np.float64)


def body_plan_axes() -> dict[str, np.ndarray]:
    """Return canonical unit fibre axes from Boop's body plan."""
    spine = np.array([0.0, 1.0, 0.0], dtype=np.float64)
    arm_l = _unit(_ARM_HAND_L - _ARM_SHOULDER_L)
    arm_r = _mirror_x(arm_l)
    leg_l = _unit(_LEG_HIP_L - _LEG_ANKLE_L)
    leg_r = _mirror_x(leg_l)
    return {
        "spine": spine,
        "arm_l": arm_l,
        "arm_r": arm_r,
        "leg_l": leg_l,
        "leg_r": leg_r,
    }


@dataclass(frozen=True)
class MuscleMap:
    """Disjoint per-tet muscle assignment and rest-frame unit fibre directions.

    Attributes:
        group_names: Tuple of ``G`` anatomical muscle group names (``G = 14``).
        group_roles: Short functional description for each group.
        tet_group: ``(T,)`` int32 array with values in ``{-1, 0, ..., G-1}``.
            ``-1`` marks passive flesh (upper head skull/cheeks).
        tet_fibre: ``(T, 3)`` float32 unit fibre direction per tet in Boop's rest
            pose (``+Y`` fallback for passive tets).
        tet_part: ``(T,)`` int8 part ID copied from ``boop.npz`` for convenience.
        tet_volume: ``(T,)`` float32 rest tet volumes (m^3).
        group_tet_counts: ``(G,)`` int32 count of tets in each group.
        group_volumes: ``(G,)`` float32 volume (m^3) of each group.
        group_mean_fibres: ``(G, 3)`` float32 volume-weighted mean fibre axis
            per group (unit normalized; informative for oblique groups too).
    """

    group_names: tuple[str, ...]
    group_roles: tuple[str, ...]
    tet_group: np.ndarray
    tet_fibre: np.ndarray
    tet_part: np.ndarray
    tet_volume: np.ndarray
    group_tet_counts: np.ndarray
    group_volumes: np.ndarray
    group_mean_fibres: np.ndarray

    @property
    def num_groups(self) -> int:
        return len(self.group_names)

    @property
    def num_tets(self) -> int:
        return int(self.tet_group.shape[0])

    def index_of(self, name: str) -> int:
        return self.group_names.index(name)

    def indices(self, names: Sequence[str]) -> list[int]:
        return [self.index_of(n) for n in names]

    def save(self, path: str | Path) -> Path:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(
            out,
            schema_version=np.int32(1),
            group_names=np.array(self.group_names, dtype="U32"),
            group_roles=np.array(self.group_roles, dtype="U96"),
            tet_group=self.tet_group.astype(np.int32),
            tet_fibre=self.tet_fibre.astype(np.float32),
            tet_part=self.tet_part.astype(np.int8),
            tet_volume=self.tet_volume.astype(np.float32),
            group_tet_counts=self.group_tet_counts.astype(np.int32),
            group_volumes=self.group_volumes.astype(np.float32),
            group_mean_fibres=self.group_mean_fibres.astype(np.float32),
        )
        return out


def _weighted_center(centroids: np.ndarray, volumes: np.ndarray, mask: np.ndarray) -> np.ndarray:
    w = volumes[mask]
    return np.average(centroids[mask], axis=0, weights=w)


def _pelvis_oblique_fibres(
    centroids: np.ndarray,
    center_xz: tuple[float, float],
    sign: float,
    tilt_rad: float,
) -> np.ndarray:
    """Compute helical oblique unit fibres on pelvis tets.

    ``e_theta`` is unit CCW tangent around ``+Y`` at each tet's ``(x, z)``.
    - ``sign = +1`` tilts upward fibre toward CCW (contraction pulls upper torso CW:
      left shoulder forward / right shoulder back).
    - ``sign = -1`` tilts upward fibre toward CW (contraction pulls upper torso CCW:
      right shoulder forward / left shoulder back).
    Near the central spine axis (radius < 8 mm), tilt smoothly fades to 0 (pure +Y)
    so there is no azimuthal singularity.
    """
    rx = centroids[:, 0] - center_xz[0]
    rz = centroids[:, 2] - center_xz[1]
    rad = np.hypot(rx, rz)
    # Unit CCW tangent around +Y: (-z, 0, x) / r  (Wait: y_hat x r_hat = (0,1,0) x (rx,0,rz) = (rz, 0, -rx))
    # Right-hand rule around +Y: thumb +Y -> fingers curl from +Z toward +X?
    # Check: (0,1,0) x (0,0,1) = (1,0,0) (+X), (0,1,0) x (1,0,0) = (0,0,-1) (-Z).
    # So CCW around +Y (looking down from +Y) is (+z, 0, -x) / r.
    safe_r = np.where(rad > 1.0e-9, rad, 1.0)
    et_x = rz / safe_r
    et_z = -rx / safe_r
    blend = np.clip(rad / 0.015, 0.0, 1.0)
    ang = tilt_rad * blend
    c = np.cos(ang)
    s = sign * np.sin(ang)
    fib = np.stack([s * et_x, c, s * et_z], axis=-1)
    norms = np.linalg.norm(fib, axis=-1, keepdims=True)
    return fib / np.maximum(norms, 1.0e-12)


def build_muscle_map(mesh_path: str | Path = DEFAULT_MESH_PATH) -> MuscleMap:
    """Deterministically build the 14-group muscle map from ``assets/boop/boop.npz``."""
    data = np.load(mesh_path)
    verts = np.asarray(data["verts"], dtype=np.float64)
    tets = np.asarray(data["tets"], dtype=np.int64)
    tet_part = np.asarray(data["tet_part"], dtype=np.int8)

    n_tets = tets.shape[0]
    centroids = verts[tets].mean(axis=1)
    dm = np.stack(
        [verts[tets[:, 1]] - verts[tets[:, 0]],
         verts[tets[:, 2]] - verts[tets[:, 0]],
         verts[tets[:, 3]] - verts[tets[:, 0]]],
        axis=-1,
    )
    tet_vol = np.abs(np.linalg.det(dm)) / 6.0

    axes = body_plan_axes()
    tet_group = np.full(n_tets, -1, dtype=np.int32)
    tet_fibre = np.tile(axes["spine"], (n_tets, 1))

    # 1. Neck (lower band of head part): front vs back around neck weighted Z center.
    neck_mask = (tet_part == PART_HEAD) & (centroids[:, 1] <= NECK_Y_MAX)
    neck_c = _weighted_center(centroids, tet_vol, neck_mask)
    m_nf = neck_mask & (centroids[:, 2] >= neck_c[2])
    m_nb = neck_mask & (centroids[:, 2] < neck_c[2])
    tet_group[m_nf] = GROUP_INDEX["neck_front"]
    tet_group[m_nb] = GROUP_INDEX["neck_back"]
    tet_fibre[neck_mask] = axes["spine"]

    # Deterministic left/right split: break exact x == 0 symmetry-plane ties
    # evenly by tet index parity so left and right muscles stay mass-balanced.
    tet_idx = np.arange(n_tets)
    is_left = (centroids[:, 0] > 1.0e-7) | ((np.abs(centroids[:, 0]) <= 1.0e-7) & ((tet_idx & 1) == 0))
    is_right = ~is_left

    # 2 & 3. Torso (part 1) + Pelvis (part 2): 4 trunk quadrants.
    # Medial strip (|x| <= FLANK_X_MIN_M) has pure vertical +Y spine fibres (erector/abs);
    # lateral flanks (|x| > FLANK_X_MIN_M) carry crisscross 42 deg helical obliques so
    # symmetric front/back firing cancels twist while diagonal firing turns the shoulders.
    torso_mask = tet_part == PART_TORSO
    torso_c = _weighted_center(centroids, tet_vol, torso_mask)
    tz = float(torso_c[2])
    m_tfl = torso_mask & (centroids[:, 2] >= tz) & is_left
    m_tfr = torso_mask & (centroids[:, 2] >= tz) & is_right
    m_tbl = torso_mask & (centroids[:, 2] < tz) & is_left
    m_tbr = torso_mask & (centroids[:, 2] < tz) & is_right
    tet_group[m_tfl] = GROUP_INDEX["trunk_front_l"]
    tet_group[m_tfr] = GROUP_INDEX["trunk_front_r"]
    tet_group[m_tbl] = GROUP_INDEX["trunk_back_l"]
    tet_group[m_tbr] = GROUP_INDEX["trunk_back_r"]

    pelvis_mask = tet_part == PART_PELVIS
    pelvis_c = _weighted_center(centroids, tet_vol, pelvis_mask)
    pz = float(pelvis_c[2])
    m_pfl = pelvis_mask & (centroids[:, 2] >= pz) & is_left
    m_pfr = pelvis_mask & (centroids[:, 2] >= pz) & is_right
    m_pbl = pelvis_mask & (centroids[:, 2] < pz) & is_left
    m_pbr = pelvis_mask & (centroids[:, 2] < pz) & is_right
    tet_group[m_pfl] = GROUP_INDEX["trunk_front_l"]
    tet_group[m_pfr] = GROUP_INDEX["trunk_front_r"]
    tet_group[m_pbl] = GROUP_INDEX["trunk_back_l"]
    tet_group[m_pbr] = GROUP_INDEX["trunk_back_r"]

    trunk_mask = torso_mask | pelvis_mask
    tet_fibre[trunk_mask] = axes["spine"]
    trunk_z = float(_weighted_center(centroids, tet_vol, trunk_mask)[2])
    flank_mask = trunk_mask & (np.abs(centroids[:, 0]) > FLANK_X_MIN_M)
    cw_mask = flank_mask & (m_tfl | m_tbr | m_pfl | m_pbr)
    ccw_mask = flank_mask & (m_tfr | m_tbl | m_pfr | m_pbl)
    tet_fibre[cw_mask] = _pelvis_oblique_fibres(centroids[cw_mask], (0.0, trunk_z), +1.0, FLANK_OBLIQUE_RAD)
    tet_fibre[ccw_mask] = _pelvis_oblique_fibres(centroids[ccw_mask], (0.0, trunk_z), -1.0, FLANK_OBLIQUE_RAD)

    # 4. Left & right arms (parts 3 & 4): upper vs lower half around arm centerline
    # perpendicular to arm axis (using projected height relative to arm axis).
    for part_id, side, ax_key in (
        (PART_ARM_L, "l", "arm_l"),
        (PART_ARM_R, "r", "arm_r"),
    ):
        am = tet_part == part_id
        ac = _weighted_center(centroids, tet_vol, am)
        ax = axes[ax_key]
        # Upward normal orthogonal to the arm axis in the world Y plane
        up_perp = _unit(np.array([0.0, 1.0, 0.0]) - float(ax[1]) * ax)
        signed_h = (centroids[am] - ac) @ up_perp
        idx = np.where(am)[0]
        tet_group[idx[signed_h >= 0.0]] = GROUP_INDEX[f"arm_{side}_upper"]
        tet_group[idx[signed_h < 0.0]] = GROUP_INDEX[f"arm_{side}_lower"]
        tet_fibre[am] = ax

    # 5. Left & right legs (parts 5 & 6): front vs back half around leg weighted Z center.
    for part_id, side, ax_key in (
        (PART_LEG_L, "l", "leg_l"),
        (PART_LEG_R, "r", "leg_r"),
    ):
        lm = tet_part == part_id
        lc = _weighted_center(centroids, tet_vol, lm)
        ax = axes[ax_key]
        fwd_perp = _unit(np.array([0.0, 0.0, 1.0]) - float(ax[2]) * ax)
        signed_f = (centroids[lm] - lc) @ fwd_perp
        idx = np.where(lm)[0]
        tet_group[idx[signed_f >= 0.0]] = GROUP_INDEX[f"leg_{side}_front"]
        tet_group[idx[signed_f < 0.0]] = GROUP_INDEX[f"leg_{side}_back"]
        tet_fibre[lm] = ax

    # Verify unit fibre lengths
    fnorms = np.linalg.norm(tet_fibre, axis=-1, keepdims=True)
    tet_fibre = tet_fibre / fnorms

    n_groups = len(GROUP_NAMES)
    counts = np.zeros(n_groups, dtype=np.int32)
    vols = np.zeros(n_groups, dtype=np.float64)
    mean_fibres = np.zeros((n_groups, 3), dtype=np.float64)
    for g in range(n_groups):
        gm = tet_group == g
        counts[g] = int(gm.sum())
        vols[g] = float(tet_vol[gm].sum())
        mf = (tet_fibre[gm] * tet_vol[gm, None]).sum(axis=0)
        mean_fibres[g] = _unit(mf)

    return MuscleMap(
        group_names=GROUP_NAMES,
        group_roles=GROUP_ROLES,
        tet_group=tet_group,
        tet_fibre=tet_fibre.astype(np.float32),
        tet_part=tet_part,
        tet_volume=tet_vol.astype(np.float32),
        group_tet_counts=counts,
        group_volumes=vols.astype(np.float32),
        group_mean_fibres=mean_fibres.astype(np.float32),
    )


def load_muscle_map(path: str | Path = DEFAULT_OUT_PATH) -> MuscleMap:
    """Load a previously saved ``boop_muscles.npz`` muscle map."""
    d = np.load(path)
    return MuscleMap(
        group_names=tuple(str(s) for s in d["group_names"].tolist()),
        group_roles=tuple(str(s) for s in d["group_roles"].tolist()),
        tet_group=np.asarray(d["tet_group"], dtype=np.int32),
        tet_fibre=np.asarray(d["tet_fibre"], dtype=np.float32),
        tet_part=np.asarray(d["tet_part"], dtype=np.int8),
        tet_volume=np.asarray(d["tet_volume"], dtype=np.float32),
        group_tet_counts=np.asarray(d["group_tet_counts"], dtype=np.int32),
        group_volumes=np.asarray(d["group_volumes"], dtype=np.float32),
        group_mean_fibres=np.asarray(d["group_mean_fibres"], dtype=np.float32),
    )


def format_markdown_table(mmap: MuscleMap) -> str:
    """Format a Markdown summary table of all muscle groups."""
    lines = [
        "| ID | Group | Parts | Tets | Vol (L) | Mean Fibre `(x, y, z)` | Role |",
        "|---:|---|---|---:|---:|---|---|",
    ]
    part_labels = ("head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r")
    for g, name in enumerate(mmap.group_names):
        gm = mmap.tet_group == g
        pids = sorted(int(p) for p in np.unique(mmap.tet_part[gm]))
        pstr = "+".join(part_labels[p] for p in pids)
        f = mmap.group_mean_fibres[g]
        lines.append(
            f"| {g} | `{name}` | {pstr} | {int(mmap.group_tet_counts[g]):,} | "
            f"{float(mmap.group_volumes[g]) * 1e3:.3f} | "
            f"`({f[0]:+.3f}, {f[1]:+.3f}, {f[2]:+.3f})` | {mmap.group_roles[g]} |"
        )
    passive_n = int((mmap.tet_group < 0).sum())
    passive_v = float(mmap.tet_volume[mmap.tet_group < 0].sum()) * 1e3
    active_n = int((mmap.tet_group >= 0).sum())
    active_v = float(mmap.tet_volume[mmap.tet_group >= 0].sum()) * 1e3
    lines.append(
        f"| — | *passive skull* | head (`y>{NECK_Y_MAX:.3f}`) | {passive_n:,} | "
        f"{passive_v:.3f} | — | Soft expressive head & cheeks |"
    )
    lines.append(
        f"| **Total** | **14 groups + passive** | all 7 parts | **{active_n + passive_n:,}** | "
        f"**{active_v + passive_v:.3f}** | — | Active: {active_n:,} tets ({active_v:.3f} L) |"
    )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build Boop's deterministic 14-group muscle map.")
    ap.add_argument("--mesh", type=Path, default=DEFAULT_MESH_PATH)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT_PATH)
    args = ap.parse_args(argv)

    mmap = build_muscle_map(args.mesh)
    saved = mmap.save(args.out)
    print(f"Saved {mmap.num_groups} muscle groups to {saved} ({saved.stat().st_size:,} bytes)\n")
    print(format_markdown_table(mmap))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
