/**
 * The Boop cam (Your Track): a still round window at the top right of the page. It always shows
 * Boop large, while the main view shows the world.
 *
 * - The window never moves on the page and never changes its size. It fades in and out (0.45 s).
 * - It draws only Boop: his body, his face, his gear, the marks of his powers, the toys on him, a
 *   torn limb, and the sling while he sits in it. The world is not in it. Its ground is a still,
 *   soft backdrop. So the window has no motion of its own at any speed: no streaming ground, no
 *   jerk at a hit, no shake. Only his body moves in it.
 * - Its camera looks at his middle (the torso and the pelvis) from a fixed angle, a little from the
 *   front and from above, so the player sees his face. It holds him at the same size in the
 *   window: when his picture grows in flight (range_far.js HERO), the frame grows with it.
 * - A big moment (a smash, a burst, a pop, a knock-out) warms the window's rim for a moment. The
 *   rim glows: no text, no number, no motion of the view.
 * - Cost: one more draw of his few meshes into a small target, then one small pass to the screen.
 *
 * range_mode.js owns it. range_look/index.js calls ``draw`` after the main picture.
 */

import * as THREE from "../vendor/three/three.module.min.js";

/** The window's numbers (design values). */
export const BOOP_CAM = Object.freeze({
  layer: 7, // the three.js layer of the things the window draws
  sizeFrac: 0.3, // its diameter: this share of the page's height
  minPx: 170,
  maxPx: 300,
  edgePx: 16, // its gap to the right edge of the page
  gapPx: 12, // its gap under the top bar
  fov: 24,
  frameBodies: 2.8, // the window is this many of his drawn lengths wide
  bodyM: 0.42, // his length (m)
  yawDeg: 26, // the camera stands this far round to his front
  pitchDeg: 9, // and this far over him
  followTauS: 0.035, // a short smoothing of his middle (the snapshots come in steps)
  sizeTauS: 0.12, // the smoothing of the frame's size
  fadeS: 0.45,
  hotS: 0.9, // a big moment warms the rim for this long
  lightsEveryS: 1, // how often the window looks for new lights
});

const VERT = `varying vec2 vUv;
void main() { vUv = position.xy * 0.5 + 0.5; gl_Position = vec4(position.xy, 0.0, 1.0); }`;

/** The window's pass: Boop over the backdrop, through the same tone curve and grade as the page. */
function compositeMaterial(lutN) {
  return new THREE.ShaderMaterial({
    depthTest: false,
    depthWrite: false,
    transparent: true,
    toneMapped: false,
    uniforms: {
      tScene: { value: null },
      tLut: { value: null },
      uHasLut: { value: 0 },
      uExposure: { value: 1 },
      uAlpha: { value: 1 },
      uEdge: { value: 0.01 },
      uBackIn: { value: new THREE.Color(1.0, 0.96, 0.88) },
      uBackOut: { value: new THREE.Color(0.78, 0.86, 0.95) },
    },
    vertexShader: VERT,
    fragmentShader: `precision highp sampler3D;
varying vec2 vUv;
uniform sampler2D tScene; uniform sampler3D tLut; uniform float uHasLut;
uniform float uExposure; uniform float uAlpha; uniform float uEdge;
uniform vec3 uBackIn; uniform vec3 uBackOut;
vec3 camNeutral(vec3 color) {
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
vec3 camSrgb(vec3 c) {
  return mix(c * 12.92, 1.055 * pow(max(c, vec3(0.0)), vec3(1.0 / 2.4)) - 0.055, step(vec3(0.0031308), c));
}
void main() {
  vec2 q = vUv - 0.5;
  float r = length(q) * 2.0;
  float a = (1.0 - smoothstep(1.0 - uEdge, 1.0, r)) * uAlpha;
  if (a <= 0.0) discard;
  vec4 s = texture2D(tScene, vUv);
  vec3 c = camNeutral(max(s.rgb, vec3(0.0)) * uExposure);
  c = camSrgb(clamp(c, 0.0, 1.0));
  if (uHasLut > 0.5) {
    const float n = ${lutN}.0;
    c = texture(tLut, c * ((n - 1.0) / n) + 0.5 / n).rgb;
  }
  // The backdrop: still and soft, light in the middle (his place) and a little cooler at the rim
  vec3 back = mix(uBackIn, uBackOut, smoothstep(0.15, 1.0, r));
  back *= 1.0 - 0.06 * smoothstep(0.55, 1.0, r) * step(0.0, -q.y);
  c = c + back * (1.0 - clamp(s.a, 0.0, 1.0));
  gl_FragColor = vec4(c, a);
}`,
  });
}

function num(v, d = 0) {
  const n = Number(v);
  return Number.isFinite(n) ? n : d;
}

export class BoopCam {
  /**
   * @param {{scene: THREE.Scene, renderer: THREE.WebGLRenderer, canvas: HTMLCanvasElement, lutN?: number}} o
   */
  constructor({ scene, renderer, canvas, lutN = 32 }) {
    this.scene = scene;
    this.renderer = renderer;
    this.canvas = canvas;
    this.cam = new THREE.PerspectiveCamera(BOOP_CAM.fov, 1, 0.02, 40);
    this.cam.layers.set(BOOP_CAM.layer);
    this.mat = compositeMaterial(lutN);
    this.quad = new THREE.Mesh(new THREE.BufferGeometry(), this.mat);
    this.quad.geometry.setAttribute("position", new THREE.Float32BufferAttribute([-1, -1, 0, 3, -1, 0, -1, 3, 0], 3));
    this.quad.frustumCulled = false;
    this.quadScene = new THREE.Scene();
    this.quadScene.add(this.quad);
    this.quadCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
    this.rt = null;
    this.want = false; // the window should show
    this.alpha = 0; // its fade now (0 to 1)
    this.centre = null; // the camera's target (world), smoothed
    this.width = BOOP_CAM.frameBodies * BOOP_CAM.bodyM;
    this.roots = []; // the things the window draws this frame
    this._marked = new Set();
    this._lightsT = 1e9;
    this._hotUntil = 0;
    this._clear = new THREE.Color();
    this._vp = new THREE.Vector4();
    this._drawn = false;
    this.rect = { x: 0, y: 0, d: 0 };
    this.ring = this._makeRing();
  }

  _makeRing() {
    if (typeof document === "undefined") return null;
    if (!document.getElementById("boop-cam-css")) {
      const st = document.createElement("style");
      st.id = "boop-cam-css";
      st.textContent = `
.boop-cam-ring{position:fixed;z-index:8;pointer-events:none;border-radius:50%;box-sizing:border-box;
border:3px solid rgba(255,248,232,0.95);box-shadow:0 0 0 1px rgba(43,33,28,0.22),0 6px 18px rgba(43,33,28,0.22);
opacity:0;transition:box-shadow .35s ease,border-color .35s ease}
.boop-cam-ring[data-hot="1"]{border-color:rgba(255,196,64,1);box-shadow:0 0 0 1px rgba(43,33,28,0.22),0 0 22px 6px rgba(255,186,48,0.55)}
.boop-cam-ring[hidden]{display:none}`;
      document.head.appendChild(st);
    }
    const el = document.createElement("div");
    el.className = "boop-cam-ring";
    el.id = "boop-cam";
    el.hidden = true;
    document.body.appendChild(el);
    return el;
  }

  /** The window's place on the page (CSS px) for a top bar ``topPx`` high: its left, top and diameter. */
  place(topPx = 52) {
    const W = Math.max(1, window.innerWidth);
    const H = Math.max(1, window.innerHeight);
    const d = Math.round(Math.max(BOOP_CAM.minPx, Math.min(BOOP_CAM.maxPx, BOOP_CAM.sizeFrac * H)));
    const x = Math.round(W - BOOP_CAM.edgePx - d);
    const y = Math.round(Math.max(0, num(topPx, 52)) + BOOP_CAM.gapPx);
    return { x, y, d };
  }

  /** Off at once (the Range closed: the page draws no window, so the rim goes too). */
  hide() {
    this.want = false;
    this.alpha = 0;
    if (this.ring && !this.ring.hidden) this.ring.hidden = true;
  }

  /** A big moment: the rim glows warm for a moment (0 to 1: how big). */
  moment(strength = 1) {
    if (!(num(strength) > 0.25) || !this.want) return;
    this._hotUntil = performance.now() + 1000 * BOOP_CAM.hotS * Math.min(1.4, 0.6 + num(strength));
  }

  /**
   * One frame of the window's own state (range_mode.js, before the page draws).
   * ``on``: it should show. ``core``: his middle in the world ([x, y, z]), or null.
   * ``size``: his drawn size (1: true size). ``stretch``: the drawn stretch along his path.
   * ``roots``: the things it draws. ``topPx``: the top bar's height (CSS px).
   */
  update(dt, { on, core, size = 1, stretch = 1, roots = [], topPx = 52 }) {
    const h = Math.max(0, Math.min(0.1, num(dt)));
    this.want = Boolean(on && core);
    // The window never slides: when its place changes (the top bar gets a row, the page's size
    // changes) it fades out, takes the new place while hidden, and fades in there
    const to = this.place(topPx);
    const r0 = this.rect;
    const moved = to.x !== r0.x || to.y !== r0.y || to.d !== r0.d;
    if (moved && this.alpha <= 0.001) this.rect = to;
    const show = this.want && !(moved && this.alpha > 0.001);
    const step = h / BOOP_CAM.fadeS;
    this.alpha = show ? Math.min(1, this.alpha + step) : Math.max(0, this.alpha - step);
    if (core) {
      if (!this.centre || !this.alpha) this.centre = [core[0], core[1], core[2] || 0];
      const k = 1 - Math.exp(-h / BOOP_CAM.followTauS);
      for (let i = 0; i < 3; i++) this.centre[i] += (num(core[i]) - this.centre[i]) * k;
      const s = Math.max(1, num(stretch, 1));
      const wT = BOOP_CAM.frameBodies * BOOP_CAM.bodyM * Math.max(1, num(size, 1)) * (0.7 + 0.3 * s);
      if (!this.alpha) this.width = wT;
      else this.width += (wT - this.width) * (1 - Math.exp(-h / BOOP_CAM.sizeTauS));
    }
    this.roots = roots.filter(Boolean);
    this._lightsT += h;
    const el = this.ring;
    if (el) {
      const r = this.rect;
      const show = this.alpha > 0.001;
      if (el.hidden === show) el.hidden = !show;
      if (show) {
        const st = el.style;
        const px = (v) => `${v}px`;
        if (st.left !== px(r.x)) st.left = px(r.x);
        if (st.top !== px(r.y)) st.top = px(r.y);
        if (st.width !== px(r.d)) st.width = st.height = px(r.d);
        st.opacity = this.alpha.toFixed(3);
        const hot = performance.now() < this._hotUntil ? "1" : "";
        if ((el.dataset.hot || "") !== hot) el.dataset.hot = hot;
      }
    }
  }

  /** Put the things it draws on its layer (each frame: a torn limb or a new mark comes in flight). */
  _markLayer() {
    const L = BOOP_CAM.layer;
    const now = new Set();
    for (const r of this.roots) {
      r.traverse((o) => {
        o.layers.enable(L);
        now.add(o);
      });
    }
    // Things that left the list (the sling after the launch) leave the layer
    for (const o of this._marked) {
      if (!now.has(o)) o.layers.disable(L);
    }
    this._marked = now;
    if (this._lightsT >= BOOP_CAM.lightsEveryS) {
      this._lightsT = 0;
      this.scene.traverse((o) => {
        if (o.isLight) o.layers.enable(L);
      });
    }
  }

  /**
   * Draw the window over the page's picture (after the main picture is on the canvas).
   * ``post``: the look's grade (range_look/post.js): its tone, grade texture and hold.
   */
  draw(post) {
    if (this.alpha <= 0.001 || !this.centre) return;
    const r = this.renderer;
    const { x, y, d } = this.rect;
    const pr = r.getPixelRatio();
    const size = Math.max(64, Math.min(640, Math.round(d * pr)));
    if (!this.rt || this.rt.width !== size) {
      this.rt?.dispose();
      const type = post?.rt?.texture?.type ?? THREE.HalfFloatType;
      this.rt = new THREE.WebGLRenderTarget(size, size, { type, samples: 4, depthBuffer: true });
      this._drawn = false;
    }
    const holding = Boolean(post?.holding) && this._drawn;
    const prevTarget = r.getRenderTarget();
    if (!holding) {
      this._markLayer();
      this._aim();
      const autoShadow = r.shadowMap.autoUpdate;
      const bg = this.scene.background;
      const clearA = r.getClearAlpha();
      r.getClearColor(this._clear);
      r.shadowMap.autoUpdate = false; // the page's own shadow map of this frame
      const autoMatrix = this.scene.matrixWorldAutoUpdate;
      this.scene.matrixWorldAutoUpdate = false; // the main picture of this frame updated them
      for (const o of this.roots) o.updateMatrixWorld(); // (the window's own things: their newest place)
      this.scene.background = null;
      r.setClearColor(0x000000, 0);
      r.setRenderTarget(this.rt);
      r.clear(true, true, false);
      r.render(this.scene, this.cam);
      this.scene.background = bg;
      this.scene.matrixWorldAutoUpdate = autoMatrix;
      r.setClearColor(this._clear, clearA);
      r.shadowMap.autoUpdate = autoShadow;
      this._drawn = true;
    }
    // The window's pass, inside its round place on the canvas
    const u = this.mat.uniforms;
    u.tScene.value = this.rt.texture;
    const fu = post?.finalMat?.uniforms;
    u.tLut.value = fu?.tLut?.value || null;
    u.uHasLut.value = fu?.tLut?.value ? 1 : 0;
    u.uExposure.value = num(fu?.uExposure?.value, 1);
    u.uAlpha.value = this.alpha;
    u.uEdge.value = Math.min(0.2, 3 / Math.max(1, d));
    const cssH = this.canvas.clientHeight || window.innerHeight;
    r.getViewport(this._vp);
    const scissor = r.getScissorTest();
    r.setRenderTarget(null);
    r.setViewport(x, cssH - y - d, d, d);
    r.setScissor(x, cssH - y - d, d, d);
    r.setScissorTest(true);
    const autoClear = r.autoClear;
    r.autoClear = false;
    r.render(this.quadScene, this.quadCam);
    r.autoClear = autoClear;
    r.setScissorTest(scissor);
    r.setViewport(this._vp);
    r.setRenderTarget(prevTarget);
  }

  /** The window's camera: at a fixed angle to his middle, the frame his drawn size. */
  _aim() {
    const c = this.centre;
    const B = BOOP_CAM;
    const yaw = (B.yawDeg * Math.PI) / 180;
    const pitch = (B.pitchDeg * Math.PI) / 180;
    const half = Math.tan((B.fov * Math.PI) / 360);
    const D = (0.5 * this.width) / half;
    const cam = this.cam;
    cam.position.set(c[0] + D * Math.sin(yaw) * Math.cos(pitch), c[1] + D * Math.sin(pitch), c[2] + D * Math.cos(yaw) * Math.cos(pitch));
    cam.up.set(0, 1, 0);
    cam.lookAt(c[0], c[1], c[2]);
    const near = Math.max(0.02, D - 2.5 * this.width);
    const far = D + 4 * this.width;
    if (Math.abs(cam.near - near) > 1e-4 || Math.abs(cam.far - far) > 1e-3 || cam.aspect !== 1) {
      cam.near = near;
      cam.far = far;
      cam.aspect = 1;
      cam.updateProjectionMatrix();
    }
    cam.updateMatrixWorld();
  }

  stats() {
    return { on: this.want, alpha: this.alpha, rect: { ...this.rect }, width: this.width, centre: this.centre ? this.centre.slice() : null, roots: this.roots.length };
  }

  dispose() {
    this.rt?.dispose();
    this.mat.dispose();
    this.quad.geometry.dispose();
    this.ring?.remove();
  }
}
