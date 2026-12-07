"""Export NeDO checkpoint weights and tetrahedral mesh data to compact binary files
for the WebGPU solver, and optionally generate PyTorch CPU reference test vectors.

Pure PyTorch + NumPy only (no Warp or trimesh required), so it runs on both the
workstation and Mac lab venvs. Matches third_party/nedo/nedo/nn/network.py,
nedo/nn/fused.py, nedo/model.py, and nedo/energy/tet.py verbatim.
"""
from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn


def _spread_bits_10(n: torch.Tensor) -> torch.Tensor:
    n = (n | (n << 16)) & 0x030000FF
    n = (n | (n << 8)) & 0x0300F00F
    n = (n | (n << 4)) & 0x030C30C3
    n = (n | (n << 2)) & 0x09249249
    return n


def morton_mesh_permutation(rest: torch.Tensor, cells: torch.Tensor):
    lo = rest.amin(0)
    span = (rest.amax(0) - lo).clamp_min(1e-6)
    q = ((rest - lo) / span * 1023.0).clamp(0, 1023).to(torch.int64)
    code = _spread_bits_10(q[:, 0]) | (_spread_bits_10(q[:, 1]) << 1) | (_spread_bits_10(q[:, 2]) << 2)
    perm = torch.argsort(code)
    inv_perm = torch.empty_like(perm)
    inv_perm[perm] = torch.arange(len(perm), device=rest.device)
    cell_order = torch.argsort(inv_perm[cells].amin(1))
    return perm, inv_perm, cell_order


def _unique_edges(cells: torch.Tensor) -> torch.Tensor:
    n = cells.shape[1]
    pairs = torch.cat([cells[:, [i, j]] for i in range(n) for j in range(i + 1, n)])
    return pairs.sort(dim=1).values.unique(dim=0)


@dataclass
class _History:
    last_gradient: torch.Tensor
    last_update: torch.Tensor
    log_scale: torch.Tensor


class _MeshGraph:
    def __init__(self, edges: torch.Tensor, vertices: int):
        sources, destinations = edges
        self.neighbors = sources[destinations.argsort(stable=True)]
        counts = torch.bincount(destinations, minlength=vertices)
        self.row_ptr = torch.cat((counts.new_zeros(1), counts.cumsum(0)))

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
    """Exact pure-PyTorch replica of third_party/nedo/nedo/nn/network.py:LearnedOptimizer."""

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


def pack_fused_weights(network: _ReferenceLearnedOptimizer) -> tuple[bytes, bytes, dict]:
    if network.width != 96 or network.depth != 1:
        raise ValueError(f"Requires width=96, depth=1; got {network.width}, {network.depth}")

    enc = network.input_encoder
    blk = network.blocks[0]
    mlp = blk.mlp
    dhead = network.direction_head
    shead = network.scale_head
    norm1 = blk.norm1
    norm2 = blk.norm2
    out_norm = network.output_norm

    def fold_w(linear, k_pad=None, out_pad=None, scale=None):
        w = linear.weight.detach().double()
        if scale is not None:
            w = w * scale.detach().double()[None, :]
        out_dim, in_dim = w.shape
        buf = torch.zeros((out_pad or out_dim, k_pad or in_dim), dtype=torch.float64)
        buf[:out_dim, :in_dim] = w
        return buf.float().numpy()

    def fold_b(linear, out_pad=None, norm=None):
        b = linear.bias.detach().double()
        if norm is not None:
            b = b + norm.bias.detach().double() @ linear.weight.detach().double().T
        buf = torch.zeros((out_pad or len(b),), dtype=torch.float64)
        buf[:len(b)] = b
        return buf.float().numpy()

    tensors = [
        ("W1", fold_w(enc[0], k_pad=12, out_pad=96)),
        ("B1", fold_b(enc[0], out_pad=96)),
        ("W2", fold_w(enc[2], k_pad=96, out_pad=96)),
        ("B2", fold_b(enc[2], out_pad=96)),
        ("GAMMA1", norm1.weight.detach().float().numpy()),
        ("BETA1", norm1.bias.detach().float().numpy()),
        ("P", fold_w(blk.projection, k_pad=96, out_pad=96)),
        ("BP", fold_b(blk.projection, out_pad=96)),
        ("W3", fold_w(mlp[0], k_pad=96, out_pad=384, scale=norm2.weight)),
        ("B3", fold_b(mlp[0], out_pad=384, norm=norm2)),
        ("W4", fold_w(mlp[2], k_pad=384, out_pad=96)),
        ("B4", fold_b(mlp[2], out_pad=96)),
        ("D1", fold_w(dhead[0], k_pad=96, out_pad=96, scale=out_norm.weight)),
        ("BD1", fold_b(dhead[0], out_pad=96, norm=out_norm)),
        ("D2", fold_w(dhead[2], k_pad=96, out_pad=4)),
        ("BD2", fold_b(dhead[2], out_pad=4)),
        ("S1", fold_w(shead[0], k_pad=96, out_pad=96, scale=out_norm.weight)),
        ("BS1", fold_b(shead[0], out_pad=96, norm=out_norm)),
        ("S2", fold_w(shead[2], k_pad=96, out_pad=4)),
        ("BS2", fold_b(shead[2], out_pad=4)),
    ]

    fp32_chunks, fp16_chunks = [], []
    layout = {}
    offset = 0
    for name, arr in tensors:
        flat32 = np.ascontiguousarray(arr, dtype=np.float32).ravel()
        assert flat32.size % 4 == 0
        layout[name] = {"offset": offset, "vec4Offset": offset // 4, "count": int(flat32.size), "shape": list(arr.shape)}
        fp32_chunks.append(flat32.tobytes())
        fp16_chunks.append(flat32.astype(np.float16).tobytes())
        offset += int(flat32.size)
    layout["TOTAL_FLOATS"] = offset
    layout["EPS"] = float(norm1.eps)
    layout["INITIAL_SCALE"] = float(network.initial_scale)
    return b"".join(fp32_chunks), b"".join(fp16_chunks), layout


def build_mesh_bundle(npz_path: Path, *, young_modulus: float = 80000.0,
                      poisson_ratio: float = 0.4, density: float = 1000.0,
                      morton: bool = True) -> dict:
    data = np.load(npz_path)
    rest = torch.as_tensor(np.ascontiguousarray(data["verts"]), dtype=torch.float32)
    tets = torch.as_tensor(np.ascontiguousarray(data["tets"]), dtype=torch.long)
    n_verts = len(rest)
    if morton:
        perm, inv_perm, tet_order = morton_mesh_permutation(rest, tets)
        rest = rest[perm].contiguous()
        tets = inv_perm[tets][tet_order].contiguous()
    else:
        perm = torch.arange(n_verts)
        inv_perm = perm.clone()

    corners = rest[tets]
    dm = (corners[:, 1:] - corners[:, :1]).transpose(1, 2)
    tet_vol = torch.linalg.det(dm.double()).to(rest.dtype) / 6.0
    tet_dm_inv = torch.linalg.inv(dm.double()).to(rest.dtype).contiguous()

    vertex_volume = rest.new_zeros(n_verts)
    for corner in range(4):
        vertex_volume.index_add_(0, tets[:, corner], tet_vol / 4.0)
    vertex_mass = vertex_volume * density

    faces = tets[:, [[0, 2, 1], [0, 3, 2], [0, 1, 3], [1, 2, 3]]].reshape(-1, 3)
    _, inverse, counts = faces.sort(dim=1).values.unique(dim=0, return_inverse=True, return_counts=True)
    faces = faces[counts[inverse] == 1]
    surf_edges = _unique_edges(faces)
    graph_edges = _unique_edges(tets)

    loops = torch.arange(n_verts).expand(2, -1)
    edges = torch.cat((graph_edges.T, graph_edges.T.flip(0), loops), dim=1)
    graph = _MeshGraph(edges, n_verts)

    tets_np = tets.numpy().astype(np.uint32)
    v_tet_lists: list[list[int]] = [[] for _ in range(n_verts)]
    for t in range(len(tets_np)):
        for c in range(4):
            v_tet_lists[int(tets_np[t, c])].append(t * 4 + c)
    v_tet_ptr = np.zeros(n_verts + 1, dtype=np.uint32)
    v_tet_slots_list = []
    for v in range(n_verts):
        v_tet_ptr[v + 1] = v_tet_ptr[v] + len(v_tet_lists[v])
        v_tet_slots_list.extend(v_tet_lists[v])
    v_tet_slots = np.asarray(v_tet_slots_list, dtype=np.uint32)

    faces_np = faces.numpy().astype(np.uint32)
    surf_edges_np = surf_edges.numpy().astype(np.uint32)
    surf_verts_np = np.unique(faces_np.ravel()).astype(np.uint32)

    mu = young_modulus / (2.0 * (1.0 + poisson_ratio))
    lam = young_modulus * poisson_ratio / ((1.0 + poisson_ratio) * (1.0 - 2.0 * poisson_ratio)) + mu

    return {
        "rest_t": rest,
        "tets_t": tets,
        "tet_dm_inv_t": tet_dm_inv,
        "tet_vol_t": tet_vol,
        "vertex_mass_t": vertex_mass,
        "graph": graph,
        "perm": perm.numpy().astype(np.uint32),
        "inv_perm": inv_perm.numpy().astype(np.uint32),
        "rest": rest.numpy().astype(np.float32),
        "tets": tets_np,
        "tet_dm_inv": tet_dm_inv.numpy().astype(np.float32),
        "tet_vol": tet_vol.numpy().astype(np.float32),
        "vertex_mass": vertex_mass.numpy().astype(np.float32),
        "graph_row_ptr": graph.row_ptr.numpy().astype(np.uint32),
        "graph_neighbors": graph.neighbors.numpy().astype(np.uint32),
        "v_tet_ptr": v_tet_ptr,
        "v_tet_slots": v_tet_slots,
        "faces": faces_np,
        "surf_edges": surf_edges_np,
        "surf_verts": surf_verts_np,
        "mu": float(mu),
        "lam": float(lam),
    }


def reference_tet_energy_gradient(x: torch.Tensor, inertial: torch.Tensor, mass: torch.Tensor,
                                  tets: torch.Tensor, dm_inv: torch.Tensor, vol: torch.Tensor,
                                  mu: float, lam: float, dt: float, gravity: float) -> torch.Tensor:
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


def write_bundle(out_dir: Path, checkpoint_path: Path, mesh_path: Path, *, with_refs: bool = True) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    ckpt = torch.load(checkpoint_path, map_location="cpu", weights_only=True)
    net = _ReferenceLearnedOptimizer(**ckpt["config"]["network"]).eval()
    net.load_state_dict(ckpt["network"])
    net.min_log_scale = math.log(1e-6)

    raw32, raw16, w_layout = pack_fused_weights(net)
    (out_dir / "nedo_weights.bin").write_bytes(raw32)
    (out_dir / "nedo_weights_f16.bin").write_bytes(raw16)
    (out_dir / "nedo_weights.json").write_text(json.dumps(w_layout, indent=2), encoding="utf-8")

    boop = build_mesh_bundle(mesh_path)
    mesh_arrays = {
        "rest": boop["rest"],
        "tets": boop["tets"],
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
    }
    chunks, arrays_meta = [], {}
    off = 0
    for name, arr in mesh_arrays.items():
        a = np.ascontiguousarray(arr)
        raw = a.tobytes()
        arrays_meta[name] = {"byteOffset": off, "byteLength": len(raw), "dtype": str(a.dtype), "shape": list(a.shape)}
        chunks.append(raw)
        off += len(raw)

    mesh_meta = {
        "n_verts": int(len(boop["rest"])),
        "n_tets": int(len(boop["tets"])),
        "n_faces": int(len(boop["faces"])),
        "n_surf_edges": int(len(boop["surf_edges"])),
        "n_surf_verts": int(len(boop["surf_verts"])),
        "n_graph_edges": int(len(boop["graph_neighbors"])),
        "max_degree": int((boop["graph_row_ptr"][1:] - boop["graph_row_ptr"][:-1]).max()),
        "max_v_tets": int((boop["v_tet_ptr"][1:] - boop["v_tet_ptr"][:-1]).max()),
        "mu": boop["mu"],
        "lam": boop["lam"],
        "dt": 1.0 / 300.0,
        "gravity": 9.81,
        "arrays": arrays_meta,
    }
    (out_dir / "boop_mesh.bin").write_bytes(b"".join(chunks))
    (out_dir / "boop_mesh.json").write_text(json.dumps(mesh_meta, indent=2), encoding="utf-8")

    if not with_refs:
        return

    torch.manual_seed(42)
    rest = boop["rest_t"]
    tets = boop["tets_t"]
    dm_inv = boop["tet_dm_inv_t"]
    vol = boop["tet_vol_t"]
    mass = boop["vertex_mass_t"]
    graph = boop["graph"]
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
    grad0 = reference_tet_energy_gradient(cand0, inertial, mass, tets, dm_inv, vol, mu, lam, dt, gravity)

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
            g = reference_tet_energy_gradient(cand, inertial, mass, tets, dm_inv, vol, mu, lam, dt, gravity)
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
                g = reference_tet_energy_gradient(c_f, in_f, mass, tets, dm_inv, vol, mu, lam, dt, gravity)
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--checkpoint", default="third_party/nedo/checkpoints/2026-12-05.pt")
    ap.add_argument("--mesh", default="assets/boop/boop.npz")
    ap.add_argument("--out-dir", default=".local/lab/neon/webgpu")
    ap.add_argument("--no-refs", action="store_true")
    args = ap.parse_args()
    write_bundle(Path(args.out_dir), Path(args.checkpoint), Path(args.mesh), with_refs=not args.no_refs)
    print(f"Exported WebGPU bundle to {args.out_dir}")


if __name__ == "__main__":
    main()
