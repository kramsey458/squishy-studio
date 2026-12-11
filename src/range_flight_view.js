/**
 * Plain 3D flight visuals for long courses (Brick Viaduct & endless Open Field), with a clean
 * data interface so the look module (`client/src/range_look/`) can dress them later:
 *
 * - Updraft fans: floor housing + animated rising vertical wind ribbons.
 * - Soft skip cushions (`bouncer`): wide bouncy trampoline mattress on the lane.
 * - Launch ramp support wedges underneath angled `ramp` planks.
 * - Brick Viaduct midground landmarks (tall brick viaduct archway at x=120, z=-58; fan beacon at x=62)
 *   and painted dive-zone chevrons on the deck at x=85, 95, 105.
 * - Repeating distance boards along the lane (`z = -1.35 m`, every 25 m or 50 m, up to any distance).
 * - Endless Open Field repeating section renderer (3-section rolling pool around `cam.cx`) +
 *   seamless lane continuation past `800 m` so no end of the ground is ever seen.
 * - Glide Suit wings on Boop (plain 3D panels between torso & outstretched arms, unfurling on Spread).
 * - 3-band slipstream air streaks around Boop that grow with speed (zero camera motion).
 */

import * as THREE from "../vendor/three/three.module.min.js";
import { matrixSize } from "./range_logic.js";

const DEPTH = 1.0;
const STREAK_POOL = 36;
const BOARD_POOL = 13;
const FIELD_POOL = 5; // renders [sec - 2 .. sec + 2] around camera (covers 400 m at any zoom)

function makeCanvas(w, h) {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  return c;
}

function disposeTree(obj) {
  obj.traverse?.((o) => {
    o.geometry?.dispose?.();
    const mats = Array.isArray(o.material) ? o.material : o.material ? [o.material] : [];
    for (const m of mats) {
      m.map?.dispose?.();
      m.dispose?.();
    }
  });
}

function makeChevronTexture() {
  const c = makeCanvas(128, 128);
  const g = c.getContext("2d");
  g.clearRect(0, 0, 128, 128);
  g.strokeStyle = "#d9431f";
  g.lineWidth = 18;
  g.lineCap = "round";
  g.lineJoin = "round";
  for (const x of [36, 78]) {
    g.beginPath();
    g.moveTo(x - 18, 22);
    g.lineTo(x + 22, 64);
    g.lineTo(x - 18, 106);
    g.stroke();
  }
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

function makeStreakTexture() {
  const c = makeCanvas(64, 16);
  const g = c.getContext("2d");
  const grd = g.createLinearGradient(0, 0, 64, 0);
  grd.addColorStop(0.0, "rgba(255,255,255,0.0)");
  grd.addColorStop(0.25, "rgba(255,255,255,0.85)");
  grd.addColorStop(0.85, "rgba(255,255,255,1.0)");
  grd.addColorStop(1.0, "rgba(255,255,255,0.0)");
  g.fillStyle = grd;
  g.fillRect(0, 3, 64, 10);
  return new THREE.CanvasTexture(c);
}

export function makeRibbonTexture() {
  const c = makeCanvas(64, 256);
  const g = c.getContext("2d");
  g.clearRect(0, 0, 64, 256);
  // Two staggered rising wind wisps + subtle upward chevron per repeat (with clear open gaps)
  for (const [y0, h, x] of [
    [24, 72, 22],
    [146, 68, 42],
  ]) {
    const grd = g.createLinearGradient(0, y0 + h, 0, y0);
    grd.addColorStop(0.0, "rgba(224,242,254,0.0)");
    grd.addColorStop(0.35, "rgba(224,242,254,0.55)");
    grd.addColorStop(0.75, "rgba(255,255,255,0.85)");
    grd.addColorStop(1.0, "rgba(255,255,255,0.0)");
    g.strokeStyle = grd;
    g.lineWidth = 6;
    g.lineCap = "round";
    g.beginPath();
    g.moveTo(x, y0 + h);
    g.bezierCurveTo(x - 7, y0 + h * 0.65, x + 7, y0 + h * 0.35, x, y0);
    g.stroke();
    // Tiny soft upward chevron at top of gust
    g.strokeStyle = "rgba(255,255,255,0.6)";
    g.lineWidth = 3.5;
    g.beginPath();
    g.moveTo(x - 8, y0 + 18);
    g.lineTo(x, y0 + 8);
    g.lineTo(x + 8, y0 + 18);
    g.stroke();
  }
  const tex = new THREE.CanvasTexture(c);
  tex.wrapT = THREE.RepeatWrapping;
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

function paintDistanceBoard(canvas, meters) {
  const g = canvas.getContext("2d");
  const W = canvas.width;
  const H = canvas.height;
  g.clearRect(0, 0, W, H);
  // Warm signboard with crisp border and dark high-contrast numerals
  g.fillStyle = "#f7f3e8";
  g.fillRect(0, 0, W, H);
  g.strokeStyle = meters >= 100 && meters % 100 === 0 ? "#d9431f" : "#334155";
  g.lineWidth = 10;
  g.strokeRect(5, 5, W - 10, H - 10);
  g.fillStyle = meters >= 100 && meters % 100 === 0 ? "#b91c1c" : "#1e293b";
  g.font = "800 54px system-ui, -apple-system, sans-serif";
  g.textAlign = "center";
  g.textBaseline = "middle";
  g.fillText(`${Math.round(meters)}m`, W / 2, H / 2 + 2);
}

function makeArchGroup(width, height) {
  const g = new THREE.Group();
  // Soft sunlit terracotta & limestone hues that harmonize with range_look atmospheric haze at z = -58 m
  const brickMat = new THREE.MeshStandardMaterial({ color: 0xb98272, roughness: 0.94, fog: true });
  const trimMat = new THREE.MeshStandardMaterial({ color: 0xdcd6cb, roughness: 0.88, fog: true });
  const pierW = width * 0.22;
  const gap = width * 0.56;
  // Twin piers + top spandrel beam + crown cornice (clear viaduct silhouette behind bricks)
  for (const sx of [-1, 1]) {
    const pier = new THREE.Mesh(new THREE.BoxGeometry(pierW, height, 3.2), brickMat);
    pier.position.set(sx * (gap * 0.5 + pierW * 0.5), height * 0.5, 0);
    g.add(pier);
  }
  const crownH = height * 0.24;
  const beam = new THREE.Mesh(new THREE.BoxGeometry(width + 1.2, crownH, 3.4), brickMat);
  beam.position.set(0, height - crownH * 0.5, 0);
  const cap = new THREE.Mesh(new THREE.BoxGeometry(width + 2.4, 1.1, 4.0), trimMat);
  cap.position.set(0, height + 0.5, 0);
  // Warm limestone-and-terracotta stringcourse band (harmonizes with meadow palette)
  const stripe = new THREE.Mesh(
    new THREE.BoxGeometry(width + 1.5, 1.1, 3.6),
    new THREE.MeshStandardMaterial({ color: 0xc87b65, roughness: 0.86, fog: true })
  );
  stripe.position.set(0, height * 0.62, 0.1);
  // Arch soffit ring
  const arch = new THREE.Mesh(
    new THREE.TorusGeometry(gap * 0.5, pierW * 0.36, 8, 24, Math.PI),
    trimMat
  );
  arch.position.set(0, height - crownH, 0.3);
  g.add(beam, cap, stripe, arch);
  return g;
}

export function makeFanGroup(radius, height, ribbonTex) {
  const g = new THREE.Group();
  // A grate flush with the lane: the fan has no collider (the server's air only), so a body lies on
  // the lane over it. A box 0.22 m tall across the lane hid a limp Boop at 595 m on the Open Field
  // (2026-12-08). The look's dressed fan (range_look/flight.js) is flat too.
  const housing = new THREE.Mesh(
    new THREE.BoxGeometry(radius * 2.0, 0.03, 1.3),
    new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.45, metalness: 0.4 })
  );
  housing.position.set(0, 0.015, 0);
  const rim = new THREE.Mesh(
    new THREE.BoxGeometry(radius * 2.04, 0.02, 1.36),
    new THREE.MeshStandardMaterial({ color: 0x0ea5e9, roughness: 0.35 })
  );
  rim.position.set(0, 0.04, 0);
  g.add(housing, rim);

  // Subtle translucent column tint + animated rising vertical wind wisps
  const col = new THREE.Mesh(
    new THREE.PlaneGeometry(radius * 1.9, height),
    new THREE.MeshBasicMaterial({
      color: 0xbae6fd,
      transparent: true,
      opacity: 0.06,
      depthWrite: false,
      side: THREE.DoubleSide,
    })
  );
  col.position.set(0, height * 0.5, -0.4);
  g.add(col);

  const ribbons = [];
  const nRib = 8;
  for (let i = 0; i < nRib; i++) {
    const f = (i + 0.5) / nRib - 0.5;
    const mat = new THREE.MeshBasicMaterial({
      map: ribbonTex.clone(),
      color: i % 2 === 0 ? 0xf0f9ff : 0x7dd3fc,
      transparent: true,
      opacity: 0.45,
      depthWrite: false,
      side: THREE.DoubleSide,
    });
    mat.map.needsUpdate = true;
    mat.map.repeat.set(1, Math.max(2.0, height / 6.5));
    const rib = new THREE.Mesh(new THREE.PlaneGeometry(0.46, height * 0.96), mat);
    rib.position.set(f * radius * 1.75, height * 0.5, -0.35 + (i % 3 - 1) * 0.18);
    g.add(rib);
    ribbons.push({ mesh: rib, mat, phase: i * 0.37, speed: 0.85 + (i % 3) * 0.22 });
  }
  g.userData = { kind: "fan", radius, height, ribbons };
  return g;
}

function makeBouncerGroup(halfX, top) {
  const g = new THREE.Group();
  const w = halfX * 2.0;
  const h = Math.max(0.14, top);
  const base = new THREE.Mesh(
    new THREE.BoxGeometry(w, h * 0.55, 1.25),
    new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.6 })
  );
  base.position.set(0, h * 0.275, 0);
  const cushion = new THREE.Mesh(
    new THREE.BoxGeometry(w * 0.96, h * 0.55, 1.18),
    new THREE.MeshStandardMaterial({ color: 0x14b8a6, roughness: 0.35 })
  );
  cushion.position.set(0, h * 0.78, 0);
  const stripe = new THREE.Mesh(
    new THREE.BoxGeometry(w * 0.92, 0.04, 1.22),
    new THREE.MeshBasicMaterial({ color: 0xfef08a })
  );
  stripe.position.set(0, h * 1.03, 0);
  g.add(base, cushion, stripe);
  g.userData = { kind: "bouncer", halfX, top: h };
  return g;
}

function makeFieldPieceGroup(pc) {
  const g = new THREE.Group();
  const ang = Number(pc.angle) || 0;
  const L = Number(pc.length) || 1.0;
  const r = Number(pc.r) || 0.035;
  const prm = pc.params || {};
  g.position.set(Number(pc.pos[0]), Number(pc.pos[1]), 0);
  g.rotation.z = ang;
  if (pc.kind === "pad") {
    const base = new THREE.Mesh(
      new THREE.BoxGeometry(L, 2 * r, DEPTH * 0.95),
      new THREE.MeshStandardMaterial({ color: 0x2f3542, roughness: 0.7 })
    );
    const top = new THREE.Mesh(
      new THREE.BoxGeometry(L - 0.08, 0.05, DEPTH * 0.9),
      new THREE.MeshStandardMaterial({ color: prm.ramp ? 0xf59e0b : 0xf97316, roughness: 0.35 })
    );
    top.position.y = r + 0.015;
    g.add(base, top);
    if (prm.ramp && Math.abs(ang) > 0.04) {
      const dx = L * Math.cos(ang);
      const dy = L * Math.sin(ang);
      const shape = new THREE.Shape();
      shape.moveTo(-dx * 0.5, -Number(pc.pos[1]));
      shape.lineTo(dx * 0.5, -Number(pc.pos[1]));
      shape.lineTo(dx * 0.5, dy * 0.5 - 0.03);
      shape.lineTo(-dx * 0.5, -dy * 0.5 - 0.03);
      shape.closePath();
      const wedge = new THREE.Mesh(
        new THREE.ExtrudeGeometry(shape, { depth: DEPTH * 0.88, bevelEnabled: false }).translate(0, 0, -DEPTH * 0.44),
        new THREE.MeshStandardMaterial({ color: 0x7c5230, roughness: 0.9 })
      );
      wedge.rotation.z = -ang;
      g.add(wedge);
    }
  } else {
    const w = Math.max(2 * r, Number(prm.w) || 0.14);
    const side = Number(prm.side) || 0;
    const off = side ? side * (0.5 * w - r) : 0;
    const box = new THREE.Mesh(
      new THREE.BoxGeometry(L, w, DEPTH),
      new THREE.MeshStandardMaterial({ color: prm.mat === "wood" ? 0x9a6a3e : 0xbab6ad, roughness: 0.85 })
    );
    box.position.y = off;
    g.add(box);
    if (prm.ramp && Math.abs(ang) > 0.04) {
      // Triangular wedge under the ramp down to y = 0 (in world coordinates)
      const dx = L * Math.cos(ang);
      const dy = L * Math.sin(ang);
      const shape = new THREE.Shape();
      shape.moveTo(-dx * 0.5, -Number(pc.pos[1]));
      shape.lineTo(dx * 0.5, -Number(pc.pos[1]));
      shape.lineTo(dx * 0.5, dy * 0.5 - 0.04);
      shape.lineTo(-dx * 0.5, -dy * 0.5 - 0.04);
      shape.closePath();
      const wedge = new THREE.Mesh(
        new THREE.ExtrudeGeometry(shape, { depth: DEPTH * 0.88, bevelEnabled: false }).translate(0, 0, -DEPTH * 0.44),
        new THREE.MeshStandardMaterial({ color: 0x7c5230, roughness: 0.9 })
      );
      wedge.rotation.z = -ang;
      g.add(wedge);
    }
  }
  return g;
}

export class RangeFlightView {
  /** @param {import("./range_view.js").RangeView} view */
  constructor(view) {
    this.view = view;
    this.group = new THREE.Group();
    this.group.name = "range-flight";
    view.group.add(this.group);

    this.courseGroup = new THREE.Group();
    this.group.add(this.courseGroup);

    this.fieldGroup = new THREE.Group();
    this.group.add(this.fieldGroup);

    this.level = null;
    this.rigX = 0;
    this.rigY = 0;
    this._time = 0;
    this._fans = [];
    this._fieldPool = [];
    this._fieldPoolSec = new Int32Array(FIELD_POOL).fill(-999);
    this._chevronTex = makeChevronTexture();
    this._ribbonTex = makeRibbonTexture();
    this._streakTex = makeStreakTexture();

    this._buildBoards();
    this._buildEndlessLane();
    this._buildWings();
    this._buildStreaks();
  }

  // ---- Distance boards along the lane (z = -1.35 m) ----
  _buildBoards() {
    this.boards = [];
    const postGeo = new THREE.BoxGeometry(0.06, 1.35, 0.06);
    const postMat = new THREE.MeshStandardMaterial({ color: 0x7c5230, roughness: 0.85 });
    const faceGeo = new THREE.BoxGeometry(0.95, 0.48, 0.05);
    for (let i = 0; i < BOARD_POOL; i++) {
      const g = new THREE.Group();
      const post = new THREE.Mesh(postGeo, postMat);
      post.position.y = 0.675;
      const canvas = makeCanvas(256, 128);
      const tex = new THREE.CanvasTexture(canvas);
      tex.colorSpace = THREE.SRGBColorSpace;
      const faceMat = new THREE.MeshBasicMaterial({ map: tex });
      const backMat = new THREE.MeshStandardMaterial({ color: 0x7c5230, roughness: 0.85 });
      const face = new THREE.Mesh(faceGeo, [backMat, backMat, backMat, backMat, faceMat, backMat]);
      face.position.set(0, 1.25, 0.03);
      g.add(post, face);
      g.visible = false;
      this.group.add(g);
      this.boards.push({ g, canvas, tex, meters: -1 });
    }
  }

  // ---- Seamless lane continuation past LookWorld's 900 m deck on endless Open Field ----
  _buildEndlessLane() {
    const g = new THREE.Group();
    const len = 480;
    const laneTex = (() => {
      const c = makeCanvas(128, 8);
      const ctx = c.getContext("2d");
      ctx.fillStyle = "#b48d62";
      ctx.fillRect(0, 0, 128, 8);
      ctx.fillStyle = "#a37d52";
      ctx.fillRect(64, 0, 64, 8);
      ctx.fillStyle = "#7a5a3c";
      ctx.fillRect(0, 0, 3, 8);
      const t = new THREE.CanvasTexture(c);
      t.wrapS = THREE.RepeatWrapping;
      t.repeat.set(len / 2, 1);
      t.colorSpace = THREE.SRGBColorSpace;
      return t;
    })();
    const deck = new THREE.Mesh(
      new THREE.BoxGeometry(len, 0.16, 1.6),
      new THREE.MeshStandardMaterial({ map: laneTex, roughness: 0.85 })
    );
    deck.position.y = -0.08;
    const kerbMat = new THREE.MeshStandardMaterial({ color: 0x9c4a36, roughness: 0.75 });
    const k1 = new THREE.Mesh(new THREE.BoxGeometry(len, 0.11, 0.09), kerbMat);
    k1.position.set(0, -0.065, -0.845);
    const k2 = new THREE.Mesh(new THREE.BoxGeometry(len, 0.11, 0.09), kerbMat);
    k2.position.set(0, -0.065, 0.845);
    g.add(deck, k1, k2);
    g.visible = false;
    this.group.add(g);
    this.endlessLane = g;
  }

  // ---- Glide Suit wings on Boop (swept airfoil extending along +/-Z from Boop's back/shoulders) ----
  _buildWings() {
    this.wingsGroup = new THREE.Group();
    this.wingsGroup.visible = false;
    // Local wing frame: +X = forward toward Boop's head, +Y = out from back (up when gliding belly-down),
    // +/-Z = left/right wingspan out along Boop's outstretched arms!
    const wingShape = new THREE.Shape();
    // Shape in (X = chord along body, Y = span -> rotated into +/-Z)
    wingShape.moveTo(0.14, 0.0);
    wingShape.lineTo(0.05, 0.54);
    wingShape.lineTo(-0.18, 0.46);
    wingShape.lineTo(-0.22, 0.0);
    wingShape.closePath();
    const geoBase = new THREE.ExtrudeGeometry(wingShape, { depth: 0.02, bevelEnabled: false }).translate(0, 0, -0.01);
    geoBase.rotateX(Math.PI * 0.5); // maps shape +Y span onto +Z (toward camera), thickness along Y!
    const geoL = geoBase;
    const geoR = geoBase.clone();
    geoR.scale(1, 1, -1); // -Z (away from camera)
    this.wingMat = new THREE.MeshStandardMaterial({ color: 0x38bdf8, roughness: 0.45, side: THREE.DoubleSide });
    this.wingTrimMat = new THREE.MeshStandardMaterial({ color: 0xd9431f, roughness: 0.45 });
    this.wingL = new THREE.Mesh(geoL, this.wingMat);
    this.wingR = new THREE.Mesh(geoR, this.wingMat);
    // Sleek wingtip strakes & dorsal fin so the side-view silhouette reads unmistakably as a glider!
    const tipGeo = new THREE.BoxGeometry(0.24, 0.026, 0.08);
    const tipL = new THREE.Mesh(tipGeo, this.wingTrimMat);
    tipL.position.set(-0.07, 0, 0.48);
    const tipR = new THREE.Mesh(tipGeo, this.wingTrimMat);
    tipR.position.set(-0.07, 0, -0.48);
    this.wingL.add(tipL);
    this.wingR.add(tipR);
    // Low dorsal keel / backpack spine on Boop's back (+Y)
    const pack = new THREE.Mesh(new THREE.BoxGeometry(0.26, 0.055, 0.14), this.wingTrimMat);
    pack.position.set(-0.02, 0.025, 0);
    this.wingsGroup.add(pack, this.wingL, this.wingR);
    this.group.add(this.wingsGroup);
    this._wingDeploy = 0;
  }

  // ---- 3-band slipstream air streaks around Boop ----
  _buildStreaks() {
    this.streakGroup = new THREE.Group();
    this.group.add(this.streakGroup);
    const geo = new THREE.PlaneGeometry(1, 0.045);
    this.streaks = [];
    for (let i = 0; i < STREAK_POOL; i++) {
      const mat = new THREE.MeshBasicMaterial({
        map: this._streakTex,
        color: 0xffffff,
        transparent: true,
        opacity: 0,
        depthWrite: false,
        fog: false,
      });
      const m = new THREE.Mesh(geo, mat);
      m.visible = false;
      m.renderOrder = 6;
      this.streakGroup.add(m);
      this.streaks.push({
        m,
        mat,
        phase: (i / STREAK_POOL) + ((i * 37) % 100) * 0.003,
        offY: (((i * 73) % 100) / 100 - 0.5) * 2.4,
        offZ: (((i * 41) % 100) / 100 - 0.5) * 0.9,
        band: i % 3,
      });
    }
  }

  /** Clean data interface called by RangeView.setLevel for any stage/course. */
  setLevel(level, rigX, rigY) {
    this.level = level;
    this.rigX = rigX;
    this.rigY = rigY;
    for (const ch of this.courseGroup.children.slice()) {
      this.courseGroup.remove(ch);
      disposeTree(ch);
    }
    for (const ch of this.fieldGroup.children.slice()) {
      this.fieldGroup.remove(ch);
      disposeTree(ch);
    }
    this._fans = [];
    this._fieldPool = [];
    this._fieldPoolSec.fill(-999);
    for (const b of this.boards) {
      b.g.visible = false;
      b.meters = -1;
    }
    this.endlessLane.visible = false;

    if (!level) return;

    // 1. Static course objects (Viaduct updraft fan, etc.)
    for (const o of level.objects || []) {
      const x = rigX + Number(o.x || 0);
      const z = Number(o.z || 0);
      if (o.kind === "fan") {
        const fg = makeFanGroup(Number(o.radius) || 4.5, Number(o.height) || 20.0, this._ribbonTex);
        fg.position.set(x, rigY, z);
        this.courseGroup.add(fg);
        this._fans.push(fg);
      } else if (o.kind === "bouncer") {
        const bg = makeBouncerGroup(Number(o.half_x) || 2.5, Number(o.top) || 0.22);
        bg.position.set(x, rigY, z);
        this.courseGroup.add(bg);
      }
    }

    // 2. Midground landmarks (Brick Viaduct archway, fan beacon)
    for (const lm of level.landmarks || []) {
      const x = rigX + Number(lm.x || 0);
      const z = Number(lm.z || -58);
      if (lm.kind === "viaduct_arch") {
        const ag = makeArchGroup(Number(lm.width) || 16.0, Number(lm.height) || 24.0);
        ag.position.set(x, rigY - 0.1, z);
        this.courseGroup.add(ag);
      } else if (lm.kind === "fan_beacon") {
        const h = Number(lm.height) || 18.0;
        const bg = new THREE.Group();
        const pole = new THREE.Mesh(
          new THREE.CylinderGeometry(0.12, 0.22, h + 3.0, 8),
          new THREE.MeshStandardMaterial({ color: 0xd6cfc2, roughness: 0.75 })
        );
        pole.position.y = h * 0.5 - 1.5;
        const flag = new THREE.Mesh(
          new THREE.BoxGeometry(3.4, 1.3, 0.18),
          new THREE.MeshBasicMaterial({ color: 0x0ea5e9 })
        );
        flag.position.set(1.7, h - 1.4, 0);
        bg.add(pole, flag);
        bg.position.set(x, rigY, z);
        this.courseGroup.add(bg);
      }
    }

    // 3. Painted dive-zone deck marks (flush on lane, zero text)
    for (const mk of level.ground_marks || []) {
      if (mk.kind === "dive_chevron") {
        const m = new THREE.Mesh(
          new THREE.PlaneGeometry(2.6, 1.35),
          new THREE.MeshBasicMaterial({ map: this._chevronTex, transparent: true, depthWrite: false, opacity: 0.9 })
        );
        m.rotation.x = -Math.PI / 2;
        m.position.set(rigX + Number(mk.x || 0), rigY + 0.008, 0);
        m.renderOrder = 2;
        this.courseGroup.add(m);
      }
    }

    // 4. Endless Open Field repeating section pool
    if (level.endless && Array.isArray(level.field_templates) && level.field_templates.length > 0) {
      for (let i = 0; i < FIELD_POOL; i++) {
        const slot = new THREE.Group();
        slot.visible = false;
        this.fieldGroup.add(slot);
        this._fieldPool.push({ group: slot, tplIdx: -1, fans: [] });
      }
    }
  }

  _populateFieldSlot(slot, secIdx) {
    const tpls = this.level.field_templates;
    const tplIdx = ((secIdx % tpls.length) + tpls.length) % tpls.length;
    const baseX = this.rigX + Number(this.level.field_start_x_m || 40) + secIdx * Number(this.level.field_section_m || 120);
    if (slot.tplIdx !== tplIdx) {
      for (const ch of slot.group.children.slice()) {
        slot.group.remove(ch);
        disposeTree(ch);
      }
      slot.fans = [];
      const tpl = tpls[tplIdx];
      for (const pc of tpl.pieces || []) {
        slot.group.add(makeFieldPieceGroup(pc));
      }
      for (const o of tpl.objects || []) {
        if (o.kind === "fan") {
          const fg = makeFanGroup(Number(o.radius) || 5.5, Number(o.height) || 26.0, this._ribbonTex);
          fg.position.set(Number(o.x || 0), 0, Number(o.z || 0));
          slot.group.add(fg);
          slot.fans.push(fg);
        } else if (o.kind === "bouncer") {
          const bg = makeBouncerGroup(Number(o.half_x) || 3.5, Number(o.top) || 0.22);
          bg.position.set(Number(o.x || 0), 0, Number(o.z || 0));
          slot.group.add(bg);
        }
      }
      slot.tplIdx = tplIdx;
    }
    slot.group.position.set(baseX, this.rigY, 0);
    slot.group.visible = secIdx >= 0;
  }

  clearFx() {
    for (const s of this.streaks) {
      s.m.visible = false;
      s.mat.opacity = 0;
    }
  }

  /**
   * Per-frame update called from RangeView.update.
   * @param {number} dt
   * @param {number[]} com
   * @param {number[]} vel
   * @param {number} camX
   * @param {boolean} hold
   * @param {number} glideTier
   * @param {boolean} inFlight
   */
  update(dt, com, vel, camX, hold, glideTier, inFlight) {
    this._time += dt;
    const lv = this.level;

    // 1. Animate updraft fan ribbons
    const allFans = this._fans.slice();
    for (const slot of this._fieldPool) {
      if (slot.group.visible) allFans.push(...slot.fans);
    }
    for (const fg of allFans) {
      for (const rb of fg.userData.ribbons || []) {
        rb.mat.map.offset.y = -(this._time * rb.speed + rb.phase);
      }
    }

    // 2. Update repeating Open Field sections + seamless lane continuation
    if (lv?.endless && this._fieldPool.length) {
      const startX = Number(lv.field_start_x_m || 40);
      const secLen = Number(lv.field_section_m || 120);
      const relX = camX - this.rigX;
      const secC = Math.max(0, Math.floor((relX - startX) / secLen));
      // The Far Field: the launch yard has ``field_sections`` sections, then its own ground comes
      // (his track, 2026-12-10: a yard of 0 sections has no course pieces: his machine stands there)
      const yard = lv.field_sections != null && Number(lv.field_sections) >= 0 ? Number(lv.field_sections) : Infinity;
      for (let i = 0; i < FIELD_POOL; i++) {
        const sec = secC + (i - 2);
        const want = sec < yard ? sec : -1;
        if (this._fieldPoolSec[i] !== want) {
          this._fieldPoolSec[i] = want;
          this._populateFieldSlot(this._fieldPool[i], want);
        }
      }
      if (camX > 500) {
        this.endlessLane.visible = true;
        this.endlessLane.position.set(Math.round(camX / 2) * 2, this.rigY + 0.001, 0);
      } else {
        this.endlessLane.visible = false;
      }
    }

    // 3. Distance boards along the lane (for Viaduct and Open Field)
    const step = Number(lv?.board_every_m || 0);
    if (step > 0) {
      // The Far Field has landmarks, not boards: the boards stand in the launch yard only
      const yardM = Number(lv.field_sections) > 0 ? Number(lv.field_start_x_m || 40) + Number(lv.field_sections) * Number(lv.field_section_m || 120) : 1e9;
      const maxX = lv.endless ? yardM : Number(lv.size?.[0] || 165);
      const relCam = camX - this.rigX;
      const halfSpan = Math.max(60, 0.6 * (this.view.frame?.w || 10));
      const k0 = Math.max(1, Math.floor((relCam - halfSpan) / step));
      for (let i = 0; i < BOARD_POOL; i++) {
        const b = this.boards[i];
        const m = (k0 + i) * step;
        if (m <= maxX + 1) {
          if (b.meters !== m) {
            b.meters = m;
            paintDistanceBoard(b.canvas, m);
            b.tex.needsUpdate = true;
          }
          b.g.position.set(this.rigX + m, this.rigY, -1.35);
          b.g.visible = true;
        } else {
          b.g.visible = false;
        }
      }
    }

    // 4. Glide Suit wings on Boop (mounted along back/shoulders, spanning +/-Z with dihedral)
    const showWings = Boolean(glideTier > 0 && com && this.view.parts?.surf?.length > 0 && inFlight);
    this.wingsGroup.visible = showWings;
    if (showWings) {
      const targetDeploy = hold ? 1.0 : 0.18;
      this._wingDeploy += (targetDeploy - this._wingDeploy) * Math.min(1, dt * 14);
      const cw = this.view._centW;
      const tx = cw[3] || com[0];
      const ty = cw[4] || com[1];
      const tz = cw[5] || com[2];
      const hx = cw[0] || com[0];
      const hy = cw[1] || (com[1] + 0.15);
      const ux = hx - tx;
      const uy = hy - ty;
      // Forward axis (+X of wingsGroup) aligns with torso -> head!
      const pitch = Math.hypot(ux, uy) > 1e-4 ? Math.atan2(uy, ux) : 0;
      // Offset gently onto Boop's back (+Y in wing frame = (-sin(pitch), cos(pitch)))
      // His drawn size: the Far Field draws him bigger as the frame grows, and the wings grow with
      // him (at true size they hide inside his body)
      const G = matrixSize(this.view.bodyM);
      const backOff = 0.09 * G;
      this.wingsGroup.position.set(tx - Math.sin(pitch) * backOff, ty + Math.cos(pitch) * backOff, tz);
      this.wingsGroup.rotation.set(0, 0, pitch);
      this.wingsGroup.scale.setScalar(G);
      const sc = glideTier >= 3 ? 1.38 : glideTier >= 2 ? 1.15 : 0.85;
      const openSpan = sc * (0.28 + 0.85 * this._wingDeploy);
      const openChord = sc * (0.72 + 0.36 * this._wingDeploy);
      this.wingL.scale.set(openChord, 1, openSpan);
      this.wingR.scale.set(openChord, 1, openSpan);
      // Slight upward dihedral when deployed (~22 deg) so the wings read cleanly in side view!
      // When tucked, fold back tightly along torso.
      const dihedral = 0.22 + 0.24 * this._wingDeploy;
      this.wingL.rotation.set(-dihedral, -(1 - this._wingDeploy) * 0.85, 0);
      this.wingR.rotation.set(dihedral, (1 - this._wingDeploy) * 0.85, 0);
      this.wingTier = glideTier; // the look reads it (range_look/flight.js)
      this.wingMat.color.setHex(glideTier >= 3 ? 0x8b5cf6 : glideTier >= 2 ? 0x38bdf8 : 0xf5e6c8);
      this.wingTrimMat.color.setHex(glideTier >= 3 ? 0xfacc15 : glideTier >= 2 ? 0xd9431f : 0xf59e0b);
    }

    // 5. 3-band slipstream air streaks around Boop (pure world speed feel, zero camera motion)
    const vx = Number(vel?.[0]) || 0;
    const vy = Number(vel?.[1]) || 0;
    const sp = Math.hypot(vx, vy);
    if (!inFlight || !com || sp < 7.0) {
      for (const s of this.streaks) s.m.visible = false;
      return;
    }
    const dirX = vx / sp;
    const dirY = vy / sp;
    const perpX = -dirY;
    const perpY = dirX;
    const angle = Math.atan2(dirY, dirX);
    // Band thresholds: 7-14 m/s light breeze, 14-21 m/s crisp smash band, >21 m/s warm amber rush
    const intense = Math.min(1, (sp - 7.0) / 18.0);
    const activeCount = Math.round(8 + intense * (STREAK_POOL - 8));
    const hot = sp >= 21.0;
    const mid = sp >= 14.0;
    const hex = hot ? 0xfbbf24 : mid ? 0xffffff : 0xe0f2fe;
    const baseLen = 0.35 + intense * 2.15;
    const baseAlpha = hot ? 0.82 : mid ? 0.62 : 0.32;
    const flowRate = 1.6 + sp * 0.14;

    for (let i = 0; i < STREAK_POOL; i++) {
      const s = this.streaks[i];
      if (i >= activeCount) {
        s.m.visible = false;
        continue;
      }
      const p = (this._time * flowRate + s.phase) % 1.0;
      const along = (0.45 - p) * (2.6 + intense * 3.8);
      const lat = s.offY * (hold ? 1.15 : 0.82);
      s.m.position.set(
        com[0] + dirX * along + perpX * lat,
        com[1] + dirY * along + perpY * lat,
        (com[2] || 0) + s.offZ
      );
      s.m.rotation.set(0, 0, angle);
      const len = baseLen * (0.7 + 0.55 * (s.band / 2));
      s.m.scale.set(len, hot ? 1.35 : 1.0, 1);
      s.mat.color.setHex(i % 4 === 0 && hot ? 0xfff7ed : hex);
      s.mat.opacity = baseAlpha * Math.sin(p * Math.PI);
      s.m.visible = true;
    }
  }
}
