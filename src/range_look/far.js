/**
 * The Range's look: the far world, painted in code. Three ridge plates and one cloud plate stand
 * far behind the land (140 m to 254 m behind the lane) and are fixed to the world, so the side
 * scroll gives them their true, slow parallax (0.04 to 0.07 of the lane's speed at the launcher
 * view). Each plate is a painting made by its shader: a silhouette, inner folds with a lit and a
 * shaded side under the stage's own sun, broad brush dabs, valley mist at its foot, and the one
 * haze by its depth. No picture comes from outside the code.
 *
 * On the Low level each plate is painted one time into a picture of its own (the same shader, at
 * the screen's own fineness) and then drawn as that picture. Measured on an Apple M6: the four
 * plate shaders were 1.0 ms of the 1.5 ms that the look added to a frame on Low. The picture is
 * fixed to the world as the plate was, so the parallax is the same. A plate is painted again only
 * when the view leaves its picture (the clouds drift, so theirs lasts some minutes).
 */

import * as THREE from "../../vendor/three/three.module.min.js";
import { LOOK_HAZE_PARS, LOOK_U } from "./materials.js";

/**
 * The shape of each place's far world. A ridge: its depth ``z`` (m), the height of its valleys and
 * its peaks ``lo``, ``hi`` (m over the lane), its wavelength ``wl`` (m), ``sharp`` (0 round hills,
 * 1 peaks), ``mesa`` (flat tops with cliffs), ``canopy`` (m of tree crowns on its top line),
 * ``snow`` (the height in 0..1 of the ridge from which snow lies). The clouds: their cover (0..1),
 * their band ``lo`` to ``hi`` (m) and the size of a cloud (m).
 */
export const FAR_SHAPES = Object.freeze({
  // The two long courses: a valley with high wooded sides, and a plain under tall clouds
  viaduct: {
    ridges: [
      { z: -140, lo: 9, hi: 16, wl: 48, sharp: 0.1, mesa: 0, canopy: 2.6, snow: 2 },
      { z: -185, lo: 13, hi: 24, wl: 62, sharp: 0.25, mesa: 0, canopy: 1.0, snow: 2 },
      { z: -230, lo: 16, hi: 38, wl: 80, sharp: 0.5, mesa: 0, canopy: 0, snow: 2 },
    ],
    clouds: { cover: 0.4, lo: 24, hi: 72, size: 70 },
  },
  field: {
    ridges: [
      { z: -140, lo: 5, hi: 7.5, wl: 70, sharp: 0.0, mesa: 0, canopy: 1.6, snow: 2 },
      { z: -185, lo: 6.5, hi: 11, wl: 95, sharp: 0.05, mesa: 0, canopy: 0.5, snow: 2 },
      { z: -230, lo: 8, hi: 16, wl: 120, sharp: 0.2, mesa: 0, canopy: 0, snow: 2 },
    ],
    clouds: { cover: 0.36, lo: 20, hi: 86, size: 170 },
  },
  meadow: {
    ridges: [
      { z: -140, lo: 8.5, hi: 14, wl: 41, sharp: 0.05, mesa: 0, canopy: 2.4, snow: 2 },
      { z: -185, lo: 11, hi: 20, wl: 54, sharp: 0.2, mesa: 0, canopy: 1.0, snow: 2 },
      { z: -230, lo: 13, hi: 33, wl: 68, sharp: 0.5, mesa: 0, canopy: 0, snow: 2 },
    ],
    clouds: { cover: 0.46, lo: 20, hi: 66, size: 62 },
  },
  conservatory: {
    ridges: [
      { z: -140, lo: 8, hi: 12, wl: 46, sharp: 0.0, mesa: 0, canopy: 3.0, snow: 2 },
      { z: -185, lo: 10, hi: 17, wl: 63, sharp: 0.1, mesa: 0, canopy: 1.2, snow: 2 },
      { z: -230, lo: 12, hi: 27, wl: 76, sharp: 0.35, mesa: 0, canopy: 0, snow: 2 },
    ],
    clouds: { cover: 0.34, lo: 22, hi: 64, size: 54 },
  },
  harbour: {
    ridges: [
      { z: -140, lo: 6.5, hi: 9.5, wl: 56, sharp: 0.0, mesa: 0, canopy: 1.2, snow: 2 },
      { z: -185, lo: 8, hi: 15, wl: 74, sharp: 0.15, mesa: 0, canopy: 0, snow: 2 },
      { z: -230, lo: 9, hi: 25, wl: 94, sharp: 0.4, mesa: 0, canopy: 0, snow: 2 },
    ],
    clouds: { cover: 0.5, lo: 18, hi: 62, size: 80 },
  },
  brickworks: {
    ridges: [
      { z: -140, lo: 7.5, hi: 12, wl: 43, sharp: 0.1, mesa: 0, canopy: 2.0, snow: 2 },
      { z: -185, lo: 10, hi: 18, wl: 58, sharp: 0.25, mesa: 0, canopy: 0.6, snow: 2 },
      { z: -230, lo: 12, hi: 30, wl: 72, sharp: 0.45, mesa: 0, canopy: 0, snow: 2 },
    ],
    clouds: { cover: 0.55, lo: 16, hi: 60, size: 90 },
  },
  alpine: {
    ridges: [
      { z: -140, lo: 10, hi: 19, wl: 35, sharp: 0.45, mesa: 0, canopy: 2.6, snow: 0.72 },
      { z: -185, lo: 15, hi: 33, wl: 45, sharp: 0.8, mesa: 0, canopy: 0, snow: 0.5 },
      { z: -230, lo: 22, hi: 59, wl: 54, sharp: 1.0, mesa: 0, canopy: 0, snow: 0.3 },
    ],
    clouds: { cover: 0.38, lo: 26, hi: 68, size: 70 },
  },
  canyon: {
    ridges: [
      { z: -140, lo: 8, hi: 17, wl: 32, sharp: 0.0, mesa: 1, canopy: 0, snow: 2 },
      { z: -185, lo: 11, hi: 25, wl: 43, sharp: 0.0, mesa: 1, canopy: 0, snow: 2 },
      { z: -230, lo: 13, hi: 39, wl: 58, sharp: 0.2, mesa: 0.6, canopy: 0, snow: 2 },
    ],
    clouds: { cover: 0.3, lo: 24, hi: 66, size: 66 },
  },
});

const FAR_GLSL = `
float farHash1(float n) { return fract(sin(n * 127.1) * 43758.5453); }
float farNoise1(float x) {
  float i = floor(x);
  float f = fract(x);
  f = f * f * (3.0 - 2.0 * f);
  return mix(farHash1(i), farHash1(i + 1.0), f);
}
float farHash2(vec2 p) {
  vec3 p3 = fract(vec3(p.xyx) * 0.1031);
  p3 += dot(p3, p3.yzx + 33.33);
  return fract((p3.x + p3.y) * p3.z);
}
float farNoise2(vec2 x) {
  vec2 i = floor(x);
  vec2 f = fract(x);
  f = f * f * (3.0 - 2.0 * f);
  return mix(mix(farHash2(i), farHash2(i + vec2(1.0, 0.0)), f.x), mix(farHash2(i + vec2(0.0, 1.0)), farHash2(i + vec2(1.0, 1.0)), f.x), f.y);
}
vec3 farRamp(vec3 shade, vec3 base, vec3 lit, float l) {
  l = clamp(l, 0.0, 1.0);
  return l < 0.5 ? mix(shade, base, l * 2.0) : mix(base, lit, l * 2.0 - 1.0);
}`;

const VERT = `varying vec3 vWp;
void main() {
  vec4 wp = modelMatrix * vec4(position, 1.0);
  vWp = wp.xyz;
  gl_Position = projectionMatrix * viewMatrix * wp;
}`;

const RIDGE_FRAG = `varying vec3 vWp;
uniform vec3 uShade; uniform vec3 uBase; uniform vec3 uLit;
uniform vec4 uShape;  // lo, hi, 1 / wavelength, sharp
uniform vec4 uShape2; // mesa, canopy, snow, seed
uniform float uFloor;
uniform float uSunSide; // the sun's side along x: -1 the sun stands to the left
uniform float uOctaves;
uniform float uBake; // 1 while the plate is painted into its picture (see FLAT_FRAG)
uniform vec3 uLookSunCol;
${LOOK_HAZE_PARS}
${FAR_GLSL}
/** The ridge's top line: 0..1 between the valleys and the peaks. */
float farLine(float x, float seed) {
  float u = x * uShape.z + seed;
  float n = farNoise1(u) * 0.56 + farNoise1(u * 2.13 + 7.1) * 0.27 + farNoise1(u * 4.7 + 3.3) * 0.12;
  if (uOctaves > 3.5) n += farNoise1(u * 11.0 + 1.9) * 0.05;
  float peak = 1.0 - abs(2.0 * farNoise1(u * 1.3 + 13.0) - 1.0);
  n = mix(n, peak * (0.55 + 0.45 * n), uShape.w);
  // Flat tops with cliffs
  float mesa = smoothstep(0.34, 0.42, n) * 0.62 + smoothstep(0.6, 0.66, n) * 0.38;
  return mix(n, mesa * (0.9 + 0.1 * n), uShape2.x);
}
float farTop(float x, float seed, float scale) {
  float h = mix(uShape.x, uShape.y, farLine(x, seed)) * scale;
  // Tree crowns on the top line
  float c = uShape2.y * scale;
  if (c > 0.0) {
    // A line of woodland: crowns of many widths, never a row of equal domes
    float k = 1.0 / max(c, 0.4);
    float crowns = farNoise1(x * 0.5 * k + seed) * 0.5 + farNoise1(x * 1.3 * k + seed * 2.0) * 0.32 + farNoise1(x * 3.1 * k + 5.0) * 0.18;
    h += c * crowns * (0.45 + 0.55 * farNoise1(x * 0.05 + seed * 3.0));
  }
  return h;
}
void main() {
  float x = vWp.x;
  float y = vWp.y - uFloor;
  float seed = uShape2.w;
  float top = farTop(x, seed, 1.0);
  float aa = 1.5 * fwidth(y);
  float alpha = 1.0 - smoothstep(top - aa, top + aa, y);
  // (the picture keeps the ridge's colour past its edge, so that the edge has no dark fringe)
  if (alpha < 0.004 && uBake < 0.5) discard;
  // The inner folds: a nearer shoulder of the same range, each with its own light
  float e = 2.0;
  float slope = (farTop(x + e, seed, 1.0) - farTop(x - e, seed, 1.0)) / (2.0 * e);
  float rel = y / max(top, 1.0);
  float lum = 0.5 - uSunSide * clamp(slope * 2.2, -1.0, 1.0) * 0.22 + (rel - 0.5) * 0.2;
  float f1 = farTop(x * 1.31 + 40.0, seed + 5.0, 0.72);
  float f2 = farTop(x * 1.77 + 90.0, seed + 11.0, 0.46);
  float s1 = (farTop(x * 1.31 + 40.0 + e, seed + 5.0, 0.72) - f1) / e;
  float s2 = (farTop(x * 1.77 + 90.0 + e, seed + 11.0, 0.46) - f2) / e;
  float in1 = 1.0 - smoothstep(f1 - 0.5, f1 + 0.5, y);
  float in2 = 1.0 - smoothstep(f2 - 0.4, f2 + 0.4, y);
  // Just above a fold lies its shadow on the range behind it
  lum -= 0.1 * (1.0 - in1) * (1.0 - smoothstep(f1, f1 + 3.5, y));
  lum = mix(lum, 0.46 - uSunSide * clamp(s1 * 2.2, -1.0, 1.0) * 0.24 + (y / max(f1, 1.0) - 0.5) * 0.18, in1);
  lum -= 0.09 * (1.0 - in2) * (1.0 - smoothstep(f2, f2 + 2.5, y)) * in1;
  lum = mix(lum, 0.42 - uSunSide * clamp(s2 * 2.2, -1.0, 1.0) * 0.26 + (y / max(f2, 1.0) - 0.5) * 0.16, in2);
  // Broad dabs of the brush, along the slope
  float dab = farNoise2(vec2(x * 0.09 + y * 0.05, y * 0.33 + seed)) - 0.5;
  float dab2 = farNoise2(vec2(x * 0.31 - y * 0.12, y * 0.9 + seed * 2.0)) - 0.5;
  lum += dab * 0.22 + (uOctaves > 2.5 ? dab2 * 0.12 : 0.0);
  // Snow from its line up, in patches
  float snow = smoothstep(uShape2.z - 0.08, uShape2.z + 0.1, rel + dab * 0.3) * (1.0 - in2);
  lum = mix(lum, 0.86 + dab2 * 0.1 - uSunSide * clamp(slope * 2.0, -1.0, 1.0) * 0.14, snow);
  vec3 c = farRamp(uShade, uBase, uLit, lum);
  // The mist in the valleys, then the one haze by the plate's depth
  float mist = (1.0 - smoothstep(0.0, uShape.x * 1.05, y)) * 0.42;
  c = mix(c, uLookHazeCol, mist);
  c = lookAir(c, vWp);
  gl_FragColor = uBake > 0.5 ? vec4(sqrt(max(c, vec3(0.0))), alpha) : vec4(c, alpha);
}`;

const CLOUD_FRAG = `varying vec3 vWp;
uniform vec3 uShade; uniform vec3 uBase; uniform vec3 uLit;
uniform vec4 uCloud; // cover, lo, hi, size
uniform float uFloor;
uniform float uOctaves;
uniform float uBake;
uniform float uLookTime;
uniform vec3 uLookSunDir;
uniform vec3 uHorizon;
${FAR_GLSL}
/**
 * One row of heap clouds. Each cell of the row (cw metres wide) has one cloud or none: seven
 * rounded heaps on a level base, the tallest in the middle. The answer: the cover and the tone.
 */
vec2 farHeaps(vec2 p, float cw, float y0, float hh, float cover, float seed) {
  // The whole cloud leans and swells a little (a cloud is never a row of balls)
  vec2 pw = p + (vec2(farNoise2(p * (0.9 / cw) + seed), farNoise2(p * (0.9 / cw) + seed + 17.0)) - 0.5) * hh * 0.6;
  float cell = floor(pw.x / cw);
  float d = 1e3;
  float best = -1e3;
  vec3 n = vec3(0.0, 0.3, 0.95);
  float by0 = y0;
  float ch0 = hh;
  for (int j = -1; j <= 1; j++) {
    float id = cell + float(j);
    if (farHash1(id * 1.31 + seed) > cover) continue;
    float cx = (id + 0.5 + (farHash1(id * 2.7 + seed + 3.0) - 0.5) * 0.7) * cw;
    float w = cw * mix(0.6, 1.15, farHash1(id * 3.9 + seed + 5.0));
    float by = y0 + (farHash1(id * 5.1 + seed + 7.0) - 0.5) * hh * 0.3;
    float ch = hh * mix(0.6, 1.0, farHash1(id * 6.3 + seed + 9.0));
    float dc = 1e3;
    for (int k = 0; k < 7; k++) {
      float fk = float(k);
      float t = (fk + 0.5) / 7.0;
      float bell = pow(sin(3.1416 * t), 0.8);
      float rk = farHash1(id * 7.7 + fk * 13.1 + seed);
      float r = ch * (0.2 + 0.34 * bell * (0.55 + 0.45 * rk));
      vec2 c = vec2(cx + (t - 0.5) * w, by + r * 0.55 + bell * ch * 0.32 * rk);
      vec2 q = pw - c;
      float l2 = dot(q, q);
      dc = min(dc, sqrt(l2) - r);
      if (l2 < r * r && pw.y > by) {
        float z = sqrt(r * r - l2) + rk * r * 0.6;
        if (z > best) {
          best = z;
          n = normalize(vec3(q, sqrt(r * r - l2) + 0.25 * r));
        }
      }
    }
    // A level base
    dc = max(dc, by - pw.y);
    if (dc < d) {
      d = dc;
      by0 = by;
      ch0 = ch;
    }
  }
  if (d > hh * 0.4) return vec2(0.0);
  float rel = clamp((pw.y - by0) / ch0, 0.0, 1.0);
  // Billows on the edge: large, then small. The base stays near level.
  float bil = farNoise2(p * (2.2 / hh) + seed) * 0.5 + farNoise2(p * (5.5 / hh) + seed * 2.0) * 0.3 + (uOctaves > 2.5 ? farNoise2(p * (13.0 / hh) + 9.0) : 0.5) * 0.2;
  d += (bil - 0.5) * hh * 0.34 * mix(0.2, 1.0, smoothstep(0.0, 0.22, rel));
  float soft = hh * 0.016 + 0.1;
  float a = 1.0 - smoothstep(-soft, soft, d);
  // The light: only the sun's side of a heap and the crown take the lit tone. The body has the
  // base tone and the underside the shade (a cloud with no shade is a sticker: round 3)
  float lum = 0.34 + 0.34 * dot(n, uLookSunDir) + 0.22 * rel - 0.2 * (1.0 - smoothstep(0.0, 0.3, rel)) + (bil - 0.5) * 0.26;
  // A thin bright edge where the cloud is thin
  lum += 0.08 * smoothstep(-hh * 0.1, 0.0, d);
  return vec2(a, lum);
}
void main() {
  float y = vWp.y - uFloor;
  // A slow drift, to the right (CLOUD_DRIFT)
  vec2 p = vec2(vWp.x - uLookTime * 0.45, y);
  float lo = uCloud.y;
  float size = uCloud.w;
  vec3 acc = vec3(0.0);
  float aa = 0.0;
  // Near the horizon a cloud takes the horizon's colour (it stands in the same air as the range)
  float low = 1.0 - smoothstep(lo, lo + 14.0, y);
  // The far row: small, low, almost the horizon's colour
  vec2 r1 = farHeaps(p, size * 0.4, lo + 3.0, 7.0, min(0.95, uCloud.x * 1.3), 3.0);
  vec3 c1 = mix(farRamp(uShade, uBase, uLit, r1.y), uHorizon, 0.45 + 0.3 * low);
  acc = c1 * r1.x;
  aa = r1.x * 0.9;
  acc *= 0.9;
  // The high row: large and few (seen in the wide view)
  if (uOctaves > 2.5) {
    vec2 r3 = farHeaps(p + vec2(900.0, 0.0), size * 1.35, lo + 36.0, 13.0, uCloud.x * 0.7, 41.0);
    vec3 c3 = farRamp(uShade, uBase, uLit, r3.y);
    acc = acc * (1.0 - r3.x) + c3 * r3.x;
    aa = aa * (1.0 - r3.x) + r3.x;
  }
  // The main row: banks that stand up from behind the far range
  vec2 r2 = farHeaps(p + vec2(300.0, 0.0), size * 0.9, lo + 2.0, 17.0, min(0.9, uCloud.x * 1.4), 17.0);
  vec3 c2 = mix(farRamp(uShade, uBase, uLit, r2.y), uHorizon, 0.08 + 0.6 * low);
  acc = acc * (1.0 - r2.x) + c2 * r2.x;
  aa = aa * (1.0 - r2.x) + r2.x;
  if (uBake > 0.5) {
    gl_FragColor = vec4(sqrt(max(aa < 0.004 ? uBase : acc / aa, vec3(0.0))), aa);
    return;
  }
  if (aa < 0.004) discard;
  gl_FragColor = vec4(acc / max(aa, 1e-3), aa);
}`;

/** A plate drawn from its picture: colour as a square root (8 bits hold it), the cover in alpha. */
const FLAT_FRAG = `varying vec3 vWp;
uniform sampler2D uMap;
uniform vec4 uRect; // the picture's place in the world: x0, y0, 1 / width, 1 / height (m)
uniform float uShift; // m that the clouds went since the picture was painted
void main() {
  vec2 uv = (vec2(vWp.x - uShift, vWp.y) - uRect.xy) * uRect.zw;
  vec4 t = texture2D(uMap, uv);
  if (t.a < 0.004 || uv.y > 1.0) discard;
  gl_FragColor = vec4(t.rgb * t.rgb, t.a);
}`;

const CLOUD_DRIFT = 0.45; // m/s, as in CLOUD_FRAG
const BAKE_PX = 4096; // the width of a plate's picture (pixels), if the GPU allows it
const BAKE_SLACK_M = 120; // the picture is at least this much wider than the view

export class LookFar {
  constructor(floorY, renderer = null) {
    this.floorY = floorY;
    this.renderer = renderer;
    this.baked = false;
    this.bakePx = BAKE_PX;
    this.bakes = 0;
    this.group = new THREE.Group();
    this.group.name = "look-far";
    this.octaves = { value: 4 };
    const quad = new THREE.PlaneGeometry(1, 1);
    quad.translate(0, 0.5, 0);
    const base = () => ({
      uShade: { value: new THREE.Color() },
      uBase: { value: new THREE.Color() },
      uLit: { value: new THREE.Color() },
      uFloor: { value: floorY },
      uOctaves: this.octaves,
      uBake: { value: 0 },
      uLookHazeCol: LOOK_U.uLookHazeCol,
      uLookHazeK: LOOK_U.uLookHazeK,
      uLookHazeMax: LOOK_U.uLookHazeMax,
      uLookHazeStart: LOOK_U.uLookHazeStart,
      uLookQuiet: LOOK_U.uLookQuiet,
      uLookSunCol: LOOK_U.uLookSunCol,
      uLookSunDir: LOOK_U.uLookSunDir,
      uLookTime: LOOK_U.uLookTime,
    });
    this.ridges = [0, 1, 2].map((i) => {
      const u = base();
      u.uShape = { value: new THREE.Vector4(8, 14, 1 / 150, 0) };
      u.uShape2 = { value: new THREE.Vector4(0, 0, 2, 3.1 + 17.7 * i) };
      u.uSunSide = { value: -1 };
      const m = new THREE.Mesh(
        quad,
        new THREE.ShaderMaterial({ uniforms: u, vertexShader: VERT, fragmentShader: RIDGE_FRAG, transparent: true, depthWrite: false, fog: false })
      );
      m.frustumCulled = false;
      m.renderOrder = -890 - i; // the farthest first
      this.group.add(m);
      return m;
    });
    const cu = base();
    cu.uCloud = { value: new THREE.Vector4(0.45, 20, 66, 60) };
    cu.uHorizon = { value: new THREE.Color() };
    this.clouds = new THREE.Mesh(
      quad,
      new THREE.ShaderMaterial({ uniforms: cu, vertexShader: VERT, fragmentShader: CLOUD_FRAG, transparent: true, depthWrite: false, fog: false })
    );
    this.clouds.frustumCulled = false;
    this.clouds.renderOrder = -895;
    this.clouds.position.z = -254;
    this.group.add(this.clouds);
    // The pictures of the Low level: one flat material for each plate, and a scene to paint in
    this.plates = [...this.ridges, this.clouds];
    for (const m of this.plates) {
      m.userData.proc = m.material;
      m.userData.flat = new THREE.ShaderMaterial({
        uniforms: { uMap: { value: null }, uRect: { value: new THREE.Vector4(0, 0, 1, 1) }, uShift: { value: 0 } },
        vertexShader: VERT,
        fragmentShader: FLAT_FRAG,
        transparent: true,
        depthWrite: false,
        fog: false,
      });
      m.userData.bake = null;
    }
    this._scene = new THREE.Scene();
    this._quad = new THREE.Mesh(quad, this.clouds.material);
    this._quad.frustumCulled = false;
    this._scene.add(this._quad);
    this._cam = new THREE.OrthographicCamera(-1, 1, 1, 0, 0.1, 100);
    this._col = new THREE.Color();
  }

  /** The plates' pictures are old (a new stage, a new level): each is painted again when it shows. */
  _stale() {
    for (const m of this.plates) if (m.userData.bake) m.userData.bake.x0 = Infinity;
  }

  /** Paint the plate ``m`` into its picture, for a view of ``2 * half`` m round ``cx``. */
  _bake(m, cx, half, bottom, top, need) {
    const r = this.renderer;
    const ud = m.userData;
    const pw = Math.min(this.bakePx, r.capabilities.maxTextureSize);
    const density = Math.min(need, pw / (2 * half + BAKE_SLACK_M));
    const wM = pw / density;
    const hM = top - bottom;
    const ph = Math.max(16, Math.min(pw, Math.ceil(hM * density)));
    const slack = wM - 2 * half;
    // The clouds drift to the right, so their picture has most of its spare width on the left
    const x0 = cx - half - slack * (m === this.clouds ? 0.75 : 0.5);
    const y0 = this.floorY + bottom;
    let b = ud.bake;
    if (!b || b.rt.width !== pw || b.rt.height !== ph) {
      if (b) b.rt.dispose();
      const rt = new THREE.WebGLRenderTarget(pw, ph, { depthBuffer: false, stencilBuffer: false, magFilter: THREE.LinearFilter, minFilter: THREE.LinearFilter, generateMipmaps: false });
      rt.texture.colorSpace = THREE.NoColorSpace;
      b = ud.bake = { rt };
    }
    Object.assign(b, { x0, w: wM, need, time: LOOK_U.uLookTime.value });
    const q = this._quad;
    q.material = ud.proc;
    q.position.set(x0 + 0.5 * wM, y0, m.position.z);
    q.scale.set(wM, hM, 1);
    const c = this._cam;
    c.left = -0.5 * wM;
    c.right = 0.5 * wM;
    c.bottom = 0;
    c.top = hM;
    c.position.set(x0 + 0.5 * wM, y0, m.position.z + 10);
    c.updateProjectionMatrix();
    const blending = ud.proc.blending;
    ud.proc.blending = THREE.NoBlending;
    ud.proc.uniforms.uBake.value = 1;
    const target = r.getRenderTarget();
    const alpha = r.getClearAlpha();
    r.getClearColor(this._col);
    const auto = r.autoClear;
    r.setRenderTarget(b.rt);
    r.setClearColor(0x000000, 0);
    r.autoClear = true;
    r.render(this._scene, c);
    r.setRenderTarget(target);
    r.setClearColor(this._col, alpha);
    r.autoClear = auto;
    ud.proc.uniforms.uBake.value = 0;
    ud.proc.blending = blending;
    const fu = ud.flat.uniforms;
    fu.uMap.value = b.rt.texture;
    fu.uRect.value.set(x0, y0, 1 / wM, 1 / hM);
    this.bakes += 1;
  }

  /** Draw the plate ``m`` from its picture; paint the picture first when the view needs a new one. */
  _serve(m, cx, half, bottom, top, pxW) {
    const ud = m.userData;
    const drift = m === this.clouds ? CLOUD_DRIFT : 0;
    const need = pxW / (2 * half); // pixels for one metre at this view
    const b = ud.bake;
    const shift = b ? (LOOK_U.uLookTime.value - b.time) * drift : 0;
    if (!b || cx - half - shift < b.x0 || cx + half - shift > b.x0 + b.w || need > b.need * 1.3) this._bake(m, cx, half, bottom, top, need);
    ud.flat.uniforms.uShift.value = (LOOK_U.uLookTime.value - ud.bake.time) * drift;
    if (m.material !== ud.flat) m.material = ud.flat;
  }

  setStage(look) {
    const shape = FAR_SHAPES[look.key] || FAR_SHAPES.meadow;
    this.shape = shape;
    this.ridges.forEach((m, i) => {
      const r = shape.ridges[i];
      const t = look.far[i];
      const u = m.userData.proc.uniforms; // (on Low the plate's own material is its picture)
      u.uShade.value.setHex(t.shade);
      u.uBase.value.setHex(t.base);
      u.uLit.value.setHex(t.lit);
      u.uShape.value.set(r.lo, r.hi, 1 / r.wl, r.sharp);
      u.uShape2.value.set(r.mesa, r.canopy, r.snow, 3.1 + 17.7 * i);
      u.uSunSide.value = look.sun.az >= 0 ? -1 : 1;
      m.position.z = r.z;
      m.userData.top = r.hi + r.canopy + 2;
    });
    const cu = this.clouds.userData.proc.uniforms;
    cu.uShade.value.setHex(look.cloud.shade);
    cu.uBase.value.setHex(look.cloud.base);
    cu.uLit.value.setHex(look.cloud.lit);
    cu.uHorizon.value.setHex(look.sky.horizon);
    cu.uCloud.value.set(shape.clouds.cover, shape.clouds.lo, shape.clouds.hi, shape.clouds.size);
    this._stale();
  }

  /** The detail of the paint (a quality level): 2 to 4; ``baked``: draw each plate from a picture. */
  setDetail(octaves, baked = false, bakePx = BAKE_PX) {
    this.octaves.value = octaves;
    this.baked = Boolean(baked && this.renderer);
    this.bakePx = Math.max(256, Number(bakePx) || BAKE_PX);
    this._stale();
  }

  /**
   * Each plate covers the view at its depth (the camera's frame w x h at the distance D).
   * ``pxW``: the picture's width in pixels (for the fineness of a plate's own picture).
   */
  update(cx, cy, w, h, D, pxW = 1920) {
    const place = (m, bottom, top) => {
      const z = -m.position.z;
      const half = (0.5 * w * (D + z)) / D + 6;
      // No taller than the view at that depth
      const seen = cy + (0.5 * h * (D + z)) / D + 2;
      const t = Math.min(top, seen);
      m.position.x = cx;
      m.position.y = this.floorY + bottom;
      m.scale.set(2 * half, Math.max(1, t - bottom), 1);
      if (this.baked) this._serve(m, cx, half, bottom, top, pxW);
      else if (m.material !== m.userData.proc) m.material = m.userData.proc;
    };
    for (const m of this.ridges) place(m, -3, m.userData.top || 40);
    // The clouds' plate holds all three rows (CLOUD_FRAG)
    const lo = this.shape ? this.shape.clouds.lo : 20;
    place(this.clouds, lo - 8, lo + 62);
  }
}
