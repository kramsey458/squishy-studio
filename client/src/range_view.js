/**
 * The world of the Range in three.js (docs/GAME.md "The Range").
 *
 * The cost does not grow with the length of the range:
 * - The ground is one plane that moves with the camera in steps of one mark
 *   period. Its texture has the 1 m marks, so the marks stay on their world x.
 * - The numbers on the ground come from a fixed pool of labels that the view
 *   moves along the range.
 * - The far shapes (hills and clouds) are one group that moves with the camera
 *   at a parallax factor, so they look far and never end.
 * - The signposts (10, 25, 50, ... m) are a fixed short list.
 * - Placed objects are at most HELLO.range.max_objects.
 *
 * Nothing here moves the camera. The view hides the right wall of the room
 * while the Range is on.
 */

import * as THREE from "../vendor/three/three.module.min.js";

const GROUND_LEN = 240; // m of ground drawn around the camera
const GROUND_BEHIND = 60; // m of ground left of the open wall (around and behind the room)
const GROUND_BACK = 420; // m of ground behind the lane (z < 0): it reaches the far hills
const GROUND_FRONT = 12; // m of ground in front of the lane (z > 0)
const MARK_PERIOD = 5; // m: the ground plane moves in these steps
const LABEL_POOL = 14;
const LABEL_STEP = 5; // m between ground numbers
const HILL_PARALLAX = 0.92; // the far group moves at this part of the camera speed

const COL = Object.freeze({
  sky: 0xcfe2f3,
  ground: 0xd9e6c8,
  lane: 0xf1efe6,
  mark: 0xb9b3a2,
  markBold: 0x8f8a7c,
  hillNear: 0xb7cfa8,
  hillFar: 0xc6d6cf,
  signBoard: 0xffffff,
  signPost: 0x6b7280,
  best: 0xd97706,
  fan: 0x2563eb,
  bouncer: 0xea580c,
});
const PULSE_WHITE = new THREE.Color(0xffffff);

function makeCanvas(w, h) {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  return c;
}

/** Ground texture: 1 m per 64 px along x; a bold line every 5 m. */
function groundTexture(laneHalf) {
  const ppm = 64;
  const c = makeCanvas(ppm * MARK_PERIOD, 256);
  const g = c.getContext("2d");
  g.fillStyle = "#d9e6c8";
  g.fillRect(0, 0, c.width, c.height);
  // The lane: a pale strip in the middle of the texture height (the plane maps it)
  const laneTop = 128 - Math.round(laneHalf * 40);
  const laneBot = 128 + Math.round(laneHalf * 40);
  g.fillStyle = "#f1efe6";
  g.fillRect(0, laneTop, c.width, laneBot - laneTop);
  for (let m = 0; m < MARK_PERIOD; m++) {
    const x = m * ppm;
    g.fillStyle = m === 0 ? "#8f8a7c" : "#c3bca9";
    g.fillRect(x, laneTop, m === 0 ? 4 : 2, laneBot - laneTop);
  }
  g.fillStyle = "#c9c2ae";
  g.fillRect(0, laneTop, c.width, 2);
  g.fillRect(0, laneBot - 2, c.width, 2);
  const tex = new THREE.CanvasTexture(c);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.ClampToEdgeWrapping;
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  return tex;
}

function textTexture(text, { w = 256, h = 128, font = 64, bg = null, fg = "#1f2937", border = null } = {}) {
  const c = makeCanvas(w, h);
  const g = c.getContext("2d");
  if (bg) {
    g.fillStyle = bg;
    g.fillRect(0, 0, w, h);
  }
  if (border) {
    g.strokeStyle = border;
    g.lineWidth = 8;
    g.strokeRect(4, 4, w - 8, h - 8);
  }
  g.fillStyle = fg;
  g.font = `700 ${font}px system-ui, -apple-system, "Segoe UI", sans-serif`;
  g.textAlign = "center";
  g.textBaseline = "middle";
  g.fillText(text, w / 2, h / 2 + 2);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return { tex, canvas: c, ctx: g };
}

function hillGeometry(width, height, seed) {
  // A soft hill outline from a few sines (no randomness at run time)
  const pts = [];
  const n = 48;
  for (let i = 0; i <= n; i++) {
    const t = i / n;
    const x = (t - 0.5) * width;
    const y =
      height *
      (0.55 + 0.25 * Math.sin(t * 6.1 + seed) + 0.15 * Math.sin(t * 13.7 + seed * 2.3) + 0.05 * Math.sin(t * 29 + seed));
    pts.push(new THREE.Vector2(x, Math.max(0.05 * height, y)));
  }
  const shape = new THREE.Shape();
  shape.moveTo(-width / 2, 0);
  for (const p of pts) shape.lineTo(p.x, p.y);
  shape.lineTo(width / 2, 0);
  shape.lineTo(-width / 2, 0);
  return new THREE.ShapeGeometry(shape);
}

export class RangeView {
  /**
   * @param {import("./scene.js").StudioScene} studio
   */
  constructor(studio) {
    this.studio = studio;
    this.group = new THREE.Group();
    this.group.visible = false;
    this.group.name = "range";
    studio.scene.add(this.group);
    this.openX = studio.roomMax[0];
    this.laneMin = studio.roomMin[2];
    this.laneMax = studio.roomMax[2];
    this.signs = [10, 25, 50, 100, 250, 500, 1000];
    this.fanSpec = { radius: 2.0, height: 14.0 };
    this.bouncerSpec = { half_x: 0.7, half_z: 0.8, top: 0.14 };
    this.objectMeshes = new Map();
    this.walls = []; // [{key, name, at_m, need_n}] from HELLO.range.walls
    this.wallSpec = { thick_m: 0.4, height_m: 120 };
    this.wallState = []; // [{best_n, broken}] from the economy
    this.liveHits = []; // [{best_n, broken}] from the wall events of this session (the meter moves at the hit)
    this.bestPulseT0 = null;
    this._savedBg = null;
    this._build();
  }

  configure(hello) {
    const r = hello?.range;
    if (!r) return;
    if (Number.isFinite(r.open_x)) this.openX = r.open_x;
    if (Array.isArray(r.signs_m)) this.signs = r.signs_m.slice();
    if (r.objects?.fan) this.fanSpec = { ...this.fanSpec, ...r.objects.fan };
    if (r.objects?.bouncer) this.bouncerSpec = { ...this.bouncerSpec, ...r.objects.bouncer };
    if (Array.isArray(r.walls)) this.walls = r.walls.slice();
    if (r.wall) this.wallSpec = { ...this.wallSpec, ...r.wall };
    this.laneMin = this.studio.roomMin[2];
    this.laneMax = this.studio.roomMax[2];
    this._build();
  }

  _clear() {
    for (const child of this.group.children.slice()) {
      this.group.remove(child);
      child.traverse?.((o) => {
        o.geometry?.dispose?.();
        if (o.material) {
          o.material.map?.dispose?.();
          o.material.dispose?.();
        }
      });
    }
    this.objectMeshes.clear();
  }

  _build() {
    this._clear();
    const floorY = this.studio.roomMin[1];
    const laneHalf = (this.laneMax - this.laneMin) / 2;
    const laneMid = (this.laneMax + this.laneMin) / 2;

    // Ground: one plane, GROUND_LEN long, recentred in MARK_PERIOD steps.
    const depth = GROUND_BACK + GROUND_FRONT;
    const tex = groundTexture(laneHalf);
    tex.repeat.set(GROUND_LEN / MARK_PERIOD, 1);
    // The texture is 256 px high for 'depth' metres: map the lane band (40 px per m) by
    // scaling the plane UVs so the lane sits on z = laneMin..laneMax.
    const geo = new THREE.PlaneGeometry(GROUND_LEN, depth, 1, 1);
    // UV v: 0 at z = laneMid + GROUND_FRONT ... 1 at z = laneMid - GROUND_BACK. Put the lane at v = 0.5 +- laneHalf*40/256.
    const uv = geo.attributes.uv;
    for (let i = 0; i < uv.count; i++) {
      const vy = uv.getY(i); // 1 at +y (far side after rotation) ... 0 near side
      // world z of this vertex after rotation x = -pi/2: z = laneMid + (0.5 - vy) * depth + offset
      const z = vy > 0.5 ? laneMid - GROUND_BACK : laneMid + GROUND_FRONT;
      const v = 0.5 - ((z - laneMid) * 40) / 256;
      uv.setY(i, v);
    }
    uv.needsUpdate = true;
    const mat = new THREE.MeshStandardMaterial({ map: tex, roughness: 0.95, metalness: 0 });
    const ground = new THREE.Mesh(geo, mat);
    ground.rotation.x = -Math.PI / 2;
    // centre z so the plane spans laneMid - GROUND_BACK .. laneMid + GROUND_FRONT
    ground.position.set(this.openX - GROUND_BEHIND + GROUND_LEN / 2, floorY - 0.002, laneMid + (GROUND_FRONT - GROUND_BACK) / 2);
    ground.receiveShadow = true;
    ground.name = "range-ground";
    this.group.add(ground);
    this.ground = ground;
    this.groundTex = tex;

    // The stretch of ground between the room and the range, under the open wall
    // (the room floor ends at open_x): covered by the plane above.

    // Ground numbers: a fixed pool.
    this.labels = [];
    for (let i = 0; i < LABEL_POOL; i++) {
      const t = textTexture("0 m", { w: 256, h: 96, font: 56, fg: "#6b6455" });
      const m = new THREE.Mesh(
        new THREE.PlaneGeometry(0.9, 0.34),
        new THREE.MeshBasicMaterial({ map: t.tex, transparent: true, depthWrite: false })
      );
      m.rotation.x = -Math.PI / 2;
      m.position.set(0, floorY + 0.004, this.laneMax + 0.3);
      m.userData = { value: NaN, t };
      m.renderOrder = 1;
      this.group.add(m);
      this.labels.push(m);
    }

    // Signposts
    this.signGroup = new THREE.Group();
    this.signItems = [];
    this._signK = null;
    const postMat = new THREE.MeshStandardMaterial({ color: COL.signPost, roughness: 0.7 });
    for (const d of this.signs) {
      const x = this.openX + d;
      const post = new THREE.Mesh(new THREE.BoxGeometry(0.08, 1.6, 0.08), postMat);
      post.position.set(x, floorY + 0.8, this.laneMin - 0.6);
      const t = textTexture(`${d} m`, { w: 256, h: 128, font: 64, bg: "#ffffff", fg: "#111827", border: "#1f2937" });
      const board = new THREE.Mesh(
        new THREE.PlaneGeometry(1.1, 0.55),
        new THREE.MeshBasicMaterial({ map: t.tex, toneMapped: false })
      );
      board.position.set(x, floorY + 1.75, this.laneMin - 0.55);
      board.name = `sign-${d}`;
      this.signGroup.add(post, board);
      this.signItems.push({ post, board });
    }
    this.group.add(this.signGroup);

    // The player's best: a stripe across the lane and a flag
    this.bestGroup = new THREE.Group();
    this.bestGroup.visible = false;
    const bestMat = new THREE.MeshBasicMaterial({ color: COL.best });
    const stripe = new THREE.Mesh(new THREE.PlaneGeometry(0.12, this.laneMax - this.laneMin), bestMat);
    stripe.rotation.x = -Math.PI / 2;
    stripe.position.set(0, floorY + 0.004, laneMid);
    const pole = new THREE.Mesh(new THREE.BoxGeometry(0.06, 1.0, 0.06), bestMat);
    pole.position.set(0, floorY + 0.5, this.laneMin - 0.25);
    this.bestText = textTexture("Best", { w: 256, h: 128, font: 60, bg: "#d97706", fg: "#ffffff", border: null });
    const flag = new THREE.Mesh(
      new THREE.PlaneGeometry(1.1, 0.55),
      new THREE.MeshBasicMaterial({ map: this.bestText.tex, toneMapped: false })
    );
    flag.position.set(0, floorY + 1.15, this.laneMin - 0.22);
    this.bestItems = { stripe, pole, flag };
    this.bestGroup.add(stripe, pole, flag);
    this.group.add(this.bestGroup);
    this.bestM = 0;

    // Lane line at the open wall: distance 0
    const zero = new THREE.Mesh(
      new THREE.PlaneGeometry(0.06, this.laneMax - this.laneMin),
      new THREE.MeshBasicMaterial({ color: 0x1f2937 })
    );
    zero.rotation.x = -Math.PI / 2;
    zero.position.set(this.openX + 0.03, floorY + 0.003, laneMid);
    this.group.add(zero);

    // Far shapes with parallax: hills and a sun disc. One group, moved per frame.
    this.far = new THREE.Group();
    const hillMatNear = new THREE.MeshBasicMaterial({ color: COL.hillNear, fog: false });
    const hillMatFar = new THREE.MeshBasicMaterial({ color: COL.hillFar, fog: false });
    const far1 = new THREE.Mesh(hillGeometry(1400, 30, 1.3), hillMatFar);
    far1.position.set(0, floorY - 2, -320);
    const far2 = new THREE.Mesh(hillGeometry(1100, 16, 4.1), hillMatNear);
    far2.position.set(0, floorY - 1, -220);
    const sun = new THREE.Mesh(
      new THREE.CircleGeometry(14, 32),
      new THREE.MeshBasicMaterial({ color: 0xfff4d6, fog: false })
    );
    sun.position.set(120, floorY + 70, -400);
    this.far.add(sun, far1, far2);
    this.group.add(this.far);

    // Sky light for the outdoors (the room lights stay)
    this.hemi = new THREE.HemisphereLight(0xeaf3ff, 0xb9c7a5, 0.55);
    this.group.add(this.hemi);

    // Blob shadow under Boop: shows the height when Boop is out of the room's shadow box
    const shadowTex = (() => {
      const c = makeCanvas(64, 64);
      const g = c.getContext("2d");
      const grd = g.createRadialGradient(32, 32, 2, 32, 32, 31);
      grd.addColorStop(0, "rgba(20,24,32,0.55)");
      grd.addColorStop(1, "rgba(20,24,32,0)");
      g.fillStyle = grd;
      g.fillRect(0, 0, 64, 64);
      const t = new THREE.CanvasTexture(c);
      return t;
    })();
    this.blob = new THREE.Mesh(
      new THREE.PlaneGeometry(0.6, 0.6),
      new THREE.MeshBasicMaterial({ map: shadowTex, transparent: true, depthWrite: false })
    );
    this.blob.rotation.x = -Math.PI / 2;
    this.blob.renderOrder = 2;
    this.group.add(this.blob);

    // Objects
    this.objGroup = new THREE.Group();
    this.group.add(this.objGroup);
    this._objectsKey = "";

    // Walls across the lane: a slab from the floor to above any flight, a sign with the need
    // and the best hit, and soft pieces on the ground once it is broken (pieces: no physics)
    this.wallItems = [];
    const laneW = this.laneMax - this.laneMin;
    const colors = [0xf3eee2, 0xc9a26b, 0x9b6a3c, 0xa04a3a, 0x8a8f98];
    this.walls.forEach((w, i) => {
      const g = new THREE.Group();
      const H = Number(this.wallSpec.height_m) || 120;
      const T = Number(this.wallSpec.thick_m) || 0.4;
      const x0 = this.openX + Number(w.at_m);
      const mat = new THREE.MeshLambertMaterial({ color: colors[i % colors.length] });
      const slab = new THREE.Mesh(new THREE.BoxGeometry(T, H, laneW + 0.6), mat);
      slab.position.set(x0 + T / 2, floorY + H / 2, laneMid);
      const edge = new THREE.Mesh(
        new THREE.BoxGeometry(T + 0.04, 0.08, laneW + 0.64),
        new THREE.MeshBasicMaterial({ color: 0x1f2937 })
      );
      edge.position.set(x0 + T / 2, floorY + 0.04, laneMid);
      const c = makeCanvas(512, 256);
      const tex = new THREE.CanvasTexture(c);
      tex.colorSpace = THREE.SRGBColorSpace;
      const sign = new THREE.Mesh(
        new THREE.PlaneGeometry(1.6, 0.8),
        new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthWrite: false })
      );
      sign.position.set(x0 - 0.02, floorY + 1.9, this.laneMax + 0.32);
      sign.renderOrder = 3;
      const pieces = new THREE.Group();
      for (let k = 0; k < 9; k++) {
        const s = 0.25 + ((k * 37) % 11) / 22;
        const pc = new THREE.Mesh(new THREE.BoxGeometry(s, 0.06 + (k % 3) * 0.04, s * 0.8), mat);
        pc.position.set(x0 + 0.3 + ((k * 53) % 17) * 0.35, floorY + 0.05, this.laneMin + ((k * 29) % 13) / 13 * laneW);
        pc.rotation.y = (k * 1.7) % Math.PI;
        pieces.add(pc);
      }
      pieces.visible = false;
      g.add(slab, edge, sign, pieces);
      this.group.add(g);
      this.wallItems.push({ slab, edge, sign, pieces, canvas: c, tex, key: "" });
    });
    this._drawWalls();
  }

  /** Each wall's best hit (N) and whether it is broken: [{best_n, broken}] (the economy's view). */
  setWalls(list) {
    this.wallState = Array.isArray(list) ? list : [];
    if (this.wallState.every((st) => !st.broken && !(Number(st.best_n) > 0))) this.liveHits = [];  // a fresh save
    this._drawWalls();
  }

  /** A hit on wall n (1 = the first) as it happens: the meter moves now, a break breaks the wall. */
  hitWall(n, forceN, broke) {
    const i = n - 1;
    if (!(i >= 0) || !this.walls[i]) return;
    const live = this.liveHits[i] || { best_n: 0, broken: false };
    this.liveHits[i] = { best_n: Math.max(live.best_n, Number(forceN) || 0), broken: live.broken || Boolean(broke) };
    this._drawWalls();
  }

  _drawWalls() {
    (this.wallItems || []).forEach((it, i) => {
      const w = this.walls[i];
      const st = this.wallState[i] || {};
      const live = this.liveHits[i] || {};
      const broken = Boolean(st.broken) || Boolean(live.broken);
      const best = Math.max(Number(st.best_n) || 0, Number(live.best_n) || 0);
      const key = `${broken}|${best.toFixed(0)}`;
      it.slab.visible = !broken;
      it.edge.visible = !broken;
      it.pieces.visible = broken;
      // A broken wall is its pieces on the ground: no sign, no words
      it.sign.visible = !broken;
      if (key === it.key || broken) return;
      it.key = key;
      // The meter on the wall's face: a bar of the best hit against the need, small figures
      const g = it.canvas.getContext("2d");
      const W = it.canvas.width;
      const H = it.canvas.height;
      g.clearRect(0, 0, W, H);
      g.fillStyle = "rgba(17,24,39,0.82)";
      g.beginPath();
      g.roundRect(8, 8, W - 16, H - 16, 28);
      g.fill();
      g.fillStyle = "rgba(255,255,255,0.85)";
      g.textBaseline = "middle";
      g.font = '700 38px system-ui, -apple-system, "Segoe UI", sans-serif';
      g.textAlign = "left";
      g.fillText(w.name, 40, 58);
      g.textAlign = "right";
      g.fillText(`${(Number(w.need_n) / 1000).toFixed(1)} kN`, W - 40, 58);
      const frac = Math.max(0, Math.min(1, best / Math.max(1, Number(w.need_n))));
      g.fillStyle = "rgba(255,255,255,0.22)";
      g.fillRect(40, 104, W - 80, 110);
      g.fillStyle = "#fbbf24";
      g.fillRect(40, 104, (W - 80) * frac, 110);
      if (best > 0) {
        g.fillStyle = "#111827";
        g.textAlign = frac > 0.3 ? "right" : "left";
        g.font = '700 32px system-ui, -apple-system, "Segoe UI", sans-serif';
        const x = frac > 0.3 ? 40 + (W - 80) * frac - 14 : 40 + (W - 80) * frac + 14;
        if (frac <= 0.3) g.fillStyle = "rgba(255,255,255,0.85)";
        g.fillText((best / 1000).toFixed(1), x, 159);
      }
      it.tex.needsUpdate = true;
    });
  }

  /** The run passed the best line: the line pulses (no words). */
  pulseBest() {
    this.bestPulseT0 = performance.now();
  }

  _makeFan(o) {
    const g = new THREE.Group();
    const floorY = this.studio.roomMin[1];
    const r = this.fanSpec.radius;
    const base = new THREE.Mesh(
      new THREE.CylinderGeometry(r * 0.45, r * 0.5, 0.12, 40),
      new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.6, metalness: 0.2 })
    );
    base.position.y = floorY + 0.06;
    const grill = new THREE.Mesh(
      new THREE.RingGeometry(r * 0.1, r * 0.44, 40, 1),
      new THREE.MeshBasicMaterial({ color: COL.fan })
    );
    grill.rotation.x = -Math.PI / 2;
    grill.position.y = floorY + 0.125;
    // The updraft: a pale column, brightest low (the wind falls off with height)
    const colGeo = new THREE.CylinderGeometry(r * 0.75, r * 0.45, this.fanSpec.height, 32, 1, true);
    const col = new THREE.Mesh(
      colGeo,
      new THREE.MeshBasicMaterial({ color: 0x93c5fd, transparent: true, opacity: 0.16, depthWrite: false, side: THREE.DoubleSide })
    );
    col.position.y = floorY + this.fanSpec.height / 2;
    const t = textTexture("FAN", { w: 256, h: 96, font: 60, fg: "#1d4ed8" });
    const label = new THREE.Mesh(
      new THREE.PlaneGeometry(0.8, 0.3),
      new THREE.MeshBasicMaterial({ map: t.tex, transparent: true, depthWrite: false })
    );
    label.position.set(0, floorY + 0.4, this.laneMax + 0.05);
    g.add(base, grill, col, label);
    g.position.x = o.x;
    g.name = `range-fan-${o.id}`;
    return g;
  }

  _makeBouncer(o) {
    const g = new THREE.Group();
    const floorY = this.studio.roomMin[1];
    const s = this.bouncerSpec;
    const body = new THREE.Mesh(
      new THREE.BoxGeometry(s.half_x * 2, s.top, s.half_z * 2),
      new THREE.MeshStandardMaterial({ color: 0x9a3412, roughness: 0.5 })
    );
    body.position.y = floorY + s.top / 2;
    const pad = new THREE.Mesh(
      new THREE.BoxGeometry(s.half_x * 2 - 0.06, 0.03, s.half_z * 2 - 0.06),
      new THREE.MeshStandardMaterial({ color: COL.bouncer, roughness: 0.3 })
    );
    pad.position.y = floorY + s.top + 0.015;
    const t = textTexture("BOUNCE", { w: 256, h: 96, font: 50, fg: "#9a3412" });
    const label = new THREE.Mesh(
      new THREE.PlaneGeometry(0.9, 0.3),
      new THREE.MeshBasicMaterial({ map: t.tex, transparent: true, depthWrite: false })
    );
    label.position.set(0, floorY + s.top + 0.25, this.laneMax + 0.05);
    g.add(body, pad, label);
    g.position.x = o.x;
    g.name = `range-bouncer-${o.id}`;
    return g;
  }

  /** Sync the placed objects from SCENE.range.objects. */
  setObjects(list) {
    const key = JSON.stringify(list || []);
    if (key === this._objectsKey) return;
    this._objectsKey = key;
    const seen = new Set();
    for (const o of list || []) {
      seen.add(o.id);
      let m = this.objectMeshes.get(o.id);
      if (m && m.userData.kind !== o.kind) {
        this.objGroup.remove(m);
        this.objectMeshes.delete(o.id);
        m = null;
      }
      if (!m) {
        m = o.kind === "fan" ? this._makeFan(o) : this._makeBouncer(o);
        m.userData.kind = o.kind;
        this.objGroup.add(m);
        this.objectMeshes.set(o.id, m);
      }
      m.position.x = o.x;
    }
    for (const [id, m] of this.objectMeshes) {
      if (!seen.has(id)) {
        this.objGroup.remove(m);
        m.traverse((c) => {
          c.geometry?.dispose?.();
          c.material?.map?.dispose?.();
          c.material?.dispose?.();
        });
        this.objectMeshes.delete(id);
      }
    }
  }

  setOn(on) {
    this.group.visible = on;
    const wall = this.studio.roomRightWall;
    if (wall) wall.visible = !on;
    const sticky = this.studio.stickyMeshes?.get(3);
    if (sticky && on) sticky.visible = false;
    if (on) {
      if (this._savedBg == null) this._savedBg = this.studio.scene.background;
      this.studio.scene.background = new THREE.Color(COL.sky);
    } else if (this._savedBg != null) {
      this.studio.scene.background = this._savedBg;
      this._savedBg = null;
    }
  }

  /**
   * Per frame: recentre the ground, the labels and the far shapes on the camera.
   * @param {number} camX  x of the camera
   * @param {number[]} com  Boop's centre of mass
   */
  update(camX, com, zoom = 1) {
    if (!this.group.visible) return;
    const floorY = this.studio.roomMin[1];
    // Signs and the best flag grow with the zoom, so they stay readable when the camera is far
    const k = Math.min(14, Math.max(1, zoom * 0.6));
    if (k !== this._signK) {
      this._signK = k;
      for (const { post, board } of this.signItems || []) {
        post.scale.set(k, k, k);
        post.position.y = floorY + 0.8 * k;
        board.scale.set(k, k, 1);
        board.position.y = floorY + 1.75 * k;
      }
      for (const it of this.wallItems || []) {
        it.sign.scale.set(k, k, 1);
        it.sign.position.y = this.studio.roomMin[1] + 1.9 * k;
      }
      if (this.bestItems) {
        const { pole, flag, stripe } = this.bestItems;
        pole.scale.set(k, k, k);
        pole.position.y = floorY + 0.5 * k;
        flag.scale.set(k, k, 1);
        flag.position.y = floorY + 1.15 * k;
        stripe.scale.set(Math.min(k, 4), 1, 1);
      }
    }
    // The best line's pulse: wider and lighter for 0.7 s, then back
    if (this.bestItems && this.bestPulseT0 != null) {
      const { stripe } = this.bestItems;
      const base = Math.min(this._signK || 1, 4);
      const t = (performance.now() - this.bestPulseT0) / 700;
      if (t >= 1) {
        this.bestPulseT0 = null;
        stripe.scale.x = base;
        stripe.material.color.setHex(COL.best);
      } else {
        const a = Math.sin(Math.PI * t);
        stripe.scale.x = base * (1 + 5 * a);
        stripe.material.color.setHex(COL.best).lerp(PULSE_WHITE, 0.55 * a);
      }
    }
    // Ground: start at the open wall or follow the camera, in whole mark periods
    const startMin = this.openX - GROUND_BEHIND;
    let start = camX - GROUND_LEN * 0.35;
    start = Math.max(startMin, this.openX + Math.floor((start - this.openX) / MARK_PERIOD) * MARK_PERIOD);
    this.ground.position.x = start + GROUND_LEN / 2;
    // texture offset: the marks are on world x - openX = k * 1 m; the plane starts at a mark
    this.groundTex.offset.x = 0;

    // Labels: every LABEL_STEP m from the first visible one
    const first = Math.max(LABEL_STEP, Math.ceil((camX - 25 - this.openX) / LABEL_STEP) * LABEL_STEP);
    for (let i = 0; i < this.labels.length; i++) {
      const d = first + i * LABEL_STEP;
      const m = this.labels[i];
      if (m.userData.value !== d) {
        m.userData.value = d;
        const { ctx, canvas, tex } = m.userData.t;
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        ctx.fillText(`${d} m`, canvas.width / 2, canvas.height / 2 + 2);
        tex.needsUpdate = true;
      }
      m.position.x = this.openX + d;
    }

    // Far shapes: parallax
    this.far.position.x = camX * HILL_PARALLAX;

    // Blob shadow
    if (com) {
      const h = Math.max(0, com[1] - floorY);
      const s = 1 + h * 0.25;
      this.blob.position.set(com[0], floorY + 0.006, com[2]);
      this.blob.scale.set(s, s, s);
      this.blob.material.opacity = Math.max(0.15, 1 - h * 0.12);
      this.blob.visible = com[0] > this.openX - 0.2;
    }
  }

  /** The player's best distance (m from the open wall); 0 hides the flag. */
  setBest(d) {
    if (!this.bestGroup) return;
    const v = Number.isFinite(d) ? d : 0;
    this.bestGroup.visible = v >= 2;
    if (Math.abs(v - this.bestM) < 1e-3) return;
    this.bestM = v;
    this.bestGroup.position.x = this.openX + v;
    const { ctx, canvas, tex } = this.bestText;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = "#d97706";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = "#ffffff";
    ctx.fillText(`Best ${v.toFixed(0)} m`, canvas.width / 2, canvas.height / 2 + 2);
    tex.needsUpdate = true;
  }

  /** World x on the ground under a ray, or null (for Build). */
  groundX(origin, dir) {
    const floorY = this.studio.roomMin[1];
    if (Math.abs(dir[1]) < 1e-5) return null;
    const t = (floorY - origin[1]) / dir[1];
    if (!(t > 0)) return null;
    return origin[0] + dir[0] * t;
  }

  /** The id of the object nearest to world x within `tol` m, or null. */
  objectAt(x, tol = 1.2) {
    let best = null;
    let bd = tol;
    for (const [id, m] of this.objectMeshes) {
      const d = Math.abs(m.position.x - x);
      if (d < bd) {
        bd = d;
        best = id;
      }
    }
    return best;
  }
}
