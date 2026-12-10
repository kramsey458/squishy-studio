//! The block world of the wrecking courses (server/wreck.py calls it, server/wreck_core.py loads it).
//!
//! A block is a box in the plane of the lane (x along the course, y up). The world steps the
//! blocks with sequential impulses: box against box contacts with two points (a reference face
//! and the clipped incident edge), warm starting from the step before, friction and a little
//! bounce. Ropes hold a block from a fixed point. Blocks at rest sleep in islands, and a sleeping
//! block is fixed until a moving block comes near it or Boop hits it.
//!
//! The second kernel is the contact of Boop's soft body with the blocks: each vertex inside a
//! block goes out by the shortest way, and the vertex and the block share an impulse. The impulse
//! of each block goes back to the host, which breaks a block when its load passes its strength.
//!
//! The kernels use no static data and no heap: the host gives every buffer (NumPy arrays in
//! Pyodide's memory on the page, or in the native process for the tests). There is no sine and no
//! cosine: a block keeps its turn as a unit vector (cos, sin).
#![cfg_attr(target_arch = "wasm32", no_std)]

#[cfg(target_arch = "wasm32")]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    loop {}
}

// The state of a block: BS floats.
const BS: usize = 16;
const X: usize = 0;
const Y: usize = 1;
const C: usize = 2;
const S: usize = 3;
const VX: usize = 4;
const VY: usize = 5;
const W: usize = 6;
const HX: usize = 7;
const HY: usize = 8;
const IM: usize = 9;
const II: usize = 10;
const FR: usize = 11;
const RE: usize = 12;
const SLP: usize = 13;
const JACC: usize = 14;
const JSTEP: usize = 15;

// The flags of a block.
const ALIVE: u32 = 1;
const AWAKE: u32 = 2;
const STATIC: u32 = 4;
const NOBOOP: u32 = 16;
const NOSELF: u32 = 32; // debris: it does not collide with other debris

const SRC_NONE: u32 = 0xFFFF_FFFF;
const SRC_BOOP: u32 = 0xFFFF_FFFE;

// A contact: CU u32 (i, j, feature) and CF f32.
const CU: usize = 3;
const CF: usize = 12;
const PX: usize = 0;
const PY: usize = 1;
const NX: usize = 2;
const NY: usize = 3;
const SEP: usize = 4;
const PN: usize = 5;
const PT: usize = 6;
const MN: usize = 7;
const MT: usize = 8;
const BIAS: usize = 9;
const MU: usize = 10;

// A rope: RF floats (anchor x, y, local x, y on the block, length, impulse, load) and RU u32
// (block, alive).
const RF: usize = 8;
const RU: usize = 2;

const SLOP: f32 = 0.004;
const BAUMGARTE: f32 = 0.2;
const MARGIN: f32 = 0.02;
const V_MAX: f32 = 80.0;
const MOVE_V2: f32 = 0.09; // a block moves (it wakes the blocks near it) over 0.3 m/s
const MOVE_W2: f32 = 0.36;
const REST_V2: f32 = 0.0144; // under 0.12 m/s and 0.2 rad/s a block counts toward sleep
const REST_W2: f32 = 0.04;
const BOUNCE_V: f32 = 1.0;

#[inline(always)]
fn sqrt32(x: f32) -> f32 {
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

#[inline(always)]
fn absf(x: f32) -> f32 {
    if x < 0.0 {
        -x
    } else {
        x
    }
}

#[inline(always)]
fn minf(a: f32, b: f32) -> f32 {
    if a < b {
        a
    } else {
        b
    }
}

#[inline(always)]
fn maxf(a: f32, b: f32) -> f32 {
    if a > b {
        a
    } else {
        b
    }
}

#[derive(Clone, Copy)]
struct V2 {
    x: f32,
    y: f32,
}

#[inline(always)]
fn v2(x: f32, y: f32) -> V2 {
    V2 { x, y }
}
#[inline(always)]
fn add(a: V2, b: V2) -> V2 {
    v2(a.x + b.x, a.y + b.y)
}
#[inline(always)]
fn sub(a: V2, b: V2) -> V2 {
    v2(a.x - b.x, a.y - b.y)
}
#[inline(always)]
fn mul(a: V2, k: f32) -> V2 {
    v2(a.x * k, a.y * k)
}
#[inline(always)]
fn dot(a: V2, b: V2) -> f32 {
    a.x * b.x + a.y * b.y
}
#[inline(always)]
fn cross(a: V2, b: V2) -> f32 {
    a.x * b.y - a.y * b.x
}
#[inline(always)]
fn neg(a: V2) -> V2 {
    v2(-a.x, -a.y)
}

/// A turn as a unit vector: col1 = (c, s), col2 = (-s, c).
#[derive(Clone, Copy)]
struct Rot {
    c: f32,
    s: f32,
}
impl Rot {
    #[inline(always)]
    fn mul(self, v: V2) -> V2 {
        v2(self.c * v.x - self.s * v.y, self.s * v.x + self.c * v.y)
    }
    #[inline(always)]
    fn mul_t(self, v: V2) -> V2 {
        v2(self.c * v.x + self.s * v.y, -self.s * v.x + self.c * v.y)
    }
    #[inline(always)]
    fn col1(self) -> V2 {
        v2(self.c, self.s)
    }
    #[inline(always)]
    fn col2(self) -> V2 {
        v2(-self.s, self.c)
    }
}

#[inline(always)]
unsafe fn b(st: *mut f32, i: usize, f: usize) -> f32 {
    *st.add(i * BS + f)
}
#[inline(always)]
unsafe fn bset(st: *mut f32, i: usize, f: usize, v: f32) {
    *st.add(i * BS + f) = v;
}

// ---------------------------------------------------------------------------------------------
// Box against box (a reference face, the incident edge clipped to its sides)
// ---------------------------------------------------------------------------------------------

const NO_EDGE: u32 = 0;
const EDGE1: u32 = 1;
const EDGE2: u32 = 2;
const EDGE3: u32 = 3;
const EDGE4: u32 = 4;

#[derive(Clone, Copy)]
struct Cv {
    v: V2,
    fp: [u32; 4], // in edge 1, out edge 1, in edge 2, out edge 2
}

#[inline(always)]
fn fkey(fp: [u32; 4]) -> u32 {
    fp[0] | (fp[1] << 8) | (fp[2] << 16) | (fp[3] << 24)
}

fn incident_edge(h: V2, pos: V2, rot: Rot, normal: V2) -> [Cv; 2] {
    let n = neg(rot.mul_t(normal));
    let na = v2(absf(n.x), absf(n.y));
    let mut c = [Cv { v: v2(0.0, 0.0), fp: [0; 4] }; 2];
    if na.x > na.y {
        if n.x > 0.0 {
            c[0].v = v2(h.x, -h.y);
            c[0].fp[2] = EDGE3;
            c[0].fp[3] = EDGE4;
            c[1].v = v2(h.x, h.y);
            c[1].fp[2] = EDGE4;
            c[1].fp[3] = EDGE1;
        } else {
            c[0].v = v2(-h.x, h.y);
            c[0].fp[2] = EDGE1;
            c[0].fp[3] = EDGE2;
            c[1].v = v2(-h.x, -h.y);
            c[1].fp[2] = EDGE2;
            c[1].fp[3] = EDGE3;
        }
    } else if n.y > 0.0 {
        c[0].v = v2(h.x, h.y);
        c[0].fp[2] = EDGE4;
        c[0].fp[3] = EDGE1;
        c[1].v = v2(-h.x, h.y);
        c[1].fp[2] = EDGE1;
        c[1].fp[3] = EDGE2;
    } else {
        c[0].v = v2(-h.x, -h.y);
        c[0].fp[2] = EDGE2;
        c[0].fp[3] = EDGE3;
        c[1].v = v2(h.x, -h.y);
        c[1].fp[2] = EDGE3;
        c[1].fp[3] = EDGE4;
    }
    c[0].v = add(pos, rot.mul(c[0].v));
    c[1].v = add(pos, rot.mul(c[1].v));
    c
}

fn clip(out: &mut [Cv; 2], inp: &[Cv; 2], normal: V2, offset: f32, edge: u32) -> usize {
    let mut n = 0;
    let d0 = dot(normal, inp[0].v) - offset;
    let d1 = dot(normal, inp[1].v) - offset;
    if d0 <= 0.0 {
        out[n] = inp[0];
        n += 1;
    }
    if d1 <= 0.0 {
        out[n] = inp[1];
        n += 1;
    }
    if d0 * d1 < 0.0 && n < 2 {
        let t = d0 / (d0 - d1);
        out[n].v = add(inp[0].v, mul(sub(inp[1].v, inp[0].v), t));
        if d0 > 0.0 {
            out[n].fp = inp[0].fp;
            out[n].fp[0] = edge;
            out[n].fp[2] = NO_EDGE;
        } else {
            out[n].fp = inp[1].fp;
            out[n].fp[1] = edge;
            out[n].fp[3] = NO_EDGE;
        }
        n += 1;
    }
    n
}

/// Up to two contacts of box A with box B. The normal points from A to B. Each contact: its point
/// on the reference face, its separation (< 0: overlap) and its feature key.
fn collide(pa: V2, ra: Rot, ha: V2, pb: V2, rb: Rot, hb: V2, out: &mut [(V2, f32, u32); 2], nrm: &mut V2) -> usize {
    let dp = sub(pb, pa);
    let da = ra.mul_t(dp);
    let db = rb.mul_t(dp);
    // C = RaT Rb
    let c1 = ra.mul_t(rb.col1());
    let c2 = ra.mul_t(rb.col2());
    let a11 = absf(c1.x);
    let a21 = absf(c1.y);
    let a12 = absf(c2.x);
    let a22 = absf(c2.y);
    // |C| hb and |C|^T ha
    let fa = v2(absf(da.x) - ha.x - (a11 * hb.x + a12 * hb.y), absf(da.y) - ha.y - (a21 * hb.x + a22 * hb.y));
    if fa.x > 0.0 || fa.y > 0.0 {
        return 0;
    }
    let fb = v2(absf(db.x) - (a11 * ha.x + a21 * ha.y) - hb.x, absf(db.y) - (a12 * ha.x + a22 * ha.y) - hb.y);
    if fb.x > 0.0 || fb.y > 0.0 {
        return 0;
    }
    let rel = 0.95;
    let abs_t = 0.01;
    let mut axis = 0u32;
    let mut sep = fa.x;
    let mut normal = if da.x > 0.0 { ra.col1() } else { neg(ra.col1()) };
    if fa.y > rel * sep + abs_t * ha.y {
        axis = 1;
        sep = fa.y;
        normal = if da.y > 0.0 { ra.col2() } else { neg(ra.col2()) };
    }
    if fb.x > rel * sep + abs_t * hb.x {
        axis = 2;
        sep = fb.x;
        normal = if db.x > 0.0 { rb.col1() } else { neg(rb.col1()) };
    }
    if fb.y > rel * sep + abs_t * hb.y {
        axis = 3;
        normal = if db.y > 0.0 { rb.col2() } else { neg(rb.col2()) };
    }
    let front_n;
    let front;
    let side_n;
    let neg_side;
    let pos_side;
    let neg_edge;
    let pos_edge;
    let inc;
    match axis {
        0 => {
            front_n = normal;
            front = dot(pa, front_n) + ha.x;
            side_n = ra.col2();
            let side = dot(pa, side_n);
            neg_side = -side + ha.y;
            pos_side = side + ha.y;
            neg_edge = EDGE3;
            pos_edge = EDGE1;
            inc = incident_edge(hb, pb, rb, front_n);
        }
        1 => {
            front_n = normal;
            front = dot(pa, front_n) + ha.y;
            side_n = ra.col1();
            let side = dot(pa, side_n);
            neg_side = -side + ha.x;
            pos_side = side + ha.x;
            neg_edge = EDGE2;
            pos_edge = EDGE4;
            inc = incident_edge(hb, pb, rb, front_n);
        }
        2 => {
            front_n = neg(normal);
            front = dot(pb, front_n) + hb.x;
            side_n = rb.col2();
            let side = dot(pb, side_n);
            neg_side = -side + hb.y;
            pos_side = side + hb.y;
            neg_edge = EDGE3;
            pos_edge = EDGE1;
            inc = incident_edge(ha, pa, ra, front_n);
        }
        _ => {
            front_n = neg(normal);
            front = dot(pb, front_n) + hb.y;
            side_n = rb.col1();
            let side = dot(pb, side_n);
            neg_side = -side + hb.x;
            pos_side = side + hb.x;
            neg_edge = EDGE2;
            pos_edge = EDGE4;
            inc = incident_edge(ha, pa, ra, front_n);
        }
    }
    let mut cp1 = [Cv { v: v2(0.0, 0.0), fp: [0; 4] }; 2];
    let mut cp2 = [Cv { v: v2(0.0, 0.0), fp: [0; 4] }; 2];
    if clip(&mut cp1, &inc, neg(side_n), neg_side, neg_edge) < 2 {
        return 0;
    }
    if clip(&mut cp2, &cp1, side_n, pos_side, pos_edge) < 2 {
        return 0;
    }
    let mut n = 0;
    for k in 0..2 {
        let s = dot(front_n, cp2[k].v) - front;
        if s <= 0.0 {
            let mut fp = cp2[k].fp;
            if axis >= 2 {
                fp = [fp[2], fp[3], fp[0], fp[1]];
            }
            out[n] = (sub(cp2[k].v, mul(front_n, s)), s, fkey(fp));
            n += 1;
        }
    }
    *nrm = normal;
    n
}

// ---------------------------------------------------------------------------------------------
// The step
// ---------------------------------------------------------------------------------------------

#[inline(always)]
unsafe fn dynamic(fl: *mut u32, i: usize) -> bool {
    let f = *fl.add(i);
    (f & (ALIVE | AWAKE | STATIC)) == (ALIVE | AWAKE)
}

#[inline(always)]
unsafe fn moving(st: *mut f32, i: usize) -> bool {
    let vx = b(st, i, VX);
    let vy = b(st, i, VY);
    let w = b(st, i, W);
    vx * vx + vy * vy > MOVE_V2 || w * w > MOVE_W2
}

#[inline(always)]
unsafe fn wake(st: *mut f32, fl: *mut u32, src: *mut u32, i: usize, by: u32) {
    let f = *fl.add(i);
    if f & (STATIC | AWAKE) == 0 {
        *fl.add(i) = f | AWAKE;
        bset(st, i, SLP, 0.0);
        if *src.add(i) == SRC_NONE {
            *src.add(i) = by;
        }
    }
}

#[inline(always)]
fn hash(i: u32, j: u32, f: u32) -> u32 {
    let mut h = i.wrapping_mul(0x9E37_79B1) ^ j.wrapping_mul(0x85EB_CA77) ^ f.wrapping_mul(0xC2B2_AE3D);
    h ^= h >> 15;
    h
}

unsafe fn find(par: *mut u32, mut i: u32) -> u32 {
    while *par.add(i as usize) != i {
        let p = *par.add(i as usize);
        *par.add(i as usize) = *par.add(p as usize);
        i = p;
    }
    i
}

/// One step of the block world.
///
/// - `st` (n x 16), `fl` (n), `src` (n): the blocks (see the fields above). `src` keeps the block
///   that woke or loaded each block (SRC_NONE until the host clears it).
/// - `cu`, `cf`: the contacts of the step before (`*ncache` of them, `cmax` at most): they warm
///   the impulses of this step, and this step writes its own contacts there.
/// - `nu`, `nf`: scratch for `cmax` contacts. `ht`: scratch for a hash of `hcap` (a power of 2,
///   2 * cmax or more). `ord` (n), `ab` (4 n), `par` (n), `isl` (n): scratch.
/// - `rf`, `ru`: `nr` ropes.
/// - `decay`: the factor of each block's load per step (exp(-dt / tau)).
/// Returns the number of contacts.
#[no_mangle]
pub unsafe extern "C" fn wk_step(
    st: *mut f32,
    fl: *mut u32,
    src: *mut u32,
    n: u32,
    cu: *mut u32,
    cf: *mut f32,
    ncache: *mut u32,
    cmax: u32,
    nu: *mut u32,
    nf: *mut f32,
    ht: *mut u32,
    hcap: u32,
    ord: *mut u32,
    ab: *mut f32,
    par: *mut u32,
    isl: *mut f32,
    rf: *mut f32,
    ru: *mut u32,
    nr: u32,
    dt: f32,
    gx: f32,
    gy: f32,
    iters: u32,
    decay: f32,
    sleep_s: f32,
) -> u32 {
    let n = n as usize;
    let cmax = cmax as usize;
    let inv_dt = if dt > 0.0 { 1.0 / dt } else { 0.0 };

    // 1. Loads decay; forces on the moving blocks
    let mut m = 0usize;
    for i in 0..n {
        let f = *fl.add(i);
        if f & ALIVE == 0 {
            continue;
        }
        bset(st, i, JACC, b(st, i, JACC) * decay);
        bset(st, i, JSTEP, 0.0);
        *isl.add(i) = 0.0;
        if dynamic(fl, i) {
            bset(st, i, VX, b(st, i, VX) + gx * dt);
            bset(st, i, VY, b(st, i, VY) + gy * dt);
            bset(st, i, W, b(st, i, W) * (1.0 / (1.0 + 0.3 * dt)));
        }
        // the box round it
        let c = absf(b(st, i, C));
        let s = absf(b(st, i, S));
        let hx = b(st, i, HX);
        let hy = b(st, i, HY);
        let mut ex = c * hx + s * hy + MARGIN;
        let mut ey = s * hx + c * hy + MARGIN;
        if f & AWAKE != 0 && f & STATIC == 0 {
            ex += absf(b(st, i, VX)) * dt;
            ey += absf(b(st, i, VY)) * dt;
        }
        let x = b(st, i, X);
        let y = b(st, i, Y);
        *ab.add(4 * i) = x - ex;
        *ab.add(4 * i + 1) = x + ex;
        *ab.add(4 * i + 2) = y - ey;
        *ab.add(4 * i + 3) = y + ey;
        *ord.add(m) = i as u32;
        m += 1;
    }
    for k in 0..nr as usize {
        *rf.add(k * RF + 6) *= decay;
    }

    // 2. Sort by the left side of the box (shell sort, no heap)
    let mut gap = m / 2;
    while gap > 0 {
        for k in gap..m {
            let t = *ord.add(k);
            let tx = *ab.add(4 * t as usize);
            let mut j = k;
            while j >= gap && *ab.add(4 * (*ord.add(j - gap)) as usize) > tx {
                *ord.add(j) = *ord.add(j - gap);
                j -= gap;
            }
            *ord.add(j) = t;
        }
        gap /= 2;
    }

    // 3. Pairs and their contacts
    let mut nc = 0usize;
    for ka in 0..m {
        let a = *ord.add(ka) as usize;
        let ax1 = *ab.add(4 * a + 1);
        for kb in (ka + 1)..m {
            let bb = *ord.add(kb) as usize;
            if *ab.add(4 * bb) > ax1 {
                break;
            }
            if *ab.add(4 * bb + 2) > *ab.add(4 * a + 3) || *ab.add(4 * a + 2) > *ab.add(4 * bb + 3) {
                continue;
            }
            let fa = *fl.add(a);
            let fb = *fl.add(bb);
            if fa & fb & NOSELF != 0 {
                continue;
            }
            let mut da = dynamic(fl, a);
            let mut db = dynamic(fl, bb);
            if !da && !db {
                continue;
            }
            // A moving block wakes a sleeping block near it
            if da && !db && fb & STATIC == 0 && moving(st, a) {
                wake(st, fl, src, bb, a as u32);
                db = true;
            }
            if db && !da && fa & STATIC == 0 && moving(st, bb) {
                wake(st, fl, src, a, bb as u32);
                da = true;
            }
            let _ = (da, db);
            let (i, j) = if a < bb { (a, bb) } else { (bb, a) };
            let pi = v2(b(st, i, X), b(st, i, Y));
            let ri = Rot { c: b(st, i, C), s: b(st, i, S) };
            let hi = v2(b(st, i, HX), b(st, i, HY));
            let pj = v2(b(st, j, X), b(st, j, Y));
            let rj = Rot { c: b(st, j, C), s: b(st, j, S) };
            let hj = v2(b(st, j, HX), b(st, j, HY));
            let mut out = [(v2(0.0, 0.0), 0.0f32, 0u32); 2];
            let mut nrm = v2(0.0, 0.0);
            let k = collide(pi, ri, hi, pj, rj, hj, &mut out, &mut nrm);
            let mu = sqrt32(b(st, i, FR) * b(st, j, FR));
            for q in 0..k {
                if nc >= cmax {
                    break;
                }
                *nu.add(nc * CU) = i as u32;
                *nu.add(nc * CU + 1) = j as u32;
                *nu.add(nc * CU + 2) = out[q].2;
                let o = nc * CF;
                *nf.add(o + PX) = out[q].0.x;
                *nf.add(o + PY) = out[q].0.y;
                *nf.add(o + NX) = nrm.x;
                *nf.add(o + NY) = nrm.y;
                *nf.add(o + SEP) = out[q].1;
                *nf.add(o + PN) = 0.0;
                *nf.add(o + PT) = 0.0;
                *nf.add(o + MU) = mu;
                nc += 1;
            }
        }
    }

    // 4. Warm start: the impulses of the same contacts in the step before
    let hmask = (hcap as usize).wrapping_sub(1);
    let nprev = *ncache as usize;
    if hcap > 0 && nprev > 0 {
        for k in 0..hcap as usize {
            *ht.add(k) = SRC_NONE;
        }
        for k in 0..nprev {
            let h = hash(*cu.add(k * CU), *cu.add(k * CU + 1), *cu.add(k * CU + 2)) as usize;
            let mut s = h & hmask;
            let mut tries = 0;
            while *ht.add(s) != SRC_NONE && tries < hcap {
                s = (s + 1) & hmask;
                tries += 1;
            }
            *ht.add(s) = k as u32;
        }
        for k in 0..nc {
            let (i, j, f) = (*nu.add(k * CU), *nu.add(k * CU + 1), *nu.add(k * CU + 2));
            let mut s = hash(i, j, f) as usize & hmask;
            let mut tries = 0;
            while *ht.add(s) != SRC_NONE && tries < hcap {
                let p = *ht.add(s) as usize;
                if *cu.add(p * CU) == i && *cu.add(p * CU + 1) == j && *cu.add(p * CU + 2) == f {
                    *nf.add(k * CF + PN) = *cf.add(p * CF + PN);
                    *nf.add(k * CF + PT) = *cf.add(p * CF + PT);
                    break;
                }
                s = (s + 1) & hmask;
                tries += 1;
            }
        }
    }

    // 5. The masses of each contact, its bias, and the warm impulses
    for k in 0..nc {
        let i = *nu.add(k * CU) as usize;
        let j = *nu.add(k * CU + 1) as usize;
        let o = k * CF;
        let di = dynamic(fl, i);
        let dj = dynamic(fl, j);
        let (im1, ii1) = if di { (b(st, i, IM), b(st, i, II)) } else { (0.0, 0.0) };
        let (im2, ii2) = if dj { (b(st, j, IM), b(st, j, II)) } else { (0.0, 0.0) };
        let p = v2(*nf.add(o + PX), *nf.add(o + PY));
        let nn = v2(*nf.add(o + NX), *nf.add(o + NY));
        let r1 = sub(p, v2(b(st, i, X), b(st, i, Y)));
        let r2 = sub(p, v2(b(st, j, X), b(st, j, Y)));
        let rn1 = dot(r1, nn);
        let rn2 = dot(r2, nn);
        let kn = im1 + im2 + ii1 * (dot(r1, r1) - rn1 * rn1) + ii2 * (dot(r2, r2) - rn2 * rn2);
        let tg = v2(nn.y, -nn.x);
        let rt1 = dot(r1, tg);
        let rt2 = dot(r2, tg);
        let kt = im1 + im2 + ii1 * (dot(r1, r1) - rt1 * rt1) + ii2 * (dot(r2, r2) - rt2 * rt2);
        *nf.add(o + MN) = if kn > 0.0 { 1.0 / kn } else { 0.0 };
        *nf.add(o + MT) = if kt > 0.0 { 1.0 / kt } else { 0.0 };
        let mut bias = -BAUMGARTE * inv_dt * minf(0.0, *nf.add(o + SEP) + SLOP);
        // a little bounce on a fast impact
        let dv = sub(
            add(v2(b(st, j, VX), b(st, j, VY)), v2(-b(st, j, W) * r2.y, b(st, j, W) * r2.x)),
            add(v2(b(st, i, VX), b(st, i, VY)), v2(-b(st, i, W) * r1.y, b(st, i, W) * r1.x)),
        );
        let vn = dot(dv, nn);
        if vn < -BOUNCE_V {
            let e = maxf(b(st, i, RE), b(st, j, RE));
            bias = maxf(bias, -e * vn);
        }
        *nf.add(o + BIAS) = bias;
        let pn = *nf.add(o + PN);
        let pt = *nf.add(o + PT);
        let pp = add(mul(nn, pn), mul(tg, pt));
        if di {
            bset(st, i, VX, b(st, i, VX) - im1 * pp.x);
            bset(st, i, VY, b(st, i, VY) - im1 * pp.y);
            bset(st, i, W, b(st, i, W) - ii1 * cross(r1, pp));
        }
        if dj {
            bset(st, j, VX, b(st, j, VX) + im2 * pp.x);
            bset(st, j, VY, b(st, j, VY) + im2 * pp.y);
            bset(st, j, W, b(st, j, W) + ii2 * cross(r2, pp));
        }
    }
    // the ropes
    for k in 0..nr as usize {
        let i = *ru.add(k * RU) as usize;
        if *ru.add(k * RU + 1) == 0 || i >= n || !dynamic(fl, i) {
            *rf.add(k * RF + 5) = 0.0;
            continue;
        }
        let rot = Rot { c: b(st, i, C), s: b(st, i, S) };
        let r = rot.mul(v2(*rf.add(k * RF + 2), *rf.add(k * RF + 3)));
        let p = add(v2(b(st, i, X), b(st, i, Y)), r);
        let d = sub(p, v2(*rf.add(k * RF), *rf.add(k * RF + 1)));
        let len = sqrt32(dot(d, d));
        if len < *rf.add(k * RF + 4) - 1e-4 || len < 1e-6 {
            *rf.add(k * RF + 5) = 0.0;
            continue;
        }
        let nn = mul(d, 1.0 / len);
        let pr = *rf.add(k * RF + 5);
        let pp = mul(nn, pr);
        bset(st, i, VX, b(st, i, VX) + b(st, i, IM) * pp.x);
        bset(st, i, VY, b(st, i, VY) + b(st, i, IM) * pp.y);
        bset(st, i, W, b(st, i, W) + b(st, i, II) * cross(r, pp));
    }

    // 6. Iterations
    for _ in 0..iters {
        for k in 0..nc {
            let i = *nu.add(k * CU) as usize;
            let j = *nu.add(k * CU + 1) as usize;
            let o = k * CF;
            let di = dynamic(fl, i);
            let dj = dynamic(fl, j);
            let (im1, ii1) = if di { (b(st, i, IM), b(st, i, II)) } else { (0.0, 0.0) };
            let (im2, ii2) = if dj { (b(st, j, IM), b(st, j, II)) } else { (0.0, 0.0) };
            let p = v2(*nf.add(o + PX), *nf.add(o + PY));
            let nn = v2(*nf.add(o + NX), *nf.add(o + NY));
            let r1 = sub(p, v2(b(st, i, X), b(st, i, Y)));
            let r2 = sub(p, v2(b(st, j, X), b(st, j, Y)));
            let rel = |st: *mut f32| -> V2 {
                sub(
                    add(v2(b(st, j, VX), b(st, j, VY)), v2(-b(st, j, W) * r2.y, b(st, j, W) * r2.x)),
                    add(v2(b(st, i, VX), b(st, i, VY)), v2(-b(st, i, W) * r1.y, b(st, i, W) * r1.x)),
                )
            };
            let dv = rel(st);
            let vn = dot(dv, nn);
            let mut dpn = *nf.add(o + MN) * (-vn + *nf.add(o + BIAS));
            let pn0 = *nf.add(o + PN);
            let pn = maxf(pn0 + dpn, 0.0);
            dpn = pn - pn0;
            *nf.add(o + PN) = pn;
            let pp = mul(nn, dpn);
            if di {
                bset(st, i, VX, b(st, i, VX) - im1 * pp.x);
                bset(st, i, VY, b(st, i, VY) - im1 * pp.y);
                bset(st, i, W, b(st, i, W) - ii1 * cross(r1, pp));
            }
            if dj {
                bset(st, j, VX, b(st, j, VX) + im2 * pp.x);
                bset(st, j, VY, b(st, j, VY) + im2 * pp.y);
                bset(st, j, W, b(st, j, W) + ii2 * cross(r2, pp));
            }
            let dv = rel(st);
            let tg = v2(nn.y, -nn.x);
            let vt = dot(dv, tg);
            let mut dpt = *nf.add(o + MT) * (-vt);
            let lim = *nf.add(o + MU) * pn;
            let pt0 = *nf.add(o + PT);
            let pt = maxf(-lim, minf(lim, pt0 + dpt));
            dpt = pt - pt0;
            *nf.add(o + PT) = pt;
            let pp = mul(tg, dpt);
            if di {
                bset(st, i, VX, b(st, i, VX) - im1 * pp.x);
                bset(st, i, VY, b(st, i, VY) - im1 * pp.y);
                bset(st, i, W, b(st, i, W) - ii1 * cross(r1, pp));
            }
            if dj {
                bset(st, j, VX, b(st, j, VX) + im2 * pp.x);
                bset(st, j, VY, b(st, j, VY) + im2 * pp.y);
                bset(st, j, W, b(st, j, W) + ii2 * cross(r2, pp));
            }
        }
        for k in 0..nr as usize {
            let i = *ru.add(k * RU) as usize;
            if *ru.add(k * RU + 1) == 0 || i >= n || !dynamic(fl, i) {
                continue;
            }
            let rot = Rot { c: b(st, i, C), s: b(st, i, S) };
            let r = rot.mul(v2(*rf.add(k * RF + 2), *rf.add(k * RF + 3)));
            let p = add(v2(b(st, i, X), b(st, i, Y)), r);
            let d = sub(p, v2(*rf.add(k * RF), *rf.add(k * RF + 1)));
            let len = sqrt32(dot(d, d));
            let l0 = *rf.add(k * RF + 4);
            if len < l0 - 1e-4 || len < 1e-6 {
                continue;
            }
            let nn = mul(d, 1.0 / len);
            let vp = add(v2(b(st, i, VX), b(st, i, VY)), v2(-b(st, i, W) * r.y, b(st, i, W) * r.x));
            let rn = cross(r, nn);
            let kk = b(st, i, IM) + b(st, i, II) * rn * rn;
            if kk <= 0.0 {
                continue;
            }
            let bias = BAUMGARTE * inv_dt * maxf(0.0, len - l0 - 0.002);
            let dl = -(dot(vp, nn) + bias) / kk;
            let p0 = *rf.add(k * RF + 5);
            let p1 = minf(0.0, p0 + dl);
            *rf.add(k * RF + 5) = p1;
            let pp = mul(nn, p1 - p0);
            bset(st, i, VX, b(st, i, VX) + b(st, i, IM) * pp.x);
            bset(st, i, VY, b(st, i, VY) + b(st, i, IM) * pp.y);
            bset(st, i, W, b(st, i, W) + b(st, i, II) * cross(r, pp));
        }
    }

    // 7. The loads: each block takes the normal impulse of its contacts. The source of a block is
    // the block that gave it the largest impulse of this step.
    for k in 0..nc {
        let i = *nu.add(k * CU) as usize;
        let j = *nu.add(k * CU + 1) as usize;
        let pn = *nf.add(k * CF + PN);
        bset(st, i, JACC, b(st, i, JACC) + pn);
        bset(st, j, JACC, b(st, j, JACC) + pn);
        bset(st, i, JSTEP, b(st, i, JSTEP) + pn);
        bset(st, j, JSTEP, b(st, j, JSTEP) + pn);
        if pn > *isl.add(j) {
            *isl.add(j) = pn;
            if dynamic(fl, i) {
                *src.add(j) = i as u32;
            }
        }
        if pn > *isl.add(i) {
            *isl.add(i) = pn;
            if dynamic(fl, j) {
                *src.add(i) = j as u32;
            }
        }
    }
    for k in 0..nr as usize {
        *rf.add(k * RF + 6) += absf(*rf.add(k * RF + 5));
    }

    // 8. Move
    for i in 0..n {
        if !dynamic(fl, i) {
            continue;
        }
        let mut vx = b(st, i, VX);
        let mut vy = b(st, i, VY);
        let v2s = vx * vx + vy * vy;
        if v2s > V_MAX * V_MAX {
            let k = V_MAX / sqrt32(v2s);
            vx *= k;
            vy *= k;
            bset(st, i, VX, vx);
            bset(st, i, VY, vy);
        }
        let mut w = b(st, i, W);
        if absf(w) > 60.0 {
            w = if w > 0.0 { 60.0 } else { -60.0 };
            bset(st, i, W, w);
        }
        bset(st, i, X, b(st, i, X) + vx * dt);
        bset(st, i, Y, b(st, i, Y) + vy * dt);
        let th = w * dt;
        let cd = 1.0 - 0.5 * th * th;
        let sd = th - th * th * th / 6.0;
        let c = b(st, i, C);
        let s = b(st, i, S);
        let mut c1 = c * cd - s * sd;
        let mut s1 = s * cd + c * sd;
        let l = sqrt32(c1 * c1 + s1 * s1);
        if l > 0.0 {
            c1 /= l;
            s1 /= l;
        }
        bset(st, i, C, c1);
        bset(st, i, S, s1);
        if vx * vx + vy * vy < REST_V2 && w * w < REST_W2 {
            bset(st, i, SLP, b(st, i, SLP) + dt);
        } else {
            bset(st, i, SLP, 0.0);
        }
    }

    // 9. Sleep in islands: the blocks that touch each other sleep together
    for i in 0..n {
        *par.add(i) = i as u32;
        *isl.add(i) = 1.0e9;
    }
    for k in 0..nc {
        let i = *nu.add(k * CU);
        let j = *nu.add(k * CU + 1);
        if dynamic(fl, i as usize) && dynamic(fl, j as usize) {
            let a = find(par, i);
            let c = find(par, j);
            if a != c {
                *par.add(a as usize) = c;
            }
        }
    }
    for i in 0..n {
        if !dynamic(fl, i) {
            continue;
        }
        let r = find(par, i as u32) as usize;
        *isl.add(r) = minf(*isl.add(r), b(st, i, SLP));
    }
    for i in 0..n {
        if !dynamic(fl, i) {
            continue;
        }
        let r = find(par, i as u32) as usize;
        if *isl.add(r) >= sleep_s {
            *fl.add(i) &= !AWAKE;
            bset(st, i, VX, 0.0);
            bset(st, i, VY, 0.0);
            bset(st, i, W, 0.0);
        }
    }

    // 10. Keep the contacts for the next step
    for k in 0..nc {
        for q in 0..CU {
            *cu.add(k * CU + q) = *nu.add(k * CU + q);
        }
        for q in 0..CF {
            *cf.add(k * CF + q) = *nf.add(k * CF + q);
        }
    }
    *ncache = nc as u32;
    nc as u32
}

// ---------------------------------------------------------------------------------------------
// Boop's soft body against the blocks
// ---------------------------------------------------------------------------------------------

/// Boop's vertices against the blocks, one substep. Each vertex inside a block goes out by the
/// shortest way, and the vertex and the block share an impulse (the block's mass and turn at the
/// contact point, a bounce `e` over 0.35 m/s, friction `mu`). A sleeping block is fixed for a
/// slow touch (he rests on it) and wakes for a closing speed over `wake_v`.
///
/// `alive`: one byte for each vertex (0: a torn limb, not here), or 0. `out` (4 n + 2): for each
/// block the impulse of this substep and the impulse-weighted contact point (x, y) and the count
/// of vertices; then the top of a surface that holds him up (-1e9: none) and the count of
/// contacts. `gain`: the load of his hit on a block counts this much (the brace's smash).
/// Returns the number of vertex contacts.
#[no_mangle]
pub unsafe extern "C" fn wk_boop(
    pos: *mut f32,
    vel: *mut f32,
    vm: *const f32,
    alive: *const u8,
    nv: u32,
    st: *mut f32,
    fl: *mut u32,
    src: *mut u32,
    n: u32,
    e: f32,
    mu: f32,
    wake_v: f32,
    gain: f32,
    out: *mut f32,
) -> u32 {
    let nv = nv as usize;
    let n = n as usize;
    for k in 0..(4 * n + 2) {
        *out.add(k) = 0.0;
    }
    *out.add(4 * n) = -1.0e9;
    if nv == 0 {
        return 0;
    }
    let mut x0 = 1.0e30f32;
    let mut x1 = -1.0e30f32;
    let mut y0 = 1.0e30f32;
    let mut y1 = -1.0e30f32;
    for v in 0..nv {
        if !alive.is_null() && *alive.add(v) == 0 {
            continue;
        }
        let px = *pos.add(3 * v);
        let py = *pos.add(3 * v + 1);
        x0 = minf(x0, px);
        x1 = maxf(x1, px);
        y0 = minf(y0, py);
        y1 = maxf(y1, py);
    }
    let mut total = 0u32;
    let mut sup = -1.0e9f32;
    for bi in 0..n {
        let f = *fl.add(bi);
        if f & ALIVE == 0 || f & NOBOOP != 0 {
            continue;
        }
        let bx = b(st, bi, X);
        let by = b(st, bi, Y);
        let hx = b(st, bi, HX);
        let hy = b(st, bi, HY);
        let rr = sqrt32(hx * hx + hy * hy) + 0.01;
        if x1 < bx - rr || x0 > bx + rr || y1 < by - rr || y0 > by + rr {
            continue;
        }
        let c = b(st, bi, C);
        let s = b(st, bi, S);
        let is_static = f & STATIC != 0;
        let mut dynb = !is_static && f & AWAKE != 0;
        let mut jsum = 0.0f32;
        let mut jx = 0.0f32;
        let mut jy = 0.0f32;
        let mut cnt = 0u32;
        for v in 0..nv {
            if !alive.is_null() && *alive.add(v) == 0 {
                continue;
            }
            let px = *pos.add(3 * v);
            let py = *pos.add(3 * v + 1);
            let dx = px - bx;
            let dy = py - by;
            if absf(dx) > rr || absf(dy) > rr {
                continue;
            }
            let lx = c * dx + s * dy;
            let ly = -s * dx + c * dy;
            let pxp = hx - absf(lx);
            let pyp = hy - absf(ly);
            if pxp <= 0.0 || pyp <= 0.0 {
                continue;
            }
            let (nlx, nly, pen) = if pxp < pyp {
                (if lx >= 0.0 { 1.0 } else { -1.0 }, 0.0, pxp)
            } else {
                (0.0, if ly >= 0.0 { 1.0 } else { -1.0 }, pyp)
            };
            let nx = c * nlx - s * nly;
            let ny = s * nlx + c * nly;
            let qx = px + nx * pen;
            let qy = py + ny * pen;
            *pos.add(3 * v) = qx;
            *pos.add(3 * v + 1) = qy;
            total += 1;
            cnt += 1;
            if ny > 0.6 {
                sup = maxf(sup, qy);
            }
            let rx = qx - bx;
            let ry = qy - by;
            let w = b(st, bi, W);
            let (svx, svy) = if dynb { (b(st, bi, VX) - w * ry, b(st, bi, VY) + w * rx) } else { (0.0, 0.0) };
            let vx = *vel.add(3 * v);
            let vy = *vel.add(3 * v + 1);
            let rvn = (vx - svx) * nx + (vy - svy) * ny;
            if rvn >= 0.0 {
                continue;
            }
            if !dynb && !is_static && -rvn > wake_v {
                // a hit wakes a sleeping block
                *fl.add(bi) |= AWAKE;
                bset(st, bi, SLP, 0.0);
                dynb = true;
            }
            let mi = *vm.add(v);
            if mi <= 0.0 {
                continue;
            }
            let rn = rx * ny - ry * nx;
            let (imb, iib) = if dynb { (b(st, bi, IM), b(st, bi, II)) } else { (0.0, 0.0) };
            let kk = 1.0 / mi + imb + iib * rn * rn;
            let ee = if rvn < -0.35 { e } else { 0.0 };
            let j = -(1.0 + ee) * rvn / kk;
            let mut nvx = vx + j * nx / mi;
            let mut nvy = vy + j * ny / mi;
            if dynb {
                bset(st, bi, VX, b(st, bi, VX) - j * nx * imb);
                bset(st, bi, VY, b(st, bi, VY) - j * ny * imb);
                bset(st, bi, W, w - iib * rn * j);
            }
            // friction
            let w2 = b(st, bi, W);
            let (svx2, svy2) = if dynb { (b(st, bi, VX) - w2 * ry, b(st, bi, VY) + w2 * rx) } else { (0.0, 0.0) };
            let tx = -ny;
            let ty = nx;
            let vt = (nvx - svx2) * tx + (nvy - svy2) * ty;
            let rt = rx * ty - ry * tx;
            let kt = 1.0 / mi + imb + iib * rt * rt;
            let mut jt = -vt / kt;
            let lim = mu * j;
            jt = maxf(-lim, minf(lim, jt));
            nvx += jt * tx / mi;
            nvy += jt * ty / mi;
            if dynb {
                bset(st, bi, VX, b(st, bi, VX) - jt * tx * imb);
                bset(st, bi, VY, b(st, bi, VY) - jt * ty * imb);
                bset(st, bi, W, b(st, bi, W) - iib * rt * jt);
            }
            *vel.add(3 * v) = nvx;
            *vel.add(3 * v + 1) = nvy;
            jsum += j;
            jx += j * qx;
            jy += j * qy;
        }
        if cnt > 0 {
            *out.add(4 * bi) = jsum;
            *out.add(4 * bi + 1) = jx;
            *out.add(4 * bi + 2) = jy;
            *out.add(4 * bi + 3) = cnt as f32;
            if jsum > 0.0 {
                bset(st, bi, JACC, b(st, bi, JACC) + jsum * gain);
                bset(st, bi, JSTEP, b(st, bi, JSTEP) + jsum * gain);
                if jsum > 0.05 {
                    *src.add(bi) = SRC_BOOP;
                }
            }
        }
    }
    *out.add(4 * n) = sup;
    *out.add(4 * n + 1) = total as f32;
    total
}
