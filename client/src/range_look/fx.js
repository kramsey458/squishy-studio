/**
 * The Range's look: what a break does to the world round it. A short plume of the barrier's own
 * dust at the place of the break, and a ring of moved air that bends the ground cover as it runs
 * out. No text, no number, no flash on the screen, and nothing moves the camera.
 */

import * as THREE from "../../vendor/three/three.module.min.js";
import { LOOK_U } from "./materials.js";
import { MATERIALS } from "./palette.js";

const PUFFS = 28;

function puffTexture() {
  const c = document.createElement("canvas");
  c.width = 128;
  c.height = 128;
  const g = c.getContext("2d");
  // A soft lobed puff: a few round dabs, brighter on top
  let s = 7;
  const R = () => {
    s = (Math.imul(s, 1103515245) + 12345) >>> 0;
    return s / 4294967296;
  };
  for (let i = 0; i < 9; i++) {
    const a = R() * 6.283;
    const d = i === 0 ? 0 : 14 + 16 * R();
    const x = 64 + Math.cos(a) * d;
    const y = 64 + Math.sin(a) * d * 0.8;
    const r = 26 + 16 * R();
    const grd = g.createRadialGradient(x, y - r * 0.15, 0, x, y, r);
    grd.addColorStop(0, "rgba(255,255,255,0.42)");
    grd.addColorStop(0.6, "rgba(255,255,255,0.16)");
    grd.addColorStop(1, "rgba(255,255,255,0)");
    g.fillStyle = grd;
    g.beginPath();
    g.arc(x, y, r, 0, 6.283);
    g.fill();
  }
  return new THREE.CanvasTexture(c);
}

export class LookFx {
  constructor() {
    this.group = new THREE.Group();
    this.group.name = "look-fx";
    const tex = puffTexture();
    this.puffs = Array.from({ length: PUFFS }, () => {
      const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, transparent: true, depthWrite: false, opacity: 0, fog: false }));
      sp.visible = false;
      sp.renderOrder = 5;
      this.group.add(sp);
      return { sp, v: new THREE.Vector3(), t: 0, life: 0, s0: 0.2, s1: 0.6, a: 0.5 };
    });
    this._next = 0;
    this.shockT = -1;
    this.shockAmp = 0;
    this._col = new THREE.Color();
    this._sun = new THREE.Color(1, 1, 1);
  }

  setStage(look) {
    // Dust in the stage's light: its lit side by the sun, its shade by the sky
    this._sun.setHex(look.sun.color).lerp(new THREE.Color(look.hemi.sky), 0.35);
  }

  /**
   * A barrier of ``mat`` broke: its centre (x, y), its length ``len`` along the angle ``ang`` (rad),
   * with Boop's velocity ``vel`` (m/s).
   */
  breakAt(mat, x, y, len, ang, vel, floorY) {
    const def = MATERIALS[mat] || MATERIALS.concrete;
    const speed = Math.hypot(Number(vel?.[0]) || 0, Number(vel?.[1]) || 0);
    const k = Math.max(0.35, Math.min(1, speed / 14));
    const glassy = mat === "glass";
    const n = glassy ? 6 : 12;
    for (let i = 0; i < n; i++) {
      const p = this.puffs[this._next];
      this._next = (this._next + 1) % PUFFS;
      const t = (i + 0.5) / n - 0.5;
      p.sp.position.set(x + Math.cos(ang) * t * len * 0.9 + (Math.random() - 0.5) * 0.3, y + Math.sin(ang) * t * len * 0.9, (Math.random() - 0.5) * 0.7);
      p.v.set((0.5 + 1.6 * Math.random()) * k * Math.sign(Number(vel?.[0]) || 1), 0.25 + 0.5 * Math.random(), (Math.random() - 0.5) * 0.5);
      p.t = 0;
      p.life = 0.55 + 0.35 * Math.random();
      p.s0 = 0.22 + 0.16 * Math.random();
      p.s1 = (0.8 + 0.6 * Math.random()) * (0.7 + 0.5 * k);
      // Dust, not light: under the lit tone of its material, and thin
      p.a = glassy ? 0.1 : 0.26;
      this._col.setHex(def.base).lerp(new THREE.Color(def.lit), 0.35 * Math.random()).multiply(this._sun).multiplyScalar(0.8);
      p.sp.material.color.copy(this._col);
      p.sp.material.rotation = Math.random() * 6.283;
      p.sp.visible = true;
    }
    // The air: a ring on the ground from under the break
    LOOK_U.uLookShock.value.set(x, floorY, 0, 0);
    this.shockT = 0;
    this.shockAmp = 0.35 + 0.65 * k;
  }

  clear() {
    for (const p of this.puffs) {
      p.life = 0;
      p.sp.visible = false;
    }
    this.shockT = -1;
    LOOK_U.uLookShockAmp.value = 0;
  }

  update(dt) {
    for (const p of this.puffs) {
      if (!p.sp.visible) continue;
      p.t += dt;
      const u = p.t / p.life;
      if (u >= 1) {
        p.sp.visible = false;
        continue;
      }
      p.v.multiplyScalar(Math.exp(-3.2 * dt)); // the air stops the dust
      p.sp.position.addScaledVector(p.v, dt);
      const e = 1 - (1 - u) * (1 - u);
      const s = p.s0 + (p.s1 - p.s0) * e;
      p.sp.scale.set(s, s, 1);
      p.sp.material.opacity = p.a * Math.min(1, u * 10) * (1 - u) * (1 - u);
    }
    if (this.shockT >= 0) {
      this.shockT += dt;
      const t = this.shockT;
      LOOK_U.uLookShock.value.w = 0.4 + 11 * t; // m: the ring's radius
      LOOK_U.uLookShockAmp.value = this.shockAmp * Math.max(0, 1 - t / 0.8);
      if (t > 0.8) {
        this.shockT = -1;
        LOOK_U.uLookShockAmp.value = 0;
      }
    }
  }
}
