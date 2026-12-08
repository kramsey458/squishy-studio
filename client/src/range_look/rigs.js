/**
 * The Range's look: the near lane. Everything that Boop can hit is clean, solid, bevelled 3D with
 * real scale and a material that reads at a glance.
 *
 * This module dresses what client/src/range_view.js builds: it keeps the view's own objects (the
 * view moves them: the pouch, the bands, the cannon's plate and coil) and changes their shape and
 * material, and it adds the parts that give a rig its mass (a foot, braces, bands, bolts, the mast
 * that holds a piece that floats). It changes no size that the physics knows.
 *
 * Each solid piece has a material and a reason. A piece that floats hangs on an iron mast behind
 * the lane, in steel collars. A goal (a barrier or the bell) carries the signal paint, and a target
 * board stands behind it: the goal is the second thing that the eye finds, after Boop. The height
 * canes are quiet: thin, the tone of dry reed, a dark node each metre.
 */

import * as THREE from "../../vendor/three/three.module.min.js";
import { LOOK_U, glass, lookPatch, mesh, roundedBox, roundedCylinder, setLookEnv, solid } from "./materials.js";
import { MATERIALS } from "./palette.js";
import { LANE_HALF_Z } from "./world.js";

const DEPTH = 1.0; // the pieces' depth across the lane (range_view.js)
// The second tone of the crash mats and their webbing (never near black: the mast's lesson)
const FOAM_DEEP = { shade: 0x7c5670, base: 0xc08aa2, lit: 0xe6bcc8 };
const FOAM_STRAP = { shade: 0x4a4458, base: 0x6e6880, lit: 0xa29cb2 };
const BACK_Z = -(LANE_HALF_Z + 0.22); // behind the lane's back edge
const MAST_Z = BACK_Z - 0.08; // the masts that hold a floating piece
const BOARD_Z = BACK_Z - 0.3; // the goals' target boards
const BOARD_R = 0.36; // m
const DEBRIS_GAIN = 1.35;
const SHEET = 1.3 / 0.12; // a cardboard chunk's length to its thickness (range_logic.js DEBRIS_SHAPE)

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
    this.tops = [];
    this._debrisGeo = null;
    this._dressLaunchers();
    this._dressMarkers();
    this._dressGear();
  }

  /**
   * The iron behind the lane (masts, columns, stakes): a weathered grey. In the near-black of the
   * launchers' iron, a mast and its collars were the darkest and strongest shapes of the frame
   * (round 15): the eye went to them before it went to Boop.
   */
  _mastMat() {
    return this.mat("iron", { bump: 0, key: "mast", tones: { shade: 0x39424c, base: 0x66717c, lit: 0x9aa5ae } });
  }

  /** The steel on a mast (collars, caps, bolts): a little lighter than the mast, never near black. */
  _collarMat() {
    return this.mat("steel", { bump: 0, key: "mast", tones: { shade: 0x4a5560, base: 0x7d8893, lit: 0xb4bec6 } });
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
    this.goals = [];
    const floorY = view.rigY;
    const list = [];
    for (const it of view.items.values()) {
      const pc = rows.get(it.id) || {};
      const prm = pc.params || {};
      const g = it.group;
      const goal = it.kind === "barrier" || it.kind === "target";
      if (it.kind === "plank" || it.kind === "barrier") this._slab(it, prm, goal);
      else if (it.kind === "foam") this._foam(it);
      else if (it.kind === "pad") this._pad(it);
      else if (it.kind === "target") this._bell(it);
      else this._boxes(g, it.mat);
      g.updateMatrixWorld(true);
      list.push({ it, goal, box: new THREE.Box3().setFromObject(it.mesh) });
    }
    // What Boop can stand on or pass over: the soft shade under him lies on these (boop.js)
    this.tops = list.filter((o) => o.it.kind === "plank" || o.it.kind === "pad" || o.it.kind === "foam").map((o) => ({ x0: o.box.min.x, x1: o.box.max.x, y: o.box.max.y }));
    for (const { it, goal, box } of list) {
      // What holds a piece that floats, and the dark where a piece meets the floor
      if (it.kind === "plank" || it.kind === "barrier") {
        if (box.min.y <= floorY + 0.25) this._contact(it, box, floorY);
        else if (!this._rests(it, box, list)) this._mast(it, box, floorY);
      } else if (it.kind === "foam" || it.kind === "pad") {
        this._contact(it, box, floorY);
        if (it.kind === "foam") this._foamFrame(box, floorY);
      }
      if (goal) this._board(it, box, floorY);
    }
  }

  /** True when a plank stands under the piece and carries it (a ledge on its post, a pane on its sill). */
  _rests(it, box, list) {
    for (const o of list) {
      if (o.it === it || o.it.kind !== "plank") continue;
      const b = o.box;
      if (b.min.x >= box.max.x || b.max.x <= box.min.x) continue;
      if (b.max.y <= box.max.y && box.min.y - b.max.y < 0.4 && b.min.y < box.min.y - 0.2) return true;
    }
    return false;
  }

  /** A plank or a barrier: a bevelled slab in its material, with the detail of that material. */
  _slab(it, prm, goal = false) {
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
      // A metal frame round the pane, with a bar across it each metre: a goal's frame has the
      // signal paint, so the pane reads against any ground
      const fm = goal ? this.mat("signal", { bump: 0 }) : this.mat("steel", { bump: 0 });
      for (const sz of [-1, 1]) {
        const rail = mesh(roundedBox(L + 0.06, w * 0.95, 0.07, 0.012, 1), fm);
        rail.position.set(0, box.position.y, sz * (d / 2 - 0.03));
        g.add(rail);
      }
      const n = Math.max(1, Math.round(L / 1.0));
      for (let k = 0; k <= n; k++) {
        const mull = mesh(roundedBox(k === 0 || k === n ? 0.09 : 0.05, w * 0.95, d, 0.012, 1), fm);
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
    if (goal && name !== "glass") {
      // The goal's paint: a band of signal colour round each end of the piece
      const sig = this.mat("signal", { bump: 0 });
      const t = Math.min(0.075, 0.05 * L);
      for (const sx of [-1, 1]) {
        const band = mesh(roundedBox(t, w + 0.016, d + 0.016, 0.005, 1), sig, { cast: false });
        band.position.set(sx * (L / 2 - 0.6 * t), box.position.y, 0);
        g.add(band);
      }
    }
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

  /**
   * The backstop: a stack of crash mats in two tones, with two straps and a handle on each mat.
   * As one rounded box it was a large plain pink block and read as a fault (playtest of
   * 2026-12-08). A short foam piece stays one pad.
   */
  _foam(it) {
    const box = it.mesh;
    const p = box.geometry.parameters || {};
    const L = p.width;
    const t = p.height;
    const d = p.depth || DEPTH;
    box.geometry.dispose();
    box.material.dispose();
    box.geometry = roundedBox(L, t, d, 0.09, 3);
    box.material = this.mat("foam");
    box.castShadow = true;
    box.receiveShadow = true;
    // The old dotted plane goes: the foam's own picture carries its quilt
    for (const ch of it.group.children) if (ch !== box && ch.isMesh && ch.material?.isMeshBasicMaterial) ch.visible = false;
    if (!(L >= 2)) return;
    // The box stays for the measures (what he can stand on, the contact shade). The mats draw.
    box.visible = false;
    const n = Math.max(2, Math.round(L / 1.0));
    const h = L / n;
    const y = box.position.y;
    const deep = this.mat("foam", { key: "deep", tones: FOAM_DEEP });
    const web = this.mat("rubber", { key: "strap", bump: 0, tones: FOAM_STRAP });
    for (let i = 0; i < n; i++) {
      const m = mesh(roundedBox(h - 0.035, t, d, 0.075, 3), i % 2 ? deep : box.material);
      m.position.set(-L / 2 + (i + 0.5) * h, y, 0);
      m.receiveShadow = true;
      const grip = mesh(roundedBox(0.045, 0.26, 0.024, 0.008, 1), web, { cast: false });
      grip.position.set(m.position.x, y, d / 2 + 0.008);
      it.group.add(m, grip);
    }
    for (const k of [-0.29, 0.29]) {
      const strap = mesh(roundedBox(L + 0.02, 0.07, 0.016, 0.005, 1), web, { cast: false });
      strap.position.set(0, y + k * t, d / 2 + 0.004);
      it.group.add(strap);
    }
  }

  /** What holds the backstop: two iron columns behind the lane and a steel cap on the mats. */
  _foamFrame(box, floorY) {
    if (box.max.y - box.min.y < 2) return;
    const g = new THREE.Group();
    const cap = mesh(roundedBox(box.max.x - box.min.x + 0.14, 0.09, DEPTH + 0.14, 0.014, 1), this._collarMat());
    cap.position.set((box.min.x + box.max.x) / 2, box.max.y + 0.035, 0);
    g.add(cap);
    for (const x of [box.min.x + 0.2, box.max.x - 0.2]) this._column(g, x, box.max.y + 0.03, floorY);
    this.view.rigGroup.add(g);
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
    // The view's gauge of the bell (the bar with the need and the best hit) hung in the air over
    // the gallows. It is a sign on the gallows now: the post goes up to it, a rail runs behind it,
    // and it sits on a back plate. All of it is iron behind the lane and out of Boop's way.
    const bar = it.bar?.mesh;
    const keep = [it.mesh];
    let arm = null;
    it.group.traverse((o) => {
      if (o.isMesh && o.geometry?.type === "BoxGeometry" && o.geometry.parameters.width > 0.3 && o.geometry.parameters.height < 0.1) arm = o;
    });
    if (bar && arm) {
      const iron = this._mastMat();
      const px = 2 * arm.position.x; // the gallows' post (range_view.js: the arm runs from the bell's axis to it)
      const z = arm.position.z;
      const y = bar.position.y;
      const up = mesh(roundedBox(0.07, y - arm.position.y + 0.09, 0.07, 0.012, 1), iron, { cast: false });
      up.position.set(px, (y + arm.position.y) / 2 + 0.045, z);
      const rail = mesh(roundedBox(px + 0.5, 0.05, 0.05, 0.012, 1), iron, { cast: false });
      rail.position.set((px - 0.5) / 2, y, z);
      const plate = mesh(roundedBox(1.0, 0.2, 0.03, 0.012, 1), iron, { cast: false });
      plate.position.set(bar.position.x, y, bar.position.z - 0.025);
      keep.push(up, rail, plate);
      it.group.add(up, rail, plate);
    }
    it.mesh.material.dispose();
    it.mesh.material = this.mat("brass", { space: "object", bump: 0, key: "bell" });
    it.mesh.material.side = THREE.DoubleSide;
    // The bell's gallows carries the goal's paint
    this._boxes(it.group, "signal", keep);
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

  /** An iron column behind the lane, bolted to a base plate. */
  _column(g, x, top, floorY) {
    const iron = this._mastMat();
    const steel = this._collarMat();
    const y0 = floorY - 0.06;
    const col = mesh(roundedBox(0.13, top - y0, 0.13, 0.016, 1), iron);
    col.position.set(x, (top + y0) / 2, MAST_Z);
    const cap = mesh(roundedBox(0.17, 0.035, 0.17, 0.008, 1), steel, { cast: false });
    cap.position.set(x, top + 0.012, MAST_Z);
    const base = mesh(roundedBox(0.44, 0.045, 0.4, 0.01, 1), iron, { cast: false });
    base.position.set(x, floorY - 0.04, MAST_Z);
    g.add(col, cap, base);
    for (const sx of [-1, 1]) for (const sz of [-1, 1]) g.add(bolt(x + sx * 0.17, floorY - 0.012, MAST_Z + sz * 0.15, steel, 0.02, "y"));
  }

  /**
   * What holds a piece that floats: iron behind the lane (nothing stands in the lane itself, where
   * Boop flies). A tall piece hangs beside one mast, in two steel collars on the mast's arms. A
   * long piece lies on a rail that a row of masts carries.
   */
  _mast(it, box, floorY) {
    const iron = this._mastMat();
    const steel = this._collarMat();
    const V = (x, y, z) => new THREE.Vector3(x, y, z);
    const w = box.max.x - box.min.x;
    const h = box.max.y - box.min.y;
    const xc = (box.min.x + box.max.x) / 2;
    const zFace = -DEPTH / 2;
    const g = new THREE.Group();
    g.name = "look-mast";
    if (h >= w) {
      // The mast stands past the piece (down the lane), so the way under the piece stays clear
      const xm = box.max.x + 0.34;
      this._column(g, xm, box.max.y + 0.1, floorY);
      const inset = Math.min(0.3, 0.22 * h);
      const ys = h > 0.9 ? [box.min.y + inset, box.max.y - inset] : [(box.min.y + box.max.y) / 2];
      for (const y of ys) {
        const arm = mesh(roundedBox(xm - xc + 0.1, 0.1, 0.1, 0.014, 1), iron, { cast: false });
        arm.position.set((xm + xc) / 2, y, MAST_Z);
        const stub = mesh(roundedBox(0.1, 0.1, zFace - MAST_Z + 0.06, 0.014, 1), iron, { cast: false });
        stub.position.set(xc, y, (zFace + MAST_Z) / 2);
        const collar = mesh(roundedBox(w + 0.04, 0.11, DEPTH + 0.04, 0.012, 1), steel, { cast: false });
        collar.position.set(xc, y, 0);
        g.add(arm, stub, collar, bar(V(xm, y - 0.42, MAST_Z), V(xm - 0.3, y - 0.04, MAST_Z), 0.055, 0.055, iron, 0.01));
        for (const sx of [-1, 1]) g.add(bolt(xc + sx * 0.3 * w, y, DEPTH / 2 + 0.022, iron, 0.018));
      }
    } else {
      const n = Math.max(2, Math.round(w / 4) + 1);
      const y = box.min.y - 0.07;
      const rail = mesh(roundedBox(w + 0.1, 0.14, 0.09, 0.014, 1), iron, { cast: false });
      rail.position.set(xc, y, zFace - 0.06);
      g.add(rail);
      for (let k = 0; k < n; k++) {
        const x = box.min.x + 0.22 + (k / (n - 1)) * (w - 0.44);
        this._column(g, x, y + 0.07, floorY);
        const stub = mesh(roundedBox(0.1, 0.12, zFace - MAST_Z, 0.014, 1), iron, { cast: false });
        stub.position.set(x, y, (zFace + MAST_Z) / 2);
        g.add(stub);
        // A knee brace to each side that has rail over it
        for (const sx of [-1, 1]) {
          if ((sx < 0 && k === 0) || (sx > 0 && k === n - 1)) continue;
          g.add(bar(V(x, y - 0.5, MAST_Z), V(x + sx * 0.45, y - 0.03, MAST_Z), 0.055, 0.055, iron, 0.01));
        }
        g.add(bolt(x, y, zFace - 0.06 + 0.055, steel, 0.02));
      }
    }
    this.view.rigGroup.add(g);
  }

  /** The target board's two faces: the signal rings of a goal that stands, and the quiet rings of a done one. */
  _boardMat(done) {
    const key = done ? "boardDone" : "board";
    if (this.mats[key]) return this.mats[key];
    // The board is the goal's sign and stands behind the lane: the signal's hue with less force than
    // the paint on the goal itself, so that Boop is found first and the goal second
    const ring = done ? new THREE.Color(MATERIALS.concrete.base) : new THREE.Color(MATERIALS.signal.base).lerp(new THREE.Color(0x8f6a58), 0.42);
    // The board's own ground is a mid cream, not a white: it is the goal's sign, and Boop stays the
    // lightest warm thing in the frame
    const m = solid("cream", {
      space: "object",
      bump: 0,
      tones: { shade: 0x8a7c60, base: 0xbfb08a, lit: 0xdccfa8 },
      key,
      extra: {
        uniforms: { uBoardRing: { value: ring }, uBoardDone: { value: done ? 1 : 0 } },
        pars: `uniform vec3 uBoardRing; uniform float uBoardDone;`,
        color: `{
  // Three rings: the centre, a broad ring and the rim's edge
  float lookBr = length(vLookOp.xy) / ${BOARD_R.toFixed(2)};
  float lookAa = fwidth(lookBr) + 0.004;
  float lookIn = 1.0 - smoothstep(0.3 - lookAa, 0.3 + lookAa, lookBr);
  float lookMid = smoothstep(0.58 - lookAa, 0.58 + lookAa, lookBr) * (1.0 - smoothstep(0.86 - lookAa, 0.86 + lookAa, lookBr));
  diffuseColor.rgb = mix(diffuseColor.rgb * mix(1.0, 0.8, uBoardDone), uBoardRing * (0.86 + 0.28 * lookL), max(lookIn, lookMid));
}`,
      },
    });
    this.mats[key] = m;
    return m;
  }

  /**
   * A goal's target board: a round painted board on an iron stake behind the lane, at the goal's
   * place. It marks each goal with one sign on every stage; it goes quiet when its goal is done.
   */
  _board(it, box, floorY) {
    const iron = this._mastMat();
    const xc = (box.min.x + box.max.x) / 2;
    const tall = box.max.y - box.min.y >= box.max.x - box.min.x;
    // A tall goal: the board at the height of a flat launch; a long one (a pane): under its middle
    const yc = tall ? Math.min((box.min.y + box.max.y) / 2, Math.max(box.min.y + 0.9, floorY + 1.6)) : box.min.y - 0.75;
    const y = Math.max(floorY + 0.75, yc);
    const g = new THREE.Group();
    g.name = "look-board";
    const disc = mesh(roundedCylinder(BOARD_R, 0.05, 0.012, 40).rotateX(Math.PI / 2), this._boardMat(false), { cast: false });
    disc.position.set(xc, y, BOARD_Z);
    const rim = mesh(new THREE.TorusGeometry(BOARD_R, 0.02, 8, 40), iron, { cast: false });
    rim.position.copy(disc.position);
    // A broad goal (the bell) has a broader board: the rings show round it
    const sc = Math.max(1, (box.max.x - box.min.x + 0.5) / (2 * BOARD_R));
    if (tall && sc > 1) {
      disc.scale.set(sc, sc, 1);
      rim.scale.set(sc, sc, 1);
    }
    const stake = mesh(roundedBox(0.07, y - floorY + 0.1, 0.07, 0.012, 1), iron, { cast: false });
    stake.position.set(xc, (y + floorY - 0.1) / 2, BOARD_Z - 0.06);
    g.add(stake, disc, rim);
    this.view.rigGroup.add(g);
    this.goals.push({ it, disc, done: false });
  }

  /** Each frame: a contact shade shows only while its piece stands. */
  sync() {
    for (const a of this.aos) a.m.visible = a.it.group.visible;
    for (const gl of this.goals || []) {
      const done = Boolean(gl.it.broken) || !gl.it.group.visible;
      if (done === gl.done) continue;
      gl.done = done;
      gl.disc.material = this._boardMat(done);
    }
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

    // ---- The sling: a 3D twin-post oak fork straddling +/-Z on an iron tie-plate, brass tips,
    // live 3D curved latex bands, and the live parametric 3D leather cradle pouch.
    const rig = v.getLauncherRigData?.()?.sling;
    const F = rig?.fork || { tip_x: 0.24, tip_y: 0.72, tip_z: 0.27, base_x: 0.24, base_z: 0.29, crotch_y: 0.26 };
    const keep = new Set([...v.straps, v.pouch, ...v.slingMarks]);
    for (const ch of v.sling.children) if (!keep.has(ch)) ch.visible = false;
    const sl = new THREE.Group();
    sl.name = "look-sling";
    // Recessed wrought-iron floor tie-bar across Z (open draw corridor above y = 0.05 m)
    const tie = mesh(roundedBox(0.24, 0.048, 2 * F.base_z + 0.18, 0.012, 1), iron);
    tie.position.set(F.base_x, 0.024, 0);
    sl.add(tie);
    for (const sz of [-1, 1]) {
      const footZ = sz * F.base_z;
      const tipZ = sz * F.tip_z;
      const foot = V(F.base_x, 0.055, footZ);
      const knee = V(F.base_x, F.crotch_y, sz * (F.base_z - 0.004));
      const tip = V(F.tip_x, F.tip_y, tipZ);
      // Heavy iron foot socket + floor anchor bolts + forward brace gusset
      const sock = mesh(roundedBox(0.14, 0.085, 0.12, 0.014, 1), iron);
      sock.position.set(F.base_x, 0.082, footZ);
      const gusset = bar(V(F.base_x + 0.095, 0.05, footZ), V(F.base_x + 0.02, 0.22, footZ), 0.036, 0.042, iron, 0.008);
      sl.add(sock, gusset);
      for (const sx of [-1, 1]) {
        sl.add(bolt(F.base_x + sx * 0.08, 0.052, footZ + sz * 0.04, steel, 0.015, "y"));
      }
      // Sculpted twin oak posts rising from iron sockets to brass tips
      sl.add(bar(foot, knee, 0.072, 0.082, timber, 0.018));
      sl.add(bar(knee, tip, 0.064, 0.074, timber, 0.018));
      // Iron reinforcement collar at knee height
      const collar = mesh(roundedBox(0.092, 0.05, 0.092, 0.01, 1), iron);
      collar.position.copy(knee);
      sl.add(collar, bolt(F.base_x, knee.y, footZ + sz * 0.048, brass, 0.011));
      // Brass cap on each fork tip with inward steel band-anchor pin
      const dir = tip.clone().sub(knee).normalize();
      const cap = mesh(roundedCylinder(0.044, 0.078, 0.012, 14), brass);
      cap.position.copy(tip).addScaledVector(dir, 0.006);
      cap.quaternion.setFromUnitVectors(V(0, 1, 0), dir);
      const pin = mesh(new THREE.CylinderGeometry(0.013, 0.013, 0.07, 10).rotateX(Math.PI / 2), steel, { cast: false });
      pin.position.copy(tip).add(V(0, 0, -sz * 0.025));
      sl.add(cap, pin);
    }
    v.sling.add(sl);
    // Adopt live 3D curved latex bands (keep their dynamic tube BufferGeometry intact!)
    for (const s of v.straps) {
      s.castShadow = true;
    }
    adopt(v.band.material, { rough: 0.46, metal: 0, env: 0.5, tint: true });
    // Adopt live 3D parametric leather cradle pouch (keep its dynamic collider-synced geometry intact!)
    v.pouch.material.dispose();
    v.pouch.material = leather;
    v.pouch.castShadow = true;
    v.pouch.receiveShadow = true;
    if (v.pouchLugs) {
      for (const lug of v.pouchLugs) {
        lug.material?.dispose?.();
        lug.material = brass;
      }
    }
    for (const m of v.slingMarks) {
      if (m.material) adopt(m.material, { rough: 0.4, metal: 0.3, tint: true });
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
    // The plate at his feet: a piston head whose front rubber face sits at exact x = plateX (collider plane)
    const cRig = v.getLauncherRigData?.()?.cannon;
    const pThick = cRig?.plateThick ?? 0.048;
    const pR = cRig?.plateR ?? R * 0.78;
    v.cannonPlate.geometry.dispose();
    const pGeo = roundedCylinder(pR, pThick, 0.012, 24);
    pGeo.translate(0, -0.5 * pThick, 0);
    v.cannonPlate.geometry = pGeo;
    v.cannonPlate.material.dispose();
    v.cannonPlate.material = rubber;
    const face = mesh(roundedCylinder(pR * 0.76, 0.02, 0.006, 24), steel, { cast: false });
    face.position.y = -pThick - 0.008;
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
    // The view's posts stand each 5 m behind the lane, 9 m tall. As tall canes they cut the picture
    // into panels (rounds 11 to 14). Each is a low kerb post of timber now, with a pale top: a
    // marker of the lane, under Boop's height. A flight's speed still shows as the posts go past.
    // The height reads from the world: the fence, the masts and the pennant poles.
    this.poleY = { value: 0 };
    const POST_H = 0.3;
    this.poleMat = solid("timber", {
      bump: 0,
      macro: 0.12,
      key: "kerbpost",
      extra: {
        pars: `uniform float uPoleY;`,
        uniforms: { uPoleY: this.poleY },
        color: `diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.78, 0.74, 0.62), step(${(POST_H - 0.07).toFixed(2)}, vLookWp.y - uPoleY) * 0.8);`,
      },
    });
    v.postMesh.geometry.dispose();
    // The view puts a post's origin 4.5 m over the floor (the middle of its old 9 m pole)
    v.postMesh.geometry = roundedBox(0.075, POST_H + 0.3, 0.075, 0.014, 1).translate(0, -4.5 + 0.5 * (POST_H - 0.3), 0);
    v.postMesh.material.dispose();
    v.postMesh.material = this.poleMat;
    v.postMesh.castShadow = true;
    v.postMesh.receiveShadow = true;
    v.tickMesh.visible = false;
    v.halfMesh.visible = false;
    // A pennant each 25 m: a flag pole of 3 m in dry reed (the view's pole was 9.2 m)
    const mast = solid("cane", { bump: 0, macro: 0.1, key: "pen" });
    for (const g of v.pennants) {
      g.traverse((o) => {
        if (!o.isMesh) return;
        if (o.geometry.type === "BoxGeometry") {
          o.geometry.dispose();
          o.geometry = new THREE.CylinderGeometry(0.014, 0.024, 3.0, 10).translate(0, -4.6 + 1.5, 0);
          o.material = mast;
          o.castShadow = false;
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
    // Cardboard: a sheet with torn edges, one part folded up on a crease, and the board's section
    // (two liners and the flutes) on each cut face. The view scales a chunk to 1.3 : 0.12 : 1.1
    // (range_logic.js DEBRIS_SHAPE), so the sheet is drawn for that shape: thin, and the fold's
    // angle true after the scale.
    const sheet = (kind) => {
      const thick = 0.42; // of the chunk's own thickness
      const fold = [0.08, -0.12, 0.5, 0.0][kind];
      const angle = [0.95, -0.7, 0, 1.45][kind];
      const torn = (x0, z0, x1, z1, n, amp) => {
        // Points from the first corner to the second, with a tear that bites into the sheet
        const out = [];
        const nx = -(z1 - z0);
        const nz = x1 - x0;
        const len = Math.hypot(nx, nz) || 1;
        for (let i = 1; i < n; i++) {
          const t = (i + (R() - 0.5) * 0.6) / n;
          const bite = amp * R() * (i % 2 ? 1 : 0.35);
          out.push([x0 + (x1 - x0) * t + (nx / len) * bite, z0 + (z1 - z0) * t + (nz / len) * bite]);
        }
        return out;
      };
      // The body: from the left edge (torn) to the crease, counter-clockwise from above
      const body = [[fold, -0.5], [fold, 0.5], ...torn(fold, 0.5, -0.5, 0.5, kind === 2 ? 7 : 3, kind === 2 ? 0.2 : 0.05), [-0.5, 0.5], ...torn(-0.5, 0.5, -0.5, -0.5, 7, 0.2), [-0.5, -0.5]];
      // The flap: a box's flap has cut corners
      const flap = angle ? [[fold, -0.5], [0.5, -0.36], ...torn(0.5, -0.36, 0.5, 0.36, kind === 1 ? 6 : 2, kind === 1 ? 0.16 : 0.03), [0.5, 0.36], [fold, 0.5]] : null;
      const pos = [];
      const card = [];
      const add = (pts, bend) => {
        const shape = new THREE.Shape(pts.map(([x, z]) => new THREE.Vector2(x, -z)));
        const eg = new THREE.ExtrudeGeometry(shape, { depth: thick, bevelEnabled: false, steps: 1 }).rotateX(-Math.PI / 2);
        const p = eg.attributes.position;
        const side = eg.groups.find((gr) => gr.materialIndex === 1) || { start: p.count, count: 0 };
        for (let i = 0; i < p.count; i++) {
          let x = p.getX(i);
          const yl = p.getY(i) - thick / 2;
          let y = yl;
          if (bend) {
            // Turn the part about the crease (the turn is true after the view's scale)
            const u = x - fold;
            x = fold + u * Math.cos(bend) - (yl * Math.sin(bend)) / SHEET;
            y = yl * Math.cos(bend) + u * Math.sin(bend) * SHEET;
          }
          pos.push(x, y, p.getZ(i));
          card.push(i >= side.start && i < side.start + side.count ? 1 : 0, yl > 0 ? 1 : -1);
        }
        eg.dispose();
      };
      add(body, 0);
      if (flap) add(flap, angle);
      const g = new THREE.BufferGeometry();
      g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
      g.setAttribute("aCard", new THREE.Float32BufferAttribute(card, 2));
      g.computeVertexNormals();
      return g;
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
    this._debrisGeo = { cardboard: [sheet(0), sheet(1), sheet(2), sheet(3)], glass: set(shard), brick: set(chunk), wood: set(splinter) };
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
      // A chunk a third larger than the view's: in a 10 m frame the view's chunks were crumbs
      m.scale.multiplyScalar(DEBRIS_GAIN);
      if (name === "glass") m.material.color.setHex(MATERIALS.glass.base);
      else m.material.color.setScalar(0.9 + 0.2 * ((i * 0.618) % 1));
      m.material.transparent = name === "glass";
      m.material.opacity = name === "glass" ? 0.5 : 1;
      m.castShadow = name !== "glass";
      m.receiveShadow = true;
    }
  }

  /**
   * For the warm-up of the programs that a break uses first (pieces.js): one chunk of each material
   * of ``mats``, dressed as the debris is, and the quiet face of a goal's board (sync).
   */
  warmBreak(mats) {
    const out = mats.map((mat) => {
      const m = new THREE.Mesh();
      this.dressDebris({ mat }, [{ m }], 1);
      return m;
    });
    out.push(mesh(roundedCylinder(BOARD_R, 0.05, 0.012, 40).rotateX(Math.PI / 2), this._boardMat(true), { cast: false }));
    return out;
  }

  /** A chunk of corrugated board: the printed liner outside, the pale one inside, the flutes on each cut face. */
  _debrisCard() {
    return solid("cardboard", {
      space: "object",
      key: "sheet",
      extra: {
        pars: `varying vec2 vCard;`,
        lum: `{
  // A cut face: dark flutes between two pale liners. A broad face: the inner liner is paler
  float lookFl = 0.5 + 0.5 * sin((vLookOp.x + vLookOp.z) * 58.0);
  float lookSec = mix(0.16 + 0.3 * lookFl, 0.84, smoothstep(0.55, 0.8, abs(vCard.y)));
  lookL = mix(lookL + (vCard.y < 0.0 ? 0.14 : -0.03), lookSec, step(0.5, vCard.x));
}`,
        vertex: (vs) =>
          vs
            .replace("#include <common>", `#include <common>\nattribute vec2 aCard;\nvarying vec2 vCard;`)
            .replace("#include <begin_vertex>", `#include <begin_vertex>\nvCard = aCard;`),
      },
    });
  }
}

export { LOOK_U };
