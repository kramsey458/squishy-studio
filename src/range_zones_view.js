/**
 * The places along his track, drawn (server/range_zones.py, client/src/range_zones.js): Rooftown,
 * Skip Lake, Thermal Canyon, Magnet Junkyard, Storm Front and Cloud Reef.
 *
 * - Each place stands at its true place, made in code from the server's own layout.
 * - Far off, each place is a silhouette on the horizon: it is drawn as if it stood far behind the
 *   lane (its own depth), so it shows long before he gets there. A place that he has not reached
 *   sends a beam of light up into the sky from its gate: "what is out there?"
 * - The first reach of a place is an event: the beam bursts into fireworks over the gate, rings
 *   of light go out from Boop and sparks trail from him, and the gate's flags go up.
 * - What acts on him shows: a bolt from the storm, a magnet that pulls and grabs, a crusher's
 *   slam, a clothesline that gives.
 *
 * No text and no number stands in the play space. The camera is never moved from here.
 */

import * as THREE from "../vendor/three/three.module.min.js";
import { SmashView } from "./smash_view.js";

const ZR = 2300; // the depth behind the lane where the far silhouettes are drawn (the far plane is 2,600 m)
const GROUND_EDGE = 2550; // the depth where the drawn ground ends (m)
// Each place's silhouette: its depth as if it stood that far behind the lane, its size there (m)
const BACK = Object.freeze({
  town: { zv: 2400, w: 520, h: 150 },
  lake: { zv: 3400, w: 900, h: 260 },
  canyon: { zv: 4800, w: 1900, h: 520 },
  junk: { zv: 6000, w: 1900, h: 620 },
  storm: { zv: 8200, w: 4600, h: 2300 },
  clouds: { zv: 11000, w: 8400, h: 3800 },
});
const HAZE = 0xd3e5ee;
// The sky over each place: its tint's strength at the top of the view (the storm is dark)
const SKY_K = Object.freeze({ town: 0.22, lake: 0.18, canyon: 0.3, junk: 0.28, storm: 0.78, clouds: 0.2 });
const SKY_EDGE_M = 300; // the tint comes in over this distance at a place's ends
const POOL = Object.freeze({ fx: 260, motes: 90, rain: 110, puffs: 150 });
const BOLT_Y = 245; // the storm's cloud floor (m)

function hash(i, s) {
  let x = (Math.imul(i | 0, 374761393) + Math.imul(s | 0, 668265263) + 1442695041) >>> 0;
  x = Math.imul(x ^ (x >>> 13), 1274126177) >>> 0;
  return ((x ^ (x >>> 16)) & 0xffffff) / 0x1000000;
}

const std = (color, rough = 0.75, extra = {}) => new THREE.MeshStandardMaterial({ color, roughness: rough, ...extra });
const basic = (color, extra = {}) => new THREE.MeshBasicMaterial({ color, ...extra });
const glowMat = (color, opacity = 0.5, map = null) =>
  new THREE.MeshBasicMaterial({ color, map, transparent: true, opacity, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide, fog: false });

function mix(a, b, k) {
  const ca = new THREE.Color(a);
  return ca.lerp(new THREE.Color(b), k).getHex();
}
const css = (hex) => `#${(hex >>> 0).toString(16).padStart(6, "0")}`;

function canvasTex(w, h, paint, repeat = false) {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  paint(c.getContext("2d"), w, h);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  if (repeat) t.wrapS = t.wrapT = THREE.RepeatWrapping;
  return t;
}

function softTex() {
  return canvasTex(64, 64, (g) => {
    const r = g.createRadialGradient(32, 32, 1, 32, 32, 31);
    r.addColorStop(0, "rgba(255,255,255,1)");
    r.addColorStop(0.5, "rgba(255,255,255,0.5)");
    r.addColorStop(1, "rgba(255,255,255,0)");
    g.fillStyle = r;
    g.fillRect(0, 0, 64, 64);
  });
}

function ringTex() {
  return canvasTex(128, 128, (g) => {
    const r = g.createRadialGradient(64, 64, 36, 64, 64, 62);
    r.addColorStop(0, "rgba(255,255,255,0)");
    r.addColorStop(0.55, "rgba(255,255,255,1)");
    r.addColorStop(1, "rgba(255,255,255,0)");
    g.fillStyle = r;
    g.fillRect(0, 0, 128, 128);
  });
}

/** A beam: bright at its foot, gone at its top, soft at its sides. */
function skyTex() {
  return canvasTex(8, 256, (g, w, h) => {
    const v = g.createLinearGradient(0, h, 0, 0);
    v.addColorStop(0, "rgba(255,255,255,0)");
    v.addColorStop(0.35, "rgba(255,255,255,0.55)");
    v.addColorStop(1, "rgba(255,255,255,1)");
    g.fillStyle = v;
    g.fillRect(0, 0, w, h);
  });
}

function beamTex() {
  return canvasTex(64, 256, (g, w, h) => {
    const v = g.createLinearGradient(0, h, 0, 0);
    v.addColorStop(0, "rgba(255,255,255,1)");
    v.addColorStop(0.25, "rgba(255,255,255,0.6)");
    v.addColorStop(1, "rgba(255,255,255,0)");
    g.fillStyle = v;
    g.fillRect(0, 0, w, h);
    g.globalCompositeOperation = "destination-in";
    const s = g.createLinearGradient(0, 0, w, 0);
    s.addColorStop(0, "rgba(0,0,0,0)");
    s.addColorStop(0.5, "rgba(0,0,0,1)");
    s.addColorStop(1, "rgba(0,0,0,0)");
    g.fillStyle = s;
    g.fillRect(0, 0, w, h);
  });
}

function windowTex(wall) {
  return canvasTex(64, 64, (g, w, h) => {
    g.fillStyle = css(wall);
    g.fillRect(0, 0, w, h);
    g.fillStyle = "rgba(0,0,0,0.06)";
    for (let y = 0; y < h; y += 8) g.fillRect(0, y, w, 1);
    g.fillStyle = "#3d5a73";
    g.fillRect(18, 16, 28, 30);
    g.fillStyle = "#a9d7f0";
    g.fillRect(20, 18, 11, 12);
    g.fillRect(33, 18, 11, 12);
    g.fillRect(20, 32, 11, 12);
    g.fillRect(33, 32, 11, 12);
    g.fillStyle = "#ffffff";
    g.fillRect(16, 46, 32, 3);
  }, true);
}

function strataTex() {
  return canvasTex(16, 128, (g, w, h) => {
    const cols = ["#c8572e", "#d9794a", "#b5482a", "#e39a62", "#c4603a", "#9e3f25", "#d98a56"];
    let y = 0;
    let i = 0;
    while (y < h) {
      const th = 6 + Math.floor(hash(i, 7) * 14);
      g.fillStyle = cols[i % cols.length];
      g.fillRect(0, y, w, th);
      y += th;
      i++;
    }
  }, true);
}

function waterTex() {
  return canvasTex(128, 128, (g, w, h) => {
    g.fillStyle = "#2f8fd6";
    g.fillRect(0, 0, w, h);
    g.strokeStyle = "rgba(255,255,255,0.22)";
    g.lineWidth = 2;
    for (let i = 0; i < 18; i++) {
      const x = hash(i, 3) * w;
      const y = hash(i, 4) * h;
      g.beginPath();
      g.moveTo(x, y);
      g.quadraticCurveTo(x + 8, y - 3, x + 16, y);
      g.stroke();
    }
  }, true);
}

function latticeTex() {
  return canvasTex(32, 32, (g, w, h) => {
    g.clearRect(0, 0, w, h);
    g.strokeStyle = "#f2b01e";
    g.lineWidth = 3;
    g.strokeRect(1, 1, w - 2, h - 2);
    g.beginPath();
    g.moveTo(0, 0);
    g.lineTo(w, h);
    g.moveTo(w, 0);
    g.lineTo(0, h);
    g.stroke();
  }, true);
}

/** A place's silhouette on the horizon, painted in its colours and hazed by its distance. */
function backTex(kind, look, haze) {
  const k = { town: 0.35, lake: 0.45, canyon: 0.6, junk: 0.6, storm: 0.35, clouds: 0.25 }[kind] ?? 0.5;
  const hz = (c) => css(mix(c, haze, k));
  return canvasTex(512, 256, (g, w, h) => {
    g.clearRect(0, 0, w, h);
    const base = h;
    if (kind === "town") {
      for (let i = 0; i < 22; i++) {
        const x = 20 + i * 21 + hash(i, 1) * 6;
        const hh = 40 + hash(i, 2) * 70 + (i % 5 === 2 ? 30 : 0);
        g.fillStyle = hz([0xe8a27a, 0xcfe3f0, 0xf2c6a0, 0xd9b8e6][i % 4]);
        g.fillRect(x, base - hh, 19, hh);
        g.fillStyle = hz([0xe2433a, 0x2f7fd6, 0x19b8a6, 0xf2b01e][i % 4]);
        g.beginPath();
        g.moveTo(x - 2, base - hh);
        g.lineTo(x + 9.5, base - hh - 14);
        g.lineTo(x + 21, base - hh);
        g.fill();
      }
      // The water tower
      g.fillStyle = hz(0x8a5a44);
      g.fillRect(240, base - 200, 4, 200);
      g.fillRect(268, base - 200, 4, 200);
      g.fillStyle = hz(0xe2433a);
      g.fillRect(226, base - 240, 60, 46);
      g.beginPath();
      g.moveTo(222, base - 240);
      g.lineTo(256, base - 256);
      g.lineTo(290, base - 240);
      g.fill();
    } else if (kind === "lake") {
      g.fillStyle = hz(0x2f8fd6);
      g.fillRect(0, base - 18, w, 18);
      g.fillStyle = hz(0xd9c79a);
      g.beginPath();
      g.ellipse(300, base - 18, 70, 16, 0, Math.PI, 0);
      g.fill();
      for (let i = 0; i < 8; i++) {
        g.fillStyle = i % 2 ? hz(0xffffff) : hz(0xe2433a);
        g.fillRect(292, base - 40 - i * 22, 16 - i * 0.6, 22);
      }
      g.fillStyle = hz(0xffd21f);
      g.fillRect(290, base - 222, 20, 16);
      g.fillStyle = hz(0x3d4652);
      g.beginPath();
      g.moveTo(286, base - 222);
      g.lineTo(300, base - 238);
      g.lineTo(314, base - 222);
      g.fill();
    } else if (kind === "canyon") {
      for (let i = 0; i < 9; i++) {
        const x = i * 58 + hash(i, 5) * 20 - 10;
        const ww = 40 + hash(i, 6) * 60;
        const hh = 70 + hash(i, 7) * 150;
        g.fillStyle = hz([0xc8572e, 0xd9794a, 0xb5482a][i % 3]);
        g.fillRect(x, base - hh, ww, hh);
        g.fillStyle = hz(0x9e3f25);
        g.fillRect(x, base - hh, ww, 6);
      }
      // The arch
      g.strokeStyle = hz(0xb5482a);
      g.lineWidth = 26;
      g.beginPath();
      g.arc(270, base, 90, Math.PI, 0);
      g.stroke();
    } else if (kind === "junk") {
      for (let i = 0; i < 10; i++) {
        const x = i * 52 + hash(i, 8) * 20;
        const ww = 50 + hash(i, 9) * 40;
        const hh = 30 + hash(i, 10) * 40;
        g.fillStyle = hz(0x7d6a58);
        g.beginPath();
        g.ellipse(x, base, ww, hh, 0, Math.PI, 0);
        g.fill();
      }
      for (const [x, hh] of [[90, 190], [250, 230], [410, 170]]) {
        g.fillStyle = hz(0xf2b01e);
        g.fillRect(x, base - hh, 8, hh);
        g.fillRect(x - 10, base - hh, 70, 7);
        g.strokeStyle = hz(0x3d4652);
        g.lineWidth = 2;
        g.beginPath();
        g.moveTo(x + 52, base - hh + 7);
        g.lineTo(x + 52, base - hh + 60);
        g.stroke();
        g.fillStyle = hz(0xe2433a);
        g.beginPath();
        g.arc(x + 52, base - hh + 70, 12, 0, Math.PI);
        g.fill();
      }
    } else if (kind === "storm") {
      const gr = g.createLinearGradient(0, 0, 0, h);
      gr.addColorStop(0, hz(0x2e3446));
      gr.addColorStop(0.75, hz(0x4a5368));
      gr.addColorStop(1, "rgba(74,83,104,0)");
      g.fillStyle = gr;
      for (let i = 0; i < 16; i++) {
        g.beginPath();
        g.ellipse(i * 34 + hash(i, 11) * 20, 40 + hash(i, 12) * 40, 50 + hash(i, 13) * 30, 40 + hash(i, 14) * 30, 0, 0, Math.PI * 2);
        g.fill();
      }
      g.fillRect(0, 0, w, 70);
      // Rain under it, and two bolts
      g.fillStyle = "rgba(90,100,125,0.35)";
      g.fillRect(0, 90, w, h - 90);
      g.strokeStyle = "rgba(230,220,255,0.85)";
      g.lineWidth = 3;
      for (const x0 of [150, 380]) {
        g.beginPath();
        g.moveTo(x0, 90);
        let x = x0;
        for (let y = 90; y < h; y += 24) {
          x += (hash(x0, y) - 0.5) * 26;
          g.lineTo(x, y);
        }
        g.stroke();
      }
    } else if (kind === "clouds") {
      for (let i = 0; i < 12; i++) {
        const x = i * 46 + hash(i, 15) * 20;
        const r = 30 + hash(i, 16) * 40;
        const y = 60 + hash(i, 17) * 120;
        g.fillStyle = hz(0xffffff);
        g.beginPath();
        g.arc(x, y, r, 0, Math.PI * 2);
        g.arc(x + r * 0.8, y + r * 0.2, r * 0.7, 0, Math.PI * 2);
        g.arc(x - r * 0.7, y + r * 0.3, r * 0.6, 0, Math.PI * 2);
        g.fill();
      }
      g.fillStyle = hz(0xf3f8ff);
      for (let i = 0; i < 6; i++) {
        const r = 62 - i * 7;
        const y = h - 40 - i * 34;
        g.beginPath();
        g.arc(256 + (hash(i, 18) - 0.5) * 30, y, r, 0, Math.PI * 2);
        g.arc(256 + r * 0.7, y + r * 0.35, r * 0.65, 0, Math.PI * 2);
        g.arc(256 - r * 0.7, y + r * 0.3, r * 0.6, 0, Math.PI * 2);
        g.fill();
      }
    }
    if (kind === "storm" || kind === "clouds") {
      // (soft sides: a wall of weather, not a box)
      const fade = g.createLinearGradient(0, 0, w, 0);
      fade.addColorStop(0, "rgba(0,0,0,0)");
      fade.addColorStop(0.18, "rgba(0,0,0,1)");
      fade.addColorStop(0.82, "rgba(0,0,0,1)");
      fade.addColorStop(1, "rgba(0,0,0,0)");
      g.globalCompositeOperation = "destination-in";
      g.fillStyle = fade;
      g.fillRect(0, 0, w, h);
      g.globalCompositeOperation = "source-over";
    }
  });
}

// ---------------------------------------------------------------------------------------------

export class RangeZonesView {
  /**
   * @param {any} view the Range's view (range_view.js)
   * @param {THREE.Group} parent the Far Field's group
   */
  constructor(view, parent) {
    this.view = view;
    this.group = new THREE.Group();
    this.group.name = "range-zones";
    parent.add(this.group);
    this.lay = null;
    this.rigX = 0;
    this.rigY = 0;
    this.t = 0;
    this.seen = new Set();
    this.spent = new Set();
    this._known = false; // a scene has given the places that he has
    this._celebrated = new Set();
    this._eventN = 0;
    this._lastD = null;
    this.zoneObj = new Map();
    this._soft = softTex();
    this._ring = ringTex();
    this._beam = beamTex();
    this._buildPools();
    this.debugInfo = { arrivals: [], acts: [] };
  }

  // ---- Data ----------------------------------------------------------------------------

  setLayout(lay, rigX, rigY) {
    if (lay === this.lay && rigX === this.rigX && rigY === this.rigY) return;
    this.rigX = rigX;
    this.rigY = rigY;
    this.group.position.set(rigX, rigY, 0);
    if (lay !== this.lay) {
      for (const o of this.zoneObj.values()) {
        this.group.remove(o.g);
        this.group.remove(o.back);
      }
      this.zoneObj.clear();
      if (this.smash) this.group.remove(this.smash.group);
      this.smash = null;
      this.lay = lay;
      if (lay) this._build();
    }
  }

  /** SCENE.range.machine.world: the places that he has, what acted (server/range_zones.py ZoneRun.scene). */
  setWorld(w) {
    if (!w) return;
    this._known = true;
    this.seen = new Set(Array.isArray(w.seen) ? w.seen : []);
    this.spent = new Set(Array.isArray(w.spent) ? w.spent : []);
    if (this.smash && w.smash) this.smash.setScene(w.smash); // the houses and set pieces that break (smash_view.js)
    const ev = w.event;
    const n = Number(w.n) || 0;
    if (ev && n > this._eventN) {
      this._eventN = n;
      this._act(ev);
    } else if (n < this._eventN) this._eventN = n;
  }

  // ---- Building ------------------------------------------------------------------------

  _build() {
    const lay = this.lay;
    // The houses and set pieces that break (server/range_smash.py): drawn whole until he comes near
    this.smash = lay.smash ? new SmashView(this.group, lay.smash, lay.boxes, this._soft) : null;
    const haze = this.view.look?.look?.haze?.color ?? this.view.look?.look?.sky?.horizon ?? HAZE;
    for (const z of lay.zones) {
      const g = new THREE.Group();
      g.name = `zone-${z.id}`;
      const fn = { town: this._town, lake: this._lake, canyon: this._canyon, junk: this._junk, storm: this._storm, clouds: this._clouds }[z.id];
      const o = { z, g, parts: {} };
      if (fn) fn.call(this, z, g, o.parts);
      this._gate(z, g, o.parts);
      // The silhouette on the horizon
      const B = BACK[z.id] || { zv: 4000, w: 1000, h: 400 };
      const back = new THREE.Group();
      const plane = new THREE.Mesh(
        new THREE.PlaneGeometry(1, 1).translate(0, 0.5, 0),
        new THREE.MeshBasicMaterial({ map: backTex(z.id, z.look, haze), transparent: true, depthWrite: false, fog: false })
      );
      plane.scale.set(B.w, B.h, 1);
      plane.renderOrder = -10 - B.zv / 1000; // (the farther silhouette first: a nearer one paints over it)
      back.add(plane);
      const bb = new THREE.Mesh(new THREE.PlaneGeometry(1, 1).translate(0, 0.5, 0), glowMat(z.look.beacon ?? 0xffffff, 0.5, this._beam));
      bb.scale.set(B.w * 0.03, B.h * 6, 1);
      bb.position.x = -0.5 * B.w + 0.02 * B.w;
      bb.renderOrder = plane.renderOrder + 0.01;
      back.add(bb);
      o.back = back;
      o.backBeam = bb;
      o.B = B;
      back.visible = false;
      g.visible = false;
      this.group.add(g, back);
      this.zoneObj.set(z.id, o);
    }
  }

  /** The gate at a place's start: an arch with flags, and the beam that calls him from far off. */
  _gate(z, g, parts) {
    const col = z.look.beacon ?? 0xffffff;
    const arch = new THREE.Mesh(new THREE.TorusGeometry(9, 0.55, 8, 40, Math.PI), std(col, 0.4, { emissive: col, emissiveIntensity: 0.25 }));
    arch.position.set(z.x0, 0, -5);
    g.add(arch);
    const flags = new THREE.Group();
    for (let i = 0; i < 7; i++) {
      const a = Math.PI * (0.12 + (0.76 * i) / 6);
      const f = new THREE.Mesh(new THREE.PlaneGeometry(1.6, 1.1).translate(0.8, 0, 0), basic([col, 0xffc233, 0xffffff, 0xff6b5c][i % 4], { side: THREE.DoubleSide }));
      f.position.set(z.x0 + Math.cos(a) * 9, Math.sin(a) * 9 + 1.6, -5);
      f.userData.ph = i * 0.9;
      const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.05, 1.8, 6), basic(0x57463b));
      pole.position.set(f.position.x, f.position.y - 0.4, -5);
      flags.add(f, pole);
    }
    flags.visible = false;
    g.add(flags);
    parts.flags = flags;
    const beam = new THREE.Mesh(new THREE.PlaneGeometry(1, 1).translate(0, 0.5, 0), glowMat(col, 0.55, this._beam));
    beam.scale.set(10, 1400, 1);
    beam.position.set(z.x0, 0, -6);
    g.add(beam);
    parts.beam = beam;
    const foot = new THREE.Sprite(new THREE.SpriteMaterial({ map: this._soft, color: col, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, fog: false }));
    foot.scale.set(18, 18, 1);
    foot.position.set(z.x0, 3, -5.5);
    g.add(foot);
    parts.foot = foot;
  }

  _town(z, g, parts) {
    const lay = this.lay;
    const tints = [0xf2c6a0, 0xe8a27a, 0xcfe3f0, 0xf4e3b5, 0xd9b8e6, 0xbfe3c6];
    const roofs = [0xe2433a, 0x2f7fd6, 0x19b8a6, 0xf2b01e, 0x8b5cf6, 0xf47a1c];
    const texes = tints.map((c) => windowTex(c));
    const D = 7;
    const houses = lay.boxes.filter((b) => b.zone === z.id && b.look === "house");
    for (const b of lay.smash ? [] : houses) {
      const w = b.x1 - b.x0;
      const H = b.top;
      const ti = (b.tint ?? 0) % tints.length;
      const tex = texes[ti].clone();
      tex.needsUpdate = true;
      tex.repeat.set(Math.max(1, Math.round(w / 3.4)), Math.max(1, Math.round(H / 3.2)));
      const body = new THREE.Mesh(new THREE.BoxGeometry(w, H, D), std(0xffffff, 0.85, { map: tex }));
      body.position.set(0.5 * (b.x0 + b.x1), H / 2, -D / 2 + 1);
      const roof = new THREE.Mesh(new THREE.BoxGeometry(w + 0.6, 0.32, D + 0.6), std(roofs[ti], 0.35, { metalness: 0.35 }));
      roof.position.set(body.position.x, H - 0.16, body.position.z);
      // A pitched gable behind the flat tin roof that he lands on: the skyline has its roofs
      const gable = new THREE.Mesh(new THREE.BoxGeometry(w, 3.2, 3.2), std(roofs[ti], 0.5));
      gable.rotation.x = Math.PI / 4;
      gable.position.set(body.position.x, H, -D + 2.2);
      g.add(body, roof, gable);
    }
    for (const c of lay.smash ? [] : lay.columns.filter((q) => q.zone === z.id && q.look === "smoke")) {
      const cx = 0.5 * (c.x0 + c.x1);
      const h = c.top - 34;
      const ch = new THREE.Mesh(new THREE.BoxGeometry(1.1, 2.6, 1.1), std(0xa0523a, 0.9));
      ch.position.set(cx, h + 1.1, -3);
      g.add(ch);
    }
    // Clotheslines: poles on the two roofs, the line, the washing
    parts.lines = new Map();
    for (const ln of lay.lines.filter((q) => q.zone === z.id)) {
      const lg = new THREE.Group();
      lg.position.set(ln.xa, ln.h, 0);
      const len = ln.xb - ln.xa;
      for (const x of [0, len]) {
        const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.08, 2.2, 6), std(0x8a5a44));
        pole.position.set(x, -1.0, -0.4);
        lg.add(pole);
      }
      const sag = new THREE.Group();
      const pts = [];
      for (let i = 0; i <= 16; i++) {
        const t = i / 16;
        pts.push(new THREE.Vector3(len * t, -0.45 * Math.sin(Math.PI * t), 0));
      }
      sag.add(new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 24, 0.05, 6), std(0xf4efe4)));
      const n = Math.max(2, Math.floor(len / 1.6));
      for (let i = 0; i < n; i++) {
        const t = (i + 0.5) / n;
        const cl = new THREE.Mesh(new THREE.PlaneGeometry(0.8, 0.95), std([0xff6b5c, 0x6bd2ff, 0xffc233, 0xb48cff, 0x5ee08a][i % 5], 0.8, { side: THREE.DoubleSide }));
        cl.position.set(len * t, -0.45 * Math.sin(Math.PI * t) - 0.5, 0.03);
        sag.add(cl);
      }
      lg.add(sag);
      g.add(lg);
      parts.lines.set(ln.id, { sag, t: 9 });
    }
    // Bunting from roof to roof: it goes up when he first comes
    const bunt = new THREE.Group();
    for (let i = 0; i + 1 < houses.length; i++) {
      const a = houses[i];
      const b = houses[i + 1];
      const y0 = a.top + 3.2;
      const y1 = b.top + 3.2;
      const n = 6;
      for (let k = 0; k < n; k++) {
        const t = (k + 0.5) / n;
        const tri = new THREE.Mesh(new THREE.ConeGeometry(0.35, 0.8, 3), basic([0xff6b5c, 0xffc233, 0x6bd2ff, 0x5ee08a][k % 4]));
        tri.rotation.x = Math.PI;
        tri.position.set(a.x1 - 1 + (b.x0 - a.x1 + 2) * t, y0 + (y1 - y0) * t - 0.8 * Math.sin(Math.PI * t), -3.4);
        bunt.add(tri);
      }
    }
    bunt.visible = false;
    g.add(bunt);
    parts.bunting = bunt;
    for (const p of lay.props.filter((q) => q.zone === z.id && q.kind === "water_tower")) {
      const t = new THREE.Group();
      for (const [dx, dz] of [[-4, -4], [4, -4], [-4, 4], [4, 4]]) {
        const leg = new THREE.Mesh(new THREE.CylinderGeometry(0.4, 0.5, p.h - 8, 8), std(0x8a5a44));
        leg.position.set(dx, (p.h - 8) / 2, dz);
        t.add(leg);
      }
      const tank = new THREE.Mesh(new THREE.CylinderGeometry(6.5, 6.5, 8, 24), std(0xe2433a, 0.5));
      tank.position.y = p.h - 4;
      const cap = new THREE.Mesh(new THREE.ConeGeometry(7, 3.4, 24), std(0xb33a30, 0.5));
      cap.position.y = p.h + 1.7;
      const band = new THREE.Mesh(new THREE.CylinderGeometry(6.6, 6.6, 1.4, 24), std(0xffffff, 0.5));
      band.position.y = p.h - 4;
      t.add(tank, cap, band);
      t.position.set(p.x, 0, p.z);
      g.add(t);
    }
  }

  _lake(z, g, parts) {
    const lay = this.lay;
    const len = z.x1 - z.x0;
    const wt = waterTex();
    wt.repeat.set(len / 24, 600 / 24);
    const water = new THREE.Mesh(
      new THREE.PlaneGeometry(len, 600).rotateX(-Math.PI / 2),
      std(0xffffff, 0.15, { map: wt, metalness: 0.1, transparent: true, opacity: 0.92 })
    );
    water.position.set(z.x0 + len / 2, 0.16, -5.6 - 300);
    g.add(water);
    parts.water = wt;
    for (const x of [z.x0 - 2, z.x1 + 2]) {
      const bank = new THREE.Mesh(new THREE.BoxGeometry(4.5, 0.4, 610), std(0xd9c79a, 0.95));
      bank.position.set(x, 0.1, -300);
      g.add(bank);
      for (let i = 0; i < 10; i++) {
        const reed = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.08, 2.2 + hash(i, x | 0) * 1.4, 5), std(0x5e8f3a));
        reed.position.set(x + (hash(i, 2) - 0.5) * 3, 1.2, -2.5 - hash(i, 3) * 14);
        reed.rotation.z = (hash(i, 4) - 0.5) * 0.4;
        g.add(reed);
      }
    }
    for (const b of lay.boxes.filter((q) => q.zone === z.id)) {
      const w = b.x1 - b.x0;
      const cx = 0.5 * (b.x0 + b.x1);
      if (b.look === "pier") {
        const deck = new THREE.Mesh(new THREE.BoxGeometry(w, 0.35, 4.5), std(0xa8743f, 0.8));
        deck.position.set(cx, b.top - 0.17, -0.6);
        g.add(deck);
        for (let x = b.x0 + 1; x < b.x1; x += 3.5) {
          for (const pz of [-2.6, 1.4]) {
            const post = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.18, b.top + 0.6, 8), std(0x7a5230));
            post.position.set(x, (b.top + 0.6) / 2 - 0.3, pz);
            g.add(post);
          }
        }
      } else if (b.look === "pad") {
        const pad = new THREE.Mesh(new THREE.CylinderGeometry(w / 2, w / 2, 0.16, 28, 1, false, 0.35, Math.PI * 2 - 0.7), std(0x2fae5a, 0.45));
        pad.position.set(cx, b.top - 0.08, 0);
        const fl = new THREE.Mesh(new THREE.SphereGeometry(0.32, 10, 8), std(0xff7fb0, 0.4));
        fl.scale.y = 0.7;
        fl.position.set(cx + 0.5, b.top + 0.15, -0.4);
        g.add(pad, fl);
      } else if (b.look === "island") {
        const mound = new THREE.Mesh(new THREE.SphereGeometry(1, 24, 10, 0, Math.PI * 2, 0, Math.PI / 2), std(0xe3cf98, 0.95));
        mound.scale.set(w / 2 + 2, b.top + 0.3, 14);
        mound.position.set(cx, 0, -6);
        g.add(mound);
        for (let i = 0; i < 3; i++) {
          const px = b.x0 + 8 + i * 16;
          const trunk = new THREE.Mesh(new THREE.CylinderGeometry(0.25, 0.4, 7, 6), std(0x8a5a44));
          trunk.position.set(px, b.top + 3.3, -6 - i * 2);
          trunk.rotation.z = 0.12 * (i - 1);
          const crown = new THREE.Mesh(new THREE.ConeGeometry(3, 1.4, 7), std(0x3e9a4a, 0.7));
          crown.position.set(px + 0.4 * (i - 1), b.top + 7, -6 - i * 2);
          g.add(trunk, crown);
        }
      }
    }
    for (const p of lay.props.filter((q) => q.zone === z.id && q.kind === "lighthouse")) {
      const t = new THREE.Group();
      for (let i = 0; i < 6; i++) {
        const r0 = 2.6 - i * 0.22;
        const seg = new THREE.Mesh(new THREE.CylinderGeometry(r0 - 0.22, r0, p.h / 6, 18), std(i % 2 ? 0xffffff : 0xe2433a, 0.55));
        seg.position.y = 2.6 + (i + 0.5) * (p.h / 6);
        t.add(seg);
      }
      const lamp = new THREE.Mesh(new THREE.CylinderGeometry(1.3, 1.3, 2.2, 14), basic(0xffe58a));
      lamp.position.y = p.h + 3.7;
      const hat = new THREE.Mesh(new THREE.ConeGeometry(1.8, 1.6, 14), std(0x3d4652));
      hat.position.y = p.h + 5.6;
      const beam = new THREE.Mesh(new THREE.ConeGeometry(9, 70, 20, 1, true).translate(0, -35, 0).rotateZ(Math.PI / 2), glowMat(0xffe58a, 0.16));
      beam.position.y = p.h + 3.7;
      t.add(lamp, hat, beam);
      t.position.set(p.x, 0, p.z);
      g.add(t);
      parts.lightBeam = beam;
    }
    parts.geysers = lay.columns.filter((q) => q.zone === z.id && q.look === "geyser").map((c) => {
      const col = new THREE.Mesh(new THREE.CylinderGeometry(1.2, 2.2, 1, 14, 1, true).translate(0, 0.5, 0), std(0xeaf7ff, 0.2, { transparent: true, opacity: 0.55, depthWrite: false, side: THREE.DoubleSide }));
      col.position.set(0.5 * (c.x0 + c.x1), 0, -0.5);
      g.add(col);
      return { col, top: c.top };
    });
  }

  _canyon(z, g) {
    const lay = this.lay;
    const st = strataTex();
    for (const b of lay.boxes.filter((q) => q.zone === z.id && q.look === "mesa")) {
      const w = b.x1 - b.x0;
      const tex = st.clone();
      tex.needsUpdate = true;
      tex.repeat.set(Math.max(1, w / 12), b.top / 40);
      const m = new THREE.Mesh(new THREE.BoxGeometry(w, b.top, 26), std(0xffffff, 0.95, { map: tex }));
      m.position.set(0.5 * (b.x0 + b.x1), b.top / 2, -10);
      const cap = new THREE.Mesh(new THREE.BoxGeometry(w + 0.4, 0.6, 26.4), std(0x9e3f25, 0.95));
      cap.position.set(m.position.x, b.top - 0.3, -10);
      g.add(m, cap);
    }
    // More mesas behind the lane: the canyon is deep
    for (let i = 0; i < 18; i++) {
      const x = z.x0 + (i + hash(i, 41)) * ((z.x1 - z.x0) / 18);
      const w = 40 + 70 * hash(i, 42);
      const h = 40 + 110 * hash(i, 43);
      const zz = -70 - 200 * hash(i, 44);
      const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, 40), std(mix(0xc8572e, HAZE, 0.25 + 0.3 * hash(i, 45)), 0.95));
      m.position.set(x, h / 2, zz);
      g.add(m);
    }
    for (const c of lay.columns.filter((q) => q.zone === z.id)) {
      const hot = new THREE.Mesh(new THREE.PlaneGeometry(1, 1).translate(0, 0.5, 0), glowMat(0xff9a4a, 0.13, this._beam));
      hot.scale.set(c.x1 - c.x0, c.top, 1);
      hot.position.set(0.5 * (c.x0 + c.x1), 0, -1.5);
      g.add(hot);
    }
    for (const p of lay.props.filter((q) => q.zone === z.id && q.kind === "arch")) {
      const arch = new THREE.Mesh(new THREE.TorusGeometry(p.h * 0.55, p.h * 0.14, 10, 30, Math.PI), std(0xb5482a, 0.95));
      arch.position.set(p.x, 0, p.z);
      g.add(arch);
    }
  }

  _junk(z, g, parts) {
    const lay = this.lay;
    const cars = [0xe2433a, 0x2f7fd6, 0xf2b01e, 0x19b8a6, 0xffffff, 0x8b5cf6];
    for (const b of lay.boxes.filter((q) => q.zone === z.id)) {
      const w = b.x1 - b.x0;
      const cx = 0.5 * (b.x0 + b.x1);
      if (b.look === "heap") {
        const heap = new THREE.Mesh(new THREE.SphereGeometry(1, 18, 9, 0, Math.PI * 2, 0, Math.PI / 2), std(0x7d6a58, 1));
        heap.scale.set(w / 2 + 1, b.top, 6);
        heap.position.set(cx, 0, -1);
        g.add(heap);
        for (let i = 0; i < 4; i++) {
          const car = new THREE.Mesh(new THREE.BoxGeometry(3.6, 1.4, 1.8), std(cars[(i + (b.id | 0)) % cars.length], 0.6, { metalness: 0.3 }));
          const t = (i + 0.5) / 4;
          const x = b.x0 + w * t;
          const yy = b.top * Math.sqrt(Math.max(0, 1 - (2 * t - 1) ** 2)) - 0.4;
          car.position.set(x, yy, -1.5 + (hash(i, b.id) - 0.5) * 3);
          car.rotation.z = (hash(i, 51) - 0.5) * 0.9;
          car.rotation.y = (hash(i, 52) - 0.5) * 0.8;
          g.add(car);
        }
      } else if (b.look === "tyres") {
        for (let i = 0; i < 3; i++) {
          const ty = new THREE.Mesh(new THREE.TorusGeometry(1.5, 0.55, 10, 22).rotateX(Math.PI / 2), std(0x23272e, 0.8));
          ty.position.set(cx, 0.6 + i * 1.15, 0);
          g.add(ty);
        }
      }
    }
    parts.crushers = new Map();
    for (const c of lay.crushers.filter((q) => q.zone === z.id)) {
      const cg = new THREE.Group();
      cg.position.set(c.x, 0, 0);
      for (const pz of [-3.4, 2.8]) {
        for (const dx of [-2.8, 2.8]) {
          const post = new THREE.Mesh(new THREE.BoxGeometry(0.5, c.top + 1.5, 0.5), std(0xf2b01e, 0.5, { metalness: 0.3 }));
          post.position.set(dx, (c.top + 1.5) / 2, pz);
          cg.add(post);
        }
      }
      const beam = new THREE.Mesh(new THREE.BoxGeometry(6.2, 0.8, 6.6), std(0x3d4652, 0.5, { metalness: 0.5 }));
      beam.position.set(0, c.top + 1.5, -0.3);
      const plate = new THREE.Mesh(new THREE.BoxGeometry(5.2, 0.7, 6.0), std(0x8d96a3, 0.4, { metalness: 0.6 }));
      plate.position.set(0, c.top, -0.3);
      cg.add(beam, plate);
      g.add(cg);
      parts.crushers.set(c.id, { plate, top: c.top, t: 9 });
    }
    parts.magnets = new Map();
    const lat = latticeTex();
    for (const m of lay.magnets.filter((q) => q.zone === z.id)) {
      const tower = new THREE.Mesh(new THREE.BoxGeometry(1.4, m.h + 10, 1.4), new THREE.MeshStandardMaterial({ map: lat.clone(), transparent: true, alphaTest: 0.3, side: THREE.DoubleSide }));
      tower.material.map.needsUpdate = true;
      tower.material.map.repeat.set(1, (m.h + 10) / 1.4);
      tower.position.set(m.x - 9, (m.h + 10) / 2, -6);
      const arm = new THREE.Mesh(new THREE.BoxGeometry(13, 0.9, 0.9), std(0xf2b01e, 0.5));
      arm.position.set(m.x - 3, m.h + 9.5, -6);
      const cable = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.06, 7.2, 5), std(0x23272e));
      cable.position.set(m.x, m.h + 5.6, -3);
      cable.rotation.x = 0.45;
      const mag = new THREE.Group();
      mag.add(new THREE.Mesh(new THREE.TorusGeometry(1.4, 0.55, 10, 22, Math.PI), std(0xe2433a, 0.4, { metalness: 0.2 })));
      for (const dx of [-1.4, 1.4]) {
        const tip = new THREE.Mesh(new THREE.BoxGeometry(1.1, 0.7, 1.1), std(0xd7dde6, 0.3, { metalness: 0.7 }));
        tip.position.set(dx, -0.25, 0);
        mag.add(tip);
      }
      mag.position.set(m.x, m.h + 1.6, 0);
      const glow = new THREE.Sprite(new THREE.SpriteMaterial({ map: this._soft, color: 0xff6b5c, transparent: true, opacity: 0, depthWrite: false, blending: THREE.AdditiveBlending, fog: false }));
      glow.position.set(m.x, m.h, 0.5);
      glow.scale.set(6, 6, 1);
      g.add(tower, arm, cable, mag, glow);
      parts.magnets.set(m.id, { m, mag, glow, grab: 9 });
    }
  }

  _storm(z, g, parts) {
    const lay = this.lay;
    const len = z.x1 - z.x0;
    const dark = new THREE.Mesh(new THREE.PlaneGeometry(len, 500).rotateX(-Math.PI / 2), basic(0x2d3a33, { transparent: true, opacity: 0.38, depthWrite: false }));
    dark.position.set(z.x0 + len / 2, 0.04, -255);
    g.add(dark);
    const puffMat = new THREE.SpriteMaterial({ map: this._soft, color: 0x4a5368, transparent: true, opacity: 0.85, depthWrite: false, fog: false });
    for (let i = 0; i < 120; i++) {
      const sp = new THREE.Sprite(puffMat);
      const s = 70 + 90 * hash(i, 61);
      sp.position.set(z.x0 + hash(i, 62) * len, BOLT_Y + 10 + 50 * hash(i, 63), -20 - 220 * hash(i, 64));
      sp.scale.set(s * 1.6, s * 0.7, 1);
      g.add(sp);
    }
    for (const r of lay.rods.filter((q) => q.zone === z.id)) {
      const rod = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.26, r.top, 8), std(0xc98a4b, 0.35, { metalness: 0.8 }));
      rod.position.set(r.x, r.top / 2, -1.5);
      const ball = new THREE.Mesh(new THREE.SphereGeometry(0.7, 14, 10), std(0xd9a05b, 0.25, { metalness: 0.9 }));
      ball.position.set(r.x, r.top + 0.4, -1.5);
      const base = new THREE.Mesh(new THREE.CylinderGeometry(1.2, 1.6, 1, 10), std(0x3d4652));
      base.position.set(r.x, 0.5, -1.5);
      const halo = new THREE.Sprite(new THREE.SpriteMaterial({ map: this._soft, color: 0xb48cff, transparent: true, opacity: 0.5, depthWrite: false, blending: THREE.AdditiveBlending, fog: false }));
      halo.position.set(r.x, r.top + 0.4, -1.2);
      halo.scale.set(6, 6, 1);
      g.add(rod, ball, base, halo);
    }
    parts.flicker = new THREE.Sprite(new THREE.SpriteMaterial({ map: this._soft, color: 0xd8d0ff, transparent: true, opacity: 0, depthWrite: false, blending: THREE.AdditiveBlending, fog: false }));
    parts.flicker.scale.set(260, 120, 1);
    g.add(parts.flicker);
  }

  _clouds(z, g) {
    const lay = this.lay;
    const list = lay.clouds.filter((q) => q.zone === z.id);
    let n = 0;
    for (const c of list) n += 4 + Math.ceil((c.x1 - c.x0) / 9);
    const mesh = new THREE.InstancedMesh(new THREE.SphereGeometry(1, 14, 10), std(0xffffff, 0.95, { emissive: 0xaab8c8, emissiveIntensity: 0.45 }), n);
    const m4 = new THREE.Matrix4();
    const q = new THREE.Quaternion();
    const s = new THREE.Vector3();
    const p = new THREE.Vector3();
    let k = 0;
    for (const c of list) {
      const len = c.x1 - c.x0;
      const cnt = 4 + Math.ceil(len / 9);
      for (let i = 0; i < cnt && k < n; i++) {
        const t = (i + hash(i, c.id)) / cnt;
        const r = 5 + 6 * hash(i, c.id + 7);
        const edge = Math.min(1, Math.min(t, 1 - t) * 6);
        p.set(c.x0 + len * t, c.top - 0.7 * r * (1.1 - 0.3 * edge), -2 - 10 * hash(i, c.id + 9));
        s.set(r * 1.3, r * (0.55 + 0.25 * edge), r);
        m4.compose(p, q, s);
        mesh.setMatrixAt(k++, m4);
      }
    }
    mesh.count = k;
    mesh.instanceMatrix.needsUpdate = true;
    mesh.frustumCulled = false;
    g.add(mesh);
    for (const c of lay.columns.filter((q2) => q2.zone === z.id)) {
      const lift = new THREE.Mesh(new THREE.PlaneGeometry(1, 1).translate(0, 0.5, 0), glowMat(0xffffff, 0.07, this._beam));
      lift.scale.set(c.x1 - c.x0, c.top, 1);
      lift.position.set(0.5 * (c.x0 + c.x1), 0, -3);
      g.add(lift);
    }
  }

  // ---- Effects -----------------------------------------------------------------------------

  _buildPools() {
    const fxg = new THREE.Group();
    fxg.name = "zone-fx";
    this.group.add(fxg);
    this.sky = new THREE.Mesh(
      new THREE.PlaneGeometry(1, 1).translate(0, 0.5, 0),
      new THREE.MeshBasicMaterial({ map: skyTex(), color: 0xffffff, transparent: true, opacity: 0, depthWrite: false, fog: false })
    );
    this.sky.renderOrder = -40;
    this.sky.visible = false;
    this.group.add(this.sky);
    this.fx = [];
    for (let i = 0; i < POOL.fx; i++) {
      const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: this._soft, transparent: true, depthWrite: false, depthTest: false, blending: THREE.AdditiveBlending, fog: false }));
      sp.visible = false;
      sp.renderOrder = 5;
      fxg.add(sp);
      this.fx.push({ sp, life: 0, t: 0, vx: 0, vy: 0, g: 0, s0: 1, s1: 1, follow: false, ox: 0, oy: 0 });
    }
    this._fxI = 0;
    this.rings = [];
    for (let i = 0; i < 6; i++) {
      const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: this._ring, color: 0xffd76a, transparent: true, depthWrite: false, depthTest: false, blending: THREE.AdditiveBlending, fog: false }));
      sp.visible = false;
      sp.renderOrder = 6;
      fxg.add(sp);
      this.rings.push({ sp, t: 0, life: 0, delay: 0, follow: true, x: 0, y: 0, size: 1 });
    }
    this.motes = [];
    const moteMat = new THREE.SpriteMaterial({ map: this._soft, color: 0xffffff, transparent: true, opacity: 0.5, depthWrite: false, fog: false });
    for (let i = 0; i < POOL.motes; i++) {
      const sp = new THREE.Sprite(moteMat.clone());
      sp.visible = false;
      fxg.add(sp);
      this.motes.push(sp);
    }
    this.rain = [];
    const rainMat = new THREE.MeshBasicMaterial({ color: 0xb8c4dc, transparent: true, opacity: 0.38, depthWrite: false, fog: false });
    const rainGeo = new THREE.PlaneGeometry(0.06, 1);
    for (let i = 0; i < POOL.rain; i++) {
      const m = new THREE.Mesh(rainGeo, rainMat);
      m.visible = false;
      m.rotation.z = -0.35;
      fxg.add(m);
      this.rain.push(m);
    }
    // The bolt: a ribbon of light from the cloud floor down to him
    this.bolt = new THREE.Mesh(new THREE.BufferGeometry(), glowMat(0xf2ecff, 1));
    this.bolt.frustumCulled = false;
    this.bolt.visible = false;
    this.bolt.renderOrder = 7;
    fxg.add(this.bolt);
    this._boltT = 9;
    this.fieldRings = [0, 1, 2].map(() => {
      const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: this._ring, color: 0xff6b5c, transparent: true, opacity: 0, depthWrite: false, blending: THREE.AdditiveBlending, fog: false }));
      sp.visible = false;
      fxg.add(sp);
      return sp;
    });
  }

  _spark(x, y, o) {
    const p = this.fx[this._fxI++ % this.fx.length];
    p.sp.visible = true;
    p.sp.material.color.setHex(o.color ?? 0xffffff);
    p.sp.material.opacity = 1;
    p.sp.position.set(x, y, o.z ?? 1);
    p.t = 0;
    p.life = o.life ?? 1;
    p.vx = o.vx ?? 0;
    p.vy = o.vy ?? 0;
    p.g = o.g ?? 0;
    p.s0 = o.s0 ?? 1;
    p.s1 = o.s1 ?? 0.2;
    p.follow = Boolean(o.follow);
    p.ox = o.ox ?? 0;
    p.oy = o.oy ?? 0;
    p.delay = o.delay ?? 0;
    if (p.delay > 0) p.sp.visible = false;
  }

  /** The first reach of a place: fireworks over its gate, rings and sparks from Boop. */
  _celebrate(z, d, h, fw) {
    if (this._celebrated.has(z.id)) return;
    this._celebrated.add(z.id);
    this.debugInfo.arrivals.push({ id: z.id, d: Math.round(d), t: Math.round(this.t * 10) / 10 });
    const o = this.zoneObj.get(z.id);
    if (o) {
      o.burstT = 0; // the beam goes up in a flash and is gone
      o.parts.flags.visible = true;
      if (o.parts.bunting) o.parts.bunting.visible = true;
    }
    const col = z.look.beacon ?? 0xffffff;
    const cols = [col, 0xffd76a, 0xffffff, 0xff7fb0];
    const sc = Math.max(1, fw / 40); // the fireworks read at any zoom
    for (let b = 0; b < 7; b++) {
      const bx = z.x0 + (b - 3) * 7 * sc;
      const by = (14 + 10 * hash(b, 71)) * sc + Math.max(0, h * 0.4);
      for (let i = 0; i < 26; i++) {
        const a = (i / 26) * Math.PI * 2 + hash(b, i);
        const sp = (9 + 6 * hash(i, b + 3)) * sc;
        this._spark(bx, by, { color: cols[(b + i) % 4], vx: Math.cos(a) * sp, vy: Math.sin(a) * sp, g: 5 * sc, life: 1.5, s0: 1.4 * sc, s1: 0.3 * sc, delay: 0.18 * b, z: -4 });
      }
    }
    for (let i = 0; i < 4; i++) {
      const r = this.rings[i];
      r.t = 0;
      r.delay = 0.22 * i;
      r.life = 1.0;
      r.size = fw * 0.16;
      r.sp.material.color.setHex(i % 2 ? col : 0xffd76a);
    }
    this._sparkleT = 2.8; // sparks trail from him
    this._sparkleCol = cols;
  }

  /** What acted on him (server/range_zones.py ZoneRun._note): its picture. */
  _act(ev) {
    this.debugInfo.acts.push({ kind: ev.kind, id: ev.id, t: Math.round(this.t * 10) / 10 });
    if (ev.kind === "reach") {
      const z = this.lay?.byId(ev.zone);
      if (z) this._celebrate(z, ev.x, ev.h, this._fw || 40);
      return;
    }
    if (ev.kind === "bolt") {
      this._boltAt = [Number(ev.x), Number(ev.h)];
      this._boltT = 0;
      this._makeBolt(this._boltAt[0], this._boltAt[1]);
      const sc = Math.max(1, (this._fw || 40) / 40);
      for (let i = 0; i < 24; i++) {
        const a = (i / 24) * Math.PI * 2;
        this._spark(0, 0, { color: i % 2 ? 0xd8c8ff : 0xffffff, vx: Math.cos(a) * 10 * sc, vy: Math.sin(a) * 10 * sc, life: 0.6, s0: 1.2 * sc, s1: 0.2, follow: true });
      }
      return;
    }
    const o = (key) => [...this.zoneObj.values()].map((q) => q.parts[key]).filter(Boolean);
    if (ev.kind === "grab") {
      for (const mm of o("magnets")) {
        const it = mm.get(ev.id);
        if (it) {
          it.grab = 0;
          for (let i = 0; i < 16; i++) {
            const a = Math.PI + (i / 15) * Math.PI;
            this._spark(it.m.x, it.m.h, { color: 0xffd76a, vx: Math.cos(a) * 7, vy: Math.sin(a) * 7, g: 9, life: 0.7, s0: 0.7, s1: 0.1 });
          }
        }
      }
    } else if (ev.kind === "crush") {
      for (const cm of o("crushers")) {
        const it = cm.get(ev.id);
        if (it) {
          it.t = 0;
          for (let i = 0; i < 14; i++) {
            const a = (i / 13) * Math.PI;
            this._spark(ev.x, 0.6, { color: 0xc8b9a2, vx: Math.cos(a) * 8, vy: Math.sin(a) * 3, life: 0.9, s0: 2.2, s1: 3.5 });
          }
        }
      }
    } else if (ev.kind === "line") {
      for (const lm of o("lines")) {
        const it = lm.get(ev.id);
        if (it) it.t = 0;
      }
    }
  }

  _makeBolt(x, h) {
    const pts = [];
    const n = 14;
    let px = x + 20 * (hash(this._eventN, 1) - 0.5);
    for (let i = 0; i <= n; i++) {
      const t = i / n;
      const y = BOLT_Y + (h - BOLT_Y) * t;
      const jx = i === n ? x : px + (hash(this._eventN + i, 2) - 0.5) * 14 * (1 - t * 0.6);
      pts.push([jx, y]);
      px = jx;
    }
    const w = Math.max(0.5, (this._fw || 40) * 0.006);
    const pos = [];
    for (let i = 0; i < n; i++) {
      const [ax, ay] = pts[i];
      const [bx, by] = pts[i + 1];
      pos.push(ax - w, ay, 0.8, ax + w, ay, 0.8, bx + w, by, 0.8, ax - w, ay, 0.8, bx + w, by, 0.8, bx - w, by, 0.8);
    }
    this.bolt.geometry.dispose();
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    this.bolt.geometry = geo;
    this.bolt.visible = true;
  }

  // ---- Each frame --------------------------------------------------------------------------

  /**
   * @param {number} dt
   * @param {{frame: any, com: number[] | null, inFlight: boolean}} st the Far Field view's state
   * @param {number} camD the camera's distance to the lane (m)
   */
  update(dt, st, camD) {
    const lay = this.lay;
    if (!lay) return;
    this.t += dt;
    if (this.smash) {
      this.smash.sound = this.view.wreck?.sound || null;
      this.smash.update(dt);
    }
    const f = st.frame;
    const cx = f.cx - this.rigX;
    const cy = f.cy - this.rigY;
    this._fw = f.w;
    const a = cx - 0.5 * f.w - 40;
    const b = cx + 0.5 * f.w + 40;
    const com = st.com;
    const d = com ? com[0] - this.rigX : null;
    const h = com ? com[1] - this.rigY : 0;

    // The first reach, at once on the page (the server's scene says it too, a moment later)
    if (st.inFlight && d !== null && this._lastD !== null && this._known) {
      for (const z of lay.zones) {
        if (this._lastD < z.x0 && d >= z.x0 && !this.seen.has(z.id)) this._celebrate(z, d, h, f.w);
      }
    }
    this._lastD = st.inFlight ? d : null;

    for (const o of this.zoneObj.values()) {
      const z = o.z;
      const near = z.x1 + 400 > a && z.x0 - 400 < b;
      o.g.visible = near;
      const has = this.seen.has(z.id) || this._celebrated.has(z.id);
      // The silhouette on the horizon: drawn at ZR as if it stood at its own depth
      const s = (camD + ZR) / (camD + o.B.zv);
      const xc = 0.5 * (z.x0 + z.x1);
      const bx = cx + (xc - cx) * s;
      const half = 0.5 * o.B.w * s;
      const halfView = 0.5 * f.w * (1 + ZR / Math.max(1, camD));
      const showBack = Math.abs(bx - cx) < halfView + half && !(near && z.x0 - 300 < b && z.x1 + 300 > a);
      o.back.visible = showBack;
      if (showBack) {
        // (its foot on the ground's far edge: the ground ends at the camera's far plane, about 2,600 m back)
        const sf = (camD + ZR) / (camD + Math.min(o.B.zv, GROUND_EDGE));
        o.back.position.set(bx, cy + (0 - cy) * sf, -ZR);
        o.back.scale.setScalar(s);
        o.backBeam.visible = !has;
        o.backBeam.material.opacity = 0.35 + 0.15 * Math.sin(this.t * 1.7);
      }
      const p = o.parts;
      // The gate's beam: it calls him until he has been there
      if (o.burstT !== undefined && o.burstT < 2) {
        o.burstT += dt;
        const k = Math.min(1, o.burstT / 1.4);
        p.beam.visible = true;
        p.beam.material.opacity = 0.9 * (1 - k);
        p.beam.scale.x = 10 + 40 * k;
        p.foot.material.opacity = 1 - k;
        p.foot.scale.setScalar(18 + 60 * k);
      } else {
        p.beam.visible = near && !has;
        p.foot.visible = near && !has;
        if (!has) {
          p.beam.material.opacity = 0.42 + 0.14 * Math.sin(this.t * 2.1);
          p.beam.scale.x = 8 + 0.04 * f.w;
          p.foot.material.opacity = 0.8;
          p.foot.scale.setScalar(14 + 0.1 * f.w);
        }
      }
      p.flags.visible = has;
      if (p.bunting) p.bunting.visible = has;
      if (!near) continue;
      if (has) for (const fl of p.flags.children) if (fl.userData.ph !== undefined) fl.rotation.y = 0.35 * Math.sin(this.t * 3 + fl.userData.ph);
      if (p.water) p.water.offset.x = (this.t * 0.02) % 1;
      if (p.lightBeam) {
        p.lightBeam.visible = has;
        p.lightBeam.rotation.y = this.t * 0.8;
      }
      for (const gy of p.geysers || []) {
        const k = 0.5 + 0.5 * Math.sin(this.t * 1.3);
        gy.col.scale.set(1 + 0.2 * k, gy.top * (0.75 + 0.25 * k), 1 + 0.2 * k);
      }
      if (p.lines) {
        for (const it of p.lines.values()) {
          it.t += dt;
          it.sag.scale.y = 1 + 3.0 * Math.exp(-4 * it.t) * Math.cos(14 * it.t);
        }
      }
      if (p.crushers) {
        for (const it of p.crushers.values()) {
          it.t += dt;
          const slam = it.t < 0.12 ? it.t / 0.12 : Math.max(0, 1 - (it.t - 0.12) / 1.2);
          it.plate.position.y = it.top - (it.top - 1.4) * slam;
        }
      }
      if (p.magnets) {
        for (const it of p.magnets.values()) {
          it.grab += dt;
          const spent = this.spent.has(it.m.id);
          let pull = 0;
          if (com && !spent && st.inFlight) {
            const dist = Math.hypot(it.m.x - d, it.m.h - h);
            if (dist < it.m.reach) pull = 1 - dist / it.m.reach;
          }
          it.glow.material.opacity = Math.max(pull * 0.9, it.grab < 0.6 ? 1 - it.grab / 0.6 : 0, spent ? 0 : 0.15 + 0.1 * Math.sin(this.t * 3));
          it.glow.scale.setScalar(5 + 8 * pull);
          if (pull > 0) this._pull = { x: it.m.x, h: it.m.h, k: pull };
        }
      }
      if (p.flicker) {
        // Far lightning in the clouds: soft, slow, never a flash of the screen
        const ph = (this.t * 0.37) % 1;
        const on = ph < 0.08 ? Math.sin((ph / 0.08) * Math.PI) : 0;
        p.flicker.position.set(cx + (hash(Math.floor(this.t * 0.37), 81) - 0.3) * f.w * 1.5, BOLT_Y + 20, -160);
        p.flicker.material.opacity = 0.35 * on;
      }
    }

    this._placeSky(cx, cy, f, camD);

    // The magnet's pull: rings between him and the magnet
    const pl = this._pull;
    this._pull = null;
    for (let i = 0; i < this.fieldRings.length; i++) {
      const r = this.fieldRings[i];
      if (!pl || !com) {
        r.visible = false;
        continue;
      }
      const k = (this.t * 1.6 + i / 3) % 1;
      r.visible = true;
      r.position.set(pl.x + (d - pl.x) * k, pl.h + (h - pl.h) * k, 0.6);
      const s = (2 + 3 * (1 - k)) * Math.max(1, f.w / 60);
      r.scale.set(s, s, 1);
      r.material.opacity = 0.7 * pl.k * Math.sin(k * Math.PI);
    }

    this._motes(dt, a, b, cx, f);
    this._rain(dt, a, b, cx, cy, f);

    // The bolt: a short flicker, then gone
    if (this._boltT < 1) {
      this._boltT += dt;
      const k = this._boltT;
      this.bolt.visible = k < 0.45;
      this.bolt.material.opacity = k < 0.45 ? (0.6 + 0.4 * Math.cos(k * 40)) * (1 - k / 0.45) : 0;
    } else this.bolt.visible = false;

    // Rings from Boop and the trail of sparks
    for (const r of this.rings) {
      if (r.life <= 0) continue;
      if (r.delay > 0) {
        r.delay -= dt;
        r.sp.visible = false;
        continue;
      }
      r.t += dt;
      const k = r.t / r.life;
      if (k >= 1 || !com) {
        r.life = 0;
        r.sp.visible = false;
        continue;
      }
      r.sp.visible = true;
      r.sp.position.set(d, h, 1.2);
      const s = r.size * (0.15 + 0.85 * Math.sqrt(k));
      r.sp.scale.set(s, s, 1);
      r.sp.material.opacity = 0.95 * (1 - k);
    }
    if (this._sparkleT > 0 && com) {
      this._sparkleT -= dt;
      const sc = Math.max(1, f.w / 40);
      for (let i = 0; i < 3; i++) {
        const a2 = hash(Math.floor(this.t * 60) + i, 91) * Math.PI * 2;
        this._spark(d + Math.cos(a2) * 0.8 * sc, h + Math.sin(a2) * 0.8 * sc, {
          color: this._sparkleCol[i % this._sparkleCol.length], vx: Math.cos(a2) * 2 * sc, vy: Math.sin(a2) * 2 * sc + 1, life: 0.9, s0: 0.9 * sc, s1: 0.1,
        });
      }
    }
    for (const p of this.fx) {
      if (p.life <= 0) continue;
      if (p.delay > 0) {
        p.delay -= dt;
        continue;
      }
      p.t += dt;
      const k = p.t / p.life;
      if (k >= 1) {
        p.life = 0;
        p.sp.visible = false;
        continue;
      }
      p.sp.visible = true;
      if (p.follow && com) {
        p.ox += p.vx * dt;
        p.oy += p.vy * dt;
        p.sp.position.set(d + p.ox, h + p.oy, 1);
      } else {
        p.vy -= p.g * dt;
        p.sp.position.x += p.vx * dt;
        p.sp.position.y += p.vy * dt;
      }
      const s = p.s0 + (p.s1 - p.s0) * k;
      p.sp.scale.set(s, s, 1);
      p.sp.material.opacity = 1 - k * k;
    }
  }

  /** The sky over the place under the view: a tint behind everything, strongest at the top. */
  _placeSky(cx, cy, f, camD) {
    let k = 0;
    let col = null;
    for (const z of this.lay.zones) {
      const kz = (SKY_K[z.id] ?? 0.2) * Math.max(0, Math.min(1, (cx - z.x0 + SKY_EDGE_M) / SKY_EDGE_M, (z.x1 + SKY_EDGE_M - cx) / SKY_EDGE_M));
      if (kz > k) {
        k = kz;
        col = z.look.sky ?? 0xffffff;
      }
    }
    this.sky.visible = k > 0.005;
    if (!this.sky.visible) return;
    const zs = ZR + 60;
    const grow = 1 + zs / Math.max(1, camD);
    const bot = cy + (0 - cy) * ((camD + zs) / (camD + GROUND_EDGE)); // (the ground's far edge)
    const top = cy + 0.5 * f.h * grow * 1.05;
    this.sky.position.set(cx, bot, -zs);
    this.sky.scale.set(f.w * grow * 1.1, Math.max(1, top - bot), 1);
    this.sky.material.color.setHex(col);
    this.sky.material.opacity = k;
  }

  /** Rising motes in the smoke, the geyser's spray, the thermals and the vents. */
  _motes(dt, a, b, cx, f) {
    let n = 0;
    for (const c of this.lay.columns) {
      if (c.x1 < a || c.x0 > b || n >= this.motes.length) continue;
      const look = c.look;
      const per = look === "thermal" ? 10 : look === "lift" ? 6 : 8;
      const speed = look === "smoke" ? 3 : look === "geyser" ? 16 : 6;
      const col = look === "smoke" ? 0xb8b8b8 : look === "thermal" ? 0xffc48a : 0xffffff;
      const span = c.top - (c.bot || 0);
      for (let i = 0; i < per && n < this.motes.length; i++) {
        const sp = this.motes[n++];
        const y0 = ((hash(i, c.id) * span + this.t * speed) % span) + (c.bot || 0);
        const k = (y0 - (c.bot || 0)) / span;
        const x = c.x0 + (c.x1 - c.x0) * (0.2 + 0.6 * hash(i, c.id + 1)) + (look === "smoke" ? 6 * k : 0);
        sp.visible = true;
        sp.position.set(x, y0, -1);
        const s = (look === "smoke" ? 2 + 6 * k : look === "geyser" ? 1.2 : 0.6 + 0.6 * hash(i, 3)) * Math.max(1, f.w / 80);
        sp.scale.set(s, s, 1);
        sp.material.color.setHex(col);
        sp.material.opacity = (look === "smoke" ? 0.5 : 0.4) * Math.sin(Math.PI * k);
      }
    }
    for (let i = n; i < this.motes.length; i++) this.motes[i].visible = false;
  }

  /** The storm's rain, round the view while the view is in the storm. */
  _rain(dt, a, b, cx, cy, f) {
    const storm = this.lay.byId("storm");
    const on = storm && cx > storm.x0 - 50 && cx < storm.x1 + 50;
    for (let i = 0; i < this.rain.length; i++) {
      const m = this.rain[i];
      if (!on) {
        m.visible = false;
        continue;
      }
      const span = f.h + 20;
      const x = cx + (hash(i, 101) - 0.5) * (f.w + 40);
      const y = cy + 0.5 * span - (((hash(i, 102) * span + this.t * 38) % span) + span) % span;
      m.visible = y > 0;
      m.position.set(x + (cy + 0.5 * span - y) * 0.35, y, 2 + 4 * hash(i, 103));
      m.scale.set(Math.max(1, f.w / 60), Math.max(1.2, f.h * 0.04), 1);
    }
  }

  /** For tests: what the view shows now. */
  debug() {
    const vis = [...this.zoneObj.values()].filter((o) => o.g.visible).map((o) => o.z.id);
    const backs = [...this.zoneObj.values()].filter((o) => o.back.visible).map((o) => o.z.id);
    const beams = [...this.zoneObj.values()].filter((o) => o.parts.beam.visible).map((o) => o.z.id);
    return { near: vis, backs, beams, seen: [...this.seen], ...this.debugInfo };
  }
}
