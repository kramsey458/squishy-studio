/**
 * The Range's look: the one frame grade.
 *
 * The scene draws into a half-float picture (with multisampling). One pass then makes the frame:
 * a glow on true highlights only (Medium and High), the neutral tone curve (it keeps the palette's
 * colours true, where a filmic curve washed them out), the stage's grade as a small 3D table
 * (contrast, saturation, shadows toward the sky's blue and lights toward the sun), a gentle still
 * vignette, and a fine grain that is fixed to the screen. The grain is also the dither that keeps
 * the sky's gradient free of bands. There is no paint filter, no colour banding, no blur of the
 * picture and no halftone.
 */

import * as THREE from "../../vendor/three/three.module.min.js";

const LUT_N = 32;

/** The grade of a stage as a function of an sRGB-coded colour [r, g, b] in 0..1. */
export function gradeColor(rgb, g) {
  const sh = new THREE.Color(g.shadowTint);
  const li = new THREE.Color(g.lightTint);
  // The tints as colours with no brightness of their own (sRGB-coded components)
  const shS = [sh.r, sh.g, sh.b].map((v) => Math.pow(v, 1 / 2.2));
  const liS = [li.r, li.g, li.b].map((v) => Math.pow(v, 1 / 2.2));
  const lum = (c) => 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  const shL = lum(shS);
  const liL = lum(liS);
  let c = rgb.slice();
  // Contrast: an S curve that keeps black and white
  c = c.map((v) => v + (g.contrast - 1) * (v - 0.5) * (1 - (2 * v - 1) * (2 * v - 1)));
  const L = lum(c);
  // Split tone: the shadows lean to the sky's blue, the lights to the sun
  const ws = g.tint * (1 - L) * (1 - L);
  const wl = g.tint * L * L;
  c = c.map((v, i) => v + ws * (shS[i] - shL) * 1.6 + wl * (liS[i] - liL) * 1.6);
  // Saturation
  const L2 = lum(c);
  c = c.map((v) => L2 + (v - L2) * g.saturation);
  return c.map((v) => Math.max(0, Math.min(1, v)));
}

/** The stage's grade as a 3D table (sRGB-coded in, sRGB-coded out). */
export function gradeLut(grade) {
  const n = LUT_N;
  const data = new Uint8Array(n * n * n * 4);
  let o = 0;
  for (let b = 0; b < n; b++) {
    for (let g = 0; g < n; g++) {
      for (let r = 0; r < n; r++) {
        const c = gradeColor([r / (n - 1), g / (n - 1), b / (n - 1)], grade);
        data[o++] = Math.round(c[0] * 255);
        data[o++] = Math.round(c[1] * 255);
        data[o++] = Math.round(c[2] * 255);
        data[o++] = 255;
      }
    }
  }
  const tex = new THREE.Data3DTexture(data, n, n, n);
  tex.format = THREE.RGBAFormat;
  tex.type = THREE.UnsignedByteType;
  tex.minFilter = THREE.LinearFilter;
  tex.magFilter = THREE.LinearFilter;
  tex.wrapS = tex.wrapT = tex.wrapR = THREE.ClampToEdgeWrapping;
  tex.unpackAlignment = 1;
  tex.needsUpdate = true;
  return tex;
}

const TRI_VERT = `varying vec2 vUv; void main() { vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }`;

function triangle() {
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(new Float32Array([-1, -1, 0, 3, -1, 0, -1, 3, 0]), 3));
  g.setAttribute("uv", new THREE.BufferAttribute(new Float32Array([0, 0, 2, 0, 0, 2]), 2));
  return g;
}

export class LookPost {
  /** @param {THREE.WebGLRenderer} renderer */
  constructor(renderer) {
    this.renderer = renderer;
    this.scale = 1;
    this.samples = 4;
    this.bloom = true;
    this.rt = null;
    this.bright = null;
    this.blurA = null;
    this.blurB = null;
    this._size = new THREE.Vector2();
    this._lut = null;
    this.cam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
    this.tri = new THREE.Mesh(triangle(), null);
    this.tri.frustumCulled = false;
    this.scene = new THREE.Scene();
    this.scene.add(this.tri);
    this.frame = 0;
    this.brightMat = new THREE.ShaderMaterial({
      depthTest: false,
      depthWrite: false,
      uniforms: { tScene: { value: null }, uTexel: { value: new THREE.Vector2() }, uThreshold: { value: 1.2 } },
      vertexShader: TRI_VERT,
      fragmentShader: `varying vec2 vUv; uniform sampler2D tScene; uniform vec2 uTexel; uniform float uThreshold;
void main() {
  vec3 c = vec3(0.0);
  for (int i = 0; i < 4; i++) {
    vec2 o = vec2(float(i - (i / 2) * 2) - 0.5, float(i / 2) - 0.5) * 2.0 * uTexel;
    vec3 s = min(texture2D(tScene, vUv + o).rgb, vec3(24.0));
    float p = max(s.r, max(s.g, s.b));
    c += s * max(0.0, p - uThreshold) / max(p, 1e-4);
  }
  gl_FragColor = vec4(c * 0.25, 1.0);
}`,
    });
    this.blurMat = new THREE.ShaderMaterial({
      depthTest: false,
      depthWrite: false,
      uniforms: { tSrc: { value: null }, uDir: { value: new THREE.Vector2() } },
      vertexShader: TRI_VERT,
      fragmentShader: `varying vec2 vUv; uniform sampler2D tSrc; uniform vec2 uDir;
void main() {
  vec3 c = texture2D(tSrc, vUv).rgb * 0.227027;
  c += (texture2D(tSrc, vUv + uDir * 1.384615).rgb + texture2D(tSrc, vUv - uDir * 1.384615).rgb) * 0.316216;
  c += (texture2D(tSrc, vUv + uDir * 3.230769).rgb + texture2D(tSrc, vUv - uDir * 3.230769).rgb) * 0.070270;
  gl_FragColor = vec4(c, 1.0);
}`,
    });
    this.finalMat = new THREE.ShaderMaterial({
      depthTest: false,
      depthWrite: false,
      toneMapped: false,
      uniforms: {
        tScene: { value: null },
        tBloom: { value: null },
        tLut: { value: null },
        uBloom: { value: 0.0 },
        uExposure: { value: 1.0 },
        uGrain: { value: 0.018 },
        uVignette: { value: 0.1 },
        uSeed: { value: 0 },
        uAspect: { value: 1.78 },
        uSpot: { value: new THREE.Vector4(0.5, 0.5, 0.16, 0) },
        uReplay: { value: new THREE.Vector4(0, 0, 0, 0.07) },
      },
      vertexShader: TRI_VERT,
      fragmentShader: `precision highp sampler3D;
varying vec2 vUv;
uniform sampler2D tScene; uniform sampler2D tBloom; uniform sampler3D tLut;
uniform float uBloom; uniform float uExposure; uniform float uGrain; uniform float uVignette; uniform float uSeed; uniform float uAspect;
uniform vec4 uSpot;
uniform vec4 uReplay;
// The neutral tone curve (Khronos PBR Neutral): colours under 0.76 stay as they are
vec3 lookNeutral(vec3 color) {
  const float startCompression = 0.8 - 0.04;
  const float desaturation = 0.15;
  float x = min(color.r, min(color.g, color.b));
  float offset = x < 0.08 ? x - 6.25 * x * x : 0.04;
  color -= offset;
  float peak = max(color.r, max(color.g, color.b));
  if (peak < startCompression) return color;
  float d = 1.0 - startCompression;
  float newPeak = 1.0 - d * d / (peak + d - startCompression);
  color *= newPeak / peak;
  float g = 1.0 - 1.0 / (desaturation * (peak - newPeak) + 1.0);
  return mix(color, vec3(newPeak), g);
}
vec3 lookSrgb(vec3 c) {
  return mix(c * 12.92, 1.055 * pow(max(c, vec3(0.0)), vec3(1.0 / 2.4)) - 0.055, step(vec3(0.0031308), c));
}
float lookGrainHash(vec2 p) {
  vec3 p3 = fract(vec3(p.xyx) * 0.1031);
  p3 += dot(p3, p3.yzx + 33.33);
  return fract((p3.x + p3.y) * p3.z);
}
void main() {
  vec3 c = texture2D(tScene, vUv).rgb;
  c += texture2D(tBloom, vUv).rgb * uBloom;
  c = lookNeutral(max(c, vec3(0.0)) * uExposure);
  c = lookSrgb(clamp(c, 0.0, 1.0));
  // The stage's grade
  const float n = ${LUT_N}.0;
  c = texture(tLut, c * ((n - 1.0) / n) + 0.5 / n).rgb;
  // A gentle still vignette
  vec2 q = (vUv - 0.5) * vec2(1.0, 1.0 / uAspect) * 1.9;
  c *= 1.0 - uVignette * smoothstep(0.35, 1.05, length(q));
  // The spotlight on a hurt Boop at rest (spot): the picture round him goes down, his place comes up a little
  if (uSpot.w > 0.0) {
    float sd = length((vUv - uSpot.xy) * vec2(uAspect, 1.0));
    c *= 1.0 - uSpot.w * smoothstep(uSpot.z, uSpot.z * 2.1, sd);
    c += c * (uSpot.w * 0.6 * (1.0 - smoothstep(uSpot.z * 0.6, uSpot.z * 1.05, sd)));
  }
  // The replay's frame (replay): less colour and a little of an old film's warmth, two ink bars,
  // and a gold line on the lower bar that shows how far the replay is. No text and no motion
  if (uReplay.x > 0.0) {
    float rl = dot(c, vec3(0.299, 0.587, 0.114));
    c = mix(c, rl * vec3(1.05, 1.0, 0.9), 0.5 * uReplay.x);
    float rb = uReplay.w * uReplay.x;
    float rin = max(1.0 - step(rb, vUv.y), step(1.0 - uReplay.z - rb, vUv.y));
    c = mix(c, vec3(0.169, 0.129, 0.110), rin);
    float rline = step(abs(vUv.y - rb), 0.0028) * step(vUv.x, uReplay.y) * step(0.5, uReplay.x);
    c = mix(c, vec3(0.96, 0.72, 0.2), rline);
  }
  // The grain: fixed to the screen, strongest in the middle tones, none on white or black
  float l = dot(c, vec3(0.2126, 0.7152, 0.0722));
  float g1 = lookGrainHash(gl_FragCoord.xy + uSeed * 37.0);
  float g2 = lookGrainHash(gl_FragCoord.xy * 1.37 + 19.0 + uSeed * 53.0);
  float tri = g1 + g2 - 1.0;
  c += tri * (uGrain * (0.25 + 0.75 * 4.0 * l * (1.0 - l)) + 0.6 / 255.0);
  gl_FragColor = vec4(c, 1.0);
}`,
    });
  }

  /** The render scale (1: the canvas's own pixels), the multisampling and the glow of a quality level. */
  configure({ scale = 1, samples = 4, bloom = true }) {
    if (scale !== this.scale || samples !== this.samples) {
      this.scale = scale;
      this.samples = samples;
      this._drop();
    }
    this.bloom = bloom;
  }

  setStage(look) {
    this._lut?.dispose();
    this._lut = gradeLut(look.grade);
    this.finalMat.uniforms.tLut.value = this._lut;
    this.finalMat.uniforms.uExposure.value = look.grade.exposure;
    this.finalMat.uniforms.uVignette.value = look.grade.vignette;
  }

  setGrain(v) {
    this.finalMat.uniforms.uGrain.value = v;
  }

  _drop() {
    for (const k of ["rt", "bright", "blurA", "blurB"]) {
      this[k]?.dispose();
      this[k] = null;
    }
  }

  _ensure() {
    const size = this.renderer.getDrawingBufferSize(this._size);
    const w = Math.max(2, Math.round(size.x * this.scale));
    const h = Math.max(2, Math.round(size.y * this.scale));
    if (this.rt && this.rt.width === w && this.rt.height === h) return;
    this._drop();
    // A float target where the GPU can draw to one (WebGL 2 nearly always); if not, 8 bits (the
    // look holds, the glow and the smooth sky lose a little)
    const ext = this.renderer.extensions;
    const type = ext.has("EXT_color_buffer_float") || ext.has("EXT_color_buffer_half_float") ? THREE.HalfFloatType : THREE.UnsignedByteType;
    this.rt = new THREE.WebGLRenderTarget(w, h, {
      type,
      samples: this.samples,
      depthBuffer: true,
      minFilter: THREE.LinearFilter,
      magFilter: THREE.LinearFilter,
    });
    const small = { type, depthBuffer: false, minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter };
    const bw = Math.max(2, Math.round(w / 4));
    const bh = Math.max(2, Math.round(h / 4));
    this.bright = new THREE.WebGLRenderTarget(bw, bh, small);
    this.blurA = new THREE.WebGLRenderTarget(bw, bh, small);
    this.blurB = new THREE.WebGLRenderTarget(bw, bh, small);
  }

  _pass(mat, target) {
    this.tri.material = mat;
    this.renderer.setRenderTarget(target);
    this.renderer.render(this.scene, this.cam);
  }

  /**
   * Hold the picture for ``seconds`` (0.2 s at most; the beat of an injury, hurt.js): the scene is
   * not drawn again, the last picture of it goes to the canvas. The camera does not move by this.
   * The hold is a time, not a count of frames: it is the same on a fast and on a slow display.
   */
  hold(seconds) {
    const ms = 1000 * Math.max(0, Math.min(0.2, Number(seconds) || 0));
    this._holdUntil = Math.max(this._holdUntil || 0, performance.now() + ms);
  }

  /** No hold and no spotlight (range_mode.js calls it when a replay starts and stops). */
  clear() {
    this._holdUntil = 0;
    this.spot(0.5, 0.5, 0.06, 0);
  }

  /**
   * The replay's frame: ``k`` (0 to 1) how far it is in; ``at`` (0 to 1) how far the replay is;
   * ``top``: the share of the picture's height that the interface band covers at the top.
   */
  replay(k, at, top = 0) {
    const u = this.finalMat.uniforms.uReplay.value;
    u.x = Math.max(0, Math.min(1, Number(k) || 0));
    u.y = Math.max(0, Math.min(1, Number(at) || 0));
    u.z = Math.max(0, Math.min(0.2, Number(top) || 0));
  }

  /**
   * A still spotlight at a place of the picture (a hurt Boop at rest, hurt.js HURT_FIND): the rest
   * of the picture goes down by ``strength`` (0: no spotlight). ``u``, ``v``: the place (0 to 1,
   * from the left and from the bottom); ``radius``: the lit place's radius over the picture's height.
   */
  spot(u, v, radius, strength) {
    this.finalMat.uniforms.uSpot.value.set(u, v, Math.max(0.02, radius), Math.max(0, Math.min(0.7, Number(strength) || 0)));
  }

  /** True while the picture holds. */
  get holding() {
    return Boolean(this._drawn) && performance.now() < (this._holdUntil || 0);
  }

  /** Draw ``scene`` through the grade to the canvas. Returns the draw calls of the scene itself. */
  render(scene, camera) {
    const r = this.renderer;
    const had = this.rt;
    this._ensure();
    if (this.rt !== had) this._drawn = false; // a new target has no picture yet
    const auto = r.info.autoReset;
    r.info.autoReset = false;
    r.info.reset();
    if (!this.holding) {
      r.setRenderTarget(this.rt);
      r.render(scene, camera);
      this._drawn = true;
      this._calls = r.info.render.calls;
      this._tris = r.info.render.triangles;
    }
    const calls = this._calls;
    const tris = this._tris;
    const f = this.finalMat.uniforms;
    if (this.bloom) {
      this.brightMat.uniforms.tScene.value = this.rt.texture;
      this.brightMat.uniforms.uTexel.value.set(1 / this.rt.width, 1 / this.rt.height);
      this._pass(this.brightMat, this.bright);
      const bu = this.blurMat.uniforms;
      let src = this.bright;
      for (let i = 0; i < 2; i++) {
        bu.tSrc.value = src.texture;
        bu.uDir.value.set((1 + i) / this.bright.width, 0);
        this._pass(this.blurMat, this.blurA);
        bu.tSrc.value = this.blurA.texture;
        bu.uDir.value.set(0, (1 + i) / this.bright.height);
        this._pass(this.blurMat, this.blurB);
        src = this.blurB;
      }
      f.tBloom.value = this.blurB.texture;
      f.uBloom.value = 0.3;
    } else {
      f.tBloom.value = this.bright.texture;
      f.uBloom.value = 0;
    }
    f.tScene.value = this.rt.texture;
    f.uAspect.value = this.rt.width / this.rt.height;
    // The grain's pattern changes 12 times a second (a still pattern would read as dirt on the lens)
    this.frame += 1;
    f.uSeed.value = Math.floor(performance.now() / 83.3) % 64;
    this._pass(this.finalMat, null);
    r.info.autoReset = auto;
    this.calls = calls;
    this.triangles = tris;
    return calls;
  }

  dispose() {
    this._drop();
    this._lut?.dispose();
  }
}
