/**
 * The Range's look: painted trees. A tree of the midground is a flat that faces the camera (the
 * camera never turns, so a flat is always seen square on), 50 m or more behind the lane.
 *
 * The baker paints the trees in code, one time for each kind, into one sheet of 4 x 2 cells: six
 * trees of the stage's kind and two bushes. A cell holds no colour. It holds the form: the normal
 * of the foliage (red, green), the painted tone (blue: under 0.5 bark, over 0.5 foliage) and the
 * cover (alpha). The flats are then lit each frame by the stage's own sun and sky with the same
 * rule as the 3D set pieces, take the stage's tones, the shade of the clouds and the one haze.
 * No picture comes from outside the code.
 */

import * as THREE from "../../vendor/three/three.module.min.js";
import { LOOK_CLOUD_GLSL, LOOK_HAZE_PARS, LOOK_NOISE_GLSL, LOOK_U } from "./materials.js";

export const FLAT_KINDS = Object.freeze({ round: 0, cypress: 1, poplar: 2, pine: 3, scrub: 4 });
const GRID = [4, 2];
const BUSH_CELLS = [6, 7];
const TREE_CELLS = 6;

const PAINT_VERT = `varying vec2 vUv;
void main() {
  vUv = uv;
  gl_Position = vec4(position.xy, 0.0, 1.0);
}`;

const PAINT_FRAG = `precision highp float;
varying vec2 vUv;
uniform float uKind;
uniform vec2 uGrid;
uniform float uPx; // one pixel of a cell
const int CLUMPS = 26;
float h11(float n) { return fract(sin(n * 127.1) * 43758.5453); }
float h21(vec2 p) {
  vec3 p3 = fract(vec3(p.xyx) * 0.1031);
  p3 += dot(p3, p3.yzx + 33.33);
  return fract((p3.x + p3.y) * p3.z);
}
float vn(vec2 x) {
  vec2 i = floor(x);
  vec2 f = fract(x);
  f = f * f * (3.0 - 2.0 * f);
  return mix(mix(h21(i), h21(i + vec2(1.0, 0.0)), f.x), mix(h21(i + vec2(0.0, 1.0)), h21(i + vec2(1.0, 1.0)), f.x), f.y);
}
float fbm(vec2 p) {
  return vn(p) * 0.5 + vn(p * 2.03 + 7.1) * 0.25 + vn(p * 4.1 + 3.3) * 0.125 + vn(p * 8.3 + 1.7) * 0.0625;
}
/** The distance to the stroke a..b, and how far along it (0..1). */
vec2 stroke(vec2 p, vec2 a, vec2 b) {
  vec2 pa = p - a;
  vec2 ba = b - a;
  float h = clamp(dot(pa, ba) / dot(ba, ba), 0.0, 1.0);
  return vec2(length(pa - ba * h), h);
}
/** Clump i of a crown: its middle and its two radii, in the cell (0..1, the ground at y = 0.03). */
void clump(float kind, float i, float seed, out vec2 c, out vec2 r) {
  float a = h11(i * 1.7 + seed);
  float b = h11(i * 3.1 + seed + 11.0);
  float e = h11(i * 5.3 + seed + 23.0);
  float n = float(CLUMPS);
  if (kind < 0.5) {
    // A broad field tree: a wide crown with a level underside
    float ang = a * 6.2832;
    float rad = sqrt(b);
    c = vec2(0.5 + cos(ang) * rad * 0.27, 0.615 + sin(ang) * rad * 0.2);
    c.y = max(c.y, 0.45 + 0.05 * e);
    float s = mix(0.07, 0.135, e) * (1.0 - 0.3 * rad);
    r = vec2(s * 1.12, s * 0.9);
  } else if (kind < 1.5) {
    // A cypress: a dark flame
    float t = (i + a) / n;
    float w = 0.1 * pow(sin(3.1416 * clamp(t * 0.9 + 0.07, 0.0, 1.0)), 0.55) * (1.0 - 0.45 * t);
    c = vec2(0.5 + (b - 0.5) * w * 0.35, mix(0.13, 0.9, t));
    r = vec2(w * 1.0 + 0.012, w * 1.6 + 0.03);
  } else if (kind < 2.5) {
    // A poplar: tall and loose
    float t = (i + a) / n;
    float w = 0.15 * pow(sin(3.1416 * clamp(t * 0.88 + 0.09, 0.0, 1.0)), 0.6) * (1.0 - 0.3 * t);
    c = vec2(0.5 + (b - 0.5) * w * 0.8, mix(0.22, 0.9, t));
    r = vec2(w * 0.8 + 0.014, w * 1.0 + 0.03);
  } else if (kind < 3.5) {
    // A fir: boughs in tiers, three to a tier
    float tier = floor(i / 3.0);
    float t = tier / (floor(n / 3.0) - 1.0);
    float w = mix(0.27, 0.035, pow(t, 0.85));
    float k = mod(i, 3.0) - 1.0;
    c = vec2(0.5 + k * w * 0.62 + (a - 0.5) * 0.03, mix(0.2, 0.9, t) - abs(k) * 0.034 + (b - 0.5) * 0.014);
    r = vec2(w * 0.56 + 0.018, 0.046 + 0.02 * e);
  } else {
    // A bush: a low dome
    float ang = a * 3.1416;
    float rad = sqrt(b);
    c = vec2(0.5 + cos(ang) * rad * 0.34, 0.09 + sin(ang) * rad * 0.24);
    float s = mix(0.06, 0.12, e);
    r = vec2(s * 1.25, s * 0.9);
  }
}
void main() {
  vec2 g = vUv * uGrid;
  vec2 cell = floor(g);
  // The painting keeps a margin in its cell (the small copies of the sheet never mix two cells)
  vec2 p = (fract(g) - 0.5) * 1.08 + 0.5;
  float bush = step(1.5, cell.x) * step(0.5, cell.y);
  float kind = mix(uKind, 4.0, bush);
  float seed = cell.x * 7.3 + cell.y * 31.7 + kind * 53.0 + 1.0;
  // The whole crown as one form, for the broad light
  vec2 ec = vec2(0.5, 0.6);
  vec2 er = vec2(0.4, 0.32);
  float base = 0.44; // where the crown begins
  if (kind > 0.5) { ec = vec2(0.5, 0.52); er = vec2(0.15, 0.46); base = 0.12; }
  if (kind > 1.5) { ec = vec2(0.5, 0.56); er = vec2(0.22, 0.42); base = 0.2; }
  if (kind > 2.5) { ec = vec2(0.5, 0.5); er = vec2(0.31, 0.47); base = 0.17; }
  if (kind > 3.5) { ec = vec2(0.5, 0.14); er = vec2(0.45, 0.32); base = 0.03; }
  // Leaves break the edge of each clump
  float rag = (fbm(p * 36.0 + seed) - 0.47) * 0.05 + (vn(p * 95.0 + seed) - 0.5) * 0.014;
  float d = 1e3;
  float best = -1e3;
  float layer = 0.0;
  vec3 nb = vec3(0.0, 0.0, 1.0);
  float loose = kind < 0.5 || kind > 3.5 ? 1.0 : 0.35;
  vec2 pc = p + (vec2(fbm(p * 7.0 + seed), fbm(p * 7.0 + seed + 31.0)) - 0.47) * 0.055 * loose;
  for (int i = 0; i < CLUMPS; i++) {
    vec2 c;
    vec2 r;
    clump(kind, float(i), seed, c, r);
    vec2 q = (pc - c) / r;
    float l = length(q);
    float di = (l - 1.0) * min(r.x, r.y);
    d = min(d, di);
    if (di + rag < 0.0) {
      // Each clump has its own layer, from the back (0) to the front (1)
      float z = h11(float(i) * 9.7 + seed + 40.0);
      float hgt = z + 0.55 * sqrt(max(0.0, 1.0 - l * l));
      if (hgt > best) {
        best = hgt;
        layer = z;
        nb = normalize(vec3(q * 0.9, sqrt(max(0.0, 1.0 - l * l)) + 0.4));
      }
    }
  }
  d += rag;
  float cov = 1.0 - smoothstep(-uPx, uPx, d);
  // Gaps of sky near the crown's edge
  float gap = smoothstep(0.6, 0.72, vn(p * 17.0 + seed * 3.0)) * smoothstep(-0.05, -0.012, d);
  cov *= 1.0 - 0.92 * gap * loose;
  vec2 gq = (p - ec) / er;
  vec3 gn = normalize(vec3(gq, sqrt(max(0.1, 1.0 - dot(gq, gq)))));
  vec3 n = normalize(mix(gn, nb, 0.42));
  // The painted tone of the foliage: dabs of the brush, and a clump at the back is darker
  float tone = 0.5 + (fbm(p * 21.0 + seed * 1.3) - 0.47) * 0.34 + (vn(p * 62.0 + seed) - 0.5) * 0.12 - (1.0 - layer) * 0.1 + 0.05;
  tone += 0.07 * smoothstep(-0.03, 0.0, d) * max(0.0, nb.y);
  // The trunk and two boughs, under the foliage
  float lean = (h11(seed + 3.0) - 0.5) * 0.06;
  float top = kind > 3.5 ? 0.0 : kind > 2.5 ? 0.9 : kind > 1.5 ? 0.5 : kind > 0.5 ? 0.2 : 0.56;
  float w0 = kind > 2.5 ? 0.02 : kind > 0.5 ? 0.014 : 0.03;
  vec2 tr = stroke(p, vec2(0.5, 0.0), vec2(0.5 + lean, top));
  float wd = mix(w0, w0 * 0.42, tr.y);
  float bd = tr.x - wd;
  float side = (p.x - (0.5 + lean * tr.y)) / max(wd, 1e-3);
  if (kind < 0.5) {
    vec2 b1 = stroke(p, vec2(0.5 + lean * 0.7, 0.4), vec2(0.34, 0.6));
    vec2 b2 = stroke(p, vec2(0.5 + lean * 0.8, 0.45), vec2(0.66, 0.64));
    float d1 = b1.x - mix(0.014, 0.006, b1.y);
    float d2 = b2.x - mix(0.013, 0.006, b2.y);
    if (d1 < bd) { bd = d1; side = 0.0; }
    if (d2 < bd) { bd = d2; side = 0.0; }
  }
  // A foot that spreads into the ground
  bd -= 0.012 * (1.0 - smoothstep(0.0, 0.06, p.y)) * step(kind, 3.5);
  float bcov = (1.0 - smoothstep(-uPx, uPx, bd)) * step(0.02, top) * step(0.012, p.y);
  float btone = 0.5 + (vn(vec2(p.x * 70.0, p.y * 9.0) + seed) - 0.5) * 0.3 - 0.3 * smoothstep(base - 0.16, base + 0.04, p.y);
  vec3 bnor = normalize(vec3(clamp(side, -1.0, 1.0) * 0.8, 0.0, 0.6));
  // Foliage over bark. Outside the tree the form goes on (no dark edge in the small copies)
  float alpha = max(cov, bcov);
  float isLeaf = cov > 0.5 || bcov <= cov ? 1.0 : 0.0;
  if (alpha < 0.001) isLeaf = step(base - 0.03, p.y);
  vec3 nn = isLeaf > 0.5 ? n : bnor;
  float code = isLeaf > 0.5 ? 0.56 + 0.44 * clamp(tone, 0.0, 1.0) : 0.06 + 0.36 * clamp(btone, 0.0, 1.0);
  gl_FragColor = vec4(nn.xy * 0.5 + 0.5, code, alpha);
}`;

const FLAT_VERT = `attribute vec4 aPlace; // the foot's x, y, z and the cell's size (m)
attribute vec4 aLook;  // the cell, the flip, a shift of the tone, a free value
uniform vec2 uGrid;
varying vec2 vUv;
varying vec3 vWp;
varying vec2 vVar;
void main() {
  vec3 wp = vec3(aPlace.x + position.x * aPlace.w, aPlace.y + position.y * aPlace.w, aPlace.z);
  float cx = mod(aLook.x, uGrid.x);
  float cy = floor(aLook.x / uGrid.x);
  // The cell's own margin (the painting is 1 / 1.08 of the cell)
  vec2 uv = vec2(position.x * aLook.y, position.y - 0.5) / 1.08 + 0.5;
  vUv = (vec2(cx, cy) + uv) / uGrid;
  vWp = wp;
  vVar = vec2(aLook.y, aLook.z);
  gl_Position = projectionMatrix * viewMatrix * vec4(wp, 1.0);
}`;

const FLAT_FRAG = `varying vec2 vUv;
varying vec3 vWp;
varying vec2 vVar;
uniform sampler2D uSheet;
uniform vec3 uLeafShade; uniform vec3 uLeafBase; uniform vec3 uLeafLit;
uniform vec3 uBarkShade; uniform vec3 uBarkBase; uniform vec3 uBarkLit;
uniform vec3 uSunLight; uniform vec3 uSkyLight; uniform vec3 uGroundLight;
uniform vec3 uLookSunDir;
uniform float uLookWrap;
uniform float uLookTime;
uniform float uLookCloud;
${LOOK_NOISE_GLSL}
${LOOK_CLOUD_GLSL}
${LOOK_HAZE_PARS}
void main() {
  vec4 t = texture2D(uSheet, vUv);
  if (t.a < 0.02) discard;
  vec3 n;
  n.xy = t.rg * 2.0 - 1.0;
  n.x *= vVar.x;
  n.z = sqrt(max(0.0, 1.0 - dot(n.xy, n.xy)));
  float sun = dot(n, uLookSunDir);
  float leafy = smoothstep(0.45, 0.53, t.b);
  // The sun's side takes the lit tone and the underside the shade, as a painter blocks a tree in
  float ll = (t.b - 0.56) / 0.44 + 0.3 * sun + 0.18 * n.y + vVar.y;
  float lb = (t.b - 0.06) / 0.36 + 0.2 * sun;
  vec3 alb = mix(lookRamp(uBarkShade, uBarkBase, uBarkLit, lb), lookRamp(uLeafShade, uLeafBase, uLeafLit, ll), leafy);
  // The same light as the 3D set pieces: the wrapped sun and the sky's fill
  float wrap = clamp((sun + uLookWrap) / (1.0 + uLookWrap), 0.0, 1.0);
  vec3 light = uSunLight * wrap + mix(uGroundLight, uSkyLight, n.y * 0.5 + 0.5);
  vec3 c = alb * light * 0.31831;
  c *= lookCloudShade(vWp);
  // A bush in the band behind the lane is as quiet as the ground there (world.js lookNear)
  float nb = 1.0 - smoothstep(5.0, 22.0, -vWp.z - 0.8);
  c = mix(c, vec3(dot(c, vec3(0.2126, 0.7152, 0.0722))) * vec3(0.88, 0.98, 1.12), 0.4 * nb) * (1.0 - 0.2 * nb);
  c = lookAir(c, vWp);
  gl_FragColor = vec4(c, t.a);
}`;

export class LookFlats {
  /** @param {THREE.WebGLRenderer} renderer  @param {number} pool  the most flats in view */
  constructor(renderer, pool = 640) {
    this.renderer = renderer;
    this.pool = pool;
    this.kind = -1;
    this.cell = 512;
    this.sheet = null;
    this._dirty = false; // the sheet waits for its paint (prepare)
    this._paint = null; // the paint's material, quad, scene and camera: made one time
    const geo = new THREE.InstancedBufferGeometry();
    geo.setAttribute("position", new THREE.Float32BufferAttribute([-0.5, 0, 0, 0.5, 0, 0, 0.5, 1, 0, -0.5, 1, 0], 3));
    geo.setIndex([0, 1, 2, 0, 2, 3]);
    this.place = new THREE.InstancedBufferAttribute(new Float32Array(pool * 4), 4);
    this.lookAttr = new THREE.InstancedBufferAttribute(new Float32Array(pool * 4), 4);
    this.place.setUsage(THREE.DynamicDrawUsage);
    this.lookAttr.setUsage(THREE.DynamicDrawUsage);
    geo.setAttribute("aPlace", this.place);
    geo.setAttribute("aLook", this.lookAttr);
    geo.instanceCount = 0;
    const c = () => ({ value: new THREE.Color() });
    this.uniforms = {
      uSheet: { value: null },
      uGrid: { value: new THREE.Vector2(GRID[0], GRID[1]) },
      uLeafShade: c(),
      uLeafBase: c(),
      uLeafLit: c(),
      uBarkShade: c(),
      uBarkBase: c(),
      uBarkLit: c(),
      uSunLight: c(),
      uSkyLight: c(),
      uGroundLight: c(),
      uLookSunDir: LOOK_U.uLookSunDir,
      uLookWrap: LOOK_U.uLookWrap,
      uLookTime: LOOK_U.uLookTime,
      uLookCloud: LOOK_U.uLookCloud,
      uLookHazeCol: LOOK_U.uLookHazeCol,
      uLookHazeK: LOOK_U.uLookHazeK,
      uLookHazeMax: LOOK_U.uLookHazeMax,
      uLookHazeStart: LOOK_U.uLookHazeStart,
      uLookQuiet: LOOK_U.uLookQuiet,
    };
    this.mesh = new THREE.Mesh(
      geo,
      new THREE.ShaderMaterial({ uniforms: this.uniforms, vertexShader: FLAT_VERT, fragmentShader: FLAT_FRAG, transparent: true, depthWrite: false, fog: false })
    );
    this.mesh.name = "look-flats";
    this.mesh.frustumCulled = false;
    this.mesh.renderOrder = -870; // over the far plates and the trees' shade on the land
  }

  /** The stage's kind of tree (a name of FLAT_KINDS), its tones and its light. */
  setStage(look, kindName, leaf, bark) {
    const kind = FLAT_KINDS[kindName] ?? 0;
    if (kind !== this.kind || !this.sheet) {
      this.kind = kind;
      this._dirty = true;
    }
    const u = this.uniforms;
    u.uLeafShade.value.setHex(leaf.shade);
    u.uLeafBase.value.setHex(leaf.base);
    u.uLeafLit.value.setHex(leaf.lit);
    u.uBarkShade.value.setHex(bark.shade);
    u.uBarkBase.value.setHex(bark.base);
    u.uBarkLit.value.setHex(bark.lit);
    u.uSunLight.value.setHex(look.sun.color).multiplyScalar(look.sun.power);
    u.uSkyLight.value.setHex(look.hemi.sky).multiplyScalar(look.hemi.power);
    u.uGroundLight.value.setHex(look.hemi.ground).multiplyScalar(look.hemi.power);
  }

  /** The size of one cell of the sheet (a quality level): 256 or 512. */
  setDetail(cell) {
    if (cell === this.cell) return;
    this.cell = cell;
    if (this.kind >= 0) this._dirty = true;
  }

  /**
   * Paint the sheet when it waits. The look calls this at the start of each of its frames, so the
   * first open of the Range builds the paint's shader in the background with the other programs
   * (shader_warm.js). Before 2026-12-08 the paint ran at once in ``setStage`` and held the page
   * 0.33 s at a first visit.
   */
  prepare() {
    if (this._dirty && this.kind >= 0) this._bake(this.kind);
  }

  /**
   * Paint the sheet for ``kind`` (one draw). The paint's material stays, so its program is built one
   * time for all kinds and sizes. In a warm-up pass the renderer builds the program and draws
   * nothing: then the sheet keeps waiting, and the next real frame paints it.
   */
  _bake(kind) {
    this.kind = kind;
    const r = this.renderer;
    let P = this._paint;
    if (!P) {
      const mat = new THREE.ShaderMaterial({
        uniforms: { uKind: { value: kind }, uGrid: { value: new THREE.Vector2(GRID[0], GRID[1]) }, uPx: { value: 1.2 / this.cell } },
        vertexShader: PAINT_VERT,
        fragmentShader: PAINT_FRAG,
        depthTest: false,
        depthWrite: false,
      });
      const quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), mat);
      quad.frustumCulled = false;
      const scene = new THREE.Scene();
      scene.add(quad);
      P = this._paint = { mat, scene, cam: new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1), rt: null };
    }
    P.mat.uniforms.uKind.value = kind;
    P.mat.uniforms.uPx.value = 1.2 / this.cell;
    const w = this.cell * GRID[0];
    const h = this.cell * GRID[1];
    // The sheet in view is painted again in place. A sheet of a new size is a new target
    if (this.sheet && this.sheet.width === w && this.sheet.height === h) P.rt = this.sheet;
    else if (!P.rt || P.rt === this.sheet || P.rt.width !== w || P.rt.height !== h) {
      if (P.rt && P.rt !== this.sheet) P.rt.dispose();
      P.rt = new THREE.WebGLRenderTarget(w, h, {
        type: THREE.UnsignedByteType,
        format: THREE.RGBAFormat,
        depthBuffer: false,
        generateMipmaps: true,
        minFilter: THREE.LinearMipmapLinearFilter,
        magFilter: THREE.LinearFilter,
      });
      P.rt.texture.colorSpace = THREE.NoColorSpace;
    }
    const rt = P.rt;
    const scene = P.scene;
    const cam = P.cam;
    const prev = r.getRenderTarget();
    const prevAuto = r.autoClear;
    const prevColor = new THREE.Color();
    r.getClearColor(prevColor);
    const prevAlpha = r.getClearAlpha();
    r.autoClear = true;
    r.setClearColor(0x000000, 0);
    const drawn = r.info.render.frame;
    r.setRenderTarget(rt);
    r.render(scene, cam);
    r.setRenderTarget(prev);
    r.setClearColor(prevColor, prevAlpha);
    r.autoClear = prevAuto;
    if (r.info.render.frame === drawn) return; // a warm-up pass: nothing is painted yet
    if (this.sheet && this.sheet !== rt) this.sheet.dispose();
    this.sheet = rt;
    this.uniforms.uSheet.value = rt.texture;
    this._dirty = false;
  }

  /**
   * The flats in view: a list of [x, y, z, size, cell, flip, tone], in any order. ``cell``: 0 to 5
   * a tree, 6 or 7 a bush.
   */
  fill(list) {
    // The farthest first (the flats blend over each other)
    list.sort((a, b) => a[2] - b[2]);
    const n = Math.min(list.length, this.pool);
    const pa = this.place.array;
    const la = this.lookAttr.array;
    for (let i = 0; i < n; i++) {
      const f = list[i];
      pa[4 * i] = f[0];
      pa[4 * i + 1] = f[1];
      pa[4 * i + 2] = f[2];
      pa[4 * i + 3] = f[3];
      la[4 * i] = f[4];
      la[4 * i + 1] = f[5];
      la[4 * i + 2] = f[6];
      la[4 * i + 3] = 0;
    }
    this.place.needsUpdate = true;
    this.lookAttr.needsUpdate = true;
    this.mesh.geometry.instanceCount = n;
    this.count = n;
  }
}

export { BUSH_CELLS, TREE_CELLS };
