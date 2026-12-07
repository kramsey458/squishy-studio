# SPDX-License-Identifier: Apache-2.0
"""Export NeDO checkpoint weights and tetrahedral mesh data to compact binary files
for the WebGPU solver, and optionally generate PyTorch CPU reference test vectors.

Derived work following third_party/nedo/nedo/nn/network.py, nedo/nn/fused.py,
nedo/model.py, and nedo/energy/tet.py (Apache-2.0, see NOTICE).

Runs in pure NumPy + Python stdlib (no PyTorch, Warp, or trimesh required) for
`--no-refs` preview builds, and uses PyTorch when generating CPU reference vectors.
"""
from __future__ import annotations

import argparse
import collections
import io
import json
import math
import pickle
import zipfile
from pathlib import Path
from typing import Any

import numpy as np

ANCHOR_ORDER = (
    "head_centre",
    "eye_l",
    "eye_l_right",
    "eye_l_up",
    "eye_r",
    "eye_r_right",
    "eye_r_up",
    "mouth",
    "mouth_right",
    "mouth_up",
)

_TORCH_DTYPE_MAP = {
    "FloatStorage": np.float32,
    "DoubleStorage": np.float64,
    "HalfStorage": np.float16,
    "IntStorage": np.int32,
    "LongStorage": np.int64,
    "ShortStorage": np.int16,
    "ByteStorage": np.uint8,
    "CharStorage": np.int8,
    "BoolStorage": np.bool_,
}


def _load_pt_numpy(checkpoint_path: Path) -> dict[str, Any]:
    """Read a PyTorch zip checkpoint directly with stdlib zipfile + pickle + NumPy."""
    with zipfile.ZipFile(checkpoint_path, "r") as zf:
        names = zf.namelist()
        pkl_name = next(n for n in names if n.endswith("/data.pkl") or n == "data.pkl")
        prefix = pkl_name[: -len("data.pkl")]
        storages: dict[str, np.ndarray] = {}

        def _rebuild_tensor_v2(storage, storage_offset, size, stride, requires_grad, backward_hooks):
            arr = storage
            n_elem = int(np.prod(size)) if size else 1
            if not size:
                return np.array(arr[storage_offset])
            # Standard contiguous or strided slice from flat 1D storage
            itemsize = arr.dtype.itemsize
            byte_strides = tuple(int(s) * itemsize for s in stride)
            view = np.lib.stride_tricks.as_strided(
                arr[storage_offset:], shape=tuple(int(d) for d in size), strides=byte_strides
            )
            return np.ascontiguousarray(view)

        class _StorageMarker:
            def __init__(self, dtype):
                self.dtype = dtype

        class _Unpickler(pickle.Unpickler):
            def find_class(self, module, name):
                if module == "collections" and name == "OrderedDict":
                    return collections.OrderedDict
                if module == "torch._utils" and name == "_rebuild_tensor_v2":
                    return _rebuild_tensor_v2
                if module == "torch" and name in _TORCH_DTYPE_MAP:
                    return _StorageMarker(_TORCH_DTYPE_MAP[name])
                if module == "builtins":
                    return super().find_class(module, name)
                raise pickle.UnpicklingError(f"Unsupported checkpoint class: {module}.{name}")

            def persistent_load(self, saved_id):
                assert isinstance(saved_id, tuple) and saved_id[0] == "storage"
                _, marker, key, _location, count = saved_id
                if key not in storages:
                    raw = zf.read(f"{prefix}data/{key}")
                    storages[key] = np.frombuffer(raw, dtype=marker.dtype, count=int(count)).copy()
                return storages[key]

        data = _Unpickler(io.BytesIO(zf.read(pkl_name))).load()
        return data


def _spread_bits_10_np(n: np.ndarray) -> np.ndarray:
    n = (n | (n << 16)) & 0x030000FF
    n = (n | (n << 8)) & 0x0300F00F
    n = (n | (n << 4)) & 0x030C30C3
    n = (n | (n << 2)) & 0x09249249
    return n


def morton_mesh_permutation_np(rest: np.ndarray, cells: np.ndarray):
    lo = rest.min(axis=0)
    span = np.maximum(rest.max(axis=0) - lo, np.float32(1e-6))
    q = np.clip((rest - lo) / span * np.float32(1023.0), np.float32(0.0), np.float32(1023.0)).astype(np.int64)
    code = _spread_bits_10_np(q[:, 0]) | (_spread_bits_10_np(q[:, 1]) << 1) | (_spread_bits_10_np(q[:, 2]) << 2)
    perm = np.argsort(code, kind="stable").astype(np.int64)
    inv_perm = np.empty_like(perm)
    inv_perm[perm] = np.arange(len(perm), dtype=np.int64)
    cell_order = np.argsort(inv_perm[cells].min(axis=1), kind="stable").astype(np.int64)
    return perm, inv_perm, cell_order


def _unique_edges_np(cells: np.ndarray) -> np.ndarray:
    n = cells.shape[1]
    pairs = np.concatenate([cells[:, [i, j]] for i in range(n) for j in range(i + 1, n)], axis=0)
    pairs = np.sort(pairs, axis=1)
    return np.unique(pairs, axis=0)


def pack_fused_weights_from_state_dict(state_dict: dict[str, np.ndarray], net_cfg: dict[str, Any]) -> tuple[bytes, bytes, dict]:
    width = int(net_cfg.get("width", 96))
    depth = int(net_cfg.get("depth", 1))
    initial_scale = float(net_cfg.get("initial_scale", 1e-4))
    if width != 96 or depth != 1:
        raise ValueError(f"Requires width=96, depth=1; got {width}, {depth}")

    def get(k: str) -> np.ndarray:
        v = state_dict[k]
        return v.detach().cpu().numpy() if hasattr(v, "detach") else np.asarray(v)

    def fold_w(w_key: str, k_pad=None, out_pad=None, scale_key=None) -> np.ndarray:
        w = get(w_key).astype(np.float64)
        if scale_key is not None:
            w = w * get(scale_key).astype(np.float64)[None, :]
        out_dim, in_dim = w.shape
        buf = np.zeros((out_pad or out_dim, k_pad or in_dim), dtype=np.float64)
        buf[:out_dim, :in_dim] = w
        return buf.astype(np.float32)

    def fold_b(b_key: str, w_key: str, out_pad=None, norm_bias_key=None) -> np.ndarray:
        b = get(b_key).astype(np.float64)
        if norm_bias_key is not None:
            b = b + get(norm_bias_key).astype(np.float64) @ get(w_key).astype(np.float64).T
        buf = np.zeros((out_pad or len(b),), dtype=np.float64)
        buf[:len(b)] = b
        return buf.astype(np.float32)

    tensors = [
        ("W1", fold_w("input_encoder.0.weight", k_pad=12, out_pad=96)),
        ("B1", fold_b("input_encoder.0.bias", "input_encoder.0.weight", out_pad=96)),
        ("W2", fold_w("input_encoder.2.weight", k_pad=96, out_pad=96)),
        ("B2", fold_b("input_encoder.2.bias", "input_encoder.2.weight", out_pad=96)),
        ("GAMMA1", get("blocks.0.norm1.weight").astype(np.float32)),
        ("BETA1", get("blocks.0.norm1.bias").astype(np.float32)),
        ("P", fold_w("blocks.0.projection.weight", k_pad=96, out_pad=96)),
        ("BP", fold_b("blocks.0.projection.bias", "blocks.0.projection.weight", out_pad=96)),
        ("W3", fold_w("blocks.0.mlp.0.weight", k_pad=96, out_pad=384, scale_key="blocks.0.norm2.weight")),
        ("B3", fold_b("blocks.0.mlp.0.bias", "blocks.0.mlp.0.weight", out_pad=384, norm_bias_key="blocks.0.norm2.bias")),
        ("W4", fold_w("blocks.0.mlp.2.weight", k_pad=384, out_pad=96)),
        ("B4", fold_b("blocks.0.mlp.2.bias", "blocks.0.mlp.2.weight", out_pad=96)),
        ("D1", fold_w("direction_head.0.weight", k_pad=96, out_pad=96, scale_key="output_norm.weight")),
        ("BD1", fold_b("direction_head.0.bias", "direction_head.0.weight", out_pad=96, norm_bias_key="output_norm.bias")),
        ("D2", fold_w("direction_head.2.weight", k_pad=96, out_pad=4)),
        ("BD2", fold_b("direction_head.2.bias", "direction_head.2.weight", out_pad=4)),
        ("S1", fold_w("scale_head.0.weight", k_pad=96, out_pad=96, scale_key="output_norm.weight")),
        ("BS1", fold_b("scale_head.0.bias", "scale_head.0.weight", out_pad=96, norm_bias_key="output_norm.bias")),
        ("S2", fold_w("scale_head.2.weight", k_pad=96, out_pad=4)),
        ("BS2", fold_b("scale_head.2.bias", "scale_head.2.weight", out_pad=4)),
    ]

    fp32_chunks, fp16_chunks = [], []
    layout = {}
    offset = 0
    for name, arr in tensors:
        flat32 = np.ascontiguousarray(arr, dtype=np.float32).ravel()
        assert flat32.size % 4 == 0
        layout[name] = {
            "offset": offset,
            "vec4Offset": offset // 4,
            "count": int(flat32.size),
            "shape": list(arr.shape),
        }
        fp32_chunks.append(flat32.tobytes())
        fp16_chunks.append(flat32.astype(np.float16).tobytes())
        offset += int(flat32.size)
    layout["TOTAL_FLOATS"] = offset
    layout["EPS"] = 1e-5
    layout["INITIAL_SCALE"] = initial_scale
    return b"".join(fp32_chunks), b"".join(fp16_chunks), layout


def build_mesh_bundle(
    npz_path: Path,
    *,
    json_path: Path | None = None,
    young_modulus: float = 80000.0,
    poisson_ratio: float = 0.4,
    density: float = 1000.0,
    morton: bool = True,
) -> dict:
    data = np.load(npz_path)
    rest_orig = np.ascontiguousarray(data["verts"], dtype=np.float32)
    tets_orig = np.ascontiguousarray(data["tets"], dtype=np.int64)
    n_verts = len(rest_orig)

    if morton:
        perm, inv_perm, tet_order = morton_mesh_permutation_np(rest_orig, tets_orig)
        rest = np.ascontiguousarray(rest_orig[perm], dtype=np.float32)
        tets = np.ascontiguousarray(inv_perm[tets_orig][tet_order], dtype=np.int64)
    else:
        perm = np.arange(n_verts, dtype=np.int64)
        inv_perm = perm.copy()
        tet_order = np.arange(len(tets_orig), dtype=np.int64)

    corners = rest[tets]  # (T, 4, 3)
    dm = np.transpose(corners[:, 1:] - corners[:, :1], (0, 2, 1))  # (T, 3, 3)
    dm64 = dm.astype(np.float64)
    tet_vol = (np.linalg.det(dm64) / 6.0).astype(np.float32)
    tet_dm_inv = np.ascontiguousarray(np.linalg.inv(dm64).astype(np.float32))

    vertex_volume = np.zeros(n_verts, dtype=np.float32)
    for corner in range(4):
        np.add.at(vertex_volume, tets[:, corner], tet_vol / np.float32(4.0))
    vertex_mass = (vertex_volume * np.float32(density)).astype(np.float32)

    # Boundary faces in Morton vertex order (same winding rule as TetModelBuilder)
    face_idx = np.array([[0, 2, 1], [0, 3, 2], [0, 1, 3], [1, 2, 3]], dtype=np.int64)
    all_faces = tets[:, face_idx].reshape(-1, 3)
    sorted_faces = np.sort(all_faces, axis=1)
    _, inverse, counts = np.unique(sorted_faces, axis=0, return_inverse=True, return_counts=True)
    faces = all_faces[counts[inverse] == 1]

    surf_edges = _unique_edges_np(faces)
    graph_edges = _unique_edges_np(tets)

    # 1-ring graph CSR (undirected edges + self loops, matching _MeshGraph)
    loops = np.tile(np.arange(n_verts, dtype=np.int64), (2, 1))
    edges = np.concatenate((graph_edges.T, graph_edges.T[::-1], loops), axis=1)
    sources, destinations = edges[0], edges[1]
    order = np.argsort(destinations, kind="stable")
    graph_neighbors = sources[order].astype(np.uint32)
    deg = np.bincount(destinations, minlength=n_verts).astype(np.uint32)
    graph_row_ptr = np.concatenate((np.zeros(1, dtype=np.uint32), np.cumsum(deg, dtype=np.uint32)))

    tets_np = tets.astype(np.uint32)
    v_tet_lists: list[list[int]] = [[] for _ in range(n_verts)]
    for t in range(len(tets_np)):
        for c in range(4):
            v_tet_lists[int(tets_np[t, c])].append(t * 4 + c)
    v_tet_ptr = np.zeros(n_verts + 1, dtype=np.uint32)
    v_tet_slots_list: list[int] = []
    for v in range(n_verts):
        v_tet_ptr[v + 1] = v_tet_ptr[v] + len(v_tet_lists[v])
        v_tet_slots_list.extend(v_tet_lists[v])
    v_tet_slots = np.asarray(v_tet_slots_list, dtype=np.uint32)

    faces_np = faces.astype(np.uint32)
    surf_edges_np = surf_edges.astype(np.uint32)
    surf_verts_np = np.unique(faces_np.ravel()).astype(np.uint32)

    # Compact render surface (matching server/toy_backend.py & PROTOCOL.md §2.2)
    if "surf_tris" in data:
        surf_tris_orig = np.ascontiguousarray(data["surf_tris"], dtype=np.int64)
    else:
        surf_tris_orig = perm[faces].astype(np.int64)
    surf_vert_ids_orig = np.unique(surf_tris_orig.reshape(-1)).astype(np.uint32)
    global_to_surf = np.full(n_verts, -1, dtype=np.int32)
    global_to_surf[surf_vert_ids_orig] = np.arange(len(surf_vert_ids_orig), dtype=np.int32)
    surf_tris_compact = global_to_surf[surf_tris_orig].astype(np.uint32)
    surf_vert_morton = inv_perm[surf_vert_ids_orig].astype(np.uint32)
    surf_rest_compact = np.ascontiguousarray(rest_orig[surf_vert_ids_orig], dtype=np.float32)

    # Optional part labels & face anchors from boop.npz + boop.json
    if json_path is None:
        cand_json = npz_path.with_suffix(".json")
        if cand_json.is_file():
            json_path = cand_json
    boop_meta = json.loads(json_path.read_text(encoding="utf-8")) if json_path and json_path.is_file() else {}
    part_names = list(boop_meta.get("part_names", ["head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r"]))
    if "tet_part" in data:
        tet_part_orig = np.ascontiguousarray(data["tet_part"], dtype=np.int64)
        tet_part_morton = np.ascontiguousarray(tet_part_orig[tet_order], dtype=np.uint32)
        votes = np.zeros((n_verts, len(part_names)), dtype=np.float32)
        for col in range(4):
            np.add.at(votes, (tets_orig[:, col], tet_part_orig), 1.0)
        vert_part_orig = votes.argmax(axis=1).astype(np.uint8)
        surf_part_compact = vert_part_orig[surf_vert_ids_orig].astype(np.uint8)
    else:
        tet_part_orig = np.zeros(len(tets_orig), dtype=np.int64)
        tet_part_morton = np.zeros(len(tets_orig), dtype=np.uint32)
        surf_part_compact = np.zeros(len(surf_vert_ids_orig), dtype=np.uint8)

    part_masses = [
        float(tet_vol[tet_part_morton == pi].sum() * np.float64(density))
        for pi in range(len(part_names))
    ]

    # Canonical limb bones (seam centroid -> extremity centroid, Morton vertex indices)
    limb_bones: dict[str, dict[str, Any]] = {}
    vsets = boop_meta.get("vertex_sets", {})
    if "tet_part" in data and vsets:
        part_vert_sets = {
            part_names[pi]: set(np.unique(tets_orig[tet_part_orig == pi]).tolist())
            for pi in range(len(part_names))
        }
        bone_specs = (
            ("arm_l", "torso", "hand_l"),
            ("arm_r", "torso", "hand_r"),
            ("leg_l", "pelvis", "foot_l"),
            ("leg_r", "pelvis", "foot_r"),
        )
        for limb, parent, tip_key in bone_specs:
            if limb in part_vert_sets and parent in part_vert_sets and tip_key in vsets:
                seam_orig = sorted(part_vert_sets[limb] & part_vert_sets[parent])
                tip_orig = sorted(int(v) for v in vsets[tip_key])
                if seam_orig and tip_orig:
                    p_root = rest_orig[seam_orig].mean(axis=0, dtype=np.float64)
                    p_tip = rest_orig[tip_orig].mean(axis=0, dtype=np.float64)
                    limb_bones[limb] = {
                        "part": limb,
                        "parent": parent,
                        "root_verts_morton": [int(inv_perm[v]) for v in seam_orig],
                        "tip_verts_morton": [int(inv_perm[v]) for v in tip_orig],
                        "rest_length": float(np.linalg.norm(p_tip - p_root)),
                    }

    anchors_morton = []
    if "anchors" in boop_meta:
        for name in ANCHOR_ORDER:
            a_info = boop_meta["anchors"][name]
            orig_tet = tets_orig[int(a_info["tet"])]
            verts_m = [int(inv_perm[int(v)]) for v in orig_tet]
            bary = [float(b) for b in a_info["bary"]]
            anchors_morton.append({"name": name, "verts_morton": verts_m, "bary": bary})

    mu = young_modulus / (2.0 * (1.0 + poisson_ratio))
    lam = young_modulus * poisson_ratio / ((1.0 + poisson_ratio) * (1.0 - 2.0 * poisson_ratio)) + mu

    return {
        "perm": perm.astype(np.uint32),
        "inv_perm": inv_perm.astype(np.uint32),
        "rest": rest,
        "tets": tets_np,
        "tet_part": tet_part_morton,
        "tet_dm_inv": tet_dm_inv,
        "tet_vol": tet_vol,
        "vertex_mass": vertex_mass,
        "graph_row_ptr": graph_row_ptr,
        "graph_neighbors": graph_neighbors,
        "v_tet_ptr": v_tet_ptr,
        "v_tet_slots": v_tet_slots,
        "faces": faces_np,
        "surf_edges": surf_edges_np,
        "surf_verts": surf_verts_np,
        "surf_vert_morton": surf_vert_morton,
        "surf_tris_compact": surf_tris_compact,
        "surf_rest_compact": surf_rest_compact,
        "surf_part_compact": surf_part_compact,
        "part_names": part_names,
        "part_masses": part_masses,
        "limb_bones": limb_bones,
        "anchors": anchors_morton,
        "mu": float(mu),
        "lam": float(lam),
    }


def _write_reference_vectors(out_dir: Path, checkpoint_path: Path, boop: dict) -> None:
    """Generate PyTorch CPU FP32 reference test vectors for Rungs 2-4."""
    import torch
    import torch.nn as nn

    class _History:
        def __init__(self, last_gradient, last_update, log_scale):
            self.last_gradient = last_gradient
            self.last_update = last_update
            self.log_scale = log_scale

    class _MeshGraph:
        def __init__(self, row_ptr, neighbors):
            self.row_ptr = row_ptr
            self.neighbors = neighbors

        def neighbor_mean(self, values: torch.Tensor) -> torch.Tensor:
            mean = nn.functional.embedding_bag(
                self.neighbors, values.flatten(1).float(), self.row_ptr,
                mode="mean", include_last_offset=True,
            )
            return mean.to(values.dtype).reshape_as(values)

    class _MeanGraphBlock(nn.Module):
        def __init__(self, width: int):
            super().__init__()
            self.norm1 = nn.LayerNorm(width)
            self.projection = nn.Linear(width, width)
            self.norm2 = nn.LayerNorm(width)
            self.mlp = nn.Sequential(nn.Linear(width, 4 * width), nn.GELU(), nn.Linear(4 * width, width))

        def forward(self, x: torch.Tensor, graph: _MeshGraph) -> torch.Tensor:
            mean = graph.neighbor_mean(self.norm1(x))
            x = x + self.projection(mean)
            return x + self.mlp(self.norm2(x))

    class _ReferenceLearnedOptimizer(nn.Module):
        def __init__(self, width: int = 96, depth: int = 1, initial_scale: float = 1e-4):
            super().__init__()
            self.width = width
            self.depth = depth
            self.initial_scale = initial_scale
            self.min_log_scale = math.log(1e-6)
            self.input_encoder = nn.Sequential(nn.Linear(9, width), nn.SiLU(), nn.Linear(width, width))
            self.blocks = nn.ModuleList(_MeanGraphBlock(width) for _ in range(depth))
            self.output_norm = nn.LayerNorm(width)
            self.direction_head = nn.Sequential(nn.Linear(width, width), nn.SiLU(), nn.Linear(width, 3))
            self.scale_head = nn.Sequential(nn.Linear(width, width), nn.SiLU(), nn.Linear(width, 3))

        def forward(self, *, gradient: torch.Tensor, history: _History, pinned: torch.Tensor, graph: _MeshGraph):
            mask = pinned[None, :, None]
            raw_gradient = gradient.detach().masked_fill(mask, 0)
            peak = raw_gradient.abs().amax(dim=(1, 2), keepdim=True)
            scaled = raw_gradient / torch.where(peak > 0, peak, torch.ones_like(peak))
            count = ((~pinned).sum() * raw_gradient.shape[-1]).clamp_min(1)
            mean_square = scaled.square().sum(dim=(1, 2), keepdim=True) / count
            tiny = torch.finfo(raw_gradient.dtype).tiny
            grad_rms = (peak * mean_square.clamp_min(tiny).sqrt()).clamp_min(tiny)
            upd_scale = history.log_scale.exp().clamp_min(tiny)
            soft_clip = lambda v: 10.0 * torch.tanh(v / 10.0)
            feats = torch.cat((
                soft_clip(raw_gradient / grad_rms),
                soft_clip(history.last_gradient.masked_fill(mask, 0) / grad_rms),
                soft_clip(history.last_update.masked_fill(mask, 0) / upd_scale),
            ), dim=-1)
            batch, vertices, _ = gradient.shape
            hidden = self.input_encoder(feats.flatten(0, 1))
            for block in self.blocks:
                hidden = block(hidden, graph)
            normed = self.output_norm(hidden)
            direction = torch.tanh(self.direction_head(normed)).reshape(batch, vertices, 3)
            normed = normed.reshape(batch, vertices, self.width)
            controller = 2.0 * torch.tanh(self.scale_head(normed.mean(dim=1, keepdim=True)) / 2.0) - 1.0
            log_scale = (history.log_scale + controller.to(history.log_scale.dtype)).clamp_min(self.min_log_scale)
            update = log_scale.exp() * direction
            return update, _History(raw_gradient, update, log_scale)

    def ref_tet_grad(x, inertial, mass, tets, dm_inv, vol, mu, lam, dt, gravity):
        grad = (mass[:, None] * (x - inertial)) / (dt * dt)
        grad[:, 1] = grad[:, 1] + gravity * mass
        i, j, k, l = tets[:, 0], tets[:, 1], tets[:, 2], tets[:, 3]
        ds = torch.stack((x[j] - x[i], x[k] - x[i], x[l] - x[i]), dim=-1)
        F = ds @ dm_inv
        f0, f1, f2 = F[:, :, 0], F[:, :, 1], F[:, :, 2]
        c0 = torch.cross(f1, f2, dim=-1)
        c1 = torch.cross(f2, f0, dim=-1)
        c2 = torch.cross(f0, f1, dim=-1)
        detF = (f0 * c0).sum(dim=-1, keepdim=True)
        pressure = lam * (detF - 1.0 - mu / lam)
        P = torch.stack((mu * f0 + pressure * c0, mu * f1 + pressure * c1, mu * f2 + pressure * c2), dim=-1)
        H = vol[:, None, None] * (P @ dm_inv.transpose(1, 2))
        gj, gk, gl = H[:, :, 0], H[:, :, 1], H[:, :, 2]
        gi = -gj - gk - gl
        grad.index_add_(0, i, gi)
        grad.index_add_(0, j, gj)
        grad.index_add_(0, k, gk)
        grad.index_add_(0, l, gl)
        return grad

    ckpt = torch.load(checkpoint_path, map_location="cpu", weights_only=True)
    net = _ReferenceLearnedOptimizer(**ckpt["config"]["network"]).eval()
    net.load_state_dict(ckpt["network"])
    net.min_log_scale = math.log(1e-6)

    torch.manual_seed(42)
    rest = torch.as_tensor(boop["rest"], dtype=torch.float32)
    tets = torch.as_tensor(boop["tets"].astype(np.int64), dtype=torch.long)
    dm_inv = torch.as_tensor(boop["tet_dm_inv"], dtype=torch.float32)
    vol = torch.as_tensor(boop["tet_vol"], dtype=torch.float32)
    mass = torch.as_tensor(boop["vertex_mass"], dtype=torch.float32)
    graph = _MeshGraph(
        torch.as_tensor(boop["graph_row_ptr"].astype(np.int64), dtype=torch.long),
        torch.as_tensor(boop["graph_neighbors"].astype(np.int64), dtype=torch.long),
    )
    mu, lam = boop["mu"], boop["lam"]
    dt, gravity = 1.0 / 300.0, 9.81
    n_verts = len(rest)
    pinned = torch.zeros(n_verts, dtype=torch.bool)

    y_rel = rest[:, 1] - rest[:, 1].min()
    x0 = rest.clone()
    x0[:, 1] = rest[:, 1].min() + 0.88 * y_rel
    x0[:, 0] = rest[:, 0] * 1.06 + 0.015 * torch.sin(10.0 * y_rel)
    x0[:, 2] = rest[:, 2] * 1.06 + 0.010 * torch.cos(8.0 * rest[:, 0])
    v0 = torch.zeros_like(rest)
    v0[:, 1] = -2.5 + 0.4 * torch.sin(6.0 * y_rel)
    v0[:, 0] = 0.8 * (y_rel - 0.2)

    inertial = x0 + dt * v0
    cand0 = inertial.clone()
    cand0[:, 1] -= gravity * dt * dt
    grad0 = ref_tet_grad(cand0, inertial, mass, tets, dm_inv, vol, mu, lam, dt, gravity)

    hist_lg = torch.randn(1, n_verts, 3) * 5.0
    hist_lu = torch.randn(1, n_verts, 3) * 1e-4
    hist_ls = torch.tensor([[[math.log(2e-4), math.log(1.5e-4), math.log(3e-4)]]], dtype=torch.float32)
    hist_in = _History(hist_lg, hist_lu, hist_ls)
    with torch.no_grad():
        net_update, net_hist_out = net(gradient=grad0[None], history=hist_in, pinned=pinned, graph=graph)

    def zero_history():
        return _History(
            torch.zeros(1, n_verts, 3),
            torch.zeros(1, n_verts, 3),
            torch.full((1, 1, 3), math.log(net.initial_scale)),
        )

    K = 10
    cand = cand0.clone()
    hist = zero_history()
    with torch.no_grad():
        for _ in range(K):
            g = ref_tet_grad(cand, inertial, mass, tets, dm_inv, vol, mu, lam, dt, gravity)
            upd, next_h = net(gradient=g[None], history=hist, pinned=pinned, graph=graph)
            cand = cand + upd[0]
            hist = _History(next_h.last_gradient, upd, next_h.log_scale)
    v_end = (cand - x0) / dt

    x_f, v_f = x0.clone(), v0.clone()
    hist_f = zero_history()
    with torch.no_grad():
        for _sub in range(5):
            in_f = x_f + dt * v_f
            c_f = in_f.clone()
            c_f[:, 1] -= gravity * dt * dt
            for _it in range(K):
                g = ref_tet_grad(c_f, in_f, mass, tets, dm_inv, vol, mu, lam, dt, gravity)
                upd, next_h = net(gradient=g[None], history=hist_f, pinned=pinned, graph=graph)
                c_f = c_f + upd[0]
                hist_f = _History(next_h.last_gradient, upd, next_h.log_scale)
            v_f = (c_f - x_f) / dt
            x_f = c_f

    ref_arrays = {
        "x0": x0.numpy(),
        "v0": v0.numpy(),
        "inertial": inertial.numpy(),
        "cand0": cand0.numpy(),
        "grad0": grad0.numpy(),
        "hist_lg": hist_lg[0].numpy(),
        "hist_lu": hist_lu[0].numpy(),
        "hist_ls": hist_ls[0, 0].numpy(),
        "net_update": net_update[0].numpy(),
        "net_ls_out": net_hist_out.log_scale[0, 0].numpy(),
        "substep_x_end": cand.numpy(),
        "substep_v_end": v_end.numpy(),
        "substep_ls_end": hist.log_scale[0, 0].numpy(),
        "frame_x_end": x_f.numpy(),
        "frame_v_end": v_f.numpy(),
    }
    r_chunks, r_meta = [], {}
    r_off = 0
    for name, arr in ref_arrays.items():
        a = np.ascontiguousarray(arr, dtype=np.float32)
        raw = a.tobytes()
        r_meta[name] = {"byteOffset": r_off, "byteLength": len(raw), "dtype": "float32", "shape": list(a.shape)}
        r_chunks.append(raw)
        r_off += len(raw)
    (out_dir / "ref_vectors.bin").write_bytes(b"".join(r_chunks))
    (out_dir / "ref_vectors.json").write_text(
        json.dumps({"K": K, "min_log_scale": float(math.log(1e-6)), "arrays": r_meta}, indent=2),
        encoding="utf-8",
    )


def write_bundle(out_dir: Path, checkpoint_path: Path, mesh_path: Path, *, with_refs: bool = True) -> dict[str, int]:
    out_dir.mkdir(parents=True, exist_ok=True)
    ckpt = _load_pt_numpy(checkpoint_path)
    raw32, raw16, w_layout = pack_fused_weights_from_state_dict(ckpt["network"], ckpt["config"]["network"])
    (out_dir / "nedo_weights.bin").write_bytes(raw32)
    (out_dir / "nedo_weights_f16.bin").write_bytes(raw16)
    (out_dir / "nedo_weights.json").write_text(json.dumps(w_layout, indent=2) + "\n", encoding="utf-8", newline="\n")

    boop = build_mesh_bundle(mesh_path)
    mesh_arrays = {
        "rest": boop["rest"],
        "tets": boop["tets"],
        "tet_part": boop["tet_part"],
        "tet_dm_inv": boop["tet_dm_inv"],
        "tet_vol": boop["tet_vol"],
        "vertex_mass": boop["vertex_mass"],
        "graph_row_ptr": boop["graph_row_ptr"],
        "graph_neighbors": boop["graph_neighbors"],
        "v_tet_ptr": boop["v_tet_ptr"],
        "v_tet_slots": boop["v_tet_slots"],
        "faces": boop["faces"],
        "surf_edges": boop["surf_edges"],
        "surf_verts": boop["surf_verts"],
        "perm": boop["perm"],
        "inv_perm": boop["inv_perm"],
        "surf_vert_morton": boop["surf_vert_morton"],
        "surf_tris_compact": boop["surf_tris_compact"],
        "surf_rest_compact": boop["surf_rest_compact"],
        "surf_part_compact": boop["surf_part_compact"],
    }
    chunks, arrays_meta = [], {}
    off = 0
    for name, arr in mesh_arrays.items():
        a = np.ascontiguousarray(arr)
        raw = a.tobytes()
        # Pad every array to 4-byte alignment so TypedArrays can view directly
        pad = (-len(raw)) & 3
        arrays_meta[name] = {
            "byteOffset": off,
            "byteLength": len(raw),
            "dtype": str(a.dtype),
            "shape": list(a.shape),
        }
        chunks.append(raw)
        if pad:
            chunks.append(b"\x00" * pad)
        off += len(raw) + pad

    mesh_meta = {
        "n_verts": int(len(boop["rest"])),
        "n_tets": int(len(boop["tets"])),
        "n_faces": int(len(boop["faces"])),
        "n_surf_edges": int(len(boop["surf_edges"])),
        "n_surf_verts": int(len(boop["surf_verts"])),
        "n_compact_surf_verts": int(len(boop["surf_vert_morton"])),
        "n_compact_surf_tris": int(len(boop["surf_tris_compact"])),
        "n_graph_edges": int(len(boop["graph_neighbors"])),
        "max_degree": int((boop["graph_row_ptr"][1:] - boop["graph_row_ptr"][:-1]).max()),
        "max_v_tets": int((boop["v_tet_ptr"][1:] - boop["v_tet_ptr"][:-1]).max()),
        "mu": boop["mu"],
        "lam": boop["lam"],
        "dt": 1.0 / 300.0,
        "gravity": 9.81,
        "part_names": boop["part_names"],
        "part_masses": boop["part_masses"],
        "limb_bones": boop["limb_bones"],
        "anchors": boop["anchors"],
        "arrays": arrays_meta,
    }
    mesh_bin_bytes = b"".join(chunks)
    mesh_json_text = json.dumps(mesh_meta, indent=2) + "\n"
    (out_dir / "boop_mesh.bin").write_bytes(mesh_bin_bytes)
    (out_dir / "boop_mesh.json").write_text(mesh_json_text, encoding="utf-8", newline="\n")

    if with_refs:
        _write_reference_vectors(out_dir, checkpoint_path, boop)

    return {
        "nedo_weights.bin": len(raw32),
        "nedo_weights_f16.bin": len(raw16),
        "boop_mesh.bin": len(mesh_bin_bytes),
        "boop_mesh.json": len(mesh_json_text.encode("utf-8")),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--checkpoint", default="third_party/nedo/checkpoints/2026-12-05.pt")
    ap.add_argument("--mesh", default="assets/boop/boop.npz")
    ap.add_argument("--out-dir", default=".local/lab/neon/webgpu")
    ap.add_argument("--no-refs", action="store_true")
    args = ap.parse_args()
    sizes = write_bundle(Path(args.out_dir), Path(args.checkpoint), Path(args.mesh), with_refs=not args.no_refs)
    total = sum(sizes.values())
    print(f"Exported WebGPU bundle to {args.out_dir} ({total / 1e6:.2f} MB: {sizes})")


if __name__ == "__main__":
    main()
