/**
 * The marks of a run's powers on Boop's body, in 3D (server/range_powers.py ``look``).
 *
 * A player who looks at a picture of Boop late in a run can tell what he has: each power puts one
 * mark on him (a balloon on a string, an iron ball on his leg, a pogo stick, horns, a halo...). The
 * size, the flat shape and the weight come from the real body (the server's breath and mass). The
 * marks only follow his parts: the caller gives the world centre of each part and the head's radius
 * each frame. Nothing here is text, and nothing changes a contact.
 *
 * ``RunMarks.set(looks)`` the looks that he has now. ``preview(look)`` one more look while the
 * player points at its card (the pick). ``update(dt, centre, radius)`` each frame.
 */

import * as THREE from "../vendor/three/three.module.min.js";

const MARK_SIZE = 1.6;
const PART = Object.freeze({ head: 0, torso: 1, pelvis: 2, armL: 3, armR: 4, legL: 5, legR: 6 });

function std(color, opts = {}) {
  return new THREE.MeshStandardMaterial({ color, roughness: 0.45, metalness: 0, ...opts });
}
function shiny(color) {
  return std(color, { roughness: 0.18, metalness: 0.85 });
}
function sph(r, mat, w = 14, h = 10) {
  return new THREE.Mesh(new THREE.SphereGeometry(r, w, h), mat);
}
function cyl(r0, r1, h, mat, seg = 12) {
  return new THREE.Mesh(new THREE.CylinderGeometry(r0, r1, h, seg), mat);
}
function cone(r, h, mat) {
  return new THREE.Mesh(new THREE.ConeGeometry(r, h, 12), mat);
}

/** A helix tube (a spring), its axis along +y from 0 to ``h``. */
function springGeo(r, h, turns, tube) {
  const pts = [];
  const n = turns * 16;
  for (let i = 0; i <= n; i++) {
    const a = (i / 16) * Math.PI * 2;
    pts.push(new THREE.Vector3(Math.cos(a) * r, (i / n) * h, Math.sin(a) * r));
  }
  return new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), n, tube, 6, false);
}

// Unit sizes: 1 = the head's radius. ``build`` returns a group in the mark's own frame (y: his up,
// x: his right on the page, z: toward the camera); ``at`` places it: [part, up, right, front] in
// head radii from the part's centre; ``spin`` turns it each frame (rad/s, about its own y). ``size``:
// the mark's scale in head radii (default MARK_SIZE): a mark larger than life reads at the play's zoom.
const LOOKS = {
  puff: {
    at: ["head", 1.05, 0, 0],
    build() {
      const g = new THREE.Group();
      const m = cyl(0.12, 0.16, 0.22, std(0xf2e4c5));
      m.position.y = 0.11;
      g.add(m);
      const cap = cyl(0.2, 0.2, 0.06, std(0x4aa3ea));
      cap.position.y = 0.24;
      g.add(cap);
      return g;
    },
  },
  balloon: {
    size: 1.8,
    at: ["head", 0.9, 0.2, 0],
    build() {
      const g = new THREE.Group();
      const b = sph(0.75, std(0xe8502c, { roughness: 0.25 }), 20, 14);
      b.scale.set(1, 1.18, 1);
      b.position.y = 3.1;
      g.add(b);
      const knot = cone(0.12, 0.2, std(0xe8502c));
      knot.position.y = 2.25;
      knot.rotation.x = Math.PI;
      g.add(knot);
      const s = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(0, 0, 0), new THREE.Vector3(0.12, 1.1, 0), new THREE.Vector3(0, 2.2, 0)]),
        new THREE.LineBasicMaterial({ color: 0xfff4dc }),
      );
      g.add(s);
      return g;
    },
    sway: 1,
  },
  flat: {
    at: ["head", 0.95, 0, 0],
    build() {
      const g = new THREE.Group();
      const pat = new THREE.Mesh(new THREE.BoxGeometry(0.62, 0.16, 0.5), std(0xffd25e, { roughness: 0.3 }));
      pat.position.y = 0.08;
      g.add(pat);
      return g;
    },
  },
  weight: {
    at: ["legR", -0.9, 0.5, 0.2],
    build() {
      const g = new THREE.Group();
      const ball = sph(0.72, std(0x2f3438, { roughness: 0.35, metalness: 0.6 }), 18, 12);
      ball.position.set(0.55, -0.4, 0);
      g.add(ball);
      for (let i = 0; i < 3; i++) {
        const link = new THREE.Mesh(new THREE.TorusGeometry(0.13, 0.045, 6, 12), shiny(0x9aa3ab));
        link.position.set(0.1 + i * 0.14, 0.15 - i * 0.18, 0);
        link.rotation.y = i % 2 ? Math.PI / 2 : 0;
        g.add(link);
      }
      return g;
    },
  },
  feather: {
    at: ["head", 0.85, -0.35, 0],
    build() {
      const g = new THREE.Group();
      const f = sph(0.32, std(0xfffaf0, { roughness: 0.8 }), 12, 8);
      f.scale.set(0.45, 2.4, 0.12);
      f.position.y = 0.75;
      f.rotation.z = 0.35;
      g.add(f);
      const q = cyl(0.025, 0.025, 1.5, std(0xc9b48e));
      q.position.y = 0.6;
      q.rotation.z = 0.35;
      g.add(q);
      return g;
    },
    sway: 0.6,
  },
  spring: {
    size: 1.4,
    at: ["pelvis", -1.6, 0, 0],
    build() {
      const g = new THREE.Group();
      const s = new THREE.Mesh(springGeo(0.34, 1.0, 4, 0.06), shiny(0x4aa3ea));
      s.position.y = -0.7;
      g.add(s);
      return g;
    },
  },
  glue: { at: ["head", 0, 0, 0], build: () => new THREE.Group(), paint: { glue: 0.85 } },
  frost: { at: ["head", 0, 0, 0], build: () => new THREE.Group(), paint: { frost: 0.8 } },
  wobble: {
    at: ["head", 1.0, 0, 0],
    build() {
      const g = new THREE.Group();
      const c = sph(0.3, std(0xd8243a, { roughness: 0.2 }), 14, 10);
      c.position.y = 0.3;
      g.add(c);
      const st = cyl(0.03, 0.03, 0.45, std(0x3f9d62));
      st.position.set(0.1, 0.68, 0);
      st.rotation.z = -0.4;
      g.add(st);
      return g;
    },
  },
  shell: {
    size: 1.0,
    at: ["torso", 0, 0, 0],
    build() {
      const g = new THREE.Group();
      const m = shiny(0x8a9399);
      for (const [x, y] of [[-1.05, 0.55], [1.05, 0.55], [-1.1, -0.2], [1.1, -0.2], [0, 1.1]]) {
        const s = sph(0.17, m, 10, 8);
        s.position.set(x, y, 0.55);
        g.add(s);
      }
      return g;
    },
  },
  ironhead: {
    size: 1.0,
    at: ["head", 0.1, 0, 0],
    build() {
      const g = new THREE.Group();
      const d = new THREE.Mesh(new THREE.SphereGeometry(1.14, 24, 12, 0, Math.PI * 2, 0, Math.PI * 0.5), shiny(0xc9d2da));
      g.add(d);
      const rim = new THREE.Mesh(new THREE.TorusGeometry(1.14, 0.08, 6, 28), shiny(0x6b7680));
      rim.rotation.x = Math.PI / 2;
      g.add(rim);
      return g;
    },
  },
  stripes: {
    at: ["armL", 0, 0, 0],
    build() {
      const g = new THREE.Group();
      g.userData.limbs = true;
      return g;
    },
  },
  flames: {
    size: 1.5,
    at: ["head", 0.85, 0, -0.1],
    build() {
      const g = new THREE.Group();
      const cols = [0xf47a1c, 0xffd25e, 0xe8502c];
      [[-0.32, 0.9, -0.3], [0, 1.25, 0], [0.32, 0.9, 0.3]].forEach(([x, h, r], i) => {
        const c = cone(0.24, h, new THREE.MeshBasicMaterial({ color: cols[i] }));
        c.position.set(x, h / 2, 0);
        c.rotation.z = r;
        g.add(c);
      });
      return g;
    },
    flicker: 1,
  },
  pillow: {
    size: 1.0,
    at: ["pelvis", 0.2, 0, 0],
    build() {
      const g = new THREE.Group();
      const m = std(0xffffff, { roughness: 0.9 });
      for (const x of [-1.25, 1.25]) {
        const p = sph(0.6, m, 14, 10);
        p.scale.set(0.7, 1, 1);
        p.position.x = x;
        g.add(p);
      }
      return g;
    },
  },
  pogo: {
    size: 1.3,
    at: ["pelvis", -0.4, 0, 0.9],
    build() {
      const g = new THREE.Group();
      const pole = cyl(0.07, 0.07, 3.2, shiny(0xcf4a2f));
      pole.position.y = -0.6;
      g.add(pole);
      const bar = cyl(0.06, 0.06, 1.6, std(0x2b211c));
      bar.rotation.z = Math.PI / 2;
      bar.position.y = 0.6;
      g.add(bar);
      const s = new THREE.Mesh(springGeo(0.18, 0.7, 4, 0.04), shiny(0xc9d2da));
      s.position.y = -2.55;
      g.add(s);
      const foot = cyl(0.1, 0.16, 0.18, std(0x2b211c));
      foot.position.y = -2.3;
      g.add(foot);
      return g;
    },
  },
  rocket: {
    size: 1.4,
    at: ["torso", 0.2, -1.3, -0.2],
    build() {
      const g = new THREE.Group();
      const body = cyl(0.3, 0.3, 1.6, std(0xf2e4c5));
      g.add(body);
      const tip = cone(0.3, 0.55, std(0xcf4a2f));
      tip.position.y = 1.07;
      g.add(tip);
      for (let i = 0; i < 3; i++) {
        const fin = new THREE.Mesh(new THREE.BoxGeometry(0.05, 0.45, 0.35), std(0x8a9399));
        const a = (i / 3) * Math.PI * 2;
        fin.position.set(Math.cos(a) * 0.32, -0.65, Math.sin(a) * 0.32);
        fin.rotation.y = -a;
        g.add(fin);
      }
      return g;
    },
  },
  magnet: {
    at: ["head", 1.0, 0, 0],
    build() {
      const g = new THREE.Group();
      const u = new THREE.Mesh(new THREE.TorusGeometry(0.42, 0.16, 8, 20, Math.PI), std(0xd8243a, { roughness: 0.3 }));
      u.rotation.z = Math.PI;
      u.position.y = 0.75;
      g.add(u);
      for (const x of [-0.42, 0.42]) {
        const leg = cyl(0.16, 0.16, 0.35, std(0xd8243a, { roughness: 0.3 }));
        leg.position.set(x, 0.58, 0);
        g.add(leg);
        const tip = cyl(0.165, 0.165, 0.22, shiny(0xc9d2da));
        tip.position.set(x, 0.3, 0);
        g.add(tip);
      }
      return g;
    },
  },
  crown: {
    size: 1.4,
    at: ["head", 0.95, 0, 0],
    build() {
      const g = new THREE.Group();
      const m = std(0xffffff, { roughness: 0.95 });
      for (const [x, y, r] of [[0, 0.3, 0.42], [-0.35, 0.12, 0.3], [0.38, 0.1, 0.28], [0.1, 0.62, 0.25]]) {
        const s = sph(r, m, 12, 8);
        s.position.set(x, y, 0);
        g.add(s);
      }
      return g;
    },
  },
  planet: {
    at: ["head", 1.7, 0, 0],
    build() {
      const g = new THREE.Group();
      const o = new THREE.Group();
      const p = sph(0.32, std(0xa58bd6, { roughness: 0.6 }), 14, 10);
      o.add(p);
      const ring = new THREE.Mesh(new THREE.TorusGeometry(0.52, 0.05, 6, 24), std(0xffd25e));
      ring.rotation.x = 1.2;
      o.add(ring);
      o.position.x = 1.3;
      g.add(o);
      g.userData.orbit = o;
      return g;
    },
    spin: 1.6,
  },
  boots: {
    at: ["legL", -0.75, 0, 0],
    build() {
      const g = new THREE.Group();
      g.userData.feet = true;
      return g;
    },
  },
  wings: {
    size: 1.4,
    at: ["torso", 0.25, 0, -0.3],
    build() {
      const g = new THREE.Group();
      const m = std(0xa58bd6, { transparent: true, opacity: 0.72, side: THREE.DoubleSide, roughness: 0.5 });
      for (const sx of [-1, 1]) {
        const shape = new THREE.Shape();
        shape.moveTo(0, 0);
        shape.lineTo(2.3, 0.7);
        shape.lineTo(2.0, -0.4);
        shape.lineTo(1.2, -0.2);
        shape.lineTo(0.8, -0.9);
        shape.lineTo(0, -0.7);
        const w = new THREE.Mesh(new THREE.ShapeGeometry(shape), m);
        w.scale.x = sx;
        w.position.x = sx * 0.6;
        g.add(w);
      }
      return g;
    },
  },
  pinwheel: {
    at: ["head", 1.0, 0.45, 0.1],
    build() {
      const g = new THREE.Group();
      const stick = cyl(0.04, 0.04, 1.0, std(0xf2e4c5));
      stick.position.y = 0.5;
      g.add(stick);
      const wheel = new THREE.Group();
      const cols = [0x4aa3ea, 0xffd25e, 0xe8502c, 0x3f9d62];
      for (let i = 0; i < 4; i++) {
        const t = new THREE.Mesh(new THREE.CircleGeometry(0.42, 3), new THREE.MeshStandardMaterial({ color: cols[i], side: THREE.DoubleSide }));
        t.rotation.z = (i * Math.PI) / 2;
        t.position.set(Math.cos((i * Math.PI) / 2 + 0.6) * 0.25, Math.sin((i * Math.PI) / 2 + 0.6) * 0.25, 0);
        wheel.add(t);
      }
      wheel.position.y = 1.05;
      g.add(wheel);
      g.userData.wheel = wheel;
      return g;
    },
  },
  ballmark: {
    size: 1.0,
    at: ["torso", -0.1, 0, 1.0],
    build() {
      const g = new THREE.Group();
      const r = new THREE.Mesh(new THREE.TorusGeometry(0.42, 0.1, 8, 24), std(0xf47a1c, { roughness: 0.3 }));
      g.add(r);
      const d = sph(0.2, std(0xffd25e), 10, 8);
      g.add(d);
      return g;
    },
  },
  horns: {
    size: 1.3,
    at: ["head", 0.55, 0, 0],
    build() {
      const g = new THREE.Group();
      const m = std(0xf2e4c5, { roughness: 0.4 });
      for (const sx of [-1, 1]) {
        const h = cone(0.22, 0.95, m);
        h.position.set(sx * 0.78, 0.35, 0);
        h.rotation.z = -sx * 0.75;
        g.add(h);
      }
      return g;
    },
  },
  snorkel: {
    size: 1.3,
    at: ["head", 0.2, 0.75, 0.55],
    build() {
      const g = new THREE.Group();
      const m = std(0x22b3a6, { roughness: 0.3 });
      const up = cyl(0.12, 0.12, 1.4, m);
      up.position.y = 0.7;
      g.add(up);
      const mouth = cyl(0.12, 0.12, 0.45, m);
      mouth.rotation.z = Math.PI / 2;
      mouth.position.set(-0.2, 0, 0);
      g.add(mouth);
      return g;
    },
  },
  halo: {
    size: 1.5,
    at: ["head", 1.55, 0, 0],
    build() {
      const g = new THREE.Group();
      const t = new THREE.Mesh(new THREE.TorusGeometry(0.62, 0.08, 8, 28), new THREE.MeshBasicMaterial({ color: 0xffd25e }));
      t.rotation.x = Math.PI / 2 - 0.25;
      g.add(t);
      return g;
    },
    bob: 1,
  },
};

/** More marks (client/src/track_picks.js): {look: def}, as in LOOKS. ``kit``: the mesh helpers. */
export function addLooks(fn) {
  Object.assign(LOOKS, fn({ THREE, std, shiny, sph, cyl, cone }));
}

/** The paint of the looks on his skin ({frost, glue}: 0..1). */
export function paintOf(looks) {
  const out = { frost: 0, glue: 0 };
  for (const l of looks || []) {
    const p = LOOKS[l]?.paint;
    if (!p) continue;
    for (const k of Object.keys(p)) out[k] = Math.max(out[k], p[k]);
  }
  return out;
}

export class RunMarks {
  /** ``parent``: a three.js group in world units (the Range view's group). */
  constructor(parent) {
    this.root = new THREE.Group();
    this.root.name = "run-marks";
    parent.add(this.root);
    this.marks = new Map(); // look -> {g, def}
    this.looks = [];
    this.previewLook = "";
    this._t = 0;
    this._v = {
      head: new THREE.Vector3(),
      up: new THREE.Vector3(),
      right: new THREE.Vector3(),
      front: new THREE.Vector3(0, 0, 1),
      p: new THREE.Vector3(),
    };
    this._limbRings = null;
    this._boots = null;
  }

  /** The looks that he has (in the order of the picks). */
  set(looks) {
    this.looks = Array.isArray(looks) ? looks.slice() : [];
    this._sync();
  }

  /** One more look while the player points at its card ("" for none). */
  preview(look) {
    this.previewLook = look || "";
    this._sync();
  }

  _wanted() {
    const w = new Set(this.looks);
    if (this.previewLook) w.add(this.previewLook);
    return w;
  }

  _sync() {
    const want = this._wanted();
    for (const [look, m] of this.marks) {
      if (!want.has(look)) {
        this.root.remove(m.g);
        this.marks.delete(look);
      }
    }
    for (const look of want) {
      if (this.marks.has(look) || !LOOKS[look]) continue;
      const def = LOOKS[look];
      const g = def.build();
      this.root.add(g);
      this.marks.set(look, { g, def });
    }
  }

  /** The limbs' rings (Stretchy) and the boots (Anvil Boots): marks on two or four parts. */
  _limbMarks(on, kind, centre, R) {
    if (kind === "rings") {
      if (!on) {
        if (this._limbRings) this._limbRings.visible = false;
        return;
      }
      if (!this._limbRings) {
        const g = new THREE.Group();
        const cols = [0xe8502c, 0xffffff];
        for (let i = 0; i < 8; i++) {
          g.add(new THREE.Mesh(new THREE.TorusGeometry(0.55, 0.13, 6, 16), std(cols[i % 2], { roughness: 0.4 })));
        }
        this.root.add(g);
        this._limbRings = g;
      }
      this._limbRings.visible = true;
      const parts = [PART.armL, PART.armR, PART.legL, PART.legR];
      const torso = centre(PART.torso);
      const pelvis = centre(PART.pelvis);
      parts.forEach((pi, k) => {
        const c = centre(pi);
        const base = k < 2 ? torso : pelvis;
        for (let j = 0; j < 2; j++) {
          const ring = this._limbRings.children[k * 2 + j];
          const f = 0.35 + 0.4 * j;
          ring.position.set(base[0] + (c[0] - base[0]) * (1 + f * 0.4), base[1] + (c[1] - base[1]) * (1 + f * 0.4), base[2] + (c[2] - base[2]) * (1 + f * 0.4));
          const d = new THREE.Vector3(c[0] - base[0], c[1] - base[1], c[2] - base[2]).normalize();
          ring.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), d);
          ring.scale.setScalar(R * 0.55);
        }
      });
      return;
    }
    if (!on) {
      if (this._boots) this._boots.visible = false;
      return;
    }
    if (!this._boots) {
      const g = new THREE.Group();
      for (let i = 0; i < 2; i++) {
        const b = new THREE.Mesh(new THREE.BoxGeometry(1.1, 0.7, 1.3), std(0x2f3438, { roughness: 0.35, metalness: 0.7 }));
        g.add(b);
      }
      this.root.add(g);
      this._boots = g;
    }
    this._boots.visible = true;
    const pelvis = centre(PART.pelvis);
    [PART.legL, PART.legR].forEach((pi, k) => {
      const c = centre(pi);
      const b = this._boots.children[k];
      b.position.set(c[0] + (c[0] - pelvis[0]) * 0.7, c[1] + (c[1] - pelvis[1]) * 0.7, c[2] + (c[2] - pelvis[2]) * 0.7);
      const d = new THREE.Vector3(c[0] - pelvis[0], c[1] - pelvis[1], 0).normalize();
      b.quaternion.setFromUnitVectors(new THREE.Vector3(0, -1, 0), d);
      b.scale.setScalar(R * 0.75);
    });
  }

  /**
   * Each frame. ``centre(i)``: the world centre [x, y, z] of part i (range_levels.PARTS order), or
   * null when Boop is not there. ``R``: the head's drawn radius (m).
   */
  update(dt, centre, R) {
    this._t += dt;
    const has = Boolean(centre) && this.marks.size + (this._limbRings ? 1 : 0) + (this._boots ? 1 : 0) > 0;
    this.root.visible = Boolean(centre);
    if (!centre) return;
    const want = this._wanted();
    this._limbMarks(want.has("stripes"), "rings", centre, R);
    this._limbMarks(want.has("boots"), "boots", centre, R);
    if (!has) return;
    const v = this._v;
    const head = centre(PART.head);
    const pel = centre(PART.pelvis);
    v.up.set(head[0] - pel[0], head[1] - pel[1], 0);
    if (v.up.lengthSq() < 1e-8) v.up.set(0, 1, 0);
    v.up.normalize();
    v.right.set(v.up.y, -v.up.x, 0);
    const roll = Math.atan2(-v.up.x, v.up.y);
    for (const [look, m] of this.marks) {
      const def = m.def;
      const [part, a, b, c] = def.at;
      const p = centre(PART[part]);
      const g = m.g;
      g.position.set(
        p[0] + (v.up.x * a + v.right.x * b) * R,
        p[1] + (v.up.y * a + v.right.y * b) * R,
        p[2] + c * R,
      );
      g.rotation.set(0, 0, roll);
      if (def.sway) g.rotation.z += Math.sin(this._t * 2.1) * 0.12 * def.sway;
      if (def.spin && g.userData.orbit) {
        const a2 = this._t * def.spin;
        g.userData.orbit.position.set(Math.cos(a2) * 1.3, 0.15 * Math.sin(a2 * 2), Math.sin(a2) * 1.3);
      }
      if (g.userData.wheel) g.userData.wheel.rotation.z = -this._t * 6;
      const k = R * (def.size || MARK_SIZE);
      if (def.flicker) g.scale.setScalar(k * (1 + 0.08 * Math.sin(this._t * 23 + 1.3)));
      else g.scale.setScalar(k);
      if (def.bob) g.position.y += Math.sin(this._t * 2.4) * 0.08 * R;
      g.visible = true;
      if (look === this.previewLook && !this.looks.includes(look)) {
        // A preview breathes (it is not his yet)
        g.scale.multiplyScalar(1 + 0.06 * Math.sin(this._t * 6));
      }
    }
  }
}
