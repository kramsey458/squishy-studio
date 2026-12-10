/**
 * The Range's rigs in three.js (docs/RANGE.md sections 4, 5 and 8).
 *
 * - A stage's rig from HELLO.range.levels: planks, barriers, a bell, foam and a bounce pad, built
 *   from the same piece rows as the server's collision (server/range_pieces.py). A barrier carries
 *   its need and its best hit as a painted bar on its face: no numbers.
 * - The launchers: the Sling (a fork and a band) and the Spring Cannon (a barrel on a base).
 * - The aim (a live stub) and the ghost of the last pull (a 1.5 m stub at the launcher: grey for a
 *   run that was too soft, red for a knock-out or a pop, green for a clear).
 * - A barrier breaks into debris (no physics on the server: the pieces only fall and settle).
 * - Gear on Boop: the helmet on the head, the chest pad on the torso and the pelvis, the kneepads
 *   on the legs, from the centres of Boop's parts each frame. Tier 1 is orange, tier 2 blue.
 * - A part warms from 50 to 100 percent of its limit (a glow on the part), gear sparks from 75
 *   percent, a knock-out shows stars around the head, a pop a puff at the limb.
 *
 * Nothing here moves the camera. No text is drawn in the world.
 */

import * as THREE from "../vendor/three/three.module.min.js";
import {
  AIM,
  AIM_ARROW,
  BEATS,
  BOOP_MARK,
  CANNON,
  CANNON_RIG,
  DEBRIS,
  LAYERS,
  SEAT,
  SLING_FORK,
  SLING_POUCH,
  aimArc,
  aimArrow,
  applyMatrix,
  matrixSize,
  arrowShape,
  bandCurvePoints,
  cannonLift,
  cannonRigFrame,
  debrisChunks,
  ghostKind,
  layerHalfWidth,
  layerSlots,
  partCentroids,
  pouchInnerU,
  pouchParamsAt,
  recoilAt,
  seatPose,
  slingRigFrame,
  slotHash,
  warmth,
  whipAt,
} from "./range_logic.js";
import { dangerAt } from "./range_gauge.js";
import { createRangeLook } from "./range_look/index.js";
import { partLocalTriangles } from "./range_look/hurt.js";
import { RangeFlightView } from "./range_flight_view.js";
import { RangeSlabsView } from "./range_slabs.js";
import { WreckView } from "./wreck_view.js";
import { RangeFarView } from "./range_far_view.js";
import { stretchMatrix } from "./range_far.js";

const DEPTH = 1.0; // m: the depth of the rig's pieces across the lane
const GROUND_BACK = 120;
// In front of the lane: the floor stands at 30 to 40 percent of the view's height and the camera looks down
// a little (range_logic LENS), so the ground shows to about 1.6 view heights in front of the lane (a
// view zoomed far out: 100 m and more)
const GROUND_FRONT = 400;
const LAYER = LAYERS; // the parallax layers (range_logic.js)
const POUCH_NV = 11;
const POUCH_NZ = 13;
const BAND_SEGS = 14;
const BAND_RING = 8;
const PENNANT_COL = [0xf59e0b, 0x2f6fd6, 0xdc6b9a, 0x16a34a, 0x8b5cf6, 0xef6c3a, 0x0ea5a4];
const DEBRIS_MAX = DEBRIS.pool;
const SPARK_MAX = 96;

const MAT_COL = Object.freeze({
  cardboard: 0xc9a46b,
  glass: 0xa9d8ee,
  brick: 0xa4503b,
  wood: 0x9a6a3e,
  concrete: 0xbab6ad,
  steel: 0x6b7683,
  brass: 0xd8a93b,
  foam: 0xf3b3c9,
  rubber: 0x2f3542,
});
// Each tier has its own colour on Boop, so that a buy shows on the next run: amber, a clear blue
// (dark gear hid Boop), then steel.
const TIER_COL = [0x000000, 0xf59e0b, 0x2f6fd6, 0xdfe6ee];
const LAUNCHER_TIER_COL = [0xdc2626, 0xf59e0b, 0x2f6fd6, 0xdfe6ee, 0x7c3aed]; // the band: red, amber, blue, steel, violet
const GHOST_COL = Object.freeze({ soft: 0x8b93a1, hurt: 0xdc2626, clear: 0x16a34a });
// The live aim: one white arrow with a dark rim (AIM_ARROW); the ghost of the last pull: small plain
// dots in its result's colour, faint, and hidden while a live drag shows the arrow
const GHOST_DOTS = Object.freeze({ n: 14, r: 0.017, alpha: 0.5 });
const ARROW_MAX_V = 2 * (AIM_ARROW.maxPts + 1) + 3;
// The bands' strain: from STRAIN.from of a full pull they warm toward a hot colour and tremble
// (the bands only: never Boop, the launcher's frame or the camera)
// (toward white-hot: no band tier is that colour; at most warmMax of the way and thinMin of the
// width, so the stretched bands still read on the light ground at a full pull)
const STRAIN = Object.freeze({ from: 0.8, hot: 0xfff4d6, warmMax: 0.15, trembleM: 0.004, hz: 23, thinMin: 0.75, plain: 0.35 });
// Boop's face in the seat (2026-12-08): a small worry grows with the pull, and fear starts where
// the launcher's hurt zone starts to come near (range_gauge.js dangerAt). In the hurt zone the
// fear is whole. With no zone from the server: the worry grows over the whole pull, as before.
const BRACE = Object.freeze({ from: 0.12, span: 0.8, top: 0.95, calm: 0.4, fear0: 0.55 });

function makeCanvas(w, h) {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  return c;
}

function glowTexture() {
  const c = makeCanvas(64, 64);
  const g = c.getContext("2d");
  const grd = g.createRadialGradient(32, 32, 1, 32, 32, 31);
  grd.addColorStop(0, "rgba(255,255,255,1)");
  grd.addColorStop(0.45, "rgba(255,255,255,0.55)");
  grd.addColorStop(1, "rgba(255,255,255,0)");
  g.fillStyle = grd;
  g.fillRect(0, 0, 64, 64);
  return new THREE.CanvasTexture(c);
}

function hillGeometry(width, height, seed) {
  const shape = new THREE.Shape();
  shape.moveTo(-width / 2, 0);
  const n = 48;
  for (let i = 0; i <= n; i++) {
    const t = i / n;
    const y = height * (0.55 + 0.25 * Math.sin(t * 6.1 + seed) + 0.15 * Math.sin(t * 13.7 + seed * 2.3));
    shape.lineTo((t - 0.5) * width, Math.max(0.05 * height, y));
  }
  shape.lineTo(width / 2, 0);
  shape.lineTo(-width / 2, 0);
  return new THREE.ShapeGeometry(shape);
}

/** Hills that repeat every ``period`` metres (so a shift by a whole period does not show). */
function periodicHills(width, period, height, seed) {
  const shape = new THREE.Shape();
  shape.moveTo(-width / 2, 0);
  const n = Math.round((width / period) * 64);
  const w = (2 * Math.PI) / period;
  for (let i = 0; i <= n; i++) {
    const x = -width / 2 + (i / n) * width;
    const y = height * (0.55 + 0.25 * Math.sin(w * x + seed) + 0.15 * Math.sin(3 * w * x + seed * 2.3) + 0.07 * Math.sin(5 * w * x + seed * 0.7));
    shape.lineTo(x, Math.max(0.05 * height, y));
  }
  shape.lineTo(width / 2, 0);
  shape.lineTo(-width / 2, 0);
  return new THREE.ShapeGeometry(shape);
}

/** A cut-paper cloud (three bumps on a flat base), as a canvas texture. */
function cloudTexture() {
  const c = makeCanvas(256, 96);
  const g = c.getContext("2d");
  g.fillStyle = "rgba(255,255,255,0.92)";
  g.beginPath();
  g.ellipse(70, 62, 52, 26, 0, 0, Math.PI * 2);
  g.ellipse(128, 48, 62, 38, 0, 0, Math.PI * 2);
  g.ellipse(190, 62, 50, 24, 0, 0, Math.PI * 2);
  g.fill();
  g.fillRect(30, 62, 200, 22);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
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

/** A bell's profile for a lathe (axis along y before the turn): the mouth at y = 0. */
function bellGeometry(height, mouthR) {
  const pts = [];
  const n = 14;
  for (let i = 0; i <= n; i++) {
    const t = i / n;
    const r = mouthR * (0.42 + 0.58 * Math.pow(1 - t, 1.6)) + 0.04 * Math.sin(t * Math.PI);
    pts.push(new THREE.Vector2(Math.max(0.02, t < 0.06 ? mouthR * 1.04 : r), t * height));
  }
  pts.push(new THREE.Vector2(0.001, height));
  return new THREE.LatheGeometry(pts, 32);
}

export class RangeView {
  /** @param {import("./scene.js").StudioScene} studio */
  constructor(studio) {
    this.studio = studio;
    this.group = new THREE.Group();
    this.group.name = "range";
    this.group.visible = false;
    studio.scene.add(this.group);
    this.rigGroup = new THREE.Group();
    this.group.add(this.rigGroup);
    this.rigX = 0;
    this.rigY = 0;
    this.level = null;
    this.items = new Map(); // piece id -> {kind, key, mesh, bar, need, best, broken, mat, ...}
    this.byKey = new Map();
    this.glow = glowTexture();
    this._savedBg = null;
    this.parts = { names: [], core: [], surf: new Uint8Array(0) };
    this._cent = new Float64Array(7 * 3);
    this._centW = new Float64Array(7 * 3); // as drawn: with the seat's render transform
    this._counts = new Int32Array(7);
    this._radius = new Float64Array(7).fill(0.08);
    this._radiusReady = false;
    this.gearLv = { helmet: 0, kneepads: 0, chestpad: 0 };
    this.warm = new Float64Array(7);
    this.koT = -1;
    this.popPart = -1;
    this.popT = -1;
    this._buildWorld();
    this._buildLaunchers();
    this._buildGear();
    this._buildFx();
    this.flight = new RangeFlightView(this);
    this.slabs = new RangeSlabsView(this);
    this.wreck = new WreckView(this.group, this.glow); // the wrecking courses' blocks (client/src/wreck_view.js)
    this.farField = new RangeFarView(this); // the Far Field's bands, catchers, rail and landmarks
    // The look (client/src/range_look/): it dresses what this view builds and draws the world round it
    this.look = createRangeLook(this);
  }

  // ---------------------------------------------------------------------------
  // The world around the rigs
  // ---------------------------------------------------------------------------

  _buildWorld() {
    const floorY = this.studio.roomMin[1];
    const ground = new THREE.Mesh(
      new THREE.PlaneGeometry(1600, GROUND_BACK + GROUND_FRONT),
      new THREE.MeshStandardMaterial({ color: 0xd5e2c3, roughness: 0.95 })
    );
    ground.rotation.x = -Math.PI / 2;
    ground.position.set(150, floorY - 0.003, (GROUND_FRONT - GROUND_BACK) / 2);
    ground.receiveShadow = true;
    this.group.add(ground);
    this.ground = ground;
    // The lane: a mat of 1 m boards in two tones with a seam, so that a slide or a roll shows its speed
    const laneTex = (() => {
      const c = makeCanvas(128, 8);
      const g = c.getContext("2d");
      g.fillStyle = "#ece7d8";
      g.fillRect(0, 0, 128, 8);
      g.fillStyle = "#e0d9c5";
      g.fillRect(64, 0, 64, 8);
      g.fillStyle = "#c9c0a8";
      g.fillRect(0, 0, 2, 8);
      const t = new THREE.CanvasTexture(c);
      t.wrapS = THREE.RepeatWrapping;
      t.repeat.set(400, 1); // 800 m: a repeat is 2 m
      t.colorSpace = THREE.SRGBColorSpace;
      return t;
    })();
    const lane = new THREE.Mesh(
      new THREE.PlaneGeometry(800, DEPTH + 0.4),
      new THREE.MeshStandardMaterial({ color: 0xffffff, map: laneTex, roughness: 0.9 })
    );
    lane.rotation.x = -Math.PI / 2;
    lane.position.set(150, floorY - 0.001, 0);
    lane.receiveShadow = true;
    this.group.add(lane);
    this.lane = lane;
    // Layer 3: birch posts every 5 m with a tick each metre of height (no numbers), and a taller
    // post with a pennant every 25 m: a high lob shows its height and a fast flight its speed
    {
      const L = LAYER.posts;
      this.postZ = -L.z;
      const postGeo = new THREE.BoxGeometry(0.06, 9, 0.06);
      const tickGeo = new THREE.BoxGeometry(0.24, 0.03, 0.03);
      const halfGeo = new THREE.BoxGeometry(0.12, 0.02, 0.02);
      const mk = (geo, col, n) => {
        const m = new THREE.InstancedMesh(geo, new THREE.MeshStandardMaterial({ color: col, roughness: 0.85 }), n);
        m.frustumCulled = false;
        m.count = 0;
        this.group.add(m);
        return m;
      };
      this.postMesh = mk(postGeo, 0xd2cbbb, L.pool);
      this.tickMesh = mk(tickGeo, 0x8c8474, L.pool * 8);
      this.halfMesh = mk(halfGeo, 0xa79f8e, L.pool * 8);
      this.posts = this.postMesh;
      const pennantShape = new THREE.Shape();
      pennantShape.moveTo(0, 0);
      pennantShape.lineTo(0.9, -0.28);
      pennantShape.lineTo(0, -0.56);
      pennantShape.lineTo(0, 0);
      const swallow = new THREE.Shape();
      swallow.moveTo(0, 0);
      swallow.lineTo(0.9, 0);
      swallow.lineTo(0.62, -0.28);
      swallow.lineTo(0.9, -0.56);
      swallow.lineTo(0, -0.56);
      swallow.lineTo(0, 0);
      const pgeo = [new THREE.ShapeGeometry(pennantShape), new THREE.ShapeGeometry(swallow)];
      const tallGeo = new THREE.BoxGeometry(0.1, 9.2, 0.1);
      const tallMat = new THREE.MeshStandardMaterial({ color: 0xb08a5a, roughness: 0.8 });
      this.pennants = Array.from({ length: Math.ceil(L.pool / L.pennantEvery) + 2 }, () => {
        const g = new THREE.Group();
        const post = new THREE.Mesh(tallGeo, tallMat);
        post.position.y = 4.6;
        const flags = pgeo.map((geo) => {
          const f = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.7, side: THREE.DoubleSide }));
          f.position.set(0.045, 2.75, 0.03);
          g.add(f);
          return f;
        });
        g.add(post);
        g.userData = { flags };
        g.visible = false;
        this.group.add(g);
        return g;
      });
    }
    // Layer 2: low craft cut-outs (paper pines, round paper bushes, studio hills) every 30 to 40 m.
    // No arch: on the stage of the cardboard door a pale arch read as the door, faded (the owner's
    // screenshot, 2026-12-07).
    {
      const pine = new THREE.Shape();
      pine.moveTo(-1.6, 1.2);
      pine.lineTo(0, 6.5);
      pine.lineTo(1.6, 1.2);
      pine.lineTo(0.25, 1.2);
      pine.lineTo(0.25, 0);
      pine.lineTo(-0.25, 0);
      pine.lineTo(-0.25, 1.2);
      pine.lineTo(-1.6, 1.2);
      // A bush: three lobes on a flat base
      const bush = new THREE.Shape();
      bush.moveTo(-3.2, 0);
      bush.absarc(-1.9, 1.3, 1.4, Math.PI * 1.05, Math.PI * 0.35, true);
      bush.absarc(0.1, 2.0, 1.8, Math.PI * 0.85, Math.PI * 0.15, true);
      bush.absarc(2.0, 1.2, 1.3, Math.PI * 0.6, -Math.PI * 0.05, true);
      bush.lineTo(3.2, 0);
      bush.lineTo(-3.2, 0);
      const bump = new THREE.Shape();
      bump.moveTo(-7, 0);
      bump.absellipse(0, 0, 7, 3.2, Math.PI, 0, true);
      bump.lineTo(-7, 0);
      const geos = [new THREE.ShapeGeometry(pine), new THREE.ShapeGeometry(bush), new THREE.ShapeGeometry(bump)];
      const cols = [0xb9cfac, 0xb3cba3, 0xc3d6b6];
      this.mids = Array.from({ length: LAYER.mid.pool }, () => {
        const g = new THREE.Group();
        const kinds = geos.map((geo, i) => {
          const m = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color: cols[i], fog: false }));
          g.add(m);
          return m;
        });
        g.userData = { kinds };
        g.visible = false;
        this.group.add(g);
        return g;
      });
    }
    // Layer 1: far hills (one long strip that repeats every 200 m) and high paper clouds
    this.far = new THREE.Group();
    const H = LAYER.hills;
    const far1 = new THREE.Mesh(periodicHills(H.width, H.period, 26, 1.3), new THREE.MeshBasicMaterial({ color: 0xc4d6cc, fog: false }));
    far1.position.set(0, floorY - 2, -H.z);
    const far2 = new THREE.Mesh(periodicHills(H.width, H.period / 2, 9, 4.1), new THREE.MeshBasicMaterial({ color: 0xbcd3b0, fog: false }));
    far2.position.set(0, floorY - 1, -H.z + 8);
    this.far.add(far1, far2);
    this.group.add(this.far);
    const cloudTex = cloudTexture();
    this.clouds = Array.from({ length: LAYER.clouds.pool }, () => {
      const m = new THREE.Mesh(
        new THREE.PlaneGeometry(1, 0.375),
        new THREE.MeshBasicMaterial({ map: cloudTex, transparent: true, depthWrite: false, fog: false, color: 0xf8fafc })
      );
      m.visible = false;
      this.group.add(m);
      return m;
    });
    this.frame = { cx: 0, w: 12, h: 6.75, fov: 22 };
    this.hemi = new THREE.HemisphereLight(0xeef5ff, 0xb9c7a5, 0.6);
    this.group.add(this.hemi);
    this.sun = new THREE.DirectionalLight(0xffffff, 0.9);
    this.sun.position.set(-6, 14, 10);
    this.group.add(this.sun);
    this.group.add(this.sun.target);
  }

  setOn(on) {
    this.group.visible = on;
    const wall = this.studio.roomRightWall;
    if (wall) wall.visible = !on;
    const sticky = this.studio.stickyMeshes?.get(3);
    if (sticky && on) sticky.visible = false;
    if (on) {
      if (this._savedBg == null) this._savedBg = this.studio.scene.background;
      this.studio.scene.background = new THREE.Color(0xcfe3f4);
    } else if (this._savedBg != null) {
      this.studio.scene.background = this._savedBg;
      this._savedBg = null;
    }
    if (!on) {
      this.clearFx();
      this._clearFallbackLimbs();
      this.freeBody();
    }
    this.look?.setOn(on);
  }

  configure(hello) {
    const r = hello?.range;
    if (!r) return;
    this.hello = r;
    if (r.seat) {
      this.seat = {
        sling: { ...SEAT.sling, ...(r.seat.sling || {}) },
        cannon: { ...SEAT.cannon, ...(r.seat.cannon || {}) },
        fork: { ...SLING_FORK, ...(r.seat.fork || {}) },
        pouch: { ...SLING_POUCH, ...(r.seat.pouch || {}) },
        cannon_rig: { ...CANNON_RIG, ...(r.seat.cannon_rig || {}) },
        clear_m: Number.isFinite(Number(r.seat.clear_m)) ? Number(r.seat.clear_m) : SEAT.clear_m,
        com_h_m: Number.isFinite(Number(r.seat.com_h_m)) ? Number(r.seat.com_h_m) : SEAT.com_h_m,
      };
    }
    const ss = r.sling_stroke_m;
    if (Array.isArray(ss) && ss.length) {
      this.strokes.sling = ss.map((x) => Number(Array.isArray(x) ? x[1] : x)); // [top speed, stroke] each tier
      if (r.sling_long && Number.isFinite(Number(r.sling_long.stroke_m))) {
        this.strokes.sling.push(Number(r.sling_long.stroke_m));
      }
    }
    if (Number.isFinite(Number(r.cannon?.stroke_m))) this.strokes.cannon = Number(r.cannon.stroke_m);
    const p = r.parts || {};
    this.parts = {
      names: Array.isArray(p.names) ? p.names : [],
      core: Array.isArray(p.core) ? p.core : [],
      gear: p.gear || {},
      surf: new Uint8Array(0),
    };
    this.setSurfParts(p.surf_part);
  }

  /**
   * The part of each surface vertex (one digit each): HELLO.range.parts.surf_part, or SCENE.range.surf_part
   * when the HELLO went out before the server had loaded Boop (the web preview). Only the gear and the
   * warmth use it: Boop's seat never waits for it.
   */
  setSurfParts(text) {
    const s = String(text || "");
    if (s.length === this.parts.surf.length && s.length > 0) return;
    const surf = new Uint8Array(s.length);
    for (let i = 0; i < s.length; i++) surf[i] = s.charCodeAt(i) - 48;
    this.parts.surf = surf;
    this._radiusReady = false;
  }

  // ---------------------------------------------------------------------------
  // A stage's rig
  // ---------------------------------------------------------------------------

  /** Build the rig of ``level`` (a HELLO.range.levels row) with its x = 0, y = 0 at world rigX, rigY. */
  setLevel(level, rigX, rigY) {
    const key = `${level?.key}|${rigX.toFixed(3)}|${rigY.toFixed(3)}`;
    if (key === this._levelKey) return;
    this._levelKey = key;
    this.level = level;
    this.rigX = rigX;
    this.rigY = rigY;
    for (const ch of this.rigGroup.children.slice()) {
      this.rigGroup.remove(ch);
      disposeTree(ch);
    }
    this.items.clear();
    this.byKey.clear();
    for (const pc of level?.pieces || []) this._addPiece(pc);
    const lx = rigX + Number(level?.launch?.[0] ?? 0);
    const ly = rigY + Number(level?.launch?.[1] ?? 0);
    this.launchAt = [lx, ly];
    this.launchers.position.set(lx, ly, 0);
    this.sun.position.set(lx - 6, ly + 14, 10);
    this.sun.target.position.set(lx + 8, rigY, 0);
    this.clearFx();
    this.setGhost(null);
    this.flight?.setLevel(level, rigX, rigY);
    this.look?.setLevel(level);
  }

  _material(mat, opts = {}) {
    const col = MAT_COL[mat] ?? 0xb0aca4;
    if (mat === "glass") {
      return new THREE.MeshStandardMaterial({ color: col, roughness: 0.08, metalness: 0.1, transparent: true, opacity: 0.42, depthWrite: false });
    }
    if (mat === "steel" || mat === "brass") return new THREE.MeshStandardMaterial({ color: col, roughness: 0.35, metalness: 0.6, ...opts });
    return new THREE.MeshStandardMaterial({ color: col, roughness: 0.85, metalness: 0.0, ...opts });
  }

  _addPiece(pc) {
    const x = this.rigX + Number(pc.pos[0]);
    const y = this.rigY + Number(pc.pos[1]);
    const ang = Number(pc.angle) || 0;
    const L = Number(pc.length) || 0.5;
    const r = Number(pc.r) || 0.025;
    const prm = pc.params || {};
    const mat = String(prm.mat || (pc.kind === "pad" ? "rubber" : pc.kind === "foam" ? "foam" : pc.kind === "plate" ? "steel" : "concrete"));
    const g = new THREE.Group();
    g.position.set(x, y, 0);
    g.rotation.z = ang;
    // need: the force that it needs now; needBase: its whole need; carry: the damage that it keeps (setNeeds)
    const item = { id: pc.id, key: pc.key, kind: pc.kind, group: g, mat, need: Number(prm.need_n) || 0, needBase: Number(prm.need_n) || 0, carry: 0, best: 0, broken: false, len: L };
    // (a plate is a steel wall that never breaks: the look of a plank, in steel)
    if (pc.kind === "plank" || pc.kind === "barrier" || pc.kind === "plate") {
      const w = Math.max(2 * r, Number(prm.w) || (pc.kind === "barrier" ? 0.24 : 2 * r));
      const side = Number(prm.side) || 0;
      // The block behind the face: along the normal (side 1) or against it (side -1); centred with no side
      const off = side ? side * (0.5 * w - r) : 0;
      const box = new THREE.Mesh(new THREE.BoxGeometry(L + (side ? 0 : 0), w, DEPTH), this._material(mat));
      box.position.y = off;
      box.castShadow = mat !== "glass";
      box.receiveShadow = true;
      g.add(box);
      item.mesh = box;
      if (pc.kind === "barrier") {
        if (mat === "brick" || mat === "wood" || mat === "cardboard") box.material.map = this._patternTexture(mat, L, w);
        item.bar = this._needBar(L, w, off);
        g.add(item.bar.mesh);
      }
    } else if (pc.kind === "target") {
      // The bell stands level whatever the piece's angle: it hangs from the top of the segment, its
      // mouth down, on a frame from the floor. Its swing turns about the top.
      g.rotation.z = 0;
      const H = L;
      const mouthR = Math.max(r * 1.4, 0.24 * L);
      const holder = new THREE.Group();
      holder.position.set(0, 0.5 * H, 0);
      const bell = new THREE.Mesh(bellGeometry(H, mouthR), this._material("brass", { side: THREE.DoubleSide }));
      bell.position.set(0, -H, 0);
      bell.castShadow = true;
      holder.add(bell);
      g.add(holder);
      const steel = this._material("steel");
      const top = 0.5 * H + 0.22;
      const floorOff = -(y - this.rigY);
      const post = new THREE.Mesh(new THREE.BoxGeometry(0.08, top - floorOff, 0.08), steel);
      post.position.set(mouthR + 0.35, 0.5 * (top + floorOff), -0.25);
      const arm = new THREE.Mesh(new THREE.BoxGeometry(mouthR + 0.43, 0.07, 0.07), steel);
      arm.position.set(0.5 * (mouthR + 0.35), top, -0.25);
      const hook = new THREE.Mesh(new THREE.BoxGeometry(0.04, 0.22, 0.04), steel);
      hook.position.set(0, 0.5 * H + 0.11, -0.1);
      g.add(post, arm, hook);
      const ring = new THREE.Mesh(
        new THREE.RingGeometry(0.85, 1.0, 48),
        new THREE.MeshBasicMaterial({ color: 0xfde68a, transparent: true, opacity: 0, depthWrite: false })
      );
      ring.visible = false;
      ring.position.set(x, y, DEPTH / 2 + 0.05);
      this.rigGroup.add(ring);
      item.mesh = bell;
      item.holder = holder;
      item.ring = ring;
      item.ringT = -1;
      item.bar = this._needBar(0.9, 0.12, 0, true);
      item.bar.mesh.position.set(0, top + 0.22, DEPTH / 2 + 0.01);
      g.add(item.bar.mesh);
    } else if (pc.kind === "foam") {
      const soft = Number(prm.soft) || 0.35;
      const t = r + soft + 0.6;
      const box = new THREE.Mesh(new THREE.BoxGeometry(L, t, DEPTH), this._material("foam"));
      // The soft face sits r + soft in front of the line (toward the launcher: -normal for a rising line)
      box.position.y = 0.5 * t - (r + soft);
      box.castShadow = true;
      box.receiveShadow = true;
      g.add(box);
      const dots = new THREE.Mesh(new THREE.PlaneGeometry(L * 0.92, t * 0.9), new THREE.MeshBasicMaterial({ map: this._foamTexture(), transparent: true, depthWrite: false }));
      dots.position.set(0, box.position.y, DEPTH / 2 + 0.004);
      g.add(dots);
      item.mesh = box;
    } else if (pc.kind === "pad") {
      const base = new THREE.Mesh(new THREE.BoxGeometry(L, 2 * r, DEPTH * 0.9), this._material("rubber"));
      const top = new THREE.Mesh(
        new THREE.BoxGeometry(L - 0.06, 0.03, DEPTH * 0.86),
        new THREE.MeshStandardMaterial({ color: 0xf97316, roughness: 0.35 })
      );
      top.position.y = r + 0.01;
      g.add(base, top);
      item.mesh = top;
      item.padT = -1;
    } else {
      const box = new THREE.Mesh(new THREE.BoxGeometry(L, 2 * r, DEPTH), this._material(mat));
      g.add(box);
      item.mesh = box;
    }
    this.rigGroup.add(g);
    this.items.set(pc.id, item);
    if (pc.key) this.byKey.set(pc.key, item);
  }

  _patternTexture(mat, L, w) {
    const c = makeCanvas(256, 64);
    const g = c.getContext("2d");
    const base = new THREE.Color(MAT_COL[mat]).getStyle();
    g.fillStyle = base;
    g.fillRect(0, 0, 256, 64);
    if (mat === "brick") {
      g.strokeStyle = "rgba(240,230,215,0.55)";
      g.lineWidth = 3;
      for (let row = 0; row < 4; row++) {
        g.beginPath();
        g.moveTo(0, row * 16);
        g.lineTo(256, row * 16);
        g.stroke();
        for (let k = 0; k < 9; k++) {
          const xx = k * 32 + (row % 2) * 16;
          g.beginPath();
          g.moveTo(xx, row * 16);
          g.lineTo(xx, row * 16 + 16);
          g.stroke();
        }
      }
    } else if (mat === "wood") {
      g.strokeStyle = "rgba(60,35,15,0.35)";
      g.lineWidth = 2;
      for (let k = 0; k < 9; k++) {
        g.beginPath();
        g.moveTo(0, 4 + k * 7);
        g.bezierCurveTo(80, 2 + k * 7, 170, 8 + k * 7, 256, 4 + k * 7);
        g.stroke();
      }
    } else {
      g.strokeStyle = "rgba(90,60,20,0.35)";
      g.lineWidth = 2;
      for (let k = 0; k < 6; k++) {
        g.beginPath();
        g.moveTo(k * 48, 0);
        g.lineTo(k * 48 + 20, 64);
        g.stroke();
      }
    }
    const tex = new THREE.CanvasTexture(c);
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.wrapS = THREE.RepeatWrapping;
    tex.wrapT = THREE.RepeatWrapping;
    tex.repeat.set(Math.max(1, L / 1.2), Math.max(1, w / 0.3));
    return tex;
  }

  _foamTexture() {
    if (this._foamTex) return this._foamTex;
    const c = makeCanvas(128, 128);
    const g = c.getContext("2d");
    g.fillStyle = "rgba(255,255,255,0.35)";
    for (let k = 0; k < 40; k++) {
      const xx = (k * 53) % 128;
      const yy = (k * 29 + (k % 3) * 17) % 128;
      g.beginPath();
      g.arc(xx, yy, 3 + (k % 4), 0, Math.PI * 2);
      g.fill();
    }
    const tex = new THREE.CanvasTexture(c);
    tex.wrapS = THREE.RepeatWrapping;
    tex.wrapT = THREE.RepeatWrapping;
    tex.repeat.set(2, 4);
    this._foamTex = tex;
    return tex;
  }

  /**
   * The painted bar on a goal's face: the frame is the need, the fill the best hit so far. No
   * numbers. ``off``: the block's offset along the normal; the bar runs along the piece.
   */
  _needBar(L, w, off, free = false) {
    const c = makeCanvas(256, 32);
    const tex = new THREE.CanvasTexture(c);
    tex.colorSpace = THREE.SRGBColorSpace;
    const bw = Math.max(0.3, L * 0.86);
    const bh = Math.min(0.16, Math.max(0.08, w * 0.45));
    const mesh = new THREE.Mesh(
      new THREE.PlaneGeometry(bw, bh),
      new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthWrite: false, toneMapped: false })
    );
    if (!free) mesh.position.set(0, off, DEPTH / 2 + 0.004);
    mesh.renderOrder = 3;
    const bar = { mesh, canvas: c, tex, frac: -1, met: false };
    this._paintBar(bar, 0, false);
    return bar;
  }

  /**
   * ``frac``: the best hit over the need now. ``bar.base``: the share of the whole need that the
   * barrier's kept damage took already (setNeeds). The bar's frame is the whole need: the kept
   * damage fills its first part in a dark red, and the hit fills on from there.
   */
  _paintBar(bar, frac, met) {
    const f = Math.max(0, Math.min(1, frac));
    const base = Math.max(0, Math.min(0.9, Number(bar.base) || 0));
    if (Math.abs(f - bar.frac) < 0.004 && met === bar.met && Math.abs(base - (bar.baseDrawn ?? 0)) < 0.004) return;
    bar.frac = f;
    bar.met = met;
    bar.baseDrawn = base;
    const g = bar.canvas.getContext("2d");
    const W = bar.canvas.width;
    const H = bar.canvas.height;
    g.clearRect(0, 0, W, H);
    g.fillStyle = "rgba(17,24,39,0.78)";
    g.fillRect(0, 0, W, H);
    const w0 = (W - 6) * base;
    if (base > 0 && !met) {
      g.fillStyle = "#b4442c";
      g.fillRect(3, 3, w0, H - 6);
      // Hatch marks: the kept damage reads as cracked, also with no colour
      g.strokeStyle = "rgba(17,24,39,0.55)";
      g.lineWidth = 2;
      g.beginPath();
      for (let x = 3 + 6; x < 3 + w0; x += 9) {
        g.moveTo(x, 3);
        g.lineTo(x - 5, H - 3);
      }
      g.stroke();
    }
    g.fillStyle = met ? "#22c55e" : "#fbbf24";
    if (met) g.fillRect(3, 3, W - 6, H - 6);
    else g.fillRect(3 + w0, 3, (W - 6 - w0) * f, H - 6);
    g.strokeStyle = "rgba(255,255,255,0.9)";
    g.lineWidth = 3;
    g.strokeRect(1.5, 1.5, W - 3, H - 3);
    bar.tex.needsUpdate = true;
  }

  /**
   * The goals' state: ``best`` {key: best impulse (N)} of this stage (the barrier shows its best
   * against its need), ``broken`` and ``met``: the goal keys of this run. ``vel``: Boop's velocity
   * now. A barrier that is broken now and was standing breaks into debris here: the SCENE can come
   * before the hit event. Returns the barriers that broke now (each breaks once a run).
   */
  setGoals(best, broken, met, vel = null) {
    const fresh = [];
    for (const it of this.items.values()) {
      if (!it.bar) continue;
      // A barrier keeps its past as damage (the bar's first part, setNeeds): its fill is this run's
      // hit only. A target keeps no damage: its fill is the best hit of all the tries.
      const b = it.kind === "barrier" ? Math.max(it.liveBest || 0, (it.liveShare || 0) * it.need) : Math.max(Number(best?.[it.key]) || 0, it.liveBest || 0);
      const isMet = (met || []).includes(it.key);
      this._paintBar(it.bar, it.need > 0 ? (isMet ? 1 : Math.min(0.97, b / it.need)) : 0, isMet);
      if (it.kind === "barrier" && (broken || []).includes(it.key) && this._break(it, vel)) fresh.push(it);
    }
    return fresh;
  }

  /** The next goal not met yet (the nearest to the launcher): {x, y, mat, kind}, or null. */
  nextGoal(met, broken) {
    let best = null;
    for (const it of this.items.values()) {
      if (!it.bar || !(it.need > 0)) continue;
      if ((met || []).includes(it.key) || (broken || []).includes(it.key)) continue;
      const p = it.group.position;
      if (!best || p.x < best.x) best = { x: p.x, y: p.y + 0.5 * (it.len || 0) * Math.abs(Math.sin(it.group.rotation.z)), mat: it.mat, kind: it.kind };
    }
    return best;
  }

  /** The points of each goal of the stage in the world (its ends and its middle): the run card keeps off them. */
  goalPoints() {
    const out = [];
    for (const it of this.items.values()) {
      if (!it.bar || !(it.need > 0)) continue;
      const p = it.group.position;
      const a = it.group.rotation.z;
      const h = 0.5 * (it.len || 0);
      out.push([p.x, p.y], [p.x + h * Math.cos(a), p.y + h * Math.sin(a)], [p.x - h * Math.cos(a), p.y - h * Math.sin(a)]);
    }
    return out;
  }

  /** A material's colour (the goal sign takes its goal's). */
  matHex(mat) {
    return MAT_COL[mat] ?? 0x8c8474;
  }

  /**
   * A hit on a goal (RANGE event 5): the bar moves now, a met barrier breaks, the bell rings.
   * Returns true when a barrier broke now (not when it broke already).
   */
  hitGoal(pieceId, forceN, met, vel) {
    const it = this.items.get(pieceId);
    if (!it) return false;
    it.liveBest = Math.max(it.liveBest || 0, Number(forceN) || 0);
    if (it.bar) this._paintBar(it.bar, it.need > 0 ? it.liveBest / it.need : 0, Boolean(met));
    if (it.kind === "target") {
      it.ringT = 0;
      it.ringStrength = Math.min(1.5, (Number(forceN) || 0) / Math.max(1, it.need));
    }
    return it.kind === "barrier" && Boolean(met) && this._break(it, vel);
  }

  /** Break a barrier once a run: hide it and throw its debris on with Boop. */
  _break(it, vel) {
    if (it.debrisDone) return false;
    it.debrisDone = true;
    it.broken = true;
    it.group.visible = false;
    this.breaks = (this.breaks || 0) + 1;
    this._spawnDebris(it, vel);
    return true;
  }

  /** Debris chunks alive now (light shards + real physical server slabs; for tests). */
  debrisLive() {
    let n = 0;
    for (const d of this.debris) if (d.live) n += 1;
    return n + (this.slabs ? this.slabs.liveCount() : 0);
  }

  /** Light client-side debris chunks alive now (excluding server slabs). */
  debrisLightLive() {
    let n = 0;
    for (const d of this.debris) if (d.live) n += 1;
    return n;
  }

  /** Snapshot current visual goal state (broken, met, gauge bar fill/met, liveBest) for replay. */
  snapshotGoals() {
    const broken = [];
    const met = [];
    const goalBars = {};
    const liveBest = {};
    for (const it of this.items.values()) {
      if (it.broken) broken.push(it.key);
      if (it.bar) {
        const isMet = Boolean(it.bar.met);
        if (isMet) met.push(it.key);
        goalBars[it.key] = {
          frac: Math.max(0, Math.min(1, Number(it.bar.frac) || 0)),
          met: isMet,
        };
        liveBest[it.key] = Number(it.liveBest) || 0;
      }
    }
    return { broken, met, goalBars, liveBest };
  }

  /**
   * The need of each barrier now, from SCENE.range.damage: a barrier that keeps damage from failed
   * tries needs less force (server/range_hit.py). Call it before setGoals: the bars read the need.
   */
  setNeeds(damageMap) {
    for (const it of this.items.values()) {
      if (it.kind !== "barrier" || !(it.needBase > 0)) continue;
      const info = damageMap?.[it.key];
      const carry = Math.max(0, Math.min(0.9, Number(info?.carry) || 0));
      it.liveShare = Math.max(0, Math.min(0.99, Number(info?.share) || 0)); // this run's crack, if an event was lost
      if (carry === it.carry) continue;
      it.carry = carry;
      it.need = Number(info?.need_n) > 0 ? Number(info.need_n) : it.needBase * (1 - carry);
      if (it.bar) {
        it.bar.base = carry;
        this._paintBar(it.bar, it.bar.frac, it.bar.met);
      }
    }
  }

  /** Sync the cracks of the barriers that stand from SCENE.range.damage. */
  setDamage(damageMap) {
    this.slabs?.syncDamage(damageMap);
  }

  /** Deterministically restore barrier visibility, force gauge bars, and crack overlays (KeyV start/stop). */
  restoreBarriers(broken, met, damageMap, goalBars = null, liveBestMap = null) {
    const br = new Set(broken || []);
    const mt = new Set(met || []);
    for (const it of this.items.values()) {
      if (it.kind === "barrier") {
        const isB = br.has(it.key);
        it.broken = isB;
        it.debrisDone = isB;
        it.group.visible = !isB;
      }
      if (it.bar) {
        it.liveBest = liveBestMap && Number.isFinite(Number(liveBestMap[it.key])) ? Number(liveBestMap[it.key]) : 0;
        const gb = goalBars && goalBars[it.key];
        if (gb) {
          this._paintBar(it.bar, gb.frac, Boolean(gb.met));
        } else {
          const isMet = mt.has(it.key) || br.has(it.key);
          this._paintBar(it.bar, isMet ? 1 : 0, isMet);
        }
      }
    }
    this.slabs?.syncDamage(damageMap);
  }

  /**
   * Advance replay barriers & gauge bars for one replayed frame.
   * Gauge bars follow the replayed frame's exact fill/color; any barrier transitioning
   * from intact to broken spawns its light debris & look break dust ONCE and is returned
   * so the caller plays breakBarrier sound exactly once at the replayed break.
   */
  stepReplayBarriers(broken, met, damageMap, goalBars, vel, com) {
    if (com) this._com = com;
    const br = new Set(broken || []);
    const mt = new Set(met || []);
    const fresh = [];
    for (const it of this.items.values()) {
      if (it.bar) {
        const gb = goalBars && goalBars[it.key];
        if (gb) {
          this._paintBar(it.bar, gb.frac, Boolean(gb.met));
        } else {
          const isMet = mt.has(it.key) || br.has(it.key);
          this._paintBar(it.bar, isMet ? 1 : 0, isMet);
        }
      }
      if (it.kind !== "barrier") continue;
      if (br.has(it.key)) {
        if (this._break(it, vel)) fresh.push(it);
      } else if (!it.debrisDone) {
        it.broken = false;
        it.group.visible = true;
      }
    }
    this.slabs?.syncDamage(damageMap);
    return fresh;
  }

  /** Back to a fresh rig for the next launch (Again): broken barriers stand again, debris goes. */
  resetRun() {
    for (const it of this.items.values()) {
      it.liveBest = 0;
      it.broken = false;
      it.debrisDone = false;
      it.group.visible = true;
      if (it.ring) {
        it.ring.visible = false;
        it.ringT = -1;
      }
    }
    this.clearFx();
    this._clearFallbackLimbs();
    this.look?.resetRun();
  }

  // ---------------------------------------------------------------------------
  // Launchers, aim and ghost
  // ---------------------------------------------------------------------------

  /** Watertight thick-walled 3D parametric leather cradle geometry matching server/range_seat.py. */
  _buildPouchGeometry() {
    const nv = POUCH_NV;
    const nz = POUCH_NZ;
    const ns = (nv + 1) * (nz + 1);
    const pos = new Float32Array(ns * 2 * 3);
    const uv = new Float32Array(ns * 2 * 2);
    const idx = [];
    const vid = (iv, iz) => iv * (nz + 1) + iz;
    for (let iv = 0; iv <= nv; iv++) {
      for (let iz = 0; iz <= nz; iz++) {
        const i = vid(iv, iz);
        const u = iz / nz;
        const v = iv / nv;
        uv[2 * i] = u;
        uv[2 * i + 1] = v;
        uv[2 * (ns + i)] = u;
        uv[2 * (ns + i) + 1] = v;
      }
    }
    for (let iv = 0; iv < nv; iv++) {
      for (let iz = 0; iz < nz; iz++) {
        const a = vid(iv, iz);
        const b = vid(iv + 1, iz);
        const c = vid(iv + 1, iz + 1);
        const d = vid(iv, iz + 1);
        idx.push(a, b, c, a, c, d);
        idx.push(ns + a, ns + c, ns + b, ns + a, ns + d, ns + c);
      }
    }
    for (let iz = 0; iz < nz; iz++) {
      const b0 = vid(0, iz);
      const b1 = vid(0, iz + 1);
      idx.push(b0, b1, ns + b1, b0, ns + b1, ns + b0);
      const t0 = vid(nv, iz);
      const t1 = vid(nv, iz + 1);
      idx.push(t0, ns + t1, t1, t0, ns + t0, ns + t1);
    }
    for (let iv = 0; iv < nv; iv++) {
      const f0 = vid(iv, 0);
      const f1 = vid(iv + 1, 0);
      idx.push(f0, ns + f1, f1, f0, ns + f0, ns + f1);
      const n0 = vid(iv, nz);
      const n1 = vid(iv + 1, nz);
      idx.push(n0, n1, ns + n1, n0, ns + n1, ns + n0);
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    geo.setAttribute("uv", new THREE.BufferAttribute(uv, 2));
    geo.setIndex(idx);
    this._updatePouchGeometry(geo, pouchParamsAt(this.seat, 0));
    return geo;
  }

  /** Update the 3D leather cradle mesh in-place from exact parametric surface prm (zero GC). */
  _updatePouchGeometry(geo, prm) {
    const nv = POUCH_NV;
    const nz = POUCH_NZ;
    const ns = (nv + 1) * (nz + 1);
    const arr = geo.attributes.position.array;
    const clear = 0.0015;
    const thick = prm.thick;
    for (let iv = 0; iv <= nv; iv++) {
      const fv = iv / nv;
      const v = -prm.h_bot + fv * (prm.h_bot + prm.h_top);
      for (let iz = 0; iz <= nz; iz++) {
        const fz = iz / nz;
        const z = -prm.w_z + fz * (2 * prm.w_z);
        const s = pouchInnerU(v, z, prm);
        const uIn = s.u - clear;
        const nLen = Math.hypot(1, s.du_dv, s.du_dz) || 1;
        const nx = 1 / nLen;
        const ny = -s.du_dv / nLen;
        const nzN = -s.du_dz / nLen;
        const i = iv * (nz + 1) + iz;
        arr[3 * i] = uIn;
        arr[3 * i + 1] = v;
        arr[3 * i + 2] = z;
        const o = ns + i;
        arr[3 * o] = uIn - thick * nx;
        arr[3 * o + 1] = v - thick * ny;
        arr[3 * o + 2] = z - thick * nzN;
      }
    }
    geo.attributes.position.needsUpdate = true;
    geo.computeVertexNormals();
    geo.computeBoundingSphere();
    if (this.pouchLugs) {
      for (let k = 0; k < 2; k++) {
        const lz = k === 0 ? -prm.w_z : prm.w_z;
        const lu = pouchInnerU(prm.lug_v, lz, prm).u - 0.5 * thick;
        this.pouchLugs[k].position.set(lu, prm.lug_v, lz);
      }
    }
  }

  /** Pre-allocated 3D curved latex ribbon/tube geometry for one depth band (zero per-frame GC). */
  _buildBandGeometry() {
    const nSeg = BAND_SEGS;
    const nRing = BAND_RING;
    const nVerts = (nSeg + 1) * nRing;
    const pos = new Float32Array(nVerts * 3);
    const uv = new Float32Array(nVerts * 2);
    const idx = [];
    for (let i = 0; i <= nSeg; i++) {
      for (let j = 0; j < nRing; j++) {
        const vi = i * nRing + j;
        uv[2 * vi] = i / nSeg;
        uv[2 * vi + 1] = j / nRing;
      }
    }
    for (let i = 0; i < nSeg; i++) {
      for (let j = 0; j < nRing; j++) {
        const jn = (j + 1) % nRing;
        const r0 = i * nRing + j;
        const r0n = i * nRing + jn;
        const r1 = (i + 1) * nRing + j;
        const r1n = (i + 1) * nRing + jn;
        idx.push(r0, r0n, r1n, r0, r1n, r1);
      }
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    geo.setAttribute("uv", new THREE.BufferAttribute(uv, 2));
    geo.setIndex(idx);
    return geo;
  }

  /** Sweep the flat-oval 3D band cross-section along ``pts`` in-place (exact endpoints at tip & lug). */
  _updateBandGeometry(geo, pts, halfH, halfW) {
    const nSeg = pts.length - 1;
    const nRing = BAND_RING;
    const arr = geo.attributes.position.array;
    for (let i = 0; i <= nSeg; i++) {
      const pPrev = pts[Math.max(0, i - 1)];
      const pNext = pts[Math.min(nSeg, i + 1)];
      let tx = pNext[0] - pPrev[0];
      let ty = pNext[1] - pPrev[1];
      let tz = pNext[2] - pPrev[2];
      const tl = Math.hypot(tx, ty, tz) || 1;
      tx /= tl;
      ty /= tl;
      tz /= tl;
      let rx = 0;
      let ry = 0;
      let rz = 1;
      if (Math.abs(tz) > 0.9) {
        rx = 0;
        ry = 1;
        rz = 0;
      }
      let nx = ry * tz - rz * ty;
      let ny = rz * tx - rx * tz;
      let nz = rx * ty - ry * tx;
      const nl = Math.hypot(nx, ny, nz) || 1;
      nx /= nl;
      ny /= nl;
      nz /= nl;
      const bx = ty * nz - tz * ny;
      const by = tz * nx - tx * nz;
      const bz = tx * ny - ty * nx;
      const p = pts[i];
      for (let j = 0; j < nRing; j++) {
        const phi = (j / nRing) * Math.PI * 2;
        const cp = Math.cos(phi) * halfH;
        const sp = Math.sin(phi) * halfW;
        const vi = (i * nRing + j) * 3;
        arr[vi] = p[0] + nx * cp + bx * sp;
        arr[vi + 1] = p[1] + ny * cp + by * sp;
        arr[vi + 2] = p[2] + nz * cp + bz * sp;
      }
    }
    geo.attributes.position.needsUpdate = true;
    geo.computeVertexNormals();
    geo.computeBoundingSphere();
  }

  _buildLaunchers() {
    this.launchers = new THREE.Group();
    this.group.add(this.launchers);
    this.seat = { ...SEAT, fork: SLING_FORK, pouch: SLING_POUCH, cannon_rig: CANNON_RIG };
    this.strokes = { sling: [0.45, 0.6, 0.65], cannon: 0.3 };
    const wood = new THREE.MeshStandardMaterial({ color: 0x7c4a22, roughness: 0.8 });
    const steel = new THREE.MeshStandardMaterial({ color: 0x475569, roughness: 0.4, metalness: 0.5 });
    const brass = new THREE.MeshStandardMaterial({ color: 0xd8a93b, roughness: 0.35, metalness: 0.65 });
    // Sling: true 3D twin-post fork straddling the play plane in depth (+/- Z) with recessed ground tie
    const sling = new THREE.Group();
    const F = SLING_FORK;
    const tie = new THREE.Mesh(new THREE.BoxGeometry(0.18, 0.045, 2 * F.base_z + 0.14), steel);
    tie.position.set(F.base_x, 0.0225, 0);
    tie.castShadow = true;
    tie.receiveShadow = true;
    sling.add(tie);
    this.slingTips = [];
    this.slingMarks = [];
    for (const sz of [-1, 1]) {
      const foot = new THREE.Vector3(F.base_x, 0.04, sz * F.base_z);
      const mid = new THREE.Vector3(F.base_x, F.crotch_y, sz * (F.base_z - 0.005));
      const tip = new THREE.Vector3(F.tip_x, F.tip_y, sz * F.tip_z);
      const lower = new THREE.Mesh(new THREE.CylinderGeometry(0.036, 0.044, foot.distanceTo(mid), 10), wood);
      lower.position.copy(foot).add(mid).multiplyScalar(0.5);
      lower.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), mid.clone().sub(foot).normalize());
      lower.castShadow = true;
      const upper = new THREE.Mesh(new THREE.CylinderGeometry(0.032, 0.036, mid.distanceTo(tip), 10), wood);
      upper.position.copy(mid).add(tip).multiplyScalar(0.5);
      upper.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), tip.clone().sub(mid).normalize());
      upper.castShadow = true;
      const cap = new THREE.Mesh(new THREE.SphereGeometry(0.038, 12, 10), brass);
      cap.position.copy(tip);
      cap.castShadow = true;
      sling.add(lower, upper, cap);
      this.slingTips.push(tip);
    }
    for (let i = 0; i < 2; i++) {
      const y = 0.14 + 0.12 * i;
      const ringGrp = new THREE.Group();
      const ringMat = new THREE.MeshStandardMaterial({ color: LAUNCHER_TIER_COL[1], roughness: 0.45 });
      for (const sz of [-1, 1]) {
        const collar = new THREE.Mesh(new THREE.CylinderGeometry(0.046, 0.046, 0.04, 12), ringMat);
        collar.position.set(F.base_x, y, sz * F.base_z);
        ringGrp.add(collar);
      }
      ringGrp.material = ringMat;
      ringGrp.visible = false;
      sling.add(ringGrp);
      this.slingMarks.push(ringGrp);
    }
    // The 3D curved latex depth bands: far (-Z) and near (+Z)
    const bandMat = new THREE.MeshStandardMaterial({ color: LAUNCHER_TIER_COL[0], roughness: 0.52 });
    this.band = { material: bandMat };
    this.straps = [0, 1].map(() => {
      const m = new THREE.Mesh(this._buildBandGeometry(), bandMat);
      m.castShadow = true;
      m.frustumCulled = false;
      sling.add(m);
      return m;
    });
    this._strapEndpoints = [
      [
        [F.tip_x, F.tip_y, -F.tip_z],
        [0, 0.55, -SLING_POUCH.w_z],
      ],
      [
        [F.tip_x, F.tip_y, F.tip_z],
        [0, 0.55, SLING_POUCH.w_z],
      ],
    ];
    // The 3D thick-walled curved leather cradle pouch (parametric geometry synced to server collider)
    const pouchMat = new THREE.MeshStandardMaterial({ color: 0x6b4226, roughness: 0.82 });
    this.pouch = new THREE.Mesh(this._buildPouchGeometry(), pouchMat);
    this.pouch.castShadow = true;
    this.pouch.receiveShadow = true;
    this.pouch.frustumCulled = false;
    this.pouch.userData.parametric = true;
    this.pouchLugs = [-1, 1].map(() => {
      const lug = new THREE.Mesh(new THREE.TorusGeometry(0.017, 0.006, 8, 14), brass);
      lug.rotation.y = Math.PI / 2;
      lug.castShadow = true;
      this.pouch.add(lug);
      return lug;
    });
    sling.add(this.pouch);
    this._pouchKey = "";
    this._lastSlingFrame = null;
    this._lastCannonFrame = null;
    this._lastBandStrain = 0;
    this._tmpA = new THREE.Vector3();
    this._tmpB = new THREE.Vector3();
    this._xAxis = new THREE.Vector3(1, 0, 0);
    this.holdBoop = false;
    this._aimNow = { angleDeg: 30, pull: 0 };
    this._seatSync = null;
    this.sling = sling;
    // Spring Cannon: an open trough (open to the camera, so Boop and his gear stay in view) on a
    // post; Boop lies head first in it, his feet on the plate; the coil runs from the plate to the
    // breech. The whole turns with the aim about its pivot and rises on the post (cannonLift).
    const C = SEAT.cannon;
    const cannon = new THREE.Group();
    const mount = new THREE.Group(); // the recoil moves the mount back along the barrel
    const pivot = new THREE.Group();
    mount.add(pivot);
    const post = new THREE.Mesh(new THREE.BoxGeometry(0.09, 1, 0.09), steel);
    post.position.set(C.pivot[0], 0.5, -0.32);
    const foot = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.04, 0.3), steel);
    foot.position.set(C.pivot[0], 0.02, -0.32);
    cannon.add(post, foot, mount);
    this.cannonPost = post;
    const half = (geo, mat = steel) => {
      // A shape built round the y axis, turned to lie along x
      const m = new THREE.Mesh(geo, mat);
      m.rotation.z = -Math.PI / 2;
      return m;
    };
    const len = C.back_m + C.front_m;
    const trough = half(new THREE.CylinderGeometry(C.radius_m, C.radius_m, len, 24, 1, true, Math.PI / 2, Math.PI), steel.clone());
    trough.material.side = THREE.DoubleSide;
    trough.position.x = 0.5 * (C.front_m - C.back_m);
    const breech = half(new THREE.CylinderGeometry(C.radius_m, C.radius_m, 0.06, 24));
    breech.position.x = -C.back_m;
    const R = CANNON_RIG;
    const plateGeo = new THREE.CylinderGeometry(R.plate_r, R.plate_r, R.plate_thick, 24);
    plateGeo.translate(0, -0.5 * R.plate_thick, 0);
    const plate = half(
      plateGeo,
      new THREE.MeshStandardMaterial({ color: 0xcbd5e1, roughness: 0.35, metalness: 0.4 })
    );
    const pts = [];
    for (let i = 0; i <= 120; i++) {
      const t = i / 120;
      const a = t * 6 * 2 * Math.PI;
      pts.push(new THREE.Vector3(t, 0.13 * Math.cos(a), 0.13 * Math.sin(a)));
    }
    this.cannonCoilMat = new THREE.MeshStandardMaterial({ color: 0x94a3b8, roughness: 0.3, metalness: 0.6 });
    const coil = new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 240, 0.017, 6, false), this.cannonCoilMat);
    // A ring on the back half only (the half in front would cross Boop)
    const backRing = (r, tube, col) => {
      const g = new THREE.Group();
      const m = new THREE.Mesh(new THREE.TorusGeometry(r, tube, 8, 20, Math.PI), new THREE.MeshStandardMaterial({ color: col, roughness: 0.4 }));
      m.rotation.z = Math.PI / 2;
      g.add(m);
      g.rotation.y = -Math.PI / 2;
      g.userData.mesh = m;
      return g;
    };
    const rim = backRing(C.radius_m, 0.03, 0xf59e0b);
    rim.position.x = C.front_m;
    pivot.add(trough, breech, plate, coil, rim);
    this.cannonRim = rim.userData.mesh;
    this.cannonPlate = plate;
    this.cannonCoil = coil;
    this.cannonMarks = [-C.back_m + 0.08, -C.back_m + 0.18].map((x) => {
      const g = backRing(C.radius_m + 0.015, 0.025, LAUNCHER_TIER_COL[1]);
      g.position.x = x;
      g.visible = false;
      pivot.add(g);
      g.material = g.userData.mesh.material;
      return g;
    });
    cannon.add(mount);
    this.cannon = cannon;
    this.cannonMount = mount;
    this.launcherTier = { sling: 0, cannon: 0 };
    this.cannonPivot = pivot;
    // The shot's smoke: soft paper rings out of the muzzle (render only)
    this.smoke = Array.from({ length: CANNON.smoke }, () => {
      const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: this.glow, color: 0xffffff, transparent: true, opacity: 0, depthWrite: false }));
      sp.visible = false;
      sp.renderOrder = 6;
      this.group.add(sp);
      return { sp, v: new THREE.Vector3(), t: 0, life: 0 };
    });
    this._setCharge(0);
    this.launchers.add(sling, cannon);
    // The live aim: one arrow along the true first metres of the path (aimArrow); the ghost of the
    // last pull: its own arc of small faint dots. Both in the world (they start at Boop's seat).
    const dots = (n, col) => {
      const g = new THREE.Group();
      const disc = new THREE.CircleGeometry(1, 16);
      g.userData.dots = Array.from({ length: n }, () => {
        const d = new THREE.Group();
        const face = new THREE.Mesh(
          disc,
          new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: 1, depthWrite: false, depthTest: false, toneMapped: false })
        );
        face.renderOrder = 5;
        d.add(face);
        d.userData = { face };
        d.visible = false;
        g.add(d);
        return d;
      });
      g.visible = false;
      return g;
    };
    const arrowMesh = (col, opacity, order) => {
      const geo = new THREE.BufferGeometry();
      geo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(ARROW_MAX_V * 3), 3));
      geo.setIndex(new THREE.BufferAttribute(new Uint16Array(ARROW_MAX_V * 3), 1));
      geo.setDrawRange(0, 0);
      const mat = new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity, depthWrite: false, depthTest: false, toneMapped: false, side: THREE.DoubleSide });
      const m = new THREE.Mesh(geo, mat);
      m.renderOrder = order;
      m.frustumCulled = false;
      return m;
    };
    this.aim = new THREE.Group();
    this.aimRim = arrowMesh(0x1f2937, 0.9, 6);
    this.aimFill = arrowMesh(0xffffff, 1, 7);
    this.aim.add(this.aimRim, this.aimFill);
    this.aim.visible = false;
    this._arrow = null;
    // The mark on Boop in a wider view (BOOP_MARK): a white ring with a dark rim, over the scene
    const ringMesh = (r0, r1, col, opacity, order) => {
      const mat = new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity, depthWrite: false, depthTest: false, toneMapped: false, side: THREE.DoubleSide });
      const m = new THREE.Mesh(new THREE.RingGeometry(r0, r1, 48), mat);
      m.renderOrder = order;
      m.frustumCulled = false;
      m.userData.alpha = opacity;
      return m;
    };
    {
      const B = BOOP_MARK;
      this.boopMark = new THREE.Group();
      this.boopMark.add(
        ringMesh(B.rM - 0.5 * B.lineM - B.rimM, B.rM + 0.5 * B.lineM + B.rimM, 0x1f2937, 0.85, 6),
        ringMesh(B.rM - 0.5 * B.lineM, B.rM + 0.5 * B.lineM, 0xffffff, 1, 7)
      );
      this.boopMark.visible = false;
      this.group.add(this.boopMark);
    }
    this.ghost = dots(GHOST_DOTS.n, GHOST_COL.soft);
    this._ghost = null;
    this.group.add(this.aim, this.ghost);
    // The seat's state: "seat" (from the first frame of a stage: no stand, no hop), "release" (the
    // push has begun: the seat holds until the server's body leaves its standing place), "free"
    this.beat = { mode: "free", rel: null, whipT: -1, whipDraw: 0, recoilT: -1, bobT: 0 };
    this.bodyM = null; // the body's render transform now (column-major), or null
    this._bodyMat = new THREE.Matrix4();
    this.setLauncher("sling");
  }

  /** Each launcher's tier (0 and up): the band's colour and the marks on the stem and the barrel. */
  setLauncherTiers(tiers) {
    const t = { sling: 0, cannon: 0, ...(tiers || {}) };
    this.launcherTier = t;
    const col = LAUNCHER_TIER_COL[Math.max(0, Math.min(LAUNCHER_TIER_COL.length - 1, t.sling))];
    this._bandCol = col;
    this.band.material.color.setHex(col);
    this.slingMarks.forEach((m, i) => {
      m.visible = t.sling > i;
      m.material.color.setHex(col);
    });
    // The cannon's marks count from its second tier: amber, blue, and violet for the Comet Coil
    const ccol = t.cannon >= 3 ? LAUNCHER_TIER_COL[4] : LAUNCHER_TIER_COL[Math.max(0, Math.min(2, t.cannon))];
    this.cannonRim.material.color.setHex(t.cannon > 0 ? ccol : 0xf59e0b);
    this.cannonMarks.forEach((m, i) => {
      m.visible = t.cannon > i;
      m.material.color.setHex(ccol);
    });
  }

  setLauncher(name) {
    this.launcherName = name === "cannon" ? "cannon" : "sling";
    this.sling.visible = this.launcherName === "sling";
    this.cannon.visible = this.launcherName === "cannon";
  }

  /** The launcher's stroke now (m): a full pull draws Boop back by all of it. */
  drawM(launcher = this.launcherName) {
    if (launcher === "cannon") return Number(this.strokes.cannon) || 0.3;
    const t = Math.max(0, Math.min(this.strokes.sling.length - 1, Math.round(Number(this.launcherTier?.sling) || 0)));
    return Number(this.strokes.sling[t]) || 0.45;
  }

  /** Boop's seat at an aim (in the launchers' frame): {x, y, rot}. */
  seatAt(angleDeg, pull, launcher = this.launcherName) {
    return seatPose(this.seat, launcher, angleDeg, pull, this.drawM(launcher));
  }

  /**
   * The true first metres of a launch from the seat of this aim (world points): aimArc with the
   * launcher's stroke and ``speed`` (the pull x its top speed), ending over the launch floor.
   */
  arcAt(angleDeg, pull, speed, launcher = this.launcherName) {
    const st = seatPose(this.seat, launcher, angleDeg, pull, this.drawM(launcher));
    const [lx, ly] = this._launchWorld();
    return aimArc([lx + st.x, ly + st.y], angleDeg, speed, this.drawM(launcher), ly + AIM.floorM);
  }

  /** Places the ghost's dots (``look``: GHOST_DOTS) on the points; the rest hide. */
  _setDots(group, pts, look, alpha = null) {
    group.userData.dots.forEach((d, i) => {
      const p = pts[i];
      d.visible = Boolean(p);
      if (!p) return;
      d.position.set(p[0], p[1], 0.32);
      d.userData.face.scale.set(look.r, look.r, 1);
      d.userData.face.material.opacity = alpha != null ? alpha : look.alpha;
    });
  }

  /**
   * The arrow of this aim (aimArrow, world points from the seat), as arcAt. ``scale``: the view's
   * width over the play view's (the arrow keeps its size on the page).
   */
  arrowAt(angleDeg, pull, speed, launcher = this.launcherName, scale = 1) {
    const st = seatPose(this.seat, launcher, angleDeg, pull, this.drawM(launcher));
    const [lx, ly] = this._launchWorld();
    return aimArrow([lx + st.x, ly + st.y], angleDeg, pull, speed, this.drawM(launcher), ly + AIM.floorM, scale);
  }

  /**
   * The mark on Boop (BOOP_MARK): ``alpha`` 0 hides it; its centre (world x, y) and ``scale`` (the
   * view's width over the play view's: the same size on the page at every zoom).
   */
  setBoopMark(alpha, x, y, scale = 1) {
    const on = alpha > 0.01;
    this.boopMark.visible = on;
    if (!on) return;
    this.boopMark.position.set(x, y, 0.34);
    this.boopMark.scale.set(scale, scale, 1);
    for (const m of this.boopMark.children) m.material.opacity = m.userData.alpha * alpha;
  }

  /** Fills one of the arrow's meshes (the white face or its dark rim, ``grow`` m wider). */
  _fillArrow(mesh, arrow, grow) {
    const { xy, tris } = arrowShape(arrow, grow);
    const geo = mesh.geometry;
    const P = geo.attributes.position.array;
    const nv = Math.min(ARROW_MAX_V, xy.length / 2);
    for (let i = 0; i < nv; i++) {
      P[3 * i] = xy[2 * i];
      P[3 * i + 1] = xy[2 * i + 1];
      P[3 * i + 2] = 0.32;
    }
    const I = geo.index.array;
    let ni = 0;
    for (let i = 0; i + 2 < tris.length && ni + 3 <= I.length; i += 3) {
      if (tris[i] >= nv || tris[i + 1] >= nv || tris[i + 2] >= nv) continue;
      I[ni++] = tris[i];
      I[ni++] = tris[i + 1];
      I[ni++] = tris[i + 2];
    }
    geo.attributes.position.needsUpdate = true;
    geo.index.needsUpdate = true;
    geo.setDrawRange(0, ni);
  }

  /** The live aim's arrow (world x, y: its centre line from the start to the tip), null when no aim shows (a test hook). */
  aimArrowWorld() {
    if (!this.aim.visible || !this._arrow) return null;
    const a = this._arrow;
    return { pts: [...a.pts.map((p) => [p[0], p[1]]), [a.tip[0], a.tip[1]]], tip: [a.tip[0], a.tip[1]], dir: [a.dir[0], a.dir[1]], lengthM: a.lengthM };
  }

  /** Clean read-only 3D launcher rig interface for look passes (frames, parametric pouch, band points). */
  getLauncherRigData() {
    const sf = this._lastSlingFrame || slingRigFrame(this.seat, this._aimNow.angleDeg, this._aimNow.pull, this.drawM("sling"));
    const cf = this._lastCannonFrame || cannonRigFrame(this.seat, this._aimNow.angleDeg, this._aimNow.pull, this.drawM("cannon"));
    return {
      launcher: this.launcherName,
      launchAt: this._launchWorld(),
      sling: {
        fork: { ...SLING_FORK, ...(this.seat?.fork || {}) },
        tips: sf.tips.map((p) => p.slice()),
        origin: sf.origin.slice(),
        cupCenter: sf.cupCenter.slice(),
        eu: sf.eu.slice(),
        ev: sf.ev.slice(),
        ez: sf.ez.slice(),
        lean: sf.lean,
        params: { ...sf.params },
        lugs: sf.lugs.map((p) => p.slice()),
        straps: this._strapEndpoints.map(([a, b]) => [a.slice(), b.slice()]),
        strain: this._lastBandStrain || 0,
      },
      cannon: {
        pivot: cf.pivot.slice(),
        lift: cf.lift,
        angleRad: cf.angleRad,
        plateX: cf.plateX,
        plateThick: cf.plateThick,
        plateR: cf.plateR,
        innerR: cf.innerR,
        coilStart: cf.coilStart,
        coilEnd: cf.coilEnd,
        backM: cf.backM,
        frontM: cf.frontM,
      },
    };
  }

  /** Provide snapshot-interpolated aim {launcher, angleDeg, pull} so 3D pouch/plate lock 1:1 to Boop's mesh. */
  setSeatSync(sync) {
    this._seatSync = sync || null;
  }

  /** Test hook (the seat proof): world points of the drawn pouch, the fork tips, the straps' ends and the cannon's plate. */
  launcherPoints() {
    const w = (o) => {
      const v = new THREE.Vector3();
      o.getWorldPosition(v);
      return [v.x, v.y, v.z];
    };
    this.sling.updateWorldMatrix(true, false);
    const toW = (p) => {
      const v = this.sling.localToWorld(new THREE.Vector3(p[0], p[1], p[2]));
      return [v.x, v.y, v.z];
    };
    const sf = this._lastSlingFrame;
    const pouchPt = sf ? toW(sf.cupCenter) : w(this.pouch);
    const tips = this.slingTips.map((b) => {
      const v = this.sling.localToWorld(b.clone());
      return [v.x, v.y, v.z];
    });
    const straps = this._strapEndpoints.map(([a, b]) => [toW(a), toW(b)]);
    return { pouch: pouchPt, tips, straps, plate: w(this.cannonPlate) };
  }

  /** The ghost's colour (hex). */
  ghostColour() {
    return this.ghost.userData.dots[0].userData.face.material.color.getHex();
  }

  /** The cannon's piston plate (front rubber face at exact collider plateX) and spring coil behind it. */
  _setCharge(pull, plateXOverride = null, angleDeg = null) {
    const ang = angleDeg != null ? angleDeg : this._aimNow?.angleDeg ?? 10;
    const cf = cannonRigFrame(this.seat, ang, pull, this.drawM("cannon"), {
      ...(plateXOverride != null ? { plateXOverride } : {}),
    });
    this._lastCannonFrame = cf;
    this.cannonPlate.position.x = cf.plateX;
    this.cannonCoil.position.x = cf.coilStart;
    this.cannonCoil.scale.x = Math.max(0.02, cf.coilEnd - cf.coilStart);
    const warm = this._strainAt(pull, ang);
    this.cannonCoilMat.color.setRGB(0.58 + 0.38 * warm, 0.64 + 0.0 * warm, 0.72 - 0.6 * warm);
    const tremble = 1 + 0.06 * warm * Math.sin(2 * Math.PI * STRAIN.hz * (this._strainT || 0));
    this.cannonCoil.scale.y = tremble;
    this.cannonCoil.scale.z = tremble;
  }

  /**
   * The live aim (null hides it): the arrow (once the pull counts), the sling's pouch drawn back on
   * the aim line, the cannon turned and charged. ``aim``: {pull, angleDeg, ok, speed}. The ghost of
   * the last pull hides while a drag is live.
   */
  /**
   * The hurt zone of the launcher now (kit.launch_zone[launcher]) or null. Boop's face in the seat
   * and the launcher's strain read it, so they agree with the gauge.
   */
  setZone(zone) {
    this._zone = zone || null;
  }

  /**
   * The strain of the launcher at a pull (0..1). With a zone: a little from STRAIN.from (the launcher
   * works), and whole where the launch hurts him. With none: from STRAIN.from to a full pull.
   */
  _strainAt(pull, angleDeg) {
    const plain = Math.max(0, Math.min(1, (pull - STRAIN.from) / (1 - STRAIN.from)));
    const d = dangerAt(this._zone, angleDeg, pull);
    return d ? Math.max(STRAIN.plain * plain, d.level) : plain;
  }

  setAim(aim) {
    const angle = aim ? aim.angleDeg : this._restAngle ?? 30;
    const pull = aim ? Math.max(0, Math.min(1, aim.pull)) : 0;
    const show = Boolean(aim && aim.ok);
    this.aim.visible = show;
    const scale = aim ? Math.max(1, Number(aim.scale) || 1) : 1;
    this._arrow = show ? this.arrowAt(angle, pull, Number(aim.speed) || 0, this.launcherName, scale) : null;
    if (this._arrow) {
      this._fillArrow(this.aimRim, this._arrow, AIM_ARROW.rimM * scale);
      this._fillArrow(this.aimFill, this._arrow, 0);
    }
    this._aiming = Boolean(aim);
    this._aimNow = { angleDeg: angle, pull };
    this.ghost.visible = Boolean(this._ghost) && !this._aiming;
  }

  /** The launcher's place in the world (the launch point). */
  _launchWorld() {
    const L = this.launchers.position;
    return [L.x, L.y];
  }

  /**
   * The launch beats (docs/RANGE.md section 5), render only. Boop sits in the launcher's seat from
   * the first frame of a stage and after Again: he never stands beside it and never hops in.
   */
  seatNow(force = false) {
    const b = this.beat;
    if (force) {
      b.mode = "seat";
      b.rel = null;
      b.whipT = -1;
      b.recoilT = -1;
      b.bobT = 0;
      this.cannonMount?.position?.set(0, 0, 0);
      return;
    }
    if (b.mode !== "seat" && b.mode !== "release") {
      b.mode = "seat";
      b.bobT = 0;
    }
  }

  /** One-motion release: Boop's real soft-body mesh launches directly from the pouch/plate; bands/plate follow & whip. */
  release(angleDeg, pull, launcher = this.launcherName) {
    const b = this.beat;
    const p = Math.max(0, Math.min(1, Number(pull) || 0));
    b.rel = {
      angleDeg,
      pull: p,
      launcher,
      t: 0,
      draw: this.drawM(launcher) * p,
      exited: false,
      lastD: -this.drawM(launcher) * p,
    };
    b.mode = "release";
    if (launcher === "sling") {
      b.whipT = -1;
      b.whipDraw = b.rel.draw;
      b.whipAngle = angleDeg;
    } else {
      b.recoilT = 0;
      b.recoilAngle = angleDeg;
      this._puff(angleDeg, p);
    }
  }

  /** Back to no transform (the Range off, a reset). */
  freeBody() {
    this.beat.mode = "free";
    this.beat.rel = null;
    this._applyBody(null);
    this.studio.bodyBrace = null;
  }

  /** A group whose content is in the solver's frame: ``m`` puts it in the world (null: the two are one). */
  _frameGroup(g, m) {
    if (!g) return;
    if (m) {
      g.matrixAutoUpdate = false;
      g.matrix.fromArray(m);
    } else if (!g.matrixAutoUpdate) {
      g.matrixAutoUpdate = true;
      g.position.set(0, 0, 0);
      g.quaternion.identity();
      g.scale.set(1, 1, 1);
      g.updateMatrix();
    } else return;
    g.matrixWorldNeedsUpdate = true;
  }

  _applyBody(m) {
    this.bodyM = m;
    if (m) this._bodyMat.fromArray(m);
    else this._bodyMat.identity();
    this.studio.setBodyRenderMatrix?.(m ? this._bodyMat : null);
    this.gearGroup.matrixAutoUpdate = false;
    this.gearGroup.matrix.copy(this._bodyMat);
    this.gearGroup.matrixWorldNeedsUpdate = true;
  }

  _puff(angleDeg, pull) {
    const C = this.seat.cannon;
    const a = (angleDeg * Math.PI) / 180;
    const lift = cannonLift(angleDeg, this.seat);
    const [lx, ly] = this._launchWorld();
    const mx = lx + C.pivot[0] + Math.cos(a) * C.front_m;
    const my = ly + C.pivot[1] + lift + Math.sin(a) * C.front_m;
    this.smoke.forEach((s, i) => {
      const sp = 0.6 + 1.6 * (i / this.smoke.length) + 0.4 * Math.random();
      const spread = (Math.random() - 0.5) * 0.9;
      s.v.set(Math.cos(a + spread) * sp, Math.sin(a + spread) * sp + 0.25, (Math.random() - 0.5) * 0.4);
      s.sp.position.set(mx, my, 0.05);
      s.t = 0;
      s.life = 0.45 + 0.35 * Math.random() * (0.5 + 0.5 * pull);
      s.sp.visible = true;
    });
  }

  /**
   * Each frame: sync the 3D leather cradle, depth bands, cannon piston plate and render-only face
   * anticipation directly to Boop's real server soft-body mesh (zero fake bodyMatrix swap!).
   */
  _seatBeats(has, dt, com) {
    const b = this.beat;
    this._strainT = (this._strainT || 0) + dt;
    if (this.bodyM) this._applyBody(null);
    const hold = this.holdBoop && has;
    if (this.holdBoop && !has && b.mode !== "release") {
      this._stepSmoke(dt);
      return;
    }
    if (!hold && b.mode !== "release") {
      if (b.mode !== "free") this.freeBody();
    }
    let pose = null;
    if (b.mode === "release" && b.rel) {
      b.rel.t += dt;
      if (b.rel.t > 1.0 && b.whipT < 0 && b.recoilT < 0) {
        b.mode = "free";
        b.rel = null;
      } else {
        pose = { angleDeg: b.rel.angleDeg, pull: b.rel.pull, launcher: b.rel.launcher };
      }
      this.studio.bodyBrace = null;
    } else if (hold) {
      this.seatNow();
      b.bobT += dt;
      const sync = this._seatSync;
      pose =
        sync && sync.launcher === this.launcherName
          ? { angleDeg: sync.angleDeg, pull: sync.pull, launcher: sync.launcher }
          : { angleDeg: this._aimNow.angleDeg, pull: this._aimNow.pull, launcher: this.launcherName };
      // Life before launch (render-only: worried brows, wide eyes, braced look downrange at high pull)
      const p = Math.max(0, Math.min(1, pose.pull));
      const t = Math.max(0, Math.min(1, (p - BRACE.from) / BRACE.span));
      const worry = t * t * (3 - 2 * t);
      const d = dangerAt(this._zone, pose.angleDeg, p);
      const lvl = d ? Math.max(BRACE.calm * worry, d.state === "safe" ? 0 : BRACE.fear0 + (BRACE.top - BRACE.fear0) * d.level) : BRACE.top * worry;
      if (lvl > 0.02) {
        const a = (pose.angleDeg * Math.PI) / 180;
        this.studio.bodyBrace = { level: lvl, nx: Math.cos(a), ny: Math.sin(a) };
      } else {
        this.studio.bodyBrace = null;
      }
    } else {
      this.studio.bodyBrace = null;
    }

    const cAngle = pose && pose.launcher === "cannon" ? pose.angleDeg : this._aimNow.angleDeg;
    const cPull = pose && pose.launcher === "cannon" && b.mode !== "release" ? pose.pull : 0;
    this._placeCannon(cAngle, cPull, dt, has ? com : null);
    this._placePouch(pose, dt, has ? com : null);
    this._stepSmoke(dt);
  }

  _placeCannon(angleDeg, pull, dt, com = null) {
    const C = this.seat.cannon;
    const R = this.seat.cannon_rig || CANNON_RIG;
    const b = this.beat;
    const lift = cannonLift(angleDeg, this.seat);
    const a = (angleDeg * Math.PI) / 180;
    const ux = Math.cos(a);
    const uy = Math.sin(a);
    this.cannonPivot.rotation.z = a;
    this.cannonPivot.position.set(C.pivot[0], C.pivot[1] + lift, 0);
    this.cannonPost.scale.y = Math.max(0.02, C.pivot[1] + lift);
    this.cannonPost.position.set(C.pivot[0], 0.5 * (C.pivot[1] + lift), -0.32);
    let back = 0;
    if (b.recoilT >= 0) {
      b.recoilT += dt;
      back = recoilAt(b.recoilT);
      if (b.recoilT > CANNON.recoilOutS + CANNON.recoilBackS) b.recoilT = -1;
    }
    this.cannonMount.position.set(-ux * back, -uy * back, 0);
    if (b.mode === "release" && b.rel && b.rel.launcher === "cannon") {
      const restPlate = C.seat_m - R.plate_off;
      const startPlate = restPlate - b.rel.draw;
      let plateX = restPlate;
      if (com && b.rel.t < 0.14) {
        const [lx, ly] = this._launchWorld();
        const comR = (com[0] - lx - C.pivot[0]) * ux + (com[1] - ly - (C.pivot[1] + lift)) * uy;
        plateX = Math.max(startPlate, Math.min(restPlate + 0.065, comR - R.plate_off));
      } else {
        const k = Math.max(0, 1 - (b.recoilT < 0 ? 1 : b.recoilT / 0.22));
        plateX = restPlate + 0.06 * k;
        b.rel.exited = true;
      }
      this._setCharge(0, plateX, angleDeg);
    } else if (b.recoilT >= 0) {
      const restPlate = C.seat_m - R.plate_off;
      const k = Math.max(0, 1 - b.recoilT / 0.22);
      this._setCharge(0, restPlate + 0.06 * k, angleDeg);
    } else {
      this._setCharge(pull, null, angleDeg);
    }
  }

  _placePouch(pose, dt, com = null) {
    if (!this.sling.visible) return;
    const b = this.beat;
    const drawM = this.drawM("sling");
    let ang = this._aimNow.angleDeg;
    let pullEff = 0;
    let dOverride = null;
    let sagScale = 1.0;
    let leanOverride = null;
    let whipAmp = 0;
    let whipPhase = 0;
    let bandSag = 0;

    const live = Boolean(pose && pose.launcher === "sling" && b.mode !== "release");
    if (live) {
      ang = pose.angleDeg;
      pullEff = pose.pull;
      const slack = Math.max(0, 1 - pullEff / 0.28);
      bandSag = 0.028 * slack * slack;
    } else if (b.mode === "release" && b.rel && b.rel.launcher === "sling") {
      ang = b.rel.angleDeg;
      const a = (ang * Math.PI) / 180;
      const ux = Math.cos(a);
      const uy = Math.sin(a);
      if (!b.rel.exited) {
        let dTrack = -b.rel.draw;
        if (com) {
          const s0 = seatPose(this.seat, "sling", ang, 0, drawM);
          const [lx, ly] = this._launchWorld();
          const dB = (com[0] - lx - s0.x) * ux + (com[1] - ly - s0.y) * uy;
          dTrack = Math.max(-b.rel.draw, Math.min(0.03, Math.max(b.rel.lastD, dB)));
          b.rel.lastD = dTrack;
        } else {
          dTrack = Math.min(0.03, -b.rel.draw + (b.rel.t / 0.08) * b.rel.draw);
        }
        dOverride = dTrack;
        pullEff = Math.max(0, Math.min(1, -dTrack / Math.max(1e-4, drawM)));
        sagScale = 0.35 + 0.65 * Math.min(1, pullEff * 1.5);
        if (dTrack >= 0.015 || b.rel.t >= 0.20) {
          b.rel.exited = true;
          b.whipT = 0;
          b.whipDraw = b.rel.draw;
          b.whipAngle = ang;
        }
      }
      if (b.rel.exited && b.whipT >= 0) {
        b.whipT += dt;
        const wt = b.whipT;
        const dWhip = whipAt(wt + 0.045, b.whipDraw);
        dOverride = dWhip;
        pullEff = Math.max(0, Math.min(1, -dWhip / Math.max(1e-4, drawM)));
        sagScale = 0.22;
        leanOverride = 0.35 * Math.exp(-5 * wt);
        whipAmp = 0.055 * Math.min(1, b.rel.pull * 1.2) * Math.exp(-6.5 * wt);
        whipPhase = 34 * wt;
        if (wt > BEATS.whipSettleS * 2.2) {
          b.whipT = -1;
          b.mode = "free";
          b.rel = null;
        }
      }
    } else if (b.whipT >= 0) {
      b.whipT += dt;
      ang = b.whipAngle ?? ang;
      dOverride = whipAt(b.whipT + 0.045, b.whipDraw);
      sagScale = 0.22;
      leanOverride = 0.3 * Math.exp(-5 * b.whipT);
      whipAmp = 0.045 * Math.exp(-6.5 * b.whipT);
      whipPhase = 34 * b.whipT;
      if (b.whipT > BEATS.whipSettleS * 2.2) b.whipT = -1;
    }

    const frame = slingRigFrame(this.seat, ang, pullEff, drawM, {
      ...(dOverride != null ? { dOverride } : {}),
      sagScale,
      ...(leanOverride != null ? { leanOverride } : {}),
    });
    this._lastSlingFrame = frame;

    const prm = frame.params;
    const pKey = `${prm.cz.toFixed(4)}|${prm.cbot.toFixed(4)}|${prm.sag.toFixed(4)}`;
    if (pKey !== this._pouchKey) {
      this._pouchKey = pKey;
      this._updatePouchGeometry(this.pouch.geometry, prm);
    }
    this.pouch.position.set(frame.origin[0], frame.origin[1], 0);
    this.pouch.rotation.set(0, 0, Math.atan2(frame.eu[1], frame.eu[0]));

    const strain = live ? this._strainAt(pullEff, ang) : 0;
    this._lastBandStrain = strain;
    this.band.material.color.setHex(this._bandCol ?? LAUNCHER_TIER_COL[0]);
    if (strain > 0) this.band.material.color.lerp(this._hot || (this._hot = new THREE.Color(STRAIN.hot)), STRAIN.warmMax * strain);

    if (!this._strapRest) {
      const restF = slingRigFrame(this.seat, 30, 0, drawM);
      const t0 = restF.tips[0];
      const l0 = restF.lugs[0];
      this._strapRest = Math.hypot(t0[0] - l0[0], t0[1] - l0[1], t0[2] - l0[2]);
    }

    for (let k = 0; k < 2; k++) {
      const tip = frame.tips[k];
      const lug = frame.lugs[k];
      this._strapEndpoints[k][0] = tip;
      this._strapEndpoints[k][1] = lug;
      const len = Math.hypot(lug[0] - tip[0], lug[1] - tip[1], lug[2] - tip[2]);
      let scale = Math.max(STRAIN.thinMin, Math.min(1.12, Math.sqrt(this._strapRest / Math.max(0.05, len))));
      let trembleM = 0;
      if (strain > 0) {
        const w = Math.sin(2 * Math.PI * STRAIN.hz * this._strainT + 1.7 * k);
        scale *= 1 + 0.07 * strain * w;
        trembleM = STRAIN.trembleM * strain * Math.sin(2 * Math.PI * STRAIN.hz * 1.3 * this._strainT + 0.9 * k);
      }
      const pts = bandCurvePoints(tip, lug, {
        nSegs: BAND_SEGS,
        sagM: bandSag,
        trembleM,
        whipAmp,
        whipPhase: whipPhase + 0.8 * k,
      });
      this._updateBandGeometry(this.straps[k].geometry, pts, 0.019 * scale, 0.011 * scale);
    }
  }

  _stepSmoke(dt) {
    for (const s of this.smoke) {
      if (!s.sp.visible) continue;
      s.t += dt;
      if (s.t >= s.life) {
        s.sp.visible = false;
        continue;
      }
      s.v.multiplyScalar(Math.exp(-3 * dt));
      s.sp.position.addScaledVector(s.v, dt);
      const k = s.t / s.life;
      const r = 0.12 + 0.35 * k;
      s.sp.scale.set(r, r, 1);
      s.sp.material.opacity = 0.55 * (1 - k);
    }
  }

  /** The launcher's rest angle (the last aim), so it does not jump between launches. */
  setRestAngle(deg) {
    this._restAngle = deg;
    if (!this.aim.visible) this.setAim(null);
  }

  /**
   * The ghost of the last pull ({angleDeg, pull, speed, launcher, result}) or null: the arc of that
   * launch, small, faint and in its result's colour (grey weak, red hurt, green clear).
   */
  setGhost(g) {
    this.ghost.visible = Boolean(g) && !this._aiming;
    if (!g) {
      this._ghost = null;
      return;
    }
    const launcher = g.launcher === "cannon" || g.launcher === "sling" ? g.launcher : this.launcherName;
    const pts = this.arcAt(g.angleDeg, g.pull, Number(g.speed) || 0, launcher);
    this._ghost = { pts };
    const col = GHOST_COL[ghostKind(g.result)];
    for (const d of this.ghost.userData.dots) d.userData.face.material.color.setHex(col);
    this._setDots(this.ghost, pts, GHOST_DOTS, GHOST_DOTS.alpha);
  }

  // ---------------------------------------------------------------------------
  // Gear on Boop, warmth, sparks, stars, pops
  // ---------------------------------------------------------------------------

  _buildGear() {
    const shell = (col) => new THREE.MeshStandardMaterial({ color: col, roughness: 0.45, metalness: 0.15 });
    this.helmet = new THREE.Mesh(new THREE.SphereGeometry(1, 24, 12, 0, Math.PI * 2, 0, Math.PI * 0.55), shell(TIER_COL[1]));
    this.helmetStripe = new THREE.Mesh(
      new THREE.TorusGeometry(0.98, 0.07, 6, 28),
      new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.5 })
    );
    this.helmetStripe.rotation.x = Math.PI / 2;
    this.helmetStripe.position.y = 0.12;
    this.helmet.add(this.helmetStripe);
    this.vest = new THREE.Mesh(new THREE.SphereGeometry(1, 24, 16), shell(TIER_COL[1]));
    this.vest.material.transparent = true;
    this.vest.material.opacity = 0.92;
    this.knees = [0, 1].map(() => new THREE.Mesh(new THREE.SphereGeometry(1, 14, 10), shell(TIER_COL[1])));
    this.gearGroup = new THREE.Group();
    this.gearGroup.add(this.helmet, this.vest, ...this.knees);
    this.gearGroup.visible = false;
    this.group.add(this.gearGroup);
    this.warmSprites = [];
    for (let i = 0; i < 7; i++) {
      const sp = new THREE.Sprite(
        new THREE.SpriteMaterial({ map: this.glow, color: 0xff7a1a, transparent: true, opacity: 0, depthWrite: false, depthTest: true, blending: THREE.AdditiveBlending })
      );
      sp.visible = false;
      sp.renderOrder = 6;
      this.group.add(sp);
      this.warmSprites.push(sp);
    }
  }

  /** The gear levels {helmet, kneepads, chestpad} (0 none, 1 and up): shown on Boop at the next launch. */
  setGear(levels) {
    this.gearLv = { helmet: 0, kneepads: 0, chestpad: 0, ...(levels || {}) };
    const col = (lv) => TIER_COL[Math.max(0, Math.min(TIER_COL.length - 1, lv))];
    this.helmet.visible = this.gearLv.helmet > 0;
    this.helmet.material.color.setHex(col(this.gearLv.helmet));
    this.helmetStripe.material.color.setHex(this.gearLv.helmet >= 2 ? 0xf59e0b : 0xffffff);
    this.vest.visible = this.gearLv.chestpad > 0;
    this.vest.material.color.setHex(col(this.gearLv.chestpad));
    for (const k of this.knees) {
      k.visible = this.gearLv.kneepads > 0;
      k.material.color.setHex(col(this.gearLv.kneepads));
    }
  }

  /** The load of a part (RANGE event 7): its share of the limit. */
  setLoad(part, share) {
    if (part >= 0 && part < 7) this.warm[part] = Math.max(this.warm[part], warmth(share));
  }

  clearLoads() {
    this.warm.fill(0);
  }

  knockout() {
    this.koT = 0;
  }

  pop(part) {
    this.popPart = part;
    this.popT = 0;
    this._burst(part, 0xffffff, 18, 2.4);
  }

  sparkAt(part) {
    this._burst(part, 0xfde047, 10, 3.2);
  }

  _buildFx() {
    // Debris: a pool of boxes that fall and settle (client only)
    this.debris = [];
    const geo = new THREE.BoxGeometry(1, 1, 1);
    for (let i = 0; i < DEBRIS_MAX; i++) {
      const m = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.8 }));
      m.visible = false;
      m.castShadow = true;
      this.group.add(m);
      this.debris.push({ m, v: new THREE.Vector3(), w: new THREE.Vector3(), live: false, rest: 0, age: 0 });
    }
    // Sparks and puffs: one Points pool
    const pos = new Float32Array(SPARK_MAX * 3);
    const col = new Float32Array(SPARK_MAX * 3);
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    g.setAttribute("color", new THREE.BufferAttribute(col, 3));
    this.sparkPts = new THREE.Points(
      g,
      new THREE.PointsMaterial({ size: 0.06, vertexColors: true, transparent: true, depthWrite: false, map: this.glow, blending: THREE.AdditiveBlending })
    );
    this.sparkPts.frustumCulled = false;
    this.sparkPts.renderOrder = 7;
    this.group.add(this.sparkPts);
    this.sparks = Array.from({ length: SPARK_MAX }, () => ({ p: [0, -99, 0], v: [0, 0, 0], t: 0, life: 0, c: [1, 1, 1] }));
    this._sparkNext = 0;
    // KO stars: three small sprites around the head
    this.stars = [0, 1, 2].map(() => {
      const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: this._starTexture(), transparent: true, depthWrite: false, depthTest: false }));
      sp.scale.set(0.18, 0.18, 1);
      sp.visible = false;
      sp.renderOrder = 8;
      this.group.add(sp);
      return sp;
    });
  }

  _starTexture() {
    if (this._starTex) return this._starTex;
    const c = makeCanvas(64, 64);
    const g = c.getContext("2d");
    g.fillStyle = "#fde047";
    g.strokeStyle = "#a16207";
    g.lineWidth = 3;
    g.beginPath();
    for (let k = 0; k < 10; k++) {
      const r = k % 2 ? 12 : 28;
      const a = -Math.PI / 2 + (k * Math.PI) / 5;
      g.lineTo(32 + r * Math.cos(a), 32 + r * Math.sin(a));
    }
    g.closePath();
    g.fill();
    g.stroke();
    this._starTex = new THREE.CanvasTexture(c);
    return this._starTex;
  }

  _burst(part, hex, n, speed) {
    const c = this._centW;
    const at = part >= 0 && part < 7 ? [c[3 * part], c[3 * part + 1], c[3 * part + 2]] : this._com || [0, 0, 0];
    const col = new THREE.Color(hex);
    for (let k = 0; k < n; k++) {
      const s = this.sparks[this._sparkNext];
      this._sparkNext = (this._sparkNext + 1) % SPARK_MAX;
      const a = (k / n) * Math.PI * 2 + Math.random() * 0.4;
      const sp = speed * (0.5 + 0.5 * Math.random());
      s.p = at.slice();
      s.v = [Math.cos(a) * sp, Math.sin(a) * sp + 0.8, (Math.random() - 0.5) * 0.6];
      s.t = 0;
      s.life = 0.35 + 0.25 * Math.random();
      s.c = [col.r, col.g, col.b];
    }
  }

  _spawnDebris(it, vel) {
    const g = it.group;
    const L = it.len;
    const col = new THREE.Color(MAT_COL[it.mat] ?? 0xb0aca4);
    const dir = new THREE.Vector3(Math.cos(g.rotation.z), Math.sin(g.rotation.z), 0);
    // Where Boop went through: his centre projected on the barrier's axis
    const com = this._com || [g.position.x, g.position.y, 0];
    const hitT = L > 0 ? ((com[0] - g.position.x) * dir.x + (com[1] - g.position.y) * dir.y) / L : 0;
    const v = vel && Number.isFinite(Number(vel[0])) ? vel : [4, 0, 0];
    const chunks = debrisChunks(it.mat, L, v, hitT);
    // The oldest chunks give way when the pool is full (a third wall on stage 6)
    const free = this.debris.filter((d) => !d.live);
    const old = this.debris.filter((d) => d.live).sort((a, b) => b.age - a.age);
    const slots = free.concat(old);
    chunks.forEach((c, i) => {
      const d = slots[i];
      if (!d) return;
      d.m.scale.set(c.size[0], c.size[1], c.size[2]);
      d.m.position.set(g.position.x + dir.x * c.t * L, g.position.y + dir.y * c.t * L, (Math.random() - 0.5) * DEPTH * 0.8);
      d.m.rotation.set(Math.random() * 3, Math.random() * 3, Math.random() * 3);
      d.m.material.color.copy(col).offsetHSL(0, 0, (Math.random() - 0.5) * 0.12);
      d.m.material.transparent = it.mat === "glass";
      d.m.material.opacity = it.mat === "glass" ? 0.7 : 1;
      d.m.visible = true;
      d.v.set(c.v[0], c.v[1], c.v[2]);
      d.w.set(c.w[0], c.w[1], c.w[2]);
      d.live = true;
      d.rest = 0;
      d.age = 0;
    });
    this.look?.debris(it, slots, chunks.length, v);
  }

  clearFx() {
    for (const d of this.debris || []) {
      d.live = false;
      d.m.visible = false;
    }
    for (const s of this.sparks || []) s.life = 0;
    this.warm?.fill?.(0);
    this.koT = -1;
    this.popT = -1;
    for (const st of this.stars || []) st.visible = false;
    this.flight?.clearFx();
    this.slabs?.clear();
    this.wreck?.clear();
    this.look?.fx?.clear?.();
  }

  // ---------------------------------------------------------------------------
  // Per frame
  // ---------------------------------------------------------------------------

  /**
   * @param {number} dt  seconds
   * @param {Float32Array|null} pos  Boop's surface positions (state.interpPos), or null
   * @param {number[]} com  Boop's centre
   * @param {boolean} wearGear  show the gear (on the Range, with Boop at the launcher or in a run)
   */
  update(dt, pos, com, wearGear, camX = 0, flightState = null) {
    if (!this.group.visible) return;
    this._com = com;
    // The Far Field (docs/RANGE.md): ``com`` is his true place. His vertices are in the solver's
    // frame, which stands (ox, oy) from the world: ``comB`` is his centre in that frame
    const fb = flightState?.far || null;
    const comB = fb && com ? [com[0] - fb.ox, com[1] - fb.oy, com[2] || 0] : com;
    if (camX !== this.frame.cx) this.frame.cx = camX;
    this._updateWorld();
    const floorY = this.rigY;
    // Debris
    for (const d of this.debris) {
      if (!d.live) continue;
      d.age += dt;
      d.v.y -= 9.81 * dt;
      d.m.position.addScaledVector(d.v, dt);
      d.m.rotation.x += d.w.x * dt;
      d.m.rotation.y += d.w.y * dt;
      d.m.rotation.z += d.w.z * dt;
      const bottom = floorY + 0.5 * d.m.scale.y;
      if (d.m.position.y < bottom) {
        d.m.position.y = bottom;
        d.v.y = Math.abs(d.v.y) * 0.25;
        d.v.x *= 0.6;
        d.v.z *= 0.6;
        d.w.multiplyScalar(0.5);
        if (Math.abs(d.v.y) < 0.3) {
          d.v.y = 0;
          d.rest += dt;
        }
      }
    }
    // The bell's ring: a short swing and a ring that grows and fades
    for (const it of this.items.values()) {
      if (it.kind !== "target" || it.ringT < 0) continue;
      it.ringT += dt;
      const t = it.ringT;
      const k = it.ringStrength || 1;
      it.holder.rotation.z = 0.12 * k * Math.exp(-3 * t) * Math.sin(18 * t);
      it.ring.visible = t < 0.9;
      const s = (0.6 + 1.6 * t) * it.len * 0.5;
      it.ring.scale.set(s, s, 1);
      it.ring.material.opacity = Math.max(0, 0.7 * (1 - t / 0.9));
      if (t > 1.5) {
        it.ringT = -1;
        it.holder.rotation.z = 0;
      }
    }
    // Sparks
    const P = this.sparkPts.geometry.attributes.position.array;
    const C = this.sparkPts.geometry.attributes.color.array;
    for (let i = 0; i < SPARK_MAX; i++) {
      const s = this.sparks[i];
      if (s.life > 0 && s.t < s.life) {
        s.t += dt;
        s.v[1] -= 6 * dt;
        s.p[0] += s.v[0] * dt;
        s.p[1] += s.v[1] * dt;
        s.p[2] += s.v[2] * dt;
        const f = Math.max(0, 1 - s.t / s.life);
        P.set(s.p, 3 * i);
        C.set([s.c[0] * f, s.c[1] * f, s.c[2] * f], 3 * i);
      } else {
        P[3 * i + 1] = -999;
        C[3 * i] = C[3 * i + 1] = C[3 * i + 2] = 0;
      }
    }
    this.sparkPts.geometry.attributes.position.needsUpdate = true;
    this.sparkPts.geometry.attributes.color.needsUpdate = true;
    // Parts: centres, gear, warmth, stars
    const surf = this.parts.surf;
    // Boop is there (the seat moves his picture); his parts are known (the gear and the warmth)
    const body = Boolean(pos && pos.length >= 3 && com);
    const has = body && surf.length > 0 && pos.length >= surf.length * 3;
    this.gearGroup.visible = Boolean(has && wearGear);
    if (has) {
      partCentroids(pos, surf, 7, this._cent, this._counts);
      if (!this._radiusReady) this._measureRadius(pos, surf);
      if (wearGear) this._placeGear(); // in the body's own frame: the gear group carries the seat's transform
    }
    // The seat's render transform this frame (the seat and the release's hand-off)
    this._seatBeats(body, dt, comB);
    let frameM = null; // the solver's frame in the world: the origin's move alone
    if (fb && body) {
      frameM = stretchMatrix(fb.ox, fb.oy, comB, 1, 0, 1);
      if (this.bodyM) {
        // The seat's own transform (the release's hand-off), then the origin
        const m = this.bodyM.slice();
        m[12] += fb.ox;
        m[13] += fb.oy;
        this._applyBody(m);
      } else {
        // His exact body at his true place, with the stretch of his speed along his path
        this._applyBody(stretchMatrix(fb.ox, fb.oy, comB, fb.dx, fb.dy, fb.s, fb.g, fb.lift));
      }
    }
    this._frameGroup(this.slabs?.group, frameM);
    // The marks on his skin, a stump and its strands go with the body's own matrix. The drops, the
    // smears and a lost limb are things in the world: they lie at their true places. A limb takes
    // his matrix at the tear and loses it as it leaves him (range_look/hurt.js frame, limbFollow).
    if (this.look?.hurt?.frame) this.look.hurt.frame(frameM, frameM ? this.bodyM || frameM : null, comB, fb);
    else this._frameGroup(this.look?.hurt?.group, frameM ? this.bodyM || frameM : null);
    const cw = this._centW;
    for (let i = 0; i < 7; i++) {
      const q = [this._cent[3 * i], this._cent[3 * i + 1], this._cent[3 * i + 2]];
      const w = this.bodyM ? applyMatrix(this.bodyM, q) : q;
      cw[3 * i] = w[0];
      cw[3 * i + 1] = w[1];
      cw[3 * i + 2] = w[2];
    }
    // His drawn size (the Far Field draws him bigger as the frame grows): the halos and the stars
    // take it, or they hide inside his body
    const G = matrixSize(this.bodyM);
    for (let i = 0; i < 7; i++) {
      const sp = this.warmSprites[i];
      const w = this.warm[i];
      sp.visible = Boolean(has) && w > 0.01;
      if (!sp.visible) continue;
      // A halo behind the part (the body hides its middle): his face and his squash stay clear
      sp.position.set(cw[3 * i], cw[3 * i + 1], cw[3 * i + 2] - this._radius[i] * 1.1 * G);
      const r = this._radius[i] * 1.6 * G;
      sp.scale.set(r, r, 1);
      sp.material.color.setRGB(1, 0.62 - 0.5 * w, 0.12 * (1 - w));
      sp.material.opacity = 0.12 + 0.3 * w;
    }
    if (this.koT >= 0) {
      this.koT += dt;
      const on = this.koT < 2.0 && has;
      for (let k = 0; k < 3; k++) {
        const st = this.stars[k];
        st.visible = on;
        if (!on) continue;
        const a = this.koT * 5 + (k * Math.PI * 2) / 3;
        const r = this._radius[0] * 2.2 * G;
        st.position.set(cw[0] + Math.cos(a) * r, cw[1] + this._radius[0] * 1.5 * G + Math.sin(a) * r * 0.3, cw[2] + 0.15 * G);
        st.scale.set(0.18 * G, 0.18 * G, 1);
      }
      if (!on) this.koT = -1;
    }
    this.flight?.update(
      dt,
      com,
      flightState?.vel || null,
      camX,
      Boolean(flightState?.hold),
      Number(flightState?.glide || 0),
      Boolean(flightState?.inFlight)
    );
    this.slabs?.syncSlabs(flightState?.slabs || null);
    this.wreck?.update(dt, flightState?.wreckPrev || null, flightState?.wreckCurr || null, performance.now());
    if (this.look) {
      this.look.update(dt, com, pos, flightState?.detachedLimbs || null, comB);
    } else {
      this._syncFallbackLimbs(flightState?.detachedLimbs || null);
    }
  }

  /** Lightweight detached soft-body limb meshes when RangeLook is disabled (?look=off). */
  _syncFallbackLimbs(detachedLimbs) {
    if (!Array.isArray(detachedLimbs) || !detachedLimbs.length) {
      this._clearFallbackLimbs();
      return;
    }
    const sb = this.studio.surfaceBuffers;
    const surf = this.parts.surf;
    if (!sb || !surf.length) return;
    if (!this._fbLimbs) this._fbLimbs = new Map();
    const mat =
      this._fbLimbMat ||
      (this._fbLimbMat = new THREE.MeshStandardMaterial({
        color: this.studio.skinMaterial?.color || 0xff7f5c,
        roughness: 0.45,
        side: THREE.DoubleSide,
      }));
    if (this.studio.skinMaterial?.color) mat.color.copy(this.studio.skinMaterial.color);
    const active = new Set();
    for (const dl of detachedLimbs) {
      if (!dl || dl.body !== 0 || !dl.pos || !dl.pos.length) continue;
      active.add(dl.part);
      let entry = this._fbLimbs.get(dl.part);
      if (!entry) {
        const { verts, tris } = partLocalTriangles(sb.skinIndices, sb.skinIndexCount, surf, dl.part);
        if (tris.length < 9 || verts.length !== dl.n_surf) continue;
        const buf = new Float32Array(dl.pos.length);
        buf.set(dl.pos);
        const posAttr = new THREE.BufferAttribute(buf, 3);
        posAttr.setUsage(THREE.DynamicDrawUsage);
        const geo = new THREE.BufferGeometry();
        geo.setAttribute("position", posAttr);
        geo.setIndex(new THREE.BufferAttribute(tris, 1));
        geo.computeVertexNormals();
        const mesh = new THREE.Mesh(geo, mat);
        mesh.castShadow = true;
        mesh.frustumCulled = false;
        this.group.add(mesh);
        entry = { mesh, posAttr };
        this._fbLimbs.set(dl.part, entry);
      }
      if (entry.posAttr.array.length === dl.pos.length) {
        entry.posAttr.array.set(dl.pos);
        entry.posAttr.needsUpdate = true;
        entry.mesh.geometry.computeVertexNormals();
      }
    }
    for (const [part, entry] of this._fbLimbs) {
      if (!active.has(part)) {
        this.group.remove(entry.mesh);
        entry.mesh.geometry.dispose();
        this._fbLimbs.delete(part);
      }
    }
  }

  _clearFallbackLimbs() {
    if (!this._fbLimbs) return;
    for (const entry of this._fbLimbs.values()) {
      this.group.remove(entry.mesh);
      entry.mesh.geometry.dispose();
    }
    this._fbLimbs.clear();
  }

  /** The view's frame now (from the page's camera): its centre x, width and height (m) and fov. */
  setFrame(cx, w, h, fovDeg) {
    const f = this.frame;
    f.cx = cx;
    f.w = w;
    f.h = h;
    f.fov = fovDeg;
  }

  /** The ground, the lane and the parallax layers round the camera (any stage width). */
  _updateWorld() {
    const f = this.frame;
    const floorY = this.studio.roomMin[1];
    const cx = f.cx;
    this.ground.position.x = cx;
    this.lane.position.x = Math.round(cx / LAYER.laneM) * LAYER.laneM;
    this.far.position.x = Math.round(cx / LAYER.hills.period) * LAYER.hills.period;
    // Posts every 5 m; a pennant post at each 25 m
    {
      const L = LAYER.posts;
      const half = layerHalfWidth(f.w, f.h, f.fov, L.z);
      let [k0, k1] = layerSlots(cx, half, L.period);
      const stride = Math.max(1, Math.ceil((k1 - k0 + 1) / L.pool));
      k0 = Math.floor(k0 / stride) * stride;
      const M = this._postM || (this._postM = new THREE.Matrix4());
      let n = 0;
      let pn = 0;
      for (let k = k0; k <= k1 && n < L.pool; k += stride) {
        const x = k * L.period;
        if (k % L.pennantEvery === 0) {
          const g = this.pennants[pn++];
          if (g) {
            const mi = Math.round(k / L.pennantEvery);
            g.visible = true;
            g.position.set(x, floorY, this.postZ - 0.05);
            const flags = g.userData.flags;
            const shape = mi % 2 === 0 ? 0 : 1;
            flags[0].visible = shape === 0;
            flags[1].visible = shape === 1;
            flags[shape].material.color.setHex(PENNANT_COL[((mi % PENNANT_COL.length) + PENNANT_COL.length) % PENNANT_COL.length]);
          }
        }
        M.makeTranslation(x, floorY + 4.5, this.postZ);
        this.postMesh.setMatrixAt(n, M);
        for (let t = 0; t < 8; t++) {
          M.makeTranslation(x, floorY + 1 + t, this.postZ + 0.04);
          this.tickMesh.setMatrixAt(n * 8 + t, M);
          M.makeTranslation(x, floorY + 0.5 + t, this.postZ + 0.04);
          this.halfMesh.setMatrixAt(n * 8 + t, M);
        }
        n++;
      }
      for (let i = pn; i < this.pennants.length; i++) this.pennants[i].visible = false;
      this.postMesh.count = n;
      this.tickMesh.count = n * 8;
      this.halfMesh.count = n * 8;
      for (const m of [this.postMesh, this.tickMesh, this.halfMesh]) m.instanceMatrix.needsUpdate = true;
    }
    // Cut-outs
    {
      const L = LAYER.mid;
      const half = layerHalfWidth(f.w, f.h, f.fov, L.z);
      const [k0, k1] = layerSlots(cx, half, L.period);
      let n = 0;
      for (let k = k0; k <= k1 && n < this.mids.length; k++) {
        const g = this.mids[n++];
        const kind = Math.floor(slotHash(k, 11) * 3);
        g.userData.kinds.forEach((m, i) => (m.visible = i === kind));
        const sc = 0.45 + 0.35 * slotHash(k, 12);
        g.scale.set(sc, sc, 1);
        g.position.set(k * L.period + (slotHash(k, 13) - 0.5) * 10, floorY, -L.z - 2 * slotHash(k, 14));
        g.visible = true;
      }
      for (let i = n; i < this.mids.length; i++) this.mids[i].visible = false;
    }
    // Clouds
    {
      const L = LAYER.clouds;
      const half = layerHalfWidth(f.w, f.h, f.fov, L.z);
      const [k0, k1] = layerSlots(cx, half, L.period);
      let n = 0;
      for (let k = k0; k <= k1 && n < this.clouds.length; k++) {
        const m = this.clouds[n++];
        const w = 16 + 14 * slotHash(k, 21);
        m.scale.set(w, w, 1);
        m.position.set(k * L.period + (slotHash(k, 22) - 0.5) * 30, floorY + 10 + 20 * slotHash(k, 23), -L.z + 1);
        m.visible = true;
      }
      for (let i = n; i < this.clouds.length; i++) this.clouds[i].visible = false;
    }
  }

  _measureRadius(pos, surf) {
    const c = this._cent;
    const sum = new Float64Array(7);
    const cnt = new Int32Array(7);
    for (let i = 0; i < surf.length; i++) {
      const p = surf[i];
      if (p >= 7) continue;
      const dx = pos[3 * i] - c[3 * p];
      const dy = pos[3 * i + 1] - c[3 * p + 1];
      const dz = pos[3 * i + 2] - c[3 * p + 2];
      sum[p] += dx * dx + dy * dy + dz * dz;
      cnt[p] += 1;
    }
    for (let p = 0; p < 7; p++) this._radius[p] = cnt[p] ? Math.sqrt(sum[p] / cnt[p]) : 0.06;
    this._radiusReady = true;
  }

  _placeGear() {
    const c = this._cent;
    const head = new THREE.Vector3(c[0], c[1], c[2]);
    const torso = new THREE.Vector3(c[3], c[4], c[5]);
    const pelvis = new THREE.Vector3(c[6], c[7], c[8]);
    const up = new THREE.Vector3().subVectors(head, torso);
    if (up.lengthSq() < 1e-8) up.set(0, 1, 0);
    up.normalize();
    const q = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), up);
    const rh = this._radius[0] * 1.32;
    this.helmet.position.copy(head).addScaledVector(up, this._radius[0] * 0.1);
    this.helmet.quaternion.copy(q);
    this.helmet.scale.setScalar(rh);
    const mid = new THREE.Vector3().addVectors(torso, pelvis).multiplyScalar(0.5);
    const len = torso.distanceTo(pelvis);
    const rt = Math.max(this._radius[1], this._radius[2]) * 1.16;
    this.vest.position.copy(mid);
    this.vest.quaternion.copy(q);
    this.vest.scale.set(rt, Math.max(rt, 0.5 * len + rt * 0.75), rt * 0.95);
    for (let k = 0; k < 2; k++) {
      const p = 5 + k;
      const knee = this.knees[k];
      knee.position.set(c[3 * p], c[3 * p + 1], c[3 * p + 2]);
      knee.quaternion.copy(q);
      const r = this._radius[p] * 0.85;
      knee.scale.set(r * 1.1, r * 0.9, r * 1.1);
    }
  }

  /** The world centre of part ``i`` as drawn (with the seat's transform; for tests). */
  partCentre(i) {
    return [this._centW[3 * i], this._centW[3 * i + 1], this._centW[3 * i + 2]];
  }
}
