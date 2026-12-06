# Neon M0 Work Log — Boop Tetrahedral Mesh

## Overview

Designed and generated **Boop**, an original chunky, friendly soft-body character
(`0.400 m` tall), along with its deterministic procedural tetrahedral mesh
generator, main (`~3,000` verts) and fallback (`~2,200` verts) meshes, pose-rig
and facial-anchor metadata, CPU-only preview renders, and automated NumPy-only
pytest verification suite.

All work ran strictly on CPU (no GPU, CUDA, WebGL, or browser processes).

## Character Design Decisions

- **Coordinate convention:** metres, `+Y` up, feet resting on `y = 0`, centred
  on `x = z = 0`, facing `+Z`. Following standard right-handed Y-up convention,
  character's left (`arm_l`, `leg_l`, `eye_l`, `hand_l`, `foot_l`) is `+X` and
  character's right (`arm_r`, `leg_r`, `eye_r`, `hand_r`, `foot_r`) is `-X`.
- **Silhouette & proportions (`assets/boop/sdf.py`):** composed purely of
  smoothly blended signed-distance primitives (ellipsoids, tapered capsules,
  and a smooth sole intersection plane `smax(d_body, -y, k_sole_cut)`):
  - **Head:** big expressive rounded head (`0.172 m` wide × `0.144 m` tall ×
    `0.156 m` deep) with subtly fuller lower cheeks so it reads as an adorable
    stylised figure from all angles without thin ears or fragile protrusions.
  - **Neck:** compact, thick tapered capsule (`~77 mm` minimum diameter) so
    head-to-shoulder clearance stays large while keeping ample interior volume
    for tearing.
  - **Torso & pelvis:** plump, smooth pear-shaped trunk with soft belly fullness.
  - **Limbs & rest pose:** open, friendly A-pose arms (`~18°` below horizontal,
    `~69 mm` minimum diameter) and confident splayed A-stance legs (`~72 mm`
    minimum diameter) ending in forward-rounded chunky feet with flat-ish soles
    resting on `y = 0`.
  - **Scoped smooth unions:** smooth unions are scoped to directly adjacent
    anatomical pairs (`torso<->pelvis`, `torso<->neck<->head`, `torso<->arms`,
    `core<->legs`) to eliminate armpit/crotch webbing and keep every non-adjacent
    gap cleanly above `25 mm` (and every `>= 3`-hop surface vertex separation
    above `20 mm`, preventing unintended Fact 9 rest exclusions).
- **Face anchors (`assets/boop/generate_boop.py`):** placed by raycasting from
  `head_centre` onto the actual head boundary triangles and embedding `0.5 mm`
  inward into head tets so all four barycentric weights lie in `[0, 1]`. Each
  of `eye_l`, `eye_r`, and `mouth` includes `*_right` and `*_up` tangent anchors
  (`~12 mm` separation) so the client renderer can rebuild an orthonormal,
  outward-facing (`+Z`) local frame as the head deforms.

## Mesher & Licence (for `NOTICE`)

- **Mesher used:** Original in-repo pure Python/NumPy/SciPy implementation of
  **body-centred cubic (BCC) lattice isosurface stuffing** following the
  algorithm of Francois Labelle & Jonathan Richard Shewchuk (2007),
  *"Isosurface Stuffing: Fast Tetrahedral Meshes with Good Dihedral Angles"*,
  ACM Transactions on Graphics (SIGGRAPH 2007).
- **Implementation:** `assets/boop/mesher.py` (Apache-2.0, original project
  code; zero third-party mesher binaries or GPL/AGPL dependencies).
- **Runtime dependencies:** NumPy and SciPy for mesh generation; Pillow is
  imported lazily only when `--preview-dir` is passed. `tests/assets/test_boop_mesh.py`
  uses stdlib, NumPy, and pytest only.
- **Key details:**
  - Symmetric BCC lattice (`x -> -x` invariant) with Labelle-Shewchuk warping
    constants `alpha_long = 0.24999`, `alpha_short = 0.40173`, and a symmetric
    total-order stencil cutting rule so shared quad faces always conform.
  - Largest face-connected component extraction + non-manifold pinch check.
  - Symmetry-preserving quality-guarded smoothing: surface tangential
    equalization + SDF Newton projection (preserving flat soles on `y = 0`),
    interior Laplacian smoothing, monotonic extreme-edge length polish, and
    worst-dihedral polish.
  - Deterministic spacing calibration (`--target-verts N`) via bracketed
    bisection so future milestones (e.g. M2 tearing base-mesh sizing) can
    regenerate any target vertex count reproducibly.

## Visual & Quality Iterations

1. **v1:** Initial mesh hit 3,004 / 2,207 verts and clean dihedrals (`16.9°–155.2°`),
   but preview inspection caught arm part labels bleeding onto the outer head
   and hips, a slightly tall neck, and sole-rim shrinking during flat-sole
   clamping (edge ratio `5.22` / `7.23`).
2. **v2:** Fixed part classification, compacted the neck, enlarged the head,
   and removed premature rim clamping on `y = 0`. Edge ratio dropped to `2.44` /
   `2.60`, dihedrals tightened to `19.9°–148.2°`, and silhouette read cleanly;
   gap check caught armpit-to-pelvis adjacency and `17.2 mm` inner-thigh gap.
3. **v3–v5:** Widened leg stance slightly, scoped SDF smooth-unions to adjacent
   parts (removing armpit webbing), tucked hip capsules smoothly inside the
   pelvis contour, fixed the lower-hand arm-label band, and made the extreme-edge
   polish strictly monotonic. Edge ratio dropped to `2.29` / `2.15`.
4. **v6 (final):** Nudged leg stance by `2–3 mm` and tightened waist/shoulder/hip
   part splits (`waist_split_y = 0.132`, `shoulder_split_x = 0.082`,
   `hip_split_y = 0.082`). All quality gates passed on both meshes with healthy
   margins, and all four preview renders (`front.png`, `side.png`,
   `three_quarter.png`, `top.png`, 55–89 KB each) confirm a cute, balanced,
   chunky silhouette with flat soles on `y = 0`.

## Measured Statistics

| Metric | `boop.npz` (main) | `boop_fallback.npz` (fallback) | Gate |
|---|---:|---:|---|
| Vertices | 3,004 | 2,199 | 2,700–3,300 / 2,000–2,400 |
| Tetrahedra | 12,660 | 9,002 | ~11,000 / proportional |
| Surface triangles | 3,052 | 2,368 | closed manifold, single component |
| BCC lattice spacing | 18.37 mm | 20.54 mm | calibrated deterministically |
| Height (`y` range) | 0.4000 m (`[0, 0.400]`) | 0.4000 m (`[0, 0.400]`) | ~0.40 m, feet on `y = 0` |
| Volume / Mass (`1000 kg/m³`) | 5.763 L / 5.763 kg | 5.739 L / 5.739 kg | positive |
| Min tet signed volume | `8.493e-8 m³` | `8.784e-8 m³` | `> 0` (zero inverted/degenerate) |
| Dihedral angles | `17.87° – 157.03°` | `16.94° – 145.50°` | within `10° – 165°` |
| Surface edge min / mean / max | `9.14 / 14.24 / 18.95 mm` | `9.49 / 16.13 / 21.57 mm` | uniform |
| Surface edge ratio (`max / min`) | **2.074** | **2.274** | `<= 2.5` |
| Largest surface-tri AABB extent | 18.94 mm | 21.38 mm | uniform (Fact 10) |
| Smallest non-adjacent rest gap | **25.86 mm** (`pelvis__arm_l`) | **26.78 mm** (`pelvis__arm_l`) | `>= 25 mm` |
| Head-to-arm rest gap | 44.38 mm | 44.61 mm | `>= 25 mm` |
| Leg-to-leg rest gap | 51.24 mm | 46.67 mm | `>= 25 mm` |
| Min `>= 3`-hop surface vertex sep | 20.53 mm | 24.28 mm | `> 20 mm` (Fact 9) |
| Min limb thickness | **68.58 mm (4.82× edge)** | **68.59 mm (4.25× edge)** | `>= 4×` mean edge |
| Interior verts per limb (`arm`/`leg`) | 97 / 104 per side | 67 / 74 per side | interior volume for tearing |
| Left-right symmetry (RMS / max) | `0.0068 mm / 0.2653 mm` | `0.0000 mm / 0.0000 mm` | left-right symmetric |
| Flat sole vertices (`y <= 2 mm`) | 11 L / 11 R | 9 L / 9 R | flat-ish soles |

## Deliverables Created

- `assets/boop/__init__.py`
- `assets/boop/sdf.py`
- `assets/boop/mesher.py`
- `assets/boop/preview.py`
- `assets/boop/generate_boop.py`
- `assets/boop/boop.npz` & `assets/boop/boop.json`
- `assets/boop/boop_fallback.npz` & `assets/boop/boop_fallback.json`
- `assets/boop/preview/front.png`, `side.png`, `three_quarter.png`, `top.png`
- `tests/assets/test_boop_mesh.py`
- `docs/worklog/neon-m0.md`

## Notes for Orchestrator & Fable

- **`NOTICE` update requested:** No external mesher library was vendored or
  used; the mesher is an original Apache-2.0 NumPy/SciPy implementation of the
  Labelle & Shewchuk (2007) BCC isosurface-stuffing algorithm. Credit NumPy
  (BSD-3-Clause), SciPy (BSD-3-Clause), Pillow (MIT-CMU, preview rendering
  only), and cite Labelle & Shewchuk (2007) in `NOTICE` as appropriate.
- **Mesh interchange for Fable:** `verts` (`float32`, `N×3`), `tets` (`int32`,
  `M×4`, positive `dot(cross(b-a, c-a), d-a) > 0`), `surf_tris` (`int32`,
  `F×3`, outward CCW), `tet_part` (`int8`, `M`, indexed into `part_names` in
  the sibling `.json`).
- **Regenerating other sizes (M2 tearing):** run
  `python assets/boop/generate_boop.py --target-verts <N> --output <path.npz>`.
