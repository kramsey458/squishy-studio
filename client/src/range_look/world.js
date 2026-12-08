/**
 * The Range's look: the ground and the midground, as real 3D land under the stage's own sun.
 *
 * From near to far, with no hard line: the lane (a deck with a kerb, the floor that the physics
 * knows), a shoulder with ground cover that sways and that a great hit ripples, land that rolls and
 * rises to the horizon, and simple painted set pieces on it (painted trees and hedgerows, a
 * fence, the place's landmark behind the goal). Everything here is lit by the one sun and fades into the one haze. Each layer
 * is drawn only round the camera, so a stage of any width costs the same.
 */

import * as THREE from "../../vendor/three/three.module.min.js";
import { BUSH_CELLS, LookFlats, TREE_CELLS } from "./flats.js";
import { LOOK_NOISE_GLSL, LOOK_U, mesh, painted, roundedBox, setTones, solid } from "./materials.js";
import { sunVector } from "./palette.js";

export const LANE_HALF_Z = 0.8; // the physics lane is 1.6 m deep
export const GROUND_DROP = 0.07; // the shoulder lies this far under the lane's top
const LANDMARK_Z = -96; // the place's landmark stands this far behind the lane

const smooth = (a, b, x) => {
  const t = Math.max(0, Math.min(1, (x - a) / (b - a)));
  return t * t * (3 - 2 * t);
};

/** The land's height (m over the shoulder) at world x, z: the same sum of waves as LAND_GLSL. */
export function landHeight(x, z, land) {
  const d = Math.max(0, -z - 7);
  const ramp = smooth(0, 30, d);
  const roll = Math.sin(x * 0.031 + z * 0.017 + 1.3) * 0.5 + Math.sin(x * 0.013 - z * 0.041 + 4.1) * 0.35 + Math.sin(x * 0.071 + z * 0.053) * 0.15;
  const ridge = land.ridge * smooth(40, 120, d) * (0.6 + 0.4 * Math.sin(x * 0.021 + 2.0));
  return ramp * (land.rise * d + land.roll * roll) + ridge;
}

export const LAND_GLSL = `
uniform vec3 uLand; // rise (m/m), roll (m), ridge (m)
float lookLand(vec2 p) {
  float d = max(0.0, -p.y - 7.0);
  float ramp = smoothstep(0.0, 30.0, d);
  float roll = sin(p.x * 0.031 + p.y * 0.017 + 1.3) * 0.5 + sin(p.x * 0.013 - p.y * 0.041 + 4.1) * 0.35 + sin(p.x * 0.071 + p.y * 0.053) * 0.15;
  float ridge = uLand.z * smoothstep(40.0, 120.0, d) * (0.6 + 0.4 * sin(p.x * 0.021 + 2.0));
  return ramp * (uLand.x * d + uLand.y * roll) + ridge;
}`;

const U_LAND = { value: new THREE.Vector3(0.035, 2.0, 3.5) };

/**
 * Worn earth: bare patches with a clear edge. Most of the ground is bare at the lane's edge, and
 * the patches end 5 m behind it. The land's paint and the cover's blades share this one shape.
 */
const WEAR_GLSL = `
float lookWear(vec3 wp) {
  float d = abs(wp.z) - ${LANE_HALF_Z.toFixed(2)};
  float n = lookNoise(vec3(wp.x * 0.42, 1.0, wp.z * 0.7)) * 0.66 + lookNoise(vec3(wp.x * 1.7, 2.0, wp.z * 2.3)) * 0.34;
  float thr = mix(0.26, 0.98, smoothstep(0.0, 5.0, d));
  return smoothstep(thr - 0.07, thr + 0.07, n);
}`;

/** The broad painted patches of the meadow: the ground and its cover share them. */
const PATCH_GLSL = `
uniform vec3 uG2Shade; uniform vec3 uG2Base; uniform vec3 uG2Lit;
uniform vec3 uSoilShade; uniform vec3 uSoilBase; uniform vec3 uSoilLit;
uniform float uGroundSun;
vec3 lookFillC; // the ground's own colour, kept for the shadow's fill
float lookPatchAt(vec3 wp) {
  return lookNoise(vec3(wp.x * 0.11, 3.0, wp.z * 0.17)) * 0.6 + lookNoise(vec3(wp.x * 0.027, 7.0, wp.z * 0.045)) * 0.4;
}
// The ground's depth (round 11: one even green from the lane to the hedge held the eye). Near the
// lane the ground is worn to earth, with a ragged edge; behind it the tone lifts and cools with
// the distance, until the haze takes it. Boop and the goal then stand on the deepest tones.
${WEAR_GLSL}
float lookDeep(vec3 wp) {
  // Two steps: the first metres behind the lane, then the field up to its far hedgerows
  float d = -wp.z - ${LANE_HALF_Z.toFixed(2)};
  return 0.42 * smoothstep(0.6, 9.0, d) + 0.58 * smoothstep(7.0, 46.0, d);
}
// The band of ground that the play view shows behind Boop (he is 0.4 m tall, and the first 20 m of
// ground lie behind him at his height): 1 in the band, 0 behind it. The band is darker, quieter and
// cooler than he is, so the eye finds him first.
float lookNear(vec3 wp) {
  return 1.0 - smoothstep(5.0, 22.0, -wp.z - ${LANE_HALF_Z.toFixed(2)});
}
// The first 10 m: in the launcher's view this ground is right behind Boop's own outline
float lookNear2(vec3 wp) {
  return 1.0 - smoothstep(6.0, 11.0, -wp.z - ${LANE_HALF_Z.toFixed(2)});
}`;

// How much sun a flat piece of ground gets with no shadow (the sun's power, its height and the wrap)
const U_GROUND_SUN = { value: 0.5 };

// A shadow on the ground keeps a share of the sun's level, in a tone between the sun and the sky:
// a painter's half tone. Without it a large shadow (a tower's, a ceiling's) is a near-black hole
// in the dark band behind the lane.
const GROUND_FILL = 0.6;
const FILL_GLSL = `{
  vec3 lookFull = lookFillC * uLookSunCol * uGroundSun;
  float lookLm = dot(lookFull, vec3(0.2126, 0.7152, 0.0722));
  float lookSh = 1.0 - clamp(dot(reflectedLight.directDiffuse, vec3(0.2126, 0.7152, 0.0722)) / max(lookLm, 1e-5), 0.0, 1.0);
  gl_FragColor.rgb += lookSh * lookLm * mix(uLookSunCol, uLookSkyCol, 0.3) * ${GROUND_FILL.toFixed(2)};
}`;

function patchUniforms() {
  return {
    uG2Shade: { value: new THREE.Color() },
    uG2Base: { value: new THREE.Color() },
    uG2Lit: { value: new THREE.Color() },
    uSoilShade: { value: new THREE.Color() },
    uSoilBase: { value: new THREE.Color() },
    uSoilLit: { value: new THREE.Color() },
    uLand: U_LAND,
    uGroundSun: U_GROUND_SUN,
  };
}

function setPatch(u, ground) {
  u.uG2Shade.value.setHex(ground.grass2.shade);
  u.uG2Base.value.setHex(ground.grass2.base);
  u.uG2Lit.value.setHex(ground.grass2.lit);
  u.uSoilShade.value.setHex(ground.soil.shade);
  u.uSoilBase.value.setHex(ground.soil.base);
  u.uSoilLit.value.setHex(ground.soil.lit);
}

function merge(geos) {
  let n = 0;
  let ni = 0;
  for (const g of geos) {
    n += g.attributes.position.count;
    ni += g.index ? g.index.count : g.attributes.position.count;
  }
  const pos = new Float32Array(n * 3);
  const nor = new Float32Array(n * 3);
  const idx = new Uint32Array(ni);
  let o = 0;
  let oi = 0;
  for (const g of geos) {
    pos.set(g.attributes.position.array, o * 3);
    nor.set(g.attributes.normal.array, o * 3);
    const c = g.attributes.position.count;
    if (g.index) for (let i = 0; i < g.index.count; i++) idx[oi++] = g.index.array[i] + o;
    else for (let i = 0; i < c; i++) idx[oi++] = i + o;
    o += c;
  }
  const out = new THREE.BufferGeometry();
  out.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  out.setAttribute("normal", new THREE.BufferAttribute(nor, 3));
  out.setIndex(new THREE.BufferAttribute(idx, 1));
  return out;
}

const at = (g, x, y, z) => g.translate(x, y, z);

/** A soft blob with the normals of one ball (foliage that takes the light like a soft puff). */
function blob(r, sx = 1, sy = 1, sz = 1, detail = 2) {
  const g = new THREE.IcosahedronGeometry(r, detail);
  g.scale(sx, sy, sz);
  return g;
}

const hash = (k, salt) => {
  let x = (Math.imul((k | 0) ^ 0x9e3779b9, 0x85ebca6b) ^ Math.imul(salt | 0, 0xc2b2ae35)) >>> 0;
  x = Math.imul(x ^ (x >>> 16), 0x7feb352d) >>> 0;
  x = Math.imul(x ^ (x >>> 15), 0x846ca68b) >>> 0;
  return ((x ^ (x >>> 16)) >>> 0) / 4294967296;
};

// ---------------------------------------------------------------------------
// Set pieces: each kind is a list of parts {geo, tone}
// ---------------------------------------------------------------------------

const LEAF = "leaf";
const BARK = "bark";

/**
 * How each kind of tree stands in the midground. The trees are painted flats (flats.js). ``size``:
 * the side of a tree's cell (m); ``rows``: where single trees stand (m behind the lane); ``hedges``:
 * the lines of bushes between the fields; ``bush``: the side of a bush's cell (m); ``rad`` and
 * ``tall``: the tree's shade on the land. Nothing tall stands in the first 40 m behind the lane:
 * the lens is long, and the eye must stay on Boop and the rig.
 */
const FLORA = {
  round: { size: 11.5, rows: [-52, -68, -86, -106, -128], hedges: [-60, -92, -120], bush: 5.5, rad: 3.6, tall: 6.5 },
  cypress: { size: 10.5, rows: [-56, -74, -96, -122], hedges: [-66, -108], bush: 4.5, rad: 1.2, tall: 7, formal: 9, dark: 0.2 },
  poplar: { size: 13, rows: [-54, -70, -88, -108, -130], hedges: [-62, -98], bush: 5, rad: 1.8, tall: 9 },
  pine: { size: 12, rows: [-44, -56, -70, -86, -104, -126], hedges: [], bush: 4, rad: 2.6, tall: 8, thick: 0.25, dark: 0.1 },
  scrub: { size: 2.6, rows: [-10, -15, -22, -31, -43, -58, -78], hedges: [], bush: 2.2, rad: 1.0, tall: 0.8, small: true },
  // An airfield: few round trees, far back, and one far hedge (the Open Field)
  open: { size: 12.5, rows: [-74, -102, -132], hedges: [-120], bush: 5.5, rad: 3.8, tall: 7, thick: -0.14 },
};

/** The flora of ``fl`` between x0 and x1: [x, z, size, cell, flip, tone, 1 a tree or 0 a bush]. */
function placeFlora(fl, out, x0, x1) {
  fl.rows.forEach((zr, ri) => {
    const lined = Boolean(fl.formal) && ri % 2 === 0; // an avenue: even gaps, one line
    const period = fl.small ? 4 : fl.formal ? fl.formal : 9 + 1.5 * ri;
    for (let k = Math.floor(x0 / period); k <= Math.ceil(x1 / period); k++) {
      const xk = k * period;
      const grove = Math.sin(xk * 0.019 + ri * 1.7) + Math.sin(xk * 0.0071 + ri * 0.9);
      let share = fl.small ? 0.5 : (ri === 0 ? 0.12 + 0.1 * grove : 0.32 + 0.24 * grove) + (fl.thick || 0);
      if (lined) share = Math.sin(xk * 0.011 + ri) > -0.3 ? 0.92 : 0;
      else if (fl.formal) share = 0.22;
      if (hash(k, 31 + ri) > share) continue;
      const x = xk + (hash(k, 41 + ri) - 0.5) * period * (lined ? 0.06 : 0.9);
      const z = zr + (hash(k, 51 + ri) - 0.5) * (lined ? 0.5 : 6 + 2 * ri);
      const size = fl.size * (lined ? 0.92 + 0.12 * hash(k, 61 + ri) : 0.76 + 0.46 * hash(k, 61 + ri));
      out.push([x, z, size, Math.floor(hash(k, 71 + ri) * TREE_CELLS) % TREE_CELLS, hash(k, 73 + ri) < 0.5 ? -1 : 1, (hash(k, 81 + ri) - 0.5) * 0.14 - (fl.dark || 0), 1]);
    }
  });
  fl.hedges.forEach((zr, hi) => {
    const period = fl.bush * 0.6;
    for (let k = Math.floor(x0 / period); k <= Math.ceil(x1 / period); k++) {
      const xk = k * period;
      // Gaps in the line (a gate, a fallen stretch)
      if (Math.sin(xk * 0.031 + hi * 2.1) + 0.5 * Math.sin(xk * 0.0113 + hi) < -0.8) continue;
      const z = zr + 7 * Math.sin(xk * 0.017 + hi * 1.9) + (hash(k, 101 + hi) - 0.5) * 1.2;
      const size = fl.bush * (0.72 + 0.5 * hash(k, 111 + hi));
      out.push([xk + (hash(k, 121 + hi) - 0.5) * period * 0.6, z, size, BUSH_CELLS[hash(k, 131 + hi) < 0.5 ? 0 : 1], hash(k, 141 + hi) < 0.5 ? -1 : 1, (hash(k, 151 + hi) - 0.5) * 0.12 - 0.04, 0]);
    }
  });
}

/** The tones of foliage and bark in a stage, from its ground palette. */
function kitTones(look) {
  const g = look.ground;
  const snow = look.key === "alpine";
  return {
    leaf: snow ? { shade: 0x2f4a54, base: 0x4f7470, lit: 0xdfe8ee } : { shade: mixHex(g.grass.shade, 0x1c3a2c, 0.45), base: mixHex(g.grass.base, 0x2f6a3a, 0.4), lit: g.grass.lit },
    bark: { shade: 0x3a2a22, base: 0x6b5140, lit: 0xa98a6c },
    // The hedge stands right behind Boop's head: deep and quiet, never a bright band
    hedge: snow ? { shade: 0x2f4a54, base: 0x45666a, lit: 0xb9c6d0 } : { shade: mixHex(g.grass.shade, 0x2a3632, 0.8), base: mixHex(g.grass.shade, 0x3c5048, 0.8), lit: mixHex(g.grass.base, 0x566c5e, 0.8) },
    wood: { shade: 0x5c4630, base: 0x94765a, lit: 0xcbb190 },
    wall: g.trim,
    // A pile of the place's bricks behind the fence: the wall's hue, much quieter (the goal alone has a strong red)
    pile: { shade: mixHex(g.trim.shade, 0x4a4038, 0.6), base: mixHex(g.trim.base, 0x7a6a5c, 0.62), lit: mixHex(g.trim.lit, 0xa89a88, 0.62) },
    roof: { shade: 0x2c3038, base: 0x4c525c, lit: 0x8c949c },
    stone: { shade: 0x77787c, base: 0xb3b0a8, lit: 0xe6e0d2 },
    pale: { shade: 0x9aa4b0, base: 0xe4e6e0, lit: 0xfffaf0 },
    straw: { shade: 0x8a7038, base: 0xd0b060, lit: 0xf2dc94 },
    rock: g.soil,
    // A small rock near the lane has the ground's tone (the landmark alone has the strong red)
    boulder: { shade: mixHex(g.soil.shade, g.grass.shade, 0.55), base: mixHex(g.soil.base, g.grass.base, 0.6), lit: mixHex(g.soil.lit, g.grass.lit, 0.6) },
  };
}

function mixHex(a, b, t) {
  const ca = new THREE.Color(a);
  const cb = new THREE.Color(b);
  return ca.lerp(cb, t).getHex();
}

/** A box with a small bevel, placed with its base at y. */
const block = (w, h, d, x, y, z, r = 0.12) => at(roundedBox(w, h, d, r, 1), x, y + h / 2, z);

function gable(w, h, d) {
  // A roof prism: its ridge along z
  const s = new THREE.Shape();
  s.moveTo(-w / 2, 0);
  s.lineTo(0, h);
  s.lineTo(w / 2, 0);
  s.lineTo(-w / 2, 0);
  const g = new THREE.ExtrudeGeometry(s, { depth: d, bevelEnabled: false });
  g.translate(0, 0, -d / 2);
  return g;
}

const LANDMARKS = {
  /** A stunt barn with a silo. */
  barn() {
    return [
      { geo: merge([block(11, 5.2, 15, 0, 0, 0, 0.1)]), tone: "wall" },
      { geo: merge([at(gable(12.4, 3.4, 16), 0, 5.2, 0), at(new THREE.SphereGeometry(2.7, 16, 8, 0, 6.3, 0, 1.6), 10.5, 11.0, 2)]), tone: "roof" },
      { geo: merge([block(3.4, 4.0, 0.3, 0, 0, 7.5, 0.05), block(11.4, 0.35, 15.4, 0, 5.0, 0, 0.05), block(0.4, 5.2, 0.4, -5.5, 0, 7.5, 0.05), block(0.4, 5.2, 0.4, 5.5, 0, 7.5, 0.05)]), tone: "pale" },
      { geo: at(new THREE.CylinderGeometry(2.6, 2.6, 11, 20), 10.5, 5.5, 2), tone: "pale" },
    ];
  },
  /** A glass house with a dome. */
  glasshouse() {
    return [
      { geo: merge([block(22, 5.0, 9, 0, 0, 0, 0.1), at(new THREE.SphereGeometry(5.2, 20, 10, 0, 6.3, 0, 1.6), 0, 5.0, 0), at(new THREE.CylinderGeometry(4.0, 4.0, 1.2, 20), 0, 5.4, 0)]), tone: "pale" },
      { geo: merge([block(22.6, 0.5, 9.6, 0, 0, 0, 0.05), block(22.6, 0.4, 9.6, 0, 4.9, 0, 0.05), block(0.5, 5.0, 9.4, -7.3, 0, 0, 0.05), block(0.5, 5.0, 9.4, 7.3, 0, 0, 0.05), block(0.5, 5.0, 9.4, -3.6, 0, 0, 0.05), block(0.5, 5.0, 9.4, 3.6, 0, 0, 0.05), at(new THREE.SphereGeometry(0.6, 10, 8), 0, 10.4, 0)]), tone: "wall" },
    ];
  },
  /** A lighthouse on a head. */
  lighthouse() {
    return [
      { geo: merge([at(new THREE.CylinderGeometry(1.7, 2.6, 14, 18), 0, 7, 0), block(7, 3.2, 5, -5.5, 0, 0, 0.1)]), tone: "pale" },
      { geo: merge([at(new THREE.CylinderGeometry(2.2, 2.2, 0.5, 18), 0, 14.2, 0), at(new THREE.ConeGeometry(1.9, 1.8, 18), 0, 17.5, 0), at(new THREE.CylinderGeometry(1.75, 2.4, 2.4, 18), 0, 5.2, 0), at(gable(7.6, 1.8, 5.6), -5.5, 3.2, 0)]), tone: "wall" },
      { geo: at(new THREE.CylinderGeometry(1.5, 1.5, 2.0, 12), 0, 15.5, 0), tone: "roof" },
    ];
  },
  /** Kiln chimneys of a brickworks. */
  kiln() {
    return [
      { geo: merge([at(new THREE.CylinderGeometry(1.1, 1.9, 19, 14), -6, 9.5, 0), at(new THREE.CylinderGeometry(0.9, 1.6, 15, 14), 5, 7.5, -4), block(16, 4.6, 9, 0, 0, 0, 0.1), at(new THREE.SphereGeometry(4.4, 16, 8, 0, 6.3, 0, 1.6), 9, 3.0, 2)]), tone: "wall" },
      { geo: merge([at(new THREE.CylinderGeometry(1.3, 1.3, 0.7, 14), -6, 19.0, 0), at(new THREE.CylinderGeometry(1.1, 1.1, 0.6, 14), 5, 15.0, -4), at(gable(17, 2.6, 9.8), 0, 4.6, 0)]), tone: "roof" },
    ];
  },
  /** A timber mill with a steep roof. */
  mill() {
    return [
      { geo: merge([block(9, 4.4, 8, 0, 0, 0, 0.1), block(4.5, 3.0, 5, 6.4, 0, 0.5, 0.1)]), tone: "wood" },
      { geo: merge([at(gable(10.6, 5.2, 9.2), 0, 4.4, 0), at(gable(5.6, 2.6, 6), 6.4, 3.0, 0.5)]), tone: "pale" },
      { geo: merge([block(1.0, 3.2, 1.0, 2.4, 7.0, -1.5, 0.05)]), tone: "stone" },
    ];
  },
  /** A brick water tower and a halt (the Brick Viaduct): they stand behind the viaduct's arches. */
  tower() {
    return [
      { geo: merge([at(new THREE.CylinderGeometry(2.2, 2.7, 12, 18), 0, 6, 0), block(10, 4.2, 6.5, -10, 0, 1, 0.1)]), tone: "wall" },
      { geo: merge([at(new THREE.CylinderGeometry(3.7, 3.7, 4.2, 20), 0, 14.1, 0), at(new THREE.ConeGeometry(4.0, 1.8, 20), 0, 17.1, 0), at(gable(11.2, 2.4, 7.4), -10, 4.2, 1)]), tone: "roof" },
      { geo: merge([at(new THREE.CylinderGeometry(2.9, 2.9, 0.5, 18), 0, 11.9, 0), block(10.4, 0.35, 6.9, -10, 4.0, 1, 0.05)]), tone: "pale" },
    ];
  },
  /** A barrel hangar and a wind sock on its mast (the Open Field). */
  hangar() {
    // A half barrel with its axis along z: the open end looks at the lane
    const shell = new THREE.CylinderGeometry(7.5, 7.5, 22, 24, 1, false, Math.PI / 2, Math.PI);
    shell.rotateX(Math.PI / 2);
    const sock = new THREE.CylinderGeometry(0.28, 0.62, 3.2, 10);
    sock.rotateZ(Math.PI / 2 + 0.2);
    return [
      { geo: shell, tone: "pale" },
      { geo: merge([block(9.5, 5.0, 0.5, 0, 0, 11, 0.05), block(15.4, 0.5, 22.4, 0, 0, 0, 0.05)]), tone: "roof" },
      { geo: merge([at(new THREE.CylinderGeometry(0.11, 0.16, 9, 8), 13, 4.5, 6)]), tone: "stone" },
      { geo: at(sock, 14.7, 8.5, 6), tone: "straw" },
    ];
  },
  /** A sandstone arch and a mesa. */
  arch() {
    const arc = new THREE.TorusGeometry(8, 2.4, 8, 16, Math.PI);
    return [
      { geo: merge([at(arc, 0, 0, 0), block(15, 11, 12, 21, 0, -6, 1.2), block(10, 15, 10, 27, 0, -10, 1.2), block(7, 4, 8, -14, 0, -3, 1.0)]), tone: "rock" },
    ];
  },
};

const PROPS = {
  fence() {
    // One bay of 2.5 m: a post and two rails
    return [{ geo: merge([block(0.13, 1.15, 0.13, 0, 0, 0, 0.02), block(2.5, 0.1, 0.05, 1.25, 0.82, 0.04, 0.015), block(2.5, 0.1, 0.05, 1.25, 0.42, 0.04, 0.015)]), tone: "wood", bay: 2.5 }];
  },
  hedge() {
    return [{ geo: merge([block(2.9, 1.15, 0.95, 1.25, 0, 0, 0.07)]), tone: "hedge", bay: 2.5 }];
  },
  wire() {
    // One bay of an airfield's fence: a pale post and two wires
    return [{ geo: merge([block(0.1, 1.05, 0.1, 0, 0, 0, 0.02), block(2.5, 0.025, 0.025, 1.25, 0.9, 0.03, 0.01), block(2.5, 0.025, 0.025, 1.25, 0.5, 0.03, 0.01)]), tone: "stone", bay: 2.5 }];
  },
  bale() {
    const g = new THREE.CylinderGeometry(0.62, 0.62, 1.2, 18);
    g.rotateX(Math.PI / 2);
    return [{ geo: at(g, 0, 0.62, 0), tone: "straw", near: true }];
  },
  urn() {
    return [{ geo: merge([at(new THREE.CylinderGeometry(0.45, 0.3, 0.8, 12), 0, 0.9, 0), block(0.8, 0.5, 0.8, 0, 0, 0, 0.04), at(blob(0.55, 1, 0.9, 1, 1), 0, 1.6, 0)]), tone: "stone", near: true }];
  },
  bollard() {
    // A mooring bollard of pale granite on a plinth (a dark one read as a shape in the air: round
    // 11). It stands at the quay's rope, and it is no taller than the rope's posts (a row of big
    // ones each 5 m held the eye: round 15).
    return [{ geo: merge([block(0.7, 0.1, 0.7, 0, 0, 0, 0.03), at(new THREE.CylinderGeometry(0.17, 0.23, 0.56, 14), 0, 0.38, 0), at(new THREE.CylinderGeometry(0.27, 0.27, 0.12, 14), 0, 0.72, 0)]), tone: "stone", near: true }];
  },
  rope() {
    // One bay of a quay's rail: a timber post and a rope that hangs to the next post
    const parts = [block(0.14, 1.0, 0.14, 0, 0, 0, 0.03)];
    const pt = (t) => [2.5 * t, 0.86 - 0.3 * (1 - (2 * t - 1) * (2 * t - 1))];
    for (let i = 0; i < 6; i++) {
      const [ax, ay] = pt(i / 6);
      const [bx, by] = pt((i + 1) / 6);
      const seg = new THREE.CylinderGeometry(0.022, 0.022, Math.hypot(bx - ax, by - ay) + 0.01, 6);
      seg.rotateZ(Math.atan2(by - ay, bx - ax) - Math.PI / 2);
      parts.push(at(seg, 0.5 * (ax + bx), 0.5 * (ay + by), 0.03));
    }
    return [{ geo: merge(parts), tone: "wood", bay: 2.5 }];
  },
  crate() {
    return [{ geo: merge([block(1.1, 1.0, 1.1, 0, 0, 0, 0.03), block(0.9, 0.8, 0.9, 0.9, 0, 0.5, 0.03)]), tone: "wood", near: true }];
  },
  brickpile() {
    return [{ geo: merge([block(1.6, 0.7, 1.0, 0, 0, 0, 0.03), block(1.0, 0.5, 0.9, 0.2, 0.7, 0, 0.03)]), tone: "pile", near: true }];
  },
  logpile() {
    const log = (x, y) => {
      const g = new THREE.CylinderGeometry(0.28, 0.28, 2.6, 10);
      g.rotateX(Math.PI / 2);
      return at(g, x, y, 0);
    };
    return [{ geo: merge([log(-0.58, 0.28), log(0, 0.28), log(0.58, 0.28), log(-0.29, 0.78), log(0.29, 0.78)]), tone: "wood", near: true }];
  },
  rock() {
    return [{ geo: merge([at(blob(0.9, 1.3, 0.75, 1.0, 0), 0, 0.4, 0), at(blob(0.55, 1.2, 0.8, 1.0, 0), 1.0, 0.25, 0.3)]), tone: "boulder" }];
  },
  cactus() {
    return [{ geo: merge([block(0.34, 2.2, 0.34, 0, 0, 0, 0.16), block(0.24, 0.9, 0.24, 0.55, 0.9, 0, 0.11), block(0.6, 0.22, 0.22, 0.3, 0.9, 0, 0.1)]), tone: LEAF }];
  },
};

// ---------------------------------------------------------------------------
// The world
// ---------------------------------------------------------------------------

const _m = new THREE.Matrix4();
const _p = new THREE.Vector3();
const _s = new THREE.Vector3();
const _qt = new THREE.Quaternion();
const _e = new THREE.Euler();

export class LookWorld {
  /**
   * @param {number} floorY  the lane's top (the physics floor)
   * @param {number} wallX   the room's left wall (a real wall: Boop can hit it)
   * @param {THREE.WebGLRenderer} renderer  for the one-time paint of the trees
   */
  constructor(floorY, wallX, renderer) {
    this.floorY = floorY;
    this.wallX = wallX;
    this.group = new THREE.Group();
    this.group.name = "look-world";
    this.look = null;
    this.frame = { cx: 0, w: 6.8, h: 3.8, D: 9.8 };
    this.grassCount = 12000;
    this.density = 1;
    this._kit = null;
    this._scatterKey = "";
    this._buildLand();
    this._buildLane();
    this._buildGrass(this.grassCount);
    this.flats = new LookFlats(renderer);
    this.group.add(this.flats.mesh);
  }

  // ---- The land ---------------------------------------------------------------

  _buildLand() {
    // A grid that follows the camera in whole steps (the hills never swim): 2.5 m columns, rows
    // that grow with the distance
    const stepX = 2.5;
    const cols = 128;
    // In front of the lane the land is flat; it reaches far toward the camera, because the floor
    // stands at 30 to 40 percent of the view's height and a view zoomed far out sees 100 m and more
    // of it (range_logic LENS and seatUp)
    const zs = [400, 160, 70, 34, 14, 6, 2.5, 1.2, LANE_HALF_Z + 0.02];
    for (let z = -LANE_HALF_Z - 0.02; z > -7; z -= 0.75) zs.push(z);
    // The land ends where the first painted ridge stands (far.js)
    for (let z = -7, s = 1.2; z > -146; z -= s, s *= 1.09) zs.push(z);
    zs.push(-146);
    const rows = zs.length;
    const pos = new Float32Array(rows * (cols + 1) * 3);
    let o = 0;
    for (let r = 0; r < rows; r++) {
      for (let c = 0; c <= cols; c++) {
        pos[o++] = (c - cols / 2) * stepX;
        pos[o++] = 0;
        pos[o++] = zs[r];
      }
    }
    const idx = [];
    for (let r = 0; r < rows - 1; r++) {
      for (let c = 0; c < cols; c++) {
        const a = r * (cols + 1) + c;
        const b = a + cols + 1;
        idx.push(a, a + 1, b, a + 1, b + 1, b);
      }
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    geo.setIndex(idx);
    geo.computeVertexNormals();
    this.landStep = stepX;
    this.landU = patchUniforms();
    const mat = painted(
      { shade: 0x3d6b34, base: 0x6fa544, lit: 0xb4cf62 },
      {
        macro: 0.14,
        key: "land",
        extra: {
          uniforms: this.landU,
          pars: PATCH_GLSL,
          lum: `float lookPa = lookPatchAt(vLookWp); float lookDp = lookDeep(vLookWp); float lookNb = lookNear(vLookWp); lookL += (lookPa - 0.5) * (0.4 - 0.2 * lookNb) - 0.1 - 0.2 * lookNb - 0.1 * lookNear2(vLookWp) + 0.22 * lookDp;`,
          color: `{
  float lookPb = smoothstep(0.5, 0.64, lookNoise(vec3(vLookWp.x * 0.021, 11.0, vLookWp.z * 0.05)));
  diffuseColor.rgb = mix(diffuseColor.rgb, lookRamp(uG2Shade, uG2Base, uG2Lit, lookL), lookPb * 0.85);
  // A margin of bare soil along the lane, and worn earth behind it with a ragged edge
  float lookEdge = 1.0 - smoothstep(${(LANE_HALF_Z + 0.22).toFixed(2)}, ${(LANE_HALF_Z + 0.5).toFixed(2)}, abs(vLookWp.z));
  float lookWr = lookWear(vLookWp);
  diffuseColor.rgb = mix(diffuseColor.rgb, lookRamp(uSoilShade, uSoilBase, uSoilLit, lookL + 0.12 + 0.1 * lookNoise(vLookWp * 5.0)), max(lookEdge, lookWr * 0.92));
  // Lighter and cooler with the distance
  diffuseColor.rgb = mix(diffuseColor.rgb, uLookHazeCol, 0.24 * lookDp);
  // The band behind Boop: less colour and a cooler tone, so that he is the warm thing in front of it
  diffuseColor.rgb = mix(diffuseColor.rgb, vec3(dot(diffuseColor.rgb, vec3(0.2126, 0.7152, 0.0722))) * vec3(0.88, 0.98, 1.12), 0.4 * lookNb);
  lookFillC = diffuseColor.rgb;
}`,
          final: FILL_GLSL,
          vertex: (vs) =>
            vs
              .replace("#include <common>", `#include <common>\n${LAND_GLSL}`)
              .replace(
                "#include <beginnormal_vertex>",
                `vec2 lookXz = (modelMatrix * vec4(position, 1.0)).xz;
float lookH0 = lookLand(lookXz);
vec3 objectNormal = normalize(vec3(lookH0 - lookLand(lookXz + vec2(1.0, 0.0)), 1.0, lookH0 - lookLand(lookXz + vec2(0.0, 1.0))));`
              )
              .replace("#include <begin_vertex>", `vec3 transformed = vec3(position.x, lookH0, position.z);`),
        },
      }
    );
    this.landMat = mat;
    this.land = new THREE.Mesh(geo, mat);
    this.land.receiveShadow = true;
    this.land.frustumCulled = false;
    this.land.position.set(0, this.floorY - GROUND_DROP, 0);
    this.group.add(this.land);
  }

  // ---- The lane ---------------------------------------------------------------

  _buildLane() {
    const len = 900;
    const x0 = this.wallX - 0.6;
    // The lane's own picture: boards across the lane, each metre a shade apart (a slide shows its speed)
    this.laneMat = solid("wood", { tones: { shade: 0x7a5a3c, base: 0xb48d62, lit: 0xdcbb8e }, bump: 0.8, macro: 0.08, key: "lane", picture: "lane" });
    const deck = mesh(roundedBox(len, 0.16, 2 * LANE_HALF_Z, 0.02, 1), this.laneMat, { cast: false });
    deck.position.set(x0 + len / 2, this.floorY - 0.08, 0);
    this.group.add(deck);
    // A kerb on each side: a painted timber rail, a little under the lane's top (nothing to trip on)
    this.kerbMat = solid("oxide", { bump: 0, macro: 0.1, key: "kerb" });
    for (const sz of [-1, 1]) {
      const kerb = mesh(roundedBox(len, 0.11, 0.09, 0.018, 1), this.kerbMat, { cast: false });
      kerb.position.set(x0 + len / 2, this.floorY - 0.065, sz * (LANE_HALF_Z + 0.045));
      this.group.add(kerb);
    }
    // The wall at the lane's start: the physics has a wall here, so the look has one
    this.wallMat = solid("wood", { key: "startwall", macro: 0.12 });
    this.wallTrim = solid("iron", { bump: 0 });
    const wall = new THREE.Group();
    const H = 5.2;
    // The wall casts no shadow: it stands out of the launcher view, and its shadow lay over the
    // grass behind the sling with no cause in the picture (round 4)
    const body = mesh(roundedBox(0.3, H, 2 * LANE_HALF_Z + 0.5, 0.02, 1), this.wallMat, { cast: false });
    body.position.set(-0.15, H / 2, 0);
    wall.add(body);
    for (const y of [0.12, 1.6, 3.2, H - 0.1]) {
      const band = mesh(roundedBox(0.36, 0.14, 2 * LANE_HALF_Z + 0.56, 0.015, 1), this.wallTrim, { cast: false });
      band.position.set(-0.15, y, 0);
      wall.add(band);
    }
    for (const z of [-LANE_HALF_Z - 0.2, LANE_HALF_Z + 0.2]) {
      const post = mesh(roundedBox(0.22, H + 0.3, 0.22, 0.02, 1), this.wallTrim, { cast: false });
      post.position.set(-0.15, (H + 0.3) / 2, z);
      wall.add(post);
    }
    wall.position.set(this.wallX, this.floorY - GROUND_DROP, 0);
    this.startWall = wall;
    this.group.add(wall);
  }

  // ---- The ground cover -------------------------------------------------------

  _buildGrass(count) {
    if (this.grass) {
      this.group.remove(this.grass);
      this.grass.geometry.dispose();
    }
    this.grassCount = count;
    // One tuft: three blades, each a tapered strip (two steps)
    const pos = [];
    const idx = [];
    const tip = [];
    const blades = [
      [0.0, 0.0, 1.0],
      [2.1, 0.6, 0.82],
      [4.2, -0.5, 0.9],
    ];
    for (const [yaw, lean, hgt] of blades) {
      const b = pos.length / 3;
      const c = Math.cos(yaw);
      const s = Math.sin(yaw);
      const w = 0.02;
      const pts = [
        [-w, 0, 0],
        [w, 0, 0],
        [-w * 0.7, 0.5 * hgt, 0.12 * lean],
        [w * 0.7, 0.5 * hgt, 0.12 * lean],
        [0, hgt, 0.34 * lean],
      ];
      for (const [x, y, z] of pts) {
        pos.push(x * c + (z + 0.02 * lean) * s, y, -x * s + (z + 0.02 * lean) * c);
        tip.push(y / hgt);
      }
      idx.push(b, b + 1, b + 2, b + 1, b + 3, b + 2, b + 2, b + 3, b + 4);
    }
    const geo = new THREE.InstancedBufferGeometry();
    geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    geo.setAttribute("aTip", new THREE.Float32BufferAttribute(tip, 1));
    geo.setIndex(idx);
    // Each tuft: its place in the window (0..1 across, 0..1 in depth), its size and a random value
    const inst = new Float32Array(count * 4);
    let s = 12345;
    const R = () => {
      s = (Math.imul(s, 1664525) + 1013904223) >>> 0;
      return s / 4294967296;
    };
    for (let i = 0; i < count; i++) {
      inst[4 * i] = R();
      inst[4 * i + 1] = R();
      inst[4 * i + 2] = 0.7 + 0.6 * R();
      inst[4 * i + 3] = R();
    }
    geo.setAttribute("aBlade", new THREE.InstancedBufferAttribute(inst, 4));
    geo.instanceCount = count;
    if (!this.grassU) {
      this.grassU = {
        ...patchUniforms(),
        uGrassW: { value: 18 },
        uGrassH: { value: 0.105 },
        uGrassY: { value: this.floorY - GROUND_DROP },
      };
      this.grassMat = painted(
        { shade: 0x3d6b34, base: 0x6fa544, lit: 0xb4cf62 },
        {
          macro: 0.0,
          side: THREE.DoubleSide,
          key: "grass",
          extra: {
            uniforms: this.grassU,
            pars: `${PATCH_GLSL}\nvarying float vTip; varying float vRnd;`,
            // A blade has the land's own tone at its root (no dark gaps) and a lighter tip
            lum: `float lookPa = lookPatchAt(vLookWp); float lookDp = lookDeep(vLookWp); float lookNb = lookNear(vLookWp); lookL = 0.39 - 0.2 * lookNb - 0.1 * lookNear2(vLookWp) + 0.22 * lookDp + (0.2 - 0.1 * lookNb) * vTip * vTip + (lookPa - 0.5) * (0.4 - 0.2 * lookNb) + (vRnd - 0.5) * 0.06;`,
            color: `{
  float lookPb = smoothstep(0.5, 0.64, lookNoise(vec3(vLookWp.x * 0.021, 11.0, vLookWp.z * 0.05)));
  diffuseColor.rgb = mix(diffuseColor.rgb, lookRamp(uG2Shade, uG2Base, uG2Lit, lookL), lookPb * 0.85);
  // On the worn earth the cover is dry: the tone of the soil, a little lighter
  float lookWr = lookWear(vLookWp);
  diffuseColor.rgb = mix(diffuseColor.rgb, lookRamp(uSoilShade, uSoilBase, uSoilLit, lookL + 0.24), lookWr * 0.85);
  diffuseColor.rgb = mix(diffuseColor.rgb, uLookHazeCol, 0.24 * lookDp);
  // The band behind Boop: less colour and a cooler tone, so that he is the warm thing in front of it
  diffuseColor.rgb = mix(diffuseColor.rgb, vec3(dot(diffuseColor.rgb, vec3(0.2126, 0.7152, 0.0722))) * vec3(0.88, 0.98, 1.12), 0.4 * lookNb);
  lookFillC = diffuseColor.rgb;
}`,
          final: FILL_GLSL,
            vertex: (vs) =>
              vs
                .replace(
                  "#include <common>",
                  `#include <common>
attribute vec4 aBlade;
attribute float aTip;
varying float vTip;
varying float vRnd;
uniform float uGrassW;
uniform float uGrassH;
uniform float uGrassY;
uniform float uLookCamX;
uniform float uLookTime;
uniform vec4 uLookShock;
uniform float uLookShockAmp;
${LAND_GLSL}
${LOOK_NOISE_GLSL}
${WEAR_GLSL}`
                )
                .replace("#include <beginnormal_vertex>", `vec3 objectNormal = vec3(0.0, 1.0, 0.0);`)
                .replace(
                  "#include <begin_vertex>",
                  `vec3 transformed;
{
  // The tuft's root: its slot in a window that wraps round the camera
  float gx = aBlade.x * uGrassW;
  gx = uLookCamX + mod(gx - uLookCamX + 0.5 * uGrassW, uGrassW) - 0.5 * uGrassW;
  // In depth: the shoulder behind the lane (most), and a low verge in front of it
  float gd = aBlade.y;
  float front = step(0.86, gd);
  float gz = mix(-${(LANE_HALF_Z + 0.42).toFixed(2)} - pow(gd / 0.86, 1.35) * 7.5, ${(LANE_HALF_Z + 0.42).toFixed(2)} + (gd - 0.86) / 0.14 * 2.6, front);
  float size = aBlade.z * uGrassH * mix(1.0 + 0.9 * gd, 0.7, front) * (uGrassW / 18.0 > 1.0 ? sqrt(uGrassW / 18.0) : 1.0);
  // In clumps: between them the land shows, smooth
  float clump = sin(gx * 1.9 + 1.7 * sin(gz * 1.3)) * sin(gz * 2.3 + 1.3 * sin(gx * 0.9));
  size *= mix(0.4, 1.25, smoothstep(-0.25, 0.45, clump));
  // A taller fringe just behind the lane's edge (it hides the join of the lane and the land), and
  // short cover on the worn earth behind it
  size *= 1.0 + 0.7 * (1.0 - smoothstep(0.0, 0.07, gd)) * (1.0 - front);
  size *= mix(1.0, 0.7 + 0.3 * smoothstep(0.07, 0.42, gd), 1.0 - front);
  // On the bare earth only a few dry blades stand
  size *= 1.0 - (0.62 + 0.38 * step(0.22, aBlade.w)) * lookWear(vec3(gx, 0.0, gz));
  float yaw = aBlade.w * 6.2832;
  float cy = cos(yaw), sy = sin(yaw);
  vec3 q = vec3(position.x * cy + position.z * sy, position.y, -position.x * sy + position.z * cy) * vec3(size * 3.0, size, size * 3.0);
  // A slow wind, and the ring of air of a great hit
  float sway = sin(uLookTime * 1.4 + gx * 0.7 + gz * 1.1 + aBlade.w * 3.0) * 0.5 + sin(uLookTime * 0.6 + gx * 0.21) * 0.5;
  vec2 bend = vec2(0.09 * sway, 0.04 * sway) * size * 3.0;
  vec3 root = vec3(gx, uGrassY + lookLand(vec2(gx, gz)), gz);
  vec2 away = root.xz - uLookShock.xz;
  float dist = length(away);
  float ring = exp(-pow((dist - uLookShock.w) / 0.9, 2.0)) * uLookShockAmp;
  bend += normalize(away + 1e-4) * ring * size * 3.0;
  q.xz += bend * aTip * aTip;
  q.y *= 1.0 - 0.45 * ring * aTip;
  transformed = root + q;
  vTip = aTip;
  vRnd = aBlade.w;
}`
                ),
          },
        }
      );
    }
    if (!this.grassMat.userData.bothFaces) {
      // A blade is seen from both sides. three.js turns the normal of a back face down, and the
      // blade was then dark (round 2). The blade keeps the land's normal on both faces.
      const was = this.grassMat.onBeforeCompile;
      this.grassMat.onBeforeCompile = (shader, renderer) => {
        was.call(this.grassMat, shader, renderer);
        shader.fragmentShader = shader.fragmentShader.replace("#include <normal_fragment_begin>", "#include <normal_fragment_begin>\nnormal = normalize(vNormal);");
      };
      this.grassMat.userData.bothFaces = true;
    }
    this.grass = new THREE.Mesh(geo, this.grassMat);
    this.grass.frustumCulled = false;
    this.grass.receiveShadow = true;
    this.group.add(this.grass);
  }

  // ---- Set pieces -------------------------------------------------------------

  _clearKit() {
    for (const k of this._kit || []) {
      for (const im of k.meshes) {
        this.group.remove(im);
        im.geometry.dispose();
        im.material.dispose();
      }
    }
    this._kit = [];
    if (this.landmark) {
      this.group.remove(this.landmark);
      this.landmark.traverse((o) => {
        o.geometry?.dispose?.();
        o.material?.dispose?.();
      });
      this.landmark = null;
    }
  }

  /** A soft shade on the land under a set piece: it darkens what lies under it and fades with the haze. */
  _shadeMat(look) {
    return new THREE.ShaderMaterial({
      transparent: true,
      depthWrite: false,
      polygonOffset: true,
      polygonOffsetFactor: -6,
      polygonOffsetUnits: -6,
      uniforms: {
        // The ground's own shade, deeper (the grade's blue tint was a purple line on warm ground)
        uTint: { value: new THREE.Color(look.ground.grass.shade).multiplyScalar(0.42) },
        uLookHazeK: LOOK_U.uLookHazeK,
        uLookHazeMax: LOOK_U.uLookHazeMax,
        uLookHazeStart: LOOK_U.uLookHazeStart,
      },
      vertexShader: `varying vec3 vWp; varying vec2 vP;
void main() {
  vP = uv * 2.0 - 1.0;
  vec4 wp = modelMatrix * instanceMatrix * vec4(position, 1.0);
  vWp = wp.xyz;
  gl_Position = projectionMatrix * viewMatrix * wp;
}`,
      fragmentShader: `varying vec3 vWp; varying vec2 vP; uniform vec3 uTint;
uniform float uLookHazeK; uniform float uLookHazeMax; uniform float uLookHazeStart;
void main() {
  float soft = 1.0 - smoothstep(0.35, 1.0, length(vP));
  float haze = uLookHazeMax * (1.0 - exp(-max(0.0, -vWp.z - uLookHazeStart) * uLookHazeK));
  gl_FragColor = vec4(uTint, 0.4 * soft * (1.0 - haze));
}`,
    });
  }

  _toneMat(tones, name, built = false) {
    const leaf = name === LEAF || name === "hedge";
    // A landmark's walls have boards and its roof has courses (a flat box reads as a toy block)
    const boards = built && (name === "wall" || name === "wood");
    const courses = built && name === "roof";
    if (boards || courses) {
      return painted(tones, {
        macro: 0.12,
        key: boards ? "boards" : "courses",
        extra: {
          lum: boards
            ? `{
  float lookBd = (vLookOp.x + vLookOp.z) * 2.2;
  lookL -= 0.1 * (1.0 - smoothstep(0.0, 0.08, abs(fract(lookBd) - 0.5)));
  lookL += (lookNoise(vec3(floor(lookBd + 0.5), 3.0, 1.0)) - 0.5) * 0.12;
}`
            : `{
  float lookCo = vLookOp.y * 1.7;
  lookL -= 0.09 * (1.0 - smoothstep(0.0, 0.1, abs(fract(lookCo) - 0.5)));
  lookL += (lookNoise(vec3(floor(lookCo + 0.5), 5.0, 2.0)) - 0.5) * 0.08;
}`,
        },
      });
    }
    return painted(tones, {
      macro: leaf ? 0.22 : 0.12,
      key: leaf ? "leaf" : "prop",
      extra: leaf
        ? {
            // Foliage: the sun's side takes the lit tone and the underside the shade, as a painter
            // blocks a tree in
            lum: `{
  vec3 lookNn = normalize(vNormal);
  float lookSun = dot(lookNn, normalize((viewMatrix * vec4(uLookSunDir, 0.0)).xyz));
  float lookUp = dot(lookNn, normalize((viewMatrix * vec4(0.0, 1.0, 0.0, 0.0)).xyz));
  lookL += 0.34 * lookSun + 0.2 * lookUp + 0.04;
  lookL += (lookNoise(vLookWp * 7.0) - 0.5) * 0.1 + (lookNoise(vLookWp * 19.0) - 0.5) * 0.08;
}`,
          }
        : null,
    });
  }

  _buildKit(look) {
    this._clearKit();
    const tones = kitTones(look);
    const add = (parts, pool, place, flat = false) => {
      const meshes = parts.map((p) => {
        const im = new THREE.InstancedMesh(p.geo, p.tone === "shadow" ? this._shadeMat(look) : this._toneMat(tones[p.tone] || tones.stone, p.tone), pool);
        if (p.tone === "shadow") im.renderOrder = -880;
        im.count = 0;
        im.frustumCulled = false;
        im.castShadow = false;
        im.receiveShadow = false;
        this.group.add(im);
        return im;
      });
      this._kit.push({ meshes, pool, place, bay: parts[0].bay || 0, flat });
    };
    // Trees and hedgerows: painted flats (flats.js), in groves and clearings
    const kind = FLORA[look.kit.trees] ? look.kit.trees : "round";
    const fl = FLORA[look.kit.flora] || FLORA[kind];
    this.flora = fl;
    this.flats.setStage(look, kind, tones.leaf, tones.bark);
    const placeTrees = (out, x0, x1) => {
      const list = [];
      placeFlora(fl, list, x0, x1);
      for (const f of list) if (f[6]) out.push([f[0], f[1], f[2] / fl.size, 0, 1]);
    };
    // Each tree's shade on the land, away from the sun
    const sd = sunVector(look.sun.az, look.sun.el);
    const reach = Math.min(3.2, sd[1] > 0.05 ? 1 / Math.tan(Math.asin(sd[1])) : 3.2);
    const hgt = fl.tall;
    const rad = fl.rad;
    const disc = new THREE.CircleGeometry(1, 20);
    disc.rotateX(-Math.PI / 2);
    disc.scale(rad + 0.5 * hgt * reach * Math.abs(sd[0]), 1, rad + 0.5 * hgt * reach * Math.abs(sd[2]) * 0.6);
    disc.translate(-sd[0] * hgt * reach * 0.5, 0.14, -sd[2] * hgt * reach * 0.5);
    add([{ geo: disc, tone: "shadow" }], 300, placeTrees, true);
    // The first prop of the place runs along the shoulder in bays (a fence, a hedge); the others stand about
    look.kit.props.forEach((name, pi) => {
      const parts = (PROPS[name] || PROPS.rock)();
      const bay = parts[0].bay || 0;
      // Each set piece stands on its own shade (with none it floats over the land)
      parts[0].geo.computeBoundingBox();
      const bb = parts[0].geo.boundingBox;
      const pad = new THREE.CircleGeometry(1, 18);
      pad.rotateX(-Math.PI / 2);
      pad.scale(0.62 * (bb.max.x - bb.min.x) + 0.25, 1, 0.62 * (bb.max.z - bb.min.z) + 0.25);
      pad.translate(0.5 * (bb.min.x + bb.max.x) - sd[0] * 0.3, 0.1, 0.5 * (bb.min.z + bb.max.z) - sd[2] * 0.2);
      parts.push({ geo: pad, tone: "shadow" });
      if (bay) {
        add(parts, 200, (out, x0, x1) => {
          for (let k = Math.floor(x0 / bay); k <= Math.ceil(x1 / bay); k++) {
            // Gaps in the run: a gate each 40 m or so
            if (hash(Math.floor(k / 14), 7) < 0.3 && k % 14 < 2) continue;
            out.push([k * bay, -8.6, 1, 0, 1]);
          }
        });
      } else {
        // A pile that people made (logs, bricks, crates, bales, an urn) stands at the shoulder's run,
        // with its base at the fence's base: in the open field it read as a piece in the air
        // over the lane (a stack of logs under the platform of stage 5). Rocks and plants stand
        // about in the field, behind the band that lies behind Boop.
        const near = Boolean(parts[0].near);
        add(parts, 80, (out, x0, x1) => {
          const period = 11;
          for (let k = Math.floor(x0 / period); k <= Math.ceil(x1 / period); k++) {
            if (hash(k, 91 + pi) > 0.42) continue;
            const x = k * period + (hash(k, 92 + pi) - 0.5) * period;
            const z = near ? -9.7 - hash(k, 93 + pi) * 1.2 : -16 - hash(k, 93 + pi) * 22;
            out.push([x, z, near ? 0.9 + 0.2 * hash(k, 94 + pi) : 0.85 + 0.4 * hash(k, 94 + pi), near ? (hash(k, 95 + pi) - 0.5) * 0.5 : hash(k, 95 + pi) * 6.28, 1]);
          }
        });
      }
    });
    // The landmark, behind the goal
    const lm = (LANDMARKS[look.kit.landmark] || LANDMARKS.barn)();
    const g = new THREE.Group();
    for (const p of lm) {
      const m = new THREE.Mesh(p.geo, this._toneMat(tones[p.tone] || tones.stone, p.tone, true));
      g.add(m);
    }
    this.landmark = g;
    this.group.add(g);
    this._scatterKey = "";
  }

  /** Where the landmark stands: behind the goal, at the far end of the rig. */
  setLandmarkAt(x) {
    this.landmarkX = x;
    if (this.landmark && this.look) {
      const z = LANDMARK_Z;
      this.landmark.position.set(x, this.floorY - GROUND_DROP + landHeight(x, z, this.look.land) - 0.3, z);
      this.landmark.rotation.y = 0.5;
    }
  }

  _scatter() {
    const f = this.frame;
    const far = 100;
    const half = (0.5 * f.w * (f.D + far)) / f.D + 14;
    const step = 20;
    const key = `${Math.round((f.cx - half) / step)}|${Math.round((f.cx + half) / step)}|${this.density}`;
    if (key === this._scatterKey) return;
    this._scatterKey = key;
    const x0 = Math.floor((f.cx - half) / step) * step - step;
    const x1 = Math.ceil((f.cx + half) / step) * step + step;
    const land = this.look.land;
    const base = this.floorY - GROUND_DROP;
    for (const k of this._kit) {
      const list = [];
      k.place(list, x0, x1);
      let n = 0;
      for (const [x, z, sc, rot, sy] of list) {
        if (n >= k.pool) break;
        // Nothing stands where the landmark is, or in front of the wall at the lane's start
        if (this.landmarkX != null && Math.abs(x - this.landmarkX) < 20 && z < LANDMARK_Z + 22 && z > LANDMARK_Z - 16) continue;
        if (!k.bay && this.density < 1 && hash(Math.round(x * 7.3), 5) > this.density) continue;
        _p.set(x, base + landHeight(x, z, land) - 0.05, z);
        _qt.setFromEuler(_e.set(0, k.flat ? 0 : rot, 0));
        _s.set(sc, k.flat ? 1 : sc * sy, sc);
        _m.compose(_p, _qt, _s);
        for (const im of k.meshes) im.setMatrixAt(n, _m);
        n++;
      }
      for (const im of k.meshes) {
        im.count = n;
        im.instanceMatrix.needsUpdate = true;
      }
    }
    // The painted trees and hedgerows
    const flora = [];
    if (this.flora) placeFlora(this.flora, flora, x0, x1);
    const flats = [];
    for (const f of flora) {
      const [x, z, size] = f;
      if (this.landmarkX != null && Math.abs(x - this.landmarkX) < 20 && z < LANDMARK_Z + 22 && z > LANDMARK_Z - 16) continue;
      if (f[6] && this.density < 1 && hash(Math.round(x * 7.3), 5) > this.density) continue;
      flats.push([x, base + landHeight(x, z, land) - 0.025 * size, z, size, f[3], f[4], f[5]]);
    }
    this.flats.fill(flats);
  }

  // ---- Stage and frame ----------------------------------------------------------

  setStage(look) {
    this.look = look;
    U_LAND.value.set(look.land.rise, look.land.roll, look.land.ridge);
    setTones(this.landMat, look.ground.grass);
    setPatch(this.landU, look.ground);
    setTones(this.grassMat, look.ground.grass);
    setPatch(this.grassU, look.ground);
    U_GROUND_SUN.value = (look.sun.power * (Math.sin((look.sun.el * Math.PI) / 180) + LOOK_U.uLookWrap.value)) / (1 + LOOK_U.uLookWrap.value) / Math.PI;
    setTones(this.laneMat, look.ground.lane);
    setTones(this.kerbMat, look.ground.trim);
    this._buildKit(look);
    if (this.landmarkX != null) this.setLandmarkAt(this.landmarkX);
    // Snow has no blades: in its blue shade tone they read as blue streaks (the alpine stage)
    this._bare = look.ground.cover === false;
    if (this.grass) this.grass.visible = this._cover !== false && !this._bare;
  }

  /** The quality's share of the ground cover and of the set pieces. */
  setDetail(grassCount, density, treeCell = 512) {
    this.flats.setDetail(treeCell);
    // No cover at all on the level of a CPU renderer: the worn earth and the land stay
    if (grassCount > 0 && grassCount !== this.grassCount) this._buildGrass(grassCount);
    this._cover = grassCount > 0;
    this.grass.visible = this._cover && !this._bare;
    if (density !== this.density) {
      this.density = density;
      this._scatterKey = "";
    }
  }

  /** The view's frame now: its centre x, its width and height (m) and the camera's distance. */
  update(cx, w, h, D) {
    const f = this.frame;
    f.cx = cx;
    f.w = w;
    f.h = h;
    f.D = D;
    this.land.position.x = Math.round(cx / this.landStep) * this.landStep;
    // The cover's window: wider than the view at the shoulder's far edge, in steps (no pop in a pan)
    const need = (w * (D + 9)) / D + 4;
    let W = 18;
    while (W < need) W *= 1.5;
    this.grassU.uGrassW.value = W;
    LOOK_U.uLookCamX.value = cx;
    if (this._kit) this._scatter();
  }
}
