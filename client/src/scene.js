/**
 * Three.js WebGL2 scene for Squishy Studio:
 * - Toy lab room (2.4 x 1.6 x 1.5 m, crisp grid floor, studio lighting, soft shadows,
 *   camera-side wall z = +0.8 not drawn, glossy sticky-plane sheen overlays).
 * - Boop dual-material soft body (skin + procedural rest_pos foam/gummy interior core,
 *   pre-allocated once to HELLO.limits, client-computed smooth normals honoring weld
 *   groups and sharp skin/interior rims, VERTEX_ATTR shading for frost/soften/glue/damage).
 * - Anchor-driven expressive face rig(s) that follow detached heads and hide if parked.
 * - Distinct styled props (ball, crate, bowling ball, bat, test) with spawn/remove VFX
 *   and held-prop highlight.
 * - Animated snapshot markers (pin, grab, anchor, fan wind lines, vortex swirl, ray beams).
 * - Zero-latency local cursor & per-tool gizmo for all 14 pointer tools + blade slash trail.
 * - Pooled tear particles, sliver puffs, shockwaves, heal sweep, and STATUS busy shimmer.
 */

import * as THREE from "../vendor/three/three.module.min.js";
import { BoopFaceRig } from "./face_rig.js";
import {
  MarkerPoolRig,
  ToolCursorRig,
  createStickyPlaneTexture,
  createStyledPropMesh,
  updatePropVisuals,
} from "./gizmos.js";
import { SurfaceBuffers, isBodyPartAllParked } from "./normals.js";
import { EVENT_TYPE } from "./protocol.js";
import { StudioVfx } from "./vfx.js";

export const CAMERA_PRESETS = Object.freeze({
  default: { pos: [0.0, 0.42, 1.32], target: [0.0, 0.23, 0.0] },
  front: { pos: [0.0, 0.36, 1.18], target: [0.0, 0.22, 0.0] },
  three_quarter: { pos: [0.62, 0.48, 1.08], target: [0.0, 0.22, 0.0] },
  side: { pos: [1.06, 0.36, 0.06], target: [0.0, 0.22, 0.0] },
  top: { pos: [0.0, 1.32, 0.36], target: [0.0, 0.16, 0.0] },
  closeup: { pos: [0.04, 0.35, 0.56], target: [0.0, 0.29, 0.02] },
  face_closeup: { pos: [0.0, 0.335, 0.36], target: [0.0, 0.322, 0.04] },
  tear: { pos: [0.34, 0.32, 0.62], target: [0.06, 0.22, 0.0] },
});

export const PRESET_STYLES = Object.freeze({
  0: {
    // Jelly
    skin: 0x38d9a9,
    interior: 0x109878,
    roughness: 0.18,
    metalness: 0.02,
    clearcoat: 0.85,
    clearcoatRoughness: 0.12,
  },
  1: {
    // Gummy (default)
    skin: 0xff7f5c,
    interior: 0xc92a49,
    roughness: 0.32,
    metalness: 0.0,
    clearcoat: 0.5,
    clearcoatRoughness: 0.25,
  },
  2: {
    // Rubber
    skin: 0x4f86f7,
    interior: 0x264ba8,
    roughness: 0.46,
    metalness: 0.02,
    clearcoat: 0.25,
    clearcoatRoughness: 0.38,
  },
  3: {
    // Dough
    skin: 0xf0be67,
    interior: 0xb86b28,
    roughness: 0.84,
    metalness: 0.0,
    clearcoat: 0.0,
    clearcoatRoughness: 0.9,
  },
});

const _vA = new THREE.Vector3();
const _vR = new THREE.Vector3();
const _vU = new THREE.Vector3();
const _vF = new THREE.Vector3();

/**
 * Generate a crisp procedural studio grid texture for the 2.4 m x 1.6 m floor.
 */
function createFloorTexture(roomW, roomD) {
  const canvas = document.createElement("canvas");
  canvas.width = 1200;
  canvas.height = 800;
  const ctx = canvas.getContext("2d");

  const grad = ctx.createRadialGradient(600, 400, 40, 600, 400, 680);
  grad.addColorStop(0, "#f2f5f9");
  grad.addColorStop(1, "#dde4ee");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, canvas.width, canvas.height);

  const pxPerM = canvas.width / roomW;
  const minorStep = 0.05 * pxPerM;
  const majorStep = 0.2 * pxPerM;

  ctx.strokeStyle = "rgba(130, 150, 175, 0.22)";
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let x = 0; x <= canvas.width; x += minorStep) {
    ctx.moveTo(x + 0.5, 0);
    ctx.lineTo(x + 0.5, canvas.height);
  }
  for (let y = 0; y <= canvas.height; y += minorStep) {
    ctx.moveTo(0, y + 0.5);
    ctx.lineTo(canvas.width, y + 0.5);
  }
  ctx.stroke();

  ctx.strokeStyle = "rgba(95, 118, 148, 0.42)";
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  for (let x = 0; x <= canvas.width; x += majorStep) {
    ctx.moveTo(x + 0.5, 0);
    ctx.lineTo(x + 0.5, canvas.height);
  }
  for (let y = 0; y <= canvas.height; y += majorStep) {
    ctx.moveTo(0, y + 0.5);
    ctx.lineTo(canvas.width, y + 0.5);
  }
  ctx.stroke();

  ctx.strokeStyle = "rgba(85, 115, 155, 0.35)";
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.arc(canvas.width / 2, canvas.height / 2, 0.25 * pxPerM, 0, Math.PI * 2);
  ctx.stroke();

  ctx.strokeStyle = "rgba(85, 115, 155, 0.22)";
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.arc(canvas.width / 2, canvas.height / 2, 0.5 * pxPerM, 0, Math.PI * 2);
  ctx.stroke();

  ctx.strokeStyle = "rgba(85, 110, 140, 0.55)";
  ctx.lineWidth = 6;
  ctx.strokeRect(3, 3, canvas.width - 6, canvas.height - 6);

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  return tex;
}

/**
 * Subtle studio panel wall texture.
 */
function createWallTexture() {
  const canvas = document.createElement("canvas");
  canvas.width = 512;
  canvas.height = 512;
  const ctx = canvas.getContext("2d");

  const grad = ctx.createLinearGradient(0, 0, 0, 512);
  grad.addColorStop(0, "#eef2f8");
  grad.addColorStop(0.88, "#e3e9f2");
  grad.addColorStop(0.92, "#cfd8e6");
  grad.addColorStop(1, "#c4cfdf");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 512, 512);

  ctx.strokeStyle = "rgba(120, 140, 168, 0.16)";
  ctx.lineWidth = 2;
  ctx.beginPath();
  for (let x = 128; x < 512; x += 128) {
    ctx.moveTo(x, 0);
    ctx.lineTo(x, 468);
  }
  ctx.moveTo(0, 468);
  ctx.lineTo(512, 468);
  ctx.stroke();

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

/**
 * Create the skin MeshPhysicalMaterial with custom VERTEX_ATTR shader injection:
 * - frost (x): icy cyan-white shift + crystalline sparkles
 * - soften (y): glossy melty sheen + low roughness
 * - glue (z): tacky lime-chartreuse goo patches + wet gloss
 * - damage (w): chalky stress whitening warning before a tear
 */
function createSkinMaterial(uniforms) {
  const style = PRESET_STYLES[1];
  const mat = new THREE.MeshPhysicalMaterial({
    color: style.skin,
    vertexColors: true,
    roughness: style.roughness,
    metalness: style.metalness,
    clearcoat: style.clearcoat,
    clearcoatRoughness: style.clearcoatRoughness,
  });
  mat.customProgramCacheKey = () => "squishy_skin_vattr_v1";
  mat.onBeforeCompile = (shader) => {
    shader.uniforms.uTime = uniforms.uTime;
    shader.vertexShader = shader.vertexShader
      .replace(
        "#include <common>",
        `#include <common>
attribute vec3 aRestPos;
attribute vec4 aVAttr;
varying vec3 vRestPos;
varying vec4 vVAttr;`
      )
      .replace(
        "#include <begin_vertex>",
        `#include <begin_vertex>
vRestPos = aRestPos;
vVAttr = aVAttr;`
      );
    shader.fragmentShader = shader.fragmentShader
      .replace(
        "#include <common>",
        `#include <common>
varying vec3 vRestPos;
varying vec4 vVAttr;
uniform float uTime;
float squishyGyroid(vec3 p) {
  return sin(p.x) * cos(p.y) + sin(p.y) * cos(p.z) + sin(p.z) * cos(p.x);
}`
      )
      .replace(
        "#include <color_fragment>",
        `#include <color_fragment>
{
  float frost = clamp(vVAttr.x, 0.0, 1.0);
  float soften = clamp(vVAttr.y, 0.0, 1.0);
  float glue = clamp(vVAttr.z, 0.0, 1.0);
  float damage = clamp(vVAttr.w, 0.0, 1.0);

  if (frost > 0.005) {
    float iceGrain = 0.5 + 0.5 * squishyGyroid(vRestPos * 140.0);
    vec3 frostCol = mix(vec3(0.72, 0.93, 1.0), vec3(0.95, 0.99, 1.0), iceGrain);
    diffuseColor.rgb = mix(diffuseColor.rgb, frostCol, frost * 0.80);
  }
  if (soften > 0.005) {
    float meltWave = 0.5 + 0.5 * squishyGyroid(vRestPos * 55.0 + vec3(0.0, uTime * 1.1, 0.0));
    vec3 softCol = mix(vec3(1.0, 0.72, 0.84), vec3(1.0, 0.86, 0.76), meltWave);
    diffuseColor.rgb = mix(diffuseColor.rgb, softCol, soften * 0.54);
  }
  if (glue > 0.005) {
    float gooBlob = smoothstep(-0.35, 0.55, squishyGyroid(vRestPos * 85.0) + glue * 0.9);
    vec3 gooCol = mix(vec3(0.54, 0.86, 0.14), vec3(0.78, 0.98, 0.34), gooBlob);
    diffuseColor.rgb = mix(diffuseColor.rgb, gooCol, glue * (0.58 + 0.28 * gooBlob));
  }
  if (damage > 0.005) {
    float craze = 0.5 + 0.5 * squishyGyroid(vRestPos * 185.0);
    float whiteAmt = smoothstep(0.04, 0.95, damage) * (0.74 + 0.22 * craze);
    vec3 stressWhite = vec3(0.98, 0.96, 0.95);
    diffuseColor.rgb = mix(diffuseColor.rgb, stressWhite, clamp(whiteAmt, 0.0, 0.93));
  }
}`
      )
      .replace(
        "#include <roughnessmap_fragment>",
        `#include <roughnessmap_fragment>
{
  float frost = clamp(vVAttr.x, 0.0, 1.0);
  float soften = clamp(vVAttr.y, 0.0, 1.0);
  float glue = clamp(vVAttr.z, 0.0, 1.0);
  float damage = clamp(vVAttr.w, 0.0, 1.0);
  roughnessFactor = mix(roughnessFactor, 0.16, frost * 0.7);
  roughnessFactor = mix(roughnessFactor, 0.06, soften * 0.9);
  roughnessFactor = mix(roughnessFactor, 0.08, glue * 0.85);
  roughnessFactor = mix(roughnessFactor, 0.74, damage * 0.65);
}`
      )
      .replace(
        "#include <emissivemap_fragment>",
        `#include <emissivemap_fragment>
{
  float frost = clamp(vVAttr.x, 0.0, 1.0);
  float soften = clamp(vVAttr.y, 0.0, 1.0);
  float damage = clamp(vVAttr.w, 0.0, 1.0);
  if (frost > 0.05) {
    vec3 cellId = floor(vRestPos * 220.0);
    float h = fract(sin(dot(cellId, vec3(12.9898, 78.233, 37.719))) * 43758.5453);
    float twinkle = 0.5 + 0.5 * sin(uTime * 5.0 + h * 40.0);
    float glint = step(0.84, h) * twinkle * frost;
    totalEmissiveRadiance += vec3(0.55, 0.88, 1.0) * (glint * 0.65 + frost * 0.08);
  }
  if (soften > 0.05) {
    totalEmissiveRadiance += vec3(0.28, 0.12, 0.18) * soften * 0.32;
  }
  if (damage > 0.55) {
    float warn = smoothstep(0.55, 1.0, damage) * (0.65 + 0.35 * sin(uTime * 8.0));
    totalEmissiveRadiance += vec3(0.22, 0.20, 0.19) * warn;
  }
}`
      );
  };
  return mat;
}

/**
 * Create the interior MeshPhysicalMaterial for torn faces (`tri_material == 1`):
 * procedural 3D foam/gummy core driven by `rest_pos`, tinted by preset, crisp rim.
 */
function createInteriorMaterial(uniforms) {
  const style = PRESET_STYLES[1];
  const mat = new THREE.MeshPhysicalMaterial({
    color: style.interior,
    vertexColors: true,
    roughness: 0.26,
    metalness: 0.0,
    clearcoat: 0.58,
    clearcoatRoughness: 0.2,
    side: THREE.DoubleSide,
  });
  mat.customProgramCacheKey = () => "squishy_interior_foam_v1";
  mat.onBeforeCompile = (shader) => {
    shader.uniforms.uPresetId = uniforms.uPresetId;
    shader.vertexShader = shader.vertexShader
      .replace(
        "#include <common>",
        `#include <common>
attribute vec3 aRestPos;
attribute vec4 aVAttr;
varying vec3 vRestPos;
varying vec4 vVAttr;`
      )
      .replace(
        "#include <begin_vertex>",
        `#include <begin_vertex>
vRestPos = aRestPos;
vVAttr = aVAttr;`
      );
    shader.fragmentShader = shader.fragmentShader
      .replace(
        "#include <common>",
        `#include <common>
varying vec3 vRestPos;
varying vec4 vVAttr;
uniform float uPresetId;
float squishyGyroidInt(vec3 p) {
  return sin(p.x) * cos(p.y) + sin(p.y) * cos(p.z) + sin(p.z) * cos(p.x);
}`
      )
      .replace(
        "#include <color_fragment>",
        `#include <color_fragment>
{
  float g1 = squishyGyroidInt(vRestPos * 95.0);
  float g2 = squishyGyroidInt(vRestPos * 215.0 + vec3(1.7, 3.1, 2.3));
  float cell = smoothstep(-0.75, 0.85, g1 * 0.62 + g2 * 0.38);
  float pore = smoothstep(0.55, 1.15, abs(g1) * 0.45 + abs(g2) * 0.55);
  float coreDepth = 1.0 - clamp(length(vRestPos.xz) / 0.11, 0.0, 1.0);

  vec3 darkCore = diffuseColor.rgb * (0.58 + 0.14 * coreDepth);
  vec3 brightFoam = diffuseColor.rgb * 1.34 + vec3(0.08, 0.06, 0.06);
  vec3 coreRgb = mix(darkCore, brightFoam, cell);
  coreRgb *= mix(1.0, 0.70, pore * (uPresetId > 2.5 ? 0.95 : 0.65));

  float frost = clamp(vVAttr.x, 0.0, 1.0);
  if (frost > 0.01) {
    coreRgb = mix(coreRgb, vec3(0.74, 0.93, 1.0), frost * 0.55);
  }
  diffuseColor.rgb = coreRgb;
}`
      )
      .replace(
        "#include <roughnessmap_fragment>",
        `#include <roughnessmap_fragment>
{
  float g1 = squishyGyroidInt(vRestPos * 95.0);
  float g2 = squishyGyroidInt(vRestPos * 215.0 + vec3(1.7, 3.1, 2.3));
  float pore = smoothstep(0.55, 1.15, abs(g1) * 0.45 + abs(g2) * 0.55);
  float baseR = uPresetId < 0.5 ? 0.16 : (uPresetId < 1.5 ? 0.24 : (uPresetId < 2.5 ? 0.52 : 0.84));
  roughnessFactor = clamp(baseR + pore * 0.24, 0.08, 0.96);
}`
      );
  };
  return mat;
}

export class StudioScene {
  /**
   * @param {HTMLCanvasElement} canvas
   */
  constructor(canvas) {
    this.canvas = canvas;
    this.renderer = new THREE.WebGLRenderer({
      canvas,
      antialias: true,
      powerPreference: "high-performance",
    });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.setSize(window.innerWidth, window.innerHeight, false);
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.08;
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;

    this.rendererInfo = this._readRendererInfo();

    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0xdbe3ee);

    this.camera = new THREE.PerspectiveCamera(
      40,
      window.innerWidth / Math.max(1, window.innerHeight),
      0.03,
      20.0
    );

    // Local orbit camera state
    this.camTarget = new THREE.Vector3(...CAMERA_PRESETS.default.target);
    this.camPos = new THREE.Vector3(...CAMERA_PRESETS.default.pos);
    this.camSpherical = new THREE.Spherical();
    this._syncSphericalFromPos();
    this._applyCamera();

    // Room bounds (default from §1.1, updated on HELLO)
    this.roomMin = [-1.2, 0.0, -0.8];
    this.roomMax = [1.2, 1.5, 0.8];

    this.roomGroup = new THREE.Group();
    this.stickyMeshes = new Map();
    this.scene.add(this.roomGroup);

    this._setupLights();
    this._buildRoom();

    // Shared shader uniforms (zero per-frame allocation)
    this.shaderUniforms = {
      uTime: { value: 0 },
      uPresetId: { value: 1 },
    };

    // Soft-body buffers & meshes (allocated once on HELLO)
    /** @type {SurfaceBuffers | null} */
    this.surfaceBuffers = null;
    /** @type {THREE.BufferGeometry | null} */
    this.skinGeo = null;
    /** @type {THREE.BufferGeometry | null} */
    this.interiorGeo = null;
    /** @type {THREE.Mesh | null} */
    this.skinMesh = null;
    /** @type {THREE.Mesh | null} */
    this.interiorMesh = null;
    /** @type {Float32Array | null} */
    this.skinColors = null;
    /** @type {Float32Array | null} */
    this.interiorColors = null;
    /** @type {Float32Array | null} */
    this.restPosBuf = null;
    this.currentPreset = 1;
    this.activeToolId = 0;

    this.skinMaterial = createSkinMaterial(this.shaderUniforms);
    this.interiorMaterial = createInteriorMaterial(this.shaderUniforms);

    // Face rigs (pre-allocated pool up to max_bodies, keyed by buddy body id)
    /** @type {BoopFaceRig[]} */
    this.faceRigs = [];
    /** @type {Map<number, BoopFaceRig>} */
    this.faceRigByBodyId = new Map();
    /** @type {Map<number, boolean>} */
    this.headParkedByBodyId = new Map();
    this._bodySnapMap = new Map();
    this._bodyCenter = [0, 0.21, 0];
    this._pointerRayOrigin = new Float32Array(3);
    this._pointerRayDir = new Float32Array(3);
    this._hasPointerRay = false;
    this.faceGroup = new THREE.Group();
    this.scene.add(this.faceGroup);

    // Props
    this.propGroup = new THREE.Group();
    this.propMeshes = new Map();
    this._seenProps = new Set();
    this.scene.add(this.propGroup);

    // Animated snapshot markers (pin, grab, anchor, fan, vortex, ray hit)
    this.markerRig = new MarkerPoolRig();
    this.scene.add(this.markerRig.group);

    // Zero-latency local cursor + per-tool gizmo for all 14 pointer tools
    this.cursorRig = new ToolCursorRig();
    this.scene.add(this.cursorRig.group);
    this._cursorState = {
      visible: false,
      worldPos: [0, 0.2, 0],
      acting: false,
      toolId: 0,
      modifiers: 0,
    };

    // Pooled VFX (tear bursts, sliver puffs, shockwaves, heal sweep, blade trail, gravity cues)
    this.vfx = new StudioVfx();
    this.scene.add(this.vfx.group);
  }

  _readRendererInfo() {
    const gl = this.renderer.getContext();
    const ext = gl.getExtension("WEBGL_debug_renderer_info");
    const vendor = ext
      ? String(gl.getParameter(ext.UNMASKED_VENDOR_WEBGL))
      : String(gl.getParameter(gl.VENDOR));
    const renderer = ext
      ? String(gl.getParameter(ext.UNMASKED_RENDERER_WEBGL))
      : String(gl.getParameter(gl.RENDERER));
    const webglVersion = String(gl.getParameter(gl.VERSION));
    return { vendor, renderer, webglVersion };
  }

  _setupLights() {
    const hemi = new THREE.HemisphereLight(0xffffff, 0xc3d1e4, 0.85);
    hemi.position.set(0, 1.5, 0);
    this.scene.add(hemi);

    const key = new THREE.DirectionalLight(0xfffaf2, 1.35);
    key.position.set(0.95, 1.75, 1.25);
    key.castShadow = true;
    key.shadow.mapSize.set(1024, 1024);
    key.shadow.camera.near = 0.2;
    key.shadow.camera.far = 4.5;
    key.shadow.camera.left = -1.45;
    key.shadow.camera.right = 1.45;
    key.shadow.camera.top = 1.35;
    key.shadow.camera.bottom = -1.0;
    key.shadow.bias = -0.0008;
    key.shadow.normalBias = 0.012;
    key.shadow.radius = 3.0;
    this.scene.add(key);

    const rim = new THREE.DirectionalLight(0xd9e8ff, 0.65);
    rim.position.set(-1.1, 1.2, -0.6);
    this.scene.add(rim);

    const fill = new THREE.PointLight(0xfff4e8, 0.35, 4.0);
    fill.position.set(0.0, 1.38, 0.3);
    this.scene.add(fill);
  }

  _buildRoom() {
    while (this.roomGroup.children.length) {
      this.roomGroup.remove(this.roomGroup.children[0]);
    }
    this.stickyMeshes.clear();

    const w = this.roomMax[0] - this.roomMin[0];
    const h = this.roomMax[1] - this.roomMin[1];
    const d = this.roomMax[2] - this.roomMin[2];
    const cx = (this.roomMin[0] + this.roomMax[0]) * 0.5;
    const cy = (this.roomMin[1] + this.roomMax[1]) * 0.5;
    const cz = (this.roomMin[2] + this.roomMax[2]) * 0.5;

    const floorTex = createFloorTexture(w, d);
    const wallTex = createWallTexture();

    const floorMat = new THREE.MeshStandardMaterial({
      map: floorTex,
      roughness: 0.72,
      metalness: 0.02,
    });
    const wallMat = new THREE.MeshStandardMaterial({
      map: wallTex,
      roughness: 0.85,
      metalness: 0.0,
    });
    const ceilingMat = new THREE.MeshStandardMaterial({
      color: 0xf4f7fb,
      roughness: 0.9,
    });

    // Plane 0: floor y = roomMin[1]
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(w, d), floorMat);
    floor.rotation.x = -Math.PI / 2;
    floor.position.set(cx, this.roomMin[1], cz);
    floor.receiveShadow = true;
    this.roomGroup.add(floor);

    // Plane 1: ceiling y = roomMax[1]
    const ceiling = new THREE.Mesh(new THREE.PlaneGeometry(w, d), ceilingMat);
    ceiling.rotation.x = Math.PI / 2;
    ceiling.position.set(cx, this.roomMax[1], cz);
    this.roomGroup.add(ceiling);

    // Recessed studio ceiling softboxes
    const panelMat = new THREE.MeshBasicMaterial({ color: 0xffffff });
    for (const sx of [-0.48, 0.48]) {
      const panel = new THREE.Mesh(new THREE.PlaneGeometry(0.62, 0.42), panelMat);
      panel.rotation.x = Math.PI / 2;
      panel.position.set(cx + sx, this.roomMax[1] - 0.002, cz);
      this.roomGroup.add(panel);
    }

    // Plane 2: left wall x = roomMin[0]
    const leftWall = new THREE.Mesh(new THREE.PlaneGeometry(d, h), wallMat);
    leftWall.rotation.y = Math.PI / 2;
    leftWall.position.set(this.roomMin[0], cy, cz);
    leftWall.receiveShadow = true;
    this.roomGroup.add(leftWall);

    // Plane 3: right wall x = roomMax[0]
    const rightWall = new THREE.Mesh(new THREE.PlaneGeometry(d, h), wallMat);
    rightWall.rotation.y = -Math.PI / 2;
    rightWall.position.set(this.roomMax[0], cy, cz);
    rightWall.receiveShadow = true;
    this.roomGroup.add(rightWall);

    // Plane 4: back wall z = roomMin[2]
    const backWall = new THREE.Mesh(new THREE.PlaneGeometry(w, h), wallMat);
    backWall.position.set(cx, cy, this.roomMin[2]);
    backWall.receiveShadow = true;
    this.roomGroup.add(backWall);

    // Plane 5 (front wall z = roomMax[2]) is deliberately NOT drawn (§2.9).

    const lineMat = new THREE.LineBasicMaterial({ color: 0xb4c2d4 });
    const cornerPts = [
      new THREE.Vector3(this.roomMin[0], this.roomMin[1], this.roomMin[2]),
      new THREE.Vector3(this.roomMin[0], this.roomMax[1], this.roomMin[2]),
      new THREE.Vector3(this.roomMax[0], this.roomMin[1], this.roomMin[2]),
      new THREE.Vector3(this.roomMax[0], this.roomMax[1], this.roomMin[2]),
      new THREE.Vector3(this.roomMin[0], this.roomMin[1] + 0.001, this.roomMin[2]),
      new THREE.Vector3(this.roomMax[0], this.roomMin[1] + 0.001, this.roomMin[2]),
    ];
    this.roomGroup.add(
      new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(cornerPts), lineMat)
    );

    // Glossy sticky-surface sheen overlays (hidden until plane id appears in SCENE.sticky_surfaces)
    const stickyMat = new THREE.MeshPhysicalMaterial({
      color: 0xffffff,
      map: createStickyPlaneTexture(),
      roughness: 0.12,
      metalness: 0.02,
      clearcoat: 1.0,
      clearcoatRoughness: 0.06,
      transparent: true,
      opacity: 0.78,
      depthWrite: false,
    });
    const specs = [
      { id: 0, w, h: d, pos: [cx, this.roomMin[1] + 0.003, cz], rot: [-Math.PI / 2, 0, 0] },
      { id: 1, w, h: d, pos: [cx, this.roomMax[1] - 0.003, cz], rot: [Math.PI / 2, 0, 0] },
      { id: 2, w: d, h, pos: [this.roomMin[0] + 0.003, cy, cz], rot: [0, Math.PI / 2, 0] },
      { id: 3, w: d, h, pos: [this.roomMax[0] - 0.003, cy, cz], rot: [0, -Math.PI / 2, 0] },
      { id: 4, w, h, pos: [cx, cy, this.roomMin[2] + 0.003], rot: [0, 0, 0] },
    ];
    for (const s of specs) {
      const m = new THREE.Mesh(new THREE.PlaneGeometry(s.w - 0.03, s.h - 0.03), stickyMat);
      m.position.set(...s.pos);
      m.rotation.set(...s.rot);
      m.visible = false;
      this.roomGroup.add(m);
      this.stickyMeshes.set(s.id, m);
    }
  }

  /**
   * Allocate GPU buffers once to HELLO.limits (§2.1).
   * @param {any} hello
   */
  configureFromHello(hello) {
    if (hello.room && Array.isArray(hello.room.min) && Array.isArray(hello.room.max)) {
      this.roomMin = hello.room.min.slice(0, 3);
      this.roomMax = hello.room.max.slice(0, 3);
      this._buildRoom();
    }

    const limits = hello.limits || {};
    const maxVerts = Math.max(1024, limits.max_verts || 20000);
    const maxTris = Math.max(1024, limits.max_tris || 40000);
    const maxBodies = Math.max(1, limits.max_bodies || 4);

    if (
      !this.surfaceBuffers ||
      this.surfaceBuffers.maxVerts !== maxVerts ||
      this.surfaceBuffers.maxTris !== maxTris
    ) {
      if (this.skinMesh) {
        this.scene.remove(this.skinMesh);
        this.skinGeo.dispose();
      }
      if (this.interiorMesh) {
        this.scene.remove(this.interiorMesh);
        this.interiorGeo.dispose();
      }

      this.surfaceBuffers = new SurfaceBuffers(maxVerts, maxTris);
      this.skinColors = new Float32Array(maxVerts * 3).fill(1.0);
      this.interiorColors = new Float32Array(maxVerts * 3).fill(1.0);
      this.restPosBuf = new Float32Array(maxVerts * 3);

      const sharedPosAttr = new THREE.BufferAttribute(this.surfaceBuffers.weldedPos, 3);
      sharedPosAttr.setUsage(THREE.DynamicDrawUsage);
      const sharedRestAttr = new THREE.BufferAttribute(this.restPosBuf, 3);
      const sharedVAttr = new THREE.BufferAttribute(this.surfaceBuffers.weldedVAttr, 4);
      sharedVAttr.setUsage(THREE.DynamicDrawUsage);

      this.skinGeo = new THREE.BufferGeometry();
      this.skinGeo.setAttribute("position", sharedPosAttr);
      const skinNormAttr = new THREE.BufferAttribute(this.surfaceBuffers.skinNormals, 3);
      skinNormAttr.setUsage(THREE.DynamicDrawUsage);
      this.skinGeo.setAttribute("normal", skinNormAttr);
      this.skinGeo.setAttribute("color", new THREE.BufferAttribute(this.skinColors, 3));
      this.skinGeo.setAttribute("aRestPos", sharedRestAttr);
      this.skinGeo.setAttribute("aVAttr", sharedVAttr);
      this.skinGeo.setIndex(new THREE.BufferAttribute(this.surfaceBuffers.skinIndices, 1));
      this.skinGeo.setDrawRange(0, 0);
      this.skinGeo.boundingSphere = new THREE.Sphere(new THREE.Vector3(0, 0.5, 0), 3.0);

      this.interiorGeo = new THREE.BufferGeometry();
      this.interiorGeo.setAttribute("position", sharedPosAttr);
      const intNormAttr = new THREE.BufferAttribute(this.surfaceBuffers.interiorNormals, 3);
      intNormAttr.setUsage(THREE.DynamicDrawUsage);
      this.interiorGeo.setAttribute("normal", intNormAttr);
      this.interiorGeo.setAttribute("color", new THREE.BufferAttribute(this.interiorColors, 3));
      this.interiorGeo.setAttribute("aRestPos", sharedRestAttr);
      this.interiorGeo.setAttribute("aVAttr", sharedVAttr);
      this.interiorGeo.setIndex(new THREE.BufferAttribute(this.surfaceBuffers.interiorIndices, 1));
      this.interiorGeo.setDrawRange(0, 0);
      this.interiorGeo.boundingSphere = new THREE.Sphere(new THREE.Vector3(0, 0.5, 0), 3.0);

      this.skinMesh = new THREE.Mesh(this.skinGeo, this.skinMaterial);
      this.skinMesh.castShadow = true;
      this.skinMesh.receiveShadow = true;
      this.skinMesh.frustumCulled = false;

      this.interiorMesh = new THREE.Mesh(this.interiorGeo, this.interiorMaterial);
      this.interiorMesh.castShadow = true;
      this.interiorMesh.receiveShadow = true;
      this.interiorMesh.frustumCulled = false;

      this.scene.add(this.skinMesh, this.interiorMesh);
    }

    while (this.faceRigs.length < maxBodies) {
      const rig = new BoopFaceRig(1337 + this.faceRigs.length * 7919);
      this.faceRigs.push(rig);
      this.faceGroup.add(rig.group);
    }

    if (typeof hello.default_preset === "number") {
      this._applyPresetStyle(hello.default_preset);
    }
  }

  /**
   * Synchronize props and sticky surfaces from SCENE (§2.6).
   * @param {any} sceneMsg
   */
  applyScene(sceneMsg) {
    if (!sceneMsg) return;
    if (sceneMsg.settings && typeof sceneMsg.settings.preset === "number") {
      this._applyPresetStyle(sceneMsg.settings.preset);
    }

    // Sticky surfaces
    const stickySet = new Set(sceneMsg.sticky_surfaces || []);
    for (const [planeId, mesh] of this.stickyMeshes) {
      mesh.visible = stickySet.has(planeId);
    }

    // Props
    const liveIds = new Set();
    for (const p of sceneMsg.props || []) {
      liveIds.add(p.id);
      if (!this.propMeshes.has(p.id)) {
        const mesh = createStyledPropMesh(p);
        mesh.visible = false;
        this.propGroup.add(mesh);
        this.propMeshes.set(p.id, mesh);
      }
    }
    for (const [id, mesh] of this.propMeshes) {
      if (!liveIds.has(id)) {
        this.propGroup.remove(mesh);
        mesh.geometry.dispose();
        mesh.material.dispose();
        if (mesh.userData?.auraMat) mesh.userData.auraMat.dispose();
        this.propMeshes.delete(id);
      }
    }
  }

  _applyPresetStyle(presetId) {
    const style = PRESET_STYLES[presetId] || PRESET_STYLES[1];
    this.currentPreset = presetId;
    this.shaderUniforms.uPresetId.value = presetId;
    this.skinMaterial.color.setHex(style.skin);
    this.skinMaterial.roughness = style.roughness;
    this.skinMaterial.metalness = style.metalness;
    this.skinMaterial.clearcoat = style.clearcoat;
    this.skinMaterial.clearcoatRoughness = style.clearcoatRoughness;
    this.interiorMaterial.color.setHex(style.interior);
  }

  /**
   * Update STATUS busy transition shimmer (§1.6).
   * @param {boolean} busy
   */
  setBusyTransition(busy) {
    this.vfx.setBusy(busy);
  }

  /**
   * Route any protocol event to reactive face + pooled VFX.
   * @param {any} ev
   */
  handleProtocolEvent(ev) {
    if (!ev) return;
    this.handleFaceEvent(ev);
    const style = PRESET_STYLES[this.currentPreset] || PRESET_STYLES[1];
    let propColorHex;
    if (ev.type === EVENT_TYPE.PROP_SPAWN || ev.type === EVENT_TYPE.PROP_REMOVE) {
      const pm = this.propMeshes.get(ev.a);
      if (pm) propColorHex = pm.userData.colorHex;
    }
    this.vfx.handleEvent(ev, {
      skinHex: style.skin,
      interiorHex: style.interior,
      bodyCenter: this._bodyCenter,
      propColorHex,
    });
  }

  /**
   * Update soft-body geometry, face rigs, props, markers, cursor, and VFX for one frame.
   * @param {import("./state.js").ClientState} state
   * @param {any} frame
   */
  updateFromFrame(state, frame) {
    if (!this.surfaceBuffers || !this.skinGeo || !this.interiorGeo) return;
    const dt = frame.dtSec ?? 1 / 60;
    this.shaderUniforms.uTime.value += dt;

    // 1. Rebuild index buffers, restPos attribute, and parked-head tracking on topology change
    if (state.topoDirty) {
      this.surfaceBuffers.rebuildIndices(state.tri, state.triMaterial, state.nTris, state.nVerts);
      this.skinGeo.index.needsUpdate = true;
      this.skinGeo.setDrawRange(0, this.surfaceBuffers.skinIndexCount);
      this.interiorGeo.index.needsUpdate = true;
      this.interiorGeo.setDrawRange(0, this.surfaceBuffers.interiorIndexCount);

      if (this.restPosBuf && state.restPos) {
        this.restPosBuf.set(state.restPos.subarray(0, state.nVerts * 3), 0);
        this.skinGeo.attributes.aRestPos.needsUpdate = true;
      }
      this._recomputeHeadParked(state);

      state.topoDirty = false;
      state.vattrDirty = true;
    }

    // 2. Update preset style from primary buddy record if changed
    if (frame.bodies && frame.bodies.length > 0) {
      const p0 = frame.bodies[0].preset;
      if (p0 !== this.currentPreset) {
        this._applyPresetStyle(p0);
      }
    }

    // 3. Update vertex colors & welded aVAttr (frost, soften, glue, damage)
    if (state.vattrDirty) {
      this.surfaceBuffers.updateWeldedVertexAttrs(state.vattr, state.weld, state.nVerts);
      this.skinGeo.attributes.aVAttr.needsUpdate = true;
      this._updateVertexColors(state);
      state.vattrDirty = false;
    }

    // 4. Weld positions and recompute per-material smooth normals
    this.surfaceBuffers.updatePositionsAndNormals(frame.pos, state.weld, state.nVerts);
    this.skinGeo.attributes.position.needsUpdate = true;
    this.skinGeo.attributes.normal.needsUpdate = true;
    if (this.surfaceBuffers.interiorIndexCount > 0) {
      this.interiorGeo.attributes.normal.needsUpdate = true;
    }

    // Estimate primary buddy center from head anchor (zero allocation)
    if (frame.nAnchors >= 1) {
      this._bodyCenter[0] = frame.anchors[0];
      this._bodyCenter[1] = Math.max(0.14, frame.anchors[1] - 0.11);
      this._bodyCenter[2] = frame.anchors[2];
    }

    // 5. Update anchor-driven face rig(s) (hides if head anchors' piece is parked)
    this._updateFaces(state, frame);

    // 6. Update props (distinct styled materials, pop-in, held highlight)
    const seenProps = this._seenProps;
    seenProps.clear();
    const timeSec = this.shaderUniforms.uTime.value;
    for (let i = 0; i < frame.props.length; i++) {
      const p = frame.props[i];
      const mesh = this.propMeshes.get(p.prop);
      if (!mesh) continue;
      mesh.visible = true;
      mesh.position.set(p.pos[0], p.pos[1], p.pos[2]);
      mesh.quaternion.set(p.quat[0], p.quat[1], p.quat[2], p.quat[3]);
      updatePropVisuals(mesh, p, dt, timeSec);
      seenProps.add(p.prop);
    }
    for (const [id, mesh] of this.propMeshes) {
      if (!seenProps.has(id)) mesh.visible = false;
    }

    // 7. Update animated snapshot markers (pin, grab, anchor, fan, vortex, ray hit)
    this.markerRig.update(frame.markers, dt, this.activeToolId);

    // 8. Animate local cursor gizmo continuously
    const cs = this._cursorState;
    this.cursorRig.update(
      cs.visible,
      cs.visible ? cs.worldPos : null,
      cs.acting,
      cs.toolId,
      cs.modifiers,
      this.camera.quaternion,
      dt
    );

    // 9. Update pooled VFX (particles, shockwaves, heal/busy, blade trail, gravity cues)
    this.vfx.update(
      dt,
      frame.gravity,
      this.roomMin,
      this.roomMax,
      this._bodyCenter,
      this.camera,
      this.skinMaterial
    );
  }

  _recomputeHeadParked(state) {
    this.headParkedByBodyId.clear();
    const parts = state.scene?.parts || ["head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r"];
    const headIdx = Math.max(0, parts.indexOf("head"));
    const bodiesMeta = state.scene?.bodies || [{ id: 0, kind: "buddy", anchor_first: 0 }];
    for (let i = 0; i < bodiesMeta.length; i++) {
      const bm = bodiesMeta[i];
      if (bm.kind !== "buddy") continue;
      const parked = isBodyPartAllParked(
        state.body,
        state.part,
        state.piece,
        state.nVerts,
        bm.id,
        headIdx
      );
      this.headParkedByBodyId.set(bm.id, parked);
    }
  }

  _updateVertexColors(state) {
    const n = state.nVerts;
    const sc = this.skinColors;
    const ic = this.interiorColors;
    const rp = state.restPos;
    const matMask = this.surfaceBuffers.vertMatMask;

    for (let i = 0; i < n; i++) {
      const o3 = i * 3;
      const yNorm = Math.min(1, Math.max(0, rp[o3 + 1] / 0.42));
      // Gentle studio shading gradient on skin; VERTEX_ATTR is handled smoothly in shader
      const isRim = matMask[i] === 3;
      const skinBase = 0.90 + 0.10 * yNorm;
      // Subtle crisp bevel rim contrast right where skin meets torn interior
      const skinRim = isRim ? 0.93 : 1.0;
      sc[o3] = skinBase * skinRim;
      sc[o3 + 1] = (0.89 + 0.11 * yNorm) * skinRim;
      sc[o3 + 2] = skinBase * skinRim;

      // Interior vertex tint: slightly brightened rim edge, deeper core
      const radial = Math.min(1, Math.hypot(rp[o3], rp[o3 + 2]) / 0.12);
      const shade = isRim ? 1.08 : 0.84 + 0.16 * (1 - radial);
      ic[o3] = shade;
      ic[o3 + 1] = shade * 0.94;
      ic[o3 + 2] = shade * 0.96;
    }

    this.skinGeo.attributes.color.needsUpdate = true;
    this.interiorGeo.attributes.color.needsUpdate = true;
  }

  /**
   * Store the current local pointer ray for zero-latency eye cursor tracking.
   * @param {number[] | null} origin
   * @param {number[] | null} dir
   */
  setPointerRay(origin, dir) {
    if (!origin || !dir) {
      this._hasPointerRay = false;
      return;
    }
    this._pointerRayOrigin[0] = origin[0];
    this._pointerRayOrigin[1] = origin[1];
    this._pointerRayOrigin[2] = origin[2];
    this._pointerRayDir[0] = dir[0];
    this._pointerRayDir[1] = dir[1];
    this._pointerRayDir[2] = dir[2];
    this._hasPointerRay = true;
  }

  /**
   * Route a protocol event record (impact, tear, heal) to the matching buddy's reactive face.
   * @param {any} ev
   */
  handleFaceEvent(ev) {
    if (!ev) return;
    if (ev.body === 0xff) {
      for (const rig of this.faceRigByBodyId.values()) {
        rig.handleEvent(ev);
      }
      return;
    }
    const rig = this.faceRigByBodyId.get(ev.body) || this.faceRigs[ev.body];
    if (rig) {
      rig.handleEvent(ev);
    }
  }

  /**
   * Inspect blended face parameters & gaze for automated tests.
   * @param {number} [bodyId=0]
   */
  getFaceState(bodyId = 0) {
    const rig = this.faceRigByBodyId.get(bodyId) || this.faceRigs[bodyId];
    if (!rig) return null;
    return {
      visible: rig.group.visible,
      headParked: Boolean(this.headParkedByBodyId.get(bodyId)),
      state: rig.controller.lastState,
      blinkPhase: rig.controller.blinkPhase,
      impactPulse: rig.controller.impactPulse,
      tearPulse: rig.controller.tearPulse,
      healPulse: rig.controller.healPulse,
      gazeL: [rig.controller.gazeL[0], rig.controller.gazeL[1]],
      gazeR: [rig.controller.gazeR[0], rig.controller.gazeR[1]],
      params: { ...rig.controller.out },
    };
  }

  _updateFaces(state, frame) {
    const bodiesMeta = state.scene?.bodies || [{ id: 0, kind: "buddy", anchor_first: 0 }];
    const anchorCount = (state.hello?.anchors || []).length || 10;
    const bodySnapMap = this._bodySnapMap;
    bodySnapMap.clear();
    if (frame.bodies) {
      for (let i = 0; i < frame.bodies.length; i++) {
        bodySnapMap.set(frame.bodies[i].body, frame.bodies[i]);
      }
    }

    const dt = frame.dtSec ?? 1 / 60;
    const discontinuity = Boolean(frame.discontinuity);
    const rayOrigin = this._hasPointerRay ? this._pointerRayOrigin : null;
    const rayDir = this._hasPointerRay ? this._pointerRayDir : null;

    this.faceRigByBodyId.clear();
    let rigIdx = 0;
    for (let i = 0; i < bodiesMeta.length; i++) {
      const bm = bodiesMeta[i];
      if (bm.kind !== "buddy" || rigIdx >= this.faceRigs.length) continue;
      const rig = this.faceRigs[rigIdx++];
      this.faceRigByBodyId.set(bm.id, rig);

      const base = bm.anchor_first || 0;
      const headParked = Boolean(this.headParkedByBodyId.get(bm.id));
      if (headParked || base + anchorCount > frame.nAnchors || anchorCount < 10) {
        rig.group.visible = false;
        continue;
      }
      // Also guard against NaN anchors
      const a0x = frame.anchors[base * 3];
      if (!Number.isFinite(a0x)) {
        rig.group.visible = false;
        continue;
      }
      rig.group.visible = true;

      const bSnap = bodySnapMap.get(bm.id) || null;
      const presetId = bSnap ? bSnap.preset : this.currentPreset;
      const style = PRESET_STYLES[presetId] || PRESET_STYLES[1];
      rig.setSkinColor(style.skin);

      rig.update(dt, frame.anchors, base, bSnap, discontinuity, rayOrigin, rayDir);
    }
    for (let i = rigIdx; i < this.faceRigs.length; i++) {
      this.faceRigs[i].group.visible = false;
    }
  }

  /**
   * Update zero-latency local cursor / held-tool gizmo (§6) & local blade slash trail.
   * @param {boolean} visible
   * @param {number[] | null} worldPos
   * @param {boolean} acting
   * @param {number} toolId
   * @param {number} [modifiers=0]
   */
  updateLocalCursor(visible, worldPos, acting, toolId, modifiers = 0) {
    this.activeToolId = toolId;
    const cs = this._cursorState;
    const wasActing = cs.acting;
    cs.visible = Boolean(visible && worldPos);
    cs.acting = Boolean(acting);
    cs.toolId = toolId;
    cs.modifiers = modifiers;
    if (worldPos) {
      cs.worldPos[0] = worldPos[0];
      cs.worldPos[1] = worldPos[1];
      cs.worldPos[2] = worldPos[2];
    }

    // Local zero-latency blade slash trail & shockwave ring feedback
    if (toolId === 15) {
      if (cs.visible && cs.acting) {
        this.vfx.bladeTrail.pushPoint(cs.worldPos[0], cs.worldPos[1], cs.worldPos[2]);
      } else if (wasActing && !cs.acting) {
        this.vfx.bladeTrail.endStroke();
      }
    } else if (toolId === 16 && cs.visible && cs.acting && !wasActing) {
      this.vfx.triggerLocalShockwave(cs.worldPos);
    }

    this.cursorRig.update(
      cs.visible,
      cs.visible ? cs.worldPos : null,
      cs.acting,
      cs.toolId,
      cs.modifiers,
      this.camera.quaternion,
      0.001
    );
  }

  // ---- Camera API ----

  _syncSphericalFromPos() {
    const offset = _vA.subVectors(this.camPos, this.camTarget);
    this.camSpherical.setFromVector3(offset);
  }

  _applyCamera() {
    this.camPos.setFromSpherical(this.camSpherical).add(this.camTarget);
    this.camera.position.copy(this.camPos);
    this.camera.lookAt(this.camTarget);
    this.camera.updateMatrixWorld();
  }

  orbitBy(deltaX, deltaY) {
    this.camSpherical.theta -= deltaX * 0.0065;
    this.camSpherical.phi = Math.max(
      0.18,
      Math.min(Math.PI * 0.48, this.camSpherical.phi - deltaY * 0.0065)
    );
    this._applyCamera();
  }

  panBy(deltaX, deltaY) {
    const speed = this.camSpherical.radius * 0.0012;
    const right = _vR.setFromMatrixColumn(this.camera.matrixWorld, 0);
    const up = _vU.setFromMatrixColumn(this.camera.matrixWorld, 1);
    this.camTarget.addScaledVector(right, -deltaX * speed);
    this.camTarget.addScaledVector(up, deltaY * speed);
    this.camTarget.x = Math.max(
      this.roomMin[0] * 0.7,
      Math.min(this.roomMax[0] * 0.7, this.camTarget.x)
    );
    this.camTarget.y = Math.max(0.05, Math.min(this.roomMax[1] - 0.15, this.camTarget.y));
    this.camTarget.z = Math.max(
      this.roomMin[2] * 0.7,
      Math.min(this.roomMax[2] * 0.7, this.camTarget.z)
    );
    this._applyCamera();
  }

  zoomBy(delta) {
    this.camSpherical.radius = Math.max(
      0.42,
      Math.min(2.35, this.camSpherical.radius * (1 + delta * 0.0012))
    );
    this._applyCamera();
  }

  setCameraPreset(name) {
    const preset = CAMERA_PRESETS[name] || CAMERA_PRESETS.default;
    this.setCamera(preset.pos, preset.target);
  }

  setCamera(pos, target) {
    this.camPos.set(pos[0], pos[1], pos[2]);
    this.camTarget.set(target[0], target[1], target[2]);
    this._syncSphericalFromPos();
    this._applyCamera();
  }

  getRayFromClientPoint(clientX, clientY) {
    const rect = this.canvas.getBoundingClientRect();
    const ndcX = ((clientX - rect.left) / Math.max(1, rect.width)) * 2 - 1;
    const ndcY = -(((clientY - rect.top) / Math.max(1, rect.height)) * 2 - 1);

    const origin = this.camera.position;
    _vA.set(ndcX, ndcY, 0.5).unproject(this.camera).sub(origin).normalize();
    _vF.set(0, 0, -1).applyQuaternion(this.camera.quaternion).normalize();

    return {
      origin: [origin.x, origin.y, origin.z],
      dir: [_vA.x, _vA.y, _vA.z],
      camForward: [_vF.x, _vF.y, _vF.z],
    };
  }

  intersectViewPlane(ray, planePoint, depthOffset = 0) {
    const px = planePoint[0] + ray.camForward[0] * depthOffset;
    const py = planePoint[1] + ray.camForward[1] * depthOffset;
    const pz = planePoint[2] + ray.camForward[2] * depthOffset;
    const denom =
      ray.dir[0] * ray.camForward[0] +
      ray.dir[1] * ray.camForward[1] +
      ray.dir[2] * ray.camForward[2];
    if (Math.abs(denom) < 1e-5) return null;
    const t =
      ((px - ray.origin[0]) * ray.camForward[0] +
        (py - ray.origin[1]) * ray.camForward[1] +
        (pz - ray.origin[2]) * ray.camForward[2]) /
      denom;
    if (t <= 0) return null;
    return [
      ray.origin[0] + ray.dir[0] * t,
      ray.origin[1] + ray.dir[1] * t,
      ray.origin[2] + ray.dir[2] * t,
    ];
  }

  projectToScreen(x, y, z) {
    const rect = this.canvas.getBoundingClientRect();
    _vA.set(x, y, z).project(this.camera);
    return {
      x: rect.left + (_vA.x * 0.5 + 0.5) * rect.width,
      y: rect.top + (-_vA.y * 0.5 + 0.5) * rect.height,
    };
  }

  resize() {
    const w = Math.max(1, window.innerWidth);
    const h = Math.max(1, window.innerHeight);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(w, h, false);
  }

  render() {
    this.renderer.render(this.scene, this.camera);
  }
}
