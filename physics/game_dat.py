"""``GameDAT``: the truncation of the game. The DAT of the release with two
more guards in the same pass (``SimSettings.hard_room``, ``SimSettings.tet_dat``).

DAT (divide and truncate) takes a proposed step of every vertex and cuts it,
so that no pair of surface primitives in its list can cross. The release
guards the SURFACE only. Two things can still break in a hard hit:

* a vertex passes a plane of the room (the room is a penalty: a thin limb has
  too few vertices to stop the body);
* a tet turns inside out (the elastic energy of the release is finite at zero
  volume).

The guards, both from the WebGPU port of the same solver (commit ``bcb66c0``,
``docs/worklog/neon-webgpu.md``, "Step 9"):

1. **The room (``hard_room``).** The step of every vertex is clamped at each
   plane of the room, component by component, before the truncation. A
   vertex that is inside stays inside: the room is convex, so a step that is
   cut ends inside too. Only the step is clamped: the inertial position
   stays free, so the inertia term still presses the vertex on the plane and
   the body behind it is squeezed and comes back. A vertex that is outside
   already (a room that changed, a start outside) may not go further out,
   and nothing pulls it back but the penalty of the room: a pull back in one
   substep is a speed that the hit never had (measured: 56 times the energy).
2. **The tets (``tet_dat``).** Four points become coplanar only when the hulls
   of the two sides of one of their 7 splits meet (Radon): 4 splits of a
   vertex against the opposite face and 3 of an edge against the opposite
   edge. Each split of each tet is one more DAT pair, so no tet reaches zero
   volume in a step. A tet that is inverted already stays inverted: the guard
   keeps a sign, it does not repair one.

The moving frame (``physics/frame.py``) must not carry a vertex past a plane:
such a vertex is outside at the start of a substep in the coordinates of
that substep, and the clamp does not bring it back. So ``GameSim`` does not
let the frame move toward a plane that the body can reach before the frame
is chosen again (``GameSim._guard_frame``). The body then moves toward that
plane inside the frame, where the clamp is exact.

No file of the vendored solver changes: this class takes the place of
``solver.dat`` and launches the kernels of the release with two of its own.
"""
from __future__ import annotations

import torch
import warp as wp

from . import paths  # noqa: F401  (puts third_party/nedo on sys.path)
from .game_energy import S_ROOM_MAX, S_ROOM_MIN

from nedo.collision.body import triangle_closest_point  # noqa: E402
from nedo.collision.dat import (  # noqa: E402
    DAT, Projection, _apply_truncation, _build_prim_bounds, _clip_vertex, _ee_truncate, _expand_box, _init_projection,
    _vt_truncate,
)
from nedo.collision.separators import (  # noqa: E402
    _certify_unoriented, _closest_on_segment, _feature_cross, _pair_eps, division_plane,
)
from nedo.warp_utils import from_torch, warp_stream  # noqa: E402

__all__ = ["GameDAT", "ROOM_MARGIN", "TET_MIN_EPS"]

wp.set_module_options({"enable_backward": False})

ROOM_MARGIN = 1.0e-5        # metres: a clamped vertex stays this far inside a plane
TET_MIN_EPS = 2.0e-5        # metres: the least distance that a split of a tet keeps
_INRADIUS_BOUND = 0.28867513                            # sqrt(3) / 6
PROGRESS_SHARE = 0.25       # of the DAT radius: a cut vertex that moved this far in a round makes progress

_S_ROOM_MIN = wp.constant(S_ROOM_MIN)
_S_ROOM_MAX = wp.constant(S_ROOM_MAX)
_SMALL_SQ = wp.constant(1.0e-18)


@wp.kernel(module="unique", module_options={"fuse_fp": False, "enable_backward": False})
def _init_room_projection(proposed: wp.array[wp.vec3], origin: wp.array[wp.vec3],
                          displacement: wp.array[wp.vec3], vert_bounds: wp.array2d[wp.vec3],
                          fractions: wp.array[float], refresh: wp.array[wp.int32],
                          step: wp.array[float], margin: float, again: wp.array[wp.int32]):
    """``_init_projection`` of the release with the target inside the room of this substep. It also clears
    the flag ``again`` of the predictor rule."""
    i = wp.tid()
    p = origin[i]
    target = proposed[i]
    d = target - p
    for axis in range(3):
        low = step[_S_ROOM_MIN + axis] + margin
        high = step[_S_ROOM_MAX + axis] - margin
        x = p[axis]
        c = d[axis]
        if x + c < low:
            if x < low:
                c = wp.max(c, 0.0)                       # outside already: not further out, and no pull back in
            else:
                c = low - x
        if x + c > high:
            if x > high:
                c = wp.min(c, 0.0)
            else:
                c = high - x
        d[axis] = c
    displacement[i] = d
    blo, bhi = _expand_box(p, p, wp.length(d))
    vert_bounds[i, 0] = blo
    vert_bounds[i, 1] = bhi
    fractions[i] = 1.0
    if i == 0:
        again[0] = 0
        refresh[0] = 0
        if refresh.shape[0] > 1:
            refresh[1] = 0


@wp.func
def _tet_vertex_face(iv: int, ia: int, ib: int, ic: int,
                     origin: wp.array[wp.vec3], displacement: wp.array[wp.vec3],
                     gamma: float, min_eps: float, fractions: wp.array[float]):
    """One split of a tet: vertex ``iv`` against the opposite face."""
    pv, pa, pb, pc = origin[iv], origin[ia], origin[ib], origin[ic]
    dv, da, db, dc = displacement[iv], displacement[ia], displacement[ib], displacement[ic]
    eps = wp.max(_pair_eps(pv, pa, pb, pc), min_eps)
    point = wp.mat33(0.0)
    point[0] = pv
    face = wp.mat33(0.0)
    face[0] = pa
    face[1] = pb
    face[2] = pc

    # The plane of the face first. Most splits end here: the step is too short to reach the dividing plane.
    best_valid, best_n, best_support, best_gap = _certify_unoriented(wp.cross(pb - pa, pc - pa), point, 1, face, 3)
    if best_valid and best_gap > 2.0 * eps:
        v_approach = wp.max(-wp.dot(best_n, dv), 0.0)
        f_approach = wp.max(wp.vec4(wp.dot(best_n, da), wp.dot(best_n, db), wp.dot(best_n, dc), 0.0))
        total = v_approach + f_approach
        if total <= 0.0:
            return
        lo = wp.max(0.05, eps / best_gap)
        ratio = wp.clamp(f_approach / total, lo, 1.0 - lo)
        if v_approach <= (1.0 - ratio) * best_gap - eps and f_approach <= ratio * best_gap - eps:
            return
        # The plane of the face separates: it is a valid dividing plane. The search for the widest gap below
        # runs only when it does not (a flat or turned tet).
        first_plane, _first = division_plane(best_n, best_support, best_gap, v_approach, f_approach, eps)
        _clip_vertex(iv, pv, dv, best_n, first_plane, gamma, eps, fractions)
        _clip_vertex(ia, pa, da, -best_n, first_plane, gamma, eps, fractions)
        _clip_vertex(ib, pb, db, -best_n, first_plane, gamma, eps, fractions)
        _clip_vertex(ic, pc, dc, -best_n, first_plane, gamma, eps, fractions)
        return
    if not best_valid:
        best_gap = float(0.0)

    closest, _ = triangle_closest_point(pa, pb, pc, pv)
    valid, n, support, gap = _certify_unoriented(pv - closest, point, 1, face, 3)
    if valid and gap > best_gap:
        best_valid, best_n, best_support, best_gap = valid, n, support, gap
    if (not best_valid) or best_gap < 2.0 * eps:
        face_n = _feature_cross(pb - pa, pc - pa)
        for k in range(3):
            axis = wp.cross(face_n, pb - pa)
            if k == 1:
                axis = wp.cross(face_n, pc - pa)
            elif k == 2:
                axis = wp.cross(face_n, pc - pb)
            valid, n, support, gap = _certify_unoriented(axis, point, 1, face, 3)
            if valid and gap > best_gap:
                best_valid, best_n, best_support, best_gap = valid, n, support, gap
    if (not best_valid) or best_gap <= 0.0:
        return
    v_approach = wp.max(-wp.dot(best_n, dv), 0.0)
    f_approach = wp.max(wp.vec4(wp.dot(best_n, da), wp.dot(best_n, db), wp.dot(best_n, dc), 0.0))
    plane, _ratio = division_plane(best_n, best_support, best_gap, v_approach, f_approach, eps)
    _clip_vertex(iv, pv, dv, best_n, plane, gamma, eps, fractions)
    _clip_vertex(ia, pa, da, -best_n, plane, gamma, eps, fractions)
    _clip_vertex(ib, pb, db, -best_n, plane, gamma, eps, fractions)
    _clip_vertex(ic, pc, dc, -best_n, plane, gamma, eps, fractions)


@wp.func
def _tet_edge_edge(ia0: int, ia1: int, ib0: int, ib1: int,
                   origin: wp.array[wp.vec3], displacement: wp.array[wp.vec3],
                   gamma: float, min_eps: float, fractions: wp.array[float]):
    """One split of a tet: the edge ``ia0-ia1`` against the opposite edge ``ib0-ib1``."""
    pa0, pa1, pb0, pb1 = origin[ia0], origin[ia1], origin[ib0], origin[ib1]
    da0, da1, db0, db1 = displacement[ia0], displacement[ia1], displacement[ib0], displacement[ib1]
    eps = wp.max(_pair_eps(pa0, pa1, pb0, pb1), min_eps)
    first = wp.mat33(0.0)
    first[0] = pa0
    first[1] = pa1
    second = wp.mat33(0.0)
    second[0] = pb0
    second[1] = pb1
    ea, eb = pa1 - pa0, pb1 - pb0

    # The common normal of the two edges first, as for the face.
    best_valid, best_n, best_support, best_gap = _certify_unoriented(wp.cross(ea, eb), first, 2, second, 2)
    if best_valid and best_gap > 2.0 * eps:
        a_approach = wp.max(wp.vec3(-wp.dot(best_n, da0), -wp.dot(best_n, da1), 0.0))
        b_approach = wp.max(wp.vec3(wp.dot(best_n, db0), wp.dot(best_n, db1), 0.0))
        total = a_approach + b_approach
        if total <= 0.0:
            return
        lo = wp.max(0.05, eps / best_gap)
        ratio = wp.clamp(b_approach / total, lo, 1.0 - lo)
        if a_approach <= (1.0 - ratio) * best_gap - eps and b_approach <= ratio * best_gap - eps:
            return
        first_plane, _first = division_plane(best_n, best_support, best_gap, a_approach, b_approach, eps)
        _clip_vertex(ia0, pa0, da0, best_n, first_plane, gamma, eps, fractions)
        _clip_vertex(ia1, pa1, da1, best_n, first_plane, gamma, eps, fractions)
        _clip_vertex(ib0, pb0, db0, -best_n, first_plane, gamma, eps, fractions)
        _clip_vertex(ib1, pb1, db1, -best_n, first_plane, gamma, eps, fractions)
        return
    if not best_valid:
        best_gap = float(0.0)

    st = wp.closest_point_edge_edge(pa0, pa1, pb0, pb1, _SMALL_SQ)
    axis0 = pa0 + st[0] * ea - pb0 - st[1] * eb
    valid, n, support, gap = _certify_unoriented(axis0, first, 2, second, 2)
    if valid and gap > best_gap:
        best_valid, best_n, best_support, best_gap = valid, n, support, gap
    if (not best_valid) or best_gap < 2.0 * eps:
        ea2, eb2 = wp.length_sq(ea), wp.length_sq(eb)
        for k in range(6):
            axis = pa0 - _closest_on_segment(pa0, pb0, pb1)
            if k == 1:
                axis = pa1 - _closest_on_segment(pa1, pb0, pb1)
            elif k == 2:
                axis = _closest_on_segment(pb0, pa0, pa1) - pb0
            elif k == 3:
                axis = _closest_on_segment(pb1, pa0, pa1) - pb1
            elif k == 4:
                axis = wp.vec3(0.0)
                if ea2 > _SMALL_SQ:
                    axis = axis0 - wp.dot(axis0, ea) / ea2 * ea
            elif k == 5:
                axis = wp.vec3(0.0)
                if eb2 > _SMALL_SQ:
                    axis = axis0 - wp.dot(axis0, eb) / eb2 * eb
            valid, n, support, gap = _certify_unoriented(axis, first, 2, second, 2)
            if valid and gap > best_gap:
                best_valid, best_n, best_support, best_gap = valid, n, support, gap
    if (not best_valid) or best_gap <= 0.0:
        return
    a_approach = wp.max(wp.vec3(-wp.dot(best_n, da0), -wp.dot(best_n, da1), 0.0))
    b_approach = wp.max(wp.vec3(wp.dot(best_n, db0), wp.dot(best_n, db1), 0.0))
    plane, _ratio = division_plane(best_n, best_support, best_gap, a_approach, b_approach, eps)
    _clip_vertex(ia0, pa0, da0, best_n, plane, gamma, eps, fractions)
    _clip_vertex(ia1, pa1, da1, best_n, plane, gamma, eps, fractions)
    _clip_vertex(ib0, pb0, db0, -best_n, plane, gamma, eps, fractions)
    _clip_vertex(ib1, pb1, db1, -best_n, plane, gamma, eps, fractions)


@wp.kernel(module="unique", module_options={"enable_backward": False})
def _count_projection(refresh: wp.array[wp.int32], fractions: wp.array[float], stats: wp.array[wp.int32]):
    """Profiling only (``GameDAT.profile``): projections, projections that ask for a refresh, cut vertices."""
    i = wp.tid()
    if i == 0:
        stats[0] += 1
        stats[1] += refresh[0]
    if fractions[i] < 1.0:
        wp.atomic_add(stats, 2, 1)


@wp.kernel(module="unique", module_options={"fuse_fp": False, "enable_backward": False})
def _apply_truncation_progress(
    reference: wp.array[wp.vec3], current: wp.array[wp.vec3],
    displacement: wp.array[wp.vec3], fractions: wp.array[float], radius: float,
    positions: wp.array[wp.vec3],
    refresh_radius: float, moved_start: int, refresh: wp.array[wp.int32],
    min_step: float, again: wp.array[wp.int32],
):
    """``_apply_truncation`` of the release (keep the two in step), and one more output: ``again`` is set when
    a vertex that a plane cut (its fraction is under 1) still moved by ``min_step`` or more. Such a vertex
    can go on in a next projection from its new place."""
    i = wp.tid()
    point = current[i]
    direction = displacement[i] * fractions[i]
    offset = point - reference[i]
    a = wp.dot(direction, direction)
    b = 2.0 * wp.dot(offset, direction)
    c = wp.dot(offset, offset) - radius * radius
    budget = float(1.0)
    if wp.length(offset + direction) > radius and a > 0.0:
        disc = wp.sqrt(wp.max(b * b - 4.0 * a * c, 0.0))
        root = float(0.0)
        if b >= 0.0:
            root = -2.0 * c / wp.max(b + disc, 1.0e-30)
        else:
            root = (-b + disc) / wp.max(2.0 * a, 1.0e-30)
        budget = wp.clamp(root, 0.0, 1.0)
    pos = point + direction * budget
    positions[i] = pos
    if budget < 1.0 or wp.length(pos - reference[i]) >= refresh_radius:
        wp.atomic_max(refresh, 0, 1)
    if moved_start >= 0 and i >= moved_start:
        if pos[0] != point[0] or pos[1] != point[1] or pos[2] != point[2]:
            wp.atomic_max(refresh, 1, 1)
    if fractions[i] < 1.0 and wp.length_sq(pos - point) >= min_step * min_step:
        wp.atomic_max(again, 0, 1)


@wp.kernel(module="unique", module_options={"enable_backward": False})
def _tet_truncate(origin: wp.array[wp.vec3], displacement: wp.array[wp.vec3], tets: wp.array2d[wp.int32],
                  gamma: float, min_eps: float, fractions: wp.array[float]):
    """The 7 splits of each tet as DAT pairs."""
    tet = wp.tid()
    i0, i1, i2, i3 = tets[tet, 0], tets[tet, 1], tets[tet, 2], tets[tet, 3]
    far = wp.max(wp.max(wp.length_sq(displacement[i0]), wp.length_sq(displacement[i1])),
                 wp.max(wp.length_sq(displacement[i2]), wp.length_sq(displacement[i3])))
    if far == 0.0:
        return
    # A tet whose four vertices each move less than the radius of its inscribed sphere cannot turn or go
    # flat, whatever fraction each vertex gets: the width of a tet is at least two radii. The bound of the
    # radius is 3 V / A with each face area at most that of a triangle of the longest edge:
    # sqrt(3) V / L^2 = _INRADIUS_BOUND * (6 V) / L^2. Such a tet needs no split.
    p0, p1, p2, p3 = origin[i0], origin[i1], origin[i2], origin[i3]
    e1, e2, e3 = p1 - p0, p2 - p0, p3 - p0
    six_volume = wp.abs(wp.dot(wp.cross(e1, e2), e3))
    longest = wp.max(wp.max(wp.max(wp.length_sq(e1), wp.length_sq(e2)), wp.max(wp.length_sq(e3), wp.length_sq(p2 - p1))),
                     wp.max(wp.length_sq(p3 - p1), wp.length_sq(p3 - p2)))
    if (wp.sqrt(far) + 2.0 * min_eps) * longest < _INRADIUS_BOUND * six_volume:
        return
    _tet_vertex_face(i0, i1, i2, i3, origin, displacement, gamma, min_eps, fractions)
    _tet_vertex_face(i1, i0, i2, i3, origin, displacement, gamma, min_eps, fractions)
    _tet_vertex_face(i2, i0, i1, i3, origin, displacement, gamma, min_eps, fractions)
    _tet_vertex_face(i3, i0, i1, i2, origin, displacement, gamma, min_eps, fractions)
    _tet_edge_edge(i0, i1, i2, i3, origin, displacement, gamma, min_eps, fractions)
    _tet_edge_edge(i0, i2, i1, i3, origin, displacement, gamma, min_eps, fractions)
    _tet_edge_edge(i0, i3, i1, i2, origin, displacement, gamma, min_eps, fractions)


class GameDAT(DAT):
    """``DAT`` of the release with the room and the tets in the same pass.

    ``step``: the buffer ``GameEnergy.step`` (the room of this substep, in
    the solver frame). ``room`` and ``tets`` turn the two guards on."""

    def __init__(self, model, step: torch.Tensor, *, query_radius=0.02, gamma=0.85, room=True, tets=True,
                 predictor_rounds: int = 8, progress: bool = False):
        super().__init__(model, query_radius=query_radius, gamma=gamma)
        self.room = bool(room)
        self.tets = bool(tets)
        # The predictor of the solver reads these two (PATCHES.md): the cap of its rounds, and a flag that
        # asks for one more round while a cut vertex makes progress (``None``: the rule of the release).
        self.predictor_rounds = int(predictor_rounds)
        self.again = torch.zeros(1, dtype=torch.int32, device=model.rest.device) if progress else None
        self._again_arg = self.again if progress else torch.zeros(1, dtype=torch.int32, device=model.rest.device)
        self._step = step
        self._tets_i32 = model.tets.to(torch.int32).contiguous()
        self._tets_wp = from_torch(self._tets_i32)
        # Profiling (set ``profile`` before the graph is captured): projections, refresh requests, cut vertices.
        self.profile = False
        self.stats = torch.zeros(4, dtype=torch.int32, device=model.rest.device)

    @torch.no_grad()
    def project(self, snapshot, proposed: torch.Tensor, current: torch.Tensor,
                *, pair_counts=None, track_moved_from: int = -1) -> Projection:
        # The body of ``DAT.project`` of the release, with the room in the first kernel and the tets before the
        # last one. Keep the two in step when the vendored file changes.
        positions = torch.empty_like(current, memory_format=torch.contiguous_format)
        refresh_len = 2 if track_moved_from >= 0 else 1
        refresh = torch.empty(refresh_len, device=current.device, dtype=torch.int32)

        origin_arg = (current, wp.vec3)
        counts_arg = self._empty_counts_wp if pair_counts is None else pair_counts

        pairs = snapshot.contacts
        vt_n = pairs.vertex_ids.numel()
        ee_n = pairs.edge_a.numel()

        launch = self.launcher.launch
        with wp.ScopedStream(warp_stream(current.device), sync_enter=False, sync_exit=False):
            if self.room:
                launch(_init_room_projection, len(current), [
                    (proposed, wp.vec3), origin_arg, self._disp_wp,
                    self._vert_bounds_wp, self._fractions_wp, refresh, self._step, ROOM_MARGIN,
                    self._again_arg])
            else:
                launch(_init_projection, len(current), [
                    (proposed, wp.vec3), origin_arg, self._disp_wp,
                    self._vert_bounds_wp, self._fractions_wp, refresh])
            if vt_n or ee_n:
                nf = len(self._faces_i32) if vt_n else 0
                ne = len(self._edges_i32) if ee_n else 0
                fb_wp = self._face_bounds_wp if vt_n else self._empty_bounds_wp
                eb_wp = self._edge_bounds_wp if ee_n else self._empty_bounds_wp
                launch(_build_prim_bounds, max(nf, ne), inputs=[
                    origin_arg, self._disp_wp, self._faces_wp, self._edges_wp, fb_wp, eb_wp])
                max_threads = self.launcher.max_blocks * 256
                if vt_n:
                    stride = min(vt_n, max_threads) if max_threads else vt_n
                    launch(_vt_truncate, stride, inputs=[
                        origin_arg, self._disp_wp, self._vert_bounds_wp, fb_wp, self._faces_wp,
                        pairs.vertex_ids, pairs.face_ids,
                        counts_arg, stride, self.gamma, self._fractions_wp])
                if ee_n:
                    stride = min(ee_n, max_threads) if max_threads else ee_n
                    launch(_ee_truncate, stride, inputs=[
                        origin_arg, self._disp_wp, eb_wp, self._edges_wp,
                        pairs.edge_a, pairs.edge_b,
                        counts_arg, stride, self.gamma, self._fractions_wp])
            if self.tets:
                launch(_tet_truncate, len(self._tets_i32), inputs=[
                    origin_arg, self._disp_wp, self._tets_wp, self.gamma, TET_MIN_EPS, self._fractions_wp])
            if self.again is None:
                launch(_apply_truncation, len(current), [
                    (snapshot.reference, wp.vec3), origin_arg, self._disp_wp, self._fractions_wp,
                    self.radius, (positions, wp.vec3), self.radius * (1 - 1e-6),
                    track_moved_from, refresh])
            else:
                if not self.room:                         # the room kernel clears the flag
                    self.again.zero_()
                launch(_apply_truncation_progress, len(current), [
                    (snapshot.reference, wp.vec3), origin_arg, self._disp_wp, self._fractions_wp,
                    self.radius, (positions, wp.vec3), self.radius * (1 - 1e-6),
                    track_moved_from, refresh, PROGRESS_SHARE * self.radius, self.again])
            if self.profile:
                launch(_count_projection, len(current), inputs=[refresh, self._fractions_wp, self.stats])
        return Projection(positions, refresh)
