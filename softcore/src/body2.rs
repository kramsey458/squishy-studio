//! Body 2: Boop's skin and breath (server/body2.py calls these kernels through server/soft_core.py).
//!
//! Each kernel does the work of one block of NumPy lines in server/body2.py, with the same float32
//! operations in the same order. A sum adds its terms one by one, in the order of the index, as
//! `np.cumsum` does. The NumPy lines are the path when the core is not there.

use crate::{sqrt32, sqrt64};

/// The volume of the closed skin and its gradient (server/body2.py `_vol_grad_numpy`):
///
/// ```text
/// p = pos[sid] - o                                   (S, 3), o: a point near the body
/// a, b, c = p[tri[:, 0]], p[tri[:, 1]], p[tri[:, 2]]
/// cross[3t + 0] = b x c; cross[3t + 1] = c x a; cross[3t + 2] = a x b; cross[3T] = 0
/// v6 = sum over t of a . (b x c)                     (six times the volume)
/// grad[i] = sum over k of cross[csr[i, k]]           (the gradient of v6 at skin vertex i)
/// den = sum over i of winv[i] * |grad[i]|^2
/// ```
///
/// `out[0] = v6`, `out[1] = den`. `cross` is a scratch block of 3 * (3T + 1) values.
#[no_mangle]
pub unsafe extern "C" fn vol_grad(
    pos: *const f32,
    sid: *const u32,
    n_s: u32,
    tri: *const u32,
    n_t: u32,
    csr: *const u32,
    maxval: u32,
    winv: *const f32,
    o: *const f32,
    cross: *mut f32,
    grad: *mut f32,
    out: *mut f32,
) {
    let (ox, oy, oz) = (*o, *o.add(1), *o.add(2));
    let n_t = n_t as usize;
    let mut v6 = 0.0f32;
    for t in 0..n_t {
        let ia = *sid.add(*tri.add(3 * t) as usize) as usize;
        let ib = *sid.add(*tri.add(3 * t + 1) as usize) as usize;
        let ic = *sid.add(*tri.add(3 * t + 2) as usize) as usize;
        let ax = *pos.add(3 * ia) - ox;
        let ay = *pos.add(3 * ia + 1) - oy;
        let az = *pos.add(3 * ia + 2) - oz;
        let bx = *pos.add(3 * ib) - ox;
        let by = *pos.add(3 * ib + 1) - oy;
        let bz = *pos.add(3 * ib + 2) - oz;
        let cx = *pos.add(3 * ic) - ox;
        let cy = *pos.add(3 * ic + 1) - oy;
        let cz = *pos.add(3 * ic + 2) - oz;
        let x0 = by * cz - bz * cy;
        let y0 = bz * cx - bx * cz;
        let z0 = bx * cy - by * cx;
        let q = cross.add(9 * t);
        *q = x0;
        *q.add(1) = y0;
        *q.add(2) = z0;
        *q.add(3) = cy * az - cz * ay;
        *q.add(4) = cz * ax - cx * az;
        *q.add(5) = cx * ay - cy * ax;
        *q.add(6) = ay * bz - az * by;
        *q.add(7) = az * bx - ax * bz;
        *q.add(8) = ax * by - ay * bx;
        v6 = v6 + ((ax * x0 + ay * y0) + az * z0);
    }
    let z = cross.add(9 * n_t);
    *z = 0.0;
    *z.add(1) = 0.0;
    *z.add(2) = 0.0;
    let mv = maxval as usize;
    let mut den = 0.0f32;
    for i in 0..n_s as usize {
        let mut gx = 0.0f32;
        let mut gy = 0.0f32;
        let mut gz = 0.0f32;
        for k in 0..mv {
            let j = *csr.add(i * mv + k) as usize;
            gx = gx + *cross.add(3 * j);
            gy = gy + *cross.add(3 * j + 1);
            gz = gz + *cross.add(3 * j + 2);
        }
        *grad.add(3 * i) = gx;
        *grad.add(3 * i + 1) = gy;
        *grad.add(3 * i + 2) = gz;
        den = den + *winv.add(i) * ((gx * gx + gy * gy) + gz * gz);
    }
    *out = v6;
    *out.add(1) = den;
}

/// One pass of the skin's edge constraints (server/body2.py `_edge_pass_numpy`), one edge after
/// the other in the given order. The edges of one colour share no vertex, so the NumPy lines do
/// one colour at a time with the same result:
///
/// ```text
/// d = p[b] - p[a]; l = |d|; c = l - rest
/// s = c / ((wa + wb) + (at_s if c > 0 else at_c)); f = s / l
/// p[a] += wa * (d * f); p[b] -= wb * (d * f)
/// ```
///
/// An edge with `alive[k] == 0` (when `alive` is not null) or with `l * l <= 1e-18` is skipped.
#[no_mangle]
pub unsafe extern "C" fn edge_pass(
    pos: *mut f32,
    sid: *const u32,
    edges: *const u32,
    rest: *const f32,
    winv: *const f32,
    n_e: u32,
    alive: *const u8,
    at_s: f32,
    at_c: f32,
) {
    for k in 0..n_e as usize {
        if !alive.is_null() && *alive.add(k) == 0 {
            continue;
        }
        let a = *edges.add(2 * k) as usize;
        let b = *edges.add(2 * k + 1) as usize;
        let ia = 3 * (*sid.add(a) as usize);
        let ib = 3 * (*sid.add(b) as usize);
        let dx = *pos.add(ib) - *pos.add(ia);
        let dy = *pos.add(ib + 1) - *pos.add(ia + 1);
        let dz = *pos.add(ib + 2) - *pos.add(ia + 2);
        let l2 = (dx * dx + dy * dy) + dz * dz;
        if !(l2 > 1e-18) {
            continue;
        }
        let l = sqrt32(l2);
        let c = l - *rest.add(k);
        let at = if c > 0.0 { at_s } else { at_c };
        let wa = *winv.add(a);
        let wb = *winv.add(b);
        let s = c / ((wa + wb) + at);
        let f = s / l;
        let cx = dx * f;
        let cy = dy * f;
        let cz = dz * f;
        *pos.add(ia) = *pos.add(ia) + wa * cx;
        *pos.add(ia + 1) = *pos.add(ia + 1) + wa * cy;
        *pos.add(ia + 2) = *pos.add(ia + 2) + wa * cz;
        *pos.add(ib) = *pos.add(ib) - wb * cx;
        *pos.add(ib + 1) = *pos.add(ib + 1) - wb * cy;
        *pos.add(ib + 2) = *pos.add(ib + 2) - wb * cz;
    }
}

/// One substep of the breath and the skin (server/body2.py `project`, steps 1 and 2, and the
/// velocity of step 3 without the waves), in one call:
///
/// ```text
/// p0 = pos[sid]
/// v6, den, grad = vol_grad(pos, winv_b)               (the kernel above)
/// if breathe and den > 0:
///     c = v6 - target; lam = -c / (den + soft)
///     step = grad * (winv_b * lam)                    (S, 3)
///     m2 = max over i of |step[i]|^2
///     if m2 > max_step^2 (float64): step *= f32(max_step / sqrt(m2))
///     pos[sid] = p0 + step
/// passes times: edge_pass(pos, winv_e)                (the kernel above)
/// d = (pos[sid] - p0) * inv_dt; with the breath: d -= step * keep
/// dv null: vel[sid] += d. Else dv = d (the caller adds the waves, then the velocity).
/// ```
///
/// `out = [v6, den, lam, c, 1 if the breath moved the skin else 0]`. `cross`, `p0` and `brs` are
/// scratch blocks of 3 * (3T + 1), 3S and 3S values. A max is NaN when a term is NaN, as `np.max`.
#[no_mangle]
pub unsafe extern "C" fn b2_project(
    pos: *mut f32,
    vel: *mut f32,
    sid: *const u32,
    n_s: u32,
    tri: *const u32,
    n_t: u32,
    csr: *const u32,
    maxval: u32,
    winv_b: *const f32,
    o: *const f32,
    cross: *mut f32,
    grad: *mut f32,
    p0: *mut f32,
    brs: *mut f32,
    edges: *const u32,
    rest: *const f32,
    winv_e: *const f32,
    n_e: u32,
    alive: *const u8,
    at_s: f32,
    at_c: f32,
    passes: u32,
    breathe: u32,
    target: f32,
    soft: f32,
    max_step: f64,
    inv_dt: f32,
    keep: f32,
    dv: *mut f32,
    out: *mut f32,
) {
    let ns = n_s as usize;
    for i in 0..ns {
        let v = 3 * (*sid.add(i) as usize);
        *p0.add(3 * i) = *pos.add(v);
        *p0.add(3 * i + 1) = *pos.add(v + 1);
        *p0.add(3 * i + 2) = *pos.add(v + 2);
    }
    let mut vg = [0.0f32; 2];
    vol_grad(pos, sid, n_s, tri, n_t, csr, maxval, winv_b, o, cross, grad, vg.as_mut_ptr());
    let (v6, den) = (vg[0], vg[1]);
    let mut lam = 0.0f32;
    let mut c = 0.0f32;
    let mut moved = false;
    if breathe != 0 && den > 0.0 {
        c = v6 - target;
        lam = -c / (den + soft);
        let mut m2 = 0.0f32;
        let mut nan = false;
        for i in 0..ns {
            let s = *winv_b.add(i) * lam;
            let sx = *grad.add(3 * i) * s;
            let sy = *grad.add(3 * i + 1) * s;
            let sz = *grad.add(3 * i + 2) * s;
            *brs.add(3 * i) = sx;
            *brs.add(3 * i + 1) = sy;
            *brs.add(3 * i + 2) = sz;
            let m = (sx * sx + sy * sy) + sz * sz;
            if m.is_nan() {
                nan = true;
            } else if m > m2 {
                m2 = m;
            }
        }
        let m2d = if nan { f64::NAN } else { m2 as f64 };
        if m2d > max_step * max_step {
            let k = (max_step / sqrt64(m2d)) as f32;
            for j in 0..3 * ns {
                *brs.add(j) = *brs.add(j) * k;
            }
        }
        for i in 0..ns {
            let v = 3 * (*sid.add(i) as usize);
            *pos.add(v) = *p0.add(3 * i) + *brs.add(3 * i);
            *pos.add(v + 1) = *p0.add(3 * i + 1) + *brs.add(3 * i + 1);
            *pos.add(v + 2) = *p0.add(3 * i + 2) + *brs.add(3 * i + 2);
        }
        moved = true;
    }
    for _ in 0..passes {
        edge_pass(pos, sid, edges, rest, winv_e, n_e, alive, at_s, at_c);
    }
    for i in 0..ns {
        let v = 3 * (*sid.add(i) as usize);
        for a in 0..3 {
            let mut d = (*pos.add(v + a) - *p0.add(3 * i + a)) * inv_dt;
            if moved {
                d = d - *brs.add(3 * i + a) * keep;
            }
            if dv.is_null() {
                *vel.add(v + a) = *vel.add(v + a) + d;
            } else {
                *dv.add(3 * i + a) = d;
            }
        }
    }
    *out = v6;
    *out.add(1) = den;
    *out.add(2) = lam;
    *out.add(3) = c;
    *out.add(4) = if moved { 1.0 } else { 0.0 };
}
