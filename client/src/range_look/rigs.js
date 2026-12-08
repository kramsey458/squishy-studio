/**
 * The Range's look: the near lane. Everything that Boop can hit is clean, solid, bevelled 3D with
 * real scale and a material that reads at a glance.
 *
 * This module dresses what client/src/range_view.js builds: it keeps the view's own objects (the
 * view moves them: the pouch, the bands, the cannon's plate and coil) and changes their shape and
 * material, and it adds the parts that give a rig its mass (a foot, braces, bands, bolts, the frame
 * that holds a piece that floats). It changes no size that the physics knows.
 */

import * as THREE from "../../vendor/three/three.module.min.js";
import { LOOK_U, glass, lookPatch, mesh, roundedBox, roundedCylinder, setLookEnv, solid } from "./materials.js";
import { MATERIALS } from "./palette.js";
import { LANE_HALF_Z } from "./world.js";

const DEPTH = 1.0; // the pieces' depth across the lane (range_view.js)
const BACK_Z = -(LANE_HALF_Z + 0.22); // the frames that hold a floating piece stand behind the lane

const _adopted = new Set();
/** Take a material that the view owns (it changes its colour) into the look's light. */
function adopt(mat, { rough = null, metal = null, env = 0.6, tint = false } = {}) {
  if (!mat || _adopted.has(mat)) return mat;
  _adopted.add(mat);
  if (rough != null) mat.roughness = rough;
  if (metal != null) mat.metalness = metal;
  mat.envMapIntensity = env;
  lookPatch(mat, {
    key: tint ? "adoptT" : "adopt",
    haze: false,
    extra: tint ? { color: `diffuseColor.rgb = mix(vec3(dot(diffuseColor.rgb, vec3(0.3, 0.6, 0.1))), diffuseColor.rgb, 0.82) * 0.86;` } : null,
  });
  return mat;
}

let _envNow = null;
export function setRigEnv(tex) {
  _envNow = tex;
  for (const m of _adopted) {
    if (m.isMeshStandardMaterial) {
      m.envMap = tex;
      m.needsUpdate = true;
    }
  }
  setLookEnv(tex);
}

function shadowTexture() {
  const c = document.createElement("canvas");
  c.width = 128;
  c.height = 128;
  const g = c.getContext("2d");
  const img = g.createImageData(128, 128);
  for (let y = 0; y < 128; y++) {
    for (let x = 0; x < 128; x++) {
      const u = Math.abs(x / 127 - 0.5) * 2;
      const v = Math.abs(y / 127 - 0.5) * 2;
      const fx = 1 - Math.min(1, Math.max(0, (u - 0.25) / 0.75));
      const fy = 1 - Math.min(1, Math.max(0, (v - 0.35) / 0.65));
      const a = fx * fx * (3 - 2 * fx) * (fy * fy * (3 - 2 * fy));
      const o = 4 * (y * 128 + x);
      img.data[o] = img.data[o + 1] = img.data[o + 2] = 255;
      img.data[o + 3] = Math.round(255 * a);
    }
  }
  g.putImageData(img, 0, 0);
  return new THREE.CanvasTexture(c);
}

/** A half pipe along x (open toward the camera), with a wall's thickness. */
function halfPipe(rIn, rOut, len) {
  const s = new THREE.Shape();
  const n = 20;
  for (let i = 0; i <= n; i++) {
    const a = -Math.PI / 2 + (i / n) * Math.PI;
    const x = Math.cos(a) * rOut;
    const y = Math.sin(a) * rOut;
    if (i === 0) s.moveTo(x, y);
    else s.lineTo(x, y);
  }
  for (let i = n; i >= 0; i--) {
    const a = -Math.PI / 2 + (i / n) * Math.PI;
    s.lineTo(Math.cos(a) * rIn, Math.sin(a) * rIn);
  }
  const g = new THREE.ExtrudeGeometry(s, { depth: len, bevelEnabled: true, bevelSize: 0.004, bevelThickness: 0.004, bevelSegments: 1, curveSegments: 4 });
  g.rotateY(Math.PI / 2); // the extrusion runs along x, the solid half lies at z < 0
  return g;
}

/** A bar from a to b (a square section with a bevel). */
function bar(a, b, w, d, mat, r = 0.012) {
  const len = a.distanceTo(b);
  const m = mesh(roundedBox(w, len, d, r, 1), mat);
  m.position.copy(a).add(b).multiplyScalar(0.5);
  m.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), b.clone().sub(a).normalize());
  return m;
}

function bolt(x, y, z, mat, r = 0.014, axis = "z") {
  const g = new THREE.CylinderGeometry(r, r, 0.02, 6);
  if (axis === "z") g.rotateX(Math.PI / 2);
  const m = mesh(g, mat, { cast: false });
  m.position.set(x, y, z);
  return m;
}

export class LookRigs {
  /** @param {import("../range_view.js").RangeView} view */
  constructor(view) {
    this.view = view;
    this.mats = {};
    this.aoTex = shadowTexture();
    this.aoMat = new THREE.MeshBasicMaterial({ map: this.aoTex, color: 0x10182c, transparent: true, opacity: 0.4, depthWrite: false, toneMapped: false });
    this.aoMat.polygonOffset = true;
    this.aoMat.polygonOffsetFactor = -2;
    this.aoMat.polygonOffsetUnits = -2;
    this.aos = [];
    this._debrisGeo = null;
    this._dressLaunchers();
    this._dressMarkers();
    this._dressGear();
  }

  /** One shared material of the look for a material name (static pieces: the pattern keeps its direction). */
  mat(name, opts = {}) {
    const key = `${name}|${opts.key || ""}`;
    if (!this.mats[key]) this.mats[key] = name === "glass" ? glass() : solid(name, opts);
    return this.mats[key];
  }

  // ---- A stage's pieces ---------------------------------------------------------

  /** Dress the rig that the view just built (range_view.js setLevel). */
  dressLevel(level) {
    const view = this.view;
    const rows = new Map((level?.pieces || []).map((pc) => [pc.id, pc]));
    this.aos = [];
    const floorY = view.rigY;
    for (const it of view.items.values()) {
      const pc = rows.get(it.id) || {};
      const prm = pc.params || {};
      const g = it.group;
      if (it.kind === "plank" || it.kind === "barrier") this._slab(it, prm);
      else if (it.kind === "foam") this._foam(it);
      else if (it.kind === "pad") this._pad(it);
      else if (it.kind === "target") this._bell(it);
      else this._boxes(g, it.mat);
      // What holds a piece that floats, and the dark where a piece meets the floor
      g.updateMatrixWorld(true);
      const box = new THREE.Box3().setFromObject(it.mesh);
      if (it.kind === "plank" || it.kind === "barrier") {
        if (box.min.y > floorY + 0.25) this._frame(it, box, floorY);
        else this._contact(it, box, floorY);
      } else if (it.kind === "foam" || it.kind === "pad") this._contact(it, box, floorY);
    }
  }

  /** A plank or a barrier: a bevelled slab in its material, with the detail of that material. */
  _slab(it, prm) {
    const box = it.mesh;
    const p = box.geometry.parameters || {};
    const L = p.width || it.len;
    const w = p.height || 0.24;
    const d = p.depth || DEPTH;
    const name = MATERIALS[it.mat] ? it.mat : "concrete";
    box.geometry.dispose();
    box.material.map?.dispose?.();
    box.material.dispose();
    const g = it.group;
    if (name === "glass") {
      box.geometry = roundedBox(L, w * 0.5, d - 0.04, 0.012, 1);
      box.material = this.mat("glass");
      box.castShadow = false;
      box.renderOrder = 2;
      // A frame of pale metal round the pane, with a bar across it each metre
      const fm = this.mat("cream", { bump: 0 });
      for (const sz of [-1, 1]) {
        const rail = mesh(roundedBox(L + 0.04, w * 0.82, 0.05, 0.01, 1), fm);
        rail.position.set(0, box.position.y, sz * (d / 2 - 0.02));
        g.add(rail);
      }
      const n = Math.max(1, Math.round(L / 1.0));
      for (let k = 0; k <= n; k++) {
        const mull = mesh(roundedBox(0.05, w * 0.82, d, 0.01, 1), fm);
        mull.position.set(-L / 2 + (k / n) * L, box.position.y, 0);
        g.add(mull);
      }
    } else if (name === "steel") {
      // An I beam: two flanges and a web, with a stiffener each metre
      box.geometry = roundedBox(L, w, d * 0.16, 0.008, 1);
      box.material = this.mat("steel");
      const sm = this.mat("steel");
      for (const sy of [-1, 1]) {
        const fl = mesh(roundedBox(L, w * 0.2, d, 0.01, 1), sm);
        fl.position.set(0, box.position.y + sy * w * 0.4, 0);
        g.add(fl);
      }
      const n = Math.max(1, Math.round(L / 1.0));
      for (let k = 0; k <= n; k++) {
        const rib = mesh(roundedBox(0.03, w * 0.62, d * 0.9, 0.006, 1), sm);
        rib.position.set(-L / 2 + 0.03 + (k / n) * (L - 0.06), box.position.y, 0);
        g.add(rib);
      }
    } else if (name === "cardboard") {
      box.geometry = roundedBox(L, w, d, 0.012, 1);
      box.material = this._cardboard(w);
      // Packing tape round the board
      const tape = this.mat("cream", { bump: 0, tones: { shade: 0x9c865c, base: 0xd9c492, lit: 0xf4e8c4 }, key: "tape" });
      for (const fx of [-0.3, 0.3]) {
        const t = mesh(roundedBox(0.085, w + 0.01, d + 0.01, 0.004, 1), tape, { cast: false });
        t.position.set(fx * L, box.position.y, 0);
        g.add(t);
      }
    } else {
      const r = name === "concrete" ? 0.03 : name === "brick" ? 0.012 : 0.016;
      box.geometry = roundedBox(L, w, d, r, 1);
      box.material = this.mat(name);
      if (name === "wood") {
        // Two battens and their bolts across the boards
        const bm = this.mat("timber");
        const im = this.mat("iron", { bump: 0 });
        for (const fx of [-0.32, 0.32]) {
          const b = mesh(roundedBox(0.11, w + 0.05, d * 0.96, 0.012, 1), bm);
          b.position.set(fx * L, box.position.y, 0);
          g.add(b);
          for (const z of [-0.3, 0.3]) g.add(bolt(fx * L, box.position.y, z, im, 0.016, "y"));
        }
      } else if (name === "concrete" && prm.w >= 0.3) {
        // A cast edge: a pale chamfer strip at each end
        const cap = mesh(roundedBox(0.06, w + 0.03, d + 0.03, 0.01, 1), this.mat("concrete"));
        cap.position.set(L / 2 - 0.03, box.position.y, 0);
        g.add(cap);
      }
    }
    box.castShadow = name !== "glass";
    box.receiveShadow = true;
  }

  /** Corrugated board: kraft liners on the broad faces, the flutes on the edge that the camera sees. */
  _cardboard(w) {
    const key = `cardboard|${w.toFixed(3)}`;
    if (this.mats[key]) return this.mats[key];
    const walls = Math.max(2, Math.round(w / 0.08));
    const m = solid("cardboard", {
      space: "object",
      key: "corr",
      extra: {
        uniforms: { uCorr: { value: new THREE.Vector3(w, walls, 0.034) } },
        pars: `uniform vec3 uCorr;`,
        lum: `{
  // The edge across the lane: the board's own section (liners and flutes)
  vec3 lookFn = normalize(cross(dFdx(vLookOp), dFdy(vLookOp)));
  float lookEdgeZ = smoothstep(0.75, 0.95, abs(lookFn.z));
  float lookT = (vLookOp.y / uCorr.x + 0.5) * uCorr.y;
  float lookCell = fract(lookT);
  float lookLiner = 1.0 - smoothstep(0.05, 0.11, min(lookCell, 1.0 - lookCell));
  float lookWave = 0.5 + 0.34 * sin(vLookOp.x * 6.2832 / uCorr.z + floor(lookT) * 1.7);
  float lookNear = 1.0 - smoothstep(0.12, 0.3, fwidth(vLookOp.x) / uCorr.z);
  float lookFlute = (1.0 - smoothstep(0.07, 0.15, abs(lookCell - lookWave))) * lookNear;
  float lookSec = mix(mix(0.4, 0.12, lookNear), 0.62, max(lookFlute, lookLiner));
  lookSec = mix(lookSec, 0.8, lookLiner * 0.6);
  lookL = mix(lookL, lookSec, lookEdgeZ);
}`,
      },
    });
    this.mats[key] = m;
    return m;
  }

  _foam(it) {
    const box = it.mesh;
    const p = box.geometry.parameters || {};
    box.geometry.dispose();
    box.material.dispose();
    box.geometry = roundedBox(p.width, p.height, p.depth || DEPTH, 0.09, 3);
    box.material = this.mat("foam");
    box.castShadow = true;
    box.receiveShadow = true;
    // The old dotted plane goes: the foam's own picture carries its quilt
    for (const ch of it.group.children) if (ch !== box && ch.isMesh && ch.material?.isMeshBasicMaterial) ch.visible = false;
  }

  _pad(it) {
    const [base, top] = it.group.children;
    if (base?.isMesh) {
      const p = base.geometry.parameters || {};
      base.geometry.dispose();
      base.geometry = roundedBox(p.width, p.height, p.depth, 0.012, 1);
      base.material.dispose();
      base.material = this.mat("rubber");
      base.castShadow = true;
      base.receiveShadow = true;
    }
    if (top?.isMesh) {
      const p = top.geometry.parameters || {};
      top.geometry.dispose();
      top.geometry = roundedBox(p.width, Math.max(0.04, p.height), p.depth, 0.014, 2);
      top.material.dispose();
      top.material = this.mat("pad", { bump: 0 });
      top.receiveShadow = true;
    }
  }

  _bell(it) {
    it.mesh.material.dispose();
    it.mesh.material = this.mat("brass", { space: "object", bump: 0, key: "bell" });
    it.mesh.material.side = THREE.DoubleSide;
    this._boxes(it.group, "steel", [it.mesh]);
  }

  /** Any raw box left in ``group``: a bevelled one in ``name``. */
  _boxes(group, name, skip = []) {
    group.traverse((o) => {
      if (!o.isMesh || skip.includes(o) || o.geometry?.type !== "BoxGeometry" || !o.material?.isMeshStandardMaterial) return;
      const p = o.geometry.parameters;
      o.geometry.dispose();
      o.geometry = roundedBox(p.width, p.height, p.depth, Math.min(0.012, 0.25 * Math.min(p.width, p.height, p.depth)), 1);
      o.material = this.mat(MATERIALS[name] ? name : "concrete");
      o.castShadow = true;
      o.receiveShadow = true;
    });
  }

  /** The dark where a piece meets the floor (a baked contact shade, no screen pass). */
  _contact(it, box, floorY) {
    const w = box.max.x - box.min.x;
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w + 0.7, DEPTH + 0.75), this.aoMat);
    m.rotation.x = -Math.PI / 2;
    m.position.set((box.min.x + box.max.x) / 2, floorY + 0.004, 0);
    m.renderOrder = 1;
    this.view.rigGroup.add(m);
    this.aos.push({ m, it });
  }

  /** A steel frame behind the lane that holds a piece that floats: posts from the ground and an arm to the piece. */
  _frame(it, box, floorY) {
    const sm = this.mat("cream", { bump: 0, key: "frame" });
    const w = box.max.x - box.min.x;
    const n = w > 2.5 ? Math.max(2, Math.round(w / 4) + 1) : 1;
    const top = Math.min(box.max.y, box.min.y + 1.2);
    const g = new THREE.Group();
    for (let k = 0; k < n; k++) {
      const x = n === 1 ? (box.min.x + box.max.x) / 2 : box.min.x + 0.12 + (k / (n - 1)) * (w - 0.24);
      // The frame casts no shadow: a thin post made a dark tuft in the grass with no clear cause (round 5)
      const post = mesh(roundedBox(0.09, top - floorY + 0.1, 0.09, 0.012, 1), sm, { cast: false });
      post.position.set(x, (top + floorY) / 2 - 0.02, BACK_Z);
      const arm = mesh(roundedBox(0.08, 0.08, -BACK_Z - DEPTH / 2 + 0.14, 0.012, 1), sm, { cast: false });
      arm.position.set(x, Math.min(top - 0.08, box.min.y + 0.1), (BACK_Z - DEPTH / 2) / 2);
      const foot = mesh(roundedBox(0.34, 0.05, 0.34, 0.01, 1), sm);
      foot.position.set(x, floorY - 0.045, BACK_Z);
      g.add(post, arm, foot);
    }
    this.view.rigGroup.add(g);
  }

  /** Each frame: a contact shade shows only while its piece stands. */
  sync() {
    for (const a of this.aos) a.m.visible = a.it.group.visible;
  }

  // ---- The launchers --------------------------------------------------------------

  _dressLaunchers() {
    const v = this.view;
    const timber = solid("timber", { space: "object", key: "o" });
    const iron = solid("iron", { space: "object", bump: 0, key: "o" });
    const steel = solid("steel", { space: "object", bump: 0, key: "o" });
    const brass = solid("brass", { space: "object", bump: 0, key: "o" });
    const leather = solid("leather", { space: "object", bump: 0.6, key: "o" });
    const enamel = solid("enamel", { space: "object", bump: 0, key: "o" });
    const rubber = solid("rubber", { space: "object", bump: 0, key: "o" });
    const V = (x, y, z) => new THREE.Vector3(x, y, z);

    // ---- The sling: an oak fork on an iron foot, brass caps, latex bands, a leather pouch
    const keep = new Set([...v.straps, v.pouch, ...v.slingMarks]);
    for (const ch of v.sling.children) if (!keep.has(ch)) ch.visible = false;
    const tips = v.slingTips;
    const z = tips[0].z;
    const x0 = 0.5 * (tips[0].x + tips[1].x);
    const fork = V(x0, 0.34, z);
    const sl = new THREE.Group();
    sl.name = "look-sling";
    const foot = mesh(roundedBox(0.56, 0.05, 0.4, 0.012, 1), iron);
    foot.position.set(x0, 0.025, z);
    const plinth = mesh(roundedBox(0.3, 0.09, 0.26, 0.02, 1), timber);
    plinth.position.set(x0, 0.095, z);
    const stem = mesh(roundedBox(0.105, 0.26, 0.105, 0.022, 2), timber);
    stem.position.set(x0, 0.24, z);
    sl.add(foot, plinth, stem);
    for (const sx of [-1, 1]) {
      sl.add(bar(V(x0 + sx * 0.21, 0.06, z), V(x0 + sx * 0.035, 0.27, z), 0.05, 0.06, timber, 0.012));
      for (const sz of [-1, 1]) sl.add(bolt(x0 + sx * 0.22, 0.056, z + sz * 0.14, steel, 0.018, "y"));
    }
    for (const tip of tips) {
      sl.add(bar(fork, tip.clone(), 0.074, 0.088, timber, 0.02));
      // A brass cap on the tip, with the band's pin
      const dir = tip.clone().sub(fork).normalize();
      const cap = mesh(roundedCylinder(0.05, 0.085, 0.012, 14), brass);
      cap.position.copy(tip).addScaledVector(dir, 0.01);
      cap.quaternion.setFromUnitVectors(V(0, 1, 0), dir);
      const pin = mesh(new THREE.CylinderGeometry(0.014, 0.014, 0.16, 8).rotateX(Math.PI / 2), steel, { cast: false });
      pin.position.copy(tip).add(V(0, 0, 0.04));
      sl.add(cap, pin);
    }
    // An iron band round the fork's crotch
    const yoke = mesh(roundedBox(0.19, 0.075, 0.13, 0.014, 1), iron);
    yoke.position.copy(fork).add(V(0, 0.015, 0));
    sl.add(yoke, bolt(x0 - 0.05, fork.y + 0.015, z + 0.07, brass, 0.013), bolt(x0 + 0.05, fork.y + 0.015, z + 0.07, brass, 0.013));
    v.sling.add(sl);
    // The bands (the view stretches and colours them): flat latex
    for (const s of v.straps) {
      s.geometry.dispose();
      s.geometry = roundedBox(1, 0.016, 0.05, 0.006, 1);
      s.castShadow = false;
    }
    adopt(v.band.material, { rough: 0.48, metal: 0, env: 0.5, tint: true });
    // The pouch: a leather cradle, curved, with a rim
    v.pouch.geometry.dispose();
    const pg = roundedBox(0.2, 0.03, 0.16, 0.012, 2);
    const pp = pg.attributes.position;
    for (let i = 0; i < pp.count; i++) pp.setY(i, pp.getY(i) + 2.2 * pp.getX(i) * pp.getX(i) + 0.8 * pp.getZ(i) * pp.getZ(i));
    pg.computeVertexNormals();
    v.pouch.geometry = pg;
    v.pouch.material.dispose();
    v.pouch.material = leather;
    v.pouch.castShadow = true;
    for (const m of v.slingMarks) {
      m.geometry.dispose();
      m.geometry = roundedBox(0.125, 0.04, 0.125, 0.01, 1);
      adopt(m.material, { rough: 0.4, metal: 0.3, tint: true });
    }

    // ---- The spring cannon: an enamelled steel trough on a trunnion, an iron pedestal
    const C = v.seat.cannon;
    const cn = new THREE.Group();
    cn.name = "look-cannon";
    const post = v.cannonPost;
    post.geometry.dispose();
    post.geometry = new THREE.CylinderGeometry(0.052, 0.052, 1, 18);
    post.material = steel;
    post.castShadow = true;
    const pz = post.position.z;
    for (const ch of v.cannon.children) if (ch !== post && ch !== v.cannonMount) ch.visible = false;
    const base = mesh(roundedBox(0.66, 0.06, 0.5, 0.014, 1), iron);
    base.position.set(C.pivot[0], 0.03, pz + 0.06);
    const sock = mesh(roundedCylinder(0.1, 0.24, 0.02, 18), iron);
    sock.position.set(C.pivot[0], 0.18, pz);
    const web = mesh(roundedBox(0.5, 0.16, 0.05, 0.012, 1), iron);
    web.position.set(C.pivot[0], 0.14, pz);
    cn.add(base, sock, web);
    for (const sx of [-1, 1]) for (const sz of [-1, 1]) cn.add(bolt(C.pivot[0] + sx * 0.27, 0.064, pz + 0.06 + sz * 0.19, steel, 0.02, "y"));
    v.cannon.add(cn);
    // On the pivot: the barrel, its bands, the breech, the trunnion pin
    const pv = v.cannonPivot;
    const own = new Set([v.cannonPlate, v.cannonCoil, v.cannonRim.parent, ...v.cannonMarks]);
    for (const ch of pv.children) if (!own.has(ch)) ch.visible = false;
    const len = C.back_m + C.front_m;
    const R = C.radius_m;
    const barrel = mesh(halfPipe(R, R + 0.022, len), enamel);
    barrel.position.x = -C.back_m;
    pv.add(barrel);
    for (const fx of [0.06, 0.42, 0.78]) {
      const band = mesh(halfPipe(R + 0.018, R + 0.04, 0.05), steel);
      band.position.x = -C.back_m + fx * (len - 0.05);
      pv.add(band);
    }
    const breech = mesh(roundedCylinder(R + 0.03, 0.09, 0.016, 28).rotateZ(-Math.PI / 2), steel);
    breech.position.x = -C.back_m - 0.03;
    const nut = mesh(new THREE.CylinderGeometry(0.075, 0.075, 0.05, 6).rotateZ(-Math.PI / 2), brass);
    nut.position.x = -C.back_m - 0.095;
    const pin = mesh(new THREE.CylinderGeometry(0.045, 0.045, 0.2, 14).rotateX(Math.PI / 2), steel);
    pin.position.set(0, 0, -R - 0.1);
    const cheek = mesh(roundedCylinder(0.085, 0.05, 0.01, 18).rotateX(Math.PI / 2), iron);
    cheek.position.set(0, 0, -R - 0.045);
    pv.add(breech, nut, pin, cheek);
    // The plate at his feet: a piston head with a rubber face
    v.cannonPlate.geometry.dispose();
    v.cannonPlate.geometry = roundedCylinder(R * 0.78, 0.05, 0.012, 24);
    v.cannonPlate.material.dispose();
    v.cannonPlate.material = rubber;
    const face = mesh(roundedCylinder(R * 0.6, 0.02, 0.006, 24), steel, { cast: false });
    face.position.y = -0.03;
    v.cannonPlate.add(face);
    adopt(v.cannonCoilMat, { rough: 0.3, metal: 0.9, env: 1.0 });
    v.cannonCoil.castShadow = true;
    adopt(v.cannonRim.material, { rough: 0.4, metal: 0.3, tint: true });
    for (const g of v.cannonMarks) adopt(g.userData.mesh.material, { rough: 0.4, metal: 0.3, tint: true });
    v.sling.traverse((o) => o.isMesh && (o.receiveShadow = true));
    v.cannon.traverse((o) => o.isMesh && (o.receiveShadow = true));
  }

  // ---- The height posts and the pennants -------------------------------------------

  _dressMarkers() {
    const v = this.view;
    // A ranging pole: bands of one metre in cream and red oxide, a thin ring at each half metre.
    // The bands carry the height with no number, so the old tick bars go.
    this.poleY = { value: 0 };
    const pole = solid("cream", {
      bump: 0,
      macro: 0.06,
      key: "pole",
      extra: {
        pars: `uniform float uPoleY;`,
        uniforms: { uPoleY: this.poleY },
        color: `{
  float lookM = vLookWp.y - uPoleY;
  vec3 lookOx = lookRamp(vec3(0.112, 0.023, 0.014), vec3(0.332, 0.068, 0.037), vec3(0.62, 0.235, 0.133), 0.55);
  // A ring of red oxide at each metre, and a longer band at the fifth metre
  float lookRing = 1.0 - smoothstep(0.035, 0.045, abs(fract(lookM + 0.5) - 0.5));
  float lookFive = 1.0 - smoothstep(0.14, 0.15, abs(lookM - 5.0));
  diffuseColor.rgb = mix(diffuseColor.rgb, lookOx, max(lookRing, lookFive) * 0.9);
}`,
      },
    });
    this.poleMat = pole;
    v.postMesh.geometry.dispose();
    v.postMesh.geometry = new THREE.CylinderGeometry(0.024, 0.024, 9, 10);
    v.postMesh.material.dispose();
    v.postMesh.material = pole;
    v.tickMesh.visible = false;
    v.halfMesh.visible = false;
    const cream = solid("cream", { bump: 0, key: "pen" });
    for (const g of v.pennants) {
      g.traverse((o) => {
        if (!o.isMesh) return;
        if (o.geometry.type === "BoxGeometry") {
          o.geometry.dispose();
          o.geometry = new THREE.CylinderGeometry(0.034, 0.034, 9.2, 10);
          o.material = cream;
        } else adopt(o.material, { rough: 0.85, metal: 0, tint: true });
      });
    }
  }

  setFloor(y) {
    this.poleY.value = y;
  }

  _dressGear() {
    const v = this.view;
    for (const m of [v.helmet, v.helmetStripe, v.vest, ...v.knees]) adopt(m.material, { rough: 0.42, metal: 0.05, env: 0.7 });
  }

  // ---- Debris: the shape of its material ---------------------------------------------

  _debrisGeos() {
    if (this._debrisGeo) return this._debrisGeo;
    let s = 99;
    const R = () => {
      s = (Math.imul(s, 1103515245) + 12345) >>> 0;
      return s / 4294967296;
    };
    const jitter = (g, a) => {
      const p = g.attributes.position;
      for (let i = 0; i < p.count; i++) {
        // A vertex keeps its place by its position, so the faces stay closed
        const h = Math.sin(p.getX(i) * 91.7 + p.getY(i) * 47.3 + p.getZ(i) * 13.1) * 43758.5;
        const r = h - Math.floor(h);
        p.setXYZ(i, p.getX(i) * (1 + a * (r - 0.5)), p.getY(i), p.getZ(i) * (1 + a * (0.5 - r)));
      }
      g.computeVertexNormals();
      return g;
    };
    const flap = () => {
      // A flap of board with a fold across it
      const g = roundedBox(1, 1, 1, 0.06, 1);
      const p = g.attributes.position;
      const fold = (R() - 0.5) * 0.3;
      const up = 2.0 + 3 * R();
      for (let i = 0; i < p.count; i++) if (p.getX(i) > fold) p.setY(i, p.getY(i) + (p.getX(i) - fold) * up);
      return jitter(g, 0.3);
    };
    const shard = () => {
      // A pointed sliver of glass
      const g = new THREE.CylinderGeometry(0.5, 0.5, 1, 3, 1).rotateY(R() * 2);
      const p = g.attributes.position;
      for (let i = 0; i < p.count; i++) if (p.getX(i) > 0.2) p.setX(i, p.getX(i) * (1.2 + 0.8 * R()));
      g.scale(1, 1, 0.6 + 0.5 * R());
      g.computeVertexNormals();
      return g;
    };
    const chunk = () => jitter(roundedBox(1, 1, 1, 0.09, 1), 0.36); // a broken brick
    const splinter = () => {
      // A long wedge that tapers to a point
      const g = roundedBox(1, 1, 1, 0.1, 1);
      const p = g.attributes.position;
      for (let i = 0; i < p.count; i++) {
        const k = 1 - 0.85 * Math.max(0, p.getX(i) + 0.5 - 0.25 * R());
        p.setY(i, p.getY(i) * k);
        p.setZ(i, p.getZ(i) * k);
      }
      g.computeVertexNormals();
      return g;
    };
    const set = (fn) => [fn(), fn(), fn(), fn()];
    this._debrisGeo = { cardboard: set(flap), glass: set(shard), brick: set(chunk), wood: set(splinter) };
    return this._debrisGeo;
  }

  /** The chunks that the view just threw from the barrier ``it`` (range_view.js _spawnDebris). */
  dressDebris(it, slots, n) {
    const geos = this._debrisGeos();
    const name = geos[it.mat] ? it.mat : "brick";
    for (let i = 0; i < n; i++) {
      const d = slots[i];
      if (!d) continue;
      const m = d.m;
      const u = m.userData;
      if (!u.lookMats) u.lookMats = {};
      if (!u.lookMats[name]) u.lookMats[name] = name === "glass" ? glass({ opacity: 0.5 }) : name === "cardboard" ? this._debrisCard() : solid(name, { space: "object", key: "o" });
      m.geometry = geos[name][i % geos[name].length];
      m.material = u.lookMats[name];
      if (name === "glass") m.material.color.setHex(MATERIALS.glass.base);
      else m.material.color.setScalar(0.9 + 0.2 * ((i * 0.618) % 1));
      m.material.transparent = name === "glass";
      m.material.opacity = name === "glass" ? 0.5 : 1;
      m.castShadow = name !== "glass";
      m.receiveShadow = true;
    }
  }

  _debrisCard() {
    return solid("cardboard", { space: "object", key: "o" });
  }
}

export { LOOK_U };
