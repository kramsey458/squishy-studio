/**
 * The world along his track that breaks (server/range_smash.py), drawn whole: the houses of
 * Rooftown and the set pieces of the places.
 *
 * - Each structure is drawn from HELLO (``range.far.zones.smash``) with the materials and the
 *   numbers of the live blocks (client/src/wreck_view.js). When the server puts a structure in its
 *   block world (it is near him), the scene says so and this view hides it: the live blocks take
 *   its place with nothing to see. When he has passed it whole, it shows here again.
 * - A house is a cut-away: its back wall, its roof and its gable are drawn here. Its end walls,
 *   floors and things are blocks. A house that came down in this launch loses its roof and walls
 *   in a cloud of dust.
 * - A set piece's lost supports stay lost from launch to launch. A set piece that came down shows
 *   how it changed its place: the flooded street, the river past the dam, the hot air where the
 *   arch stood, the tyre hill, the lamp in the grass.
 *
 * No text and no number in the play space. The camera is never moved from here.
 */

import * as THREE from "../vendor/three/three.module.min.js";
import { MATS, HOUSE_Z0, HOUSE_Z1, blockDepth, blockTone, blockMaterial } from "./wreck_view.js";

const TINTS = [0xf2c6a0, 0xe8a27a, 0xcfe3f0, 0xf4e3b5, 0xd9b8e6, 0xbfe3c6];
const ROOFS = [0xe2433a, 0x2f7fd6, 0x19b8a6, 0xf2b01e, 0x8b5cf6, 0xf47a1c];
const DUST_N = 70;
const DUST_S = 2.6;

const std = (color, rough = 0.75, extra = {}) => new THREE.MeshStandardMaterial({ color, roughness: rough, ...extra });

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

/** The inside of a house's back wall: paper and a framed picture, one tile a storey. */
function backTex(wall) {
  return canvasTex(64, 64, (g, w, h) => {
    g.fillStyle = `#${(wall >>> 0).toString(16).padStart(6, "0")}`;
    g.fillRect(0, 0, w, h);
    g.fillStyle = "rgba(0,0,0,0.07)";
    for (let x = 0; x < w; x += 8) g.fillRect(x, 0, 2, h);
    g.fillStyle = "rgba(60,40,30,0.55)";
    g.fillRect(22, 14, 20, 16);
    g.fillStyle = "rgba(255,255,255,0.55)";
    g.fillRect(25, 17, 14, 10);
    g.fillStyle = "rgba(0,0,0,0.18)";
    g.fillRect(0, 56, w, 8);
  }, true);
}

function dustTex() {
  return canvasTex(64, 64, (g) => {
    const r = g.createRadialGradient(32, 32, 2, 32, 32, 31);
    r.addColorStop(0, "rgba(255,255,255,0.9)");
    r.addColorStop(0.6, "rgba(255,255,255,0.35)");
    r.addColorStop(1, "rgba(255,255,255,0)");
    g.fillStyle = r;
    g.fillRect(0, 0, 64, 64);
  });
}

function hash(i, s) {
  let x = (Math.imul(i | 0, 374761393) + Math.imul(s | 0, 668265263) + 1442695041) >>> 0;
  x = Math.imul(x ^ (x >>> 13), 1274126177) >>> 0;
  return ((x ^ (x >>> 16)) & 0xffffff) / 0x1000000;
}

export class SmashView {
  /**
   * @param {THREE.Group} parent  the places' group (track coordinates: x from the launcher, y over the floor)
   * @param {any} data  HELLO.range.far.zones.smash
   * @param {any[]} boxes  the places' boxes (a house's tint)
   * @param {THREE.Texture} soft  the soft dot of the places' sparks
   */
  constructor(parent, data, boxes, soft) {
    this.group = new THREE.Group();
    this.group.name = "smash";
    parent.add(this.group);
    this.sound = null;
    this.structs = [
      ...(data.houses || []).map((h) => ({ ...h, type: "house" })),
      ...(data.sets || []).map((s) => ({ ...s, type: "set" })),
    ];
    const caps = {};
    for (const m of MATS) caps[m] = 1;
    for (const s of this.structs) for (const b of s.blocks) caps[MATS[b[0]] || "brick"] += 1;
    const geo = new THREE.BoxGeometry(1, 1, 1);
    this.meshes = {};
    for (const m of MATS) {
      const im = new THREE.InstancedMesh(geo, blockMaterial(m), caps[m]);
      im.count = 0;
      im.castShadow = m !== "glass" && m !== "water";
      im.receiveShadow = true;
      im.frustumCulled = false;
      im.renderOrder = m === "glass" ? 3 : 0;
      im.setColorAt(0, new THREE.Color(1, 1, 1));
      this.group.add(im);
      this.meshes[m] = im;
    }
    // The houses' back walls, roofs and gables (and a plinth on the hills)
    this.houses = new Map();
    const byId = new Map((boxes || []).map((b) => [b.id, b]));
    const D = HOUSE_Z1 - HOUSE_Z0;
    const zc = 0.5 * (HOUSE_Z0 + HOUSE_Z1);
    for (const h of this.structs.filter((q) => q.type === "house")) {
      const g = new THREE.Group();
      const ti = (byId.get(h.fid)?.tint ?? 0) % TINTS.length;
      const w = h.x1 - h.x0;
      const H = h.top - h.base;
      const cx = 0.5 * (h.x0 + h.x1);
      const tex = backTex(TINTS[ti]);
      tex.repeat.set(Math.max(1, Math.round(w / 3.4)), Math.max(1, Math.round(H / 3.0)));
      const back = new THREE.Mesh(new THREE.BoxGeometry(w, H, 0.3), std(0xffffff, 0.9, { map: tex }));
      back.position.set(cx, h.base + H / 2, HOUSE_Z0 + 0.15);
      const roof = new THREE.Mesh(new THREE.BoxGeometry(w + 0.6, 0.32, D + 0.6), std(ROOFS[ti], 0.35, { metalness: 0.35 }));
      roof.position.set(cx, h.top - 0.16, zc);
      const gable = new THREE.Mesh(new THREE.BoxGeometry(w, 3.2, 3.2), std(ROOFS[ti], 0.5));
      gable.rotation.x = Math.PI / 4;
      gable.position.set(cx, h.top, HOUSE_Z0 + 1.2);
      g.add(back, roof, gable);
      if (h.base > 0.3) {
        const plinth = new THREE.Mesh(new THREE.BoxGeometry(w + 0.4, h.base, D + 0.4), std(0x9a8f80, 0.95));
        plinth.position.set(cx, h.base / 2, zc);
        this.group.add(plinth);
      }
      this.group.add(g);
      this.houses.set(h.wid, g);
    }
    // How each set piece changes its place when it is down
    this.changes = new Map();
    for (const s of this.structs.filter((q) => q.type === "set")) {
      const g = this._change(s, soft);
      g.visible = false;
      this.group.add(g);
      this.changes.set(s.sid, g);
    }
    // Dust when a structure comes down
    const dm = dustTex();
    this.dust = [];
    for (let i = 0; i < DUST_N; i++) {
      const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: dm, color: 0xcbb89c, transparent: true, opacity: 0, depthWrite: false, fog: false }));
      sp.visible = false;
      sp.renderOrder = 7;
      this.group.add(sp);
      this.dust.push({ sp, t: 0, life: 0, vx: 0, vy: 0, s0: 1, s1: 1, delay: 0 });
    }
    this._dustI = 0;
    this.live = new Set();
    this.down = new Set();
    this.housesDown = new Set();
    this.gone = {};
    this._eventN = 0;
    this._dirty = true;
    this.t = 0;
    this.debugInfo = { downs: [], rebuilds: 0 };
    this._m4 = new THREE.Matrix4();
    this._q = new THREE.Quaternion();
    this._e = new THREE.Euler();
    this._v = new THREE.Vector3();
    this._s = new THREE.Vector3();
    this._col = new THREE.Color();
  }

  /** A set piece's mark on its place once it is down. */
  _change(s, soft) {
    const g = new THREE.Group();
    const ch = s.change || {};
    if (ch.flood) {
      const [a, b] = ch.flood;
      const water = new THREE.Mesh(
        new THREE.PlaneGeometry(b - a, 16).rotateX(-Math.PI / 2),
        std(0x3d9be0, 0.12, { transparent: true, opacity: 0.72, metalness: 0.1, depthWrite: false })
      );
      water.position.set(0.5 * (a + b), 0.09, -3);
      water.renderOrder = 2;
      g.add(water);
      for (let i = 0; i < 26; i++) {
        const st = new THREE.Mesh(new THREE.PlaneGeometry(2 + 4 * hash(i, 3), 0.18).rotateX(-Math.PI / 2), new THREE.MeshBasicMaterial({ color: 0xdff4ff, transparent: true, opacity: 0.5, depthWrite: false }));
        st.position.set(a + (b - a) * hash(i, 1), 0.11, -9 + 14 * hash(i, 2));
        st.renderOrder = 3;
        g.add(st);
      }
      g.userData.water = water;
    }
    if (ch.column) {
      const c = ch.column;
      const hot = new THREE.Mesh(
        new THREE.PlaneGeometry(1, 1).translate(0, 0.5, 0),
        new THREE.MeshBasicMaterial({ color: 0xff9a4a, map: soft, transparent: true, opacity: 0.22, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide, fog: false })
      );
      hot.scale.set(c.x1 - c.x0, c.top, 1);
      hot.position.set(0.5 * (c.x0 + c.x1), 0, -1.5);
      g.add(hot);
      const vent = new THREE.Mesh(new THREE.CylinderGeometry(0.5 * (c.x1 - c.x0) * 0.6, 0.5 * (c.x1 - c.x0) * 0.8, 1.2, 20), std(0x6e2a18, 0.95));
      vent.position.set(0.5 * (c.x0 + c.x1), 0.6, -3);
      g.add(vent);
      g.userData.hot = hot;
    }
    if (ch.box) {
      const bx = ch.box;
      const per = Math.max(1, Math.floor((bx.x1 - bx.x0) / 1.9));
      const rows = Math.max(1, Math.round(bx.top / 0.7));
      const tg = new THREE.TorusGeometry(0.8, 0.32, 8, 16).rotateX(Math.PI / 2);
      const im = new THREE.InstancedMesh(tg, std(0x2b2b30, 0.9), per * rows * 2);
      const m4 = new THREE.Matrix4();
      let k = 0;
      for (let r = 0; r < rows; r++) {
        const n = Math.max(1, per - Math.floor(r * 0.6));
        const w = n * 1.9;
        const x0 = 0.5 * (bx.x0 + bx.x1) - 0.5 * w;
        for (let i = 0; i < n; i++) {
          for (const z of [-1.2, 1.2]) {
            m4.makeTranslation(x0 + (i + 0.5) * 1.9 + 0.3 * (hash(k, 7) - 0.5), 0.35 + 0.66 * r, z - 1);
            im.setMatrixAt(k++, m4);
          }
        }
      }
      im.count = k;
      g.add(im);
    }
    if (ch.rod) {
      const r = ch.rod;
      const lamp = new THREE.Mesh(new THREE.SphereGeometry(1.1, 18, 12), new THREE.MeshStandardMaterial({ color: 0xf2f0ff, emissive: 0xb48cff, emissiveIntensity: 1.2, transparent: true, opacity: 0.85 }));
      lamp.position.set(r.x, 1.1, -1);
      const halo = new THREE.Sprite(new THREE.SpriteMaterial({ map: soft, color: 0xb48cff, transparent: true, opacity: 0.6, depthWrite: false, blending: THREE.AdditiveBlending, fog: false }));
      halo.scale.set(14, 14, 1);
      halo.position.set(r.x, 2, -0.5);
      g.add(lamp, halo);
      g.userData.halo = halo;
    }
    return g;
  }

  /** SCENE.range.machine.world.smash (server/range_smash.py WorldSmash.scene). */
  setScene(sm) {
    if (!sm) return;
    const key = (a) => (Array.isArray(a) ? a.join(",") : "");
    const gone = sm.gone && typeof sm.gone === "object" ? sm.gone : {};
    if (key(sm.live) !== key([...this.live]) || key(sm.down) !== key([...this.down]) || JSON.stringify(gone) !== JSON.stringify(this.gone)) this._dirty = true;
    this.live = new Set(Array.isArray(sm.live) ? sm.live : []);
    this.down = new Set(Array.isArray(sm.down) ? sm.down : []);
    this.housesDown = new Set((Array.isArray(sm.houses_down) ? sm.houses_down : []).map(Number));
    this.gone = gone;
    const n = Number(sm.n) || 0;
    if (sm.event && n > this._eventN) {
      this._eventN = n;
      this._downEvent(sm.event);
    } else if (n < this._eventN) this._eventN = n;
    for (const [wid, g] of this.houses) {
      const fid = Number(String(wid).replace("house", ""));
      g.visible = !this.housesDown.has(fid);
    }
    for (const [sid, g] of this.changes) g.visible = this.down.has(sid);
  }

  /** A structure came down: a cloud of dust over it, and one low sound. */
  _downEvent(ev) {
    this.debugInfo.downs.push({ wid: ev.wid, t: Math.round(this.t * 10) / 10 });
    const x = Number(ev.x) || 0;
    const w = Math.max(4, Number(ev.w) || 8);
    const base = Number(ev.base) || 0;
    const top = Math.max(base + 3, Number(ev.h) || 8);
    const n = ev.kind === "set" ? DUST_N : 40;
    for (let i = 0; i < n; i++) {
      const d = this.dust[this._dustI++ % this.dust.length];
      d.t = 0;
      d.life = DUST_S * (0.7 + 0.5 * hash(i, 5));
      d.delay = 0.5 * hash(i, 6);
      const fx = hash(i, 1) - 0.5;
      d.x = x + fx * w * 1.2;
      d.y = base + (top - base) * hash(i, 2) * 0.9;
      d.vx = fx * 4;
      d.vy = 0.6 + 1.6 * hash(i, 3);
      d.s0 = 1.5 + 2.5 * hash(i, 4);
      d.s1 = d.s0 * 3.2;
      d.sp.position.set(d.x, d.y, 1.6);
      d.sp.material.color.setHex(ev.sid === "tower" || ev.sid === "dam" ? (i % 3 === 0 ? 0xbfe6ff : 0xcbb89c) : 0xcbb89c);
      d.sp.visible = false;
    }
    this.sound?.wreck?.("fall", "stone", 1);
  }

  _rebuild() {
    this._dirty = false;
    this.debugInfo.rebuilds += 1;
    const counts = {};
    for (const m of MATS) counts[m] = 0;
    const m4 = this._m4;
    for (const s of this.structs) {
      if (this.live.has(s.wid)) continue;
      if (s.type === "set" && this.down.has(s.sid)) continue;
      const gone = new Set((this.gone[s.sid] || []).map(Number));
      for (let k = 0; k < s.blocks.length; k++) {
        const [mi, x, y, hx, hy, a, fl, sup] = s.blocks[k];
        if (sup >= 0 && gone.has(sup)) continue;
        const mat = MATS[mi] || "brick";
        const im = this.meshes[mat];
        const c = counts[mat];
        if (c >= im.instanceMatrix.count) continue;
        const [dz, zOff] = blockDepth(fl, mat, k, hx, hy);
        this._q.setFromEuler(this._e.set(0, 0, a));
        // (a hair smaller than the live block: when both show for a frame, the live one is on top)
        this._v.set(x, y, zOff);
        this._s.set(2 * hx * 0.998, 2 * hy * 0.998, dz * 0.998);
        m4.compose(this._v, this._q, this._s);
        im.setMatrixAt(c, m4);
        const lum = blockTone(fl, k);
        this._col.setRGB(lum, lum, lum);
        im.setColorAt(c, this._col);
        counts[mat] = c + 1;
      }
    }
    for (const m of MATS) {
      const im = this.meshes[m];
      im.count = counts[m];
      im.instanceMatrix.needsUpdate = true;
      if (im.instanceColor) im.instanceColor.needsUpdate = true;
    }
  }

  update(dt) {
    this.t += dt;
    if (this._dirty) this._rebuild();
    for (const d of this.dust) {
      if (d.life <= 0) continue;
      if (d.delay > 0) {
        d.delay -= dt;
        continue;
      }
      d.t += dt;
      const f = d.t / d.life;
      if (f >= 1) {
        d.life = 0;
        d.sp.visible = false;
        continue;
      }
      d.sp.visible = true;
      d.x += d.vx * dt;
      d.y += d.vy * dt;
      d.vx *= 1 - 1.5 * dt;
      d.sp.position.set(d.x, d.y, 1.6);
      const s = d.s0 + (d.s1 - d.s0) * Math.sqrt(f);
      d.sp.scale.set(s, s, 1);
      d.sp.material.opacity = 0.75 * (1 - f) * Math.min(1, f * 6);
    }
    for (const g of this.changes.values()) {
      if (!g.visible) continue;
      if (g.userData.hot) g.userData.hot.material.opacity = 0.18 + 0.06 * Math.sin(this.t * 2.1);
      if (g.userData.halo) g.userData.halo.material.opacity = 0.45 + 0.25 * Math.sin(this.t * 3.3);
    }
  }

  debug() {
    return { live: [...this.live], down: [...this.down], housesDown: [...this.housesDown], gone: this.gone, counts: Object.fromEntries(MATS.map((m) => [m, this.meshes[m].count])), ...this.debugInfo };
  }
}
