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
mod body2;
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
    let g = [ld(vga, 0), ld(vga, 1), ld(vga, 2)];
    let mut c3 = [0.0f32; 3];
    let mut sk = [0.0f32; 9];
    if spin != 0 {
        c3 = [ld(cen, 0), ld(cen, 1), ld(cen, 2)];
        for j in 0..9 {
            sk[j] = ld(skew, j);
        }
    }
    tail_inner(vel, pos, n as usize, keep, g, spin != 0, c3, &sk, vlim_axis, vlim2, vlim, wcom, vmark, alive, adv != 0, dt32, vcopy)
}

/// The work of `step_tail`, in two passes over the vertices when no vertex is too fast: the
/// damping, the spin, the bounds and the sum of `wcom @ vel` in the first; the internal-force
/// balance, the advance and the copy in the second. Each value has the same operations in the
/// same order as in one pass a line, and the sum adds the vertices in the same order (when the
/// speed limit acts, its pass makes the sum again after the clamp).
#[inline(always)]
unsafe fn tail_inner(
    vel: *mut f32,
    pos: *mut f32,
    n: usize,
    keep: f32,
    g: [f32; 3],
    spin: bool,
    cen: [f32; 3],
    skew: &[f32; 9],
    vlim_axis: f64,
    vlim2: f32,
    vlim: f32,
    wcom: *const f32,
    vmark: *const f32,
    alive: *const u8,
    adv: bool,
    dt32: f32,
    vcopy: *mut f32,
) -> u32 {
    let has_w = !wcom.is_null();
    let mut mx = f32::NEG_INFINITY;
    let mut mn = f32::INFINITY;
    let mut nan = false;
    let mut acc = V4::zero();
    for v in 0..n {
        let i = 3 * v;
        let mut x = [*vel.add(i) * keep + g[0], *vel.add(i + 1) * keep + g[1], *vel.add(i + 2) * keep + g[2]];
        if spin {
            let e0 = ld(pos, i) - cen[0];
            let e1 = ld(pos, i + 1) - cen[1];
            let e2 = ld(pos, i + 2) - cen[2];
            for j in 0..3 {
                let t = e0 * skew[j] + e1 * skew[3 + j] + e2 * skew[6 + j];
                x[j] = x[j] + t;
            }
        }
        for j in 0..3 {
            let y = x[j];
            if y > mx {
                mx = y;
            }
            if y < mn {
                mn = y;
            }
            if y != y {
                nan = true;
            }
            *vel.add(i + j) = y;
        }
        if has_w {
            acc = acc.add(V4::splat(ld(wcom, v)).mul(V4::new(x[0], x[1], x[2], 0.0)));
        }
    }
    let mut clamped = 0u32;
    // NumPy: a NaN max or min compares false, so no clamp then.
    if !nan && ((mx as f64) > vlim_axis || (mn as f64) < -vlim_axis) {
        acc = V4::zero();
        for v in 0..n {
            let i = 3 * v;
            let (mut a, mut b, mut c) = (*vel.add(i), *vel.add(i + 1), *vel.add(i + 2));
            let s2 = a * a + b * b + c * c;
            if s2 > vlim2 {
                let f = vlim / sqrt32(s2);
                a = a * f;
                b = b * f;
                c = c * f;
                *vel.add(i) = a;
                *vel.add(i + 1) = b;
                *vel.add(i + 2) = c;
                clamped += 1;
            }
            if has_w {
                acc = acc.add(V4::splat(ld(wcom, v)).mul(V4::new(a, b, c, 0.0)));
            }
        }
    }
    let mut d = [0.0f32; 3];
    if has_w {
        let s = acc.to_array();
        d = [s[0] - ld(vmark, 0), s[1] - ld(vmark, 1), s[2] - ld(vmark, 2)];
    }
    if has_w || adv || !vcopy.is_null() {
        for v in 0..n {
            let i = 3 * v;
            let mut x = [*vel.add(i), *vel.add(i + 1), *vel.add(i + 2)];
            if has_w && (alive.is_null() || *alive.add(v) != 0) {
                x = [x[0] - d[0], x[1] - d[1], x[2] - d[2]];
                *vel.add(i) = x[0];
                *vel.add(i + 1) = x[1];
                *vel.add(i + 2) = x[2];
            }
            if adv {
                for j in 0..3 {
                    *pos.add(i + j) = *pos.add(i + j) + x[j] * dt32;
                }
            }
            if !vcopy.is_null() {
                for j in 0..3 {
                    *vcopy.add(i + j) = x[j];
                }
            }
        }
    }
    clamped
}

/// The ring-time damping and the tail of one step in one call (toy_backend step 6 to the
/// position advance): the work of `row_dot` (v_g), of `spin_sums`, of the Python lines between
/// them (in float64, as Python does them) and of `step_tail`. `c` holds the cluster centres
/// (n_p + 1 rows, the last one the whole body), `prev` the part centres of the step before.
///
/// ```text
/// v_g = wrow @ vel
/// lx, ly, lz, i_rc, i_rad = spin_sums(c, prev, n_p, v_g, inv_dt, cm, radii)
/// inv_I = 1 / (i_rc + i_rad * 0.65 + 1e-3); o = l * inv_I; om2 = |o|^2
/// if om2 > spin_max^2: o *= spin_max / sqrt(om2)
/// spin = om2 > 0.08 (om2 before the clamp); a = add_rig
/// skew = float32([[0, oz a, -oy a], [-oz a, 0, ox a], [oy a, -ox a, 0]])
/// step_tail(vel, pos, keep, v_g * add_rig, spin, c[n_p], skew, ...)
/// ```
#[no_mangle]
pub unsafe extern "C" fn ring_tail(
    vel: *mut f32,
    pos: *mut f32,
    n: u32,
    wrow: *const f32,
    c: *const f32,
    prev: *const f32,
    n_p: u32,
    inv_dt: f32,
    cm: *const f32,
    radii: *const f32,
    spin_max: f64,
    keep: f32,
    add_rig: f32,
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
    let n_p = n_p as usize;
    let mut acc = V4::zero();
    for v in 0..n {
        acc = acc.add(V4::splat(ld(wrow, v)).mul(V4::new(ld(vel, 3 * v), ld(vel, 3 * v + 1), ld(vel, 3 * v + 2), 0.0)));
    }
    let s = acc.to_array();
    let v_g = [s[0], s[1], s[2]];
    let l = spin_acc(c, prev, n_p, v_g, inv_dt, cm, radii);
    let i_eff = l[3] as f64 + l[4] as f64 * 0.65 + 1e-3;
    let inv_i = 1.0 / i_eff;
    let mut ox = l[0] as f64 * inv_i;
    let mut oy = l[1] as f64 * inv_i;
    let mut oz = l[2] as f64 * inv_i;
    let om2 = ox * ox + oy * oy + oz * oz;
    if om2 > spin_max * spin_max {
        let sc = spin_max / sqrt64(om2);
        ox = ox * sc;
        oy = oy * sc;
        oz = oz * sc;
    }
    let ar = add_rig as f64;
    let (sa, sb, sc) = ((ox * ar) as f32, (oy * ar) as f32, (oz * ar) as f32);
    let skew = [0.0f32, sc, -sb, -sc, 0.0, sa, sb, -sa, 0.0];
    let g = [v_g[0] * add_rig, v_g[1] * add_rig, v_g[2] * add_rig];
    let cen = [ld(c, 3 * n_p), ld(c, 3 * n_p + 1), ld(c, 3 * n_p + 2)];
    tail_inner(vel, pos, n, keep, g, om2 > 0.08, cen, &skew, vlim_axis, vlim2, vlim, wcom, vmark, alive, adv != 0, dt32, vcopy)
}

/// The outside forces of one step on every vertex (toy_backend `_step_soft_body` step 1 and
/// range_world `apply_air`), one value after the other in this order:
///
/// ```text
/// vel += g                        (g = grav * dt: three float32 values)
/// if air:   vel += air * k_air    (k_air = float32(dt))
/// if steer: vel += steer * k_st   (k_st = float32(dt * 300))
/// ```
#[no_mangle]
pub unsafe extern "C" fn ext_vel(vel: *mut f32, n: u32, g0: f32, g1: f32, g2: f32, air: *const f32, k_air: f32, steer: *const f32, k_st: f32) {
    let n = n as usize;
    let g = [g0, g1, g2];
    match (air.is_null(), steer.is_null()) {
        (true, true) => {
            for v in 0..n {
                for j in 0..3 {
                    *vel.add(3 * v + j) = *vel.add(3 * v + j) + g[j];
                }
            }
        }
        (false, true) => {
            for v in 0..n {
                for j in 0..3 {
                    let i = 3 * v + j;
                    *vel.add(i) = (*vel.add(i) + g[j]) + ld(air, i) * k_air;
                }
            }
        }
        (true, false) => {
            for v in 0..n {
                for j in 0..3 {
                    let i = 3 * v + j;
                    *vel.add(i) = (*vel.add(i) + g[j]) + ld(steer, i) * k_st;
                }
            }
        }
        (false, false) => {
            for v in 0..n {
                for j in 0..3 {
                    let i = 3 * v + j;
                    *vel.add(i) = ((*vel.add(i) + g[j]) + ld(air, i) * k_air) + ld(steer, i) * k_st;
                }
            }
        }
    }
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

/// The non-zero entries of a dense float32 matrix (server/soft_core.py `_Rows`), row after row,
/// in the order of NumPy's `nonzero` (a NaN counts, a zero of either sign does not). `rs`, `cs`:
/// the strides of a row and of a column, in values (a transposed view too). `ptr[r + 1]`: the
/// entries up to the end of row `r` (`ptr[0] = 0`). With `idx` null only `ptr` is written; else
/// the column and the value of each entry too. Returns the count of entries.
#[no_mangle]
pub unsafe extern "C" fn dense_rows(m: *const f32, n_rows: u32, n_cols: u32, rs: u32, cs: u32, ptr: *mut u32, idx: *mut u32, val: *mut f32) -> u32 {
    let (n_rows, n_cols, rs, cs) = (n_rows as usize, n_cols as usize, rs as usize, cs as usize);
    let fill = !idx.is_null();
    let mut k = 0usize;
    *ptr = 0;
    for r in 0..n_rows {
        let row = m.add(r * rs);
        for c in 0..n_cols {
            let x = *row.add(c * cs);
            if x != 0.0 {
                if fill {
                    *idx.add(k) = c as u32;
                    *val.add(k) = x;
                }
                k += 1;
            }
        }
        *ptr.add(r + 1) = k as u32;
    }
    k as u32
}

/// room_build `collide_body`, the scan before the pieces, in float32 as NumPy:
///
/// ```text
/// prev = pos - vel * dt32                    (when no kept start positions are given)
/// dx = pos[:, 0] - prev[:, 0]; dy = pos[:, 1] - prev[:, 1]; step2 = dx * dx + dy * dy
/// fast = nonzero(step2 > thr2)               (written to `fast`, ascending; the count is returned)
/// out = [min(pos[:, 0]), max(pos[:, 0]), min(pos[:, 1]), max(pos[:, 1]), max(step2)]
/// ```
/// A min or a max is NaN when a value is NaN (NumPy's reductions).
#[no_mangle]
pub unsafe extern "C" fn body_scan(
    pos: *const f32,
    prev: *const f32,
    vel: *const f32,
    dt32: f32,
    n: u32,
    thr2: f32,
    fast: *mut u32,
    out: *mut f32,
) -> u32 {
    let n = n as usize;
    let mut nf = 0usize;
    let (mut x0, mut x1, mut y0, mut y1, mut s_max) = (f32::INFINITY, f32::NEG_INFINITY, f32::INFINITY, f32::NEG_INFINITY, f32::NEG_INFINITY);
    let (mut nan_x, mut nan_y, mut nan_s) = (false, false, false);
    for v in 0..n {
        let i = 3 * v;
        let (px, py) = (ld(pos, i), ld(pos, i + 1));
        let (qx, qy) = if prev.is_null() {
            (px - ld(vel, i) * dt32, py - ld(vel, i + 1) * dt32)
        } else {
            (ld(prev, i), ld(prev, i + 1))
        };
        let dx = px - qx;
        let dy = py - qy;
        let s2 = dx * dx + dy * dy;
        if s2 > thr2 {
            *fast.add(nf) = v as u32;
            nf += 1;
        }
        if s2 != s2 {
            nan_s = true;
        } else if s2 > s_max {
            s_max = s2;
        }
        if px != px {
            nan_x = true;
        } else {
            if px < x0 {
                x0 = px;
            }
            if px > x1 {
                x1 = px;
            }
        }
        if py != py {
            nan_y = true;
        } else {
            if py < y0 {
                y0 = py;
            }
            if py > y1 {
                y1 = py;
            }
        }
    }
    let nan = f32::NAN;
    *out = if nan_x { nan } else { x0 };
    *out.add(1) = if nan_x { nan } else { x1 };
    *out.add(2) = if nan_y { nan } else { y0 };
    *out.add(3) = if nan_y { nan } else { y1 };
    *out.add(4) = if nan_s { nan } else { s_max };
    nf as u32
}

/// range_world `_piston_step`: the launcher's plate on the vertices `idx` it pushes, in float64
/// as NumPy (`d` the push direction in x, y). Returns the count of the pushed vertices.
///
/// ```text
/// proj = f64(pos[idx, 0]) * d0 + f64(pos[idx, 1]) * d1;  bi = idx[proj < plane]
/// gap = plane - proj[bi];  pos[bi, 0] += f32(gap * d0);  pos[bi, 1] += f32(gap * d1)
/// vn = f64(vel[bi, 0]) * d0 + f64(vel[bi, 1]) * d1;  dv = maximum(0, v_pl - vn)
/// if m: p_add = dot(m[bi], dv); if p_add > 1e-9 and p_add > room: dv *= max(0, room) / p_add
/// vel[bi, 0] += f32(dv * d0); vel[bi, 1] += f32(dv * d1); the same on vb (when given)
/// ```
/// `tmp`: k float64 values of scratch, `tbi`: k uint32 values of scratch.
#[no_mangle]
pub unsafe extern "C" fn piston_push(
    pos: *mut f32,
    vel: *mut f32,
    vb: *mut f32,
    idx: *const u32,
    k: u32,
    d0: f64,
    d1: f64,
    plane: f64,
    v_pl: f64,
    m: *const f64,
    room: f64,
    tmp: *mut f64,
    tbi: *mut u32,
) -> u32 {
    let k = k as usize;
    let mut n = 0usize;
    let mut p_add = 0.0f64;
    for e in 0..k {
        let v = ldu(idx, e);
        let i = 3 * v;
        let proj = (*pos.add(i) as f64) * d0 + (*pos.add(i + 1) as f64) * d1;
        if !(proj < plane) {
            continue;
        }
        let gap = plane - proj;
        *pos.add(i) = *pos.add(i) + (gap * d0) as f32;
        *pos.add(i + 1) = *pos.add(i + 1) + (gap * d1) as f32;
        let vn = (*vel.add(i) as f64) * d0 + (*vel.add(i + 1) as f64) * d1;
        let x = v_pl - vn;
        let dv = if 0.0 >= x { 0.0 } else { x }; // np.maximum(0.0, x): a NaN x stays NaN
        *tmp.add(n) = dv;
        *tbi.add(n) = v as u32;
        if !m.is_null() {
            p_add = p_add + *m.add(v) * dv; // np.dot with no BLAS: the sum in order from 0
        }
        n += 1;
    }
    let mut scale = 1.0f64;
    let mut scaled = false;
    if !m.is_null() && n > 0 && p_add > 1e-9 && p_add > room {
        let r = if room > 0.0 { room } else { 0.0 }; // Python's max(0.0, room)
        scale = r / p_add;
        scaled = true;
    }
    for e in 0..n {
        let i = 3 * (*tbi.add(e) as usize);
        let mut dv = *tmp.add(e);
        if scaled {
            dv = dv * scale;
        }
        *vel.add(i) = *vel.add(i) + (dv * d0) as f32;
        *vel.add(i + 1) = *vel.add(i + 1) + (dv * d1) as f32;
        if !vb.is_null() {
            *vb.add(i) = *vb.add(i) + (dv * d0) as f32;
            *vb.add(i + 1) = *vb.add(i + 1) + (dv * d1) as f32;
        }
    }
    n as u32
}

/// range_world `contacts_end` and `_note_hits`: the contact impulse of each part in one substep
/// and where it acts, in float64, each sum in NumPy's order. `out` holds `j` (n_p, 3), `den`
/// (n_p) and `num` (n_p, 3). Returns 1 when `need` is 0 and `vel` equals `vb` in each value
/// (np.array_equal: nothing is written), 2 when a part has `den > thr`, else 0.
///
/// ```text
/// dv = float64(vel - vb); dv[~alive] = 0
/// j[:, k] = bincount(part, m * dv[:, k])
/// w = m * sqrt(einsum("ij,ij->i", dv, dv)); den = bincount(part, w)
/// if any(den > thr): num[:, k] = bincount(part, w * float64(pos[:, k]))
/// ```
#[no_mangle]
pub unsafe extern "C" fn contact_sums(
    vel: *const f32,
    vb: *const f32,
    n: u32,
    part: *const u32,
    m: *const f64,
    alive: *const u8,
    pos: *const f32,
    thr: *const f64,
    n_p: u32,
    need: u32,
    out: *mut f64,
) -> u32 {
    let n = n as usize;
    let n_p = n_p as usize;
    if need == 0 {
        let mut same = true;
        for i in 0..3 * n {
            if ld(vel, i) != ld(vb, i) {
                same = false;
                break;
            }
        }
        if same {
            return 1;
        }
    }
    let j = out;
    let den = out.add(3 * n_p);
    let num = out.add(4 * n_p);
    for i in 0..7 * n_p {
        *out.add(i) = 0.0;
    }
    for v in 0..n {
        let i = 3 * v;
        let mut d = [(ld(vel, i) - ld(vb, i)) as f64, (ld(vel, i + 1) - ld(vb, i + 1)) as f64, (ld(vel, i + 2) - ld(vb, i + 2)) as f64];
        if !alive.is_null() && *alive.add(v) == 0 {
            d = [0.0; 3];
        }
        let p = ldu(part, v);
        let mv = *m.add(v);
        for k in 0..3 {
            *j.add(3 * p + k) = *j.add(3 * p + k) + mv * d[k];
        }
        let mut s = 0.0f64;
        s = s + d[0] * d[0];
        s = s + d[1] * d[1];
        s = s + d[2] * d[2];
        *den.add(p) = *den.add(p) + mv * sqrt64(s);
    }
    let mut hit = false;
    for p in 0..n_p {
        if *den.add(p) > *thr.add(p) {
            hit = true;
        }
    }
    if !hit {
        return 0;
    }
    for v in 0..n {
        let i = 3 * v;
        let mut d = [(ld(vel, i) - ld(vb, i)) as f64, (ld(vel, i + 1) - ld(vb, i + 1)) as f64, (ld(vel, i + 2) - ld(vb, i + 2)) as f64];
        if !alive.is_null() && *alive.add(v) == 0 {
            d = [0.0; 3];
        }
        let mut s = 0.0f64;
        s = s + d[0] * d[0];
        s = s + d[1] * d[1];
        s = s + d[2] * d[2];
        let w = *m.add(v) * sqrt64(s);
        let p = ldu(part, v);
        for k in 0..3 {
            *num.add(3 * p + k) = *num.add(3 * p + k) + w * (ld(pos, i + k) as f64);
        }
    }
    2
}

#[inline(always)]
pub(crate) fn sqrt32(x: f32) -> f32 {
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

/// `np.clip(x, lo, hi)` for float32 with bounds that are not NaN: NaN stays NaN.
#[inline(always)]
fn np_clip(x: f32, lo: f32, hi: f32) -> f32 {
    np_min(np_max(x, lo), hi)
}

/// `out = a @ b` for one 3 x 3 pair (NumPy's loop: each sum starts at 0 and adds in order).
#[inline(always)]
unsafe fn mm33(a: *const f32, b: *const f32, out: *mut f32) {
    for i in 0..3 {
        for j in 0..3 {
            let mut s = 0.0f32;
            for k in 0..3 {
                s = s + ld(a, 3 * i + k) * ld(b, 3 * k + j);
            }
            *out.add(3 * i + j) = s;
        }
    }
}

/// The determinant as toy_backend writes it: `a00*(a11*a22 - a12*a21) - a01*(...) + a02*(...)`.
#[inline(always)]
unsafe fn det33(a: *const f32) -> f32 {
    ld(a, 0) * (ld(a, 4) * ld(a, 8) - ld(a, 5) * ld(a, 7)) - ld(a, 1) * (ld(a, 3) * ld(a, 8) - ld(a, 5) * ld(a, 6))
        + ld(a, 2) * (ld(a, 3) * ld(a, 7) - ld(a, 4) * ld(a, 6))
}

/// The cluster rotations after the SVD (toy_backend step 4), for `n` clusters:
///
/// ```text
/// R = U @ Vt
/// neg = det(R) < 0:  U[neg, :, 2] *= -1;  S[neg, 2] *= -1;  R[neg] = U[neg] @ Vt[neg]
/// ```
///
/// Returns `S[:n_p, 2].min()` after the fix (NaN when one is NaN), for the plastic flow.
#[no_mangle]
pub unsafe extern "C" fn cluster_rot(u: *mut f32, s: *mut f32, vt: *const f32, r: *mut f32, n: u32, n_p: u32) -> f64 {
    for c in 0..n as usize {
        let (uc, vc, rc) = (u.add(9 * c), vt.add(9 * c), r.add(9 * c));
        mm33(uc, vc, rc);
        if det33(rc) < 0.0 {
            for i in 0..3 {
                *uc.add(3 * i + 2) = *uc.add(3 * i + 2) * -1.0f32;
            }
            *s.add(3 * c + 2) = *s.add(3 * c + 2) * -1.0f32;
            mm33(uc, vc, rc);
        }
    }
    let mut mn = f32::INFINITY;
    for c in 0..n_p as usize {
        let x = *s.add(3 * c + 2);
        if x != x {
            return f64::NAN;
        }
        if x < mn {
            mn = x;
        }
    }
    mn as f64
}

/// The plastic memory of the part clusters (toy_backend step 4, presets with a plastic rate):
///
/// ```text
/// if flow:
///     excess = max(0, p_yield - S[:n_p, 2]);  S_pl = clip(S[:n_p], s_min_p, 1.02)
///     S_sym = (Vt[:n_p].T * S_pl) @ Vt[:n_p];  flow_w = min(0.18, excess * flow_k)
///     pF[:n_p] += (S_sym - pF[:n_p]) * flow_w
///     pF[:n_p] = 0.88 * pF[:n_p] + 0.12 * (adj @ pF[:n_p])          (adj (n_p, n_p), dense)
///     pF[n_p] = (cm / total_mass) @ pF[:n_p]
/// if recover: pF += (eye - pF) * rec_alpha                         (all n_c clusters)
/// if creep: return max(abs(pF - eye))                               (else -1)
/// ```
///
/// `tmp` is a scratch block of `9 * n_p` floats.
#[no_mangle]
pub unsafe extern "C" fn plastic(
    s: *const f32,
    vt: *const f32,
    pf: *mut f32,
    n_p: u32,
    n_c: u32,
    flow: u32,
    p_yield: f32,
    s_min_p: f32,
    flow_k: f32,
    adj: *const f32,
    cm: *const f32,
    total_mass: f32,
    recover: u32,
    rec_alpha: f32,
    eye: *const f32,
    creep: u32,
    tmp: *mut f32,
) -> f64 {
    let (n_p, n_c) = (n_p as usize, n_c as usize);
    if flow != 0 {
        for c in 0..n_p {
            let v = vt.add(9 * c);
            let s_c = s.add(3 * c);
            let excess = np_max(0.0f32, p_yield - ld(s_c, 2));
            let sp = [np_clip(ld(s_c, 0), s_min_p, 1.02f32), np_clip(ld(s_c, 1), s_min_p, 1.02f32), np_clip(ld(s_c, 2), s_min_p, 1.02f32)];
            let fw = np_min(0.18f32, excess * flow_k);
            for i in 0..3 {
                for j in 0..3 {
                    let mut acc = 0.0f32;
                    for k in 0..3 {
                        acc = acc + (ld(v, 3 * k + i) * sp[k]) * ld(v, 3 * k + j);
                    }
                    let e = pf.add(9 * c + 3 * i + j);
                    *e = *e + (acc - *e) * fw;
                }
            }
        }
        for c in 0..n_p {
            for e in 0..9 {
                let mut acc = 0.0f32;
                for k in 0..n_p {
                    acc = acc + ld(adj, n_p * c + k) * *pf.add(9 * k + e);
                }
                *tmp.add(9 * c + e) = acc;
            }
        }
        for i in 0..9 * n_p {
            *pf.add(i) = 0.88f32 * *pf.add(i) + 0.12f32 * *tmp.add(i);
        }
        for e in 0..9 {
            let mut acc = 0.0f32;
            for k in 0..n_p {
                acc = acc + (ld(cm, k) / total_mass) * *pf.add(9 * k + e);
            }
            *pf.add(9 * n_p + e) = acc;
        }
    }
    if recover != 0 {
        for i in 0..9 * n_c {
            *pf.add(i) = *pf.add(i) + (ld(eye, i) - *pf.add(i)) * rec_alpha;
        }
    }
    if creep == 0 {
        return -1.0;
    }
    let mut mx = f32::NEG_INFINITY;
    for i in 0..9 * n_c {
        let d = *pf.add(i) - ld(eye, i);
        let a = if d < 0.0 { -d } else { d };
        if a != a {
            return f64::NAN;
        }
        if a > mx {
            mx = a;
        }
    }
    mx as f64
}

/// The shape target of each cluster (toy_backend step 4), for `n` clusters:
///
/// ```text
/// Sc = clip(S, 0.55, 1.70);  J = clip(Sc0 * Sc1 * Sc2, 0.45, 2.05)
/// mode 0 (elastic):  vol = where(J > 0.72, nu_hi, nu_lo) * (1 - J)
///                    St = clip(1 + vol / Sc, 0.72, 1.36);  M = (U * St) @ Vt
/// mode 1 (plastic):  fade = clip((J - 0.55) / 0.25, 0, 1) * spd_fade * eng_w;  pb = p_blend * fade
///                    Fp = (1 - pb) * eye + pb * pF;  Jp = clip(det(Fp), 0.55, 1.05)
///                    vol = nu_hi * (1 - J / Jp);  St = clip(1 + vol / Sc, 0.72, 1.36)
///                    M = ((U * St) @ Vt) @ Fp
/// ```
#[no_mangle]
pub unsafe extern "C" fn cluster_m(
    u: *const f32,
    s: *const f32,
    vt: *const f32,
    n: u32,
    mode: u32,
    nu_hi: f32,
    nu_lo: f32,
    spd_fade: f32,
    eng_w: f32,
    p_blend: f32,
    pf: *const f32,
    eye: *const f32,
    m: *mut f32,
) {
    let mut us = [0.0f32; 9];
    let mut fp = [0.0f32; 9];
    let mut usv = [0.0f32; 9];
    for c in 0..n as usize {
        let s_c = s.add(3 * c);
        let sc = [np_clip(ld(s_c, 0), 0.55f32, 1.70f32), np_clip(ld(s_c, 1), 0.55f32, 1.70f32), np_clip(ld(s_c, 2), 0.55f32, 1.70f32)];
        let j = np_clip(sc[0] * sc[1] * sc[2], 0.45f32, 2.05f32);
        let vol;
        if mode == 1 {
            let fade = np_clip((j - 0.55f32) / 0.25f32, 0.0f32, 1.0f32) * spd_fade * eng_w;
            let pb = p_blend * fade;
            let a = 1.0f32 - pb;
            for i in 0..9 {
                fp[i] = a * ld(eye, 9 * c + i) + pb * ld(pf, 9 * c + i);
            }
            let jp = np_clip(det33(fp.as_ptr()), 0.55f32, 1.05f32);
            vol = nu_hi * (1.0f32 - j / jp);
        } else {
            let nu = if j > 0.72f32 { nu_hi } else { nu_lo };
            vol = nu * (1.0f32 - j);
        }
        let st = [np_clip(1.0f32 + vol / sc[0], 0.72f32, 1.36f32), np_clip(1.0f32 + vol / sc[1], 0.72f32, 1.36f32), np_clip(1.0f32 + vol / sc[2], 0.72f32, 1.36f32)];
        for i in 0..3 {
            for k in 0..3 {
                us[3 * i + k] = ld(u, 9 * c + 3 * i + k) * st[k];
            }
        }
        if mode == 1 {
            mm33(us.as_ptr(), vt.add(9 * c), usv.as_mut_ptr());
            mm33(usv.as_ptr(), fp.as_ptr(), m.add(9 * c));
        } else {
            mm33(us.as_ptr(), vt.add(9 * c), m.add(9 * c));
        }
    }
}

/// The bone links between the cluster centers (toy_backend step 4), for `n_b` bones:
///
/// ```text
/// v_cur = c[bc] - c[bp];  l_cur = max(1e-4, sqrt(v0*v0 + v1*v1 + v2*v2))
/// d_len = v_cur * (l_rest * l_scale / l_cur - 1)          (hurt: l_rest / l_cur - 1)
/// d_ang = (0.5 * (R[bp] + R[bc])) @ d_rest - v_cur
/// corr = d_len * jl + d_ang * ja                          (hurt: jl * len_mul[b], ja * ang_mul[b])
/// ```
///
/// The hurt form is used when `len_mul` is not null (range_hurt apply_deformation_and_bones).
#[no_mangle]
pub unsafe extern "C" fn bones(
    c: *const f32,
    r: *const f32,
    bp: *const u32,
    bc: *const u32,
    l_rest: *const f32,
    d_rest: *const f32,
    n_b: u32,
    l_scale: f32,
    jl: f32,
    ja: f32,
    len_mul: *const f32,
    ang_mul: *const f32,
    v_cur: *mut f32,
    l_cur: *mut f32,
    corr: *mut f32,
) {
    let hurt = !len_mul.is_null();
    for b in 0..n_b as usize {
        let (p, q) = (ldu(bp, b), ldu(bc, b));
        let v = [ld(c, 3 * q) - ld(c, 3 * p), ld(c, 3 * q + 1) - ld(c, 3 * p + 1), ld(c, 3 * q + 2) - ld(c, 3 * p + 2)];
        let l = np_max(1e-4f32, sqrt32(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]));
        let f = if hurt { ld(l_rest, b) / l - 1.0f32 } else { (ld(l_rest, b) * l_scale) / l - 1.0f32 };
        let (kl, ka) = if hurt { (jl * ld(len_mul, b), ja * ld(ang_mul, b)) } else { (jl, ja) };
        for i in 0..3 {
            let mut s = 0.0f32;
            for k in 0..3 {
                let rm = 0.5f32 * (ld(r, 9 * p + 3 * i + k) + ld(r, 9 * q + 3 * i + k));
                s = s + rm * ld(d_rest, 3 * b + k);
            }
            let d_len = v[i] * f;
            let d_ang = s - v[i];
            *corr.add(3 * b + i) = d_len * kl + d_ang * ka;
            *v_cur.add(3 * b + i) = v[i];
        }
        *l_cur.add(b) = l;
    }
}

/// The spin sums of the ring-time damping (toy_backend step 6), for the `n_p` part clusters:
///
/// ```text
/// rc = c[:n_p] - c[n_p];  vc = (c[:n_p] - prev) * inv_dt - v_g
/// out = [cm . (rc1*vc2 - rc2*vc1), cm . (rc2*vc0 - rc0*vc2), cm . (rc0*vc1 - rc1*vc0),
///        cm . (rc0*rc0 + rc1*rc1 + rc2*rc2), cm . (radii * radii)]       (dots in order)
/// ```
#[no_mangle]
pub unsafe extern "C" fn spin_sums(
    c: *const f32,
    prev: *const f32,
    n_p: u32,
    v_g: *const f32,
    inv_dt: f32,
    cm: *const f32,
    radii: *const f32,
    out: *mut f32,
) {
    let acc = spin_acc(c, prev, n_p as usize, [ld(v_g, 0), ld(v_g, 1), ld(v_g, 2)], inv_dt, cm, radii);
    for i in 0..5 {
        *out.add(i) = acc[i];
    }
}

/// The five sums of `spin_sums`.
#[inline(always)]
unsafe fn spin_acc(c: *const f32, prev: *const f32, n_p: usize, v_g: [f32; 3], inv_dt: f32, cm: *const f32, radii: *const f32) -> [f32; 5] {
    let g = c.add(3 * n_p);
    let mut acc = [0.0f32; 5];
    for k in 0..n_p {
        let rc = [ld(c, 3 * k) - ld(g, 0), ld(c, 3 * k + 1) - ld(g, 1), ld(c, 3 * k + 2) - ld(g, 2)];
        let mut vc = [0.0f32; 3];
        for j in 0..3 {
            vc[j] = (ld(c, 3 * k + j) - ld(prev, 3 * k + j)) * inv_dt - v_g[j];
        }
        let w = ld(cm, k);
        acc[0] = acc[0] + w * (rc[1] * vc[2] - rc[2] * vc[1]);
        acc[1] = acc[1] + w * (rc[2] * vc[0] - rc[0] * vc[2]);
        acc[2] = acc[2] + w * (rc[0] * vc[1] - rc[1] * vc[0]);
        acc[3] = acc[3] + w * (rc[0] * rc[0] + rc[1] * rc[1] + rc[2] * rc[2]);
        acc[4] = acc[4] + w * (ld(radii, k) * ld(radii, k));
    }
    acc
}

/// The start of a torn limb's step (range_hurt DetachedLimb._step_once, step 1):
/// `vel += g; vc = w @ vel`; returns `sqrt(vc . vc)` (np.linalg.norm). `g` is `grav * f32(dt)`.
#[no_mangle]
pub unsafe extern "C" fn limb_pre(vel: *mut f32, n: u32, g: *const f32, w: *const f32) -> f64 {
    let n = n as usize;
    let (g0, g1, g2) = (ld(g, 0), ld(g, 1), ld(g, 2));
    let mut acc = V4::zero();
    for v in 0..n {
        let i = 3 * v;
        let (a, b, c) = (*vel.add(i) + g0, *vel.add(i + 1) + g1, *vel.add(i + 2) + g2);
        *vel.add(i) = a;
        *vel.add(i + 1) = b;
        *vel.add(i + 2) = c;
        acc = acc.add(V4::splat(ld(w, v)).mul(V4::new(a, b, c, 0.0)));
    }
    let s = acc.to_array();
    let mut d = 0.0f32;
    d = d + s[0] * s[0];
    d = d + s[1] * s[1];
    d = d + s[2] * s[2];
    sqrt32(d) as f64
}

/// The rest of a torn limb's step after the SVD (range_hurt DetachedLimb._step_once, steps 1 to
/// 4 without the pieces and the bouncers), the same float32 operations in the same order:
/// the air drag, the plastic squash, the shape targets, the knee or elbow link, the goal, the
/// elastic push, the damping with spin, the speed cap, the advance, the floor and the walls.
///
/// `p` (float32): 0 drag_keep, 1 drag on, 2 plastic flow_k, 3 plastic on, 4 lame_nu, 5 joint_len,
/// 6 joint_ang, 7 bone_wp, 8 bone_wc, 9 k coefficient, 10 1/dt, 11 keep_def, 12 add_rig,
/// 13 speed cap, 14 speed cap squared, 15 dt, 16 tan_keep, 17 restitution, 18 floor y, 19 wall x,
/// 20 lane z0, 21 lane z1. `bone_l_rest` is the float64 rest length.
/// Clusters: 0 and 1 the sub-clusters, 2 the global one. `out` gets the x and y bounds of the
/// positions after the walls (min x, max x, min y, max y). Returns 1 when a vertex was below the
/// floor (the limb has support), else 0.
#[no_mangle]
pub unsafe extern "C" fn limb_post(
    pos: *mut f32,
    vel: *mut f32,
    n: u32,
    u: *const f32,
    s: *const f32,
    vt: *const f32,
    r: *const f32,
    c: *const f32,
    prev: *const f32,
    pf: *mut f32,
    w_part: *const f32,
    wq_part: *const f32,
    q_glob: *const f32,
    w_g: *const f32,
    cm: *const f32,
    radii: *const f32,
    d_rest: *const f32,
    bone_l_rest: f64,
    p: *const f32,
    out: *mut f32,
) -> u32 {
    let n = n as usize;
    let x_ref = [ld(pos, 0), ld(pos, 1), ld(pos, 2)];
    // 1. air drag
    if ld(p, 1) != 0.0 {
        let k = ld(p, 0);
        for i in 0..3 * n {
            *vel.add(i) = *vel.add(i) * k;
        }
    }
    // 2. plastic squash of the two sub-clusters
    if ld(p, 3) != 0.0 {
        let s02 = ld(s, 2);
        let s12 = ld(s, 5);
        let mn = if s02 != s02 || s12 != s12 { f32::NAN } else if s12 < s02 { s12 } else { s02 };
        if (mn as f64) < 0.88 {
            let flow_k = ld(p, 2);
            for cl in 0..2 {
                let v = vt.add(9 * cl);
                let s_c = s.add(3 * cl);
                let excess = np_max(0.0f32, 0.88f32 - ld(s_c, 2));
                let sp = [np_clip(ld(s_c, 0), 0.68f32, 1.04f32), np_clip(ld(s_c, 1), 0.68f32, 1.04f32), np_clip(ld(s_c, 2), 0.68f32, 1.04f32)];
                let fw = np_min(0.25f32, excess * flow_k);
                for i in 0..3 {
                    for j in 0..3 {
                        let mut acc = 0.0f32;
                        for k in 0..3 {
                            acc = acc + (ld(v, 3 * k + i) * sp[k]) * ld(v, 3 * k + j);
                        }
                        let e = pf.add(9 * cl + 3 * i + j);
                        *e = *e + (acc - *e) * fw;
                    }
                }
            }
            for i in 0..9 {
                *pf.add(18 + i) = 0.5f32 * (*pf.add(i) + *pf.add(9 + i));
            }
        }
    }
    // shape targets M (3 clusters)
    let mut m = [0.0f32; 27];
    let lame = ld(p, 4);
    for cl in 0..3 {
        let s_c = s.add(3 * cl);
        let sc = [np_clip(ld(s_c, 0), 0.55f32, 1.65f32), np_clip(ld(s_c, 1), 0.55f32, 1.65f32), np_clip(ld(s_c, 2), 0.55f32, 1.65f32)];
        let j = np_clip(sc[0] * sc[1] * sc[2], 0.45f32, 2.0f32);
        let vol = lame * (1.0f32 - j);
        let st = [np_clip(1.0f32 + vol / sc[0], 0.74f32, 1.34f32), np_clip(1.0f32 + vol / sc[1], 0.74f32, 1.34f32), np_clip(1.0f32 + vol / sc[2], 0.74f32, 1.34f32)];
        let mut us = [0.0f32; 9];
        for i in 0..3 {
            for k in 0..3 {
                us[3 * i + k] = ld(u, 9 * cl + 3 * i + k) * st[k];
            }
        }
        if ld(p, 3) != 0.0 {
            let mut usv = [0.0f32; 9];
            mm33(us.as_ptr(), vt.add(9 * cl), usv.as_mut_ptr());
            mm33(usv.as_ptr(), pf.add(9 * cl), m.as_mut_ptr().add(9 * cl));
        } else {
            mm33(us.as_ptr(), vt.add(9 * cl), m.as_mut_ptr().add(9 * cl));
        }
    }
    // the knee or elbow link between the two sub-clusters
    let vcur = [ld(c, 3) - ld(c, 0), ld(c, 4) - ld(c, 1), ld(c, 5) - ld(c, 2)];
    let mut dd = 0.0f32;
    dd = dd + vcur[0] * vcur[0];
    dd = dd + vcur[1] * vcur[1];
    dd = dd + vcur[2] * vcur[2];
    let nrm = sqrt32(dd) as f64;
    let l_cur = if nrm > 1e-4 { nrm } else { 1e-4 };
    let f_len = (bone_l_rest / l_cur - 1.0) as f32;
    let (jl, ja, wp, wc) = (ld(p, 5), ld(p, 6), ld(p, 7), ld(p, 8));
    let mut corr = [0.0f32; 3];
    for i in 0..3 {
        let mut acc = 0.0f32;
        for k in 0..3 {
            let rm = 0.5f32 * (ld(r, 3 * i + k) + ld(r, 9 + 3 * i + k));
            acc = acc + rm * ld(d_rest, k);
        }
        corr[i] = (vcur[i] * f_len) * jl + (acc - vcur[i]) * ja;
    }
    let mut c_rel = [0.0f32; 6];
    let mut cg = [0.0f32; 3];
    for j in 0..3 {
        c_rel[j] = (ld(c, j) - corr[j] * wp) - x_ref[j];
        c_rel[3 + j] = (ld(c, 3 + j) + corr[j] * wc) - x_ref[j];
        cg[j] = ld(c, 6 + j) - x_ref[j];
    }
    // goal and elastic push
    let kc = ld(p, 9);
    for v in 0..n {
        for j in 0..3 {
            let mut a = 0.0f32;
            a = a + ld(w_part, 2 * v) * c_rel[j];
            a = a + ld(w_part, 2 * v + 1) * c_rel[3 + j];
            let mut b = 0.0f32;
            for e in 0..6 {
                // Wq_part_flat @ M[:2].transpose(0, 2, 1).reshape(6, 3): row e = 3 * cl + k is M[cl][:, k]
                let (cl, k) = (e / 3, e % 3);
                b = b + ld(wq_part, 6 * v + e) * m[9 * cl + 3 * j + k];
            }
            let mut g = 0.0f32;
            for k in 0..3 {
                g = g + ld(q_glob, 3 * v + k) * m[18 + 3 * j + k];
            }
            let goal_part = a + b;
            let goal_glob = cg[j] + g;
            let pos_rel = ld(pos, 3 * v + j) - x_ref[j];
            let err = (0.72f32 * goal_part + 0.28f32 * goal_glob) - pos_rel;
            *vel.add(3 * v + j) = *vel.add(3 * v + j) + err * kc;
        }
    }
    // damping that keeps the rigid motion, and the spin
    let mut acc = V4::zero();
    for v in 0..n {
        acc = acc.add(V4::splat(ld(w_g, v)).mul(V4::new(*vel.add(3 * v), *vel.add(3 * v + 1), *vel.add(3 * v + 2), 0.0)));
    }
    let vg = acc.to_array();
    let inv_dt = ld(p, 10);
    let mut dots = [0.0f32; 5];
    for cl in 0..2 {
        let rc = [ld(c, 3 * cl) - ld(c, 6), ld(c, 3 * cl + 1) - ld(c, 7), ld(c, 3 * cl + 2) - ld(c, 8)];
        let mut vc = [0.0f32; 3];
        for j in 0..3 {
            vc[j] = (ld(c, 3 * cl + j) - ld(prev, 3 * cl + j)) * inv_dt - vg[j];
        }
        let w = ld(cm, cl);
        dots[0] = dots[0] + w * (rc[1] * vc[2] - rc[2] * vc[1]);
        dots[1] = dots[1] + w * (rc[2] * vc[0] - rc[0] * vc[2]);
        dots[2] = dots[2] + w * (rc[0] * vc[1] - rc[1] * vc[0]);
        dots[3] = dots[3] + w * (rc[0] * rc[0] + rc[1] * rc[1] + rc[2] * rc[2]);
        dots[4] = dots[4] + w * (ld(radii, cl) * ld(radii, cl));
    }
    let i_eff = (dots[3] as f64) + (dots[4] as f64) * 0.65 + 5e-4;
    let (mut ox, mut oy, mut oz) = ((dots[0] as f64) / i_eff, (dots[1] as f64) / i_eff, (dots[2] as f64) / i_eff);
    let om2 = ox * ox + oy * oy + oz * oz;
    if om2 > 22.0 * 22.0 {
        let sc = 22.0 / sqrt64(om2);
        ox *= sc;
        oy *= sc;
        oz *= sc;
    }
    let (keep, add_rig) = (ld(p, 11), ld(p, 12));
    let ga = [vg[0] * add_rig, vg[1] * add_rig, vg[2] * add_rig];
    for v in 0..n {
        for j in 0..3 {
            let i = 3 * v + j;
            *vel.add(i) = *vel.add(i) * keep + ga[j];
        }
    }
    if om2 > 0.08 {
        let (fx, fy, fz) = (ox as f32, oy as f32, oz as f32);
        for v in 0..n {
            let rx = (ld(pos, 3 * v) - x_ref[0]) - cg[0];
            let ry = (ld(pos, 3 * v + 1) - x_ref[1]) - cg[1];
            let rz = (ld(pos, 3 * v + 2) - x_ref[2]) - cg[2];
            *vel.add(3 * v) = *vel.add(3 * v) + add_rig * (fy * rz - fz * ry);
            *vel.add(3 * v + 1) = *vel.add(3 * v + 1) + add_rig * (fz * rx - fx * rz);
            *vel.add(3 * v + 2) = *vel.add(3 * v + 2) + add_rig * (fx * ry - fy * rx);
        }
    }
    // speed cap and advance
    let (cap, cap2, dt) = (ld(p, 13), ld(p, 14), ld(p, 15));
    for v in 0..n {
        let i = 3 * v;
        let (a, b, cc) = (*vel.add(i), *vel.add(i + 1), *vel.add(i + 2));
        let s2 = a * a + b * b + cc * cc;
        if s2 > cap2 {
            let f = cap / sqrt32(s2);
            *vel.add(i) = a * f;
            *vel.add(i + 1) = b * f;
            *vel.add(i + 2) = cc * f;
        }
    }
    for i in 0..3 * n {
        *pos.add(i) = *pos.add(i) + *vel.add(i) * dt;
    }
    // the floor, the left wall and the lane's side walls
    let (tk, rs) = (ld(p, 16), ld(p, 17));
    let (y0, x0, z0, z1) = (ld(p, 18), ld(p, 19), ld(p, 20), ld(p, 21));
    let mut support = 0u32;
    for v in 0..n {
        let i = 3 * v;
        if *pos.add(i + 1) < y0 {
            support = 1;
            *pos.add(i + 1) = y0;
            let vn = *vel.add(i + 1);
            if vn < 0.0 {
                let rv = -vn;
                *vel.add(i + 1) = if rv > 0.35f32 { rv * rs } else { 0.0 };
            }
            *vel.add(i) = *vel.add(i) * tk;
            *vel.add(i + 2) = *vel.add(i + 2) * tk;
        }
    }
    for v in 0..n {
        let i = 3 * v;
        if *pos.add(i) < x0 {
            *pos.add(i) = x0;
            *vel.add(i) = np_max(0.0f32, -*vel.add(i) * rs);
            *vel.add(i + 1) = *vel.add(i + 1) * tk;
            *vel.add(i + 2) = *vel.add(i + 2) * tk;
        }
    }
    for v in 0..n {
        let i = 3 * v;
        if *pos.add(i + 2) < z0 {
            *pos.add(i + 2) = z0;
            *vel.add(i + 2) = np_max(0.0f32, -*vel.add(i + 2) * rs);
            *vel.add(i) = *vel.add(i) * tk;
            *vel.add(i + 1) = *vel.add(i + 1) * tk;
        }
    }
    for v in 0..n {
        let i = 3 * v;
        if *pos.add(i + 2) > z1 {
            *pos.add(i + 2) = z1;
            *vel.add(i + 2) = np_min(0.0f32, -*vel.add(i + 2) * rs);
            *vel.add(i) = *vel.add(i) * tk;
            *vel.add(i + 1) = *vel.add(i + 1) * tk;
        }
    }
    let (mut lx, mut hx, mut ly, mut hy) = (f32::INFINITY, f32::NEG_INFINITY, f32::INFINITY, f32::NEG_INFINITY);
    let mut nan = false;
    for v in 0..n {
        let (x, y) = (*pos.add(3 * v), *pos.add(3 * v + 1));
        if x != x || y != y {
            nan = true;
        }
        if x < lx {
            lx = x;
        }
        if x > hx {
            hx = x;
        }
        if y < ly {
            ly = y;
        }
        if y > hy {
            hy = y;
        }
    }
    let b = if nan { [f32::NAN; 4] } else { [lx, hx, ly, hy] };
    for i in 0..4 {
        *out.add(i) = b[i];
    }
    support
}

/// `np.linalg.norm` of a float32 3-vector, as a Python float: `sqrt(x . x)` (the dot in order).
#[inline(always)]
fn norm3(v: [f32; 3]) -> f64 {
    let mut d = 0.0f32;
    d = d + v[0] * v[0];
    d = d + v[1] * v[1];
    d = d + v[2] * v[2];
    sqrt32(d) as f64
}

/// `w[row] @ x` for a matrix `w` given as sparse rows and `x` (n, 3) (NumPy's 1-D @ 2-D in order).
#[inline(always)]
unsafe fn row_sum(rp: *const u32, ri: *const u32, rv: *const f32, row: usize, x: *const f32) -> [f32; 3] {
    let (a, b) = (ldu(rp, row), ldu(rp, row + 1));
    let mut s = [0.0f32; 3];
    for e in a..b {
        let w = ld(rv, e);
        let i = 3 * ldu(ri, e);
        s[0] = s[0] + w * ld(x, i);
        s[1] = s[1] + w * ld(x, i + 1);
        s[2] = s[2] + w * ld(x, i + 2);
    }
    s
}

/// The crumple of the hurt parts in the shape targets (range_hurt `BodyHurtState.crumple`), one
/// entry `e` for each cluster of each hurt part, in the order of the parts and of their clusters:
///
/// ```text
/// x = extra[part[e]]
/// if f64(S[cid, 2]) < 0.78 and x < 0.16:  x = min(0.16, x + (0.78 - f64(S[cid, 2])) * dt * 2.5)
/// cf = cf[e] @ diag(f32(1 + 0.35 x), f32(1 - x), f32(1 + 0.35 x))  when x > 1e-4, else cf[e]
/// a kinked limb (pa[e] is not u32::MAX):
///     M[cid] = 0.32 * (M[cid] @ cf) + 0.68 * ((R[pa[e]] @ kink[e]) @ cf)
/// else:
///     M[cid] = M[cid] @ cf
/// ```
///
/// `extra` (float64, one value a part: the part's `extra_crumple`) is read and written.
#[no_mangle]
pub unsafe extern "C" fn crumple(
    m: *mut f32,
    r: *const f32,
    s: *const f32,
    n_e: u32,
    cid: *const u32,
    part: *const u32,
    pa: *const u32,
    cf: *const f32,
    kink: *const f32,
    extra: *mut f64,
    dt: f64,
) {
    let (k32, k68) = (0.32f64 as f32, 0.68f64 as f32);
    for e in 0..n_e as usize {
        let c = ldu(cid, e);
        let p = ldu(part, e);
        let s2 = ld(s, 3 * c + 2) as f64;
        let mut x = *extra.add(p);
        if s2 < 0.78 && x < 0.16 {
            let y = x + (0.78 - s2) * dt * 2.5;
            x = if y < 0.16 { y } else { 0.16 };
            *extra.add(p) = x;
        }
        let mut cfe = [0.0f32; 9];
        if x > 1e-4 {
            let (a, b) = ((1.0 + 0.35 * x) as f32, (1.0 - x) as f32);
            let d = [a, 0.0, 0.0, 0.0, b, 0.0, 0.0, 0.0, a];
            mm33(cf.add(9 * e), d.as_ptr(), cfe.as_mut_ptr());
        } else {
            for i in 0..9 {
                cfe[i] = ld(cf, 9 * e + i);
            }
        }
        let mc = m.add(9 * c);
        let mut mf = [0.0f32; 9];
        mm33(mc, cfe.as_ptr(), mf.as_mut_ptr());
        let q = *pa.add(e);
        if q != u32::MAX {
            let mut rk = [0.0f32; 9];
            let mut mk = [0.0f32; 9];
            mm33(r.add(9 * q as usize), kink.add(9 * e), rk.as_mut_ptr());
            mm33(rk.as_ptr(), cfe.as_ptr(), mk.as_mut_ptr());
            for i in 0..9 {
                *mc.add(i) = k32 * mf[i] + k68 * mk[i];
            }
        } else {
            for i in 0..9 {
                *mc.add(i) = mf[i];
            }
        }
    }
}

/// The pull of one tearing limb after its first substep (range_hurt `apply_pre_shape`, the kick
/// is done), the same operations in the same order (float32 arrays, float64 Python scalars):
///
/// ```text
/// sep = W[ch] @ pos - W[pa] @ pos   (W: the alive cluster weights, sparse rows)
/// sep_len = norm(sep);  stretch = sep_len / den_len                       (the return value)
/// u_sep = sep / f32(sep_len) when sep_len > 1e-4, else pull
/// out = u_sep * 0.85 + pull * 0.15;  pull = out / f32(norm(out)) when norm(out) > 1e-4
/// gap = mean(pos[ls]) - mean(pos[ts]);  v_rel = mean(vel[ls]) - mean(vel[ts])
/// prog = max(0, min(1, (stretch - 1) / den_prog));  soften = max(0.10, 1 - 0.85 * prog * prog)
/// f = -(gap * f32(neck_k * soften) + v_rel * f32(neck_damp)) + pull * f32(pull_drive)
/// f *= f32(260 / norm(f)) when norm(f) > 260;  dv = f * f32(dt)
/// vel[ids] += dv * w_drive;  vel[ts] -= dv * f32(ratio) when has_ts
/// necking when norm(gap) > 0.015 and prog > 0.05:
///     u_g = gap / f32(norm(gap));  p = pos[ids] - mean(pos[ls]);  rad = p - (p @ u_g) * u_g
///     pos[ids] -= rad * (w_n * f32(neck_thin * prog * thin_dt))
/// ```
///
/// `pull` (3 floats) is the limb's pull direction, updated in place. The vertex lists `ts`, `ls`
/// and `ids` have no repeated vertex.
#[no_mangle]
pub unsafe extern "C" fn tear(
    pos: *mut f32,
    vel: *mut f32,
    rp: *const u32,
    ri: *const u32,
    rv: *const f32,
    pa: u32,
    ch: u32,
    ts: *const u32,
    n_ts: u32,
    ls: *const u32,
    n_ls: u32,
    ids: *const u32,
    n_l: u32,
    w_drive: *const f32,
    w_n: *const f32,
    pull: *mut f32,
    den_len: f64,
    den_prog: f64,
    neck_k: f64,
    neck_damp: f64,
    pull_drive: f64,
    dt: f64,
    ratio: f64,
    has_ts: u32,
    neck_thin: f64,
    thin_dt: f64,
) -> f64 {
    let c_pa = row_sum(rp, ri, rv, pa as usize, pos);
    let c_ch = row_sum(rp, ri, rv, ch as usize, pos);
    let sep = [c_ch[0] - c_pa[0], c_ch[1] - c_pa[1], c_ch[2] - c_pa[2]];
    let sep_len = norm3(sep);
    let stretch = sep_len / den_len;
    let pd0 = [ld(pull, 0), ld(pull, 1), ld(pull, 2)];
    let u_sep = if sep_len > 1e-4 {
        let l = sep_len as f32;
        [sep[0] / l, sep[1] / l, sep[2] / l]
    } else {
        pd0
    };
    let (k85, k15) = (0.85f64 as f32, 0.15f64 as f32);
    let out = [u_sep[0] * k85 + pd0[0] * k15, u_sep[1] * k85 + pd0[1] * k15, u_sep[2] * k85 + pd0[2] * k15];
    let on = norm3(out);
    let mut pd = pd0;
    if on > 1e-4 {
        let l = on as f32;
        pd = [out[0] / l, out[1] / l, out[2] / l];
        for j in 0..3 {
            *pull.add(j) = pd[j];
        }
    }
    let (mut trunk, mut trunk_v, mut limb, mut limb_v) = ([0.0f32; 3], [0.0f32; 3], [0.0f32; 3], [0.0f32; 3]);
    rows_mean(pos, ts, n_ts, trunk.as_mut_ptr());
    rows_mean(vel, ts, n_ts, trunk_v.as_mut_ptr());
    rows_mean(pos, ls, n_ls, limb.as_mut_ptr());
    rows_mean(vel, ls, n_ls, limb_v.as_mut_ptr());
    let gap = [limb[0] - trunk[0], limb[1] - trunk[1], limb[2] - trunk[2]];
    let gap_len = norm3(gap);
    let v_rel = [limb_v[0] - trunk_v[0], limb_v[1] - trunk_v[1], limb_v[2] - trunk_v[2]];
    // Python's min and max of two floats: the first one unless the second is smaller (larger).
    let x = (stretch - 1.0) / den_prog;
    let x = if x < 1.0 { x } else { 1.0 };
    let prog = if x > 0.0 { x } else { 0.0 };
    let y = 1.0 - 0.85 * prog * prog;
    let soften = if y > 0.10 { y } else { 0.10 };
    let (kt, ct, dr) = ((neck_k * soften) as f32, neck_damp as f32, pull_drive as f32);
    let mut f = [0.0f32; 3];
    for j in 0..3 {
        f[j] = -(gap[j] * kt + v_rel[j] * ct) + pd[j] * dr;
    }
    let f_mag = norm3(f);
    if f_mag > 260.0 {
        let sc = (260.0 / f_mag) as f32;
        for j in 0..3 {
            f[j] = f[j] * sc;
        }
    }
    let dt32 = dt as f32;
    let dv = [f[0] * dt32, f[1] * dt32, f[2] * dt32];
    for e in 0..n_l as usize {
        let i = 3 * ldu(ids, e);
        let w = ld(w_drive, e);
        for j in 0..3 {
            *vel.add(i + j) = *vel.add(i + j) + dv[j] * w;
        }
    }
    if has_ts != 0 {
        let r = ratio as f32;
        let d = [dv[0] * r, dv[1] * r, dv[2] * r];
        for e in 0..n_ts as usize {
            let i = 3 * ldu(ts, e);
            for j in 0..3 {
                *vel.add(i + j) = *vel.add(i + j) - d[j];
            }
        }
    }
    if gap_len > 0.015 && prog > 0.05 {
        let gl = gap_len as f32;
        let ug = [gap[0] / gl, gap[1] / gl, gap[2] / gl];
        let thin = (neck_thin * prog * thin_dt) as f32;
        for e in 0..n_l as usize {
            let i = 3 * ldu(ids, e);
            let p = [ld(pos, i) - limb[0], ld(pos, i + 1) - limb[1], ld(pos, i + 2) - limb[2]];
            let mut s = 0.0f32;
            s = s + p[0] * ug[0];
            s = s + p[1] * ug[1];
            s = s + p[2] * ug[2];
            let tw = ld(w_n, e) * thin;
            for j in 0..3 {
                let rad = p[j] - s * ug[j];
                *pos.add(i + j) = *pos.add(i + j) - rad * tw;
            }
        }
    }
    stretch
}

#[inline(always)]
pub(crate) fn sqrt64(x: f64) -> f64 {
    #[cfg(target_arch = "wasm32")]
    {
        use core::arch::wasm32::*;
        f64x2_extract_lane::<0>(f64x2_sqrt(f64x2_splat(x)))
    }
    #[cfg(not(target_arch = "wasm32"))]
    {
        x.sqrt()
    }
}
