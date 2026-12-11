"""Body 2: Boop's skin and breath, on top of the clustered shape matching of server/toy_backend.py.

The present body (Body 1) pulls each vertex to the goal of 11 shape-matching clusters. Body 2 keeps
that skeleton (the bones, the reflexes, the moods and the hurt read it) and adds three passes over
the skin (the 1,528 surface vertices and their 4,578 edges) after the elastic step of each substep
and before the contacts:

1. Breath. The volume inside the skin is one constraint for the whole body (XPBD: Macklin, Mueller
   and Chentanez 2016; the closed-mesh volume of Mueller et al. 2007). Boop keeps his volume under a
   squash, so he bulges where nothing holds him. The constraint force is his pressure. ``air`` sets
   the target volume: 1 is Boop, more is a balloon Boop, less is a flat, limp Boop.
2. Skin. Each skin edge is a distance constraint, soft in stretch and firmer in compression. A dent
   pulls the skin round it into a smooth bowl, and a deflated Boop folds into wrinkles because his
   skin keeps its area while his volume goes down.
3. Pressure wave. A hard hit starts a ring of pressure at the hit. The ring runs over the skin and
   pushes it out as it passes; the volume constraint pulls the rest in, so a bulge runs round him.

The compiled core (server/soft_core.py ``vol_grad`` and ``edge_pass``) and the NumPy lines here give
the same bits: each sum adds its terms one by one in the order of the index (``np.cumsum``).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from . import soft_core

# Air: the ratio of the target volume to the rest volume.
AIR_MIN = 0.30
AIR_MAX = 2.00
AIR_RATE = 1.6  # the air goes to its goal with this rate (1/s): about 0.6 s for a full puff

# The volume constraint: 0 keeps the volume exactly each substep; k > 0 gives back C / (1 + k) of
# the error each substep (a compliance, so a hard hit squeezes him for a moment).
VOL_SOFT = 0.20
# The skin: the compliance of an edge as a part of the two masses (0 = rigid).
SKIN_SOFT_STRETCH = 1.2
SKIN_SOFT_COMPRESS = 0.30
SKIN_PASSES = 2
# The substep that the compliances above are set for (the room: 5 substeps of a 60 Hz tick). A
# shorter substep (the Range splits a fast tick) scales each compliance by (DT_NOM / dt)^2, as in
# XPBD, so the skin and the breath have the same stiffness in time at each split.
DT_NOM = 1.0 / 300.0
# The skin's rest length follows the air above 1 with this power (a balloon's skin is taut).
SKIN_AIR_POW = 0.22
# The largest move of a skin vertex by the breath in one substep (m): no jump on a bad frame.
BREATH_MAX_STEP_M = 0.012
# The part of the breath's move that becomes speed (the rest is lost, as in a thick fluid).
BREATH_VEL_KEEP = 0.7
# A skin vertex whose speed a contact changed by more than this (m/s) in the last substep is held
# by the wall or the floor: the breath does not push it (it pushes the free skin out instead).
HELD_DV_MS = 0.05

# Below 1, the clusters' pull goes down with the air (a flat Boop is limp), and his rest shape goes
# flat along gravity: height a ** FLAT_POW, width (a / height) ** 0.5.
LIMP_POW = 1.2
LIMP_MIN = 0.20
FLAT_POW = 1.25

# The pull of the clusters on each vertex, as a part of Body 1's, by its depth under the skin (in
# tet edges): the skin is soft and the core is firm, so the skin dents, folds and jiggles while the
# skeleton holds the pose. The belly and the cheeks are softer still.
DEPTH_K = (0.42, 0.66, 0.86, 1.0)
SOFT_SPOT_K = 0.68

# Pressure waves
WAVE_SPEED_MS = 1.9
WAVE_WIDTH_M = 0.045
WAVE_LIFE_S = 0.40
WAVE_MIN_DV_MS = 2.2
WAVE_GAIN = 0.55
WAVE_MAX_KICK_MS = 2.4
WAVE_GAP_S = 0.10
WAVE_MAX = 3


@dataclass
class Body2Asset:
    """The skin of Boop's mesh, made once from the asset of server/toy_backend.py."""

    sid: np.ndarray  # (S,) uint32: the mesh vertex of each skin vertex
    sid_i: np.ndarray  # (S,) intp: the same, for NumPy
    tri: np.ndarray  # (T, 3) uint32: skin triangles (skin indices), outward
    tri_i: np.ndarray  # (T, 3) intp
    csr: np.ndarray  # (S, maxval) uint32: rows of `cross` that touch each skin vertex (3T = zero row)
    csr_i: np.ndarray  # (S, maxval) intp
    winv: np.ndarray  # (S,) float32: 1 / mass
    edges: np.ndarray  # (E, 2) uint32: skin edges (skin indices), sorted by colour
    edges_i: np.ndarray  # (E, 2) intp
    color_ptr: tuple[int, ...]  # the first edge of each colour, and E
    rest_len: np.ndarray  # (E,) float32
    at_unit: float  # 2 / (mean mass of a skin vertex): the scale of the skin's compliance
    v6_rest: float  # six times the volume inside the skin at rest
    den_rest: float  # sum of winv * |grad v6|^2 at rest
    edge_of_tri: np.ndarray  # (T, 3) intp: the edge (sorted order) of each triangle side
    n_s: int
    n_t: int
    skin_of: np.ndarray | None = None  # (N,) intp: the skin index of each mesh vertex, -1 inside
    stiff: np.ndarray | None = None  # (N,) float32: the clusters' pull on each vertex (DEPTH_K)


@dataclass
class Body2State:
    """The breath of one body."""

    air: float = 1.0
    air_goal: float = 1.0
    air_rate: float = AIR_RATE  # the rate of the air to its goal (1/s): the air key sets it (server/body2_air.py)
    firm: float = 1.0  # air^2 times the tension of his muscles: 1 is the material's own bounce (body2_air.py)
    gas_j: float = 0.0  # the energy of the squeezed gas behind his skin now (J): the pop's store reads it
    vol_ratio: float = 1.0  # the volume inside the skin over the rest volume (after the last pass)
    pressure: float = 0.0  # the breath's push, as a ratio of the rest volume per second squared
    waves: list[list[Any]] = field(default_factory=list)  # [origin (3,), age s, kick m/s]
    wave_cool: float = 0.0
    v_before: np.ndarray | None = None
    free: np.ndarray | None = None  # (S,) float32: 0 where a contact held the skin last substep, else 1
    normals: np.ndarray | None = None  # (S, 3) outward unit normals of the last pass
    rest_scale: float = 1.0
    rest_len: np.ndarray | None = None
    plastic_vol: float = 1.0  # the material's plastic memory of volume (Dough keeps a dent: < 1)


def stiff_map(tet_verts: np.ndarray, tets: np.ndarray, surf_vert_ids: np.ndarray, part_names: list[str],
              vert_part: np.ndarray) -> np.ndarray:
    """The clusters' pull on each vertex (DEPTH_K by depth under the skin, SOFT_SPOT_K on the belly
    and the cheeks). Boop faces +z."""
    n = len(tet_verts)
    depth = np.full(n, 3, dtype=np.int32)
    depth[np.asarray(surf_vert_ids, dtype=np.intp)] = 0
    t = np.asarray(tets, dtype=np.intp)
    pairs = np.vstack([t[:, [i, j]] for i in range(4) for j in range(i + 1, 4)])
    u = np.concatenate([pairs[:, 0], pairs[:, 1]])
    v = np.concatenate([pairs[:, 1], pairs[:, 0]])
    for d in (1, 2):
        hit = (depth[u] == d - 1) & (depth[v] > d)
        depth[v[hit]] = d
    k = np.asarray(DEPTH_K, dtype=np.float64)[depth]
    v = tet_verts
    pid = {nm: i for i, nm in enumerate(part_names)}
    belly = np.isin(vert_part, [pid.get("torso", 1), pid.get("pelvis", 2)]) & (v[:, 2] > 0.015) & (v[:, 1] < 0.22)
    cheeks = (vert_part == pid.get("head", 0)) & (v[:, 2] > 0.025) & (np.abs(v[:, 0]) > 0.03) & (v[:, 1] < 0.33)
    spot = (belly | cheeks) & (depth <= 1)
    k[spot] *= SOFT_SPOT_K
    return k.astype(np.float32)


def build_asset(tet_verts: np.ndarray, vert_mass: np.ndarray, surf_vert_ids: np.ndarray,
                surf_tris: np.ndarray, surf_edges: np.ndarray) -> Body2Asset:
    """The skin data of Body 2 from the mesh (tet_verts: (N, 3); surf_tris, surf_edges: skin indices)."""
    sid_i = np.ascontiguousarray(surf_vert_ids, dtype=np.intp)
    n_s = len(sid_i)
    tri_i = np.ascontiguousarray(surf_tris, dtype=np.intp)
    p = tet_verts[sid_i].astype(np.float64)
    a, b, c = p[tri_i[:, 0]], p[tri_i[:, 1]], p[tri_i[:, 2]]
    v6 = float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum())
    if v6 < 0.0:  # outward triangles give a positive volume
        tri_i = np.ascontiguousarray(tri_i[:, [0, 2, 1]])
    n_t = len(tri_i)

    # The rows of `cross` that touch each skin vertex: row 3t + k is the gradient of triangle t's
    # term at its corner k. The order of the rows is the order of the sum.
    rows: list[list[int]] = [[] for _ in range(n_s)]
    for t in range(n_t):
        for k in range(3):
            rows[int(tri_i[t, k])].append(3 * t + k)
    maxval = max(len(r) for r in rows)
    csr_i = np.full((n_s, maxval), 3 * n_t, dtype=np.intp)
    for i, r in enumerate(rows):
        csr_i[i, : len(r)] = r

    winv = (1.0 / np.maximum(1e-6, vert_mass[sid_i])).astype(np.float32)

    # Greedy colours: no two edges of one colour share a vertex.
    e = np.asarray(surf_edges, dtype=np.intp)
    used: list[set[int]] = [set() for _ in range(n_s)]
    color = np.zeros(len(e), dtype=np.int32)
    for k, (u, v) in enumerate(e):
        cset = used[int(u)] | used[int(v)]
        cl = 0
        while cl in cset:
            cl += 1
        color[k] = cl
        used[int(u)].add(cl)
        used[int(v)].add(cl)
    order = np.argsort(color, kind="stable")
    e = np.ascontiguousarray(e[order])
    color = color[order]
    n_col = int(color.max()) + 1
    color_ptr = tuple(int(x) for x in np.searchsorted(color, np.arange(n_col + 1)))
    rest_len = np.linalg.norm(tet_verts[sid_i[e[:, 1]]] - tet_verts[sid_i[e[:, 0]]], axis=1).astype(np.float32)

    # Each triangle side's edge (for a torn skin: an edge lives while one of its triangles lives).
    key = {(int(min(u, v)), int(max(u, v))): k for k, (u, v) in enumerate(e)}
    edge_of_tri = np.zeros((n_t, 3), dtype=np.intp)
    for t in range(n_t):
        for k in range(3):
            u, v = int(tri_i[t, k]), int(tri_i[t, (k + 1) % 3])
            edge_of_tri[t, k] = key[(min(u, v), max(u, v))]

    asset = Body2Asset(
        sid=np.ascontiguousarray(sid_i, dtype=np.uint32), sid_i=sid_i,
        tri=np.ascontiguousarray(tri_i, dtype=np.uint32), tri_i=tri_i,
        csr=np.ascontiguousarray(csr_i, dtype=np.uint32), csr_i=csr_i,
        winv=winv, edges=np.ascontiguousarray(e, dtype=np.uint32), edges_i=e,
        color_ptr=color_ptr, rest_len=rest_len,
        at_unit=float(2.0 * np.mean(winv)),
        v6_rest=0.0, den_rest=0.0, edge_of_tri=edge_of_tri, n_s=n_s, n_t=n_t,
    )
    skin_of = np.full(len(tet_verts), -1, dtype=np.intp)
    skin_of[sid_i] = np.arange(n_s, dtype=np.intp)
    asset.skin_of = skin_of
    pos0 = np.ascontiguousarray(tet_verts, dtype=np.float32)
    o = pos0.mean(axis=0).astype(np.float32)
    v6r, denr, _g = _vol_grad_numpy(asset, pos0, o)
    asset.v6_rest = float(v6r)
    asset.den_rest = float(denr)
    return asset


# -- the two kernels: NumPy lines (the compiled core does the same) ------------------------------

def _cross(u: np.ndarray, v: np.ndarray) -> np.ndarray:
    out = np.empty_like(u)
    out[:, 0] = u[:, 1] * v[:, 2] - u[:, 2] * v[:, 1]
    out[:, 1] = u[:, 2] * v[:, 0] - u[:, 0] * v[:, 2]
    out[:, 2] = u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]
    return out


def _vol_grad_numpy(a2: Body2Asset, pos: np.ndarray, o: np.ndarray,
                    winv: np.ndarray | None = None) -> tuple[np.float32, np.float32, np.ndarray]:
    if winv is None:
        winv = a2.winv
    p = pos[a2.sid_i] - o[None, :]
    a = p[a2.tri_i[:, 0]]
    b = p[a2.tri_i[:, 1]]
    c = p[a2.tri_i[:, 2]]
    cross = np.empty((3 * a2.n_t + 1, 3), dtype=np.float32)
    bc = _cross(b, c)
    cross[0 : 3 * a2.n_t : 3] = bc
    cross[1 : 3 * a2.n_t : 3] = _cross(c, a)
    cross[2 : 3 * a2.n_t : 3] = _cross(a, b)
    cross[3 * a2.n_t] = 0.0
    t6 = (a[:, 0] * bc[:, 0] + a[:, 1] * bc[:, 1]) + a[:, 2] * bc[:, 2]
    v6 = np.cumsum(t6, dtype=np.float32)[-1]
    csr = a2.csr_i
    g = np.zeros((a2.n_s, 3), dtype=np.float32)
    for k in range(csr.shape[1]):
        g += cross[csr[:, k]]
    q = winv * ((g[:, 0] * g[:, 0] + g[:, 1] * g[:, 1]) + g[:, 2] * g[:, 2])
    den = np.cumsum(q, dtype=np.float32)[-1]
    return np.float32(v6), np.float32(den), g


def _edge_pass_numpy(a2: Body2Asset, pos: np.ndarray, rest: np.ndarray, alive: np.ndarray | None,
                     at_s: np.float32, at_c: np.float32, winv: np.ndarray) -> None:
    sid = a2.sid_i
    cp = a2.color_ptr
    for ci in range(len(cp) - 1):
        lo, hi = cp[ci], cp[ci + 1]
        e = a2.edges_i[lo:hi]
        r = rest[lo:hi]
        if alive is not None:
            keep = alive[lo:hi] != 0
            e = e[keep]
            r = r[keep]
        ia = sid[e[:, 0]]
        ib = sid[e[:, 1]]
        pa = pos[ia]
        pb = pos[ib]
        d = pb - pa
        l2 = (d[:, 0] * d[:, 0] + d[:, 1] * d[:, 1]) + d[:, 2] * d[:, 2]
        ok = l2 > np.float32(1e-18)
        if not ok.all():
            e, d, l2, r, ia, ib, pa, pb = e[ok], d[ok], l2[ok], r[ok], ia[ok], ib[ok], pa[ok], pb[ok]
        ln = np.sqrt(l2)
        c = ln - r
        at = np.where(c > np.float32(0.0), at_s, at_c).astype(np.float32)
        wa = winv[e[:, 0]]
        wb = winv[e[:, 1]]
        s = c / ((wa + wb) + at)
        f = s / ln
        cv = d * f[:, None]
        pos[ia] = pa + wa[:, None] * cv
        pos[ib] = pb - wb[:, None] * cv


def vol_grad_w(a2: Body2Asset, pos: np.ndarray, o: np.ndarray, winv: np.ndarray) -> tuple[np.float32, np.float32, np.ndarray]:
    core = soft_core.CORE
    if core is None:
        return _vol_grad_numpy(a2, pos, o, winv)
    return core.vol_grad(pos, a2.sid, a2.tri, a2.csr, winv, o)


def edge_pass(a2: Body2Asset, pos: np.ndarray, rest: np.ndarray, alive: np.ndarray | None,
              at_s: np.float32, at_c: np.float32, winv: np.ndarray | None = None) -> None:
    """One XPBD pass over the skin edges. ``winv`` (default: the asset's) is 0 where the skin is held."""
    w = a2.winv if winv is None else winv
    core = soft_core.CORE
    if core is None:
        _edge_pass_numpy(a2, pos, rest, alive, at_s, at_c, w)
    else:
        core.edge_pass(pos, a2.sid, a2.edges, rest, w, alive, at_s, at_c)


# -- the breath ---------------------------------------------------------------------------------

def set_air(st: Body2State, air: float) -> None:
    st.air_goal = float(min(AIR_MAX, max(AIR_MIN, air)))


def limp_mul(st: Body2State) -> float:
    """The pull of the clusters as a part of Body 1's (a flat Boop is limp)."""
    if st.air >= 1.0:
        return 1.0
    return max(LIMP_MIN, st.air ** LIMP_POW)


def goal_matrix(st: Body2State, up: np.ndarray) -> np.ndarray | None:
    """The rest shape of the air, as a world matrix G (rest -> G @ rest about each cluster centre).
    None at air 1. Above 1 he grows the same in each direction (a balloon). Below 1 he goes flat
    along gravity and wide across it (a pancake, on the floor whichever way he lies)."""
    a = st.air
    if a == 1.0:
        return None
    if a > 1.0:
        return (np.eye(3) * (a ** (1.0 / 3.0))).astype(np.float32)
    s_v = a ** FLAT_POW
    s_h = math.sqrt(a / s_v)
    u = np.asarray(up, dtype=np.float64)
    u = u / max(1e-9, float(np.linalg.norm(u)))
    return (np.eye(3) * s_h + (s_v - s_h) * np.outer(u, u)).astype(np.float32)


def bone_frame(g: np.ndarray | None, r: np.ndarray) -> tuple[np.ndarray, float, float]:
    """The bones' frames G @ R, the scale of their rest length and of their length pull. A flat
    Boop's bones keep only their direction pull (their length differs with the direction)."""
    if g is None:
        return r, 1.0, 1.0
    rb = np.matmul(g[None, :, :], r).astype(np.float32)
    if float(g[0, 0]) == float(g[1, 1]) == float(g[2, 2]) and not np.any(g - np.diag(np.diag(g))):
        return rb, float(g[0, 0]), 1.0
    return rb, 1.0, 0.0


def hit(st: Body2State, point: np.ndarray, dv: float) -> None:
    """Start a pressure wave at ``point`` (m) for a hit that changed the skin's speed by ``dv`` (m/s)."""
    if dv < WAVE_MIN_DV_MS or st.wave_cool > 0.0:
        return
    kick = min(WAVE_MAX_KICK_MS, WAVE_GAIN * (dv - 0.5 * WAVE_MIN_DV_MS))
    if len(st.waves) >= WAVE_MAX:
        st.waves.pop(0)
    st.waves.append([np.asarray(point, dtype=np.float32).copy(), 0.0, float(kick)])
    st.wave_cool = WAVE_GAP_S


def advance(st: Body2State, dt: float) -> None:
    """Once per substep: the air goes to its goal, the waves age."""
    if st.air != st.air_goal:
        k = 1.0 - math.exp(-st.air_rate * dt)
        st.air += (st.air_goal - st.air) * k
        if abs(st.air - st.air_goal) < 1e-4:
            st.air = st.air_goal
    st.wave_cool = max(0.0, st.wave_cool - dt)
    if st.waves:
        for w in st.waves:
            w[1] += dt
        st.waves = [w for w in st.waves if w[1] < WAVE_LIFE_S]


def project(a2: Body2Asset, st: Body2State, pos: np.ndarray, vel: np.ndarray, dt: float,
            origin: np.ndarray, edge_alive: np.ndarray | None, closed: bool,
            held: np.ndarray | None = None) -> None:
    """The breath, the skin and the waves of one substep: moves the skin vertices in ``pos`` and adds
    the same move over ``dt`` to ``vel``. ``closed`` is False when the skin is torn (no volume).
    ``held`` (S,) is 0 on the skin that a nail holds: Body 2 does not move it (zero inverse mass)."""
    advance(st, dt)
    sid = a2.sid_i
    inv_dt = np.float32(1.0 / dt)
    o = np.ascontiguousarray(origin, dtype=np.float32)
    w_skin = a2.winv if held is None else a2.winv * held
    # XPBD: a compliance per substep goes with 1 / dt^2 (1 at DT_NOM: the room's numbers)
    soft_k = (DT_NOM / dt) ** 2 if dt < DT_NOM * 0.999 else 1.0
    winv = w_skin if st.free is None else w_skin * st.free
    rs = float(st.air ** SKIN_AIR_POW) if st.air > 1.0 else 1.0
    if st.rest_len is None or abs(rs - st.rest_scale) > 1e-4:
        st.rest_scale = rs
        st.rest_len = (a2.rest_len * np.float32(rs)).astype(np.float32)
    at_s = np.float32(SKIN_SOFT_STRETCH * soft_k * a2.at_unit)
    at_c = np.float32(SKIN_SOFT_COMPRESS * soft_k * a2.at_unit)
    target = np.float32(a2.v6_rest * st.air * st.plastic_vol)
    soft = np.float32(VOL_SOFT * soft_k * a2.den_rest)
    max_step = BREATH_MAX_STEP_M * min(1.0, dt / DT_NOM)
    keep = np.float32((1.0 - BREATH_VEL_KEEP) / dt)

    core = soft_core.CORE
    if core is not None:
        # Steps 1 and 2 and the velocity of step 3 in one kernel (softcore/src/body2.rs b2_project):
        # the same float32 operations in the same order as the lines below
        out, g, dv_k = core.b2_project(
            pos, vel, a2.sid, a2.tri, a2.csr, winv, o, a2.edges, st.rest_len, w_skin, edge_alive, at_s, at_c,
            SKIN_PASSES, closed, target, soft, max_step, inv_dt, keep, bool(st.waves),
        )
        st.vol_ratio = float(out[0]) / a2.v6_rest
        _breath_state(a2, st, out[4] > 0.0, out[2], out[3], dt)
        if dv_k is not None:
            _waves(st, pos[sid], g, dv_k, dt, held)
            vel[sid] += dv_k
        return

    # 1. Breath (the skin that a contact holds does not move: the free skin bulges)
    p0 = pos[sid]
    v6, den, g = vol_grad_w(a2, pos, o, winv)
    st.vol_ratio = float(v6) / a2.v6_rest
    breath = None
    lam = c = None
    if closed and float(den) > 0.0:
        c = v6 - target
        lam = -c / (den + soft)
        step = g * (winv * lam)[:, None]
        m2 = float(np.max((step[:, 0] * step[:, 0] + step[:, 1] * step[:, 1]) + step[:, 2] * step[:, 2]))
        if m2 > max_step * max_step:
            step *= np.float32(max_step / math.sqrt(m2))
        pos[sid] = p0 + step
        breath = step
    _breath_state(a2, st, breath is not None, lam, c, dt)

    # 2. Skin
    for _ in range(SKIN_PASSES):
        edge_pass(a2, pos, st.rest_len, edge_alive, at_s, at_c, w_skin)

    # 3. Waves: a push out along the skin's normal where a ring passes
    p1 = pos[sid]
    dv = (p1 - p0) * inv_dt
    if breath is not None:
        dv -= breath * keep
    if st.waves:
        _waves(st, p1, g, dv, dt, held)
    vel[sid] += dv


def _breath_state(a2: Body2Asset, st: Body2State, moved: bool, lam: Any, c: Any, dt: float) -> None:
    """The pressure and the gas spring's store after the breath of one substep."""
    if not moved:
        st.pressure = 0.0
        st.gas_j = 0.0
        return
    st.pressure = float(lam) * a2.den_rest / (a2.v6_rest * dt * dt)
    # The gas spring: the compliance alpha = VOL_SOFT * den_rest * DT_NOM^2 holds C^2 / (2 alpha) (J).
    # Only a squeeze (C < 0) stores energy for the pop.
    cf = float(c)
    st.gas_j = cf * cf / (2.0 * VOL_SOFT * a2.den_rest * DT_NOM * DT_NOM) if (cf < 0.0 and VOL_SOFT > 0.0) else 0.0


def _waves(st: Body2State, p1: np.ndarray, g: np.ndarray, dv: np.ndarray, dt: float, held: np.ndarray | None) -> None:
    """Step 3's waves: adds a push out along the skin's normal where a ring passes, to ``dv``."""
    if st.waves:
        gl = np.sqrt((g[:, 0] * g[:, 0] + g[:, 1] * g[:, 1]) + g[:, 2] * g[:, 2])
        nrm = g / np.maximum(np.float32(1e-12), gl)[:, None]
        inv_w2 = np.float32(1.0 / (WAVE_WIDTH_M * WAVE_WIDTH_M))
        push = np.zeros(len(p1), dtype=np.float32)
        for w_o, w_age, w_kick in st.waves:
            d = p1 - w_o[None, :]
            dist = np.sqrt((d[:, 0] * d[:, 0] + d[:, 1] * d[:, 1]) + d[:, 2] * d[:, 2])
            r = np.float32(WAVE_SPEED_MS * w_age)
            x = dist - r
            fade = np.float32(w_kick * (1.0 - w_age / WAVE_LIFE_S) * dt * 60.0)
            push += np.exp(-(x * x) * inv_w2) * fade
        if held is not None:
            push *= held
        dv += nrm * push[:, None]


PLASTIC_VOL_MIN = 0.60
PLASTIC_VOL_MAX = 1.05


def plastic_volume(plastic_f: np.ndarray, n_p: int, cluster_mass: np.ndarray) -> float:
    """The mass-weighted volume of the parts' plastic rest frames (det of each, one formula, float32).

    A plastic material (Dough) keeps a dent: its parts' rest volume shrinks under a squash and creeps
    back. The breath fills to this volume, so Body 2 keeps the dent where Body 1 keeps it."""
    f = plastic_f[:n_p]
    det = (f[:, 0, 0] * (f[:, 1, 1] * f[:, 2, 2] - f[:, 1, 2] * f[:, 2, 1])
           - f[:, 0, 1] * (f[:, 1, 0] * f[:, 2, 2] - f[:, 1, 2] * f[:, 2, 0])
           + f[:, 0, 2] * (f[:, 1, 0] * f[:, 2, 1] - f[:, 1, 1] * f[:, 2, 0]))
    w = cluster_mass[:n_p].astype(np.float64)
    v = float(np.dot(det.astype(np.float64), w) / w.sum())
    return min(PLASTIC_VOL_MAX, max(PLASTIC_VOL_MIN, v))


def nail_held(a2: Body2Asset, pins: list[Any]) -> np.ndarray | None:
    """(S,) float32: 1 - the nail's weight on each skin vertex (0 where a nail holds it fully), or None.

    The nail moves its patch by the offset of its first vertex. If Body 2 moved that skin vertex,
    the nail would shift the whole patch by the same offset (the far side went through a wall)."""
    if not pins or a2.skin_of is None:
        return None
    held = np.ones(a2.n_s, dtype=np.float32)
    for pin in pins:
        k = a2.skin_of[np.asarray(pin.tet_verts, dtype=np.intp)]
        w = np.asarray(pin.tet_weights, dtype=np.float32)
        if len(w) != len(k):
            w = np.broadcast_to(w[:1], k.shape)
        on = k >= 0
        ks = k[on]
        held[ks] = np.minimum(held[ks], np.clip(np.float32(1.0) - w[on], 0.0, 1.0))
    return held


def contacts_begin(st: Body2State, vel: np.ndarray, a2: Body2Asset) -> None:
    st.v_before = vel[a2.sid_i]


def contacts_end(st: Body2State, vel: np.ndarray, pos: np.ndarray, a2: Body2Asset, free: bool = True) -> None:
    """The skin that a contact held this substep (``free``: set the hold mask that the next pass
    reads), and a hard contact (a wall, the floor, a prop) starts a pressure wave at its centre."""
    vb = st.v_before
    st.v_before = None
    if vb is None:
        return
    d = vel[a2.sid_i] - vb
    d2 = (d[:, 0] * d[:, 0] + d[:, 1] * d[:, 1]) + d[:, 2] * d[:, 2]
    if free:
        st.free = (d2 <= np.float32(HELD_DV_MS * HELD_DV_MS)).astype(np.float32)
    if st.wave_cool > 0.0:
        return
    m2 = float(d2.max())
    if m2 < WAVE_MIN_DV_MS * WAVE_MIN_DV_MS:
        return
    sel = d2 >= np.float32(0.25 * m2)
    pts = pos[a2.sid_i[sel]]
    w = d2[sel]
    centre = (pts * w[:, None]).sum(axis=0) / float(w.sum())
    hit(st, centre, math.sqrt(m2))
