//! The compiled core of Boop's soft-body step (server/soft_core.py calls it).
//!
//! Each kernel does the work of one block of NumPy lines in server/toy_backend.py, with the same
//! float32 operations in the same order: in Pyodide (NumPy with no BLAS) the result is the same
//! to the last bit. A matrix product adds its terms one by one in the order of the inner index,
//! as NumPy's own loop does. A sparse product skips the zero terms only: adding a zero product
//! does not change a float32 sum.
//!
//! The kernels use no static data and no heap. The page gives the module Pyodide's own memory
//! and a stack in a block that Pyodide allocated (client/src/preview_worker.js). Each pointer is
//! the address of a NumPy array in that memory. The same source builds a native library for the
//! tests (scripts/build_softcore.py).
#![cfg_attr(target_arch = "wasm32", no_std)]

mod v4;
use v4::V4;

#[cfg(target_arch = "wasm32")]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    loop {}
}

#[inline(always)]
unsafe fn ld(p: *const f32, i: usize) -> f32 {
    *p.add(i)
}

#[inline(always)]
unsafe fn ldu(p: *const u32, i: usize) -> usize {
    *p.add(i) as usize
}

/// The shape sums of one step (toy_backend `_step_soft_body`, step 4):
///
/// ```text
/// x_ref = pos[ref_idx]; pos_rel = pos - x_ref          (only when use_rel)
/// centers = Wm_norm_T @ pos_rel (+ x_ref)               (n_c, 3)
/// a = pos_rel.T @ WQ_flat                               (3, n_q)
/// ```
///
/// `Wm_norm_T.T` and `WQ_flat` come as sparse rows, one row a vertex (`*_ptr`, `*_idx`,
/// `*_val`, the column order of NumPy's `nonzero`). `acc` is a scratch block of
/// `4 * (n_c + n_q)` floats.
#[no_mangle]
pub unsafe extern "C" fn shape_sums(
    pos: *const f32,
    n: u32,
    ref_idx: u32,
    use_rel: u32,
    c_ptr: *const u32,
    c_idx: *const u32,
    c_val: *const f32,
    n_c: u32,
    q_ptr: *const u32,
    q_idx: *const u32,
    q_val: *const f32,
    n_q: u32,
    acc: *mut f32,
    out_centers: *mut f32,
    out_a: *mut f32,
) {
    let n = n as usize;
    let n_c = n_c as usize;
    let n_q = n_q as usize;
    let acc_c = acc as *mut V4;
    let acc_q = acc.add(4 * n_c) as *mut V4;
    for k in 0..(n_c + n_q) {
        *acc_c.add(k) = V4::zero();
    }
    let r = 3 * ref_idx as usize;
    let rel = use_rel != 0;
    let (x0, x1, x2) = if rel { (ld(pos, r), ld(pos, r + 1), ld(pos, r + 2)) } else { (0.0, 0.0, 0.0) };
    for v in 0..n {
        let p = if rel {
            V4::new(ld(pos, 3 * v) - x0, ld(pos, 3 * v + 1) - x1, ld(pos, 3 * v + 2) - x2, 0.0)
        } else {
            V4::new(ld(pos, 3 * v), ld(pos, 3 * v + 1), ld(pos, 3 * v + 2), 0.0)
        };
        for k in ldu(c_ptr, v)..ldu(c_ptr, v + 1) {
            let a = acc_c.add(ldu(c_idx, k));
            *a = (*a).add(V4::splat(ld(c_val, k)).mul(p));
        }
        for k in ldu(q_ptr, v)..ldu(q_ptr, v + 1) {
            let a = acc_q.add(ldu(q_idx, k));
            *a = (*a).add(p.mul(V4::splat(ld(q_val, k))));
        }
    }
    for c in 0..n_c {
        let s = (*acc_c.add(c)).to_array();
        if rel {
            *out_centers.add(3 * c) = s[0] + x0;
            *out_centers.add(3 * c + 1) = s[1] + x1;
            *out_centers.add(3 * c + 2) = s[2] + x2;
        } else {
            *out_centers.add(3 * c) = s[0];
            *out_centers.add(3 * c + 1) = s[1];
            *out_centers.add(3 * c + 2) = s[2];
        }
    }
    for q in 0..n_q {
        let s = (*acc_q.add(q)).to_array();
        *out_a.add(q) = s[0];
        *out_a.add(n_q + q) = s[1];
        *out_a.add(2 * n_q + q) = s[2];
    }
}

/// `out = W @ rhs` (toy_backend step 4, the goal positions): `W` (n, k) as sparse rows, `rhs`
/// (k, 3). `rhs4` is a scratch block of `4 * k` floats.
#[no_mangle]
pub unsafe extern "C" fn goal_product(
    w_ptr: *const u32,
    w_idx: *const u32,
    w_val: *const f32,
    n: u32,
    rhs: *const f32,
    k: u32,
    rhs4: *mut f32,
    out: *mut f32,
) {
    let r4 = rhs4 as *mut V4;
    for i in 0..k as usize {
        *r4.add(i) = V4::new(ld(rhs, 3 * i), ld(rhs, 3 * i + 1), ld(rhs, 3 * i + 2), 0.0);
    }
    for v in 0..n as usize {
        let mut acc = V4::zero();
        for e in ldu(w_ptr, v)..ldu(w_ptr, v + 1) {
            acc = acc.add(V4::splat(ld(w_val, e)).mul(*r4.add(ldu(w_idx, e))));
        }
        let s = acc.to_array();
        *out.add(3 * v) = s[0];
        *out.add(3 * v + 1) = s[1];
        *out.add(3 * v + 2) = s[2];
    }
}

/// The shape error of one step (toy_backend step 6), in place in `goal`:
///
/// ```text
/// goal -= pos - [xs0, 0, 0]    (or goal -= pos)            -> err
/// err_max = max(err.max(), -err.min())                     (the return value)
/// if err_max > 0.055 and smooth_ok and (err_max > 0.12 or fast):
///     the 1-pass smoothing over the 4 neighbours (nbr, (n, 4))
/// err2 = e0*e0 + e1*e1 + e2*e2                             (when err2 is not null)
/// ```
///
/// `tmp` is a scratch block of `3 * n` floats.
#[no_mangle]
pub unsafe extern "C" fn err_smooth(
    goal: *mut f32,
    pos: *mut f32,
    n: u32,
    xs0: f32,
    has_shift: u32,
    nbr: *const u32,
    smooth_ok: u32,
    fast: u32,
    tmp: *mut f32,
    err2: *mut f32,
) -> f64 {
    let n = n as usize;
    let mut mx = f32::NEG_INFINITY;
    let mut mn = f32::INFINITY;
    let mut nan = false;
    for v in 0..n {
        for j in 0..3 {
            let i = 3 * v + j;
            let p = if has_shift != 0 && j == 0 { ld(pos, i) - xs0 } else { ld(pos, i) };
            let e = *goal.add(i) - p;
            *goal.add(i) = e;
            if e > mx {
                mx = e;
            }
            if e < mn {
                mn = e;
            }
            if e != e {
                nan = true;
            }
        }
    }
    // Python: max(float(err.max()), -float(err.min())); a NaN max wins as NumPy's max does.
    let err_max: f64 = if nan { f64::NAN } else if (-(mn as f64)) > (mx as f64) { -(mn as f64) } else { mx as f64 };
    if err_max > 0.055 && smooth_ok != 0 && (err_max > 0.12 || fast != 0) {
        for v in 0..n {
            let a = 4 * v;
            let (n0, n1, n2, n3) = (3 * ldu(nbr, a), 3 * ldu(nbr, a + 1), 3 * ldu(nbr, a + 2), 3 * ldu(nbr, a + 3));
            for j in 0..3 {
                let mut s = *goal.add(n0 + j);
                s = s + *goal.add(n1 + j);
                s = s + *goal.add(n2 + j);
                s = s + *goal.add(n3 + j);
                s = s * 0.25f32;
                *tmp.add(3 * v + j) = (*goal.add(3 * v + j) - s) * 0.18f32;
            }
        }
        for i in 0..3 * n {
            let d = *tmp.add(i);
            *pos.add(i) = *pos.add(i) + d;
            *goal.add(i) = *goal.add(i) - d;
        }
    }
    if !err2.is_null() {
        for v in 0..n {
            let (e0, e1, e2) = (*goal.add(3 * v), *goal.add(3 * v + 1), *goal.add(3 * v + 2));
            *err2.add(v) = e0 * e0 + e1 * e1 + e2 * e2;
        }
    }
    err_max
}

/// The elastic push of one step (toy_backend step 6), `vel += err * coef`:
///
/// ```text
/// mode 0: err *= c0; vel += err                         (the fast path, c0 = f32(k_base * dt))
/// mode 1: k = kb * (1 + hard * min(3.5, err2 * inv_r2))         (no hurt state)
/// mode 2: k = kb * (1 + hard * min(3.5, err2 * inv_r2)) * stiff (the hurt state)
///         if f64(max(k)) * dt2 > 0.16: coef = k * dt32 / (1 + max(0, k * dt2f - 0.14))
///         else:                        coef = k * dt32
/// ```
///
/// `kbuf` is a scratch block of `n` floats.
#[no_mangle]
pub unsafe extern "C" fn elastic(
    vel: *mut f32,
    err: *mut f32,
    err2: *const f32,
    stiff: *const f32,
    n: u32,
    mode: u32,
    c0: f32,
    kb: f32,
    hard: f32,
    inv_r2: f32,
    dt32: f32,
    dt2: f64,
    dt2f: f32,
    kbuf: *mut f32,
) {
    let n = n as usize;
    if mode == 0 {
        for i in 0..3 * n {
            let e = *err.add(i) * c0;
            *err.add(i) = e;
            *vel.add(i) = *vel.add(i) + e;
        }
        return;
    }
    let mut kmax = f32::NEG_INFINITY;
    let mut nan = false;
    for v in 0..n {
        let x = *err2.add(v) * inv_r2;
        let m = np_min(3.5f32, x);
        let h = 1.0f32 + hard * m;
        let mut k = kb * h;
        if mode == 2 {
            k = k * *stiff.add(v);
        }
        *kbuf.add(v) = k;
        if k > kmax {
            kmax = k;
        }
        if k != k {
            nan = true;
        }
    }
    let big = if nan { false } else { (kmax as f64) * dt2 > 0.16 };
    for v in 0..n {
        let k = *kbuf.add(v);
        let coef = if big {
            let c = np_max(0.0f32, k * dt2f - 0.14f32);
            let s = 1.0f32 / (1.0f32 + c);
            (k * dt32) * s
        } else {
            k * dt32
        };
        for j in 0..3 {
            let i = 3 * v + j;
            *vel.add(i) = *vel.add(i) + *err.add(i) * coef;
        }
    }
}

/// `out = w @ x` for a dense row `w` (n,) and `x` (n, 3), in order (NumPy's 1-D @ 2-D).
#[no_mangle]
pub unsafe extern "C" fn row_dot(w: *const f32, x: *const f32, n: u32, out: *mut f32) {
    let mut acc = V4::zero();
    for v in 0..n as usize {
        acc = acc.add(V4::splat(ld(w, v)).mul(V4::new(ld(x, 3 * v), ld(x, 3 * v + 1), ld(x, 3 * v + 2), 0.0)));
    }
    let s = acc.to_array();
    *out = s[0];
    *out.add(1) = s[1];
    *out.add(2) = s[2];
}

/// The tail of one step (toy_backend step 6 to the position advance), in order:
///
/// ```text
/// vel = vel * keep + vga                                    (the ring-time damping)
/// if spin: vel += (pos - cen) @ skew                        (skew (3, 3))
/// if max(vel) > vlim_axis or min(vel) < -vlim_axis:          (the vertex speed limit)
///     s2 = v0*v0 + v1*v1 + v2*v2; where s2 > vlim2: vel *= vlim / sqrt(s2)
/// if wcom: dv = wcom @ vel - vmark; vel[alive] -= dv       (range_world internal_end)
/// if adv: pos += vel * dt32
/// if vcopy: vcopy[:] = vel                                  (range_world contacts_begin)
/// ```
#[no_mangle]
pub unsafe extern "C" fn step_tail(
    vel: *mut f32,
    pos: *mut f32,
    n: u32,
    keep: f32,
    vga: *const f32,
    spin: u32,
    cen: *const f32,
    skew: *const f32,
    vlim_axis: f64,
    vlim2: f32,
    vlim: f32,
    wcom: *const f32,
    vmark: *const f32,
    alive: *const u8,
    adv: u32,
    dt32: f32,
    vcopy: *mut f32,
) -> u32 {
    let n = n as usize;
    let (g0, g1, g2) = (ld(vga, 0), ld(vga, 1), ld(vga, 2));
    for v in 0..n {
        let i = 3 * v;
        *vel.add(i) = *vel.add(i) * keep + g0;
        *vel.add(i + 1) = *vel.add(i + 1) * keep + g1;
        *vel.add(i + 2) = *vel.add(i + 2) * keep + g2;
    }
    if spin != 0 {
        let (c0, c1, c2) = (ld(cen, 0), ld(cen, 1), ld(cen, 2));
        for v in 0..n {
            let i = 3 * v;
            let e0 = ld(pos, i) - c0;
            let e1 = ld(pos, i + 1) - c1;
            let e2 = ld(pos, i + 2) - c2;
            for j in 0..3 {
                let t = e0 * ld(skew, j) + e1 * ld(skew, 3 + j) + e2 * ld(skew, 6 + j);
                *vel.add(i + j) = *vel.add(i + j) + t;
            }
        }
    }
    let mut mx = f32::NEG_INFINITY;
    let mut mn = f32::INFINITY;
    let mut nan = false;
    for i in 0..3 * n {
        let x = *vel.add(i);
        if x > mx {
            mx = x;
        }
        if x < mn {
            mn = x;
        }
        if x != x {
            nan = true;
        }
    }
    let mut clamped = 0u32;
    // NumPy: a NaN max or min compares false, so no clamp then.
    if !nan && ((mx as f64) > vlim_axis || (mn as f64) < -vlim_axis) {
        for v in 0..n {
            let i = 3 * v;
            let (a, b, c) = (*vel.add(i), *vel.add(i + 1), *vel.add(i + 2));
            let s2 = a * a + b * b + c * c;
            if s2 > vlim2 {
                let f = vlim / sqrt32(s2);
                *vel.add(i) = a * f;
                *vel.add(i + 1) = b * f;
                *vel.add(i + 2) = c * f;
                clamped += 1;
            }
        }
    }
    if !wcom.is_null() {
        let mut acc = V4::zero();
        for v in 0..n {
            acc = acc.add(V4::splat(ld(wcom, v)).mul(V4::new(*vel.add(3 * v), *vel.add(3 * v + 1), *vel.add(3 * v + 2), 0.0)));
        }
        let s = acc.to_array();
        let d0 = s[0] - ld(vmark, 0);
        let d1 = s[1] - ld(vmark, 1);
        let d2 = s[2] - ld(vmark, 2);
        for v in 0..n {
            if alive.is_null() || *alive.add(v) != 0 {
                let i = 3 * v;
                *vel.add(i) = *vel.add(i) - d0;
                *vel.add(i + 1) = *vel.add(i + 1) - d1;
                *vel.add(i + 2) = *vel.add(i + 2) - d2;
            }
        }
    }
    if adv != 0 {
        for i in 0..3 * n {
            *pos.add(i) = *pos.add(i) + *vel.add(i) * dt32;
        }
    }
    if !vcopy.is_null() {
        for i in 0..3 * n {
            *vcopy.add(i) = *vel.add(i);
        }
    }
    clamped
}

/// The mean of the rows `idx` of `x` (n, 3), in order, as NumPy's `x[idx].mean(axis=0)`.
#[no_mangle]
pub unsafe extern "C" fn rows_mean(x: *const f32, idx: *const u32, k: u32, out: *mut f32) {
    let (mut s0, mut s1, mut s2) = (0.0f32, 0.0f32, 0.0f32);
    for e in 0..k as usize {
        let i = 3 * ldu(idx, e);
        s0 = s0 + ld(x, i);
        s1 = s1 + ld(x, i + 1);
        s2 = s2 + ld(x, i + 2);
    }
    let kf = k as f32;
    *out = s0 / kf;
    *out.add(1) = s1 / kf;
    *out.add(2) = s2 / kf;
}

/// range_hurt `collapse_detached` for one limb: the limb's vertices `ids` take the mean position
/// and velocity of the trunk seam `ts`.
#[no_mangle]
pub unsafe extern "C" fn collapse(pos: *mut f32, vel: *mut f32, ts: *const u32, n_ts: u32, ids: *const u32, n_ids: u32) {
    let mut pc = [0.0f32; 3];
    let mut vc = [0.0f32; 3];
    rows_mean(pos, ts, n_ts, pc.as_mut_ptr());
    rows_mean(vel, ts, n_ts, vc.as_mut_ptr());
    for e in 0..n_ids as usize {
        let i = 3 * ldu(ids, e);
        for j in 0..3 {
            *pos.add(i + j) = pc[j];
            *vel.add(i + j) = vc[j];
        }
    }
}

/// range_world `strain_sample`: `out[p] += m64[v] * f64(err2[v])` for each vertex `v` of part
/// `part[v]`, in order (NumPy's bincount with float64 weights). `out` is zeroed first.
#[no_mangle]
pub unsafe extern "C" fn part_energy(err2: *const f32, part: *const u32, m64: *const f64, n: u32, out: *mut f64, n_parts: u32) {
    for p in 0..n_parts as usize {
        *out.add(p) = 0.0;
    }
    for v in 0..n as usize {
        let p = ldu(part, v);
        *out.add(p) = *out.add(p) + *m64.add(v) * (ld(err2, v) as f64);
    }
}

#[inline(always)]
fn sqrt32(x: f32) -> f32 {
    // IEEE square root, correctly rounded (wasm f32.sqrt, the native sqrt, and NumPy's sqrt).
    #[cfg(target_arch = "wasm32")]
    {
        use core::arch::wasm32::*;
        f32x4_extract_lane::<0>(f32x4_sqrt(f32x4_splat(x)))
    }
    #[cfg(not(target_arch = "wasm32"))]
    {
        x.sqrt()
    }
}

/// `np.minimum(a, b)` for float32: `a` when `a <= b` or `a` is NaN, else `b`.
#[inline(always)]
fn np_min(a: f32, b: f32) -> f32 {
    if a <= b || a != a { a } else { b }
}

/// `np.maximum(a, b)` for float32: `a` when `a >= b` or `a` is NaN, else `b`.
#[inline(always)]
fn np_max(a: f32, b: f32) -> f32 {
    if a >= b || a != a { a } else { b }
}
