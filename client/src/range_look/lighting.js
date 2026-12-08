/**
 * The Range's look: one light model for a stage.
 *
 * Exactly two lights while the Range shows: one sun that casts the shadows and one hemisphere
 * fill, plus one sky reflection (a PMREM of the stage's own sky). The play room's lights and the
 * old Range lights go off on entry and come back on exit: six lights that compete were the bug.
 * The shadow box follows the view in steps of one shadow texel, so a shadow never shimmers under
 * the side scroll.
 */

import * as THREE from "../../vendor/three/three.module.min.js";
import { LOOK_U, setLookEnv } from "./materials.js";
import { sunVector } from "./palette.js";
import { SKY_GLSL, skyUniforms } from "./sky.js";

const _x = new THREE.Vector3();
const _y = new THREE.Vector3();
const _z = new THREE.Vector3();
const _q = new THREE.Vector3();
const UP = new THREE.Vector3(0, 1, 0);

export class LookLighting {
  /** @param {import("../scene.js").StudioScene} studio */
  constructor(studio) {
    this.studio = studio;
    this.sun = new THREE.DirectionalLight(0xffffff, 3);
    this.sun.name = "look-sun";
    this.sun.castShadow = true;
    this.sun.shadow.mapSize.set(2048, 2048);
    this.sun.shadow.bias = -0.0004;
    this.sun.shadow.normalBias = 0.02;
    this.sun.shadow.radius = 2.5;
    this.hemi = new THREE.HemisphereLight(0xffffff, 0x808080, 1);
    this.hemi.name = "look-hemi";
    this.group = new THREE.Group();
    this.group.name = "look-lights";
    this.group.add(this.sun, this.sun.target, this.hemi);
    this.group.visible = false;
    studio.scene.add(this.group);
    this.dir = new THREE.Vector3(-0.57, 0.67, 0.48);
    this.on = false;
    this._off = []; // the lights that the look turned off, to turn on again
    this._env = null;
    this._pmrem = null;
    this._box = { hx: 0, hy: 0 };
  }

  /** The lights of today off and the look's two on, or back. The scene's own bounce pulse stays. */
  setOn(on) {
    if (on === this.on) return;
    this.on = on;
    const scene = this.studio.scene;
    if (on) {
      this._off = [];
      scene.traverse((o) => {
        if (!o.isLight || o === this.sun || o === this.hemi || o === this.studio.impactLight || o.userData.lookLight) return;
        if (o.visible) {
          this._off.push(o);
          o.visible = false;
        }
      });
    } else {
      for (const o of this._off) o.visible = true;
      this._off = [];
    }
    this.group.visible = on;
    scene.environment = null;
  }

  /** Turn off a light that another module adds later while the Range shows (the old Range sun). */
  silence(light) {
    if (!light || !this.on || !light.visible) return;
    this._off.push(light);
    light.visible = false;
  }

  /** The stage's sun, fill and sky reflection. */
  setStage(look) {
    const d = sunVector(look.sun.az, look.sun.el);
    this.dir.set(d[0], d[1], d[2]).normalize();
    this.sun.color.setHex(look.sun.color);
    this.sun.intensity = look.sun.power;
    this.hemi.color.setHex(look.hemi.sky);
    this.hemi.groundColor.setHex(look.hemi.ground);
    this.hemi.intensity = look.hemi.power;
    LOOK_U.uLookSunDir.value.copy(this.dir);
    LOOK_U.uLookSunCol.value.setHex(look.sun.color);
    LOOK_U.uLookSkyCol.value.setHex(look.hemi.sky);
    LOOK_U.uLookHazeCol.value.setHex(look.haze.color);
    LOOK_U.uLookHazeK.value = look.haze.k;
    LOOK_U.uLookHazeMax.value = look.haze.max;
    LOOK_U.uLookHazeStart.value = look.haze.start;
    this._bakeEnv(look);
    this._box.hx = 0; // fit the shadow box again
  }

  /** The sky reflection: the stage's sky with its sun as a soft bright patch, through PMREM. */
  _bakeEnv(look) {
    const renderer = this.studio.renderer;
    if (!this._pmrem) this._pmrem = new THREE.PMREMGenerator(renderer);
    const scene = new THREE.Scene();
    const u = skyUniforms(look);
    u.uEnv = { value: 1 };
    u.uSunDir = { value: this.dir.clone() };
    u.uGround = { value: new THREE.Color(look.hemi.ground) };
    const dome = new THREE.Mesh(
      new THREE.SphereGeometry(10, 32, 16),
      new THREE.ShaderMaterial({
        side: THREE.BackSide,
        depthWrite: false,
        uniforms: u,
        vertexShader: `varying vec3 vDir; void main() { vDir = normalize(position); gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
        fragmentShader: `varying vec3 vDir; uniform float uEnv; uniform vec3 uSunDir; uniform vec3 uGround;
${SKY_GLSL}
void main() {
  vec3 d = normalize(vDir);
  // The reflection takes the whole sky: the view's narrow band of 11 degrees maps onto the dome
  vec3 c = lookSky(d.y * 0.2, dot(normalize(d.xz + 1e-5), normalize(uSunDir.xz)));
  c = mix(c, uGround * 0.55, smoothstep(0.02, -0.12, d.y));
  float s = max(0.0, dot(d, uSunDir));
  c += uSunCol * (pow(s, 90.0) * 9.0 + pow(s, 9.0) * 0.5);
  gl_FragColor = vec4(c, 1.0);
}`,
      })
    );
    scene.add(dome);
    const prevTone = renderer.toneMapping;
    renderer.toneMapping = THREE.NoToneMapping;
    const rt = this._pmrem.fromScene(scene, 0.035);
    renderer.toneMapping = prevTone;
    dome.geometry.dispose();
    dome.material.dispose();
    this._env?.dispose?.();
    this._env = rt;
    setLookEnv(rt.texture);
  }

  /** The sky reflection (a PMREM texture), for materials outside the look's own (Boop's skin). */
  get envTexture() {
    return this._env ? this._env.texture : null;
  }

  /** The shadow map's size (a quality level). */
  setShadowSize(n) {
    const s = this.sun.shadow;
    if (s.mapSize.x === n) return;
    s.mapSize.set(n, n);
    s.map?.dispose?.();
    s.map = null;
    this._box.hx = 0;
  }

  /**
   * Fit the shadow box to the view: the lane from ``x0`` to ``x1`` (m), from the floor ``y0`` to
   * ``y1``, and from ``z0`` behind the lane to ``z1`` in front. The box's size changes only in
   * steps; its place moves in whole shadow texels.
   */
  fit(x0, x1, y0, y1, z0 = -9, z1 = 2.5) {
    const zv = _z.copy(this.dir);
    const xv = _x.crossVectors(UP, zv).normalize();
    const yv = _y.crossVectors(zv, xv);
    let ax = Infinity;
    let bx = -Infinity;
    let ay = Infinity;
    let by = -Infinity;
    let ad = Infinity;
    let bd = -Infinity;
    for (let i = 0; i < 8; i++) {
      _q.set(i & 1 ? x1 : x0, i & 2 ? y1 : y0, i & 4 ? z1 : z0);
      const xs = _q.dot(xv);
      const ys = _q.dot(yv);
      const ds = _q.dot(zv);
      ax = Math.min(ax, xs);
      bx = Math.max(bx, xs);
      ay = Math.min(ay, ys);
      by = Math.max(by, ys);
      ad = Math.min(ad, ds);
      bd = Math.max(bd, ds);
    }
    // The size in steps of 1 m, so that the texel size holds while the view scrolls
    const hx = Math.ceil((bx - ax) / 2 + 0.5);
    const hy = Math.ceil((by - ay) / 2 + 0.5);
    const cam = this.sun.shadow.camera;
    const n = this.sun.shadow.mapSize.x;
    if (hx !== this._box.hx || hy !== this._box.hy) {
      this._box.hx = hx;
      this._box.hy = hy;
      cam.left = -hx;
      cam.right = hx;
      cam.bottom = -hy;
      cam.top = hy;
      cam.near = 0.5;
      cam.far = bd - ad + 12;
      cam.updateProjectionMatrix();
      const texel = (2 * Math.max(hx, hy)) / n;
      this.sun.shadow.normalBias = Math.max(0.012, texel * 1.6);
      this.sun.shadow.bias = -Math.max(0.0002, texel * 0.02);
    }
    const tx = (2 * hx) / n;
    const ty = (2 * hy) / n;
    const cx = Math.round((ax + bx) / 2 / tx) * tx;
    const cy = Math.round((ay + by) / 2 / ty) * ty;
    const depth = bd + 6;
    this.sun.position.set(0, 0, 0).addScaledVector(xv, cx).addScaledVector(yv, cy).addScaledVector(zv, depth);
    this.sun.target.position.copy(this.sun.position).addScaledVector(zv, -1);
    this.sun.target.updateMatrixWorld();
  }

  /** The count of lights that light the scene now (the style guide: two). */
  activeLights() {
    return this.activeLightNames().length;
  }

  /** Their names (the scene's own impact pulse is a third light for a part of a second after a hit). */
  activeLightNames() {
    const names = [];
    this.studio.scene.traverseVisible((o) => {
      if (o.isLight && o.intensity > 0) names.push(o === this.studio.impactLight ? "impact-pulse" : o.name || o.type);
    });
    return names;
  }
}
