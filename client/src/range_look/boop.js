/**
 * The Range's look: Boop. One material family for his four materials (a glossy gel, a satin
 * silicone, a rubber, a matte clay): the same light model, each with its own gloss, its own share
 * of light through the body and its own rim of sky light. His mesh, his colours and his own skin
 * shader stay as they are: this module adds three terms to that shader from outside, and each term
 * is zero while the Range does not show (the play room is unchanged).
 *
 * - A wrapped sun: the light goes a little round him, as on a soft solid.
 * - Light through the body: the side away from the sun takes a deep, saturated tone of his own
 *   colour, strongest where he is thin (his limbs, his ears). The thickness comes from his rest
 *   mesh, measured one time on the client and held in a small 3D texture.
 * - A rim of sky light at a grazing angle, from above, and a warm rim on the sun's side.
 *
 * Boop is the star and he is small in the play view (0.4 m of a 10 m frame). So his key light is a
 * little stronger than the world's (``KEY``) and his rim is strong: his outline is the lightest
 * line in the frame. ``BoopShade`` is the soft shade on what is under him.
 */

import * as THREE from "../../vendor/three/three.module.min.js";
import { LOOK_U } from "./materials.js";

/** The family: scene.js PRESET_STYLES gives the colour, this table the surface (0 Jelly, 1 Gummy, 2 Rubber, 3 Dough). */
export const BOOP_FAMILY = Object.freeze({
  0: { name: "gel", roughness: 0.1, clearcoat: 1.0, clearcoatRoughness: 0.06, env: 1.2, through: 1.0, rim: 0.85, wrap: 0.5 },
  1: { name: "silicone", roughness: 0.4, clearcoat: 0.35, clearcoatRoughness: 0.42, env: 0.7, through: 0.65, rim: 0.75, wrap: 0.45 },
  2: { name: "rubber", roughness: 0.62, clearcoat: 0.12, clearcoatRoughness: 0.5, env: 0.5, through: 0.3, rim: 0.65, wrap: 0.4 },
  3: { name: "clay", roughness: 0.9, clearcoat: 0.03, clearcoatRoughness: 0.6, env: 0.25, through: 0.22, rim: 0.6, wrap: 0.45 },
});

const KEY = 1.22; // his share of the sun, against 1 for the world
const RIM_SUN = 0.75; // the warm rim on the sun's side, as a share of the sky's rim

// The wrap goes on the diffuse term only: the gloss keeps the true angle (materials.js has the reason)
const WRAP_FROM = "reflectedLight.directDiffuse += irradiance * BRDF_Lambert( material.diffuseColor );";
const WRAP_TO =
  "reflectedLight.directDiffuse += ( saturate( ( dot( geometryNormal, directLight.direction ) + uBoopWrap ) / ( 1.0 + uBoopWrap ) ) * directLight.color * uBoopKey ) * BRDF_Lambert( material.diffuseColor );";
const IBL_FROM = "iblIrradiance += getIBLIrradiance( geometryNormal );";
const IBL_TO = "iblIrradiance += getIBLIrradiance( geometryNormal ) * uBoopIbl;";

const PARS = `
uniform vec3 uLookSunDir;
uniform vec3 uLookSunCol;
uniform vec3 uLookSkyCol;
uniform float uBoopWrap;
uniform float uBoopThrough;
uniform float uBoopRim;
uniform float uBoopIbl;
uniform float uBoopSun;
uniform float uBoopKey;
uniform float uBoopRimSun;
uniform highp sampler3D uBoopThin;
uniform vec3 uBoopMin;
uniform vec3 uBoopInv;
uniform float uHurtFlash;
uniform float uHurtRim;
varying vec2 vLookHurt;`;

// The injury (hurt.js): 2 floats for each vertex. x: the bruise (0 to 1). y: 1 on a limb that is torn off.
const HURT_VERT_PARS = `attribute vec2 aLookHurt;
varying vec2 vLookHurt;`;
// The hurt place caves in: the skin moves inward by the bruise
const HURT_DENT = `transformed -= normalize(objectNormal) * clamp(aLookHurt.x, 0.0, 1.0) * 0.036;`;
const HURT_GONE = `if (vLookHurt.y > 0.5) discard;`;
// A bruise: a deep, dark tone of his own colour, with a blotchy edge
const HURT_COLOR = `{
  float hurtW = clamp(vLookHurt.x, 0.0, 1.0);
  if (hurtW > 0.001) {
    float hurtN = fract(sin(dot(floor(vRestPos * 70.0), vec3(12.9898, 78.233, 37.719))) * 43758.5453);
    float hurtB = smoothstep(0.08, 0.6, hurtW + (hurtN - 0.5) * 0.22);
    vec3 hurtDeep = diffuseColor.rgb * diffuseColor.rgb * vec3(0.5, 0.22, 0.42) + vec3(0.05, 0.0, 0.04);
    diffuseColor.rgb = mix(diffuseColor.rgb, hurtDeep, hurtB * 0.9);
  }
}`;
// The hurt place is wet
const HURT_ROUGH = `roughnessFactor = mix(roughnessFactor, 0.16, clamp(vLookHurt.x, 0.0, 1.0) * 0.7);`;
// A dent: the light falls on the place as on a hollow (the mesh itself does not change)
const HURT_NORMAL = `{
  float hurtW = clamp(vLookHurt.x, 0.0, 1.0);
  vec2 hurtG = vec2(dFdx(hurtW), dFdy(hurtW)) / max(1e-5, length(vec2(length(dFdx(vViewPosition)), length(dFdy(vViewPosition)))));
  normal = normalize(normal + vec3(hurtG, 0.0) * 0.045);
}`;

const AFTER = `
totalEmissiveRadiance += uHurtFlash * clamp(vLookHurt.x, 0.0, 1.0) * vec3(1.0, 0.9, 0.78) * 3.0;
// A hurt Boop at rest: a pale line of light along his outline, so the eye finds him (hurt.js HURT_FIND)
if (uHurtRim > 0.0) totalEmissiveRadiance += uHurtRim * pow(1.0 - saturate(dot(geometryNormal, geometryViewDir)), 1.7) * vec3(1.0, 0.95, 0.84);
if (uBoopThrough > 0.0 || uBoopRim > 0.0) {
  vec3 boopL = normalize((viewMatrix * vec4(uLookSunDir, 0.0)).xyz);
  float boopThin = texture(uBoopThin, clamp((vRestPos - uBoopMin) * uBoopInv, 0.0, 1.0)).r;
  // The side away from the sun, and the light that comes straight through toward the eye
  float boopBack = saturate(dot(-geometryNormal, boopL) * 0.75 + 0.25);
  float boopFwd = pow(saturate(dot(geometryViewDir, -normalize(boopL + geometryNormal * 0.4))), 3.0);
  vec3 boopTint = material.diffuseColor * (0.6 + 0.9 * material.diffuseColor);
  reflectedLight.directDiffuse += uLookSunCol * uBoopSun * boopTint * RECIPROCAL_PI * (0.22 + 0.78 * boopThin) * (boopBack * 0.6 + boopFwd) * uBoopThrough;
  float boopF = pow(1.0 - saturate(dot(geometryNormal, geometryViewDir)), 3.0);
  vec3 boopNw = inverseTransformDirection(geometryNormal, viewMatrix);
  totalEmissiveRadiance += uLookSkyCol * uBoopRim * boopF * (0.3 + 0.7 * saturate(boopNw.y * 0.5 + 0.5));
  // The sun's side: a warm line of light along his outline
  float boopF2 = pow(1.0 - saturate(dot(geometryNormal, geometryViewDir)), 2.2);
  totalEmissiveRadiance += uLookSunCol * uBoopRim * uBoopRimSun * boopF2 * saturate(dot(geometryNormal, boopL) * 0.7 + 0.3);
}`;

/**
 * How thin the body is at each place of its rest shape, in a grid: 1 thin (a limb), 0 thick (the
 * trunk). ``pos``: rest positions (xyz); ``idx``: the skin's triangles; ``count``: the index count.
 * Returns {data, size: [nx, ny, nz], min: [x, y, z], inv: [1/sx, 1/sy, 1/sz]}.
 */
export function bakeThin(pos, idx, count, thinM = 0.035, thickM = 0.15) {
  // The vertices that the skin uses, and their normals (area weighted)
  const nv = Math.floor(pos.length / 3);
  const nor = new Float32Array(nv * 3);
  const used = new Uint8Array(nv);
  for (let t = 0; t + 2 < count; t += 3) {
    const a = idx[t];
    const b = idx[t + 1];
    const c = idx[t + 2];
    if (a >= nv || b >= nv || c >= nv) continue;
    const ux = pos[3 * b] - pos[3 * a];
    const uy = pos[3 * b + 1] - pos[3 * a + 1];
    const uz = pos[3 * b + 2] - pos[3 * a + 2];
    const vx = pos[3 * c] - pos[3 * a];
    const vy = pos[3 * c + 1] - pos[3 * a + 1];
    const vz = pos[3 * c + 2] - pos[3 * a + 2];
    const nx = uy * vz - uz * vy;
    const ny = uz * vx - ux * vz;
    const nz = ux * vy - uy * vx;
    for (const k of [a, b, c]) {
      nor[3 * k] += nx;
      nor[3 * k + 1] += ny;
      nor[3 * k + 2] += nz;
      used[k] = 1;
    }
  }
  const list = [];
  const mn = [Infinity, Infinity, Infinity];
  const mx = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < nv; i++) {
    if (!used[i]) continue;
    const l = Math.hypot(nor[3 * i], nor[3 * i + 1], nor[3 * i + 2]) || 1;
    nor[3 * i] /= l;
    nor[3 * i + 1] /= l;
    nor[3 * i + 2] /= l;
    list.push(i);
    for (let a = 0; a < 3; a++) {
      mn[a] = Math.min(mn[a], pos[3 * i + a]);
      mx[a] = Math.max(mx[a], pos[3 * i + a]);
    }
  }
  if (list.length < 8) return null;
  // The thickness at a vertex: the nearest skin straight in from it (a vertex near the inward line)
  const n = list.length;
  const thick = new Float32Array(n);
  const tol2 = 0.016 * 0.016;
  for (let i = 0; i < n; i++) {
    const a = list[i];
    const px = pos[3 * a];
    const py = pos[3 * a + 1];
    const pz = pos[3 * a + 2];
    const dx = -nor[3 * a];
    const dy = -nor[3 * a + 1];
    const dz = -nor[3 * a + 2];
    let best = thickM * 1.5;
    for (let j = 0; j < n; j++) {
      const b = list[j];
      const wx = pos[3 * b] - px;
      const wy = pos[3 * b + 1] - py;
      const wz = pos[3 * b + 2] - pz;
      const along = wx * dx + wy * dy + wz * dz;
      if (along < 0.008 || along >= best) continue;
      const perp2 = wx * wx + wy * wy + wz * wz - along * along;
      // The far side faces the other way
      if (perp2 < tol2 && nor[3 * b] * dx + nor[3 * b + 1] * dy + nor[3 * b + 2] * dz > 0.2) best = along;
    }
    thick[i] = best;
  }
  // Into a grid: each vertex paints the cells round it; the empty cells take their neighbours'
  const size = [20, 32, 20];
  const pad = 0.02;
  const min = mn.map((v) => v - pad);
  const span = mx.map((v, a) => v + pad - min[a]);
  const [gx, gy, gz] = size;
  const sum = new Float32Array(gx * gy * gz);
  const wgt = new Float32Array(gx * gy * gz);
  for (let i = 0; i < n; i++) {
    const a = list[i];
    const t = Math.max(0, Math.min(1, (thick[i] - thinM) / (thickM - thinM)));
    const thin = 1 - t * t * (3 - 2 * t);
    const cx = ((pos[3 * a] - min[0]) / span[0]) * gx - 0.5;
    const cy = ((pos[3 * a + 1] - min[1]) / span[1]) * gy - 0.5;
    const cz = ((pos[3 * a + 2] - min[2]) / span[2]) * gz - 0.5;
    for (let z = Math.max(0, Math.floor(cz) - 1); z <= Math.min(gz - 1, Math.floor(cz) + 2); z++) {
      for (let y = Math.max(0, Math.floor(cy) - 1); y <= Math.min(gy - 1, Math.floor(cy) + 2); y++) {
        for (let x = Math.max(0, Math.floor(cx) - 1); x <= Math.min(gx - 1, Math.floor(cx) + 2); x++) {
          const d2 = (x - cx) * (x - cx) + (y - cy) * (y - cy) + (z - cz) * (z - cz);
          const w = Math.exp(-d2 * 0.9);
          const o = x + gx * (y + gy * z);
          sum[o] += w * thin;
          wgt[o] += w;
        }
      }
    }
  }
  const val = new Float32Array(gx * gy * gz).fill(-1);
  for (let o = 0; o < val.length; o++) if (wgt[o] > 0.02) val[o] = sum[o] / wgt[o];
  for (let pass = 0; pass < 12; pass++) {
    let empty = 0;
    const next = val.slice();
    for (let z = 0; z < gz; z++) {
      for (let y = 0; y < gy; y++) {
        for (let x = 0; x < gx; x++) {
          const o = x + gx * (y + gy * z);
          if (val[o] >= 0) continue;
          let s = 0;
          let c = 0;
          if (x > 0 && val[o - 1] >= 0) (s += val[o - 1]), c++;
          if (x < gx - 1 && val[o + 1] >= 0) (s += val[o + 1]), c++;
          if (y > 0 && val[o - gx] >= 0) (s += val[o - gx]), c++;
          if (y < gy - 1 && val[o + gx] >= 0) (s += val[o + gx]), c++;
          if (z > 0 && val[o - gx * gy] >= 0) (s += val[o - gx * gy]), c++;
          if (z < gz - 1 && val[o + gx * gy] >= 0) (s += val[o + gx * gy]), c++;
          if (c) next[o] = s / c;
          else empty++;
        }
      }
    }
    val.set(next);
    if (!empty) break;
  }
  const data = new Uint8Array(gx * gy * gz);
  for (let o = 0; o < val.length; o++) data[o] = Math.round(255 * Math.max(0, Math.min(1, val[o] < 0 ? 0.3 : val[o])));
  return { data, size, min, inv: span.map((v) => 1 / v) };
}

function thinTexture(bake) {
  const t = bake ? new THREE.Data3DTexture(bake.data, bake.size[0], bake.size[1], bake.size[2]) : new THREE.Data3DTexture(new Uint8Array([90]), 1, 1, 1);
  t.format = THREE.RedFormat;
  t.type = THREE.UnsignedByteType;
  t.minFilter = THREE.LinearFilter;
  t.magFilter = THREE.LinearFilter;
  t.wrapS = t.wrapT = t.wrapR = THREE.ClampToEdgeWrapping;
  t.unpackAlignment = 1;
  t.needsUpdate = true;
  return t;
}

export class LookBoop {
  /** @param {import("../scene.js").StudioScene} studio */
  constructor(studio) {
    this.studio = studio;
    this.on = false;
    this.sunPower = 3;
    this.U = {
      uLookSunDir: LOOK_U.uLookSunDir,
      uLookSunCol: LOOK_U.uLookSunCol,
      uLookSkyCol: LOOK_U.uLookSkyCol,
      uBoopWrap: { value: 0 },
      uBoopThrough: { value: 0 },
      uBoopRim: { value: 0 },
      uBoopIbl: { value: 1 },
      uBoopSun: { value: 0 },
      uBoopKey: { value: 1 },
      uBoopRimSun: { value: 0 },
      uBoopThin: { value: thinTexture(null) },
      uBoopMin: { value: new THREE.Vector3(-0.3, 0, -0.3) },
      uBoopInv: { value: new THREE.Vector3(1.6, 1.6, 1.6) },
      uHurtFlash: { value: 0 },
      uHurtRim: { value: 0 },
    };
    this._patched = new Set();
    this._preset = -1;
    this._bakeKey = 0;
    this._env = null;
  }

  _mats() {
    return [this.studio.skinMaterial, this.studio.phongSkinMat].filter(Boolean);
  }

  /** Add the three terms to a skin material of scene.js (its own shader patch runs first). */
  _patch(mat) {
    if (this._patched.has(mat)) return;
    this._patched.add(mat);
    const before = mat.onBeforeCompile;
    const key = typeof mat.customProgramCacheKey === "function" ? mat.customProgramCacheKey.bind(mat) : () => "";
    const U = this.U;
    mat.customProgramCacheKey = () => `${key()}|look_boop_v4`;
    mat.onBeforeCompile = (shader, renderer) => {
      before?.call(mat, shader, renderer);
      for (const k of Object.keys(U)) shader.uniforms[k] = U[k];
      const chunks = THREE.ShaderChunk;
      shader.vertexShader = shader.vertexShader
        .replace("#include <common>", `#include <common>\n${HURT_VERT_PARS}`)
        .replace("void main() {", "void main() {\n  vLookHurt = aLookHurt;")
        .replace("#include <project_vertex>", `${HURT_DENT}\n#include <project_vertex>`);
      shader.fragmentShader = shader.fragmentShader
        .replace("#include <common>", `#include <common>\n${PARS}`)
        .replace("#include <clipping_planes_fragment>", `#include <clipping_planes_fragment>\n${HURT_GONE}`)
        .replace("#include <color_fragment>", `#include <color_fragment>\n${HURT_COLOR}`)
        .replace("#include <roughnessmap_fragment>", `#include <roughnessmap_fragment>\n${HURT_ROUGH}`)
        .replace("#include <normal_fragment_maps>", `#include <normal_fragment_maps>\n${HURT_NORMAL}`)
        .replace("#include <lights_physical_pars_fragment>", chunks.lights_physical_pars_fragment.replace(WRAP_FROM, WRAP_TO))
        .replace("#include <lights_fragment_maps>", chunks.lights_fragment_maps.replace(IBL_FROM, IBL_TO))
        .replace("#include <lights_fragment_end>", `#include <lights_fragment_end>\n${AFTER}`);
    };
    mat.needsUpdate = true;
  }

  setStage(look) {
    this.sunPower = look.sun.power;
    this._preset = -1; // apply again
  }

  /** The sky reflection of the stage (a PMREM texture). */
  setEnv(tex) {
    this._env = tex;
    this._preset = -1;
  }

  setOn(on) {
    this.on = on;
    this._preset = -1;
    if (!on) {
      const U = this.U;
      U.uBoopWrap.value = 0;
      U.uBoopThrough.value = 0;
      U.uBoopRim.value = 0;
      U.uBoopIbl.value = 1;
      U.uBoopKey.value = 1;
      U.uBoopRimSun.value = 0;
      for (const m of this._mats()) {
        if (m.envMap) {
          m.envMap = null;
          m.needsUpdate = true;
        }
        m.envMapIntensity = 1;
      }
      // The room's own style again
      this.studio._applyPresetStyle?.(this.studio.currentPreset);
    }
  }

  /** The material's name in the family now ("gel", "silicone", "rubber", "clay"). */
  get family() {
    return (BOOP_FAMILY[this.studio.currentPreset] || BOOP_FAMILY[1]).name;
  }

  _bake() {
    const st = this.studio;
    const pos = st.restPosBuf;
    const sb = st.surfaceBuffers;
    const count = sb?.skinIndexCount || 0;
    if (!pos || !count || count === this._bakeKey) return;
    this._bakeKey = count;
    const bake = bakeThin(pos, sb.skinIndices, count);
    if (!bake) return;
    this.U.uBoopThin.value.dispose();
    this.U.uBoopThin.value = thinTexture(bake);
    this.U.uBoopMin.value.set(bake.min[0], bake.min[1], bake.min[2]);
    this.U.uBoopInv.value.set(bake.inv[0], bake.inv[1], bake.inv[2]);
    this.baked = { size: bake.size, verts: count / 3 };
  }

  /** Each frame while the Range shows: the family of the material that he wears now. */
  update() {
    if (!this.on) return;
    for (const m of this._mats()) this._patch(m);
    if (!this._bakeKey) this._bake();
    const preset = this.studio.currentPreset;
    const mats = this._mats();
    const f = BOOP_FAMILY[preset] || BOOP_FAMILY[1];
    // scene.js sets its own style again at times (a preset change, a new scene message)
    if (preset === this._preset && mats.length === this._nMats && mats[0]?.roughness === f.roughness) return;
    this._preset = preset;
    this._nMats = mats.length;
    const U = this.U;
    U.uBoopWrap.value = f.wrap;
    U.uBoopThrough.value = f.through;
    U.uBoopRim.value = f.rim;
    U.uBoopIbl.value = 0.3;
    U.uBoopSun.value = this.sunPower;
    U.uBoopKey.value = KEY;
    U.uBoopRimSun.value = RIM_SUN;
    for (const m of mats) {
      m.roughness = f.roughness;
      m.clearcoat = f.clearcoat;
      m.clearcoatRoughness = f.clearcoatRoughness;
      m.envMapIntensity = f.env;
      if (m.envMap !== this._env) {
        m.envMap = this._env;
        m.needsUpdate = true;
      }
    }
  }
}

function shadeTexture() {
  const c = document.createElement("canvas");
  c.width = 64;
  c.height = 64;
  const g = c.getContext("2d");
  const grd = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  grd.addColorStop(0, "rgba(255,255,255,1)");
  grd.addColorStop(0.35, "rgba(255,255,255,0.62)");
  grd.addColorStop(0.7, "rgba(255,255,255,0.18)");
  grd.addColorStop(1, "rgba(255,255,255,0)");
  g.fillStyle = grd;
  g.fillRect(0, 0, 64, 64);
  return new THREE.CanvasTexture(c);
}

const SHADE = Object.freeze({ nearA: 0.5, fadeM: 2.6, r0: 0.3, r1: 0.62, depth: 0.74 });

/** How dark and how wide the shade is for a body ``h`` metres over what is under it: {a, r}. */
export function shadeFor(h) {
  const u = Math.max(0, Math.min(1, (Number(h) || 0) / SHADE.fadeM));
  return { a: SHADE.nearA * (1 - u) * (1 - u), r: SHADE.r0 + (SHADE.r1 - SHADE.r0) * u };
}

/**
 * The top of what is under the point (x, y): the highest of ``tops`` ([{x0, x1, y}]) that spans x
 * and is not over y, or ``floorY``.
 */
export function supportUnder(tops, x, y, floorY) {
  let best = floorY;
  for (const t of tops || []) {
    if (x < t.x0 - 0.05 || x > t.x1 + 0.05) continue;
    if (t.y <= y + 0.12 && t.y > best) best = t.y;
  }
  return best;
}

/**
 * The soft shade under Boop: a dark pool on the floor, the ledge or the pad under him. It is at
 * its darkest where he touches and goes as he rises (the sun's own shadow of him is the hard one).
 * It ties him to the ground, which a figure of 75 pixels needs.
 */
export class BoopShade {
  constructor() {
    const mat = new THREE.MeshBasicMaterial({ map: shadeTexture(), color: 0x0d1424, transparent: true, opacity: 0, depthWrite: false, toneMapped: false });
    mat.polygonOffset = true;
    mat.polygonOffsetFactor = -3;
    mat.polygonOffsetUnits = -3;
    const geo = new THREE.PlaneGeometry(2, 2);
    geo.rotateX(-Math.PI / 2);
    this.mesh = new THREE.Mesh(geo, mat);
    this.mesh.name = "look-boop-shade";
    this.mesh.renderOrder = 2;
    this.mesh.visible = false;
  }

  /** Boop's drawn middle x, his lowest point ``yMin``, the tops under the lane, the floor. */
  update(x, yMin, tops, floorY) {
    if (!Number.isFinite(x) || !Number.isFinite(yMin)) {
      this.mesh.visible = false;
      return;
    }
    const top = supportUnder(tops, x, yMin, floorY);
    const { a, r } = shadeFor(yMin - top);
    this.mesh.visible = a > 0.01;
    this.mesh.material.opacity = a;
    this.mesh.position.set(x, top + 0.008, 0);
    this.mesh.scale.set(r, 1, SHADE.depth);
  }
}
