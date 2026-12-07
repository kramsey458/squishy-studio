// SPDX-License-Identifier: Apache-2.0
/**
 * WGSL compute shaders for the WebGPU NeDO tetrahedral soft-body solver.
 *
 * Derived work. The network, the energy and the solver loop are a port of the vendored NeDO source
 * (third_party/nedo/, Apache-2.0, see NOTICE). The Divide and Truncate (DAT) shaders and the
 * closest-point and separator functions (SHADER_DAT and its helpers) follow
 * third_party/nedo/nedo/collision/dat.py and separators.py, which are adapted from Newton
 * (Copyright (c) The Newton Developers, Apache-2.0). No code comes from any web demo.
 *
 * Co-moving frame (client/src/webgpu/frame.js, ported from physics/frame.py) keeps bulk motion out
 * of DAT; pair-buffer overflow freezes vertices on-GPU so no pair is ever silently dropped;
 * self-contact gradients accumulate in fixed-point i32 (1/65536 N) for bit-deterministic runs.
 *
 * Design invariants:
 * - Every shader uses <= 8 storage buffer bindings (universal WebGPU spec minimum).
 * - Every shader uses <= 16,384 bytes of workgroup storage (universal WebGPU spec minimum).
 * - Zero 64-bit atomics; deterministic reductions for tet gather, self-contact grad, and NN pool.
 * - Register-blocked 12x1 matmul inner loops; FP16 path uses workgroup_size(32, 8) + vec4<f16> tiles
 *   for 100% uniform SIMD-group weight broadcast on Apple Metal / modern GPUs.
 * - Indirect dispatch arguments live in a dedicated buffer separate from pair_counts to avoid
 *   WebGPU Indirect|Storage(read-write) synchronization scope hazards.
 */

const COMMON_MATH = /* wgsl */ `
const TINY_F32: f32 = 1.17549435e-38;
const INV_SQRT2: f32 = 0.7071067811865476;
const LN_EPS: f32 = 1.0e-5;
const SMALL_LEN_EPS: f32 = 1.0e-9;
const SEPARATION_EPS: f32 = 1.0e-6;
const FP32_EPS: f32 = 1.1920929e-7;
const ULP_FACTOR: f32 = 4.0;

fn safe_tanh(x: f32) -> f32 {
  return tanh(clamp(x, -20.0, 20.0));
}

fn soft_clip(x: f32) -> f32 {
  return 10.0 * safe_tanh(x * 0.1);
}

fn silu(x: f32) -> f32 {
  return x / (1.0 + exp(-clamp(x, -40.0, 40.0)));
}

// Abramowitz & Stegun 7.1.26 erf approximation: max error < 1.5e-7 across f32.
fn erf_approx(x: f32) -> f32 {
  let s = select(-1.0, 1.0, x >= 0.0);
  let ax = abs(x);
  let t = 1.0 / (1.0 + 0.3275911 * ax);
  let poly = t * (0.254829592 + t * (-0.284496736 + t * (1.421413741 + t * (-1.453152027 + t * 1.061405429))));
  return s * (1.0 - poly * exp(-min(ax * ax, 80.0)));
}

fn gelu(x: f32) -> f32 {
  return 0.5 * x * (1.0 + erf_approx(x * INV_SQRT2));
}

fn separation_eps(scale: f32) -> f32 {
  return max(SEPARATION_EPS, ULP_FACTOR * FP32_EPS * scale);
}

fn contact_potential_load(distance: f32, radius: f32, stiffness: f32) -> f32 {
  let pen = max(radius - distance, 0.0);
  return stiffness * (pen / radius) * pen;
}

// C1-continuous linear extension beyond distance=0 for moving kinematic launch surfaces:
// prevents quadratic blowup if a 0.30 m cannon piston advances > body_radius while
// delivering firm, non-saturating launch acceleration.
fn pusher_contact_load(distance: f32, radius: f32, stiffness: f32) -> f32 {
  let pen = max(radius - distance, 0.0);
  if (pen <= radius) {
    return stiffness * (pen / radius) * pen;
  }
  return stiffness * (2.0 * pen - radius);
}

fn friction_grad(relative: vec3<f32>, normal: vec3<f32>, fload: f32, eps: f32) -> vec3<f32> {
  let tangent = relative - dot(relative, normal) * normal;
  let dist = length(tangent);
  if (dist <= 0.0) {
    return vec3<f32>(0.0);
  }
  let ratio = min(dist / eps, 1.0);
  var deriv = fload;
  if (dist < eps) {
    deriv = fload * ratio * (2.0 - ratio);
  }
  var g = deriv * (tangent / dist);
  g = g - dot(g, normal) * normal;
  return g;
}

struct TriClosest {
  point: vec3<f32>,
  bary: vec3<f32>,
}

fn triangle_closest_point(a: vec3<f32>, b: vec3<f32>, c: vec3<f32>, p: vec3<f32>) -> TriClosest {
  let ab = b - a;
  let ac = c - a;
  let normal = cross(ab, ac);
  let area_sq = dot(normal, normal);
  if (area_sq > 0.0) {
    let v = dot(cross(p - a, ac), normal) / area_sq;
    let w = dot(cross(ab, p - a), normal) / area_sq;
    let u = 1.0 - v - w;
    if (min(u, min(v, w)) >= 0.0) {
      return TriClosest(a + v * ab + w * ac, vec3<f32>(u, v, w));
    }
  }
  var verts = array<vec3<f32>, 3>(a, b, c);
  var closest = a;
  var bary = vec3<f32>(1.0, 0.0, 0.0);
  var best = dot(p - a, p - a);
  for (var i = 0u; i < 3u; i = i + 1u) {
    let j = (i + 1u) % 3u;
    let edge = verts[j] - verts[i];
    let len_sq = dot(edge, edge);
    if (len_sq > 0.0) {
      let t = clamp(dot(p - verts[i], edge) / len_sq, 0.0, 1.0);
      let pt = verts[i] + t * edge;
      let d2 = dot(p - pt, p - pt);
      if (d2 < best) {
        best = d2;
        closest = pt;
        bary = vec3<f32>(0.0);
        bary[i] = 1.0 - t;
        bary[j] = t;
      }
    }
  }
  return TriClosest(closest, bary);
}

fn closest_point_edge_edge(a: vec3<f32>, b: vec3<f32>, c: vec3<f32>, d: vec3<f32>, eps: f32) -> vec2<f32> {
  let d1 = b - a;
  let d2 = d - c;
  let r = a - c;
  let aa = dot(d1, d1);
  let ee = dot(d2, d2);
  let f = dot(d2, r);
  var s = 0.0;
  var t = 0.0;
  if (aa <= eps && ee <= eps) {
    return vec2<f32>(0.0, 0.0);
  }
  if (aa <= eps) {
    t = clamp(f / ee, 0.0, 1.0);
    return vec2<f32>(0.0, t);
  }
  let cc = dot(d1, r);
  if (ee <= eps) {
    s = clamp(-cc / aa, 0.0, 1.0);
    return vec2<f32>(s, 0.0);
  }
  let bb = dot(d1, d2);
  let denom = aa * ee - bb * bb;
  if (denom > eps * aa * ee) {
    s = clamp((bb * f - cc * ee) / denom, 0.0, 1.0);
  } else {
    s = 0.0;
  }
  t = (bb * s + f) / ee;
  if (t < 0.0) {
    t = 0.0;
    s = clamp(-cc / aa, 0.0, 1.0);
  } else if (t > 1.0) {
    t = 1.0;
    s = clamp((bb - cc) / aa, 0.0, 1.0);
  }
  return vec2<f32>(s, t);
}
fn barrier_box_contact(p: vec3<f32>, b: vec4<f32>) -> vec4<f32> {
  // Returns (nx, ny, gap, 0.0) for XY-extruded kinematic AABB [b.x, b.y] x [b.z, b.w].
  let cx = clamp(p.x, b.x, b.y);
  let cy = clamp(p.y, b.z, b.w);
  let dx = p.x - cx;
  let dy = p.y - cy;
  let d2 = dx * dx + dy * dy;
  if (d2 > 1.0e-16) {
    let dist = sqrt(d2);
    return vec4<f32>(dx / dist, dy / dist, dist, 0.0);
  }
  let d_lx = p.x - b.x;
  let d_hx = b.y - p.x;
  let d_ly = p.y - b.z;
  let d_hy = b.w - p.y;
  var best = d_lx;
  var nx = -1.0;
  var ny = 0.0;
  if (d_hx < best) { best = d_hx; nx = 1.0; ny = 0.0; }
  if (d_ly < best) { best = d_ly; nx = 0.0; ny = -1.0; }
  if (d_hy < best) { best = d_hy; nx = 0.0; ny = 1.0; }
  return vec4<f32>(nx, ny, -best, 0.0);
}
`;

// Packed Uniform struct (16 vec4 = 256 bytes == 256-byte dynamic uniform slot)
const SIM_PARAMS_STRUCT = /* wgsl */ `
struct SimParams {
  n_verts: u32,
  n_tets: u32,
  n_stat_wg: u32,
  n_pool_wg: u32,

  dt: f32,
  gravity: f32,
  mu: f32,
  lam: f32,

  damping: f32,
  min_log_scale: f32,
  body_radius: f32,
  body_k: f32,

  friction: f32,
  friction_eps_dt: f32,
  self_radius: f32,
  self_k: f32,

  floor_y: f32,
  ceil_y: f32,
  room_hx: f32,
  room_hz: f32,

  enable_room: u32,
  enable_self_contact: u32,
  predictor_gravity: u32,
  enable_dat: u32,

  query_radius: f32,
  dat_gamma: f32,
  dat_radius: f32,
  dat_refresh_radius: f32,

  n_faces: u32,
  n_surf_edges: u32,
  n_surf_verts: u32,
  max_pairs: u32,

  grab_target: vec4<f32>,
  grab_anchor: vec4<f32>,
  plate: vec4<f32>,
  frame_offset_next: vec4<f32>,
  frame_step: vec4<f32>,
  vel_shift: vec4<f32>,
  pusher: vec4<f32>,
  barrier: vec4<f32>,
}
`;

const WEIGHT_OFFSETS = /* wgsl */ `
const OFF_W1: u32 = 0u;
const OFF_B1: u32 = 288u;
const OFF_W2: u32 = 312u;
const OFF_B2: u32 = 2616u;
const OFF_GAMMA1: u32 = 2640u;
const OFF_BETA1: u32 = 2664u;
const OFF_P: u32 = 2688u;
const OFF_BP: u32 = 4992u;
const OFF_W3: u32 = 5016u;
const OFF_B3: u32 = 14232u;
const OFF_W4: u32 = 14328u;
const OFF_B4: u32 = 23544u;
const OFF_D1: u32 = 23568u;
const OFF_BD1: u32 = 25872u;
const OFF_D2: u32 = 25896u;
const OFF_BD2: u32 = 25992u;
const OFF_S1: u32 = 25993u;
const OFF_BS1: u32 = 28297u;
const OFF_S2: u32 = 28321u;
const OFF_BS2: u32 = 28417u;
`;

export const SHADER_PREPARE_FINISH = /* wgsl */ `
${SIM_PARAMS_STRUCT}

@group(0) @binding(0) var<uniform> params: SimParams;
@group(0) @binding(1) var<storage, read_write> x0: array<vec4<f32>>;
@group(0) @binding(2) var<storage, read_write> vel: array<vec4<f32>>;
@group(0) @binding(3) var<storage, read_write> inertial: array<vec4<f32>>;
@group(0) @binding(4) var<storage, read_write> x_cand: array<vec4<f32>>;
@group(0) @binding(5) var<storage, read_write> dir_or_disp: array<vec4<f32>>;
@group(0) @binding(6) var<storage, read_write> vel_stats: array<vec4<f32>>;
@group(0) @binding(7) var<storage, read_write> pair_counts: array<u32>;

var<workgroup> sm_mv: array<vec4<f32>, 64>;
var<workgroup> sm_vmin: array<vec3<f32>, 64>;
var<workgroup> sm_vmax: array<vec3<f32>, 64>;
var<workgroup> sm_xmin: array<vec3<f32>, 64>;
var<workgroup> sm_xmax: array<vec3<f32>, 64>;

@compute @workgroup_size(64)
fn prepare_substep(@builtin(global_invocation_id) gid: vec3<u32>) {
  let i = gid.x;
  if (i >= params.n_verts) { return; }
  let overflowed = (params.enable_dat != 0u) && (pair_counts[5] != 0u);
  let p0 = x0[i];
  var v0 = vel[i].xyz;
  if (!overflowed) {
    v0 = v0 - params.vel_shift.xyz;
    vel[i] = vec4<f32>(v0, vel[i].w);
  }
  let m = inertial[i].w;
  let pinned = p0.w < 0.0;
  var in_pos = p0.xyz + (params.dt * params.damping) * v0;
  if (pinned) {
    in_pos = p0.xyz - params.frame_step.xyz;
  }
  inertial[i] = vec4<f32>(in_pos, m);

  var pred_pos = in_pos;
  if (params.predictor_gravity != 0u && !pinned) {
    pred_pos.y = pred_pos.y - params.gravity * params.dt * params.dt;
  }
  if (!pinned && (params.pusher.y * params.pusher.y + params.pusher.z * params.pusher.z) > 0.5) {
    let pn = vec3<f32>(params.pusher.y, params.pusher.z, 0.0);
    let pred_w = pred_pos + params.frame_offset_next.xyz;
    let s_pred = dot(pred_w, pn);
    let s_lim = params.pusher.x + 1.0e-4;
    if (s_pred < s_lim) {
      pred_pos = pred_pos + (s_lim - s_pred) * pn;
    }
  }
  if (params.enable_dat != 0u) {
    let d = select(pred_pos - p0.xyz, vec3<f32>(0.0), overflowed);
    x_cand[i] = vec4<f32>(p0.xyz, length(d));
    dir_or_disp[i] = vec4<f32>(d, 0.0);
  } else {
    x_cand[i] = vec4<f32>(pred_pos, 0.0);
  }
}

@compute @workgroup_size(64)
fn finish_substep(
  @builtin(global_invocation_id) gid: vec3<u32>,
  @builtin(local_invocation_id) lid: vec3<u32>,
  @builtin(workgroup_id) wid: vec3<u32>
) {
  let i = gid.x;
  let l = lid.x;
  let valid = i < params.n_verts;
  let overflowed = (params.enable_dat != 0u) && (pair_counts[5] != 0u);

  var mv = vec4<f32>(0.0);
  var vmin = vec3<f32>(1.0e30);
  var vmax = vec3<f32>(-1.0e30);
  var xmin = vec3<f32>(1.0e30);
  var xmax = vec3<f32>(-1.0e30);
  if (valid) {
    let p0 = x0[i];
    var v_out = vel[i].xyz;
    var x_out = p0.xyz;
    if (!overflowed) {
      let xc = x_cand[i].xyz;
      v_out = (xc - p0.xyz) / params.dt;
      vel[i] = vec4<f32>(v_out, vel[i].w);
      x0[i] = vec4<f32>(xc, p0.w);
      x_out = xc;
    }
    let m = inertial[i].w;
    mv = vec4<f32>(v_out * m, m);
    vmin = v_out;
    vmax = v_out;
    xmin = x_out;
    xmax = x_out;
  }
  if (i == 0u && !overflowed) {
    pair_counts[7] = pair_counts[7] + 1u;
  }

  sm_mv[l] = mv;
  sm_vmin[l] = vmin;
  sm_vmax[l] = vmax;
  sm_xmin[l] = xmin;
  sm_xmax[l] = xmax;
  workgroupBarrier();

  for (var s = 32u; s > 0u; s = s >> 1u) {
    if (l < s) {
      sm_mv[l] = sm_mv[l] + sm_mv[l + s];
      sm_vmin[l] = min(sm_vmin[l], sm_vmin[l + s]);
      sm_vmax[l] = max(sm_vmax[l], sm_vmax[l + s]);
      sm_xmin[l] = min(sm_xmin[l], sm_xmin[l + s]);
      sm_xmax[l] = max(sm_xmax[l], sm_xmax[l + s]);
    }
    workgroupBarrier();
  }

  if (l == 0u) {
    let b = wid.x * 5u;
    vel_stats[b] = sm_mv[0];
    vel_stats[b + 1u] = vec4<f32>(sm_vmin[0], 0.0);
    vel_stats[b + 2u] = vec4<f32>(sm_vmax[0], 0.0);
    vel_stats[b + 3u] = vec4<f32>(sm_xmin[0], 0.0);
    vel_stats[b + 4u] = vec4<f32>(sm_xmax[0], 0.0);
  }
}
`;

export const SHADER_TET_FORCES = /* wgsl */ `
${SIM_PARAMS_STRUCT}

@group(0) @binding(0) var<uniform> params: SimParams;
@group(0) @binding(1) var<storage, read> x_cand: array<vec4<f32>>;
@group(0) @binding(2) var<storage, read> tets: array<vec4<u32>>;
@group(0) @binding(3) var<storage, read> tet_rest: array<vec4<f32>>;
@group(0) @binding(4) var<storage, read_write> tet_grad: array<vec4<f32>>;

@compute @workgroup_size(64)
fn tet_forces(@builtin(global_invocation_id) gid: vec3<u32>) {
  let t = gid.x;
  if (t >= params.n_tets) { return; }
  let idx = tets[t];
  let xi = x_cand[idx.x].xyz;
  let d0 = x_cand[idx.y].xyz - xi;
  let d1 = x_cand[idx.z].xyz - xi;
  let d2 = x_cand[idx.w].xyz - xi;

  let base = t * 3u;
  let r0 = tet_rest[base];
  let r1 = tet_rest[base + 1u];
  let r2 = tet_rest[base + 2u];
  let vol = r0.w;

  let f0 = d0 * r0.x + d1 * r1.x + d2 * r2.x;
  let f1 = d0 * r0.y + d1 * r1.y + d2 * r2.y;
  let f2 = d0 * r0.z + d1 * r1.z + d2 * r2.z;

  let c0 = cross(f1, f2);
  let c1 = cross(f2, f0);
  let c2 = cross(f0, f1);

  let mu = params.mu;
  let lam = params.lam;
  let pressure = lam * (dot(f0, c0) - 1.0 - mu / lam);

  let p0 = mu * f0 + pressure * c0;
  let p1 = mu * f1 + pressure * c1;
  let p2 = mu * f2 + pressure * c2;

  let gj = vol * (p0 * r0.x + p1 * r0.y + p2 * r0.z);
  let gk = vol * (p0 * r1.x + p1 * r1.y + p2 * r1.z);
  let gl = vol * (p0 * r2.x + p1 * r2.y + p2 * r2.z);
  let gi = -(gj + gk + gl);

  let out_base = t * 4u;
  tet_grad[out_base]      = vec4<f32>(gi, 0.0);
  tet_grad[out_base + 1u] = vec4<f32>(gj, 0.0);
  tet_grad[out_base + 2u] = vec4<f32>(gk, 0.0);
  tet_grad[out_base + 3u] = vec4<f32>(gl, 0.0);
}
`;

export const SHADER_VERTEX_GRAD_REDUCE = /* wgsl */ `
${COMMON_MATH}
${SIM_PARAMS_STRUCT}

@group(0) @binding(0) var<uniform> params: SimParams;
@group(0) @binding(1) var<storage, read> x_cand: array<vec4<f32>>;
@group(0) @binding(2) var<storage, read> x0: array<vec4<f32>>;
@group(0) @binding(3) var<storage, read> inertial: array<vec4<f32>>;
@group(0) @binding(4) var<storage, read> v_tet_csr: array<u32>;
@group(0) @binding(5) var<storage, read> tet_grad: array<vec4<f32>>;
@group(0) @binding(6) var<storage, read_write> contact_grad: array<u32>;
@group(0) @binding(7) var<storage, read_write> out_grad: array<vec4<f32>>;
@group(0) @binding(8) var<storage, read_write> stat: array<vec4<f32>>;

var<workgroup> sm_peak: array<f32, 64>;
var<workgroup> sm_sq: array<f32, 64>;
var<workgroup> sm_free: array<f32, 64>;
var<workgroup> sm_rpen: array<f32, 64>;

fn add_plane_contact(
  g_in: vec3<f32>, xi: vec3<f32>, x0i: vec3<f32>,
  plane_pt: vec3<f32>, normal: vec3<f32>, body_disp: vec3<f32>
) -> vec3<f32> {
  let gap = dot(xi - plane_pt, normal);
  let load = contact_potential_load(gap, params.body_radius, params.body_k);
  if (load <= 0.0) { return g_in; }
  let rel = (xi - x0i) - body_disp;
  let fg = friction_grad(rel, normal, params.friction * load, params.friction_eps_dt);
  return g_in - load * normal + fg;
}

@compute @workgroup_size(64)
fn vertex_grad_reduce(
  @builtin(global_invocation_id) gid: vec3<u32>,
  @builtin(local_invocation_id) lid: vec3<u32>,
  @builtin(workgroup_id) wid: vec3<u32>
) {
  let i = gid.x;
  let l = lid.x;
  let valid = i < params.n_verts;
  var g = vec3<f32>(0.0);
  var is_free = 0.0;
  var local_rpen = 0.0;

  if (valid) {
    let xi = x_cand[i].xyz;
    let p0 = x0[i];
    let in_m = inertial[i];
    let m = in_m.w;
    let inv_dt2 = 1.0 / (params.dt * params.dt);

    g = (m * inv_dt2) * (xi - in_m.xyz);
    g.y = g.y + params.gravity * m;

    let slot_base = params.n_verts + 1u;
    let start = v_tet_csr[i];
    let end = v_tet_csr[i + 1u];
    for (var s = start; s < end; s = s + 1u) {
      g = g + tet_grad[v_tet_csr[slot_base + s]].xyz;
    }

    let xi_w = xi + params.frame_offset_next.xyz;
    let x0_w = p0.xyz + (params.frame_offset_next.xyz - params.frame_step.xyz);

    if (params.enable_room != 0u) {
      let zero = vec3<f32>(0.0);
      let br = params.body_radius;
      local_rpen = max(local_rpen, br - (xi_w.y - params.floor_y));
      g = add_plane_contact(g, xi_w, x0_w, vec3<f32>(0.0, params.floor_y, 0.0), vec3<f32>(0.0, 1.0, 0.0), zero);
      if (params.ceil_y > params.floor_y) {
        local_rpen = max(local_rpen, br - (params.ceil_y - xi_w.y));
        g = add_plane_contact(g, xi_w, x0_w, vec3<f32>(0.0, params.ceil_y, 0.0), vec3<f32>(0.0, -1.0, 0.0), zero);
      }
      if (params.room_hx > 0.0) {
        local_rpen = max(local_rpen, br - (xi_w.x + params.room_hx));
        local_rpen = max(local_rpen, br - (params.room_hx - xi_w.x));
        g = add_plane_contact(g, xi_w, x0_w, vec3<f32>(-params.room_hx, 0.0, 0.0), vec3<f32>(1.0, 0.0, 0.0), zero);
        g = add_plane_contact(g, xi_w, x0_w, vec3<f32>( params.room_hx, 0.0, 0.0), vec3<f32>(-1.0, 0.0, 0.0), zero);
      }
      if (params.room_hz > 0.0) {
        local_rpen = max(local_rpen, br - (xi_w.z + params.room_hz));
        local_rpen = max(local_rpen, br - (params.room_hz - xi_w.z));
        g = add_plane_contact(g, xi_w, x0_w, vec3<f32>(0.0, 0.0, -params.room_hz), vec3<f32>(0.0, 0.0, 1.0), zero);
        g = add_plane_contact(g, xi_w, x0_w, vec3<f32>(0.0, 0.0,  params.room_hz), vec3<f32>(0.0, 0.0, -1.0), zero);
      }
      if (params.plate.w > 0.0) {
        g = add_plane_contact(
          g, xi_w, x0_w,
          vec3<f32>(0.0, params.plate.y, 0.0),
          vec3<f32>(0.0, -1.0, 0.0),
          vec3<f32>(0.0, params.plate.z, 0.0)
        );
      }
    }

    if (params.pusher.y * params.pusher.y + params.pusher.z * params.pusher.z > 0.5) {
      let pn = vec3<f32>(params.pusher.y, params.pusher.z, 0.0);
      let gap_p = dot(xi_w, pn) - params.pusher.x;
      local_rpen = max(local_rpen, params.body_radius - gap_p);
      let load_p = pusher_contact_load(gap_p, params.body_radius, params.body_k);
      if (load_p > 0.0) {
        let rel_p = (xi_w - x0_w) - pn * params.pusher.w;
        let fg_p = friction_grad(rel_p, pn, params.friction * load_p, params.friction_eps_dt);
        g = g - load_p * pn + fg_p;
      }
    }

    if (params.barrier.y > params.barrier.x && params.barrier.w > params.barrier.z) {
      let bc = barrier_box_contact(xi_w, params.barrier);
      let gap_b = bc.z;
      local_rpen = max(local_rpen, params.body_radius - gap_b);
      let load_b = contact_potential_load(gap_b, params.body_radius, params.body_k);
      if (load_b > 0.0) {
        let bn = vec3<f32>(bc.x, bc.y, 0.0);
        let rel_b = xi_w - x0_w;
        let fg_b = friction_grad(rel_b, bn, params.friction * load_b, params.friction_eps_dt);
        g = g - load_b * bn + fg_b;
      }
    }

    if (params.enable_self_contact != 0u) {
      let cbase = i * 3u;
      let cg = vec3<f32>(
        f32(bitcast<i32>(contact_grad[cbase])),
        f32(bitcast<i32>(contact_grad[cbase + 1u])),
        f32(bitcast<i32>(contact_grad[cbase + 2u]))
      ) * (1.0 / 65536.0);
      g = g + cg;
      contact_grad[cbase] = 0u;
      contact_grad[cbase + 1u] = 0u;
      contact_grad[cbase + 2u] = 0u;
    }

    if (params.grab_target.w > 0.0) {
      var w_grab = 0.0;
      if (params.grab_anchor.w > 0.0) {
        let d_anc = x0_w - params.grab_anchor.xyz;
        w_grab = exp(-dot(d_anc, d_anc) * params.grab_anchor.w);
      } else if (p0.w > 0.0) {
        w_grab = p0.w;
      }
      if (w_grab > 1.0e-3) {
        // Critically damped mass-proportional translation spring:
        // Pulls each vertex in the grabbed patch along delta = clamp(grab_target - grab_anchor, 0.40 m)
        // with natural frequency omega = sqrt(grab_target.w) and critical damping c = 2*omega,
        // preserving Boop's 3D volume and bounding terminal speed (~6 m/s) with zero runaway.
        let raw_delta = params.grab_target.xyz - params.grab_anchor.xyz;
        let dlen = length(raw_delta);
        let delta = select(raw_delta, raw_delta * (0.40 / dlen), dlen > 0.40);
        let k_acc = params.grab_target.w;
        let c_acc = 2.0 * sqrt(k_acc);
        let dx_w = xi_w - x0_w;
        let v_w = dx_w / params.dt;
        let g_grab = (m * w_grab) * (k_acc * (dx_w - delta) + c_acc * v_w);
        let g_max = select(120.0 * m, 195.0 * m, delta.y > 0.0);
        let g_len = length(g_grab);
        g = g + select(g_grab, g_grab * (g_max / g_len), g_len > g_max);
      }
    }

    let pinned = p0.w < 0.0;
    if (pinned) {
      g = vec3<f32>(0.0);
    } else {
      is_free = 1.0;
    }
    out_grad[i] = vec4<f32>(g, select(0.0, -1.0, pinned));
  }

  let local_peak = max(abs(g.x), max(abs(g.y), abs(g.z)));
  sm_peak[l] = local_peak;
  sm_free[l] = is_free;
  sm_rpen[l] = local_rpen;
  workgroupBarrier();

  for (var s = 32u; s > 0u; s = s >> 1u) {
    if (l < s) {
      sm_peak[l] = max(sm_peak[l], sm_peak[l + s]);
      sm_free[l] = sm_free[l] + sm_free[l + s];
      sm_rpen[l] = max(sm_rpen[l], sm_rpen[l + s]);
    }
    workgroupBarrier();
  }

  let wg_peak = sm_peak[0];
  let inv_peak = select(1.0, 1.0 / wg_peak, wg_peak > 0.0);
  let sc = g * inv_peak;
  sm_sq[l] = dot(sc, sc);
  workgroupBarrier();

  for (var s = 32u; s > 0u; s = s >> 1u) {
    if (l < s) {
      sm_sq[l] = sm_sq[l] + sm_sq[l + s];
    }
    workgroupBarrier();
  }

  if (l == 0u) {
    stat[wid.x] = vec4<f32>(wg_peak, sm_sq[0], sm_free[0], sm_rpen[0]);
  }
}

@compute @workgroup_size(64)
fn grad_reduce_only(
  @builtin(global_invocation_id) gid: vec3<u32>,
  @builtin(local_invocation_id) lid: vec3<u32>,
  @builtin(workgroup_id) wid: vec3<u32>
) {
  let i = gid.x;
  let l = lid.x;
  let valid = i < params.n_verts;
  var g = vec3<f32>(0.0);
  var is_free = 0.0;
  if (valid) {
    let rg = out_grad[i];
    if (rg.w == 0.0) {
      g = rg.xyz;
      is_free = 1.0;
    } else {
      out_grad[i] = vec4<f32>(0.0, 0.0, 0.0, rg.w);
    }
  }
  sm_peak[l] = max(abs(g.x), max(abs(g.y), abs(g.z)));
  sm_free[l] = is_free;
  workgroupBarrier();
  for (var s = 32u; s > 0u; s = s >> 1u) {
    if (l < s) {
      sm_peak[l] = max(sm_peak[l], sm_peak[l + s]);
      sm_free[l] = sm_free[l] + sm_free[l + s];
    }
    workgroupBarrier();
  }
  let wg_peak = sm_peak[0];
  let inv_peak = select(1.0, 1.0 / wg_peak, wg_peak > 0.0);
  let sc = g * inv_peak;
  sm_sq[l] = dot(sc, sc);
  workgroupBarrier();
  for (var s = 32u; s > 0u; s = s >> 1u) {
    if (l < s) {
      sm_sq[l] = sm_sq[l] + sm_sq[l + s];
    }
    workgroupBarrier();
  }
  if (l == 0u) {
    stat[wid.x] = vec4<f32>(wg_peak, sm_sq[0], sm_free[0], 0.0);
  }
}
`;

// Helper code generator for 12-channel register-blocked matmul over bank-conflict-free
// transposed tiles `tileName[k4 * BM + vx]` (all threads in a SIMD group read consecutive vx!).
// When useF16=true, uses native vec4<f16> FMA accumulation (2x ALU throughput on Metal-3 / modern GPUs)
// and widens the 4-lane sum to f32 once per row.
function genMatmul12(tileName, wOffExpr, rowStrideV4, kCountV4, initExprs, BM, useF16 = false) {
  if (useF16) {
    return /* wgsl */ `
    var p0 = vec4<f16>(0.0h); var p1 = vec4<f16>(0.0h); var p2 = vec4<f16>(0.0h); var p3 = vec4<f16>(0.0h);
    var p4 = vec4<f16>(0.0h); var p5 = vec4<f16>(0.0h); var p6 = vec4<f16>(0.0h); var p7 = vec4<f16>(0.0h);
    var p8 = vec4<f16>(0.0h); var p9 = vec4<f16>(0.0h); var p10 = vec4<f16>(0.0h); var p11 = vec4<f16>(0.0h);
    let wb = ${wOffExpr} + c0 * ${rowStrideV4}u;
    for (var k4 = 0u; k4 < ${kCountV4}u; k4 = k4 + 1u) {
      let xv = ${tileName}[k4 * ${BM}u + vx];
      let wk = wb + k4;
      p0  = fma(xv, W[wk + ${0 * rowStrideV4}u],  p0);
      p1  = fma(xv, W[wk + ${1 * rowStrideV4}u],  p1);
      p2  = fma(xv, W[wk + ${2 * rowStrideV4}u],  p2);
      p3  = fma(xv, W[wk + ${3 * rowStrideV4}u],  p3);
      p4  = fma(xv, W[wk + ${4 * rowStrideV4}u],  p4);
      p5  = fma(xv, W[wk + ${5 * rowStrideV4}u],  p5);
      p6  = fma(xv, W[wk + ${6 * rowStrideV4}u],  p6);
      p7  = fma(xv, W[wk + ${7 * rowStrideV4}u],  p7);
      p8  = fma(xv, W[wk + ${8 * rowStrideV4}u],  p8);
      p9  = fma(xv, W[wk + ${9 * rowStrideV4}u],  p9);
      p10 = fma(xv, W[wk + ${10 * rowStrideV4}u], p10);
      p11 = fma(xv, W[wk + ${11 * rowStrideV4}u], p11);
    }
    let ones4 = vec4<f32>(1.0);
    let a0  = ${initExprs[0]}  + dot(vec4<f32>(p0),  ones4);
    let a1  = ${initExprs[1]}  + dot(vec4<f32>(p1),  ones4);
    let a2  = ${initExprs[2]}  + dot(vec4<f32>(p2),  ones4);
    let a3  = ${initExprs[3]}  + dot(vec4<f32>(p3),  ones4);
    let a4  = ${initExprs[4]}  + dot(vec4<f32>(p4),  ones4);
    let a5  = ${initExprs[5]}  + dot(vec4<f32>(p5),  ones4);
    let a6  = ${initExprs[6]}  + dot(vec4<f32>(p6),  ones4);
    let a7  = ${initExprs[7]}  + dot(vec4<f32>(p7),  ones4);
    let a8  = ${initExprs[8]}  + dot(vec4<f32>(p8),  ones4);
    let a9  = ${initExprs[9]}  + dot(vec4<f32>(p9),  ones4);
    let a10 = ${initExprs[10]} + dot(vec4<f32>(p10), ones4);
    let a11 = ${initExprs[11]} + dot(vec4<f32>(p11), ones4);
    `;
  }
  return /* wgsl */ `
    var a0 = ${initExprs[0]}; var a1 = ${initExprs[1]}; var a2 = ${initExprs[2]}; var a3 = ${initExprs[3]};
    var a4 = ${initExprs[4]}; var a5 = ${initExprs[5]}; var a6 = ${initExprs[6]}; var a7 = ${initExprs[7]};
    var a8 = ${initExprs[8]}; var a9 = ${initExprs[9]}; var a10 = ${initExprs[10]}; var a11 = ${initExprs[11]};
    let wb = ${wOffExpr} + c0 * ${rowStrideV4}u;
    for (var k4 = 0u; k4 < ${kCountV4}u; k4 = k4 + 1u) {
      let xv = vec4<f32>(${tileName}[k4 * ${BM}u + vx]);
      let wk = wb + k4;
      a0  = a0  + dot(xv, ldW(wk + ${0 * rowStrideV4}u));
      a1  = a1  + dot(xv, ldW(wk + ${1 * rowStrideV4}u));
      a2  = a2  + dot(xv, ldW(wk + ${2 * rowStrideV4}u));
      a3  = a3  + dot(xv, ldW(wk + ${3 * rowStrideV4}u));
      a4  = a4  + dot(xv, ldW(wk + ${4 * rowStrideV4}u));
      a5  = a5  + dot(xv, ldW(wk + ${5 * rowStrideV4}u));
      a6  = a6  + dot(xv, ldW(wk + ${6 * rowStrideV4}u));
      a7  = a7  + dot(xv, ldW(wk + ${7 * rowStrideV4}u));
      a8  = a8  + dot(xv, ldW(wk + ${8 * rowStrideV4}u));
      a9  = a9  + dot(xv, ldW(wk + ${9 * rowStrideV4}u));
      a10 = a10 + dot(xv, ldW(wk + ${10 * rowStrideV4}u));
      a11 = a11 + dot(xv, ldW(wk + ${11 * rowStrideV4}u));
    }
  `;
}

// Helper for 8x8x8 FP16 subgroupMatrixMultiplyAccumulate over BM=16 vertices x N=96 channels
// (3 passes of 32 cols = 8 accumulators/pass, single 32-thread SIMD group per workgroup).
function genSgm16x96(srcTile, dstTile, wOffExpr, wStride, dstIsStg = false) {
  let out = "";
  for (let pass = 0; pass < 3; pass++) {
    const col0 = pass * 32;
    out += "{\n";
    for (let m = 0; m < 2; m++) {
      for (let n = 0; n < 4; n++) {
        out += `  var c${m}${n} = subgroup_matrix_result<f16, 8, 8>(0.0h);\n`;
      }
    }
    out += "  for (var k = 0u; k < 96u; k = k + 8u) {\n";
    for (let n = 0; n < 4; n++) {
      out += `    let b${n} = subgroupMatrixLoad<subgroup_matrix_right<f16, 8, 8>>(&W, (${wOffExpr}) + ${col0 + n * 8}u * ${wStride}u + k, true, ${wStride}u);\n`;
    }
    for (let m = 0; m < 2; m++) {
      out += `    let a${m} = subgroupMatrixLoad<subgroup_matrix_left<f16, 8, 8>>(&${srcTile}, ${m * 8 * 96}u + k, false, 96u);\n`;
    }
    for (let m = 0; m < 2; m++) {
      for (let n = 0; n < 4; n++) {
        out += `    c${m}${n} = subgroupMatrixMultiplyAccumulate(a${m}, b${n}, c${m}${n});\n`;
      }
    }
    out += "  }\n";
    if (dstIsStg) {
      for (let m = 0; m < 2; m++) {
        for (let n = 0; n < 4; n++) {
          out += `  subgroupMatrixStore(&stg, ${m * 8 * 32 + n * 8}u, c${m}${n}, false, 32u);\n`;
        }
      }
      out += "  workgroupBarrier();\n";
      out += `  for (var si = tid; si < 512u; si = si + 32u) {\n`;
      out += `    let sr = si >> 5u; let sc = si & 31u;\n`;
      out += `    acc_f32[sr * 96u + ${col0}u + sc] = acc_f32[sr * 96u + ${col0}u + sc] + f32(stg[si]);\n`;
      out += "  }\n";
      out += "  workgroupBarrier();\n";
    } else {
      for (let m = 0; m < 2; m++) {
        for (let n = 0; n < 4; n++) {
          out += `  subgroupMatrixStore(&${dstTile}, ${m * 8 * 96 + col0 + n * 8}u, c${m}${n}, false, 96u);\n`;
        }
      }
    }
    out += "}\n";
  }
  return out;
}

export function makeNnEncodeShader(useF16 = false, useSubgroupMatrix = false, bmOverride = null) {
  if (useF16 && useSubgroupMatrix) {
    // Hardware 8x8 FP16 subgroup_matrix path: BM=16, workgroup_size(32), 6.3 KB shared mem!
    return /* wgsl */ `
enable f16;
enable chromium_experimental_subgroup_matrix;
${COMMON_MATH}
${SIM_PARAMS_STRUCT}
${WEIGHT_OFFSETS}

@group(0) @binding(0) var<uniform> params: SimParams;
@group(0) @binding(1) var<storage, read> raw_grad: array<vec4<f32>>;
@group(0) @binding(2) var<storage, read> last_grad: array<vec4<f32>>;
@group(0) @binding(3) var<storage, read> last_upd: array<vec4<f32>>;
@group(0) @binding(4) var<storage, read> stat_and_ls: array<vec4<f32>>;
@group(0) @binding(5) var<storage, read> W: array<f16>;
@group(0) @binding(6) var<storage, read_write> out_h0: array<f16>;
@group(0) @binding(7) var<storage, read_write> out_v: array<f16>;

var<workgroup> shared_rms: f32;
var<workgroup> shared_step: vec3<f32>;
var<workgroup> act: array<f16, 1536>;
var<workgroup> tmp: array<f16, 1536>;
var<workgroup> ln_tmp: array<f32, 32>;

@compute @workgroup_size(32)
fn nn_encode(
  @builtin(local_invocation_id) lid: vec3<u32>,
  @builtin(workgroup_id) wid: vec3<u32>
) {
  let tid = lid.x;
  let base_v = wid.x * 16u;

  if (tid == 0u) {
    var g_peak = 0.0;
    var total_free = 0.0;
    for (var p = 0u; p < params.n_stat_wg; p = p + 1u) {
      let st = stat_and_ls[p];
      g_peak = max(g_peak, st.x);
      total_free = total_free + st.z;
    }
    var sum_sq = 0.0;
    let inv_gp = select(1.0, 1.0 / g_peak, g_peak > 0.0);
    for (var p = 0u; p < params.n_stat_wg; p = p + 1u) {
      let st = stat_and_ls[p];
      let ratio = st.x * inv_gp;
      sum_sq = sum_sq + st.y * ratio * ratio;
    }
    let denom = max(3.0 * total_free, 1.0);
    let mean_sq = sum_sq / denom;
    shared_rms = max(g_peak * sqrt(max(mean_sq, TINY_F32)), TINY_F32);
    let ls = stat_and_ls[params.n_stat_wg].xyz;
    shared_step = max(exp(ls), vec3<f32>(TINY_F32));
  }
  workgroupBarrier();

  // Linear 1 (9 -> 96) + SiLU -> act[16, 96]
  let v_loc = tid >> 1u;
  let half = tid & 1u;
  let gv = base_v + v_loc;
  let valid = gv < params.n_verts;
  var f0 = vec4<f32>(0.0);
  var f1 = vec4<f32>(0.0);
  var f2_x = 0.0;
  if (valid) {
    let rg = raw_grad[gv];
    let pinned = rg.w != 0.0;
    let rms = shared_rms;
    let step = shared_step;
    let g_cur = rg.xyz / rms;
    let lg = select(last_grad[gv].xyz, vec3<f32>(0.0), pinned) / rms;
    let lu = select(last_upd[gv].xyz, vec3<f32>(0.0), pinned) / step;
    f0 = vec4<f32>(soft_clip(g_cur.x), soft_clip(g_cur.y), soft_clip(g_cur.z), soft_clip(lg.x));
    f1 = vec4<f32>(soft_clip(lg.y), soft_clip(lg.z), soft_clip(lu.x), soft_clip(lu.y));
    f2_x = soft_clip(lu.z);
  }
  let c_start = half * 48u;
  let c_end = c_start + 48u;
  let b1_base = OFF_B1 * 4u;
  for (var r = c_start; r < c_end; r = r + 1u) {
    let wrow = (OFF_W1 + r * 3u) * 4u;
    let acc = f0.x * f32(W[wrow + 0u]) + f0.y * f32(W[wrow + 1u]) + f0.z * f32(W[wrow + 2u]) + f0.w * f32(W[wrow + 3u])
            + f1.x * f32(W[wrow + 4u]) + f1.y * f32(W[wrow + 5u]) + f1.z * f32(W[wrow + 6u]) + f1.w * f32(W[wrow + 7u])
            + f2_x * f32(W[wrow + 8u]) + f32(W[b1_base + r]);
    act[v_loc * 96u + r] = f16(silu(acc));
  }
  workgroupBarrier();

  // Linear 2 (96 -> 96) via 8x8 FP16 subgroup_matrix -> tmp[16, 96]
  ${genSgm16x96("act", "tmp", "OFF_W2 * 4u", 96, false)}
  workgroupBarrier();

  // Add B2, write out_h0, LayerNorm 1 -> write out_v
  let b2_base = OFF_B2 * 4u;
  var sum_h = 0.0;
  for (var c = c_start; c < c_end; c = c + 1u) {
    let val = f32(tmp[v_loc * 96u + c]) + f32(W[b2_base + c]);
    tmp[v_loc * 96u + c] = f16(val);
    if (valid) { out_h0[gv * 96u + c] = f16(val); }
    sum_h = sum_h + val;
  }
  ln_tmp[tid] = sum_h;
  workgroupBarrier();
  let mean = (ln_tmp[v_loc * 2u] + ln_tmp[v_loc * 2u + 1u]) * (1.0 / 96.0);
  workgroupBarrier();

  var sq_h = 0.0;
  for (var c = c_start; c < c_end; c = c + 1u) {
    let d = f32(tmp[v_loc * 96u + c]) - mean;
    sq_h = sq_h + d * d;
  }
  ln_tmp[tid] = sq_h;
  workgroupBarrier();
  let inv_std = inverseSqrt((ln_tmp[v_loc * 2u] + ln_tmp[v_loc * 2u + 1u]) * (1.0 / 96.0) + LN_EPS);

  if (valid) {
    let gm_base = OFF_GAMMA1 * 4u;
    let bt_base = OFF_BETA1 * 4u;
    for (var c = c_start; c < c_end; c = c + 1u) {
      let d = f32(tmp[v_loc * 96u + c]) - mean;
      out_v[gv * 96u + c] = f16(d * inv_std * f32(W[gm_base + c]) + f32(W[bt_base + c]));
    }
  }
}
`;
  }
  // FP16 uses BM=32 (workgroup_size(32, 8)) with transposed vec4<f16> tiles = 8.4 KB shared mem!
  // FP32 uses BM=16 (workgroup_size(16, 8)) with transposed vec4<f32> tiles = 7.4 KB shared mem!
  const BM = bmOverride || (useF16 ? 32 : 16);
  const f16Header = useF16 ? "enable f16;\n" : "";
  const wType = useF16 ? "vec4<f16>" : "vec4<f32>";
  const tileType = useF16 ? "vec4<f16>" : "vec4<f32>";
  const loadW = useF16 ? "vec4<f32>(W[idx])" : "W[idx]";
  const toTile = (expr) => (useF16 ? `vec4<f16>(${expr})` : expr);

  return /* wgsl */ `
${f16Header}
${COMMON_MATH}
${SIM_PARAMS_STRUCT}
${WEIGHT_OFFSETS}

@group(0) @binding(0) var<uniform> params: SimParams;
@group(0) @binding(1) var<storage, read> raw_grad: array<vec4<f32>>;
@group(0) @binding(2) var<storage, read> last_grad: array<vec4<f32>>;
@group(0) @binding(3) var<storage, read> last_upd: array<vec4<f32>>;
@group(0) @binding(4) var<storage, read> stat_and_ls: array<vec4<f32>>;
@group(0) @binding(5) var<storage, read> W: array<${wType}>;
@group(0) @binding(6) var<storage, read_write> out_h0: array<${tileType}>;
@group(0) @binding(7) var<storage, read_write> out_v: array<${tileType}>;

var<workgroup> shared_rms: f32;
var<workgroup> shared_step: vec3<f32>;
var<workgroup> feat_tile: array<vec4<f32>, ${3 * BM}>;
var<workgroup> act_tile: array<${tileType}, ${24 * BM}>;
var<workgroup> ln_buf: array<f32, ${8 * BM}>;

fn ldW(idx: u32) -> vec4<f32> {
  return ${loadW};
}

@compute @workgroup_size(${BM}, 8)
fn nn_encode(
  @builtin(local_invocation_id) lid: vec3<u32>,
  @builtin(workgroup_id) wid: vec3<u32>
) {
  let vx = lid.x;
  let cy = lid.y;
  let v = wid.x * ${BM}u + vx;
  let valid = v < params.n_verts;

  if (vx == 0u && cy == 0u) {
    var g_peak = 0.0;
    var total_free = 0.0;
    for (var p = 0u; p < params.n_stat_wg; p = p + 1u) {
      let st = stat_and_ls[p];
      g_peak = max(g_peak, st.x);
      total_free = total_free + st.z;
    }
    var sum_sq = 0.0;
    let inv_gp = select(1.0, 1.0 / g_peak, g_peak > 0.0);
    for (var p = 0u; p < params.n_stat_wg; p = p + 1u) {
      let st = stat_and_ls[p];
      let ratio = st.x * inv_gp;
      sum_sq = sum_sq + st.y * ratio * ratio;
    }
    let denom = max(3.0 * total_free, 1.0);
    let mean_sq = sum_sq / denom;
    shared_rms = max(g_peak * sqrt(max(mean_sq, TINY_F32)), TINY_F32);
    let ls = stat_and_ls[params.n_stat_wg].xyz;
    shared_step = max(exp(ls), vec3<f32>(TINY_F32));
  }
  workgroupBarrier();

  if (cy == 0u) {
    var f0 = vec4<f32>(0.0);
    var f1 = vec4<f32>(0.0);
    var f2 = vec4<f32>(0.0);
    if (valid) {
      let rg = raw_grad[v];
      let pinned = rg.w != 0.0;
      let rms = shared_rms;
      let step = shared_step;
      let g_cur = rg.xyz / rms;
      let lg = select(last_grad[v].xyz, vec3<f32>(0.0), pinned) / rms;
      let lu = select(last_upd[v].xyz, vec3<f32>(0.0), pinned) / step;
      f0 = vec4<f32>(soft_clip(g_cur.x), soft_clip(g_cur.y), soft_clip(g_cur.z), soft_clip(lg.x));
      f1 = vec4<f32>(soft_clip(lg.y), soft_clip(lg.z), soft_clip(lu.x), soft_clip(lu.y));
      f2 = vec4<f32>(soft_clip(lu.z), 0.0, 0.0, 0.0);
    }
    feat_tile[0u * ${BM}u + vx] = f0;
    feat_tile[1u * ${BM}u + vx] = f1;
    feat_tile[2u * ${BM}u + vx] = f2;
  }
  workgroupBarrier();

  let fv0 = feat_tile[0u * ${BM}u + vx];
  let fv1 = feat_tile[1u * ${BM}u + vx];
  let fv2 = feat_tile[2u * ${BM}u + vx];
  let c4_base = cy * 3u;
  let c0 = cy * 12u;

  for (var m = 0u; m < 3u; m = m + 1u) {
    let c4 = c4_base + m;
    let rbase = c4 * 4u;
    let b = ldW(OFF_B1 + c4);
    var out4 = vec4<f32>(0.0);
    for (var j = 0u; j < 4u; j = j + 1u) {
      let row = OFF_W1 + (rbase + j) * 3u;
      let acc = dot(fv0, ldW(row)) + dot(fv1, ldW(row + 1u)) + dot(fv2, ldW(row + 2u)) + b[j];
      out4[j] = silu(acc);
    }
    act_tile[c4 * ${BM}u + vx] = ${toTile("out4")};
  }
  workgroupBarrier();

  // Linear 2 (96 -> 96), 12x1 register-blocked, bank-conflict-free
  let b2_0 = ldW(OFF_B2 + c4_base);
  let b2_1 = ldW(OFF_B2 + c4_base + 1u);
  let b2_2 = ldW(OFF_B2 + c4_base + 2u);
  {
    ${genMatmul12("act_tile", "OFF_W2", 24, 24, [
      "b2_0.x", "b2_0.y", "b2_0.z", "b2_0.w",
      "b2_1.x", "b2_1.y", "b2_1.z", "b2_1.w",
      "b2_2.x", "b2_2.y", "b2_2.z", "b2_2.w",
    ], BM, useF16)}
    var h0_0 = vec4<f32>(a0, a1, a2, a3);
    var h0_1 = vec4<f32>(a4, a5, a6, a7);
    var h0_2 = vec4<f32>(a8, a9, a10, a11);
    if (valid) {
      let dst = v * 24u + c4_base;
      out_h0[dst]      = ${toTile("h0_0")};
      out_h0[dst + 1u] = ${toTile("h0_1")};
      out_h0[dst + 2u] = ${toTile("h0_2")};
    }

    // LayerNorm 1 (race-free, bank-conflict-free)
    ln_buf[cy * ${BM}u + vx] = (h0_0.x + h0_0.y + h0_0.z + h0_0.w)
                             + (h0_1.x + h0_1.y + h0_1.z + h0_1.w)
                             + (h0_2.x + h0_2.y + h0_2.z + h0_2.w);
    workgroupBarrier();
    var mean = 0.0;
    for (var g = 0u; g < 8u; g = g + 1u) { mean = mean + ln_buf[g * ${BM}u + vx]; }
    mean = mean * (1.0 / 96.0);
    workgroupBarrier();

    h0_0 = h0_0 - vec4<f32>(mean);
    h0_1 = h0_1 - vec4<f32>(mean);
    h0_2 = h0_2 - vec4<f32>(mean);
    ln_buf[cy * ${BM}u + vx] = dot(h0_0, h0_0) + dot(h0_1, h0_1) + dot(h0_2, h0_2);
    workgroupBarrier();
    var vari = 0.0;
    for (var g = 0u; g < 8u; g = g + 1u) { vari = vari + ln_buf[g * ${BM}u + vx]; }
    let inv_std = inverseSqrt(vari * (1.0 / 96.0) + LN_EPS);

    if (valid) {
      let dst = v * 24u + c4_base;
      out_v[dst]      = ${toTile("h0_0 * inv_std * ldW(OFF_GAMMA1 + c4_base)      + ldW(OFF_BETA1 + c4_base)")};
      out_v[dst + 1u] = ${toTile("h0_1 * inv_std * ldW(OFF_GAMMA1 + c4_base + 1u) + ldW(OFF_BETA1 + c4_base + 1u)")};
      out_v[dst + 2u] = ${toTile("h0_2 * inv_std * ldW(OFF_GAMMA1 + c4_base + 2u) + ldW(OFF_BETA1 + c4_base + 2u)")};
    }
  }
}
`;
}

export function makeNnUpdateShader(useF16 = false, useSubgroupMatrix = false, bmOverride = null) {
  if (useF16 && useSubgroupMatrix) {
    // Hardware 8x8 FP16 subgroup_matrix path: BM=16, workgroup_size(32), 13.4 KB shared mem <= 16 KB!
    return /* wgsl */ `
enable f16;
enable chromium_experimental_subgroup_matrix;
${COMMON_MATH}
${SIM_PARAMS_STRUCT}
${WEIGHT_OFFSETS}

@group(0) @binding(0) var<uniform> params: SimParams;
@group(0) @binding(1) var<storage, read> in_v: array<f16>;
@group(0) @binding(2) var<storage, read> graph_csr: array<u32>;
@group(0) @binding(3) var<storage, read> in_h0: array<f16>;
@group(0) @binding(4) var<storage, read> W: array<f16>;
@group(0) @binding(5) var<storage, read_write> pool_partials: array<vec4<f32>>;
@group(0) @binding(6) var<storage, read_write> out_dir: array<vec4<f32>>;

var<workgroup> act: array<f16, 1536>;
var<workgroup> tmp: array<f16, 1536>;
var<workgroup> acc_f32: array<f32, 1536>;
var<workgroup> stg: array<f16, 512>;
var<workgroup> ln_tmp: array<f32, 32>;

@compute @workgroup_size(32)
fn nn_update(
  @builtin(local_invocation_id) lid: vec3<u32>,
  @builtin(workgroup_id) wid: vec3<u32>
) {
  let tid = lid.x;
  let base_v = wid.x * 16u;
  let nb_base = params.n_verts + 1u;

  // 1. Coalesced 1-ring neighbor mean gather -> act[16, 96]
  let c_g0 = tid * 3u;
  for (var m = 0u; m < 16u; m = m + 1u) {
    let gv = base_v + m;
    var s0 = 0.0; var s1 = 0.0; var s2 = 0.0;
    if (gv < params.n_verts) {
      let start = graph_csr[gv];
      let end = graph_csr[gv + 1u];
      let inv_deg = 1.0 / max(f32(end - start), 1.0);
      for (var e = start; e < end; e = e + 1u) {
        let nb = graph_csr[nb_base + e] * 96u + c_g0;
        s0 = s0 + f32(in_v[nb]);
        s1 = s1 + f32(in_v[nb + 1u]);
        s2 = s2 + f32(in_v[nb + 2u]);
      }
      s0 = s0 * inv_deg; s1 = s1 * inv_deg; s2 = s2 * inv_deg;
    }
    let dst = m * 96u + c_g0;
    act[dst] = f16(s0); act[dst + 1u] = f16(s1); act[dst + 2u] = f16(s2);
  }
  workgroupBarrier();

  // 2. Projection P (96 -> 96) via 8x8 FP16 subgroup_matrix -> tmp[16, 96]
  ${genSgm16x96("act", "tmp", "OFF_P * 4u", 96, false)}
  workgroupBarrier();

  // 3. Add B_P + H0 residual, LayerNorm 2 -> act[16, 96], init acc_f32 = r_reg + B4
  let v_loc = tid >> 1u;
  let half = tid & 1u;
  let gv = base_v + v_loc;
  let valid = gv < params.n_verts;
  let c_start = half * 48u;
  let c_end = c_start + 48u;
  let bp_base = OFF_BP * 4u;
  var sum2 = 0.0;
  for (var c = c_start; c < c_end; c = c + 1u) {
    let h0v = select(0.0, f32(in_h0[gv * 96u + c]), valid);
    let r = f32(tmp[v_loc * 96u + c]) + f32(W[bp_base + c]) + h0v;
    acc_f32[v_loc * 96u + c] = r;
    sum2 = sum2 + r;
  }
  ln_tmp[tid] = sum2;
  workgroupBarrier();
  let mean2 = (ln_tmp[v_loc * 2u] + ln_tmp[v_loc * 2u + 1u]) * (1.0 / 96.0);
  workgroupBarrier();

  var sq2 = 0.0;
  for (var c = c_start; c < c_end; c = c + 1u) {
    let d = acc_f32[v_loc * 96u + c] - mean2;
    sq2 = sq2 + d * d;
  }
  ln_tmp[tid] = sq2;
  workgroupBarrier();
  let inv_std2 = inverseSqrt((ln_tmp[v_loc * 2u] + ln_tmp[v_loc * 2u + 1u]) * (1.0 / 96.0) + LN_EPS);
  let b4_base = OFF_B4 * 4u;
  for (var c = c_start; c < c_end; c = c + 1u) {
    let r = acc_f32[v_loc * 96u + c];
    act[v_loc * 96u + c] = f16((r - mean2) * inv_std2);
    acc_f32[v_loc * 96u + c] = r + f32(W[b4_base + c]);
  }
  workgroupBarrier();

  // 4. MLP (96 -> 384 -> 96) in 4 chunks of 96 via 8x8 FP16 subgroup_matrix
  for (var ch = 0u; ch < 4u; ch = ch + 1u) {
    ${genSgm16x96("act", "tmp", "(OFF_W3 + ch * 2304u) * 4u", 96, false)}
    workgroupBarrier();

    let b3_base = (OFF_B3 + ch * 24u) * 4u;
    for (var i = tid; i < 1536u; i = i + 32u) {
      let c = i % 96u;
      tmp[i] = f16(gelu(f32(tmp[i]) + f32(W[b3_base + c])));
    }
    workgroupBarrier();

    ${genSgm16x96("tmp", "stg", "(OFF_W4 + ch * 24u) * 4u", 384, true)}
  }

  // 5. output_norm -> act[16, 96] + masked f32 in acc_f32 for deterministic pool sum
  var sumo = 0.0;
  for (var c = c_start; c < c_end; c = c + 1u) {
    sumo = sumo + acc_f32[v_loc * 96u + c];
  }
  ln_tmp[tid] = sumo;
  workgroupBarrier();
  let meano = (ln_tmp[v_loc * 2u] + ln_tmp[v_loc * 2u + 1u]) * (1.0 / 96.0);
  workgroupBarrier();

  var sqo = 0.0;
  for (var c = c_start; c < c_end; c = c + 1u) {
    let d = acc_f32[v_loc * 96u + c] - meano;
    sqo = sqo + d * d;
  }
  ln_tmp[tid] = sqo;
  workgroupBarrier();
  let inv_stdo = inverseSqrt((ln_tmp[v_loc * 2u] + ln_tmp[v_loc * 2u + 1u]) * (1.0 / 96.0) + LN_EPS);
  let mask_f = select(0.0, 1.0, valid);
  for (var c = c_start; c < c_end; c = c + 1u) {
    let no = (acc_f32[v_loc * 96u + c] - meano) * inv_stdo;
    act[v_loc * 96u + c] = f16(no);
    acc_f32[v_loc * 96u + c] = no * mask_f;
  }
  workgroupBarrier();

  // 6. Deterministic pool partial sum (all 24 vec4s in parallel, zero atomics!)
  if (tid < 24u) {
    let c0 = tid * 4u;
    var s = vec4<f32>(0.0);
    for (var m = 0u; m < 16u; m = m + 1u) {
      let b = m * 96u + c0;
      s = s + vec4<f32>(acc_f32[b], acc_f32[b + 1u], acc_f32[b + 2u], acc_f32[b + 3u]);
    }
    pool_partials[wid.x * 24u + tid] = s;
  }

  // 7. direction_head: D1 (96->96) via 8x8 FP16 subgroup_matrix + SiLU, then D2 (96->3) + tanh
  ${genSgm16x96("act", "tmp", "OFF_D1 * 4u", 96, false)}
  workgroupBarrier();

  let bd1_base = OFF_BD1 * 4u;
  for (var i = tid; i < 1536u; i = i + 32u) {
    let c = i % 96u;
    tmp[i] = f16(silu(f32(tmp[i]) + f32(W[bd1_base + c])));
  }
  workgroupBarrier();

  if (tid < 16u) {
    let out_v = base_v + tid;
    if (out_v < params.n_verts) {
      let bd2_base = OFF_BD2 * 4u;
      let d2_0 = OFF_D2 * 4u;
      let d2_1 = d2_0 + 96u;
      let d2_2 = d2_0 + 192u;
      var o0 = f32(W[bd2_base]);
      var o1 = f32(W[bd2_base + 1u]);
      var o2 = f32(W[bd2_base + 2u]);
      let row = tid * 96u;
      for (var k = 0u; k < 96u; k = k + 1u) {
        let xv = f32(tmp[row + k]);
        o0 = o0 + xv * f32(W[d2_0 + k]);
        o1 = o1 + xv * f32(W[d2_1 + k]);
        o2 = o2 + xv * f32(W[d2_2 + k]);
      }
      out_dir[out_v] = vec4<f32>(safe_tanh(o0), safe_tanh(o1), safe_tanh(o2), 0.0);
    }
  }
}
`;
  }
  // FP16: BM=32, transposed vec4<f16> tiles = 6144 + 6144 + 1024 = 13,312 B (< 16 KB!), ZERO bank conflicts!
  // FP32: BM=16, transposed vec4<f32> tiles = 6144 + 6144 + 512  = 12,800 B (< 16 KB!), ZERO bank conflicts!
  const BM = bmOverride || (useF16 ? 32 : 16);
  const POOL_START_STRIDE = BM / 2;
  const f16Header = useF16 ? "enable f16;\n" : "";
  const wType = useF16 ? "vec4<f16>" : "vec4<f32>";
  const tileType = useF16 ? "vec4<f16>" : "vec4<f32>";
  const loadW = useF16 ? "vec4<f32>(W[idx])" : "W[idx]";
  const toTile = (expr) => (useF16 ? `vec4<f16>(${expr})` : expr);

  return /* wgsl */ `
${f16Header}
${COMMON_MATH}
${SIM_PARAMS_STRUCT}
${WEIGHT_OFFSETS}

@group(0) @binding(0) var<uniform> params: SimParams;
@group(0) @binding(1) var<storage, read> in_v: array<${tileType}>;
@group(0) @binding(2) var<storage, read> graph_csr: array<u32>;
@group(0) @binding(3) var<storage, read> in_h0: array<${tileType}>;
@group(0) @binding(4) var<storage, read> W: array<${wType}>;
@group(0) @binding(5) var<storage, read_write> pool_partials: array<vec4<f32>>;
@group(0) @binding(6) var<storage, read_write> out_dir: array<vec4<f32>>;

var<workgroup> act_tile: array<${tileType}, ${24 * BM}>;
var<workgroup> tmp_tile: array<${tileType}, ${24 * BM}>;
var<workgroup> ln_buf: array<f32, ${8 * BM}>;

fn ldW(idx: u32) -> vec4<f32> {
  return ${loadW};
}

@compute @workgroup_size(${BM}, 8)
fn nn_update(
  @builtin(local_invocation_id) lid: vec3<u32>,
  @builtin(workgroup_id) wid: vec3<u32>
) {
  let vx = lid.x;
  let cy = lid.y;
  let v = wid.x * ${BM}u + vx;
  let valid = v < params.n_verts;
  let c4_base = cy * 3u;
  let c0 = cy * 12u;

  // 1. 1-ring neighbor mean gather (accumulated in f32) -> transposed act_tile
  var m0 = vec4<f32>(0.0);
  var m1 = vec4<f32>(0.0);
  var m2 = vec4<f32>(0.0);
  if (valid) {
    let start = graph_csr[v];
    let end = graph_csr[v + 1u];
    let nb_base = params.n_verts + 1u;
    let inv_deg = 1.0 / max(f32(end - start), 1.0);
    for (var e = start; e < end; e = e + 1u) {
      let nb = graph_csr[nb_base + e] * 24u + c4_base;
      m0 = m0 + vec4<f32>(in_v[nb]);
      m1 = m1 + vec4<f32>(in_v[nb + 1u]);
      m2 = m2 + vec4<f32>(in_v[nb + 2u]);
    }
    m0 = m0 * inv_deg;
    m1 = m1 * inv_deg;
    m2 = m2 * inv_deg;
  }
  act_tile[(c4_base + 0u) * ${BM}u + vx] = ${toTile("m0")};
  act_tile[(c4_base + 1u) * ${BM}u + vx] = ${toTile("m1")};
  act_tile[(c4_base + 2u) * ${BM}u + vx] = ${toTile("m2")};
  workgroupBarrier();

  // 2. Projection (96 -> 96) + H0 residual, 12x1 register-blocked
  var bp0 = ldW(OFF_BP + c4_base);
  var bp1 = ldW(OFF_BP + c4_base + 1u);
  var bp2 = ldW(OFF_BP + c4_base + 2u);
  if (valid) {
    let hbase = v * 24u + c4_base;
    bp0 = bp0 + vec4<f32>(in_h0[hbase]);
    bp1 = bp1 + vec4<f32>(in_h0[hbase + 1u]);
    bp2 = bp2 + vec4<f32>(in_h0[hbase + 2u]);
  }
  var r_reg0 = vec4<f32>(0.0);
  var r_reg1 = vec4<f32>(0.0);
  var r_reg2 = vec4<f32>(0.0);
  {
    ${genMatmul12("act_tile", "OFF_P", 24, 24, [
      "bp0.x", "bp0.y", "bp0.z", "bp0.w",
      "bp1.x", "bp1.y", "bp1.z", "bp1.w",
      "bp2.x", "bp2.y", "bp2.z", "bp2.w",
    ], BM, useF16)}
    r_reg0 = vec4<f32>(a0, a1, a2, a3);
    r_reg1 = vec4<f32>(a4, a5, a6, a7);
    r_reg2 = vec4<f32>(a8, a9, a10, a11);
  }
  workgroupBarrier();

  // 3. LayerNorm 2 (race-free, bank-conflict-free) -> act_tile
  ln_buf[cy * ${BM}u + vx] = (r_reg0.x + r_reg0.y + r_reg0.z + r_reg0.w)
                           + (r_reg1.x + r_reg1.y + r_reg1.z + r_reg1.w)
                           + (r_reg2.x + r_reg2.y + r_reg2.z + r_reg2.w);
  workgroupBarrier();
  var mean2 = 0.0;
  for (var g = 0u; g < 8u; g = g + 1u) { mean2 = mean2 + ln_buf[g * ${BM}u + vx]; }
  mean2 = mean2 * (1.0 / 96.0);
  workgroupBarrier();

  let n2_0 = r_reg0 - vec4<f32>(mean2);
  let n2_1 = r_reg1 - vec4<f32>(mean2);
  let n2_2 = r_reg2 - vec4<f32>(mean2);
  ln_buf[cy * ${BM}u + vx] = dot(n2_0, n2_0) + dot(n2_1, n2_1) + dot(n2_2, n2_2);
  workgroupBarrier();
  var var2 = 0.0;
  for (var g = 0u; g < 8u; g = g + 1u) { var2 = var2 + ln_buf[g * ${BM}u + vx]; }
  let inv_std2 = inverseSqrt(var2 * (1.0 / 96.0) + LN_EPS);
  workgroupBarrier();

  act_tile[(c4_base + 0u) * ${BM}u + vx] = ${toTile("n2_0 * inv_std2")};
  act_tile[(c4_base + 1u) * ${BM}u + vx] = ${toTile("n2_1 * inv_std2")};
  act_tile[(c4_base + 2u) * ${BM}u + vx] = ${toTile("n2_2 * inv_std2")};
  workgroupBarrier();

  // 4. MLP (96 -> 384 -> 96) with Abramowitz-Stegun erf GELU in 4 chunks of 96, 12x1 register-blocked
  var h_acc0 = r_reg0 + ldW(OFF_B4 + c4_base);
  var h_acc1 = r_reg1 + ldW(OFF_B4 + c4_base + 1u);
  var h_acc2 = r_reg2 + ldW(OFF_B4 + c4_base + 2u);

  for (var ch = 0u; ch < 4u; ch = ch + 1u) {
    let ch_c4_off = ch * 24u;
    let ch_row_off = ch * 96u;
    let b3_0 = ldW(OFF_B3 + ch_c4_off + c4_base);
    let b3_1 = ldW(OFF_B3 + ch_c4_off + c4_base + 1u);
    let b3_2 = ldW(OFF_B3 + ch_c4_off + c4_base + 2u);
    {
      ${genMatmul12("act_tile", "(OFF_W3 + ch_row_off * 24u)", 24, 24, [
        "b3_0.x", "b3_0.y", "b3_0.z", "b3_0.w",
        "b3_1.x", "b3_1.y", "b3_1.z", "b3_1.w",
        "b3_2.x", "b3_2.y", "b3_2.z", "b3_2.w",
      ], BM, useF16)}
      tmp_tile[(c4_base + 0u) * ${BM}u + vx] = ${toTile("vec4<f32>(gelu(a0), gelu(a1), gelu(a2), gelu(a3))")};
      tmp_tile[(c4_base + 1u) * ${BM}u + vx] = ${toTile("vec4<f32>(gelu(a4), gelu(a5), gelu(a6), gelu(a7))")};
      tmp_tile[(c4_base + 2u) * ${BM}u + vx] = ${toTile("vec4<f32>(gelu(a8), gelu(a9), gelu(a10), gelu(a11))")};
    }
    workgroupBarrier();

    {
      ${genMatmul12("tmp_tile", "(OFF_W4 + ch_c4_off)", 96, 24, [
        "0.0", "0.0", "0.0", "0.0",
        "0.0", "0.0", "0.0", "0.0",
        "0.0", "0.0", "0.0", "0.0",
      ], BM, useF16)}
      h_acc0 = h_acc0 + vec4<f32>(a0, a1, a2, a3);
      h_acc1 = h_acc1 + vec4<f32>(a4, a5, a6, a7);
      h_acc2 = h_acc2 + vec4<f32>(a8, a9, a10, a11);
    }
    workgroupBarrier();
  }

  // 5. output_norm (race-free, bank-conflict-free) -> act_tile
  ln_buf[cy * ${BM}u + vx] = (h_acc0.x + h_acc0.y + h_acc0.z + h_acc0.w)
                           + (h_acc1.x + h_acc1.y + h_acc1.z + h_acc1.w)
                           + (h_acc2.x + h_acc2.y + h_acc2.z + h_acc2.w);
  workgroupBarrier();
  var mean_o = 0.0;
  for (var g = 0u; g < 8u; g = g + 1u) { mean_o = mean_o + ln_buf[g * ${BM}u + vx]; }
  mean_o = mean_o * (1.0 / 96.0);
  workgroupBarrier();

  h_acc0 = h_acc0 - vec4<f32>(mean_o);
  h_acc1 = h_acc1 - vec4<f32>(mean_o);
  h_acc2 = h_acc2 - vec4<f32>(mean_o);
  ln_buf[cy * ${BM}u + vx] = dot(h_acc0, h_acc0) + dot(h_acc1, h_acc1) + dot(h_acc2, h_acc2);
  workgroupBarrier();
  var var_o = 0.0;
  for (var g = 0u; g < 8u; g = g + 1u) { var_o = var_o + ln_buf[g * ${BM}u + vx]; }
  let inv_std_o = inverseSqrt(var_o * (1.0 / 96.0) + LN_EPS);
  workgroupBarrier();

  let mask_f = select(0.0, 1.0, valid);
  let no0 = h_acc0 * inv_std_o;
  let no1 = h_acc1 * inv_std_o;
  let no2 = h_acc2 * inv_std_o;
  act_tile[(c4_base + 0u) * ${BM}u + vx] = ${toTile("no0")};
  act_tile[(c4_base + 1u) * ${BM}u + vx] = ${toTile("no1")};
  act_tile[(c4_base + 2u) * ${BM}u + vx] = ${toTile("no2")};
  tmp_tile[(c4_base + 0u) * ${BM}u + vx] = ${toTile("no0 * mask_f")};
  tmp_tile[(c4_base + 1u) * ${BM}u + vx] = ${toTile("no1 * mask_f")};
  tmp_tile[(c4_base + 2u) * ${BM}u + vx] = ${toTile("no2 * mask_f")};
  workgroupBarrier();

  // 6. Deterministic workgroup partial sum for global mean pool (zero atomics!)
  let p0_base = (c4_base + 0u) * ${BM}u;
  let p1_base = (c4_base + 1u) * ${BM}u;
  let p2_base = (c4_base + 2u) * ${BM}u;
  for (var stride = ${POOL_START_STRIDE}u; stride > 0u; stride = stride >> 1u) {
    if (vx < stride) {
      tmp_tile[p0_base + vx] = ${toTile("vec4<f32>(tmp_tile[p0_base + vx]) + vec4<f32>(tmp_tile[p0_base + vx + stride])")};
      tmp_tile[p1_base + vx] = ${toTile("vec4<f32>(tmp_tile[p1_base + vx]) + vec4<f32>(tmp_tile[p1_base + vx + stride])")};
      tmp_tile[p2_base + vx] = ${toTile("vec4<f32>(tmp_tile[p2_base + vx]) + vec4<f32>(tmp_tile[p2_base + vx + stride])")};
    }
    workgroupBarrier();
  }
  if (vx == 0u) {
    let p_off = wid.x * 24u + c4_base;
    pool_partials[p_off]      = vec4<f32>(tmp_tile[p0_base]);
    pool_partials[p_off + 1u] = vec4<f32>(tmp_tile[p1_base]);
    pool_partials[p_off + 2u] = vec4<f32>(tmp_tile[p2_base]);
  }
  workgroupBarrier();

  // 7. direction_head: Linear(96->96) + SiLU -> tmp_tile, then Linear(96->3) + tanh -> out_dir
  let bd1_0 = ldW(OFF_BD1 + c4_base);
  let bd1_1 = ldW(OFF_BD1 + c4_base + 1u);
  let bd1_2 = ldW(OFF_BD1 + c4_base + 2u);
  {
    ${genMatmul12("act_tile", "OFF_D1", 24, 24, [
      "bd1_0.x", "bd1_0.y", "bd1_0.z", "bd1_0.w",
      "bd1_1.x", "bd1_1.y", "bd1_1.z", "bd1_1.w",
      "bd1_2.x", "bd1_2.y", "bd1_2.z", "bd1_2.w",
    ], BM, useF16)}
    tmp_tile[(c4_base + 0u) * ${BM}u + vx] = ${toTile("vec4<f32>(silu(a0), silu(a1), silu(a2), silu(a3))")};
    tmp_tile[(c4_base + 1u) * ${BM}u + vx] = ${toTile("vec4<f32>(silu(a4), silu(a5), silu(a6), silu(a7))")};
    tmp_tile[(c4_base + 2u) * ${BM}u + vx] = ${toTile("vec4<f32>(silu(a8), silu(a9), silu(a10), silu(a11))")};
  }
  workgroupBarrier();

  if (cy == 0u && valid) {
    let bd2 = ldW(OFF_BD2);
    var d0 = bd2.x; var d1 = bd2.y; var d2 = bd2.z;
    for (var k4 = 0u; k4 < 24u; k4 = k4 + 1u) {
      let xv = vec4<f32>(tmp_tile[k4 * ${BM}u + vx]);
      d0 = d0 + dot(xv, ldW(OFF_D2 + 0u * 24u + k4));
      d1 = d1 + dot(xv, ldW(OFF_D2 + 1u * 24u + k4));
      d2 = d2 + dot(xv, ldW(OFF_D2 + 2u * 24u + k4));
    }
    out_dir[v] = vec4<f32>(safe_tanh(d0), safe_tanh(d1), safe_tanh(d2), 0.0);
  }
}
`;
}

export const SHADER_NN_FINISH = /* wgsl */ `
${COMMON_MATH}
${SIM_PARAMS_STRUCT}
${WEIGHT_OFFSETS}

@group(0) @binding(0) var<uniform> params: SimParams;
@group(0) @binding(1) var<storage, read> pool_partials: array<vec4<f32>>;
@group(0) @binding(2) var<storage, read_write> dir_or_disp: array<vec4<f32>>;
@group(0) @binding(3) var<storage, read> W: array<vec4<f32>>;
@group(0) @binding(4) var<storage, read_write> stat_and_ls: array<vec4<f32>>;
@group(0) @binding(5) var<storage, read> raw_grad: array<vec4<f32>>;
@group(0) @binding(6) var<storage, read_write> last_grad: array<vec4<f32>>;
@group(0) @binding(7) var<storage, read_write> last_upd: array<vec4<f32>>;
@group(0) @binding(8) var<storage, read_write> x_cand: array<vec4<f32>>;

var<workgroup> pooled: array<vec4<f32>, 24>;
var<workgroup> s_hidden_f: array<f32, 96>;
var<workgroup> shared_scale: vec3<f32>;

// Race-free 1-workgroup scale head (eliminates inter-workgroup read/write hazard on stat_and_ls[n_stat_wg])
@compute @workgroup_size(128)
fn nn_scale_head(@builtin(local_invocation_id) lid: vec3<u32>) {
  let l = lid.x;

  if (l < 24u) {
    var acc = vec4<f32>(0.0);
    for (var w = 0u; w < params.n_pool_wg; w = w + 1u) {
      acc = acc + pool_partials[w * 24u + l];
    }
    pooled[l] = acc / f32(params.n_verts);
  }
  workgroupBarrier();

  if (l < 96u) {
    let w_row = OFF_S1 + l * 24u;
    var acc = W[OFF_BS1 + (l >> 2u)][l & 3u];
    for (var k4 = 0u; k4 < 24u; k4 = k4 + 1u) {
      acc = acc + dot(pooled[k4], W[w_row + k4]);
    }
    s_hidden_f[l] = silu(acc);
  }
  workgroupBarrier();

  if (l == 0u) {
    let bs2 = W[OFF_BS2];
    var z = vec3<f32>(0.0);
    for (var j = 0u; j < 3u; j = j + 1u) {
      let w_row = OFF_S2 + j * 24u;
      var acc = bs2[j];
      for (var k4 = 0u; k4 < 24u; k4 = k4 + 1u) {
        let b = k4 * 4u;
        let hv = vec4<f32>(s_hidden_f[b], s_hidden_f[b + 1u], s_hidden_f[b + 2u], s_hidden_f[b + 3u]);
        acc = acc + dot(hv, W[w_row + k4]);
      }
      z[j] = acc;
    }
    let delta_ls = vec3<f32>(
      2.0 * safe_tanh(z.x * 0.5) - 1.0,
      2.0 * safe_tanh(z.y * 0.5) - 1.0,
      2.0 * safe_tanh(z.z * 0.5) - 1.0
    );
    let ls_old = stat_and_ls[params.n_stat_wg].xyz;
    let ls_new = max(ls_old + delta_ls, vec3<f32>(params.min_log_scale));
    stat_and_ls[params.n_stat_wg] = vec4<f32>(ls_new, 0.0);
  }
}

@compute @workgroup_size(256)
fn nn_finish(
  @builtin(global_invocation_id) gid: vec3<u32>,
  @builtin(local_invocation_id) lid: vec3<u32>
) {
  if (lid.x == 0u) {
    shared_scale = exp(stat_and_ls[params.n_stat_wg].xyz);
  }
  workgroupBarrier();

  let i = gid.x;
  if (i >= params.n_verts) { return; }
  let rg = raw_grad[i];
  let pinned = rg.w != 0.0;
  let upd = select(shared_scale * dir_or_disp[i].xyz, vec3<f32>(0.0), pinned);
  last_grad[i] = vec4<f32>(rg.xyz, 0.0);
  if (params.enable_dat == 0u) {
    last_upd[i] = vec4<f32>(upd, 0.0);
    x_cand[i] = vec4<f32>(x_cand[i].xyz + upd, 0.0);
  } else {
    dir_or_disp[i] = vec4<f32>(upd, 0.0);
    x_cand[i].w = length(upd);
  }
}
`;

export const SHADER_SELF_CONTACT_DETECT = /* wgsl */ `
${COMMON_MATH}
${SIM_PARAMS_STRUCT}

@group(0) @binding(0) var<uniform> params: SimParams;
@group(0) @binding(1) var<storage, read> x_ref: array<vec4<f32>>;
@group(0) @binding(2) var<storage, read> surf_topo: array<u32>;
@group(0) @binding(3) var<storage, read_write> face_spheres: array<vec4<f32>>;
@group(0) @binding(4) var<storage, read_write> edge_spheres: array<vec4<f32>>;
@group(0) @binding(5) var<storage, read_write> pairs_out: array<vec4<u32>>;
@group(0) @binding(6) var<storage, read_write> pair_counts: array<atomic<u32>>; // [0]=vt, [1]=ee, [2]=vt_ovf, [3]=ee_ovf, [4]=refreshes

var<workgroup> sm_spheres: array<vec4<f32>, 32>;
var<workgroup> sm_faces: array<vec3<u32>, 32>;
var<workgroup> sm_edges: array<vec2<u32>, 32>;
var<workgroup> sm_lo: array<vec3<f32>, 32>;
var<workgroup> sm_hi: array<vec3<f32>, 32>;
var<workgroup> sm_active_tiles: array<u32, 256>;
var<workgroup> sm_n_active_at: atomic<u32>;
var<workgroup> sm_n_active_u: u32;

fn get_face(idx: u32) -> vec3<u32> {
  let b = idx * 3u;
  return vec3<u32>(surf_topo[b], surf_topo[b + 1u], surf_topo[b + 2u]);
}

fn get_edge(idx: u32) -> vec2<u32> {
  let b = params.n_faces * 3u + idx * 2u;
  return vec2<u32>(surf_topo[b], surf_topo[b + 1u]);
}

fn get_surf_vert(idx: u32) -> u32 {
  return surf_topo[params.n_faces * 3u + params.n_surf_edges * 2u + idx];
}

@compute @workgroup_size(32)
fn build_surf_spheres(
  @builtin(global_invocation_id) gid: vec3<u32>,
  @builtin(local_invocation_id) lid: vec3<u32>,
  @builtin(workgroup_id) wid: vec3<u32>
) {
  let idx = gid.x;
  let l = lid.x;

  // 1. Face bounding spheres + 32-item conservative tile AABB
  var flo = vec3<f32>(1.0e20);
  var fhi = vec3<f32>(-1.0e20);
  if (idx < params.n_faces) {
    let f = get_face(idx);
    let a = x_ref[f.x].xyz;
    let b = x_ref[f.y].xyz;
    let c = x_ref[f.z].xyz;
    let lo = min(a, min(b, c));
    let hi = max(a, max(b, c));
    let center = 0.5 * (lo + hi);
    let r = max(length(a - center), max(length(b - center), length(c - center)));
    let mag = max(1.0, max(max(abs(lo.x), max(abs(lo.y), abs(lo.z))), max(abs(hi.x), max(abs(hi.y), abs(hi.z)))));
    let pad = 1.0e-5 * mag;
    face_spheres[idx] = vec4<f32>(center, r + pad);
    flo = lo - vec3<f32>(pad);
    fhi = hi + vec3<f32>(pad);
  }
  sm_lo[l] = flo;
  sm_hi[l] = fhi;
  workgroupBarrier();
  for (var s = 16u; s > 0u; s = s >> 1u) {
    if (l < s) {
      sm_lo[l] = min(sm_lo[l], sm_lo[l + s]);
      sm_hi[l] = max(sm_hi[l], sm_hi[l + s]);
    }
    workgroupBarrier();
  }
  if (l == 0u && wid.x * 32u < params.n_faces) {
    let tb = params.n_faces + wid.x * 2u;
    face_spheres[tb] = vec4<f32>(sm_lo[0], 0.0);
    face_spheres[tb + 1u] = vec4<f32>(sm_hi[0], 0.0);
  }
  workgroupBarrier();

  // 2. Edge bounding spheres + 32-item conservative tile AABB
  var elo = vec3<f32>(1.0e20);
  var ehi = vec3<f32>(-1.0e20);
  if (idx < params.n_surf_edges) {
    let e = get_edge(idx);
    let ea = x_ref[e.x].xyz;
    let eb = x_ref[e.y].xyz;
    let ec = 0.5 * (ea + eb);
    let er = 0.5 * length(eb - ea);
    let mag = max(1.0, max(max(abs(ea.x), max(abs(ea.y), abs(ea.z))), max(abs(eb.x), max(abs(eb.y), abs(eb.z)))));
    let pad = 1.0e-5 * mag;
    edge_spheres[idx] = vec4<f32>(ec, er + pad);
    elo = min(ea, eb) - vec3<f32>(pad);
    ehi = max(ea, eb) + vec3<f32>(pad);
  }
  sm_lo[l] = elo;
  sm_hi[l] = ehi;
  workgroupBarrier();
  for (var s = 16u; s > 0u; s = s >> 1u) {
    if (l < s) {
      sm_lo[l] = min(sm_lo[l], sm_lo[l + s]);
      sm_hi[l] = max(sm_hi[l], sm_hi[l + s]);
    }
    workgroupBarrier();
  }
  if (l == 0u && wid.x * 32u < params.n_surf_edges) {
    let tb = params.n_surf_edges + wid.x * 2u;
    edge_spheres[tb] = vec4<f32>(sm_lo[0], 0.0);
    edge_spheres[tb + 1u] = vec4<f32>(sm_hi[0], 0.0);
  }
}

@compute @workgroup_size(32)
fn detect_vt_onepass(
  @builtin(global_invocation_id) gid: vec3<u32>,
  @builtin(local_invocation_id) lid: vec3<u32>
) {
  let sv_idx = gid.x;
  let l = lid.x;
  let active_v = sv_idx < params.n_surf_verts;
  var v = 0u;
  var p = vec3<f32>(0.0);
  if (active_v) {
    v = get_surf_vert(sv_idx);
    p = x_ref[v].xyz;
    sm_lo[l] = p;
    sm_hi[l] = p;
  } else {
    sm_lo[l] = vec3<f32>(1.0e20);
    sm_hi[l] = vec3<f32>(-1.0e20);
  }
  workgroupBarrier();
  for (var s = 16u; s > 0u; s = s >> 1u) {
    if (l < s) {
      sm_lo[l] = min(sm_lo[l], sm_lo[l + s]);
      sm_hi[l] = max(sm_hi[l], sm_hi[l + s]);
    }
    workgroupBarrier();
  }
  let wg_lo = sm_lo[0];
  let wg_hi = sm_hi[0];
  let rq = params.query_radius;
  let rq2 = rq * rq;
  let n_face_tiles = (params.n_faces + 31u) / 32u;

  if (l == 0u) {
    atomicStore(&sm_n_active_at, 0u);
  }
  workgroupBarrier();
  for (var base_t = 0u; base_t < n_face_tiles; base_t = base_t + 32u) {
    let t_idx = base_t + l;
    if (t_idx < n_face_tiles) {
      let tb = params.n_faces + t_idx * 2u;
      let t_lo = face_spheres[tb].xyz;
      let t_hi = face_spheres[tb + 1u].xyz;
      if (!(wg_hi.x + rq < t_lo.x || t_hi.x + rq < wg_lo.x ||
            wg_hi.y + rq < t_lo.y || t_hi.y + rq < wg_lo.y ||
            wg_hi.z + rq < t_lo.z || t_hi.z + rq < wg_lo.z)) {
        let s = atomicAdd(&sm_n_active_at, 1u);
        if (s < 256u) { sm_active_tiles[s] = t_idx; }
      }
    }
  }
  workgroupBarrier();
  if (l == 0u) {
    sm_n_active_u = min(atomicLoad(&sm_n_active_at), 256u);
  }
  let n_active = workgroupUniformLoad(&sm_n_active_u);

  for (var a = 0u; a < n_active; a = a + 1u) {
    let t_idx = sm_active_tiles[a];
    let tile = t_idx * 32u;
    let f_load = tile + l;
    if (f_load < params.n_faces) {
      sm_spheres[l] = face_spheres[f_load];
      sm_faces[l] = get_face(f_load);
    } else {
      sm_spheres[l] = vec4<f32>(1.0e20, 1.0e20, 1.0e20, -1.0);
      sm_faces[l] = vec3<u32>(0u);
    }
    workgroupBarrier();

    if (active_v) {
      let count = min(32u, params.n_faces - tile);
      for (var k = 0u; k < count; k = k + 1u) {
        let fs = sm_spheres[k];
        let d = p - fs.xyz;
        let r_lim = fs.w + rq;
        if (dot(d, d) <= r_lim * r_lim) {
          let f = sm_faces[k];
          if (v != f.x && v != f.y && v != f.z) {
            let res = triangle_closest_point(x_ref[f.x].xyz, x_ref[f.y].xyz, x_ref[f.z].xyz, p);
            let sep = p - res.point;
            if (dot(sep, sep) < rq2) {
              let slot = atomicAdd(&pair_counts[0], 1u);
              if (slot < params.max_pairs) {
                pairs_out[slot] = vec4<u32>(v, f.x, f.y, f.z);
              } else {
                atomicAdd(&pair_counts[2], 1u);
              }
            }
          }
        }
      }
    }
    workgroupBarrier();
  }
}

@compute @workgroup_size(32)
fn detect_ee_onepass(
  @builtin(global_invocation_id) gid: vec3<u32>,
  @builtin(local_invocation_id) lid: vec3<u32>,
  @builtin(workgroup_id) wid: vec3<u32>
) {
  let ea_idx = gid.x;
  let l = lid.x;
  let active_e = ea_idx < params.n_surf_edges;
  var ea = vec2<u32>(0u);
  var sa = vec4<f32>(0.0);
  var a0 = vec3<f32>(0.0);
  var a1 = vec3<f32>(0.0);
  if (active_e) {
    ea = get_edge(ea_idx);
    sa = edge_spheres[ea_idx];
    a0 = x_ref[ea.x].xyz;
    a1 = x_ref[ea.y].xyz;
  }
  let wg_tb = params.n_surf_edges + wid.x * 2u;
  let wg_lo = edge_spheres[wg_tb].xyz;
  let wg_hi = edge_spheres[wg_tb + 1u].xyz;
  let rq = params.query_radius;
  let rq2 = rq * rq;
  let n_edge_tiles = (params.n_surf_edges + 31u) / 32u;

  if (l == 0u) {
    atomicStore(&sm_n_active_at, 0u);
  }
  workgroupBarrier();
  for (var base_t = wid.x; base_t < n_edge_tiles; base_t = base_t + 32u) {
    let t_idx = base_t + l;
    if (t_idx < n_edge_tiles) {
      let tb = params.n_surf_edges + t_idx * 2u;
      let t_lo = edge_spheres[tb].xyz;
      let t_hi = edge_spheres[tb + 1u].xyz;
      if (!(wg_hi.x + rq < t_lo.x || t_hi.x + rq < wg_lo.x ||
            wg_hi.y + rq < t_lo.y || t_hi.y + rq < wg_lo.y ||
            wg_hi.z + rq < t_lo.z || t_hi.z + rq < wg_lo.z)) {
        let s = atomicAdd(&sm_n_active_at, 1u);
        if (s < 256u) { sm_active_tiles[s] = t_idx; }
      }
    }
  }
  workgroupBarrier();
  if (l == 0u) {
    sm_n_active_u = min(atomicLoad(&sm_n_active_at), 256u);
  }
  let n_active = workgroupUniformLoad(&sm_n_active_u);

  for (var a = 0u; a < n_active; a = a + 1u) {
    let t_idx = sm_active_tiles[a];
    let tile = t_idx * 32u;
    let e_load = tile + l;
    if (e_load < params.n_surf_edges) {
      sm_spheres[l] = edge_spheres[e_load];
      sm_edges[l] = get_edge(e_load);
    } else {
      sm_spheres[l] = vec4<f32>(1.0e20, 1.0e20, 1.0e20, -1.0);
      sm_edges[l] = vec2<u32>(0u);
    }
    workgroupBarrier();

    if (active_e) {
      let count = min(32u, params.n_surf_edges - tile);
      for (var k = 0u; k < count; k = k + 1u) {
        let eb_idx = tile + k;
        if (eb_idx <= ea_idx) { continue; }
        let sb = sm_spheres[k];
        let d = sa.xyz - sb.xyz;
        let r_lim = sa.w + sb.w + rq;
        if (dot(d, d) <= r_lim * r_lim) {
          let eb = sm_edges[k];
          if (ea.x != eb.x && ea.x != eb.y && ea.y != eb.x && ea.y != eb.y) {
            let b0 = x_ref[eb.x].xyz;
            let b1 = x_ref[eb.y].xyz;
            let st = closest_point_edge_edge(a0, a1, b0, b1, 1.0e-5);
            let sep = (a0 + st.x * (a1 - a0)) - (b0 + st.y * (b1 - b0));
            if (dot(sep, sep) < rq2) {
              let slot = atomicAdd(&pair_counts[1], 1u);
              if (slot < params.max_pairs) {
                pairs_out[params.max_pairs + slot] = vec4<u32>(ea.x, ea.y, eb.x, eb.y);
              } else {
                atomicAdd(&pair_counts[3], 1u);
              }
            }
          }
        }
      }
    }
    workgroupBarrier();
  }
}
`;

export const SHADER_SELF_CONTACT_GRAD = /* wgsl */ `
${COMMON_MATH}
${SIM_PARAMS_STRUCT}

@group(0) @binding(0) var<uniform> params: SimParams;
@group(0) @binding(1) var<storage, read> x_cand: array<vec4<f32>>;
@group(0) @binding(2) var<storage, read> x0: array<vec4<f32>>;
@group(0) @binding(3) var<storage, read> pairs_in: array<vec4<u32>>;
@group(0) @binding(4) var<storage, read> pair_counts: array<u32>;
@group(0) @binding(5) var<storage, read_write> contact_grad: array<atomic<i32>>;

// Fixed-point i32 accumulation (1/65536 N resolution, +/-32768 N range) makes
// self-contact gradient summation 100% associative and bit-deterministic.
fn scatter_vec3(v: u32, f: vec3<f32>) {
  let b = v * 3u;
  let sc = clamp(f, vec3<f32>(-30000.0), vec3<f32>(30000.0)) * 65536.0;
  let ix = i32(round(sc.x));
  let iy = i32(round(sc.y));
  let iz = i32(round(sc.z));
  if (ix != 0) { atomicAdd(&contact_grad[b], ix); }
  if (iy != 0) { atomicAdd(&contact_grad[b + 1u], iy); }
  if (iz != 0) { atomicAdd(&contact_grad[b + 2u], iz); }
}

fn apply_contact_pair(sep: vec3<f32>, ids: vec4<u32>, w: vec4<f32>) {
  let dist = length(sep);
  if (dist <= 0.0 || dist >= params.self_radius) { return; }
  let load = contact_potential_load(dist, params.self_radius, params.self_k);
  let normal = sep / dist;
  let rel = w.x * (x_cand[ids.x].xyz - x0[ids.x].xyz)
          + w.y * (x_cand[ids.y].xyz - x0[ids.y].xyz)
          + w.z * (x_cand[ids.z].xyz - x0[ids.z].xyz)
          + w.w * (x_cand[ids.w].xyz - x0[ids.w].xyz);
  let fg = friction_grad(rel, normal, params.friction * load, params.friction_eps_dt);
  let force = fg - load * normal;
  scatter_vec3(ids.x, w.x * force);
  scatter_vec3(ids.y, w.y * force);
  scatter_vec3(ids.z, w.z * force);
  scatter_vec3(ids.w, w.w * force);
}

@compute @workgroup_size(256)
fn self_contact_vt_grad(@builtin(global_invocation_id) gid: vec3<u32>) {
  if (pair_counts[5] != 0u) { return; }
  let pair = gid.x;
  let cnt = min(pair_counts[0], params.max_pairs);
  if (pair >= cnt) { return; }
  let pr = pairs_in[pair];
  let p = x_cand[pr.x].xyz;
  let a = x_cand[pr.y].xyz;
  let b = x_cand[pr.z].xyz;
  let c = x_cand[pr.w].xyz;
  let lo = min(a, min(b, c));
  let hi = max(a, max(b, c));
  let gap = max(max(lo - p, p - hi), vec3<f32>(0.0));
  if (dot(gap, gap) >= params.self_radius * params.self_radius) { return; }
  let res = triangle_closest_point(a, b, c, p);
  apply_contact_pair(p - res.point, pr, vec4<f32>(1.0, -res.bary.x, -res.bary.y, -res.bary.z));
}

@compute @workgroup_size(256)
fn self_contact_ee_grad(@builtin(global_invocation_id) gid: vec3<u32>) {
  if (pair_counts[5] != 0u) { return; }
  let pair = gid.x;
  let cnt = min(pair_counts[1], params.max_pairs);
  if (pair >= cnt) { return; }
  let pr = pairs_in[params.max_pairs + pair];
  let a = x_cand[pr.x].xyz;
  let b = x_cand[pr.y].xyz;
  let c = x_cand[pr.z].xyz;
  let d = x_cand[pr.w].xyz;
  let lo0 = min(a, b);
  let hi0 = max(a, b);
  let lo1 = min(c, d);
  let hi1 = max(c, d);
  let gap = max(max(lo0 - hi1, lo1 - hi0), vec3<f32>(0.0));
  if (dot(gap, gap) >= params.self_radius * params.self_radius) { return; }
  let st = closest_point_edge_edge(a, b, c, d, 1.0e-5);
  let sep = (a + st.x * (b - a)) - (c + st.y * (d - c));
  apply_contact_pair(sep, pr, vec4<f32>(1.0 - st.x, st.x, st.y - 1.0, -st.y));
}
`;

export const SHADER_DAT = /* wgsl */ `
${COMMON_MATH}
${SIM_PARAMS_STRUCT}

struct SepResult {
  valid: u32,
  n: vec3<f32>,
  support: vec3<f32>,
  gap: f32,
}

fn certify_sep(
  raw_n: vec3<f32>,
  p0: vec3<f32>, p1: vec3<f32>, pos_n: u32,
  q0: vec3<f32>, q1: vec3<f32>, q2: vec3<f32>, neg_n: u32
) -> SepResult {
  let len = length(raw_n);
  if (len <= SMALL_LEN_EPS) {
    return SepResult(0u, vec3<f32>(0.0), q0, 0.0);
  }
  let n = raw_n / len;
  let origin = q0;
  var pos_min = dot(n, p0 - origin);
  if (pos_n > 1u) { pos_min = min(pos_min, dot(n, p1 - origin)); }
  var neg_sup = q0;
  var neg_max = 0.0;
  if (neg_n > 1u) {
    let pr1 = dot(n, q1 - origin);
    if (pr1 > neg_max) { neg_max = pr1; neg_sup = q1; }
  }
  if (neg_n > 2u) {
    let pr2 = dot(n, q2 - origin);
    if (pr2 > neg_max) { neg_max = pr2; neg_sup = q2; }
  }
  let gap = pos_min - neg_max;
  return SepResult(select(0u, 1u, gap > 0.0), n, neg_sup, gap);
}

fn certify_unoriented(
  axis: vec3<f32>,
  p0: vec3<f32>, p1: vec3<f32>, pos_n: u32,
  q0: vec3<f32>, q1: vec3<f32>, q2: vec3<f32>, neg_n: u32
) -> SepResult {
  let r = certify_sep(axis, p0, p1, pos_n, q0, q1, q2, neg_n);
  if (r.valid != 0u) { return r; }
  return certify_sep(-axis, p0, p1, pos_n, q0, q1, q2, neg_n);
}

fn feature_cross(u: vec3<f32>, v: vec3<f32>) -> vec3<f32> {
  let u2 = dot(u, u);
  let v2 = dot(v, v);
  if (u2 <= SMALL_LEN_EPS * SMALL_LEN_EPS || v2 <= SMALL_LEN_EPS * SMALL_LEN_EPS) { return vec3<f32>(0.0); }
  let c = cross(u, v);
  let c2 = dot(c, c);
  if (c2 <= 1.0e-8 * u2 * v2) { return vec3<f32>(0.0); }
  return c / sqrt(c2);
}

fn closest_on_seg(p: vec3<f32>, a: vec3<f32>, b: vec3<f32>) -> vec3<f32> {
  let d = b - a;
  let d2 = dot(d, d);
  if (d2 <= SMALL_LEN_EPS * SMALL_LEN_EPS) { return a; }
  if (dot(p - a, p - a) <= dot(p - b, p - b)) {
    return a + clamp(dot(p - a, d) / d2, 0.0, 1.0) * d;
  }
  return b - clamp(dot(p - b, -d) / d2, 0.0, 1.0) * d;
}

fn division_plane_pt(n: vec3<f32>, neg_sup: vec3<f32>, gap: f32, pos_app: f32, neg_app: f32, eps: f32) -> vec3<f32> {
  var ratio = 0.5;
  if (gap >= 2.0 * eps) {
    let total = pos_app + neg_app;
    if (total > 0.0) { ratio = neg_app / total; }
    let lo = max(0.05, eps / gap);
    ratio = clamp(ratio, lo, 1.0 - lo);
  }
  return neg_sup + (ratio * gap) * n;
}

fn plane_truncation_t(v: vec3<f32>, dv: vec3<f32>, n: vec3<f32>, d: vec3<f32>, gamma: f32, min_dist: f32) -> f32 {
  let s0 = dot(n, v - d) - min_dist;
  let s1 = s0 + dot(n, dv);
  if (s0 < 0.0) {
    if (s1 >= s0) { return 1.0; }
    return 0.0;
  }
  if (s1 >= 0.0) { return 1.0; }
  return clamp((s0 / (s0 - s1)) * gamma, 0.0, 1.0);
}

fn pair_eps(a: vec3<f32>, b: vec3<f32>, c: vec3<f32>, d: vec3<f32>) -> f32 {
  let m = max(max(abs(a), abs(b)), max(abs(c), abs(d)));
  return separation_eps(max(1.0, max(m.x, max(m.y, m.z))));
}

@group(0) @binding(0) var<uniform> params: SimParams;
@group(0) @binding(1) var<storage, read_write> x_cand: array<vec4<f32>>;
@group(0) @binding(2) var<storage, read_write> dir_or_disp: array<vec4<f32>>;
@group(0) @binding(3) var<storage, read> x_ref: array<vec4<f32>>;
@group(0) @binding(4) var<storage, read_write> last_upd: array<vec4<f32>>;
@group(0) @binding(5) var<storage, read> pairs_in: array<vec4<u32>>;
@group(0) @binding(6) var<storage, read_write> fractions_u32: array<atomic<u32>>;
@group(0) @binding(7) var<storage, read> pair_counts: array<u32>;
@group(0) @binding(8) var<storage, read> tets: array<vec4<u32>>;

const ROOM_MARGIN: f32 = 1.0e-5;
const TET_MIN_EPS: f32 = 2.0e-5;

fn clamp_lo_disp(x: f32, d: f32, lim: f32) -> f32 {
  if (x + d >= lim) { return d; }
  if (x < lim) { return max(d, 0.0); }
  return lim - x;
}

fn clamp_hi_disp(x: f32, d: f32, lim: f32) -> f32 {
  if (x + d <= lim) { return d; }
  if (x > lim) { return min(d, 0.0); }
  return lim - x;
}

fn clip_vertex(v: u32, pos: vec3<f32>, delta: vec3<f32>, n: vec3<f32>, plane: vec3<f32>, gamma: f32, eps: f32) {
  let t = plane_truncation_t(pos, delta, n, plane, gamma, eps);
  if (t < 1.0) {
    atomicMin(&fractions_u32[v], bitcast<u32>(max(t, 0.0)));
  }
}

@compute @workgroup_size(64)
fn dat_init(@builtin(global_invocation_id) gid: vec3<u32>) {
  let i = gid.x;
  let overflowed = pair_counts[5] != 0u;
  if (i < params.n_verts) {
    let init_f = select(bitcast<u32>(1.0), bitcast<u32>(0.0), overflowed);
    atomicStore(&fractions_u32[i], init_f);
    if (!overflowed) {
      let has_pusher = (params.pusher.y * params.pusher.y + params.pusher.z * params.pusher.z) > 0.5;
      let has_barrier = (params.barrier.y > params.barrier.x) && (params.barrier.w > params.barrier.z);
      if (params.enable_room != 0u || has_pusher || has_barrier) {
        let xc = x_cand[i].xyz;
        let xw = xc + params.frame_offset_next.xyz;
        var dv = dir_or_disp[i].xyz;
        if (params.enable_room != 0u) {
          dv.y = clamp_lo_disp(xw.y, dv.y, params.floor_y + ROOM_MARGIN);
          if (params.ceil_y > params.floor_y) {
            dv.y = clamp_hi_disp(xw.y, dv.y, params.ceil_y - ROOM_MARGIN);
          }
          if (params.room_hx > 0.0) {
            dv.x = clamp_lo_disp(xw.x, dv.x, -params.room_hx + ROOM_MARGIN);
            dv.x = clamp_hi_disp(xw.x, dv.x,  params.room_hx - ROOM_MARGIN);
          }
          if (params.room_hz > 0.0) {
            dv.z = clamp_lo_disp(xw.z, dv.z, -params.room_hz + ROOM_MARGIN);
            dv.z = clamp_hi_disp(xw.z, dv.z,  params.room_hz - ROOM_MARGIN);
          }
          if (params.plate.w > 0.0) {
            dv.y = clamp_hi_disp(xw.y, dv.y, params.plate.y - ROOM_MARGIN);
          }
        }
        if (has_pusher) {
          let pn = vec3<f32>(params.pusher.y, params.pusher.z, 0.0);
          let s0 = dot(xw, pn);
          let ds = dot(dv, pn);
          let ds_c = clamp_lo_disp(s0, ds, params.pusher.x + ROOM_MARGIN);
          dv = dv + (ds_c - ds) * pn;
        }
        if (has_barrier) {
          let bx0 = params.barrier.x - ROOM_MARGIN;
          let bx1 = params.barrier.y + ROOM_MARGIN;
          let by0 = params.barrier.z - ROOM_MARGIN;
          let by1 = params.barrier.w + ROOM_MARGIN;
          let outside = (xw.x <= bx0) || (xw.x >= bx1) || (xw.y <= by0) || (xw.y >= by1);
          if (outside) {
            var tmin_x = -1.0e20;
            var tmax_x =  1.0e20;
            var hit_x = true;
            if (abs(dv.x) < 1.0e-12) {
              if (xw.x <= bx0 || xw.x >= bx1) { hit_x = false; }
            } else {
              let inv_dx = 1.0 / dv.x;
              let a = (bx0 - xw.x) * inv_dx;
              let b = (bx1 - xw.x) * inv_dx;
              tmin_x = min(a, b);
              tmax_x = max(a, b);
            }
            var tmin_y = -1.0e20;
            var tmax_y =  1.0e20;
            var hit_y = true;
            if (abs(dv.y) < 1.0e-12) {
              if (xw.y <= by0 || xw.y >= by1) { hit_y = false; }
            } else {
              let inv_dy = 1.0 / dv.y;
              let a = (by0 - xw.y) * inv_dy;
              let b = (by1 - xw.y) * inv_dy;
              tmin_y = min(a, b);
              tmax_y = max(a, b);
            }
            if (hit_x && hit_y) {
              let t_enter = max(tmin_x, tmin_y);
              let t_exit = min(tmax_x, tmax_y);
              if (t_exit >= max(t_enter, 0.0) && t_enter <= 1.0) {
                if (tmin_x >= tmin_y) {
                  if (dv.x > 0.0) { dv.x = clamp_hi_disp(xw.x, dv.x, bx0); }
                  else if (dv.x < 0.0) { dv.x = clamp_lo_disp(xw.x, dv.x, bx1); }
                } else {
                  if (dv.y > 0.0) { dv.y = clamp_hi_disp(xw.y, dv.y, by0); }
                  else if (dv.y < 0.0) { dv.y = clamp_lo_disp(xw.y, dv.y, by1); }
                }
              }
            }
          } else {
            let bc = barrier_box_contact(xw, params.barrier);
            let vn = dv.x * bc.x + dv.y * bc.y;
            if (vn < 0.0) {
              dv.x = dv.x - vn * bc.x;
              dv.y = dv.y - vn * bc.y;
            }
          }
        }
        dir_or_disp[i] = vec4<f32>(dv, 0.0);
        x_cand[i] = vec4<f32>(xc, length(dv));
      }
    }
  }
  if (i == 0u) {
    atomicStore(&fractions_u32[params.n_verts], 0u);
    atomicStore(&fractions_u32[params.n_verts + 1u], 0u);
    atomicStore(&fractions_u32[params.n_verts + 2u], 0u);
  }
}

@compute @workgroup_size(256)
fn dat_vt_truncate(@builtin(global_invocation_id) gid: vec3<u32>) {
  if (pair_counts[5] != 0u) { return; }
  let pair = gid.x;
  let cnt = min(pair_counts[0], params.max_pairs);
  if (pair >= cnt) { return; }
  let pr = pairs_in[pair];
  let pv4 = x_cand[pr.x];
  let p04 = x_cand[pr.y];
  let p14 = x_cand[pr.z];
  let p24 = x_cand[pr.w];
  let m_v = pv4.w;
  let m_f = max(p04.w, max(p14.w, p24.w));
  if (m_v == 0.0 && m_f == 0.0) { return; }
  let pv = pv4.xyz;
  let p0 = p04.xyz;
  let p1 = p14.xyz;
  let p2 = p24.xyz;
  let lo_f = min(p0, min(p1, p2));
  let hi_f = max(p0, max(p1, p2));
  let pad = (m_v + m_f) * 1.1 + 1.0e-4;
  if (pv.x + pad < lo_f.x || pv.x - pad > hi_f.x ||
      pv.y + pad < lo_f.y || pv.y - pad > hi_f.y ||
      pv.z + pad < lo_f.z || pv.z - pad > hi_f.z) {
    return;
  }
  let dv = dir_or_disp[pr.x].xyz;
  let dt0 = dir_or_disp[pr.y].xyz;
  let dt1 = dir_or_disp[pr.z].xyz;
  let dt2 = dir_or_disp[pr.w].xyz;
  let eps = pair_eps(pv, p0, p1, p2);
  let cl = triangle_closest_point(p0, p1, p2, pv);
  var best = certify_unoriented(pv - cl.point, pv, pv, 1u, p0, p1, p2, 3u);
  if (best.valid == 0u || best.gap < 2.0 * eps) {
    if (best.valid == 0u) { best.gap = 0.0; }
    let fn_n = feature_cross(p1 - p0, p2 - p0);
    var axes = array<vec3<f32>, 4>(fn_n, cross(fn_n, p1 - p0), cross(fn_n, p2 - p0), cross(fn_n, p2 - p1));
    for (var k = 0u; k < 4u; k = k + 1u) {
      let r = certify_unoriented(axes[k], pv, pv, 1u, p0, p1, p2, 3u);
      if (r.valid != 0u && r.gap > best.gap) { best = r; }
    }
  }
  if (best.gap <= 0.0) { return; }
  let v_app = max(-dot(best.n, dv), 0.0);
  let t_app = max(0.0, max(dot(best.n, dt0), max(dot(best.n, dt1), dot(best.n, dt2))));
  let plane = division_plane_pt(best.n, best.support, best.gap, v_app, t_app, eps);
  clip_vertex(pr.x, pv, dv, best.n, plane, params.dat_gamma, eps);
  clip_vertex(pr.y, p0, dt0, -best.n, plane, params.dat_gamma, eps);
  clip_vertex(pr.z, p1, dt1, -best.n, plane, params.dat_gamma, eps);
  clip_vertex(pr.w, p2, dt2, -best.n, plane, params.dat_gamma, eps);
}

@compute @workgroup_size(256)
fn dat_ee_truncate(@builtin(global_invocation_id) gid: vec3<u32>) {
  if (pair_counts[5] != 0u) { return; }
  let pair = gid.x;
  let cnt = min(pair_counts[1], params.max_pairs);
  if (pair >= cnt) { return; }
  let pr = pairs_in[params.max_pairs + pair];
  let pa04 = x_cand[pr.x];
  let pa14 = x_cand[pr.y];
  let pb04 = x_cand[pr.z];
  let pb14 = x_cand[pr.w];
  let m_a = max(pa04.w, pa14.w);
  let m_b = max(pb04.w, pb14.w);
  if (m_a == 0.0 && m_b == 0.0) { return; }
  let pa0 = pa04.xyz;
  let pa1 = pa14.xyz;
  let pb0 = pb04.xyz;
  let pb1 = pb14.xyz;
  let lo_a = min(pa0, pa1);
  let hi_a = max(pa0, pa1);
  let lo_b = min(pb0, pb1);
  let hi_b = max(pb0, pb1);
  let pad = (m_a + m_b) * 1.1 + 1.0e-4;
  if (hi_a.x + pad < lo_b.x || hi_b.x + pad < lo_a.x ||
      hi_a.y + pad < lo_b.y || hi_b.y + pad < lo_a.y ||
      hi_a.z + pad < lo_b.z || hi_b.z + pad < lo_a.z) {
    return;
  }
  let da0 = dir_or_disp[pr.x].xyz;
  let da1 = dir_or_disp[pr.y].xyz;
  let db0 = dir_or_disp[pr.z].xyz;
  let db1 = dir_or_disp[pr.w].xyz;
  let eps = pair_eps(pa0, pa1, pb0, pb1);
  let da = pa1 - pa0;
  let db = pb1 - pb0;
  let st = closest_point_edge_edge(pa0, pa1, pb0, pb1, SMALL_LEN_EPS * SMALL_LEN_EPS);
  let axis0 = pa0 + st.x * da - pb0 - st.y * db;
  var best = certify_unoriented(axis0, pa0, pa1, 2u, pb0, pb1, pb1, 2u);
  if (best.valid == 0u || best.gap < 2.0 * eps) {
    if (best.valid == 0u) { best.gap = 0.0; }
    let da2 = dot(da, da);
    let db2 = dot(db, db);
    let cross_ax = feature_cross(db, da);
    var axes = array<vec3<f32>, 7>(
      cross_ax,
      pa0 - closest_on_seg(pa0, pb0, pb1),
      pa1 - closest_on_seg(pa1, pb0, pb1),
      closest_on_seg(pb0, pa0, pa1) - pb0,
      closest_on_seg(pb1, pa0, pa1) - pb1,
      select(vec3<f32>(0.0), axis0 - (dot(axis0, da) / da2) * da, da2 > SMALL_LEN_EPS * SMALL_LEN_EPS),
      select(vec3<f32>(0.0), axis0 - (dot(axis0, db) / db2) * db, db2 > SMALL_LEN_EPS * SMALL_LEN_EPS)
    );
    for (var k = 0u; k < 7u; k = k + 1u) {
      let r = certify_unoriented(axes[k], pa0, pa1, 2u, pb0, pb1, pb1, 2u);
      if (r.valid != 0u && r.gap > best.gap) { best = r; }
    }
  }
  if (best.gap <= 0.0) { return; }
  let a_app = max(0.0, max(-dot(best.n, da0), -dot(best.n, da1)));
  let b_app = max(0.0, max( dot(best.n, db0),  dot(best.n, db1)));
  let plane = division_plane_pt(best.n, best.support, best.gap, a_app, b_app, eps);
  clip_vertex(pr.x, pa0, da0, best.n, plane, params.dat_gamma, eps);
  clip_vertex(pr.y, pa1, da1, best.n, plane, params.dat_gamma, eps);
  clip_vertex(pr.z, pb0, db0, -best.n, plane, params.dat_gamma, eps);
  clip_vertex(pr.w, pb1, db1, -best.n, plane, params.dat_gamma, eps);
}

fn tet_vf_pair(
  iv: u32, ia: u32, ib: u32, ic: u32,
  pv: vec3<f32>, pa: vec3<f32>, pb: vec3<f32>, pc: vec3<f32>,
  dv: vec3<f32>, da: vec3<f32>, db: vec3<f32>, dc: vec3<f32>,
  eps: f32
) {
  let fn_raw = cross(pb - pa, pc - pa);
  var best = SepResult(0u, vec3<f32>(0.0), pa, 0.0);
  if (length(fn_raw) > SMALL_LEN_EPS) {
    best = certify_unoriented(fn_raw, pv, pv, 1u, pa, pb, pc, 3u);
    if (best.valid != 0u && best.gap > 2.0 * eps) {
      let v_app = max(-dot(best.n, dv), 0.0);
      let t_app = max(0.0, max(dot(best.n, da), max(dot(best.n, db), dot(best.n, dc))));
      let total = v_app + t_app;
      if (total <= 0.0) { return; }
      let lo = max(0.05, eps / best.gap);
      let ratio = clamp(t_app / total, lo, 1.0 - lo);
      if (v_app <= (1.0 - ratio) * best.gap - eps && t_app <= ratio * best.gap - eps) {
        return;
      }
    }
  }
  let cl = triangle_closest_point(pa, pb, pc, pv);
  let r_cl = certify_unoriented(pv - cl.point, pv, pv, 1u, pa, pb, pc, 3u);
  if (r_cl.valid != 0u && r_cl.gap > best.gap) {
    best = r_cl;
  }
  if (best.valid == 0u || best.gap < 2.0 * eps) {
    let fn_n = feature_cross(pb - pa, pc - pa);
    var axes = array<vec3<f32>, 3>(cross(fn_n, pb - pa), cross(fn_n, pc - pa), cross(fn_n, pc - pb));
    for (var k = 0u; k < 3u; k = k + 1u) {
      let r = certify_unoriented(axes[k], pv, pv, 1u, pa, pb, pc, 3u);
      if (r.valid != 0u && r.gap > best.gap) { best = r; }
    }
  }
  if (best.valid == 0u || best.gap <= 0.0) { return; }
  let v_app = max(-dot(best.n, dv), 0.0);
  let t_app = max(0.0, max(dot(best.n, da), max(dot(best.n, db), dot(best.n, dc))));
  let plane = division_plane_pt(best.n, best.support, best.gap, v_app, t_app, eps);
  clip_vertex(iv, pv, dv,  best.n, plane, params.dat_gamma, eps);
  clip_vertex(ia, pa, da, -best.n, plane, params.dat_gamma, eps);
  clip_vertex(ib, pb, db, -best.n, plane, params.dat_gamma, eps);
  clip_vertex(ic, pc, dc, -best.n, plane, params.dat_gamma, eps);
}

fn tet_ee_pair(
  ia0: u32, ia1: u32, ib0: u32, ib1: u32,
  pa0: vec3<f32>, pa1: vec3<f32>, pb0: vec3<f32>, pb1: vec3<f32>,
  da0: vec3<f32>, da1: vec3<f32>, db0: vec3<f32>, db1: vec3<f32>,
  eps: f32
) {
  let ea = pa1 - pa0;
  let eb = pb1 - pb0;
  let cx = cross(ea, eb);
  var best = SepResult(0u, vec3<f32>(0.0), pb0, 0.0);
  if (length(cx) > SMALL_LEN_EPS) {
    best = certify_unoriented(cx, pa0, pa1, 2u, pb0, pb1, pb1, 2u);
    if (best.valid != 0u && best.gap > 2.0 * eps) {
      let a_app = max(0.0, max(-dot(best.n, da0), -dot(best.n, da1)));
      let b_app = max(0.0, max( dot(best.n, db0),  dot(best.n, db1)));
      let total = a_app + b_app;
      if (total <= 0.0) { return; }
      let lo = max(0.05, eps / best.gap);
      let ratio = clamp(b_app / total, lo, 1.0 - lo);
      if (a_app <= (1.0 - ratio) * best.gap - eps && b_app <= ratio * best.gap - eps) {
        return;
      }
    }
  }
  let st = closest_point_edge_edge(pa0, pa1, pb0, pb1, SMALL_LEN_EPS * SMALL_LEN_EPS);
  let axis0 = pa0 + st.x * ea - pb0 - st.y * eb;
  let r_cl = certify_unoriented(axis0, pa0, pa1, 2u, pb0, pb1, pb1, 2u);
  if (r_cl.valid != 0u && r_cl.gap > best.gap) {
    best = r_cl;
  }
  if (best.valid == 0u || best.gap < 2.0 * eps) {
    let ea2 = dot(ea, ea);
    let eb2 = dot(eb, eb);
    var axes = array<vec3<f32>, 6>(
      pa0 - closest_on_seg(pa0, pb0, pb1),
      pa1 - closest_on_seg(pa1, pb0, pb1),
      closest_on_seg(pb0, pa0, pa1) - pb0,
      closest_on_seg(pb1, pa0, pa1) - pb1,
      select(vec3<f32>(0.0), axis0 - (dot(axis0, ea) / ea2) * ea, ea2 > SMALL_LEN_EPS * SMALL_LEN_EPS),
      select(vec3<f32>(0.0), axis0 - (dot(axis0, eb) / eb2) * eb, eb2 > SMALL_LEN_EPS * SMALL_LEN_EPS)
    );
    for (var k = 0u; k < 6u; k = k + 1u) {
      let r = certify_unoriented(axes[k], pa0, pa1, 2u, pb0, pb1, pb1, 2u);
      if (r.valid != 0u && r.gap > best.gap) { best = r; }
    }
  }
  if (best.valid == 0u || best.gap <= 0.0) { return; }
  let a_app = max(0.0, max(-dot(best.n, da0), -dot(best.n, da1)));
  let b_app = max(0.0, max( dot(best.n, db0),  dot(best.n, db1)));
  let plane = division_plane_pt(best.n, best.support, best.gap, a_app, b_app, eps);
  clip_vertex(ia0, pa0, da0,  best.n, plane, params.dat_gamma, eps);
  clip_vertex(ia1, pa1, da1,  best.n, plane, params.dat_gamma, eps);
  clip_vertex(ib0, pb0, db0, -best.n, plane, params.dat_gamma, eps);
  clip_vertex(ib1, pb1, db1, -best.n, plane, params.dat_gamma, eps);
}

@compute @workgroup_size(256)
fn dat_tet_truncate(@builtin(global_invocation_id) gid: vec3<u32>) {
  if (pair_counts[5] != 0u) { return; }
  let t = gid.x;
  if (t >= params.n_tets) { return; }
  let idx = tets[t];
  let p04 = x_cand[idx.x];
  let p14 = x_cand[idx.y];
  let p24 = x_cand[idx.z];
  let p34 = x_cand[idx.w];
  if (max(max(p04.w, p14.w), max(p24.w, p34.w)) == 0.0) { return; }
  let p0 = p04.xyz;
  let p1 = p14.xyz;
  let p2 = p24.xyz;
  let p3 = p34.xyz;
  let d0 = dir_or_disp[idx.x].xyz;
  let d1 = dir_or_disp[idx.y].xyz;
  let d2 = dir_or_disp[idx.z].xyz;
  let d3 = dir_or_disp[idx.w].xyz;
  let eps = max(pair_eps(p0, p1, p2, p3), TET_MIN_EPS);

  // All 7 bipartitions of {0,1,2,3} (4 VF + 3 EE): by Radon's theorem in R^2,
  // keeping all 7 strictly separated preserves J > 0 for any per-vertex t_k in [0, 1].
  tet_vf_pair(idx.x, idx.y, idx.z, idx.w, p0, p1, p2, p3, d0, d1, d2, d3, eps);
  tet_vf_pair(idx.y, idx.x, idx.z, idx.w, p1, p0, p2, p3, d1, d0, d2, d3, eps);
  tet_vf_pair(idx.z, idx.x, idx.y, idx.w, p2, p0, p1, p3, d2, d0, d1, d3, eps);
  tet_vf_pair(idx.w, idx.x, idx.y, idx.z, p3, p0, p1, p2, d3, d0, d1, d2, eps);

  tet_ee_pair(idx.x, idx.y, idx.z, idx.w, p0, p1, p2, p3, d0, d1, d2, d3, eps);
  tet_ee_pair(idx.x, idx.z, idx.y, idx.w, p0, p2, p1, p3, d0, d2, d1, d3, eps);
  tet_ee_pair(idx.x, idx.w, idx.y, idx.z, p0, p3, p1, p2, d0, d3, d1, d2, eps);
}

@compute @workgroup_size(64)
fn dat_apply_iter(@builtin(global_invocation_id) gid: vec3<u32>) {
  let i = gid.x;
  if (i >= params.n_verts) { return; }
  let curr = x_cand[i].xyz;
  let frac = bitcast<f32>(atomicLoad(&fractions_u32[i]));
  let disp = dir_or_disp[i].xyz;
  let dir = disp * frac;
  let ref_p = x_ref[i].xyz;
  let offset = curr - ref_p;
  let radius = params.dat_radius;
  let a = dot(dir, dir);
  var budget = 1.0;
  if (length(offset + dir) > radius && a > 0.0) {
    let b = 2.0 * dot(offset, dir);
    let c = dot(offset, offset) - radius * radius;
    let disc = sqrt(max(b * b - 4.0 * a * c, 0.0));
    var root = 0.0;
    if (b >= 0.0) {
      root = -2.0 * c / max(b + disc, 1.0e-30);
    } else {
      root = (-b + disc) / max(2.0 * a, 1.0e-30);
    }
    budget = clamp(root, 0.0, 1.0);
  }
  let overflowed = pair_counts[5] != 0u;
  let step = select(dir * budget, vec3<f32>(0.0), overflowed);
  let pos = curr + step;
  x_cand[i] = vec4<f32>(pos, 0.0);
  last_upd[i] = vec4<f32>(step, 0.0);
  if (!overflowed && (budget < 1.0 || length(pos - ref_p) >= params.dat_refresh_radius)) {
    atomicMax(&fractions_u32[params.n_verts], 1u);
  }
}

@compute @workgroup_size(64)
fn dat_apply_predictor(@builtin(global_invocation_id) gid: vec3<u32>) {
  let i = gid.x;
  if (i >= params.n_verts) { return; }
  let curr = x_cand[i].xyz;
  let frac = bitcast<f32>(atomicLoad(&fractions_u32[i]));
  let disp = dir_or_disp[i].xyz;
  let dir = disp * frac;
  let ref_p = x_ref[i].xyz;
  let offset = curr - ref_p;
  let radius = params.dat_radius;
  let a = dot(dir, dir);
  var budget = 1.0;
  if (length(offset + dir) > radius && a > 0.0) {
    let b = 2.0 * dot(offset, dir);
    let c = dot(offset, offset) - radius * radius;
    let disc = sqrt(max(b * b - 4.0 * a * c, 0.0));
    var root = 0.0;
    if (b >= 0.0) {
      root = -2.0 * c / max(b + disc, 1.0e-30);
    } else {
      root = (-b + disc) / max(2.0 * a, 1.0e-30);
    }
    budget = clamp(root, 0.0, 1.0);
  }
  let overflowed = pair_counts[5] != 0u;
  let step = select(dir * budget, vec3<f32>(0.0), overflowed);
  let pos = curr + step;
  let rem = select(disp - step, vec3<f32>(0.0), overflowed);
  x_cand[i] = vec4<f32>(pos, length(rem));
  dir_or_disp[i] = vec4<f32>(rem, 0.0);
  if (!overflowed && (budget < 1.0 || length(pos - ref_p) >= params.dat_refresh_radius)) {
    atomicMax(&fractions_u32[params.n_verts], 1u);
  }
  if (!overflowed && dot(rem, rem) > 1.0e-10) {
    atomicMax(&fractions_u32[params.n_verts + 1u], 1u);
  }
  if (!overflowed && dot(step, step) > 1.0e-12) {
    atomicMax(&fractions_u32[params.n_verts + 2u], 1u);
  }
}
`;

// Deterministic XPBD tet-volume un-inversion pass (runs at substep end, gated via
// iter_indirect so 0 extra work runs on the >99% of substeps where all tets have J >= 0.15).
// All corrective displacements are room-clamped and projected through DAT (preserving I_self == 0).
export const SHADER_TET_XPBD = /* wgsl */ `
${SIM_PARAMS_STRUCT}

@group(0) @binding(0) var<uniform> params: SimParams;
@group(0) @binding(1) var<storage, read_write> x_cand: array<vec4<f32>>;
@group(0) @binding(2) var<storage, read_write> x_work: array<vec4<f32>>;
@group(0) @binding(3) var<storage, read> tets: array<vec4<u32>>;
@group(0) @binding(4) var<storage, read> tet_rest: array<vec4<f32>>;
@group(0) @binding(5) var<storage, read_write> acc_i32: array<atomic<i32>>;
@group(0) @binding(6) var<storage, read_write> cnt_u32: array<atomic<u32>>;
@group(0) @binding(7) var<storage, read_write> dir_or_disp: array<vec4<f32>>;
@group(0) @binding(8) var<storage, read_write> x0: array<vec4<f32>>;

fn scatter_dx(v: u32, d: vec3<f32>) {
  let b = v * 3u;
  let sc = clamp(d, vec3<f32>(-0.05), vec3<f32>(0.05)) * 1.0e6;
  let ix = i32(round(sc.x));
  let iy = i32(round(sc.y));
  let iz = i32(round(sc.z));
  if (ix != 0) { atomicAdd(&acc_i32[b], ix); }
  if (iy != 0) { atomicAdd(&acc_i32[b + 1u], iy); }
  if (iz != 0) { atomicAdd(&acc_i32[b + 2u], iz); }
  atomicAdd(&cnt_u32[v], 1u);
}

@compute @workgroup_size(64)
fn tet_xpbd_init(@builtin(global_invocation_id) gid: vec3<u32>) {
  let i = gid.x;
  if (i < params.n_verts) {
    x_work[i] = vec4<f32>(x_cand[i].xyz, 1.0);
    atomicStore(&cnt_u32[i], 0u);
    let b = i * 3u;
    atomicStore(&acc_i32[b], 0);
    atomicStore(&acc_i32[b + 1u], 0);
    atomicStore(&acc_i32[b + 2u], 0);
  }
  if (i == 0u) {
    atomicStore(&cnt_u32[params.n_verts], 0u);
    atomicStore(&cnt_u32[params.n_verts + 2u], 0u);
  }
}

@compute @workgroup_size(64)
fn tet_xpbd_init_next(@builtin(global_invocation_id) gid: vec3<u32>) {
  let i = gid.x;
  if (i < params.n_verts) {
    // Preserve DAT-unblocked weight learned from previous round in x_work[i].w
    let w_prev = x_work[i].w;
    x_work[i] = vec4<f32>(x_cand[i].xyz, w_prev);
    atomicStore(&cnt_u32[i], 0u);
    let b = i * 3u;
    atomicStore(&acc_i32[b], 0);
    atomicStore(&acc_i32[b + 1u], 0);
    atomicStore(&acc_i32[b + 2u], 0);
  }
  if (i == 0u) {
    atomicStore(&cnt_u32[params.n_verts], 0u);
    atomicStore(&cnt_u32[params.n_verts + 2u], 0u);
  }
}

@compute @workgroup_size(64)
fn tet_xpbd_accum(@builtin(global_invocation_id) gid: vec3<u32>) {
  let t = gid.x;
  if (t >= params.n_tets) { return; }
  let idx = tets[t];
  let p04 = x_work[idx.x];
  let p14 = x_work[idx.y];
  let p24 = x_work[idx.z];
  let p34 = x_work[idx.w];
  let p0 = p04.xyz;
  let p1 = p14.xyz;
  let p2 = p24.xyz;
  let p3 = p34.xyz;

  let base = t * 3u;
  let r0 = tet_rest[base].xyz;
  let r1 = tet_rest[base + 1u].xyz;
  let r2 = tet_rest[base + 2u].xyz;

  let d0 = p1 - p0;
  let d1 = p2 - p0;
  let d2 = p3 - p0;
  let f0 = d0 * r0.x + d1 * r1.x + d2 * r2.x;
  let f1 = d0 * r0.y + d1 * r1.y + d2 * r2.y;
  let f2 = d0 * r0.z + d1 * r1.z + d2 * r2.z;
  let c0 = cross(f1, f2);
  let c1 = cross(f2, f0);
  let c2 = cross(f0, f1);
  let J = dot(f0, c0);
  let j_min = 0.03;
  if (J >= j_min) { return; }

  atomicStore(&cnt_u32[params.n_verts + 2u], 1u);

  let w0 = select(p04.w, 0.0, x0[idx.x].w < 0.0);
  let w1 = select(p14.w, 0.0, x0[idx.y].w < 0.0);
  let w2 = select(p24.w, 0.0, x0[idx.z].w < 0.0);
  let w3 = select(p34.w, 0.0, x0[idx.w].w < 0.0);

  let g1 = c0 * r0.x + c1 * r0.y + c2 * r0.z;
  let g2 = c0 * r1.x + c1 * r1.y + c2 * r1.z;
  let g3 = c0 * r2.x + c1 * r2.y + c2 * r2.z;
  let g0 = -(g1 + g2 + g3);
  let denom = w0 * dot(g0, g0) + w1 * dot(g1, g1) + w2 * dot(g2, g2) + w3 * dot(g3, g3) + 1.0e-8;
  let lam = 1.2 * (j_min - J) / denom;
  if (w0 > 0.0) { scatter_dx(idx.x, (lam * w0) * g0); }
  if (w1 > 0.0) { scatter_dx(idx.y, (lam * w1) * g1); }
  if (w2 > 0.0) { scatter_dx(idx.z, (lam * w2) * g2); }
  if (w3 > 0.0) { scatter_dx(idx.w, (lam * w3) * g3); }
}

@compute @workgroup_size(64)
fn tet_xpbd_step(@builtin(global_invocation_id) gid: vec3<u32>) {
  let i = gid.x;
  if (i >= params.n_verts) { return; }
  let cnt = atomicExchange(&cnt_u32[i], 0u);
  let b = i * 3u;
  let ix = atomicExchange(&acc_i32[b], 0);
  let iy = atomicExchange(&acc_i32[b + 1u], 0);
  let iz = atomicExchange(&acc_i32[b + 2u], 0);
  if (cnt == 0u || x0[i].w < 0.0) { return; }
  var dx = (vec3<f32>(f32(ix), f32(iy), f32(iz)) * 1.0e-6) / sqrt(f32(cnt));
  let dlen = length(dx);
  if (dlen > 0.0025) {
    dx = dx * (0.0025 / dlen);
  }
  let cur = x_work[i];
  x_work[i] = vec4<f32>(cur.xyz + dx, cur.w);
}

@compute @workgroup_size(64)
fn tet_xpbd_finalize(@builtin(global_invocation_id) gid: vec3<u32>) {
  let i = gid.x;
  if (i >= params.n_verts) { return; }
  let xc = x_cand[i].xyz;
  var delta = select(x_work[i].xyz - xc, vec3<f32>(0.0), x0[i].w < 0.0);
  if (params.enable_room != 0u) {
    let xw0 = xc + params.frame_offset_next.xyz;
    var xw1 = xw0 + delta;
    xw1.y = max(xw1.y, min(xw0.y, params.floor_y));
    if (params.ceil_y > params.floor_y) {
      xw1.y = min(xw1.y, max(xw0.y, params.ceil_y));
    }
    if (params.room_hx > 0.0) {
      xw1.x = clamp(xw1.x, min(xw0.x, -params.room_hx), max(xw0.x, params.room_hx));
    }
    if (params.room_hz > 0.0) {
      xw1.z = clamp(xw1.z, min(xw0.z, -params.room_hz), max(xw0.z, params.room_hz));
    }
    delta = xw1 - xw0;
  }
  let dlen = length(delta);
  if (dlen > 0.007) {
    delta = delta * (0.007 / dlen);
  }
  dir_or_disp[i] = vec4<f32>(delta, 0.0);
  x_cand[i] = vec4<f32>(xc, length(delta));
}

@compute @workgroup_size(64)
fn tet_xpbd_sync_x0(@builtin(global_invocation_id) gid: vec3<u32>) {
  let i = gid.x;
  if (i >= params.n_verts) { return; }
  let dat_frac = bitcast<f32>(atomicLoad(&cnt_u32[i]));
  let w_next = clamp(dat_frac * dat_frac, 0.02, 1.0);
  let xc = x_cand[i].xyz;
  x_work[i] = vec4<f32>(xc, w_next);
  let p0 = x0[i];
  if (p0.w < 0.0) { return; }
  x0[i] = vec4<f32>(xc, p0.w);
}
`;

// Dedicated helper shader that ONLY runs via direct dispatchWorkgroups() and updates
// the separate indirect_args buffer cleanly (zero Indirect|Storage conflict!).
export const SHADER_DAT_DISPATCH = /* wgsl */ `
${SIM_PARAMS_STRUCT}

@group(0) @binding(0) var<uniform> params: SimParams;
@group(0) @binding(1) var<storage, read> x_cand: array<vec4<f32>>;
@group(0) @binding(2) var<storage, read_write> x_ref: array<vec4<f32>>;
@group(0) @binding(3) var<storage, read_write> fractions_u32: array<u32>;
@group(0) @binding(4) var<storage, read_write> pair_counts: array<u32>;    // [0]=vt, [1]=ee, [2]=vt_ovf, [3]=ee_ovf, [4]=refreshes, [5]=ovf_flag, [6]=ovf_events, [7]=substeps_ok
@group(0) @binding(5) var<storage, read_write> indirect_args: array<u32>;  // [0..2]=pair_vt, [3..5]=pair_ee, [6..8]=det_vt, [9..11]=det_ee, [12..14]=det_spheres, [15..17]=pred_vt, [18..20]=pred_ee, [21..23]=pred_v

@compute @workgroup_size(64)
fn dat_prepare_refresh(@builtin(global_invocation_id) gid: vec3<u32>) {
  let overflowed = pair_counts[5] != 0u;
  let refresh = select(fractions_u32[params.n_verts], 0u, overflowed);
  let i = gid.x;
  if (refresh != 0u && i < params.n_verts) {
    x_ref[i] = vec4<f32>(x_cand[i].xyz, x_ref[i].w);
  }
  if (i == 0u) {
    if (refresh != 0u) {
      pair_counts[0] = 0u;
      pair_counts[1] = 0u;
      pair_counts[2] = 0u;
      pair_counts[3] = 0u;
      pair_counts[4] = pair_counts[4] + 1u;
      indirect_args[6] = (params.n_surf_verts + 31u) / 32u;
      indirect_args[7] = 1u;
      indirect_args[8] = 1u;
      indirect_args[9] = (params.n_surf_edges + 31u) / 32u;
      indirect_args[10] = 1u;
      indirect_args[11] = 1u;
      indirect_args[12] = (max(params.n_faces, params.n_surf_edges) + 31u) / 32u;
      indirect_args[13] = 1u;
      indirect_args[14] = 1u;
    } else {
      indirect_args[6] = 0u;  indirect_args[7] = 1u;  indirect_args[8] = 1u;
      indirect_args[9] = 0u;  indirect_args[10] = 1u; indirect_args[11] = 1u;
      indirect_args[12] = 0u; indirect_args[13] = 1u; indirect_args[14] = 1u;
    }
  }
}

@compute @workgroup_size(1)
fn dat_update_pair_indirect() {
  // Always clear conditional detect args so skipped predictor rounds cannot re-trigger detection
  indirect_args[6] = 0u;  indirect_args[7] = 1u;  indirect_args[8] = 1u;
  indirect_args[9] = 0u;  indirect_args[10] = 1u; indirect_args[11] = 1u;
  indirect_args[12] = 0u; indirect_args[13] = 1u; indirect_args[14] = 1u;

  let vt_ovf = pair_counts[0] > params.max_pairs;
  let ee_ovf = pair_counts[1] > params.max_pairs;
  if (vt_ovf || ee_ovf) {
    if (pair_counts[5] == 0u) {
      pair_counts[6] = pair_counts[6] + 1u;
    }
    pair_counts[5] = 1u;
  }
  if (pair_counts[5] != 0u) {
    indirect_args[0] = 0u;  indirect_args[1] = 1u;  indirect_args[2] = 1u;
    indirect_args[3] = 0u;  indirect_args[4] = 1u;  indirect_args[5] = 1u;
    indirect_args[15] = 0u; indirect_args[16] = 1u; indirect_args[17] = 1u;
    indirect_args[18] = 0u; indirect_args[19] = 1u; indirect_args[20] = 1u;
    indirect_args[21] = 0u; indirect_args[22] = 1u; indirect_args[23] = 1u;
    indirect_args[24] = 0u; indirect_args[25] = 1u; indirect_args[26] = 1u;
    return;
  }
  let vt_n = pair_counts[0];
  let ee_n = pair_counts[1];
  let vt_wg = (vt_n + 255u) / 256u;
  let ee_wg = (ee_n + 255u) / 256u;
  let tet_wg = (params.n_tets + 255u) / 256u;
  indirect_args[0] = vt_wg;
  indirect_args[1] = 1u;
  indirect_args[2] = 1u;
  indirect_args[3] = ee_wg;
  indirect_args[4] = 1u;
  indirect_args[5] = 1u;

  // Continue predictor DAT rounds whenever remainder exists AND either a refresh occurred or vertices made progress
  let has_refresh = fractions_u32[params.n_verts] != 0u;
  let has_rem = fractions_u32[params.n_verts + 1u] != 0u;
  let made_prog = fractions_u32[params.n_verts + 2u] != 0u;
  let continue_pred = has_rem && (has_refresh || made_prog);
  fractions_u32[params.n_verts] = 0u;
  fractions_u32[params.n_verts + 1u] = 0u;
  fractions_u32[params.n_verts + 2u] = 0u;
  indirect_args[15] = select(0u, vt_wg, continue_pred);
  indirect_args[16] = 1u; indirect_args[17] = 1u;
  indirect_args[18] = select(0u, ee_wg, continue_pred);
  indirect_args[19] = 1u; indirect_args[20] = 1u;
  indirect_args[21] = select(0u, params.n_stat_wg, continue_pred);
  indirect_args[22] = 1u; indirect_args[23] = 1u;
  indirect_args[24] = select(0u, tet_wg, continue_pred);
  indirect_args[25] = 1u; indirect_args[26] = 1u;
}
`;

// GPU-resident adaptive-iteration early-exit gate (zero CPU roundtrip).
// Uses params.frame_offset_next.w = scale_tol (m) and params.frame_step.w = grad_tol (N).
// Writes into dedicated iter_indirect[0..17] (strictly separate from DAT indirect_args):
//   [0..2] tet_forces, [3..5] vertex/dat (n_stat_wg), [6..8] nn_enc/upd (n_pool_wg),
//   [9..11] nn_finish (n_fin_wg), [12..14] iter_vt, [15..17] iter_ee.
export const SHADER_ITER_GATE = /* wgsl */ `
${SIM_PARAMS_STRUCT}

@group(0) @binding(0) var<uniform> params: SimParams;
@group(0) @binding(1) var<storage, read> stat_and_ls: array<vec4<f32>>;
@group(0) @binding(2) var<storage, read> pair_counts: array<u32>;
@group(0) @binding(3) var<storage, read_write> iter_indirect: array<u32>;
@group(0) @binding(4) var<storage, read> fractions_u32: array<u32>;

fn set_iter_active(enabled: bool) {
  let ovf = (params.enable_dat != 0u) && (pair_counts[5] != 0u);
  let run = enabled && !ovf;
  let wg_tet = (params.n_tets + 63u) / 64u;
  let wg_tet_dat = (params.n_tets + 255u) / 256u;
  let wg_fin = (params.n_verts + 255u) / 256u;
  let vt_wg = (pair_counts[0] + 255u) / 256u;
  let ee_wg = (pair_counts[1] + 255u) / 256u;

  iter_indirect[0]  = select(0u, wg_tet, run);            iter_indirect[1]  = 1u; iter_indirect[2]  = 1u;
  iter_indirect[3]  = select(0u, params.n_stat_wg, run);  iter_indirect[4]  = 1u; iter_indirect[5]  = 1u;
  iter_indirect[6]  = select(0u, params.n_pool_wg, run);  iter_indirect[7]  = 1u; iter_indirect[8]  = 1u;
  iter_indirect[9]  = select(0u, wg_fin, run);            iter_indirect[10] = 1u; iter_indirect[11] = 1u;
  iter_indirect[12] = select(0u, vt_wg, run);             iter_indirect[13] = 1u; iter_indirect[14] = 1u;
  iter_indirect[15] = select(0u, ee_wg, run);             iter_indirect[16] = 1u; iter_indirect[17] = 1u;
  iter_indirect[18] = select(0u, wg_tet_dat, run);        iter_indirect[19] = 1u; iter_indirect[20] = 1u;
  iter_indirect[21] = select(0u, 1u, run);                iter_indirect[22] = 1u; iter_indirect[23] = 1u;
}

@compute @workgroup_size(1)
fn iter_gate_reset() {
  set_iter_active(true);
}

@compute @workgroup_size(1)
fn iter_gate_check() {
  if (iter_indirect[6] == 0u) {
    set_iter_active(false);
    return;
  }
  let scale_tol = params.frame_offset_next.w;
  let grad_tol = params.frame_step.w;
  if (scale_tol <= 0.0 || grad_tol <= 0.0) {
    set_iter_active(true);
    return;
  }
  let ls = stat_and_ls[params.n_stat_wg].xyz;
  let max_scale = max(exp(ls.x), max(exp(ls.y), exp(ls.z)));
  var peak_g = 0.0;
  var max_rpen = 0.0;
  for (var w = 0u; w < params.n_stat_wg; w = w + 1u) {
    peak_g = max(peak_g, stat_and_ls[w].x);
    max_rpen = max(max_rpen, stat_and_ls[w].w);
  }
  // Never exit early while any vertex penetrates past a room plane by > 0.5 mm
  // (local_rpen = body_radius - gap, body_radius = 2 mm; gentle floor rest has local_rpen <= 2.5 mm).
  let converged = (max_rpen <= 0.0025) && (max_scale <= scale_tol) && (peak_g <= grad_tol);
  set_iter_active(!converged);
}

@compute @workgroup_size(1)
fn iter_gate_xpbd() {
  set_iter_active(fractions_u32[params.n_verts + 2u] != 0u);
}
`;

// Exact single-body rigid Kabsch pre-move (transported DAT, design-moving-contact-reference.md).
// Fits one proper rotation R in SO(3) + translation t from x_ref to proposal p = x_cand + dir_or_disp
// via Horn's 4x4 symmetric Davenport K-matrix + 16-sweep Jacobi eigensolver, verifies orthonormality
// (|R^T R - I| <= 1e-5, det(R) > 0.99), and applies the exact same rigid step to both x_ref and x_cand.
// Because a proper rigid motion is an isometry, all pairwise distances in x_ref and x_cand are preserved.
export const SHADER_RIGID_PREMOVE = /* wgsl */ `
${SIM_PARAMS_STRUCT}

@group(0) @binding(0) var<uniform> params: SimParams;
@group(0) @binding(1) var<storage, read_write> x_cand: array<vec4<f32>>;
@group(0) @binding(2) var<storage, read_write> dir_or_disp: array<vec4<f32>>;
@group(0) @binding(3) var<storage, read_write> x_ref: array<vec4<f32>>;
@group(0) @binding(4) var<storage, read> pair_counts: array<u32>;
@group(0) @binding(5) var<storage, read_write> rigid_partials: array<vec4<f32>>; // [0..n_stat_wg*2-1]=cent, [n_stat_wg*2..n_stat_wg*5-1]=cov

var<workgroup> sm_a: array<vec3<f32>, 64>;
var<workgroup> sm_b: array<vec3<f32>, 64>;
var<workgroup> sm_c: array<vec3<f32>, 64>;
var<workgroup> sm_cref: vec3<f32>;
var<workgroup> sm_ctar: vec3<f32>;
var<workgroup> sm_r0: vec3<f32>;
var<workgroup> sm_r1: vec3<f32>;
var<workgroup> sm_r2: vec3<f32>;
var<workgroup> sm_ok: u32;
var<workgroup> sm_viol: array<u32, 64>;

@compute @workgroup_size(64)
fn rigid_centroids(
  @builtin(global_invocation_id) gid: vec3<u32>,
  @builtin(local_invocation_id) lid: vec3<u32>,
  @builtin(workgroup_id) wid: vec3<u32>
) {
  let i = gid.x;
  let l = lid.x;
  if (i < params.n_verts) {
    sm_a[l] = x_ref[i].xyz;
    sm_b[l] = x_cand[i].xyz + dir_or_disp[i].xyz;
  } else {
    sm_a[l] = vec3<f32>(0.0);
    sm_b[l] = vec3<f32>(0.0);
  }
  workgroupBarrier();
  for (var s = 32u; s > 0u; s = s >> 1u) {
    if (l < s) {
      sm_a[l] = sm_a[l] + sm_a[l + s];
      sm_b[l] = sm_b[l] + sm_b[l + s];
    }
    workgroupBarrier();
  }
  if (l == 0u) {
    rigid_partials[wid.x * 2u] = vec4<f32>(sm_a[0], 0.0);
    rigid_partials[wid.x * 2u + 1u] = vec4<f32>(sm_b[0], 0.0);
  }
}

@compute @workgroup_size(64)
fn rigid_cov(
  @builtin(global_invocation_id) gid: vec3<u32>,
  @builtin(local_invocation_id) lid: vec3<u32>,
  @builtin(workgroup_id) wid: vec3<u32>
) {
  let i = gid.x;
  let l = lid.x;
  if (l == 0u) {
    var sr = vec3<f32>(0.0);
    var st = vec3<f32>(0.0);
    for (var w = 0u; w < params.n_stat_wg; w = w + 1u) {
      sr = sr + rigid_partials[w * 2u].xyz;
      st = st + rigid_partials[w * 2u + 1u].xyz;
    }
    let inv_n = 1.0 / f32(params.n_verts);
    sm_cref = sr * inv_n;
    sm_ctar = st * inv_n;
  }
  workgroupBarrier();

  if (i < params.n_verts) {
    let a = x_ref[i].xyz - sm_cref;
    let b = (x_cand[i].xyz + dir_or_disp[i].xyz) - sm_ctar;
    sm_a[l] = a.x * b; // row 0 of S = sum a b^T
    sm_b[l] = a.y * b; // row 1
    sm_c[l] = a.z * b; // row 2
  } else {
    sm_a[l] = vec3<f32>(0.0);
    sm_b[l] = vec3<f32>(0.0);
    sm_c[l] = vec3<f32>(0.0);
  }
  workgroupBarrier();
  for (var s = 32u; s > 0u; s = s >> 1u) {
    if (l < s) {
      sm_a[l] = sm_a[l] + sm_a[l + s];
      sm_b[l] = sm_b[l] + sm_b[l + s];
      sm_c[l] = sm_c[l] + sm_c[l + s];
    }
    workgroupBarrier();
  }
  if (l == 0u) {
    let base = params.n_stat_wg * 2u + wid.x * 3u;
    rigid_partials[base] = vec4<f32>(sm_a[0], 0.0);
    rigid_partials[base + 1u] = vec4<f32>(sm_b[0], 0.0);
    rigid_partials[base + 2u] = vec4<f32>(sm_c[0], 0.0);
  }
}

// Single-workgroup Horn 4x4 Jacobi eigensolve (eliminates 47x redundant solve)
@compute @workgroup_size(64)
fn rigid_solve(@builtin(local_invocation_id) lid: vec3<u32>) {
  if (lid.x != 0u) { return; }
  var ok = 0.0;
  var cref = vec3<f32>(0.0);
  var ctar = vec3<f32>(0.0);
  var r0 = vec3<f32>(1.0, 0.0, 0.0);
  var r1 = vec3<f32>(0.0, 1.0, 0.0);
  var r2 = vec3<f32>(0.0, 0.0, 1.0);
  if (pair_counts[5] == 0u) {
    var sr = vec3<f32>(0.0);
    var st = vec3<f32>(0.0);
    for (var w = 0u; w < params.n_stat_wg; w = w + 1u) {
      sr = sr + rigid_partials[w * 2u].xyz;
      st = st + rigid_partials[w * 2u + 1u].xyz;
    }
    let inv_n = 1.0 / f32(params.n_verts);
    cref = sr * inv_n;
    ctar = st * inv_n;

    var s0 = vec3<f32>(0.0);
    var s1 = vec3<f32>(0.0);
    var s2 = vec3<f32>(0.0);
    let cov_base = params.n_stat_wg * 2u;
    for (var w = 0u; w < params.n_stat_wg; w = w + 1u) {
      s0 = s0 + rigid_partials[cov_base + w * 3u].xyz;
      s1 = s1 + rigid_partials[cov_base + w * 3u + 1u].xyz;
      s2 = s2 + rigid_partials[cov_base + w * 3u + 2u].xyz;
    }

    // Horn 1987 4x4 symmetric Davenport K-matrix (verified to 8.9e-16)
    var A = array<array<f32, 4>, 4>(
      array<f32, 4>( s0.x + s1.y + s2.z, s1.z - s2.y,        s2.x - s0.z,        s0.y - s1.x),
      array<f32, 4>( s1.z - s2.y,        s0.x - s1.y - s2.z, s0.y + s1.x,        s2.x + s0.z),
      array<f32, 4>( s2.x - s0.z,        s0.y + s1.x,       -s0.x + s1.y - s2.z, s1.z + s2.y),
      array<f32, 4>( s0.y - s1.x,        s2.x + s0.z,        s1.z + s2.y,       -s0.x - s1.y + s2.z)
    );
    var V = array<array<f32, 4>, 4>(
      array<f32, 4>(1.0, 0.0, 0.0, 0.0),
      array<f32, 4>(0.0, 1.0, 0.0, 0.0),
      array<f32, 4>(0.0, 0.0, 1.0, 0.0),
      array<f32, 4>(0.0, 0.0, 0.0, 1.0)
    );
    for (var sweep = 0u; sweep < 16u; sweep = sweep + 1u) {
      for (var p = 0u; p < 3u; p = p + 1u) {
        for (var q = p + 1u; q < 4u; q = q + 1u) {
          let apq = A[p][q];
          if (abs(apq) > 1.0e-12) {
            let tau = (A[q][q] - A[p][p]) / (2.0 * apq);
            let t = select(-1.0 / (-tau + sqrt(1.0 + tau * tau)), 1.0 / (tau + sqrt(1.0 + tau * tau)), tau >= 0.0);
            let c = 1.0 / sqrt(1.0 + t * t);
            let s = t * c;
            let app = A[p][p];
            let aqq = A[q][q];
            A[p][p] = app - t * apq;
            A[q][q] = aqq + t * apq;
            A[p][q] = 0.0;
            A[q][p] = 0.0;
            for (var r = 0u; r < 4u; r = r + 1u) {
              if (r != p && r != q) {
                let arp = A[r][p];
                let arq = A[r][q];
                A[r][p] = c * arp - s * arq;
                A[p][r] = A[r][p];
                A[r][q] = s * arp + c * arq;
                A[q][r] = A[r][q];
              }
              let vrp = V[r][p];
              let vrq = V[r][q];
              V[r][p] = c * vrp - s * vrq;
              V[r][q] = s * vrp + c * vrq;
            }
          }
        }
      }
    }
    var best = 0u;
    var best_v = A[0][0];
    for (var k = 1u; k < 4u; k = k + 1u) {
      if (A[k][k] > best_v) { best_v = A[k][k]; best = k; }
    }
    var qv = vec4<f32>(V[0][best], V[1][best], V[2][best], V[3][best]);
    let qn = length(qv);
    if (qn > 1.0e-6) {
      qv = qv / qn;
      let qw = qv.x; let qx = qv.y; let qy = qv.z; let qz = qv.w;
      let mr0 = vec3<f32>(1.0 - 2.0 * (qy * qy + qz * qz), 2.0 * (qx * qy - qw * qz), 2.0 * (qx * qz + qw * qy));
      let mr1 = vec3<f32>(2.0 * (qx * qy + qw * qz), 1.0 - 2.0 * (qx * qx + qz * qz), 2.0 * (qy * qz - qw * qx));
      let mr2 = vec3<f32>(2.0 * (qx * qz - qw * qy), 2.0 * (qy * qz + qw * qx), 1.0 - 2.0 * (qx * qx + qy * qy));
      let e00 = abs(dot(mr0, mr0) - 1.0); let e11 = abs(dot(mr1, mr1) - 1.0); let e22 = abs(dot(mr2, mr2) - 1.0);
      let e01 = abs(dot(mr0, mr1));       let e02 = abs(dot(mr0, mr2));       let e12 = abs(dot(mr1, mr2));
      let ortho_err = max(max(e00, max(e11, e22)), max(e01, max(e02, e12)));
      let det_r = dot(mr0, cross(mr1, mr2));
      if (ortho_err <= 1.0e-5 && det_r > 0.99) {
        r0 = mr0; r1 = mr1; r2 = mr2;
        ok = 1.0;
      }
    }
  }
  rigid_partials[0] = vec4<f32>(cref, ok);
  rigid_partials[1] = vec4<f32>(ctar, 0.0);
  rigid_partials[2] = vec4<f32>(r0, 0.0);
  rigid_partials[3] = vec4<f32>(r1, 0.0);
  rigid_partials[4] = vec4<f32>(r2, 0.0);
}

// Room-plane guard for rigid pre-move (H2): skips rigid pre-move on any substep where it would cross a plane
@compute @workgroup_size(64)
fn rigid_plane_check(
  @builtin(global_invocation_id) gid: vec3<u32>,
  @builtin(local_invocation_id) lid: vec3<u32>,
  @builtin(workgroup_id) wid: vec3<u32>
) {
  let i = gid.x;
  let l = lid.x;
  var viol = 0u;
  let has_pusher = (params.pusher.y * params.pusher.y + params.pusher.z * params.pusher.z) > 0.5;
  let has_barrier = (params.barrier.y > params.barrier.x) && (params.barrier.w > params.barrier.z);
  if ((params.enable_room != 0u || has_pusher || has_barrier) && rigid_partials[0].w > 0.5 && i < params.n_verts) {
    let cref = rigid_partials[0].xyz;
    let ctar = rigid_partials[1].xyz;
    let r0 = rigid_partials[2].xyz;
    let r1 = rigid_partials[3].xyz;
    let r2 = rigid_partials[4].xyz;
    let xc_old = x_cand[i].xyz;
    let ac = xc_old - cref;
    let xc_new = vec3<f32>(dot(r0, ac), dot(r1, ac), dot(r2, ac)) + ctar;
    let xw = xc_new + params.frame_offset_next.xyz;
    let margin = 1.0e-5;
    if (params.enable_room != 0u) {
      if (xw.y < params.floor_y + margin) { viol = 1u; }
      if (params.ceil_y > params.floor_y && xw.y > params.ceil_y - margin) { viol = 1u; }
      if (params.room_hx > 0.0 && abs(xw.x) > params.room_hx - margin) { viol = 1u; }
      if (params.room_hz > 0.0 && abs(xw.z) > params.room_hz - margin) { viol = 1u; }
      if (params.plate.w > 0.0 && xw.y > params.plate.y - margin) { viol = 1u; }
    }
    if (has_pusher && (xw.x * params.pusher.y + xw.y * params.pusher.z) < params.pusher.x + margin) {
      viol = 1u;
    }
    if (has_barrier && xw.x > params.barrier.x - margin && xw.x < params.barrier.y + margin &&
        xw.y > params.barrier.z - margin && xw.y < params.barrier.w + margin) {
      viol = 1u;
    }
  }
  sm_viol[l] = viol;
  workgroupBarrier();
  for (var s = 32u; s > 0u; s = s >> 1u) {
    if (l < s) { sm_viol[l] = sm_viol[l] | sm_viol[l + s]; }
    workgroupBarrier();
  }
  if (l == 0u) {
    rigid_partials[5u + wid.x] = vec4<f32>(f32(sm_viol[0]), 0.0, 0.0, 0.0);
  }
}

@compute @workgroup_size(64)
fn rigid_apply(
  @builtin(global_invocation_id) gid: vec3<u32>,
  @builtin(local_invocation_id) lid: vec3<u32>
) {
  let i = gid.x;
  let l = lid.x;
  if (l == 0u) {
    var ok = rigid_partials[0].w > 0.5;
    if (ok && (params.enable_room != 0u || (params.pusher.y * params.pusher.y + params.pusher.z * params.pusher.z) > 0.5 || (params.barrier.y > params.barrier.x && params.barrier.w > params.barrier.z))) {
      for (var w = 0u; w < params.n_stat_wg; w = w + 1u) {
        if (rigid_partials[5u + w].x > 0.5) {
          ok = false;
          break;
        }
      }
    }
    sm_ok = select(0u, 1u, ok);
    if (ok) {
      sm_cref = rigid_partials[0].xyz;
      sm_ctar = rigid_partials[1].xyz;
      sm_r0 = rigid_partials[2].xyz;
      sm_r1 = rigid_partials[3].xyz;
      sm_r2 = rigid_partials[4].xyz;
    }
  }
  workgroupBarrier();

  if (sm_ok != 0u && i < params.n_verts) {
    let r0 = sm_r0; let r1 = sm_r1; let r2 = sm_r2;
    let cref = sm_cref; let ctar = sm_ctar;
    let xr4 = x_ref[i];
    let xc_old = x_cand[i].xyz;
    let p_orig = xc_old + dir_or_disp[i].xyz;
    let ar = xr4.xyz - cref;
    let ac = xc_old - cref;
    let xr_new = vec3<f32>(dot(r0, ar), dot(r1, ar), dot(r2, ar)) + ctar;
    let xc_new = vec3<f32>(dot(r0, ac), dot(r1, ac), dot(r2, ac)) + ctar;
    let d_new = p_orig - xc_new;
    x_ref[i] = vec4<f32>(xr_new, xr4.w);
    x_cand[i] = vec4<f32>(xc_new, length(d_new));
    dir_or_disp[i] = vec4<f32>(d_new, 0.0);
  }
}
`;

export const SHADER_RANGE_MEASURES = /* wgsl */ `
${COMMON_MATH}
${SIM_PARAMS_STRUCT}

@group(0) @binding(0) var<uniform> params: SimParams;
@group(0) @binding(1) var<storage, read> x0: array<vec4<f32>>;
@group(0) @binding(2) var<storage, read> tets: array<vec4<u32>>;
@group(0) @binding(3) var<storage, read> tet_rest: array<vec4<f32>>;
@group(0) @binding(4) var<storage, read> tet_part: array<u32>;
@group(0) @binding(5) var<storage, read_write> partials: array<vec4<f32>>;

var<workgroup> sm_a: array<vec4<f32>, 64>;
var<workgroup> sm_b: array<vec4<f32>, 64>;

@compute @workgroup_size(64)
fn range_part_energy(
  @builtin(global_invocation_id) gid: vec3<u32>,
  @builtin(local_invocation_id) lid: vec3<u32>,
  @builtin(workgroup_id) wid: vec3<u32>
) {
  let t = gid.x;
  let l = lid.x;
  var e0 = vec4<f32>(0.0);
  var e1 = vec4<f32>(0.0);
  if (t < params.n_tets) {
    let idx = tets[t];
    let xi = x0[idx.x].xyz;
    let d0 = x0[idx.y].xyz - xi;
    let d1 = x0[idx.z].xyz - xi;
    let d2 = x0[idx.w].xyz - xi;

    let base = t * 3u;
    let r0 = tet_rest[base];
    let r1 = tet_rest[base + 1u];
    let r2 = tet_rest[base + 2u];
    let vol = r0.w;

    let f0 = d0 * r0.x + d1 * r1.x + d2 * r2.x;
    let f1 = d0 * r0.y + d1 * r1.y + d2 * r2.y;
    let f2 = d0 * r0.z + d1 * r1.z + d2 * r2.z;
    let c0 = cross(f1, f2);

    let mu = params.mu;
    let lam = params.lam;
    let stretch = dot(f0, c0) - 1.0 - mu / lam;
    let ic = dot(f0, f0) + dot(f1, f1) + dot(f2, f2);
    let psi = max(0.0, 0.5 * mu * (ic - 3.0) + 0.5 * lam * stretch * stretch - 0.5 * mu * mu / lam);
    let e = vol * psi;
    let p = tet_part[t];
    if (p == 0u) { e0.x = e; }
    else if (p == 1u) { e0.y = e; }
    else if (p == 2u) { e0.z = e; }
    else if (p == 3u) { e0.w = e; }
    else if (p == 4u) { e1.x = e; }
    else if (p == 5u) { e1.y = e; }
    else if (p == 6u) { e1.z = e; }
    e1.w = e;
  }
  sm_a[l] = e0;
  sm_b[l] = e1;
  workgroupBarrier();
  for (var s = 32u; s > 0u; s = s >> 1u) {
    if (l < s) {
      sm_a[l] = sm_a[l] + sm_a[l + s];
      sm_b[l] = sm_b[l] + sm_b[l + s];
    }
    workgroupBarrier();
  }
  if (l == 0u) {
    let o = 4u + wid.x * 2u;
    partials[o] = sm_a[0];
    partials[o + 1u] = sm_b[0];
  }
}

@compute @workgroup_size(64)
fn range_contact_forces(
  @builtin(global_invocation_id) gid: vec3<u32>,
  @builtin(local_invocation_id) lid: vec3<u32>,
  @builtin(workgroup_id) wid: vec3<u32>
) {
  let i = gid.x;
  let l = lid.x;
  var fa = vec4<f32>(0.0); // (barrier_fx, barrier_fy, barrier_fn, barrier_contacts)
  var fb = vec4<f32>(0.0); // (pusher_fn, wall_right_fn, floor_fn, pusher_contacts)
  if (i < params.n_verts) {
    let xw = x0[i].xyz + params.frame_offset_next.xyz;
    let has_barrier = (params.barrier.y > params.barrier.x) && (params.barrier.w > params.barrier.z);
    if (has_barrier) {
      let bc = barrier_box_contact(xw, params.barrier);
      let load_b = contact_potential_load(bc.z, params.body_radius, params.body_k);
      if (load_b > 0.0) {
        // Force applied BY Boop ONTO barrier = -load_b * bn
        fa.x = -load_b * bc.x;
        fa.y = -load_b * bc.y;
        fa.z = load_b;
        fa.w = 1.0;
      }
    }
    let has_pusher = (params.pusher.y * params.pusher.y + params.pusher.z * params.pusher.z) > 0.5;
    if (has_pusher) {
      let gap_p = xw.x * params.pusher.y + xw.y * params.pusher.z - params.pusher.x;
      let load_p = pusher_contact_load(gap_p, params.body_radius, params.body_k);
      if (load_p > 0.0) {
        fb.x = load_p;
        fb.w = 1.0;
      }
    }
    if (params.enable_room != 0u) {
      if (params.room_hx > 0.0) {
        fb.y = contact_potential_load(params.room_hx - xw.x, params.body_radius, params.body_k);
      }
      fb.z = contact_potential_load(xw.y - params.floor_y, params.body_radius, params.body_k);
    }
  }
  sm_a[l] = fa;
  sm_b[l] = fb;
  workgroupBarrier();
  for (var s = 32u; s > 0u; s = s >> 1u) {
    if (l < s) {
      sm_a[l] = sm_a[l] + sm_a[l + s];
      sm_b[l] = sm_b[l] + sm_b[l + s];
    }
    workgroupBarrier();
  }
  if (l == 0u) {
    let n_tet_wg = (params.n_tets + 63u) / 64u;
    let o = 4u + n_tet_wg * 2u + wid.x * 2u;
    partials[o] = sm_a[0];
    partials[o + 1u] = sm_b[0];
  }
}

@compute @workgroup_size(1)
fn range_reduce() {
  let n_tet_wg = (params.n_tets + 63u) / 64u;
  var e0 = vec4<f32>(0.0);
  var e1 = vec4<f32>(0.0);
  for (var w = 0u; w < n_tet_wg; w = w + 1u) {
    let o = 4u + w * 2u;
    e0 = e0 + partials[o];
    e1 = e1 + partials[o + 1u];
  }
  var fa = vec4<f32>(0.0);
  var fb = vec4<f32>(0.0);
  let f_base = 4u + n_tet_wg * 2u;
  for (var w = 0u; w < params.n_stat_wg; w = w + 1u) {
    let o = f_base + w * 2u;
    fa = fa + partials[o];
    fb = fb + partials[o + 1u];
  }
  partials[0] = e0;
  partials[1] = e1;
  partials[2] = fa;
  partials[3] = fb;
}
`;
