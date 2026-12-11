/**
 * The Range's look: what a break does to the world round it. A plume of the barrier's own dust, its
 * densest part where Boop went through, a short warm pulse of light at that place, and a ring of
 * moved air that bends the ground cover as it runs out. A break is the pay-off of a launch, so it
 * must read at a glance in a 10 m frame. No text, no number, no flash over the whole screen, and
 * nothing moves the camera.
 */

import * as THREE from "../../vendor/three/three.module.min.js";
import { LOOK_U } from "./materials.js";
import { MATERIALS } from "./palette.js";

const PUFFS = 44;
const PULSE_S = 0.2; // the warm pulse's whole life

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
    // The warm pulse: one soft disc of light at the place of the break, added to the picture
    this.pulse = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, transparent: true, depthWrite: false, depthTest: false, opacity: 0, fog: false, blending: THREE.AdditiveBlending }));
    this.pulse.visible = false;
    this.pulse.renderOrder = 6;
    this.group.add(this.pulse);
    this.pulseT = -1;
    this.pulseK = 0;
    this._next = 0;
    this.shockT = -1;
    this.shockAmp = 0;
    this._col = new THREE.Color();
    this._sun = new THREE.Color(1, 1, 1);
    this._warm = new THREE.Color(1, 0.85, 0.6);
  }

  setStage(look) {
    // Dust in the stage's light: its lit side by the sun, its shade by the sky
    this._sun.setHex(look.sun.color).lerp(new THREE.Color(look.hemi.sky), 0.35);
    this._warm = new THREE.Color(look.sun.color).lerp(new THREE.Color(0xffb060), 0.45);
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
    // Where Boop went through: his own height on the barrier, or the barrier's middle
    const bp = LOOK_U.uLookBoop.value;
    const up = Math.abs(Math.sin(ang)) > 0.3; // a barrier that stands; else a pane that lies
    const half = 0.5 * len * (up ? Math.abs(Math.sin(ang)) : Math.abs(Math.cos(ang))) + 0.2;
    const hy = up && Number.isFinite(bp.y) && Math.abs(bp.y - y) <= half ? bp.y : y;
    const hx = up ? x + (hy - y) / Math.tan(ang) : Number.isFinite(bp.x) ? Math.max(x - half, Math.min(x + half, bp.x)) : x;
    const dir = Math.sign(Number(vel?.[0]) || 1);
    const n = glassy ? 10 : 20;
    for (let i = 0; i < n; i++) {
      const p = this.puffs[this._next];
      this._next = (this._next + 1) % PUFFS;
      const t = (i + 0.5) / n - 0.5;
      // Six in ten at the place of the hit, thrown on the way that Boop goes; the others along the barrier
      const atHit = i % 5 < 3;
      if (atHit) p.sp.position.set(hx + (Math.random() - 0.5) * 0.3, hy + (Math.random() - 0.5) * 0.5, (Math.random() - 0.5) * 0.7);
      else p.sp.position.set(x + Math.cos(ang) * t * len * 0.9 + (Math.random() - 0.5) * 0.3, y + Math.sin(ang) * t * len * 0.9, (Math.random() - 0.5) * 0.7);
      p.v.set((atHit ? 1.2 + 3.2 * Math.random() : 0.5 + 1.6 * Math.random()) * k * dir, (atHit ? -0.2 : 0.25) + 0.7 * Math.random(), (Math.random() - 0.5) * 0.5);
      p.t = 0;
      p.life = 0.75 + 0.5 * Math.random();
      p.s0 = 0.26 + 0.18 * Math.random();
      p.s1 = (1.0 + 0.8 * Math.random()) * (0.7 + 0.5 * k);
      // Dust of the barrier's own material: under its lit tone. Glass gives a thin mist
      p.a = glassy ? 0.2 : 0.46;
      this._col.setHex(def.base).lerp(new THREE.Color(def.lit), 0.35 * Math.random()).multiply(this._sun).multiplyScalar(0.8);
      p.sp.material.color.copy(this._col);
      p.sp.material.rotation = Math.random() * 6.283;
      p.sp.visible = true;
    }
    // The warm pulse at the place of the hit: the stage's sun colour, over white for a part of a second
    this.pulse.position.set(hx, hy, 0.4);
    this.pulse.material.color.copy(this._warm).multiplyScalar(1.3 + 1.3 * k);
    this.pulse.material.rotation = Math.random() * 6.283;
    this.pulse.visible = true;
    this.pulseT = 0;
    this.pulseK = k;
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
    this.pulseT = -1;
    this.pulse.visible = false;
    LOOK_U.uLookShockAmp.value = 0;
  }

  update(dt) {
    if (this.pulseT >= 0) {
      this.pulseT += dt;
      const u = this.pulseT / PULSE_S;
      if (u >= 1) {
        this.pulseT = -1;
        this.pulse.visible = false;
      } else {
        // Fast up, then down: at its largest it is about 1.7 m across
        const s = (0.55 + 1.2 * Math.sqrt(u)) * (0.8 + 0.4 * this.pulseK);
        this.pulse.scale.set(s, s, 1);
        this.pulse.material.opacity = 0.85 * Math.min(1, u * 8) * (1 - u) * (1 - u);
      }
    }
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
