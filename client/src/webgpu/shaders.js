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
 * RESEARCH STATE: this port is not the game's solver yet. It is not checked against the GPU game
 * path, it has no co-moving frame, and its pair buffers can overflow. See docs/worklog/neon-webgpu.md.
 *
 * Design invariants:
 * - Every shader uses <= 8 storage buffer bindings (universal WebGPU spec minimum).
 * - Every shader uses <= 16,384 bytes of workgroup storage (universal WebGPU spec minimum).
 * - Zero 64-bit atomics; deterministic reductions for both tet-gradient gather and NN global mean pool.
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
`;

// Packed Uniform struct (11 vec4 = 176 bytes)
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

@compute @workgroup_size(64)
fn prepare_substep(@builtin(global_invocation_id) gid: vec3<u32>) {
  let i = gid.x;
  if (i >= params.n_verts) { return; }
  let p0 = x0[i];
  let v0 = vel[i].xyz;
  let m = inertial[i].w;
  var in_pos = p0.xyz + (params.dt * params.damping) * v0;
  if (p0.w != 0.0) {
    in_pos = p0.xyz;
  }
  inertial[i] = vec4<f32>(in_pos, m);

  var pred_pos = in_pos;
  if (params.predictor_gravity != 0u && p0.w == 0.0) {
    pred_pos.y = pred_pos.y - params.gravity * params.dt * params.dt;
  }
  if (params.enable_dat != 0u) {
    x_cand[i] = vec4<f32>(p0.xyz, 0.0);
    dir_or_disp[i] = vec4<f32>(pred_pos - p0.xyz, 0.0);
  } else {
    x_cand[i] = vec4<f32>(pred_pos, 0.0);
  }
}

@compute @workgroup_size(64)
fn finish_substep(@builtin(global_invocation_id) gid: vec3<u32>) {
  let i = gid.x;
  if (i >= params.n_verts) { return; }
  let p0 = x0[i];
  let xc = x_cand[i].xyz;
  vel[i] = vec4<f32>((xc - p0.xyz) / params.dt, 0.0);
  x0[i] = vec4<f32>(xc, p0.w);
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

    if (params.enable_room != 0u) {
      let zero = vec3<f32>(0.0);
      g = add_plane_contact(g, xi, p0.xyz, vec3<f32>(0.0, params.floor_y, 0.0), vec3<f32>(0.0, 1.0, 0.0), zero);
      if (params.ceil_y > params.floor_y) {
        g = add_plane_contact(g, xi, p0.xyz, vec3<f32>(0.0, params.ceil_y, 0.0), vec3<f32>(0.0, -1.0, 0.0), zero);
      }
      if (params.room_hx > 0.0) {
        g = add_plane_contact(g, xi, p0.xyz, vec3<f32>(-params.room_hx, 0.0, 0.0), vec3<f32>(1.0, 0.0, 0.0), zero);
        g = add_plane_contact(g, xi, p0.xyz, vec3<f32>( params.room_hx, 0.0, 0.0), vec3<f32>(-1.0, 0.0, 0.0), zero);
      }
      if (params.room_hz > 0.0) {
        g = add_plane_contact(g, xi, p0.xyz, vec3<f32>(0.0, 0.0, -params.room_hz), vec3<f32>(0.0, 0.0, 1.0), zero);
        g = add_plane_contact(g, xi, p0.xyz, vec3<f32>(0.0, 0.0,  params.room_hz), vec3<f32>(0.0, 0.0, -1.0), zero);
      }
      if (params.plate.w > 0.0) {
        g = add_plane_contact(
          g, xi, p0.xyz,
          vec3<f32>(0.0, params.plate.y, 0.0),
          vec3<f32>(0.0, -1.0, 0.0),
          vec3<f32>(0.0, params.plate.z, 0.0)
        );
      }
    }

    if (params.enable_self_contact != 0u) {
      let cbase = i * 3u;
      let cg = vec3<f32>(
        bitcast<f32>(contact_grad[cbase]),
        bitcast<f32>(contact_grad[cbase + 1u]),
        bitcast<f32>(contact_grad[cbase + 2u])
      );
      g = g + cg;
      contact_grad[cbase] = 0u;
      contact_grad[cbase + 1u] = 0u;
      contact_grad[cbase + 2u] = 0u;
    }

    if (params.grab_target.w > 0.0) {
      let d_anc = p0.xyz - params.grab_anchor.xyz;
      let w_grab = exp(-dot(d_anc, d_anc) * params.grab_anchor.w);
      if (w_grab > 1.0e-3) {
        g = g + (params.grab_target.w * w_grab) * (xi - params.grab_target.xyz);
      }
    }

    let pinned = p0.w != 0.0;
    if (pinned) {
      g = vec3<f32>(0.0);
    } else {
      is_free = 1.0;
    }
    out_grad[i] = vec4<f32>(g, p0.w);
  }

  let local_peak = max(abs(g.x), max(abs(g.y), abs(g.z)));
  sm_peak[l] = local_peak;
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

// Helper code generator for 12-channel register-blocked matmul (loads act_tile[k4] ONCE for all 12 rows!).
// When useF16=true, uses native vec4<f16> FMA accumulation (2x ALU throughput on Metal-3 / modern GPUs)
// and widens the 4-lane sum to f32 once per row.
function genMatmul12(tileName, wOffExpr, rowStrideV4, kCountV4, initExprs, useF16 = false) {
  if (useF16) {
    return /* wgsl */ `
    var p0 = vec4<f16>(0.0h); var p1 = vec4<f16>(0.0h); var p2 = vec4<f16>(0.0h); var p3 = vec4<f16>(0.0h);
    var p4 = vec4<f16>(0.0h); var p5 = vec4<f16>(0.0h); var p6 = vec4<f16>(0.0h); var p7 = vec4<f16>(0.0h);
    var p8 = vec4<f16>(0.0h); var p9 = vec4<f16>(0.0h); var p10 = vec4<f16>(0.0h); var p11 = vec4<f16>(0.0h);
    let r0 = ${wOffExpr} + (c0 + 0u) * ${rowStrideV4}u;
    let r1 = ${wOffExpr} + (c0 + 1u) * ${rowStrideV4}u;
    let r2 = ${wOffExpr} + (c0 + 2u) * ${rowStrideV4}u;
    let r3 = ${wOffExpr} + (c0 + 3u) * ${rowStrideV4}u;
    let r4 = ${wOffExpr} + (c0 + 4u) * ${rowStrideV4}u;
    let r5 = ${wOffExpr} + (c0 + 5u) * ${rowStrideV4}u;
    let r6 = ${wOffExpr} + (c0 + 6u) * ${rowStrideV4}u;
    let r7 = ${wOffExpr} + (c0 + 7u) * ${rowStrideV4}u;
    let r8 = ${wOffExpr} + (c0 + 8u) * ${rowStrideV4}u;
    let r9 = ${wOffExpr} + (c0 + 9u) * ${rowStrideV4}u;
    let r10 = ${wOffExpr} + (c0 + 10u) * ${rowStrideV4}u;
    let r11 = ${wOffExpr} + (c0 + 11u) * ${rowStrideV4}u;
    for (var k4 = 0u; k4 < ${kCountV4}u; k4 = k4 + 1u) {
      let xv = ${tileName}[x_row_base + k4];
      p0  = fma(xv, W[r0  + k4], p0);
      p1  = fma(xv, W[r1  + k4], p1);
      p2  = fma(xv, W[r2  + k4], p2);
      p3  = fma(xv, W[r3  + k4], p3);
      p4  = fma(xv, W[r4  + k4], p4);
      p5  = fma(xv, W[r5  + k4], p5);
      p6  = fma(xv, W[r6  + k4], p6);
      p7  = fma(xv, W[r7  + k4], p7);
      p8  = fma(xv, W[r8  + k4], p8);
      p9  = fma(xv, W[r9  + k4], p9);
      p10 = fma(xv, W[r10 + k4], p10);
      p11 = fma(xv, W[r11 + k4], p11);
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
    let r0 = ${wOffExpr} + (c0 + 0u) * ${rowStrideV4}u;
    let r1 = ${wOffExpr} + (c0 + 1u) * ${rowStrideV4}u;
    let r2 = ${wOffExpr} + (c0 + 2u) * ${rowStrideV4}u;
    let r3 = ${wOffExpr} + (c0 + 3u) * ${rowStrideV4}u;
    let r4 = ${wOffExpr} + (c0 + 4u) * ${rowStrideV4}u;
    let r5 = ${wOffExpr} + (c0 + 5u) * ${rowStrideV4}u;
    let r6 = ${wOffExpr} + (c0 + 6u) * ${rowStrideV4}u;
    let r7 = ${wOffExpr} + (c0 + 7u) * ${rowStrideV4}u;
    let r8 = ${wOffExpr} + (c0 + 8u) * ${rowStrideV4}u;
    let r9 = ${wOffExpr} + (c0 + 9u) * ${rowStrideV4}u;
    let r10 = ${wOffExpr} + (c0 + 10u) * ${rowStrideV4}u;
    let r11 = ${wOffExpr} + (c0 + 11u) * ${rowStrideV4}u;
    for (var k4 = 0u; k4 < ${kCountV4}u; k4 = k4 + 1u) {
      let xv = vec4<f32>(${tileName}[x_row_base + k4]);
      a0  = a0  + dot(xv, ldW(r0  + k4));
      a1  = a1  + dot(xv, ldW(r1  + k4));
      a2  = a2  + dot(xv, ldW(r2  + k4));
      a3  = a3  + dot(xv, ldW(r3  + k4));
      a4  = a4  + dot(xv, ldW(r4  + k4));
      a5  = a5  + dot(xv, ldW(r5  + k4));
      a6  = a6  + dot(xv, ldW(r6  + k4));
      a7  = a7  + dot(xv, ldW(r7  + k4));
      a8  = a8  + dot(xv, ldW(r8  + k4));
      a9  = a9  + dot(xv, ldW(r9  + k4));
      a10 = a10 + dot(xv, ldW(r10 + k4));
      a11 = a11 + dot(xv, ldW(r11 + k4));
    }
  `;
}

export function makeNnEncodeShader(useF16 = false) {
  // FP16 uses BM=32 (workgroup_size(32, 8)) with vec4<f16> tiles = 8.4 KB shared mem!
  // FP32 uses BM=16 (workgroup_size(16, 8)) with vec4<f32> tiles = 7.4 KB shared mem!
  const BM = useF16 ? 32 : 16;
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
var<workgroup> feat_tile: array<vec4<f32>, ${BM * 3}>;
var<workgroup> act_tile: array<${tileType}, ${BM * 24}>;
var<workgroup> ln_buf: array<f32, ${BM * 8}>;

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
    let fb = vx * 3u;
    feat_tile[fb] = f0;
    feat_tile[fb + 1u] = f1;
    feat_tile[fb + 2u] = f2;
  }
  workgroupBarrier();

  let fb = vx * 3u;
  let fv0 = feat_tile[fb];
  let fv1 = feat_tile[fb + 1u];
  let fv2 = feat_tile[fb + 2u];
  let c4_base = cy * 3u;
  let c0 = cy * 12u;
  let x_row_base = vx * 24u;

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
    act_tile[x_row_base + c4] = ${toTile("out4")};
  }
  workgroupBarrier();

  // Linear 2 (96 -> 96), 12x1 register-blocked
  let b2_0 = ldW(OFF_B2 + c4_base);
  let b2_1 = ldW(OFF_B2 + c4_base + 1u);
  let b2_2 = ldW(OFF_B2 + c4_base + 2u);
  {
    ${genMatmul12("act_tile", "OFF_W2", 24, 24, [
      "b2_0.x", "b2_0.y", "b2_0.z", "b2_0.w",
      "b2_1.x", "b2_1.y", "b2_1.z", "b2_1.w",
      "b2_2.x", "b2_2.y", "b2_2.z", "b2_2.w",
    ], useF16)}
    var h0_0 = vec4<f32>(a0, a1, a2, a3);
    var h0_1 = vec4<f32>(a4, a5, a6, a7);
    var h0_2 = vec4<f32>(a8, a9, a10, a11);
    if (valid) {
      let dst = v * 24u + c4_base;
      out_h0[dst]      = ${toTile("h0_0")};
      out_h0[dst + 1u] = ${toTile("h0_1")};
      out_h0[dst + 2u] = ${toTile("h0_2")};
    }

    // LayerNorm 1 (race-free: barrier before AND after reading ln_buf!)
    ln_buf[vx * 8u + cy] = (h0_0.x + h0_0.y + h0_0.z + h0_0.w)
                         + (h0_1.x + h0_1.y + h0_1.z + h0_1.w)
                         + (h0_2.x + h0_2.y + h0_2.z + h0_2.w);
    workgroupBarrier();
    var mean = 0.0;
    for (var g = 0u; g < 8u; g = g + 1u) { mean = mean + ln_buf[vx * 8u + g]; }
    mean = mean * (1.0 / 96.0);
    workgroupBarrier();

    h0_0 = h0_0 - vec4<f32>(mean);
    h0_1 = h0_1 - vec4<f32>(mean);
    h0_2 = h0_2 - vec4<f32>(mean);
    ln_buf[vx * 8u + cy] = dot(h0_0, h0_0) + dot(h0_1, h0_1) + dot(h0_2, h0_2);
    workgroupBarrier();
    var vari = 0.0;
    for (var g = 0u; g < 8u; g = g + 1u) { vari = vari + ln_buf[vx * 8u + g]; }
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

export function makeNnUpdateShader(useF16 = false) {
  // FP16: BM=32, vec4<f16> tiles = 6144 + 6144 + 1024 = 13,312 B (< 16 KB!)
  // FP32: BM=16, vec4<f32> tiles = 6144 + 6144 + 512  = 12,800 B (< 16 KB!)
  const BM = useF16 ? 32 : 16;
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

var<workgroup> act_tile: array<${tileType}, ${BM * 24}>;
var<workgroup> tmp_tile: array<${tileType}, ${BM * 24}>;
var<workgroup> ln_buf: array<f32, ${BM * 8}>;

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
  let x_row_base = vx * 24u;

  // 1. 1-ring neighbor mean gather (accumulated in f32)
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
  act_tile[x_row_base + c4_base]      = ${toTile("m0")};
  act_tile[x_row_base + c4_base + 1u] = ${toTile("m1")};
  act_tile[x_row_base + c4_base + 2u] = ${toTile("m2")};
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
    ], useF16)}
    r_reg0 = vec4<f32>(a0, a1, a2, a3);
    r_reg1 = vec4<f32>(a4, a5, a6, a7);
    r_reg2 = vec4<f32>(a8, a9, a10, a11);
  }
  workgroupBarrier();

  // 3. LayerNorm 2 (race-free) -> act_tile
  ln_buf[vx * 8u + cy] = (r_reg0.x + r_reg0.y + r_reg0.z + r_reg0.w)
                       + (r_reg1.x + r_reg1.y + r_reg1.z + r_reg1.w)
                       + (r_reg2.x + r_reg2.y + r_reg2.z + r_reg2.w);
  workgroupBarrier();
  var mean2 = 0.0;
  for (var g = 0u; g < 8u; g = g + 1u) { mean2 = mean2 + ln_buf[vx * 8u + g]; }
  mean2 = mean2 * (1.0 / 96.0);
  workgroupBarrier();

  let n2_0 = r_reg0 - vec4<f32>(mean2);
  let n2_1 = r_reg1 - vec4<f32>(mean2);
  let n2_2 = r_reg2 - vec4<f32>(mean2);
  ln_buf[vx * 8u + cy] = dot(n2_0, n2_0) + dot(n2_1, n2_1) + dot(n2_2, n2_2);
  workgroupBarrier();
  var var2 = 0.0;
  for (var g = 0u; g < 8u; g = g + 1u) { var2 = var2 + ln_buf[vx * 8u + g]; }
  let inv_std2 = inverseSqrt(var2 * (1.0 / 96.0) + LN_EPS);
  workgroupBarrier();

  act_tile[x_row_base + c4_base]      = ${toTile("n2_0 * inv_std2")};
  act_tile[x_row_base + c4_base + 1u] = ${toTile("n2_1 * inv_std2")};
  act_tile[x_row_base + c4_base + 2u] = ${toTile("n2_2 * inv_std2")};
  workgroupBarrier();

  // 4. MLP (96 -> 384 -> 96) with exact GELU in 4 chunks of 96, 12x1 register-blocked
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
      ], useF16)}
      tmp_tile[x_row_base + c4_base]      = ${toTile("vec4<f32>(gelu(a0), gelu(a1), gelu(a2), gelu(a3))")};
      tmp_tile[x_row_base + c4_base + 1u] = ${toTile("vec4<f32>(gelu(a4), gelu(a5), gelu(a6), gelu(a7))")};
      tmp_tile[x_row_base + c4_base + 2u] = ${toTile("vec4<f32>(gelu(a8), gelu(a9), gelu(a10), gelu(a11))")};
    }
    workgroupBarrier();

    {
      ${genMatmul12("tmp_tile", "(OFF_W4 + ch_c4_off)", 96, 24, [
        "0.0", "0.0", "0.0", "0.0",
        "0.0", "0.0", "0.0", "0.0",
        "0.0", "0.0", "0.0", "0.0",
      ], useF16)}
      h_acc0 = h_acc0 + vec4<f32>(a0, a1, a2, a3);
      h_acc1 = h_acc1 + vec4<f32>(a4, a5, a6, a7);
      h_acc2 = h_acc2 + vec4<f32>(a8, a9, a10, a11);
    }
    workgroupBarrier();
  }

  // 5. output_norm (race-free) -> act_tile
  ln_buf[vx * 8u + cy] = (h_acc0.x + h_acc0.y + h_acc0.z + h_acc0.w)
                       + (h_acc1.x + h_acc1.y + h_acc1.z + h_acc1.w)
                       + (h_acc2.x + h_acc2.y + h_acc2.z + h_acc2.w);
  workgroupBarrier();
  var mean_o = 0.0;
  for (var g = 0u; g < 8u; g = g + 1u) { mean_o = mean_o + ln_buf[vx * 8u + g]; }
  mean_o = mean_o * (1.0 / 96.0);
  workgroupBarrier();

  h_acc0 = h_acc0 - vec4<f32>(mean_o);
  h_acc1 = h_acc1 - vec4<f32>(mean_o);
  h_acc2 = h_acc2 - vec4<f32>(mean_o);
  ln_buf[vx * 8u + cy] = dot(h_acc0, h_acc0) + dot(h_acc1, h_acc1) + dot(h_acc2, h_acc2);
  workgroupBarrier();
  var var_o = 0.0;
  for (var g = 0u; g < 8u; g = g + 1u) { var_o = var_o + ln_buf[vx * 8u + g]; }
  let inv_std_o = inverseSqrt(var_o * (1.0 / 96.0) + LN_EPS);
  workgroupBarrier();

  let mask_f = select(0.0, 1.0, valid);
  let no0 = h_acc0 * inv_std_o;
  let no1 = h_acc1 * inv_std_o;
  let no2 = h_acc2 * inv_std_o;
  act_tile[x_row_base + c4_base]      = ${toTile("no0")};
  act_tile[x_row_base + c4_base + 1u] = ${toTile("no1")};
  act_tile[x_row_base + c4_base + 2u] = ${toTile("no2")};
  tmp_tile[x_row_base + c4_base]      = ${toTile("no0 * mask_f")};
  tmp_tile[x_row_base + c4_base + 1u] = ${toTile("no1 * mask_f")};
  tmp_tile[x_row_base + c4_base + 2u] = ${toTile("no2 * mask_f")};
  workgroupBarrier();

  // 6. Deterministic workgroup partial sum for global mean pool (zero atomics!)
  for (var stride = ${POOL_START_STRIDE}u; stride > 0u; stride = stride >> 1u) {
    if (vx < stride) {
      let a_off = vx * 24u + c4_base;
      let b_off = (vx + stride) * 24u + c4_base;
      tmp_tile[a_off]      = ${toTile("vec4<f32>(tmp_tile[a_off])      + vec4<f32>(tmp_tile[b_off])")};
      tmp_tile[a_off + 1u] = ${toTile("vec4<f32>(tmp_tile[a_off + 1u]) + vec4<f32>(tmp_tile[b_off + 1u])")};
      tmp_tile[a_off + 2u] = ${toTile("vec4<f32>(tmp_tile[a_off + 2u]) + vec4<f32>(tmp_tile[b_off + 2u])")};
    }
    workgroupBarrier();
  }
  if (vx == 0u) {
    let p_off = wid.x * 24u + c4_base;
    pool_partials[p_off]      = vec4<f32>(tmp_tile[c4_base]);
    pool_partials[p_off + 1u] = vec4<f32>(tmp_tile[c4_base + 1u]);
    pool_partials[p_off + 2u] = vec4<f32>(tmp_tile[c4_base + 2u]);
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
    ], useF16)}
    tmp_tile[x_row_base + c4_base]      = ${toTile("vec4<f32>(silu(a0), silu(a1), silu(a2), silu(a3))")};
    tmp_tile[x_row_base + c4_base + 1u] = ${toTile("vec4<f32>(silu(a4), silu(a5), silu(a6), silu(a7))")};
    tmp_tile[x_row_base + c4_base + 2u] = ${toTile("vec4<f32>(silu(a8), silu(a9), silu(a10), silu(a11))")};
  }
  workgroupBarrier();

  if (cy == 0u && valid) {
    let bd2 = ldW(OFF_BD2);
    var d0 = bd2.x; var d1 = bd2.y; var d2 = bd2.z;
    for (var k4 = 0u; k4 < 24u; k4 = k4 + 1u) {
      let xv = vec4<f32>(tmp_tile[x_row_base + k4]);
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
var<workgroup> s_hidden: array<vec4<f32>, 24>;
var<workgroup> shared_scale: vec3<f32>;

@compute @workgroup_size(64)
fn nn_finish(
  @builtin(global_invocation_id) gid: vec3<u32>,
  @builtin(local_invocation_id) lid: vec3<u32>,
  @builtin(workgroup_id) wid: vec3<u32>
) {
  let l = lid.x;

  if (l < 24u) {
    var acc = vec4<f32>(0.0);
    for (var w = 0u; w < params.n_pool_wg; w = w + 1u) {
      acc = acc + pool_partials[w * 24u + l];
    }
    pooled[l] = acc / f32(params.n_verts);
  }
  workgroupBarrier();

  if (l < 24u) {
    let c0 = l * 4u;
    let bs1 = W[OFF_BS1 + l];
    var out4 = vec4<f32>(0.0);
    for (var j = 0u; j < 4u; j = j + 1u) {
      let w_row = OFF_S1 + (c0 + j) * 24u;
      var acc = bs1[j];
      for (var k4 = 0u; k4 < 24u; k4 = k4 + 1u) {
        acc = acc + dot(pooled[k4], W[w_row + k4]);
      }
      out4[j] = silu(acc);
    }
    s_hidden[l] = out4;
  }
  workgroupBarrier();

  if (l == 0u) {
    let bs2 = W[OFF_BS2];
    var z = vec3<f32>(0.0);
    for (var j = 0u; j < 3u; j = j + 1u) {
      let w_row = OFF_S2 + j * 24u;
      var acc = bs2[j];
      for (var k4 = 0u; k4 < 24u; k4 = k4 + 1u) {
        acc = acc + dot(s_hidden[k4], W[w_row + k4]);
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
    shared_scale = exp(ls_new);
    if (wid.x == 0u) {
      stat_and_ls[params.n_stat_wg] = vec4<f32>(ls_new, 0.0);
    }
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
@group(0) @binding(5) var<storage, read_write> pairs_out: array<vec2<u32>>;
@group(0) @binding(6) var<storage, read_write> pair_counts: array<atomic<u32>>; // [0]=vt, [1]=ee, [2]=vt_ovf, [3]=ee_ovf, [4]=refreshes

var<workgroup> sm_spheres: array<vec4<f32>, 64>;
var<workgroup> sm_faces: array<vec3<u32>, 64>;
var<workgroup> sm_edges: array<vec2<u32>, 64>;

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

@compute @workgroup_size(64)
fn build_surf_spheres(@builtin(global_invocation_id) gid: vec3<u32>) {
  let idx = gid.x;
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
    face_spheres[idx] = vec4<f32>(center, r + 1.0e-5 * mag);
  }
  if (idx < params.n_surf_edges) {
    let e = get_edge(idx);
    let ea = x_ref[e.x].xyz;
    let eb = x_ref[e.y].xyz;
    let ec = 0.5 * (ea + eb);
    let er = 0.5 * length(eb - ea);
    let mag = max(1.0, max(max(abs(ea.x), max(abs(ea.y), abs(ea.z))), max(abs(eb.x), max(abs(eb.y), abs(eb.z)))));
    edge_spheres[idx] = vec4<f32>(ec, er + 1.0e-5 * mag);
  }
}

@compute @workgroup_size(64)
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
  }
  let rq = params.query_radius;
  let rq2 = rq * rq;

  for (var tile = 0u; tile < params.n_faces; tile = tile + 64u) {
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
      let count = min(64u, params.n_faces - tile);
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
                pairs_out[slot] = vec2<u32>(v, tile + k);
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

@compute @workgroup_size(64)
fn detect_ee_onepass(
  @builtin(global_invocation_id) gid: vec3<u32>,
  @builtin(local_invocation_id) lid: vec3<u32>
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
  let rq = params.query_radius;
  let rq2 = rq * rq;

  for (var tile = 0u; tile < params.n_surf_edges; tile = tile + 64u) {
    let e_load = tile + l;
    if (e_load < params.n_surf_edges) {
      sm_spheres[l] = edge_spheres[e_load];
      sm_edges[l] = get_edge(e_load);
    } else {
      sm_spheres[l] = vec4<f32>(1.0e20, 1.0e20, 1.0e20, -1.0);
      sm_edges[l] = vec2<u32>(0u);
    }
    workgroupBarrier();

    if (active_e && tile + 64u > ea_idx + 1u) {
      let count = min(64u, params.n_surf_edges - tile);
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
                pairs_out[params.max_pairs + slot] = vec2<u32>(ea_idx, eb_idx);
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
@group(0) @binding(3) var<storage, read> surf_topo: array<u32>;
@group(0) @binding(4) var<storage, read> pairs_in: array<vec2<u32>>;
@group(0) @binding(5) var<storage, read> pair_counts: array<u32>;
@group(0) @binding(6) var<storage, read_write> contact_grad: array<atomic<u32>>;

fn get_face(idx: u32) -> vec3<u32> {
  let b = idx * 3u;
  return vec3<u32>(surf_topo[b], surf_topo[b + 1u], surf_topo[b + 2u]);
}

fn get_edge(idx: u32) -> vec2<u32> {
  let b = params.n_faces * 3u + idx * 2u;
  return vec2<u32>(surf_topo[b], surf_topo[b + 1u]);
}

fn atomic_add_f32(idx: u32, val: f32) {
  if (val == 0.0) { return; }
  var old_u = atomicLoad(&contact_grad[idx]);
  loop {
    let new_u = bitcast<u32>(bitcast<f32>(old_u) + val);
    let res = atomicCompareExchangeWeak(&contact_grad[idx], old_u, new_u);
    if (res.exchanged) { break; }
    old_u = res.old_value;
  }
}

fn scatter_vec3(v: u32, f: vec3<f32>) {
  let b = v * 3u;
  atomic_add_f32(b, f.x);
  atomic_add_f32(b + 1u, f.y);
  atomic_add_f32(b + 2u, f.z);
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

@compute @workgroup_size(64)
fn self_contact_vt_grad(@builtin(global_invocation_id) gid: vec3<u32>) {
  let pair = gid.x;
  let cnt = min(pair_counts[0], params.max_pairs);
  if (pair >= cnt) { return; }
  let pr = pairs_in[pair];
  let v = pr.x;
  let f = get_face(pr.y);
  let p = x_cand[v].xyz;
  let a = x_cand[f.x].xyz;
  let b = x_cand[f.y].xyz;
  let c = x_cand[f.z].xyz;
  let lo = min(a, min(b, c));
  let hi = max(a, max(b, c));
  let gap = max(max(lo - p, p - hi), vec3<f32>(0.0));
  if (dot(gap, gap) >= params.self_radius * params.self_radius) { return; }
  let res = triangle_closest_point(a, b, c, p);
  apply_contact_pair(p - res.point, vec4<u32>(v, f.x, f.y, f.z), vec4<f32>(1.0, -res.bary.x, -res.bary.y, -res.bary.z));
}

@compute @workgroup_size(64)
fn self_contact_ee_grad(@builtin(global_invocation_id) gid: vec3<u32>) {
  let pair = gid.x;
  let cnt = min(pair_counts[1], params.max_pairs);
  if (pair >= cnt) { return; }
  let pr = pairs_in[params.max_pairs + pair];
  let ea = get_edge(pr.x);
  let eb = get_edge(pr.y);
  let a = x_cand[ea.x].xyz;
  let b = x_cand[ea.y].xyz;
  let c = x_cand[eb.x].xyz;
  let d = x_cand[eb.y].xyz;
  let lo0 = min(a, b);
  let hi0 = max(a, b);
  let lo1 = min(c, d);
  let hi1 = max(c, d);
  let gap = max(max(lo0 - hi1, lo1 - hi0), vec3<f32>(0.0));
  if (dot(gap, gap) >= params.self_radius * params.self_radius) { return; }
  let st = closest_point_edge_edge(a, b, c, d, 1.0e-5);
  let sep = (a + st.x * (b - a)) - (c + st.y * (d - c));
  apply_contact_pair(sep, vec4<u32>(ea.x, ea.y, eb.x, eb.y), vec4<f32>(1.0 - st.x, st.x, st.y - 1.0, -st.y));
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
@group(0) @binding(5) var<storage, read> surf_topo: array<u32>;
@group(0) @binding(6) var<storage, read> pairs_in: array<vec2<u32>>;
@group(0) @binding(7) var<storage, read_write> fractions_u32: array<atomic<u32>>;
@group(0) @binding(8) var<storage, read> pair_counts: array<u32>;

fn get_face(idx: u32) -> vec3<u32> {
  let b = idx * 3u;
  return vec3<u32>(surf_topo[b], surf_topo[b + 1u], surf_topo[b + 2u]);
}

fn get_edge(idx: u32) -> vec2<u32> {
  let b = params.n_faces * 3u + idx * 2u;
  return vec2<u32>(surf_topo[b], surf_topo[b + 1u]);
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
  if (i < params.n_verts) {
    atomicStore(&fractions_u32[i], bitcast<u32>(1.0));
  }
  if (i == 0u) {
    atomicStore(&fractions_u32[params.n_verts], 0u);
  }
}

@compute @workgroup_size(64)
fn dat_vt_truncate(@builtin(global_invocation_id) gid: vec3<u32>) {
  let pair = gid.x;
  let cnt = min(pair_counts[0], params.max_pairs);
  if (pair >= cnt) { return; }
  let pr = pairs_in[pair];
  let v = pr.x;
  let f = get_face(pr.y);
  let pv = x_cand[v].xyz;
  let p0 = x_cand[f.x].xyz;
  let p1 = x_cand[f.y].xyz;
  let p2 = x_cand[f.z].xyz;
  let dv = dir_or_disp[v].xyz;
  let dt0 = dir_or_disp[f.x].xyz;
  let dt1 = dir_or_disp[f.y].xyz;
  let dt2 = dir_or_disp[f.z].xyz;
  if (dot(dv, dv) == 0.0 && dot(dt0, dt0) == 0.0 && dot(dt1, dt1) == 0.0 && dot(dt2, dt2) == 0.0) {
    return;
  }
  let lo_f = min(p0, min(p1, p2));
  let hi_f = max(p0, max(p1, p2));
  let m_v = length(dv);
  let m_f = sqrt(max(dot(dt0, dt0), max(dot(dt1, dt1), dot(dt2, dt2))));
  let pad = (m_v + m_f) * 1.1 + 1.0e-4;
  if (pv.x + pad < lo_f.x || pv.x - pad > hi_f.x ||
      pv.y + pad < lo_f.y || pv.y - pad > hi_f.y ||
      pv.z + pad < lo_f.z || pv.z - pad > hi_f.z) {
    return;
  }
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
  clip_vertex(v, pv, dv, best.n, plane, params.dat_gamma, eps);
  clip_vertex(f.x, p0, dt0, -best.n, plane, params.dat_gamma, eps);
  clip_vertex(f.y, p1, dt1, -best.n, plane, params.dat_gamma, eps);
  clip_vertex(f.z, p2, dt2, -best.n, plane, params.dat_gamma, eps);
}

@compute @workgroup_size(64)
fn dat_ee_truncate(@builtin(global_invocation_id) gid: vec3<u32>) {
  let pair = gid.x;
  let cnt = min(pair_counts[1], params.max_pairs);
  if (pair >= cnt) { return; }
  let pr = pairs_in[params.max_pairs + pair];
  let ea = get_edge(pr.x);
  let eb = get_edge(pr.y);
  let pa0 = x_cand[ea.x].xyz;
  let pa1 = x_cand[ea.y].xyz;
  let pb0 = x_cand[eb.x].xyz;
  let pb1 = x_cand[eb.y].xyz;
  let da0 = dir_or_disp[ea.x].xyz;
  let da1 = dir_or_disp[ea.y].xyz;
  let db0 = dir_or_disp[eb.x].xyz;
  let db1 = dir_or_disp[eb.y].xyz;
  if (dot(da0, da0) == 0.0 && dot(da1, da1) == 0.0 && dot(db0, db0) == 0.0 && dot(db1, db1) == 0.0) {
    return;
  }
  let lo_a = min(pa0, pa1);
  let hi_a = max(pa0, pa1);
  let lo_b = min(pb0, pb1);
  let hi_b = max(pb0, pb1);
  let m_a = sqrt(max(dot(da0, da0), dot(da1, da1)));
  let m_b = sqrt(max(dot(db0, db0), dot(db1, db1)));
  let pad = (m_a + m_b) * 1.1 + 1.0e-4;
  if (hi_a.x + pad < lo_b.x || hi_b.x + pad < lo_a.x ||
      hi_a.y + pad < lo_b.y || hi_b.y + pad < lo_a.y ||
      hi_a.z + pad < lo_b.z || hi_b.z + pad < lo_a.z) {
    return;
  }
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
  clip_vertex(ea.x, pa0, da0, best.n, plane, params.dat_gamma, eps);
  clip_vertex(ea.y, pa1, da1, best.n, plane, params.dat_gamma, eps);
  clip_vertex(eb.x, pb0, db0, -best.n, plane, params.dat_gamma, eps);
  clip_vertex(eb.y, pb1, db1, -best.n, plane, params.dat_gamma, eps);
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
  let step = dir * budget;
  let pos = curr + step;
  x_cand[i] = vec4<f32>(pos, 0.0);
  last_upd[i] = vec4<f32>(step, 0.0);
  if (budget < 1.0 || length(pos - ref_p) >= params.dat_refresh_radius) {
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
  let step = dir * budget;
  let pos = curr + step;
  x_cand[i] = vec4<f32>(pos, 0.0);
  dir_or_disp[i] = vec4<f32>(disp - step, 0.0);
  if (budget < 1.0 || length(pos - ref_p) >= params.dat_refresh_radius) {
    atomicMax(&fractions_u32[params.n_verts], 1u);
  }
}
`;

// Dedicated helper shader that ONLY runs via direct dispatchWorkgroups() and updates
// the separate indirect_args buffer cleanly (zero Indirect|Storage conflict!).
export const SHADER_DAT_DISPATCH = /* wgsl */ `
${SIM_PARAMS_STRUCT}

@group(0) @binding(0) var<uniform> params: SimParams;
@group(0) @binding(1) var<storage, read> x_cand: array<vec4<f32>>;
@group(0) @binding(2) var<storage, read_write> x_ref: array<vec4<f32>>;
@group(0) @binding(3) var<storage, read> fractions_u32: array<u32>;
@group(0) @binding(4) var<storage, read_write> pair_counts: array<u32>;    // [0]=vt, [1]=ee, [2]=vt_ovf, [3]=ee_ovf, [4]=refreshes
@group(0) @binding(5) var<storage, read_write> indirect_args: array<u32>;  // [0..2]=pair_vt, [3..5]=pair_ee, [6..8]=det_vt, [9..11]=det_ee, [12..14]=det_spheres

@compute @workgroup_size(64)
fn dat_prepare_refresh(@builtin(global_invocation_id) gid: vec3<u32>) {
  let refresh = fractions_u32[params.n_verts];
  let i = gid.x;
  if (refresh != 0u && i < params.n_verts) {
    x_ref[i] = x_cand[i];
  }
  if (i == 0u) {
    if (refresh != 0u) {
      pair_counts[0] = 0u;
      pair_counts[1] = 0u;
      pair_counts[4] = pair_counts[4] + 1u;
      indirect_args[6] = (params.n_surf_verts + 63u) / 64u;
      indirect_args[7] = 1u;
      indirect_args[8] = 1u;
      indirect_args[9] = (params.n_surf_edges + 63u) / 64u;
      indirect_args[10] = 1u;
      indirect_args[11] = 1u;
      indirect_args[12] = (max(params.n_faces, params.n_surf_edges) + 63u) / 64u;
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
  let vt_n = min(pair_counts[0], params.max_pairs);
  let ee_n = min(pair_counts[1], params.max_pairs);
  indirect_args[0] = (vt_n + 63u) / 64u;
  indirect_args[1] = 1u;
  indirect_args[2] = 1u;
  indirect_args[3] = (ee_n + 63u) / 64u;
  indirect_args[4] = 1u;
  indirect_args[5] = 1u;
}
`;
