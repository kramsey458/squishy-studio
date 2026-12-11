/**
 * The pieces that the places along his track open (server/range_zones.py PIECES): their bodies on
 * the track (client/src/machine_view.js BUILD). Their tray marks: client/src/zone_icons.js.
 * One place, one piece: Clothesline (Rooftown), Lily pad (Skip Lake), Thermal vent (Thermal
 * Canyon), Magnet (Magnet Junkyard), Lightning rod (Storm Front), Cloud (Cloud Reef).
 */

import * as THREE from "../vendor/three/three.module.min.js";

const POST_R = 0.07;

function mat(color, rough = 0.55, metal = 0, extra = {}) {
  return new THREE.MeshStandardMaterial({ color, roughness: rough, metalness: metal, ...extra });
}

function add(g, geo, m, x = 0, y = 0, z = 0) {
  const o = new THREE.Mesh(geo, m);
  o.position.set(x, y, z);
  o.castShadow = true;
  o.receiveShadow = true;
  g.add(o);
  return o;
}

/** A post from the ground up to an air piece (machine_view.js scales it to the piece's height). */
function post(g, m) {
  const p = add(g, new THREE.CylinderGeometry(POST_R, POST_R * 1.3, 1, 10), m.iron);
  p.userData.post = true;
  const foot = add(g, new THREE.CylinderGeometry(0.32, 0.38, 0.08, 16), m.iron);
  foot.userData.foot = true;
  return p;
}

const CLOTHES = [0xff6b5c, 0x6bd2ff, 0xffc233, 0xb48cff, 0x5ee08a];

function buildLine(m) {
  const g = new THREE.Group();
  post(g, m);
  const aim = new THREE.Group();
  // Two short arms and the sagging line between them, with the washing on it
  add(aim, new THREE.CylinderGeometry(0.06, 0.06, 5.0, 8).rotateZ(Math.PI / 2), m.wood, 0, -0.05, -0.3);
  const pts = [];
  for (let i = 0; i <= 16; i++) {
    const t = i / 16;
    pts.push(new THREE.Vector3(-2.5 + 5 * t, -0.35 * Math.sin(Math.PI * t), 0));
  }
  add(aim, new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 24, 0.03, 6), mat(0xf4efe4, 0.7));
  for (let i = 0; i < 4; i++) {
    const x = -1.8 + i * 1.2;
    const sh = add(aim, new THREE.PlaneGeometry(0.7, 0.8), mat(CLOTHES[i % CLOTHES.length], 0.8, 0, { side: THREE.DoubleSide }), x, -0.3 - 0.35 * Math.sin(Math.PI * (x + 2.5) / 5) - 0.1, 0.02);
    sh.userData.ownMat = true;
  }
  g.add(aim);
  g.userData.aim = aim;
  return g;
}

function buildPad(m, mk) {
  const g = new THREE.Group();
  const e = Number(mk?.e) || 1;
  const leaf = add(g, new THREE.CylinderGeometry(1.6, 1.6, 0.22, 28, 1, false, 0.35, Math.PI * 2 - 0.7), mat(0x2fae5a, 0.45), 0, 0.12, 0);
  leaf.userData.ownMat = false;
  add(g, new THREE.CylinderGeometry(1.25, 1.3, 0.05, 24), mat(0x5ee08a, 0.4), 0, 0.25, 0);
  // The flower: bigger on a springier pad
  const fl = add(g, new THREE.SphereGeometry(0.28 + 0.12 * (e - 1) * 5, 10, 8), mat(0xff7fb0, 0.4), 0.5, 0.42, -0.3);
  fl.scale.y = 0.7;
  add(g, new THREE.SphereGeometry(0.12, 8, 6), mat(0xffd21f, 0.4), 0.5, 0.55, -0.3);
  return g;
}

function buildVent(m) {
  const g = new THREE.Group();
  const rock = mat(0xb5532e, 0.9);
  add(g, new THREE.CylinderGeometry(1.1, 1.5, 0.9, 9), rock, 0, 0.45, 0);
  add(g, new THREE.CylinderGeometry(0.75, 0.75, 0.05, 16), new THREE.MeshBasicMaterial({ color: 0xff8a3a }), 0, 0.92, 0).userData.ownMat = true;
  const glow = add(g, new THREE.CylinderGeometry(0.7, 1.4, 6, 16, 1, true), new THREE.MeshBasicMaterial({ color: 0xffb070, transparent: true, opacity: 0.18, depthWrite: false, side: THREE.DoubleSide, blending: THREE.AdditiveBlending }), 0, 4, 0);
  glow.userData.ownMat = true;
  glow.castShadow = false;
  return g;
}

function buildMagnet(m) {
  const g = new THREE.Group();
  post(g, m);
  add(g, new THREE.SphereGeometry(0.22, 12, 10), m.iron, 0, 0, 0);
  const aim = new THREE.Group();
  const u = new THREE.Group();
  add(u, new THREE.TorusGeometry(0.55, 0.22, 10, 20, Math.PI), mat(0xe2433a, 0.4, 0.2));
  add(u, new THREE.BoxGeometry(0.44, 0.3, 0.44), mat(0xd7dde6, 0.3, 0.7), 0.55, -0.12, 0);
  add(u, new THREE.BoxGeometry(0.44, 0.3, 0.44), mat(0xd7dde6, 0.3, 0.7), -0.55, -0.12, 0);
  u.rotation.z = -Math.PI / 2; // its open side looks back down the track: he comes to it
  u.position.x = 0.3;
  aim.add(u);
  g.add(aim);
  g.userData.aim = aim;
  return g;
}

function buildRod(m) {
  const g = new THREE.Group();
  add(g, new THREE.CylinderGeometry(0.5, 0.7, 0.4, 12), m.iron, 0, 0.2, 0);
  add(g, new THREE.CylinderGeometry(0.07, 0.11, 14, 8), mat(0xc98a4b, 0.35, 0.8), 0, 7.2, 0);
  add(g, new THREE.SphereGeometry(0.32, 14, 10), mat(0xd9a05b, 0.25, 0.9), 0, 14.3, 0);
  const halo = add(g, new THREE.SphereGeometry(1.1, 14, 10), new THREE.MeshBasicMaterial({ color: 0xb48cff, transparent: true, opacity: 0.18, depthWrite: false, blending: THREE.AdditiveBlending }), 0, 14.3, 0);
  halo.userData.ownMat = true;
  halo.castShadow = false;
  return g;
}

function buildCloud() {
  const g = new THREE.Group();
  const white = mat(0xffffff, 0.95, 0, { emissive: 0x9fb4c8, emissiveIntensity: 0.35 });
  const blobs = [[-4.6, -0.9, 1.6], [-2.6, -0.4, 2.2], [0, -0.2, 2.6], [2.6, -0.5, 2.1], [4.7, -0.9, 1.5], [-1.2, 0.2, 1.8], [1.6, 0.3, 1.7]];
  for (const [x, y, r] of blobs) {
    const b = add(g, new THREE.SphereGeometry(r, 16, 12), white, x, y - 0.6, 0);
    b.scale.y = 0.62;
  }
  return g;
}

export const ZONE_BUILD = { z_line: buildLine, z_pad: buildPad, z_vent: buildVent, z_magnet: buildMagnet, z_rod: buildRod, z_cloud: buildCloud };
