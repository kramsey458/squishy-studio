//! Body 2: Boop's skin and breath (server/body2.py calls these kernels through server/soft_core.py).
//!
//! Each kernel does the work of one block of NumPy lines in server/body2.py, with the same float32
//! operations in the same order. A sum adds its terms one by one, in the order of the index, as
//! `np.cumsum` does. The NumPy lines are the path when the core is not there.

use crate::sqrt32;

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
