/**
 * The Far Field's picture (docs/RANGE.md "The Far Field"): the ground bands, the updraft chimneys,
 * the stretch catchers, the launch rail, the landmarks, the clouds and the wind over the field,
 * the trench of a skid and the mark of each touchdown.
 *
 * All of it is made in code from the server's own layout (client/src/range_far.js makeFarLayout).
 * Each thing stands at its true place: the page draws the world in true coordinates and moves
 * only Boop's exact body by the Far Field's origin (range_view.js). No text and no number stands
 * in the play space: the distance is at the edge (range_flight_ui.js).
 */

import * as THREE from "../vendor/three/three.module.min.js";
import { matrixSize } from "./range_logic.js";
import { RangeZonesView } from "./range_zones_view.js";

const LANE_Z0 = -1.5; // the bands' strip across the lane (m)
const LANE_Z1 = 1.1;
const BAND_POOL = 5; // strips of one kind in view at the same time
const HILL_COLS = 120;
// A window in the jelly around Boop while he is in a hill: the face keeps HOLE.keep of its
// opacity over him, the window's radius is HOLE.r of his drawn size, and it opens in HOLE.tauS
const HOLE = Object.freeze({ keep: 0.2, r: 0.75, tauS: 0.12 });
const PUFF_POOL = 72;
const WIND_POOL = 26;
const TRENCH_POOL = 64;
const MARK_POOL = 10;
const POST_POOL = 26;
const TIE_POOL = 60; // the rail's cross ties
// The land far behind the lane, seen from the air: a quilt of fields that repeats each QUILT.period
// metres, from QUILT.near to QUILT.far behind the lane, under a haze that grows with the distance
const QUILT = Object.freeze({ period: 1200, near: 60, far: 9000, wide: 18000 });

const COL = Object.freeze({
  pond: 0x2f8fd6,
  pondDeep: 0x1b5f9c,
  bank: 0xd9c79a,
  meadow: 0x19b8a6,
  meadowLine: 0xfff6d5,
  ice: 0xcfeeff,
  hills: 0xff7fb0,
  hillsDeep: 0xd9539a,
  air: 0x9fdcff,
  band: 0xe2433a,
  // The band's colour with each level of the Band Crew (range_far.js setCrew): the crew's own look
  crewBand: [0xe2433a, 0xf2811d, 0xe8c417, 0x39b86c, 0x8b5cf6],
  balloon: [0xffc233, 0xff6b5c, 0x6bd2ff, 0xb48cff],
  rail: [0x000000, 0x22b3a6, 0xf2b01e, 0x8b5cf6], // none, the Hop Rail, the Zip Rail, the Sky Rail
  railTrim: [0x000000, 0x4a5568, 0x4a5568, 0xfacc15],
  steel: 0x5b6676,
});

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
    const r = g.createRadialGradient(32, 32, 2, 32, 32, 31);
    r.addColorStop(0, "rgba(255,255,255,1)");
    r.addColorStop(0.55, "rgba(255,255,255,0.55)");
    r.addColorStop(1, "rgba(255,255,255,0)");
    g.fillStyle = r;
    g.fillRect(0, 0, 64, 64);
  });
}

function puffTex() {
  return canvasTex(128, 64, (g) => {
    const blob = (x, y, r, a) => {
      const gr = g.createRadialGradient(x, y, 1, x, y, r);
      gr.addColorStop(0, `rgba(255,255,255,${a})`);
      gr.addColorStop(1, "rgba(255,255,255,0)");
      g.fillStyle = gr;
      g.fillRect(x - r, y - r, 2 * r, 2 * r);
    };
    blob(40, 38, 26, 0.95);
    blob(66, 30, 30, 1);
    blob(92, 40, 24, 0.9);
    blob(64, 44, 34, 0.8);
  });
}

function streakTex() {
  return canvasTex(128, 8, (g) => {
    const gr = g.createLinearGradient(0, 0, 128, 0);
    gr.addColorStop(0, "rgba(255,255,255,0)");
    gr.addColorStop(0.7, "rgba(255,255,255,0.9)");
    gr.addColorStop(1, "rgba(255,255,255,0)");
    g.fillStyle = gr;
    g.fillRect(0, 2, 128, 4);
  });
}

/** One tile of each band's top (2 m by the strip's depth). */
function bandTex(kind) {
  return canvasTex(
    128,
    128,
    (g, w, h) => {
      if (kind === "meadow") {
        g.fillStyle = "#19b8a6";
        g.fillRect(0, 0, w, h);
        g.fillStyle = "#12a091";
        g.fillRect(0, 0, w / 2, h);
        g.strokeStyle = "rgba(255,246,213,0.85)";
        g.lineWidth = 5;
        g.beginPath();
        g.arc(w / 2, h / 2, 34, 0, Math.PI * 2);
        g.stroke();
        g.lineWidth = 3;
        g.strokeRect(1.5, 1.5, w - 3, h - 3);
      } else if (kind === "ice") {
        g.fillStyle = "#d6f1ff";
        g.fillRect(0, 0, w, h);
        g.strokeStyle = "rgba(255,255,255,0.95)";
        g.lineWidth = 2;
        g.beginPath();
        g.moveTo(8, 20);
        g.lineTo(52, 46);
        g.lineTo(44, 96);
        g.moveTo(52, 46);
        g.lineTo(110, 30);
        g.moveTo(80, 124);
        g.lineTo(96, 80);
        g.lineTo(126, 70);
        g.stroke();
        g.fillStyle = "rgba(150,205,240,0.35)";
        g.fillRect(0, h - 26, w, 26);
      } else {
        // The pond's water: slow light bands
        g.fillStyle = "#2f8fd6";
        g.fillRect(0, 0, w, h);
        g.strokeStyle = "rgba(255,255,255,0.38)";
        g.lineWidth = 3;
        for (let i = 0; i < 4; i++) {
          g.beginPath();
          const y = 16 + i * 30;
          g.moveTo(0, y);
          g.bezierCurveTo(32, y - 9, 64, y + 9, 128, y);
          g.stroke();
        }
      }
    },
    true
  );
}

const hex = (n) => `#${(Number(n) >>> 0).toString(16).padStart(6, "0").slice(-6)}`;

/** The quilt of fields (one period), in the stage's own greens. */
function quiltTex(pal) {
  const g0 = pal?.ground?.grass || {};
  const g1 = pal?.ground?.grass2 || {};
  const cols = [g0.base ?? 0x6fa544, g1.base ?? 0x8db44c, g0.lit ?? 0xb4cf62, g1.lit ?? 0xd5dc7a, g0.shade ?? 0x3d6b34, 0xd9c77a, 0xbfa581].map(hex);
  return canvasTex(
    512,
    512,
    (g, w, h) => {
      g.fillStyle = cols[0];
      g.fillRect(0, 0, w, h);
      // Fields: rows of strips of unlike widths (the same picture each time: no random call)
      let seed = 7;
      const rnd = () => ((seed = (seed * 16807) % 2147483647) % 1000) / 1000;
      let y = 0;
      while (y < h) {
        const rh = 34 + Math.round(rnd() * 60);
        let x = -Math.round(rnd() * 40);
        while (x < w) {
          const rw = 40 + Math.round(rnd() * 110);
          g.fillStyle = cols[Math.floor(rnd() * cols.length)];
          g.globalAlpha = 0.5 + 0.4 * rnd();
          g.fillRect(x, y, rw, Math.min(rh, h - y));
          // furrows
          g.globalAlpha = 0.07;
          g.fillStyle = "#000";
          for (let k = 4; k < rw; k += 7) g.fillRect(x + k, y, 1, Math.min(rh, h - y));
          x += rw;
        }
        y += rh;
      }
      // Hedges between the rows, and one pale road
      g.globalAlpha = 0.55;
      g.strokeStyle = cols[4];
      g.lineWidth = 3;
      seed = 7;
      y = 0;
      while (y < h) {
        const rh = 34 + Math.round(rnd() * 60);
        g.beginPath();
        g.moveTo(0, y + 0.5);
        g.lineTo(w, y + 0.5);
        g.stroke();
        let x = -Math.round(rnd() * 40);
        while (x < w) {
          x += 40 + Math.round(rnd() * 110);
          rnd();
          rnd();
        }
        y += rh;
      }
      g.globalAlpha = 0.7;
      g.strokeStyle = "#e9dcc0";
      g.lineWidth = 4;
      g.beginPath();
      g.moveTo(0, 300);
      g.bezierCurveTo(140, 250, 330, 360, 512, 300);
      g.stroke();
      g.globalAlpha = 1;
    },
    true
  );
}

/** The haze over the far land: clear near the lane, the horizon's colour far out. */
function hazeTex() {
  return canvasTex(4, 128, (g, w, h) => {
    const img = g.createImageData(w, h);
    for (let y = 0; y < h; y++) {
      const v = 1 - y / (h - 1); // 1: far
      const a = Math.min(1, 1.03 * Math.pow(v, 0.55));
      for (let x = 0; x < w; x++) {
        const o = 4 * (y * w + x);
        img.data[o] = img.data[o + 1] = img.data[o + 2] = 255;
        img.data[o + 3] = Math.round(255 * a);
      }
    }
    g.putImageData(img, 0, 0);
  });
}

function arrowTex() {
  return canvasTex(
    32,
    128,
    (g, w, h) => {
      g.clearRect(0, 0, w, h);
      g.strokeStyle = "rgba(255,255,255,0.9)";
      g.lineWidth = 5;
      g.lineCap = "round";
      for (let i = 0; i < 2; i++) {
        const y = 40 + i * 64;
        g.beginPath();
        g.moveTo(5, y);
        g.lineTo(16, y - 22);
        g.lineTo(27, y);
        g.stroke();
      }
    },
    true
  );
}

function disposeTree(obj) {
  obj.traverse((o) => {
    o.geometry?.dispose?.();
    const m = o.material;
    if (Array.isArray(m)) m.forEach((x) => x.dispose?.());
    else m?.dispose?.();
  });
}

const std = (color, rough = 0.6, extra = {}) => new THREE.MeshStandardMaterial({ color, roughness: rough, ...extra });

// ---------------------------------------------------------------------------
// Landmarks: each one is ours, made of plain solids. ``size`` is its height in metres.
// ---------------------------------------------------------------------------

const LANDMARK = Object.freeze({
  cone: { size: 5, z: -5 },
  spring: { size: 9, z: -7 },
  donut: { size: 16, z: -10 },
  // From 1 km on he passes high and fast, and the frame at the lane is 80 m wide or less. So these
  // stand far behind the lane and are huge: each one is on the horizon from each height, for about
  // 1 km of his flight, and each one fills more of the sky than the one before (the camera's far
  // plane is 2,600 m behind the lane: client/src/range_mode.js).
  duck: { size: 200, z: -1500 },
  pancakes: { size: 240, z: -1600 },
  lamp: { size: 300, z: -1700 },
  moon: { size: 380, z: -1900 },
  cheese: { size: 460, z: -2000 },
  ringworld: { size: 560, z: -2150 },
  goldboop: { size: 680, z: -2300 },
});

function makeLandmark(kind) {
  const g = new THREE.Group();
  const L = LANDMARK[kind] || LANDMARK.cone;
  const s = L.size;
  const add = (geo, mat, x = 0, y = 0, z = 0) => {
    const m = new THREE.Mesh(geo, mat);
    m.position.set(x, y, z);
    g.add(m);
    return m;
  };
  if (kind === "cone") {
    add(new THREE.BoxGeometry(0.62 * s, 0.06 * s, 0.62 * s), std(0x2b2f36), 0, 0.03 * s);
    add(new THREE.CylinderGeometry(0.04 * s, 0.26 * s, 0.94 * s, 20), std(0xff7a1a, 0.5), 0, 0.53 * s);
    add(new THREE.CylinderGeometry(0.135 * s, 0.175 * s, 0.14 * s, 20), std(0xffffff, 0.4), 0, 0.5 * s);
  } else if (kind === "spring") {
    const pts = [];
    for (let i = 0; i <= 160; i++) {
      const t = i / 160;
      const a = t * Math.PI * 2 * 6.5;
      pts.push(new THREE.Vector3(Math.cos(a) * 0.2 * s, 0.04 * s + t * 0.9 * s, Math.sin(a) * 0.2 * s));
    }
    add(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 260, 0.028 * s, 8), std(0x9aa7b8, 0.3, { metalness: 0.6 }));
    add(new THREE.CylinderGeometry(0.26 * s, 0.26 * s, 0.05 * s, 24), std(0xd9431f, 0.5), 0, 0.975 * s);
  } else if (kind === "donut") {
    const d = add(new THREE.TorusGeometry(0.36 * s, 0.14 * s, 18, 40), std(0xe0a85a, 0.7), 0, 0.5 * s);
    const ice = add(new THREE.TorusGeometry(0.36 * s, 0.145 * s, 18, 40, Math.PI * 2), std(0xff7fb0, 0.35), 0, 0.5 * s, 0.03 * s);
    ice.scale.set(1, 1, 0.82);
    d.rotation.y = ice.rotation.y = 0.35;
    const cols = [0xffffff, 0x6bd2ff, 0xffc233, 0x7ee081];
    for (let i = 0; i < 26; i++) {
      const a = (i / 26) * Math.PI * 2 + (i % 3) * 0.11;
      const r = (0.3 + 0.12 * ((i * 7) % 5) / 4) * s;
      const sp = add(new THREE.CapsuleGeometry(0.012 * s, 0.04 * s, 3, 6), std(cols[i % 4], 0.4), Math.cos(a) * r, 0.5 * s + Math.sin(a) * r, 0.15 * s);
      sp.rotation.z = a * 2.3;
    }
  } else if (kind === "duck") {
    const yel = std(0xffd21f, 0.35);
    const body = add(new THREE.SphereGeometry(0.36 * s, 28, 20), yel, 0, 0.3 * s);
    body.scale.set(1.25, 0.82, 1);
    add(new THREE.SphereGeometry(0.22 * s, 24, 18), yel, 0.26 * s, 0.68 * s);
    const tail = add(new THREE.ConeGeometry(0.14 * s, 0.3 * s, 14), yel, -0.44 * s, 0.46 * s);
    tail.rotation.z = 0.9;
    const beak = add(new THREE.SphereGeometry(0.1 * s, 16, 12), std(0xff7a1a, 0.4), 0.47 * s, 0.64 * s);
    beak.scale.set(1.3, 0.5, 1);
    add(new THREE.SphereGeometry(0.035 * s, 10, 8), std(0x15181d, 0.3), 0.37 * s, 0.76 * s, 0.17 * s);
  } else if (kind === "pancakes") {
    for (let i = 0; i < 7; i++) {
      const p = add(new THREE.CylinderGeometry(0.42 * s, 0.44 * s, 0.1 * s, 36), std(i % 2 ? 0xe3a857 : 0xd4964a, 0.75), ((i * 37) % 9 - 4) * 0.008 * s, (0.06 + i * 0.105) * s);
      p.rotation.y = i;
    }
    const syrup = add(new THREE.CylinderGeometry(0.34 * s, 0.4 * s, 0.035 * s, 36), std(0x8a4b14, 0.15), 0, 0.76 * s);
    syrup.scale.set(1, 1, 0.9);
    add(new THREE.BoxGeometry(0.2 * s, 0.07 * s, 0.2 * s), std(0xfff1a8, 0.35), 0.04 * s, 0.81 * s);
    for (let i = 0; i < 5; i++) {
      const a = i * 1.26 + 0.4;
      add(new THREE.CapsuleGeometry(0.035 * s, 0.22 * s + 0.05 * s * (i % 3), 4, 8), std(0x8a4b14, 0.15), Math.cos(a) * 0.41 * s, 0.6 * s - 0.03 * s * (i % 3), Math.sin(a) * 0.41 * s);
    }
  } else if (kind === "lamp") {
    add(new THREE.CylinderGeometry(0.16 * s, 0.24 * s, 0.2 * s, 28), std(0x8a93a6, 0.3, { metalness: 0.7 }), 0, 0.1 * s);
    const glass = add(
      new THREE.CylinderGeometry(0.1 * s, 0.17 * s, 0.62 * s, 28),
      new THREE.MeshStandardMaterial({ color: 0x8b5cf6, roughness: 0.15, transparent: true, opacity: 0.55, emissive: 0x4c1d95, emissiveIntensity: 0.5 }),
      0,
      0.51 * s
    );
    glass.renderOrder = 1;
    const wax = new THREE.MeshStandardMaterial({ color: 0xff5fa2, roughness: 0.3, emissive: 0xff2d7a, emissiveIntensity: 0.6 });
    g.userData.blobs = [];
    for (let i = 0; i < 4; i++) {
      const b = add(new THREE.SphereGeometry((0.045 + 0.02 * (i % 2)) * s, 16, 12), wax, ((i % 2) - 0.5) * 0.06 * s, (0.3 + 0.13 * i) * s);
      g.userData.blobs.push({ m: b, y0: 0.26 * s, y1: 0.76 * s, ph: i * 1.7, sp: 0.05 + 0.02 * i });
    }
    add(new THREE.CylinderGeometry(0.06 * s, 0.1 * s, 0.14 * s, 28), std(0x8a93a6, 0.3, { metalness: 0.7 }), 0, 0.89 * s);
  } else if (kind === "moon") {
    // A moon that fell on the field: half in the ground, with craters
    const r = 0.5 * s;
    add(new THREE.SphereGeometry(r, 48, 32), std(0xd9dbe2, 0.95), 0, 0.28 * s);
    const dark = std(0xb1b5c2, 1);
    const spots = [[0.2, 0.55, 0.9, 0.16], [-0.45, 0.3, 0.8, 0.11], [0.5, 0.2, 0.75, 0.08], [-0.1, 0.1, 0.99, 0.2], [-0.6, 0.6, 0.5, 0.09], [0.1, 0.85, 0.5, 0.07]];
    for (const [x, y, z, k] of spots) {
      const n = new THREE.Vector3(x, y, z).normalize();
      const c = add(new THREE.CircleGeometry(k * r, 24), dark, n.x * r * 1.003, 0.28 * s + n.y * r * 1.003, n.z * r * 1.003);
      c.lookAt(n.x * r * 3, 0.28 * s + n.y * r * 3, n.z * r * 3);
    }
    const flag = add(new THREE.BoxGeometry(0.012 * s, 0.1 * s, 0.012 * s), std(0xf5f5f5), 0.08 * s, 0.82 * s, 0.05 * s);
    flag.rotation.z = -0.1;
    add(new THREE.BoxGeometry(0.06 * s, 0.035 * s, 0.004 * s), std(0xff7f5c, 0.5), 0.116 * s, 0.852 * s, 0.05 * s);
  } else if (kind === "cheese") {
    const shape = new THREE.Shape();
    shape.moveTo(-0.6 * s, 0);
    shape.lineTo(0.6 * s, 0);
    shape.lineTo(0.6 * s, 0.75 * s);
    shape.closePath();
    const wedge = add(new THREE.ExtrudeGeometry(shape, { depth: 0.5 * s, bevelEnabled: false }), std(0xffcf3d, 0.6), 0, 0, -0.25 * s);
    wedge.castShadow = false;
    const hole = std(0xe0a51c, 0.8);
    const holes = [[-0.1, 0.12, 0.09], [0.3, 0.3, 0.07], [0.42, 0.1, 0.05], [0.1, 0.3, 0.04], [0.5, 0.52, 0.05], [-0.34, 0.06, 0.04]];
    for (const [x, y, k] of holes) add(new THREE.CircleGeometry(k * s, 24), hole, x * s, y * s, 0.2505 * s);
  } else if (kind === "ringworld") {
    const ring = add(new THREE.TorusGeometry(0.46 * s, 0.035 * s, 14, 90), std(0x7c8aa5, 0.4, { metalness: 0.6 }), 0, 0.5 * s);
    ring.rotation.y = 0.5;
    const inner = add(new THREE.TorusGeometry(0.46 * s, 0.028 * s, 6, 90), std(0x4ade80, 0.7), 0, 0.5 * s);
    inner.rotation.y = 0.5;
    inner.scale.set(0.985, 0.985, 1.4);
    add(new THREE.SphereGeometry(0.07 * s, 24, 18), new THREE.MeshBasicMaterial({ color: 0xfff1a8 }), 0, 0.5 * s);
  } else {
    // goldboop: a golden statue of a round friend on a plinth
    const gold = std(0xf5c542, 0.25, { metalness: 0.85 });
    add(new THREE.BoxGeometry(0.5 * s, 0.14 * s, 0.4 * s), std(0xe8e2d4, 0.8), 0, 0.07 * s);
    const body = add(new THREE.SphereGeometry(0.2 * s, 28, 20), gold, 0, 0.4 * s);
    body.scale.set(1, 1.2, 0.9);
    add(new THREE.SphereGeometry(0.17 * s, 28, 20), gold, 0, 0.74 * s);
    for (const sx of [-1, 1]) {
      const arm = add(new THREE.CapsuleGeometry(0.045 * s, 0.2 * s, 6, 12), gold, sx * 0.25 * s, 0.56 * s);
      arm.rotation.z = sx * -2.2;
      add(new THREE.CapsuleGeometry(0.055 * s, 0.14 * s, 6, 12), gold, sx * 0.1 * s, 0.2 * s);
    }
  }
  g.userData.size = s;
  g.userData.z = L.z;
  return g;
}

export class RangeFarView {
  /** @param {import("./range_view.js").RangeView} view */
  constructor(view) {
    this.view = view;
    this.group = new THREE.Group();
    this.group.name = "range-far-field";
    this.group.visible = false;
    view.group.add(this.group);
    this.layout = null;
    this.rigX = 0;
    this.rigY = 0;
    this.t = 0;
    this._soft = softTex();
    this._puff = puffTex();
    this._streak = streakTex();
    this._arrow = arrowTex();
    this._landmarks = new Map();
    this._caught = new Set();
    this._catchLive = null; // {lap, idx, t} of the catch in progress or just over
    this._trenchI = 0;
    this._trenchAt = null;
    this._markI = 0;
    this._buildFarLand();
    this._buildBands();
    this._buildHills();
    this._buildChimneys();
    this._buildCatchers();
    this._buildRail();
    this._buildSky();
    this._buildGroundFx();
    this.zones = new RangeZonesView(view, this.group); // the places along the track (range_zones_view.js)
  }

  setLayout(layout, rigX, rigY) {
    this.layout = layout;
    this.rigX = rigX;
    this.rigY = rigY;
    this.zones.setLayout(layout?.zones || null, rigX, rigY);
    if (layout) this._paintFarLand();
    this.resetRun();
  }

  // ---- The land far behind the lane ------------------------------------------------------

  _buildFarLand() {
    const geo = new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2);
    this.quilt = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color: 0xffffff, fog: false }));
    this.haze = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ map: hazeTex(), color: 0xd3e5ee, transparent: true, depthWrite: false, fog: false }));
    const depth = QUILT.far - QUILT.near;
    for (const m of [this.quilt, this.haze]) {
      m.scale.set(QUILT.wide, 1, depth);
      m.frustumCulled = false;
      m.visible = false;
      this.group.add(m);
    }
    this.quilt.renderOrder = -3;
    this.haze.renderOrder = -2;
  }

  /** The quilt in the stage's own greens and the haze in its horizon's colour (the look's palette). */
  _paintFarLand() {
    const pal = this.view.look?.look || null;
    const key = pal?.key || "none";
    if (key === this._landKey) return;
    this._landKey = key;
    this.quilt.material.map?.dispose?.();
    const tex = quiltTex(pal);
    tex.anisotropy = 8;
    tex.repeat.set(QUILT.wide / QUILT.period, (QUILT.far - QUILT.near) / QUILT.period);
    this.quilt.material.map = tex;
    this.quilt.material.needsUpdate = true;
    this.haze.material.color.setHex(pal?.haze?.color ?? pal?.sky?.horizon ?? 0xd3e5ee);
  }

  _placeFarLand(frame, floorY) {
    // Fixed to the world: it moves in whole periods with the view
    const x = Math.round(frame.cx / QUILT.period) * QUILT.period;
    const z = -QUILT.near - 0.5 * (QUILT.far - QUILT.near);
    this.quilt.position.set(x, floorY - 0.6, z);
    this.haze.position.set(x, floorY - 0.55, z);
    this.quilt.visible = this.haze.visible = true;
  }

  /** A new try: the catchers are loaded again and the ground is clean. */
  resetRun() {
    this._caught.clear();
    this._catchLive = null;
    this._trenchAt = null;
    for (const t of this.trench) t.m.visible = false;
    for (const m of this.marks) m.sp.visible = false;
  }

  // ---- The ground bands ------------------------------------------------------------

  _buildBands() {
    this.bands = { pond: [], meadow: [], ice: [] };
    const depth = LANE_Z1 - LANE_Z0;
    const zc = 0.5 * (LANE_Z0 + LANE_Z1);
    for (const kind of Object.keys(this.bands)) {
      for (let i = 0; i < BAND_POOL; i++) {
        const g = new THREE.Group();
        const tex = bandTex(kind);
        const top = new THREE.Mesh(
          new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2),
          kind === "pond"
            ? new THREE.MeshStandardMaterial({ map: tex, roughness: 0.12, metalness: 0.05, transparent: true, opacity: 0.8, depthWrite: false })
            : new THREE.MeshStandardMaterial({ map: tex, roughness: kind === "ice" ? 0.08 : 0.55, metalness: kind === "ice" ? 0.12 : 0 })
        );
        top.receiveShadow = true;
        g.add(top);
        g.userData = { top, tex, depth: kind === "pond" ? depth + 5 : depth, zc: kind === "pond" ? zc - 1.6 : zc };
        if (kind === "pond") {
          // The bed under the water, and a sand bank at each end
          const bed = new THREE.Mesh(new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2), std(COL.pondDeep, 0.9));
          g.add(bed);
          const bankGeo = new THREE.BoxGeometry(1.2, 0.34, depth + 5.4);
          const b0 = new THREE.Mesh(bankGeo, std(COL.bank, 0.9));
          const b1 = new THREE.Mesh(bankGeo, std(COL.bank, 0.9));
          g.add(b0, b1);
          Object.assign(g.userData, { bed, b0, b1 });
        } else if (kind === "meadow") {
          // The trampoline's frame: a rail at the front and at the back
          const railGeo = new THREE.BoxGeometry(1, 0.1, 0.1);
          const r0 = new THREE.Mesh(railGeo, std(0xf2b01e, 0.4));
          const r1 = new THREE.Mesh(railGeo, std(0xf2b01e, 0.4));
          g.add(r0, r1);
          Object.assign(g.userData, { r0, r1 });
        }
        g.visible = false;
        this.group.add(g);
        this.bands[kind].push(g);
      }
    }
  }

  _placeBand(g, kind, x0, x1, floorY) {
    const u = g.userData;
    const len = x1 - x0;
    const y = floorY + (kind === "pond" ? this.layout.pondSink : kind === "meadow" ? 0.05 : 0.014);
    u.top.scale.set(len, 1, u.depth);
    u.top.position.set(0.5 * (x0 + x1), y, u.zc);
    u.tex.repeat.set(len / 2, kind === "pond" ? 3 : 1);
    u.tex.offset.x = (x0 - this.rigX) / 2 + (kind === "pond" ? this.t * 0.04 : 0);
    if (kind === "pond") {
      u.bed.scale.set(len, 1, u.depth);
      u.bed.position.set(0.5 * (x0 + x1), floorY + 0.012, u.zc);
    } else if (kind === "meadow") {
      for (const [r, z] of [[u.r0, LANE_Z1], [u.r1, LANE_Z0]]) {
        r.scale.set(len, 1, 1);
        r.position.set(0.5 * (x0 + x1), y + 0.02, z);
      }
    }
    g.visible = true;
  }

  // ---- The jelly hills -----------------------------------------------------------------

  _buildHills() {
    // One strip of columns over the view: the top follows the server's own hill height
    const n = HILL_COLS + 1;
    const pos = new Float32Array(n * 4 * 3);
    const idx = [];
    for (let i = 0; i < HILL_COLS; i++) {
      const a = i * 4;
      const b = a + 4;
      // front face (z1): bottom a, top a+1; top face: a+1 (front), a+2 (back); back wall a+2, a+3
      idx.push(a, b, a + 1, a + 1, b, b + 1); // front
      idx.push(a + 1, b + 1, a + 2, a + 2, b + 1, b + 2); // top
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(pos, 3).setUsage(THREE.DynamicDrawUsage));
    geo.setIndex(idx);
    this.hillMat = new THREE.MeshPhysicalMaterial({
      color: COL.hills,
      roughness: 0.18,
      transmission: 0,
      transparent: true,
      opacity: 0.62,
      clearcoat: 0.8,
      clearcoatRoughness: 0.15,
      emissive: COL.hillsDeep,
      emissiveIntensity: 0.18,
      side: THREE.DoubleSide,
      depthWrite: false,
    });
    // Boop in the jelly stays seen: a soft clear window round his drawn body (x, y, radius, open)
    this._hole = { value: new THREE.Vector4(0, 0, 0, 0) };
    this.hillMat.customProgramCacheKey = () => "far_hills_hole_v1";
    this.hillMat.onBeforeCompile = (shader) => {
      shader.uniforms.uHole = this._hole;
      shader.vertexShader = shader.vertexShader
        .replace("#include <common>", "#include <common>\nvarying vec2 vHoleW;")
        .replace("#include <project_vertex>", "#include <project_vertex>\nvHoleW = (modelMatrix * vec4(transformed, 1.0)).xy;");
      shader.fragmentShader = shader.fragmentShader
        .replace("#include <common>", "#include <common>\nvarying vec2 vHoleW;\nuniform vec4 uHole;")
        .replace(
          "#include <dithering_fragment>",
          `#include <dithering_fragment>
if (uHole.w > 0.001 && uHole.z > 0.0) {
  float holeIn = 1.0 - smoothstep(0.55 * uHole.z, uHole.z, distance(vHoleW, uHole.xy));
  gl_FragColor.a *= 1.0 - uHole.w * holeIn * ${(1 - HOLE.keep).toFixed(3)};
}`
        );
    };
    this.hills = new THREE.Mesh(geo, this.hillMat);
    this.hills.frustumCulled = false;
    this.hills.visible = false;
    this.hills.renderOrder = 4;
    this.group.add(this.hills);
  }

  _placeHills(a, b, floorY, bandsInView) {
    const hills = bandsInView.filter((bd) => bd.kind === "hills");
    if (!hills.length) {
      this.hills.visible = false;
      this._hole.value.w = 0;
      return;
    }
    const step = Math.max(0.5, Math.ceil(((b - a) / HILL_COLS) * 2) / 2);
    const x0 = Math.floor(a / step) * step;
    const P = this.hills.geometry.attributes.position.array;
    const wob = (d) => 0.1 * Math.sin(d * 0.9 + this.t * 2.2) + 0.06 * Math.sin(d * 2.3 - this.t * 3.1);
    for (let i = 0; i <= HILL_COLS; i++) {
      const d = x0 + i * step;
      let h = 0;
      for (const bd of hills) h = Math.max(h, this.layout.hillHeight(d, bd.x0, bd.x1));
      if (h > 0.05) h += wob(d) * Math.min(1, h / 2);
      const x = this.rigX + d;
      const o = i * 12;
      P[o] = x; P[o + 1] = floorY; P[o + 2] = LANE_Z1 + 0.4;
      P[o + 3] = x; P[o + 4] = floorY + h; P[o + 5] = LANE_Z1 + 0.4;
      P[o + 6] = x; P[o + 7] = floorY + h * 0.96; P[o + 8] = LANE_Z0 - 3.5;
      P[o + 9] = x; P[o + 10] = floorY; P[o + 11] = LANE_Z0 - 3.5;
    }
    this.hills.geometry.attributes.position.needsUpdate = true;
    this.hills.geometry.computeVertexNormals();
    this.hills.visible = true;
    this._placeHole(floorY, hills);
  }

  /** The window round Boop: open while his drawn body is in the jelly, shut over it and away. */
  _placeHole(floorY, hills) {
    const v = this.view;
    const c = v?._centW;
    const n = v?.parts?.surf?.length ? 7 : 0;
    let x = 0;
    let y = 0;
    let k = 0;
    for (let i = 0; i < n; i++) {
      if (!Number.isFinite(c[3 * i]) || (c[3 * i] === 0 && c[3 * i + 1] === 0)) continue;
      x += c[3 * i];
      y += c[3 * i + 1];
      k += 1;
    }
    const H = this._hole.value;
    let want = 0;
    if (k) {
      x /= k;
      y /= k;
      const G = matrixSize(v.bodyM);
      const d = x - this.rigX;
      let top = 0;
      for (const bd of hills) top = Math.max(top, this.layout.hillHeight(d, bd.x0, bd.x1));
      // In the jelly: his drawn middle is under the hill's top (with a little of his size)
      want = top > 0.05 && y - floorY < top + 0.3 * G ? 1 : 0;
      H.x = x;
      H.y = y;
      H.z = HOLE.r * G;
    }
    H.w += (want - H.w) * (1 - Math.exp(-(this._dt || 0) / HOLE.tauS));
    if (H.w < 0.002 && !want) H.w = 0;
  }

  // ---- Updraft chimneys ----------------------------------------------------------------

  _buildChimneys() {
    this.chimneys = [];
    for (let i = 0; i < 2; i++) {
      const g = new THREE.Group();
      const ribbons = [];
      for (let k = 0; k < 9; k++) {
        const tex = this._arrow.clone();
        tex.needsUpdate = true;
        const m = new THREE.Mesh(
          new THREE.PlaneGeometry(1, 1),
          new THREE.MeshBasicMaterial({ map: tex, color: COL.air, transparent: true, opacity: 0.34, depthWrite: false, side: THREE.DoubleSide, fog: false })
        );
        m.renderOrder = 3;
        g.add(m);
        ribbons.push({ m, tex, ph: (k * 0.37) % 1, sp: 0.5 + 0.12 * (k % 3) });
      }
      // The vents on the ground: warm grates
      const vents = [];
      for (let k = 0; k < 7; k++) {
        const v = new THREE.Mesh(new THREE.BoxGeometry(3.4, 0.14, 2.2), std(0xff8a3d, 0.5, { emissive: 0xff5a1f, emissiveIntensity: 0.55 }));
        g.add(v);
        vents.push(v);
      }
      g.userData = { ribbons, vents };
      g.visible = false;
      this.group.add(g);
      this.chimneys.push(g);
    }
  }

  _placeChimney(g, ch, floorY) {
    const { ribbons, vents } = g.userData;
    const w = ch.x1 - ch.x0;
    const top = ch.top;
    ribbons.forEach((r, k) => {
      const x = this.rigX + ch.x0 + ((k + 0.5) / ribbons.length) * w;
      const h = top * (0.72 + 0.28 * ((k * 5) % 4) / 3);
      r.m.scale.set(3.2, h, 1);
      r.m.position.set(x, floorY + 0.5 * h, -1.2 - (k % 3) * 1.1);
      r.tex.repeat.set(1, h / 12);
      r.tex.offset.y = -(this.t * r.sp + r.ph);
      r.m.material.opacity = 0.3;
    });
    vents.forEach((v, k) => {
      v.position.set(this.rigX + ch.x0 + ((k + 0.5) / vents.length) * w, floorY + 0.07, -0.2);
    });
    g.visible = true;
  }

  // ---- Stretch catchers ----------------------------------------------------------------

  _buildCatchers() {
    this.catchers = [];
    for (let i = 0; i < 4; i++) {
      const g = new THREE.Group();
      const bandMat = new THREE.MeshStandardMaterial({ color: COL.band, roughness: 0.45, emissive: 0x7a1410, emissiveIntensity: 0.25 });
      const segGeo = new THREE.CylinderGeometry(1, 1, 1, 10).rotateZ(Math.PI / 2); // along +x, length 1
      const s0 = new THREE.Mesh(segGeo, bandMat);
      const s1 = new THREE.Mesh(segGeo, bandMat);
      const balloon = new THREE.Mesh(new THREE.SphereGeometry(1, 24, 18), std(COL.balloon[i % 4], 0.3));
      const knot = new THREE.Mesh(new THREE.ConeGeometry(0.16, 0.24, 10), std(COL.balloon[i % 4], 0.4));
      const weight = new THREE.Mesh(new THREE.SphereGeometry(1, 18, 14), std(0x4a5568, 0.6));
      const rope = new THREE.Mesh(new THREE.CylinderGeometry(1, 1, 1, 6), std(0xe8e2d4, 0.8));
      g.add(s0, s1, balloon, knot, weight, rope);
      g.userData = { s0, s1, balloon, knot, weight, rope, bandMat };
      g.visible = false;
      this.group.add(g);
      this.catchers.push(g);
    }
  }

  _seg(mesh, ax, ay, bx, by, thick, z = 0) {
    const dx = bx - ax;
    const dy = by - ay;
    const len = Math.max(1e-4, Math.hypot(dx, dy));
    mesh.position.set(0.5 * (ax + bx), 0.5 * (ay + by), z);
    mesh.rotation.set(0, 0, Math.atan2(dy, dx));
    mesh.scale.set(len, thick, thick);
  }

  _placeCatcher(g, c, floorY, boop, far) {
    const u = g.userData;
    const x = this.rigX + c.x;
    const yc = floorY + c.y;
    const top = yc + c.r;
    const bot = Math.max(floorY + 0.4, yc - c.r);
    const key = `${c.lap}:${c.idx}`;
    const used = this._caught.has(key);
    const live = this._catchLive && this._catchLive.key === key ? this._catchLive : null;
    // The band's middle: at rest on the line; in a catch on Boop; after it, back with a wobble
    let mx = x;
    let my = 0.5 * (top + bot);
    let thick = Math.max(0.07, 0.016 * c.r) * (1 + 0.12 * (c.hard || 0)); // a harder band is thicker
    if (live && live.on && boop) {
      mx = boop[0];
      my = boop[1];
      const stretch = Math.hypot(mx - x, my - yc) / Math.max(1, c.r);
      thick /= Math.sqrt(1 + stretch); // a stretched band is thin
    } else if (live) {
      const k = Math.exp(-live.t * 5) * Math.cos(live.t * 26);
      mx = x + (live.rx - x) * k;
      my = my + (live.ry - my) * k;
    } else if (used) {
      mx = x + 0.12 * c.r; // slack
    }
    // The band is behind him: in a catch he is in front of it, and the band does not hide him
    // (a band of a far lap is wider than his picture)
    const z = -(thick + Math.min(2, 0.35 + 0.06 * c.r));
    this._seg(u.s0, x, top, mx, my, thick, z);
    this._seg(u.s1, mx, my, x, bot, thick, z);
    u.bandMat.emissiveIntensity = used && !live ? 0.05 : 0.3 + 0.15 * Math.sin(this.t * 4 + c.x);
    u.bandMat.color.setHex(used && !live ? 0x8f5550 : COL.crewBand[c.crew || 0] || COL.band);
    const br = Math.max(0.9, 0.16 * c.r);
    u.balloon.scale.set(br, br * 1.15, br);
    u.balloon.position.set(x, top + br * 1.15 + 0.1, 0);
    u.knot.scale.setScalar(Math.max(1, br * 0.6));
    u.knot.position.set(x, top + 0.02, 0);
    const wr = Math.max(0.3, 0.05 * c.r);
    u.weight.scale.setScalar(wr);
    u.weight.position.set(x, bot - wr, 0);
    const down = bot - wr - floorY;
    u.rope.visible = down > 0.3;
    u.rope.scale.set(0.03 + 0.002 * c.r, Math.max(0.01, down), 0.03 + 0.002 * c.r);
    u.rope.position.set(x, floorY + 0.5 * down, 0);
    g.visible = true;
  }

  // ---- The launch rail -----------------------------------------------------------------

  _buildRail() {
    const g = new THREE.Group();
    const railGeo = new THREE.BoxGeometry(1, 0.09, 0.09).translate(0.5, 0, 0);
    this.railMat = std(COL.rail[1], 0.35, { metalness: 0.5 });
    this.railTrim = std(COL.railTrim[1], 0.5, { metalness: 0.4 });
    const r0 = new THREE.Mesh(railGeo, this.railMat);
    const r1 = new THREE.Mesh(railGeo, this.railMat);
    r0.position.z = 0.42;
    r1.position.z = -0.42;
    const bed = new THREE.Mesh(new THREE.BoxGeometry(1, 0.05, 0.16).translate(0.5, -0.13, 0), this.railTrim); // the spine under the ties
    const tip = new THREE.Mesh(new THREE.BoxGeometry(0.5, 0.5, 1.1), this.railMat);
    const arm = new THREE.Group(); // turns with the aim
    arm.add(r0, r1, bed, tip);
    g.add(arm);
    const posts = [];
    const postGeo = new THREE.BoxGeometry(0.16, 1, 0.16).translate(0, 0.5, 0);
    for (let i = 0; i < POST_POOL; i++) {
      const p0 = new THREE.Mesh(postGeo, this.railTrim);
      const p1 = new THREE.Mesh(postGeo, this.railTrim);
      const hoop = new THREE.Mesh(new THREE.TorusGeometry(0.95, 0.07, 8, 26), this.railMat);
      hoop.rotation.y = Math.PI / 2;
      g.add(p0, p1, hoop);
      posts.push({ p0, p1, hoop });
    }
    // Cross ties under the rails, one each few metres
    const ties = [];
    const tieGeo = new THREE.BoxGeometry(0.14, 0.07, 1.08);
    for (let i = 0; i < TIE_POOL; i++) {
      const t = new THREE.Mesh(tieGeo, this.railTrim);
      arm.add(t);
      ties.push(t);
    }
    // The sled that carries him: a glow under his body while he rides
    this.sled = new THREE.Mesh(new THREE.BoxGeometry(1.3, 0.12, 0.9), new THREE.MeshBasicMaterial({ color: 0xfff1a8 }));
    this.sled.visible = false;
    this.sledGlow = new THREE.Sprite(new THREE.SpriteMaterial({ map: this._soft, color: 0xffd166, transparent: true, opacity: 0.8, depthWrite: false, fog: false }));
    this.sledGlow.visible = false;
    g.add(this.sled, this.sledGlow);
    g.userData = { arm, r0, r1, bed, tip, posts, ties };
    g.visible = false;
    this.rail = g;
    this.group.add(g);
  }

  /** The rail from the launcher's mouth ``(x, y)`` along the aim (degrees), ``tier`` 0, 1 or 2. */
  _placeRail(tier, x, y, angleDeg, floorY) {
    const L = this.layout?.railLen?.[tier] || 0;
    if (!(tier > 0) || !(L > 0)) {
      this.rail.visible = false;
      return;
    }
    const u = this.rail.userData;
    const a = (Math.max(2, Math.min(80, angleDeg)) * Math.PI) / 180;
    this.railMat.color.setHex(COL.rail[Math.min(COL.rail.length - 1, tier)]);
    this.railTrim.color.setHex(COL.railTrim[Math.min(COL.railTrim.length - 1, tier)]);
    u.arm.position.set(x, y - 0.42, 0);
    u.arm.rotation.z = a;
    u.r0.scale.x = u.r1.scale.x = u.bed.scale.x = L;
    u.tip.position.set(L + 0.2, 0, 0);
    u.ties.forEach((t, i) => t.position.set(((i + 0.5) / u.ties.length) * L, -0.08, 0));
    const n = u.posts.length;
    for (let i = 0; i < n; i++) {
      const d = ((i + 1) / n) * L;
      const px = x + Math.cos(a) * d;
      const py = y - 0.42 + Math.sin(a) * d;
      const h = Math.max(0.01, py - floorY);
      const { p0, p1, hoop } = u.posts[i];
      for (const [p, z] of [[p0, 0.5], [p1, -0.5]]) {
        p.position.set(px, floorY, z);
        p.scale.set(1 + h * 0.012, h, 1 + h * 0.012);
      }
      hoop.visible = tier >= 3 && i % 3 === 2; // the Sky Rail: hoops that he flies through
      hoop.position.set(px, py + 0.42, 0);
      hoop.rotation.set(0, Math.PI / 2, 0);
      hoop.rotateX(-a);
    }
    this.rail.visible = true;
  }

  // ---- The sky: clouds in decks, and the wind's lines -------------------------------------

  _buildSky() {
    this.puffs = [];
    for (let i = 0; i < PUFF_POOL; i++) {
      const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: this._puff, color: 0xffffff, transparent: true, opacity: 0.9, depthWrite: false }));
      sp.visible = false;
      sp.renderOrder = 1;
      this.group.add(sp);
      this.puffs.push(sp);
    }
    this.winds = [];
    const geo = new THREE.PlaneGeometry(1, 1);
    for (let i = 0; i < WIND_POOL; i++) {
      const m = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ map: this._streak, color: 0xffffff, transparent: true, opacity: 0, depthWrite: false, fog: false }));
      m.visible = false;
      m.renderOrder = 5;
      this.group.add(m);
      this.winds.push(m);
    }
  }

  _hash(i, j, k) {
    let h = (i * 374761393 + j * 668265263 + k * 2147483647) | 0;
    h = (h ^ (h >>> 13)) * 1274126177;
    h ^= h >>> 16;
    return ((h >>> 0) % 100000) / 100000;
  }

  _placeSky(frame, floorY, gust = 1) {
    const lay = this.layout;
    const x0 = frame.cx - 0.5 * frame.w - 30;
    const x1 = frame.cx + 0.5 * frame.w + 30;
    const y0 = Math.max(lay.galeFloor * 0.75, frame.cy - 0.5 * frame.h - 14 - floorY);
    const y1 = frame.cy + 0.5 * frame.h + 14 - floorY;
    let n = 0;
    if (y1 > y0) {
      // Clouds: cells of 46 m by 18 m, fixed to the world; more of them at each deck
      const cw = 34;
      const chh = 15;
      for (let j = Math.floor(y0 / chh); j <= Math.floor(y1 / chh) && n < PUFF_POOL; j++) {
        const hy = (j + 0.5) * chh;
        let dens = 0.34;
        for (const dk of lay.cloudDecks) dens = Math.max(dens, 0.95 - Math.abs(hy - dk) / 46);
        for (let i = Math.floor((x0 - this.rigX) / cw); i <= Math.floor((x1 - this.rigX) / cw) && n < PUFF_POOL; i++) {
          if (this._hash(i, j, 1) > dens) continue;
          const sp = this.puffs[n++];
          const size = 12 + 20 * this._hash(i, j, 2);
          sp.position.set(this.rigX + (i + this._hash(i, j, 3)) * cw, floorY + (j + this._hash(i, j, 4)) * chh, -6 - 34 * this._hash(i, j, 5));
          sp.scale.set(size, size * 0.5, 1);
          sp.material.opacity = 0.4 + 0.35 * this._hash(i, j, 6);
          sp.visible = true;
        }
      }
    }
    for (let i = n; i < PUFF_POOL; i++) this.puffs[i].visible = false;
    // The wind's lines: they go with the gale, so a slow body sees them pass and a rider sees them stand
    let wN = 0;
    const span = frame.w + 60;
    for (let i = 0; i < WIND_POOL; i++) {
      const m = this.winds[i];
      const hy = y0 + (y1 - y0) * this._hash(i, 7, 8);
      const d = (frame.cx - this.rigX);
      const w = lay.galeAt(hy, d) * gust; // the gust dies: the lines go
      if (!(w > 2) || !(y1 > y0)) {
        m.visible = false;
        continue;
      }
      const base = this._hash(i, 9, 10) * span + w * this.t;
      const x = x0 + ((((base - x0) % span) + span) % span);
      const len = Math.min(26, 3 + w * 0.22);
      m.position.set(x, floorY + hy, -2 - 5 * this._hash(i, 11, 12));
      m.scale.set(len, 0.16 + 0.1 * this._hash(i, 13, 14), 1);
      m.material.opacity = Math.min(0.5, 0.1 + w * 0.006);
      m.visible = true;
      wN++;
    }
    this.windLines = wN;
  }

  // ---- The ground's marks -----------------------------------------------------------------

  _buildGroundFx() {
    this.trench = [];
    const geo = new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2);
    for (let i = 0; i < TRENCH_POOL; i++) {
      const m = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ map: this._soft, color: 0x4a3626, transparent: true, opacity: 0, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -4, polygonOffsetUnits: -4 }));
      m.visible = false;
      m.renderOrder = 2;
      this.group.add(m);
      this.trench.push({ m, age: 0 });
    }
    this.marks = [];
    for (let i = 0; i < MARK_POOL; i++) {
      const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: this._soft, color: 0xffffff, transparent: true, opacity: 0, depthWrite: false, fog: false }));
      sp.visible = false;
      sp.renderOrder = 6;
      this.group.add(sp);
      this.marks.push({ sp, t: 0, life: 0, w: 1, h: 1, vy: 0 });
    }
  }

  /** A touchdown at the true place (x, y): ``kind`` the band, ``strength`` 0..1, ``water`` a swallow. */
  touchdown(x, y, kind, strength, water = false) {
    const col = kind === "pond" ? 0xe8f6ff : kind === "meadow" ? 0xbff5ec : kind === "ice" ? 0xffffff : kind === "hills" ? 0xffc2dc : 0xd9c7a8;
    const n = water ? 3 : 2;
    for (let i = 0; i < n; i++) {
      const mk = this.marks[this._markI++ % MARK_POOL];
      mk.t = 0;
      mk.life = 0.35 + 0.2 * i + (water ? 0.25 : 0);
      const k = 0.5 + 0.9 * Math.max(0, Math.min(1, strength));
      mk.w = (kind === "pond" ? 1.6 : 1.2) * k * (1 + 0.5 * i);
      mk.h = (kind === "pond" ? (water ? 2.6 : 1.5) : 0.7) * k * (1 + 0.3 * i);
      mk.vy = kind === "pond" ? 2.4 * k : 0.6;
      mk.sp.material.color.setHex(col);
      mk.sp.position.set(x + (i - 0.5 * (n - 1)) * 0.5, y + 0.1, 0.3);
      mk.sp.visible = true;
    }
  }

  /** The catchers that had him in this try (a set of "lap:index"). */
  get caught() {
    return this._caught;
  }

  /** A catch starts: the catcher (lap, idx) has him. */
  catchStart(lap, idx) {
    const key = `${lap}:${idx}`;
    this._caught.add(key);
    this._catchLive = { key, on: true, t: 0, rx: 0, ry: 0 };
  }

  /**
   * Each frame. ``st``: {on, frame {cx, cy, w, h}, com (true place) or null, vel, far (the
   * snapshot's Far Field state or null), railTier, aimDeg, mouth [x, y] (the launcher's mouth),
   * inFlight}.
   */
  update(dt, st) {
    const lay = this.layout;
    const on = Boolean(st?.on && lay);
    this.group.visible = on;
    if (!on) return;
    this.t += dt;
    this._dt = dt;
    const floorY = this.rigY;
    const f = st.frame;
    const a = f.cx - 0.5 * f.w - 12 - this.rigX; // the view in metres from the launcher
    const b = f.cx + 0.5 * f.w + 12 - this.rigX;
    const far = st.far;
    const com = st.com;

    // Bands
    const inView = lay.bandsBetween(a, b);
    const used = { pond: 0, meadow: 0, ice: 0 };
    for (const bd of inView) {
      const pool = this.bands[bd.kind];
      if (!pool || used[bd.kind] >= pool.length) continue;
      const x0 = this.rigX + Math.max(bd.x0, a);
      const x1 = this.rigX + Math.min(bd.x1, b);
      if (x1 - x0 < 0.05) continue;
      const g = pool[used[bd.kind]++];
      this._placeBand(g, bd.kind, x0, x1, floorY);
      if (bd.kind === "pond") {
        const u = g.userData;
        u.b0.visible = bd.x0 >= a;
        u.b1.visible = bd.x1 <= b;
        u.b0.position.set(this.rigX + bd.x0 - 0.45, floorY + 0.1, u.zc);
        u.b1.position.set(this.rigX + bd.x1 + 0.45, floorY + 0.1, u.zc);
      }
    }
    for (const kind of Object.keys(this.bands)) for (let i = used[kind]; i < this.bands[kind].length; i++) this.bands[kind][i].visible = false;
    this._placeHills(a, b, floorY, inView);

    // Chimneys
    const chs = lay.chimneysBetween(a, b);
    this.chimneys.forEach((g, i) => {
      if (chs[i]) this._placeChimney(g, chs[i], floorY);
      else g.visible = false;
    });

    // Catchers
    if (this._catchLive) {
      const live = this._catchLive;
      const share = far ? Number(far.catch) : -1;
      if (live.on && !(share >= 0)) {
        live.on = false; // the band lets go: it snaps back from where he left it
        live.t = 0;
        live.rx = com ? com[0] : 0;
        live.ry = com ? com[1] : 0;
      } else if (!live.on) {
        live.t += dt;
        if (live.t > 1.4) this._catchLive = null;
      }
    }
    const cs = lay.catchersBetween(a - 30, b + 30);
    this.catchers.forEach((g, i) => {
      if (cs[i]) this._placeCatcher(g, cs[i], floorY, com, far);
      else g.visible = false;
    });

    // The rail, and its sled under him while he rides
    this._placeRail(Number(st.railTier) || 0, st.mouth?.[0] ?? this.rigX, st.mouth?.[1] ?? floorY + 1, Number(st.aimDeg) || 30, floorY);
    const riding = Boolean(far && far.rail >= 0 && com && st.inFlight);
    this.sled.visible = this.sledGlow.visible = riding;
    if (riding) {
      const ang = this.rail.userData.arm.rotation.z;
      this.sled.position.set(com[0] - Math.sin(-ang) * 0.5, com[1] - Math.cos(ang) * 0.5, 0);
      this.sled.rotation.z = ang;
      this.sledGlow.position.set(com[0] - Math.cos(ang) * 1.2, com[1] - Math.sin(ang) * 1.2, -0.2);
      const k = 2.2 + 0.5 * Math.sin(this.t * 40);
      this.sledGlow.scale.set(k * 2.2, k, 1);
    }

    // Landmarks: each one comes into being when the view first nears it
    // (the camera's distance to the lane, from the frame's height and the lens)
    const camD = (0.5 * f.h) / Math.tan(((Number(this.view.frame?.fov) || 22) * Math.PI) / 360);
    const midD = f.cx - this.rigX;
    for (const lm of lay.landmarks) {
      const L = LANDMARK[lm.kind] || LANDMARK.cone;
      // In the frame at its own depth: half of the frame's width there, and its own size
      const grow = 1 + Math.abs(L.z) / Math.max(1, camD);
      const near = Math.abs(lm.d - midD) < 0.5 * f.w * grow + L.size + 20 && f.cy - 0.5 * f.h * grow - floorY < L.size + 20;
      let g = this._landmarks.get(lm.kind);
      if (near && !g) {
        g = makeLandmark(lm.kind);
        this._landmarks.set(lm.kind, g);
        this.group.add(g);
      }
      if (g) {
        g.visible = near;
        if (near) {
          g.position.set(this.rigX + lm.d, floorY, g.userData.z);
          for (const bl of g.userData.blobs || []) {
            const p = 0.5 + 0.5 * Math.sin(this.t * bl.sp * 6 + bl.ph);
            bl.m.position.y = bl.y0 + (bl.y1 - bl.y0) * p;
          }
        }
      }
    }

    this.zones.update(dt, st, camD); // the places along the track
    this._placeSky(f, floorY, far && Number.isFinite(far.gust) ? far.gust : 1);
    this._placeFarLand(f, floorY);

    // The trench of a skid: a mark each metre while he slides
    const skid = Boolean(far && far.flags & 16 && com);
    if (skid) {
      const p = this._trenchAt;
      if (!p || Math.abs(com[0] - p) >= 0.9) {
        const tr = this.trench[this._trenchI++ % TRENCH_POOL];
        const ice = far.band === "ice";
        tr.age = 0;
        tr.m.material.color.setHex(ice ? 0xffffff : far.band === "meadow" ? 0x0c7f73 : 0x4a3626);
        tr.m.position.set(com[0], floorY + (far.band === "meadow" ? 0.07 : 0.03), 0);
        tr.m.scale.set(1.7, 1, ice ? 0.5 : 0.85);
        tr.m.visible = true;
        this._trenchAt = com[0];
      }
    } else this._trenchAt = null;
    for (const tr of this.trench) {
      if (!tr.m.visible) continue;
      tr.age += dt;
      tr.m.material.opacity = 0.6 * Math.max(0, 1 - tr.age / 30);
      if (tr.age > 30 || Math.abs(tr.m.position.x - f.cx) > f.w + 80) tr.m.visible = false;
    }
    for (const mk of this.marks) {
      if (!mk.sp.visible) continue;
      mk.t += dt;
      const k = mk.t / mk.life;
      if (k >= 1) {
        mk.sp.visible = false;
        continue;
      }
      mk.sp.position.y += mk.vy * dt * (1 - k);
      mk.sp.scale.set(mk.w * (0.5 + 1.3 * k), mk.h * (0.4 + 1.2 * k), 1);
      mk.sp.material.opacity = 0.75 * (1 - k) * (1 - k);
    }
  }

  /** For tests: what the view shows now. */
  debug() {
    const count = (arr) => arr.filter((g) => g.visible).length;
    return {
      on: this.group.visible,
      bands: { pond: count(this.bands.pond), meadow: count(this.bands.meadow), ice: count(this.bands.ice), hills: this.hills.visible },
      hole: this._hole.value.toArray().map((v) => Math.round(v * 100) / 100), // the jelly's window round Boop: x, y, r, open
      chimneys: count(this.chimneys),
      catchers: count(this.catchers),
      rail: this.rail.visible,
      sled: this.sled.visible,
      landmarks: [...this._landmarks.entries()].filter(([, g]) => g.visible).map(([k]) => k),
      puffs: count(this.puffs),
      winds: this.windLines || 0,
      trench: this.trench.filter((t) => t.m.visible).length,
      caught: [...this._caught],
      zones: this.zones.debug(),
    };
  }

  dispose() {
    this.view.group.remove(this.group);
    disposeTree(this.group);
  }
}
