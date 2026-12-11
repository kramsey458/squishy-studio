/**
 * Three.js WebGL2 scene for Squishy Studio:
 * - Toy lab room (HELLO.room; default 2.4 x 1.6 x 1.5 m, crisp grid floor, studio lighting,
 *   soft shadows, camera-side wall z = roomMax not drawn, glossy sticky-plane sheen overlays).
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
import { TENSE_FACE } from "./face_logic.js";
import { BoopFaceRig } from "./face_rig.js";
import {
  AtomicPoseHold,
  CameraFeelRig,
  FEEL_STORAGE_KEY,
  HitStopController,
  ImpactReplayBuffer,
  MAX_REPLAY_FRAMES,
  MAX_SKIN_FEEL_EMISSIVE,
  RoomShockState,
  VignettePulseState,
  clamp,
  classifyImpactStrength,
  computeBodySpanAlongNormal,
  computeImpactAnticipation,
  createDefaultFeelSettings,
} from "./feel_logic.js";
import {
  MarkerPoolRig,
  ToolCursorRig,
  createStickyPlaneTexture,
  createStyledPropMesh,
  updatePropVisuals,
} from "./gizmos.js";
import { SurfaceBuffers, isBodyPartAllParked } from "./normals.js";
import {
  PHONG_GRAD_TEX_W,
  PHONG_SKIN_GLSL_COMMON,
  PHONG_TEX_H,
  PHONG_TEX_W,
  PhongSkinDeformer,
  parsePhongSkinBinary,
} from "./phong_skin.js";
import { BODY_FLAG, EVENT_TYPE } from "./protocol.js";
import { SKIN_WAVES_GLSL, SKIN_WAVES_GLSL_MAX, SkinWaves } from "./skin_waves.js";
import { warmFrame } from "./shader_warm.js";
import { PrincipalStrainField } from "./strain_wrinkles.js";
import { StudioVfx } from "./vfx.js";
import { ViewFraming } from "./view_framing.js";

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
const _vLook = new THREE.Vector3();
/** Step (m) of the shadow box while the view scrolls over a larger room (scene.setScroll). */
const LIGHT_STEP_M = 0.5;

/**
 * Generate a crisp procedural studio grid texture for the 2.4 m x 1.6 m floor.
 */
function createFloorTexture(roomW, roomD, { border = true } = {}) {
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

  if (border) {
    ctx.strokeStyle = "rgba(85, 110, 140, 0.55)";
    ctx.lineWidth = 6;
    ctx.strokeRect(3, 3, canvas.width - 6, canvas.height - 6);
  }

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
/** The colour of TENSE on his skin (a multiplier, design value): a flush from pink to red. */
const TENSE_SKIN = Object.freeze(["1.10", "0.38", "0.36"]);
// His acts on his skin (act_fx.js): the light of a ready pop (warm gold) and of the pop itself (pale).
// They add light, so they show on each colour of Boop.
const ACT_GLOW = Object.freeze(["0.60", "0.34", "0.08"]);
const ACT_FLASH = Object.freeze(["0.90", "0.86", "0.78"]);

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
  mat.customProgramCacheKey = () => "squishy_skin_vattr_strain_v6";
  mat.onBeforeCompile = (shader) => {
    shader.uniforms.uTime = uniforms.uTime;
    shader.uniforms.uPresetId = uniforms.uPresetId;
    shader.uniforms.uFeelIntensity = uniforms.uFeelIntensity;
    shader.uniforms.uImpactPos = uniforms.uImpactPos;
    shader.uniforms.uImpactAge = uniforms.uImpactAge;
    shader.uniforms.uImpactStrength = uniforms.uImpactStrength;
    shader.uniforms.uTense = uniforms.uTense;
    shader.uniforms.uActGlow = uniforms.uActGlow;
    shader.uniforms.uActFlash = uniforms.uActFlash;
    shader.uniforms.uWrinkleEnabled = uniforms.uWrinkleEnabled;
    shader.uniforms.uWaveC = uniforms.uWaveC;
    shader.uniforms.uWaveF = uniforms.uWaveF;
    shader.uniforms.uWaveSpeed = uniforms.uWaveSpeed;
    shader.uniforms.uWaveTime = uniforms.uWaveTime;
    shader.uniforms.uWaveCount = uniforms.uWaveCount;
    shader.uniforms.uWaveBound = uniforms.uWaveBound;
    shader.vertexShader = shader.vertexShader
      .replace(
        "#include <common>",
        `#include <common>
attribute vec3 aRestPos;
attribute vec4 aVAttr;
attribute vec2 aStrain;
attribute vec4 aWrinkle;
attribute vec4 aPrincipalStrain;
varying vec3 vRestPos;
varying vec4 vVAttr;
varying vec2 vStrain;
varying vec4 vWrinkle;
varying vec4 vPrincipalStrain;
varying vec3 vSquishyWorldPos;
${SKIN_WAVES_GLSL}`
      )
      .replace(
        "#include <begin_vertex>",
        `#include <begin_vertex>
if (uWaveCount > 0) {
  transformed += skinWaveDisplacement(transformed, normalize(objectNormal));
}
vRestPos = aRestPos;
vVAttr = aVAttr;
vStrain = aStrain;
vWrinkle = aWrinkle;
vPrincipalStrain = aPrincipalStrain;
vSquishyWorldPos = (modelMatrix * vec4(transformed, 1.0)).xyz;`
      );
    shader.fragmentShader = shader.fragmentShader
      .replace(
        "#include <common>",
        `#include <common>
varying vec3 vRestPos;
varying vec4 vVAttr;
varying vec2 vStrain;
varying vec4 vWrinkle;
varying vec4 vPrincipalStrain;
varying vec3 vSquishyWorldPos;
uniform float uTime;
uniform float uPresetId;
uniform float uFeelIntensity;
uniform float uWrinkleEnabled;
uniform vec3 uImpactPos;
uniform float uImpactAge;
uniform float uImpactStrength;
uniform float uTense;
uniform float uActGlow;
uniform float uActFlash;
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
  float fScale = clamp(uFeelIntensity, 0.0, 1.5);

  // Honest strain-driven subsurface shading (compression deepens core, stretch thins/brightens)
  if (fScale > 0.01) {
    float comp = clamp(-vStrain.x, 0.0, 1.0);
    float stretch = clamp(vStrain.x, 0.0, 1.0);
    if (comp > 0.01) {
      vec3 deepTint = diffuseColor.rgb * vec3(0.84, 0.74, 0.70);
      diffuseColor.rgb = mix(diffuseColor.rgb, deepTint, clamp(comp * 0.44 * fScale, 0.0, 0.55));
    }
    if (stretch > 0.01) {
      vec3 thinTint = diffuseColor.rgb * 1.18 + vec3(0.08, 0.07, 0.05);
      diffuseColor.rgb = mix(diffuseColor.rgb, thinTint, clamp(stretch * 0.36 * fScale, 0.0, 0.45));
    }
  }

  // Collision-safe principal-strain anisotropic micro-wrinkles & goosebumps (C10, zero outward protrusion)
  if (uWrinkleEnabled > 0.5) {
    float wAmp = clamp(vWrinkle.y, 0.0, 1.0);
    float gbAmp = clamp(vWrinkle.z, 0.0, 1.0);
    if (wAmp > 0.015) {
      float theta = 0.5 * atan(vPrincipalStrain.w, vPrincipalStrain.z);
      vec2 axis = vec2(cos(theta), sin(theta));
      float phase = dot(vRestPos.xz, axis) * 155.0 + vRestPos.y * 95.0;
      float fold = 0.5 + 0.5 * sin(phase + 0.65 * squishyGyroid(vRestPos * 60.0));
      float creaseDark = (1.0 - fold) * wAmp * 0.19;
      diffuseColor.rgb *= (1.0 - creaseDark);
    }
    if (gbAmp > 0.02) {
      float dimple = smoothstep(0.35, 0.95, 0.5 + 0.5 * squishyGyroid(vRestPos * 260.0));
      diffuseColor.rgb *= (1.0 - dimple * gbAmp * 0.06);
    }
  }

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
  float fScale = clamp(uFeelIntensity, 0.0, 1.5);
  if (fScale > 0.01) {
    float wetPreset = uPresetId < 0.5 ? 1.0 : (uPresetId < 1.5 ? 0.72 : (uPresetId < 2.5 ? 0.45 : 0.15));
    float comp = clamp(-vStrain.x, 0.0, 1.0);
    float wobble = clamp(vStrain.y, 0.0, 1.0);
    roughnessFactor = clamp(roughnessFactor - (comp * 0.10 + wobble * 0.14) * wetPreset * fScale, 0.06, 0.96);
  }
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
  float fScale = clamp(uFeelIntensity, 0.0, 1.5);
  // TENSE (the Far Field): his skin flushes red. The state shows at each size and each turn of his body.
  diffuseColor.rgb *= mix(vec3(1.0), vec3(${TENSE_SKIN.join(", ")}), clamp(uTense, 0.0, 1.0) * (1.0 - frost));
  // His acts (act_fx.js): a warm glow when a pop is ready, a pale flash at the pop
  if (uActGlow > 0.003 || uActFlash > 0.003) {
    float actNdv = abs(dot(normalize(vNormal), normalize(vViewPosition)));
    float actEdge = 0.35 + 0.65 * pow(clamp(1.0 - actNdv, 0.0, 1.0), 1.6);
    totalEmissiveRadiance += (vec3(${ACT_GLOW.join(", ")}) * uActGlow + vec3(${ACT_FLASH.join(", ")}) * uActFlash) * actEdge * (1.0 - frost);
  }
  if (fScale > 0.01) {
    float wetPreset = uPresetId < 0.5 ? 1.0 : (uPresetId < 1.5 ? 0.68 : (uPresetId < 2.5 ? 0.40 : 0.12));
    float wobble = clamp(vStrain.y, 0.0, 1.0);
    float stretch = clamp(vStrain.x, 0.0, 1.0);
    float comp = clamp(-vStrain.x, 0.0, 1.0);
    // Silhouette-popping rim sheen follows wobble ripples & impact contact WITHOUT washing out Boop's front pixels
    float ndotv = abs(dot(normalize(vNormal), normalize(vViewPosition)));
    float rim = pow(clamp(1.0 - ndotv, 0.0, 1.0), 3.2);
    float sheenAmt = (wobble * 0.28 + stretch * 0.16 + comp * 0.14) * wetPreset * fScale * rim;
    vec3 feelGlow = vec3(0.96, 0.98, 1.0) * sheenAmt;

    // Rim-masked contact outline pop near impact point (~200 ms) — never bleaches Boop's face or torso interior
    if (uImpactStrength > 0.05 && uImpactAge < 0.22) {
      float tFade = pow(clamp(1.0 - uImpactAge / 0.22, 0.0, 1.0), 1.6);
      float dHit = length(vSquishyWorldPos - uImpactPos);
      float zone = exp(-dHit * dHit * 24.0);
      feelGlow += (diffuseColor.rgb * 0.45 + vec3(0.45, 0.38, 0.30)) * rim * zone * tFade * uImpactStrength * 0.42 * fScale;
    }
    // Hard ceiling guarantees Boop's own pixels never clip to white from feel lighting
    totalEmissiveRadiance += min(feelGlow, vec3(${MAX_SKIN_FEEL_EMISSIVE.toFixed(2)}));
  }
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
 * Create the GPU Phong-deformed high-resolution skin material (Paper 17: James 2020)
 * sharing all PBR, VERTEX_ATTR, strain-shading, wrinkle, and GPU SKIN_WAVES_GLSL
 * logic with `createSkinMaterial` while deforming 48,832 fine triangles directly
 * from the 3,004-vertex position & vertex-gradient float textures.
 */
function createPhongSkinMaterial(uniforms, phongUniforms) {
  const style = PRESET_STYLES[1];
  const mat = new THREE.MeshPhysicalMaterial({
    color: style.skin,
    vertexColors: false,
    roughness: style.roughness,
    metalness: style.metalness,
    clearcoat: style.clearcoat,
    clearcoatRoughness: style.clearcoatRoughness,
  });
  mat.customProgramCacheKey = () => "squishy_phong_skin_v2";
  mat.onBeforeCompile = (shader) => {
    shader.uniforms.uTime = uniforms.uTime;
    shader.uniforms.uPresetId = uniforms.uPresetId;
    shader.uniforms.uFeelIntensity = uniforms.uFeelIntensity;
    shader.uniforms.uImpactPos = uniforms.uImpactPos;
    shader.uniforms.uImpactAge = uniforms.uImpactAge;
    shader.uniforms.uImpactStrength = uniforms.uImpactStrength;
    shader.uniforms.uTense = uniforms.uTense;
    shader.uniforms.uActGlow = uniforms.uActGlow;
    shader.uniforms.uActFlash = uniforms.uActFlash;
    shader.uniforms.uWrinkleEnabled = uniforms.uWrinkleEnabled;
    shader.uniforms.uWaveC = uniforms.uWaveC;
    shader.uniforms.uWaveF = uniforms.uWaveF;
    shader.uniforms.uWaveSpeed = uniforms.uWaveSpeed;
    shader.uniforms.uWaveTime = uniforms.uWaveTime;
    shader.uniforms.uWaveCount = uniforms.uWaveCount;
    shader.uniforms.uWaveBound = uniforms.uWaveBound;
    shader.uniforms.uPhongRestTex = phongUniforms.uPhongRestTex;
    shader.uniforms.uPhongPosTex = phongUniforms.uPhongPosTex;
    shader.uniforms.uPhongGradTex = phongUniforms.uPhongGradTex;
    shader.uniforms.uPhongVAttrTex = phongUniforms.uPhongVAttrTex;
    shader.uniforms.uPhongAlpha = phongUniforms.uPhongAlpha;

    shader.vertexShader = shader.vertexShader
      .replace(
        "#include <common>",
        `#include <common>
varying vec3 vRestPos;
varying vec4 vVAttr;
varying vec2 vStrain;
varying vec4 vWrinkle;
varying vec4 vPrincipalStrain;
varying vec3 vSquishyWorldPos;
${PHONG_SKIN_GLSL_COMMON}
${SKIN_WAVES_GLSL}`
      )
      .replace(
        "#include <beginnormal_vertex>",
        `vec3 phongPos;
vec3 phongNorm;
vec4 phongVAttr;
vec2 phongStrain;
vec4 phongWrinkle;
evalPhongSkin(position, normal, phongPos, phongNorm, phongVAttr, phongStrain, phongWrinkle);
vec3 objectNormal = phongNorm;
#ifdef USE_TANGENT
  vec3 objectTangent = vec3( tangent.xyz );
#endif`
      )
      .replace(
        "#include <begin_vertex>",
        `vec3 transformed = phongPos;
if (uWaveCount > 0) {
  transformed += skinWaveDisplacement(transformed, normalize(objectNormal));
}
vRestPos = position;
vVAttr = phongVAttr;
vStrain = phongStrain;
vWrinkle = phongWrinkle;
vPrincipalStrain = vec4(0.0, 0.0, 1.0, 0.0);
vSquishyWorldPos = (modelMatrix * vec4(transformed, 1.0)).xyz;`
      );

    shader.fragmentShader = shader.fragmentShader
      .replace(
        "#include <common>",
        `#include <common>
varying vec3 vRestPos;
varying vec4 vVAttr;
varying vec2 vStrain;
varying vec4 vWrinkle;
varying vec4 vPrincipalStrain;
varying vec3 vSquishyWorldPos;
uniform float uTime;
uniform float uPresetId;
uniform float uFeelIntensity;
uniform float uWrinkleEnabled;
uniform vec3 uImpactPos;
uniform float uImpactAge;
uniform float uImpactStrength;
uniform float uTense;
uniform float uActGlow;
uniform float uActFlash;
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
  float fScale = clamp(uFeelIntensity, 0.0, 1.5);

  if (fScale > 0.01) {
    float comp = clamp(-vStrain.x, 0.0, 1.0);
    float stretch = clamp(vStrain.x, 0.0, 1.0);
    if (comp > 0.01) {
      vec3 deepTint = diffuseColor.rgb * vec3(0.84, 0.74, 0.70);
      diffuseColor.rgb = mix(diffuseColor.rgb, deepTint, clamp(comp * 0.44 * fScale, 0.0, 0.55));
    }
    if (stretch > 0.01) {
      vec3 thinTint = diffuseColor.rgb * 1.18 + vec3(0.08, 0.07, 0.05);
      diffuseColor.rgb = mix(diffuseColor.rgb, thinTint, clamp(stretch * 0.36 * fScale, 0.0, 0.45));
    }
  }
  if (uWrinkleEnabled > 0.5) {
    float wAmp = clamp(vWrinkle.y, 0.0, 1.0);
    float gbAmp = clamp(vWrinkle.z, 0.0, 1.0);
    if (wAmp > 0.015) {
      float fold = 0.5 + 0.5 * sin(vRestPos.y * 145.0 + 0.65 * squishyGyroid(vRestPos * 60.0));
      diffuseColor.rgb *= (1.0 - (1.0 - fold) * wAmp * 0.19);
    }
    if (gbAmp > 0.02) {
      float dimple = smoothstep(0.35, 0.95, 0.5 + 0.5 * squishyGyroid(vRestPos * 260.0));
      diffuseColor.rgb *= (1.0 - dimple * gbAmp * 0.06);
    }
  }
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
    diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.98, 0.96, 0.95), clamp(whiteAmt, 0.0, 0.93));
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
  float fScale = clamp(uFeelIntensity, 0.0, 1.5);
  if (fScale > 0.01) {
    float wetPreset = uPresetId < 0.5 ? 1.0 : (uPresetId < 1.5 ? 0.72 : (uPresetId < 2.5 ? 0.45 : 0.15));
    float comp = clamp(-vStrain.x, 0.0, 1.0);
    float wobble = clamp(vStrain.y, 0.0, 1.0);
    roughnessFactor = clamp(roughnessFactor - (comp * 0.10 + wobble * 0.14) * wetPreset * fScale, 0.06, 0.96);
  }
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
  float fScale = clamp(uFeelIntensity, 0.0, 1.5);
  // TENSE (the Far Field): his skin flushes red. The state shows at each size and each turn of his body.
  diffuseColor.rgb *= mix(vec3(1.0), vec3(${TENSE_SKIN.join(", ")}), clamp(uTense, 0.0, 1.0) * (1.0 - frost));
  // His acts (act_fx.js): a warm glow when a pop is ready, a pale flash at the pop
  if (uActGlow > 0.003 || uActFlash > 0.003) {
    float actNdv = abs(dot(normalize(vNormal), normalize(vViewPosition)));
    float actEdge = 0.35 + 0.65 * pow(clamp(1.0 - actNdv, 0.0, 1.0), 1.6);
    totalEmissiveRadiance += (vec3(${ACT_GLOW.join(", ")}) * uActGlow + vec3(${ACT_FLASH.join(", ")}) * uActFlash) * actEdge * (1.0 - frost);
  }
  if (fScale > 0.01) {
    float wetPreset = uPresetId < 0.5 ? 1.0 : (uPresetId < 1.5 ? 0.68 : (uPresetId < 2.5 ? 0.40 : 0.12));
    float wobble = clamp(vStrain.y, 0.0, 1.0);
    float stretch = clamp(vStrain.x, 0.0, 1.0);
    float comp = clamp(-vStrain.x, 0.0, 1.0);
    float ndotv = abs(dot(normalize(vNormal), normalize(vViewPosition)));
    float rim = pow(clamp(1.0 - ndotv, 0.0, 1.0), 3.2);
    float sheenAmt = (wobble * 0.28 + stretch * 0.16 + comp * 0.14) * wetPreset * fScale * rim;
    vec3 feelGlow = vec3(0.96, 0.98, 1.0) * sheenAmt;
    if (uImpactStrength > 0.05 && uImpactAge < 0.22) {
      float tFade = pow(clamp(1.0 - uImpactAge / 0.22, 0.0, 1.0), 1.6);
      float dHit = length(vSquishyWorldPos - uImpactPos);
      float zone = exp(-dHit * dHit * 24.0);
      feelGlow += (diffuseColor.rgb * 0.45 + vec3(0.45, 0.38, 0.30)) * rim * zone * tFade * uImpactStrength * 0.42 * fScale;
    }
    totalEmissiveRadiance += min(feelGlow, vec3(${MAX_SKIN_FEEL_EMISSIVE.toFixed(2)}));
  }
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
 * Custom shadow depth material so the GPU Phong-deformed fine skin casts an
 * exact high-resolution shadow onto the room floor and walls.
 */
function createPhongDepthMaterial(uniforms, phongUniforms) {
  const mat = new THREE.MeshDepthMaterial({ depthPacking: THREE.RGBADepthPacking });
  mat.customProgramCacheKey = () => "squishy_phong_depth_v1";
  mat.onBeforeCompile = (shader) => {
    shader.uniforms.uWaveC = uniforms.uWaveC;
    shader.uniforms.uWaveF = uniforms.uWaveF;
    shader.uniforms.uWaveSpeed = uniforms.uWaveSpeed;
    shader.uniforms.uWaveTime = uniforms.uWaveTime;
    shader.uniforms.uWaveCount = uniforms.uWaveCount;
    shader.uniforms.uWaveBound = uniforms.uWaveBound;
    shader.uniforms.uPhongRestTex = phongUniforms.uPhongRestTex;
    shader.uniforms.uPhongPosTex = phongUniforms.uPhongPosTex;
    shader.uniforms.uPhongGradTex = phongUniforms.uPhongGradTex;
    shader.uniforms.uPhongVAttrTex = phongUniforms.uPhongVAttrTex;
    shader.uniforms.uPhongAlpha = phongUniforms.uPhongAlpha;

    shader.vertexShader = shader.vertexShader
      .replace(
        "#include <common>",
        `#include <common>
${PHONG_SKIN_GLSL_COMMON}
${SKIN_WAVES_GLSL}`
      )
      .replace(
        "#include <begin_vertex>",
        `vec3 phongPos;
vec3 phongNorm;
vec4 phongVAttr;
vec2 phongStrain;
vec4 phongWrinkle;
evalPhongSkin(position, vec3(0.0, 1.0, 0.0), phongPos, phongNorm, phongVAttr, phongStrain, phongWrinkle);
vec3 transformed = phongPos;
if (uWaveCount > 0) {
  transformed += skinWaveDisplacement(transformed, phongNorm);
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

    // Local orbit camera state (base pose; feel offsets are layered cleanly on top)
    this.baseFov = 40;
    this.camTarget = new THREE.Vector3(...CAMERA_PRESETS.default.target);
    this.camPos = new THREE.Vector3(...CAMERA_PRESETS.default.pos);
    this.camSpherical = new THREE.Spherical();
    // Largest orbit radius for wheel and pinch zoom (the room fit raises it)
    this._zoomMax = 2.35;

    // Impact Feel Layer (camera springs, hit-stop, room shock resonance, peripheral vignette, local slow-mo replay)
    this.feelSettings = this._loadFeelSettings();
    this.cameraFeel = new CameraFeelRig();
    this.hitStop = new HitStopController();
    this.roomShock = new RoomShockState();
    this.vignette = new VignettePulseState();
    /** @type {ImpactReplayBuffer | null} */
    this.replayBuffer = null;
    this.impactMin = 0.02;
    this.isPointerActing = false;
    this._lastAnyBodyGrabbed = false;
    this._bodyImpactPulses = new Float32Array(4);
    this._prevComPos = new Float32Array(3);
    this._comPos = new Float32Array(3);
    this._comVel = new Float32Array(3);
    this._headPos = new Float32Array([0, 0.33, 0]);
    this._hasComPos = false;
    this.derivedComSpeed = 0;
    this._anticipationOut = { level: 0, tti: Infinity, nx: 0, ny: 1, nz: 0 };
    this._propRadii = new Map();
    this.poseHold = new AtomicPoseHold(64);
    this._lastDrawnAnchors = this.poseHold.heldAnchors;
    this._lastDrawnNAnchors = 0;
    this._lastDrawnMeshFrame = -1;
    this._lastDrawnAnchorFrame = -1;
    this._lastHoldActive = false;
    this._lastDrawCalls = 0;
    this._peakDrawCalls = 0;
    this._lastHasReplayClip = false;
    this.ceilingPanelMat = null;
    this.impactLight = null;
    /** @type {((info: any) => void) | null} */
    this.onFeelChange = null;
    this._bindReducedMotionMedia();

    this._syncSphericalFromPos();
    this._applyCamera();

    // Room bounds (default from §1.1, updated on HELLO). This is the live room: the room
    // builder (client/src/room_build.js) can make it wider and taller (setLiveRoom).
    this.roomMin = [-1.2, 0.0, -0.8];
    this.roomMax = [1.2, 1.5, 0.8];
    // The view window: the room of HELLO. The camera fit holds this box. In a larger live room
    // the view slides over the room by the scroll offset (setScroll), with no other camera change.
    this.viewMin = this.roomMin.slice();
    this.viewMax = this.roomMax.slice();
    this.scrollX = 0;
    this.scrollY = 0;
    this._lightAnchor = [0, 0];

    // Shared shader uniforms (zero per-frame allocation) — created before _buildRoom()
    this.sensesEffective = {
      strainWrinkles: true,
      skinWaves: true,
      phongSkin: true,
    };
    this._pendingMindOut = null;
    this._lastSimTime = 0;
    this._lastWrinkleMs = 0;
    this._lastSkinWaveMs = 0;
    this._skinWaveMode = "off"; // "off" | "cpu" | "shader"

    // Paper 17 GPU Phong high-resolution embedded skin state (48,832 tris, loaded lazily)
    /** @type {PhongSkinDeformer | null} */
    this.phongDeformer = null;
    /** @type {THREE.BufferGeometry | null} */
    this.phongSkinGeo = null;
    /** @type {THREE.Mesh | null} */
    this.phongSkinMesh = null;
    /** @type {THREE.MeshPhysicalMaterial | null} */
    this.phongSkinMat = null;
    /** @type {THREE.MeshDepthMaterial | null} */
    this.phongDepthMat = null;
    this.phongRestTex = null;
    this.phongPosTex = null;
    this.phongGradTex = null;
    this.phongVAttrTex = null;
    this.phongUniforms = null;
    this.phongReady = false;
    this.phongActive = false;
    this._phongFallbackReason = "loading";
    this._lastPhongCpuMs = 0;
    this._phongLoadStarted = false;

    const waveCInit = Array.from({ length: SKIN_WAVES_GLSL_MAX }, () => new THREE.Vector4(0, 0, 0, 0));
    const waveFInit = Array.from({ length: SKIN_WAVES_GLSL_MAX }, () => new THREE.Vector4(0, 0, 0, 0.025));

    this.shaderUniforms = {
      uTime: { value: 0 },
      uPresetId: { value: 1 },
      uFeelIntensity: { value: this.feelSettings.intensity },
      uWrinkleEnabled: { value: 1.0 },
      uImpactPos: { value: new THREE.Vector3(0, 0, 0) },
      uImpactAge: { value: 10.0 },
      uImpactDur: { value: 0.48 },
      uImpactStrength: { value: 0.0 },
      uImpactColor: { value: new THREE.Color(0xff7f5c) },
      uTense: { value: 0.0 }, // the Far Field's TENSE on his skin (0..1), eased from ``bodyTense``
      uActGlow: { value: 0.0 }, // a ready pop on his skin (0..1): ``actGlow`` (act_fx.js)
      uActFlash: { value: 0.0 }, // the pop itself (0..1): ``actFlash``
      uWaveC: { value: waveCInit },
      uWaveF: { value: waveFInit },
      uWaveSpeed: { value: new THREE.Vector2(13.1, 5.345) },
      uWaveTime: { value: 0.0 },
      uWaveCount: { value: 0 },
      uWaveBound: { value: new THREE.Vector2(0.006, 0.002) },
    };

    /** @type {PrincipalStrainField | null} */
    this.strainField = null;
    /** @type {SkinWaves | null} */
    this.skinWaves = null;
    /** @type {Float32Array | null} */
    this._skinWavePos = null;

    this.roomGroup = new THREE.Group();
    this.stickyMeshes = new Map();
    this.scene.add(this.roomGroup);

    this._setupLights();
    this._buildRoom();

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

    // Preload Paper 17 fine Phong skin asset via relative module URL (safe on root & sub-path hosting)
    this._startPhongSkinLoad();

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
    this._throwPreviewMeshes = new Map();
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

    // Pooled VFX (tear bursts, sliver puffs, shockwaves, heal sweep, blade trail, gravity cues, impact decals, shadows, motion trail)
    this.vfx = new StudioVfx();
    this.scene.add(this.vfx.group);

    // Pre-allocated context passed into StudioVfx.update() each frame (zero allocation)
    this._feelVfxCtx = {
      bodyBounds: null,
      bodyImpactPulses: this._bodyImpactPulses,
      props: null,
      propRadii: this._propRadii,
      comPos: this._comPos,
      comVel: this._comVel,
      headPos: this._headPos,
      dazedStrength: 0,
      skinHex: PRESET_STYLES[1].skin,
      intensity: this.feelSettings.intensity,
      reducedMotion: this.feelSettings.reducedMotion,
      discontinuity: false,
    };

    // Still view fitted to the room, edge arrow and "Find Boop" (docs/FEEL.md section 6.1)
    this.framing = new ViewFraming(this);
    this.framing.refit("init");
    /** @type {null | {apply: (camera: THREE.PerspectiveCamera) => boolean}} */
    this.cameraOverride = null;
  }

  _loadFeelSettings() {
    let prefersReduced = false;
    try {
      if (typeof window !== "undefined" && window.matchMedia) {
        prefersReduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      }
    } catch {
      prefersReduced = false;
    }
    const defaults = createDefaultFeelSettings(prefersReduced);
    try {
      if (typeof localStorage !== "undefined") {
        const raw = localStorage.getItem(FEEL_STORAGE_KEY);
        if (raw) {
          const p = JSON.parse(raw);
          if (Number.isFinite(Number(p.intensity))) {
            defaults.intensity = clamp(Number(p.intensity), 0, 1.5);
          }
          if (typeof p.cameraShake === "boolean") {
            defaults.cameraShake = p.cameraShake;
          }
          // OS reduced-motion always wins when active unless explicitly toggled later
          if (typeof p.reducedMotion === "boolean" && !prefersReduced) {
            defaults.reducedMotion = p.reducedMotion;
          }
        }
      }
    } catch {
      // ignore storage errors
    }
    return defaults;
  }

  _saveFeelSettings() {
    try {
      if (typeof localStorage !== "undefined") {
        localStorage.setItem(
          FEEL_STORAGE_KEY,
          JSON.stringify({
            intensity: Number(this.feelSettings.intensity.toFixed(2)),
            cameraShake: this.feelSettings.cameraShake,
            reducedMotion: this.feelSettings.reducedMotion,
          })
        );
      }
    } catch {
      // ignore
    }
  }

  _bindReducedMotionMedia() {
    try {
      if (typeof window === "undefined" || !window.matchMedia) return;
      const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
      const onChange = (ev) => {
        this.setFeelSettings({ reducedMotion: Boolean(ev.matches) }, false);
      };
      if (mq.addEventListener) mq.addEventListener("change", onChange);
      else if (mq.addListener) mq.addListener(onChange);
    } catch {
      // ignore
    }
  }

  /**
   * Update impact feel settings (intensity 0..1.5, cameraShake, reducedMotion).
   * @param {{ intensity?: number, cameraShake?: boolean, reducedMotion?: boolean }} partial
   * @param {boolean} [persist=true]
   */
  setFeelSettings(partial, persist = true) {
    if (!partial) return;
    if (partial.intensity !== undefined) {
      this.feelSettings.intensity = clamp(Number(partial.intensity) || 0, 0, 1.5);
    }
    if (partial.cameraShake !== undefined) {
      this.feelSettings.cameraShake = Boolean(partial.cameraShake);
    }
    if (partial.reducedMotion !== undefined) {
      this.feelSettings.reducedMotion = Boolean(partial.reducedMotion);
    }
    if (this.shaderUniforms?.uFeelIntensity) {
      this.shaderUniforms.uFeelIntensity.value = this.feelSettings.intensity;
    }
    if (this.feelSettings.intensity <= 0.01) {
      this.cameraFeel.reset();
      this.hitStop.reset();
      this.roomShock.reset();
      this.vignette.reset();
      this.vfx.decals.clear();
      this.vfx.stars.clear();
      this.vfx.shockwaves.clear();
      this.vfx.particles.clear();
      this.vfx.motionTrail.clear();
      if (this.impactLight) this.impactLight.intensity = 0;
      if (this.ceilingPanelMat) this.ceilingPanelMat.color.setHex(0xffffff);
      this._applyCamera();
    } else if (this.feelSettings.reducedMotion || !this.feelSettings.cameraShake) {
      this.cameraFeel.reset();
      this.hitStop.reset();
      this.vignette.reset();
      if (this.impactLight) this.impactLight.intensity = 0;
      if (this.ceilingPanelMat) this.ceilingPanelMat.color.setHex(0xffffff);
      this._applyCamera();
    }
    if (persist) this._saveFeelSettings();
    this._emitFeelState();
  }

  _emitFeelState() {
    if (this.onFeelChange) {
      this.onFeelChange({
        ...this.feelSettings,
        hasReplayClip: Boolean(this.replayBuffer?.hasClip),
        replayPlaying: Boolean(this.replayBuffer?.playing),
      });
    }
  }

  /**
   * Trigger local 0.25x slow-motion replay of the last heavy impact.
   * @param {import("./state.js").ClientState} state
   */
  triggerImpactReplay(state) {
    if (!this.replayBuffer || !state) return false;
    const ok = this.replayBuffer.startPlayback(state.topoEpoch, state.nVerts);
    if (ok) this._emitFeelState();
    return ok;
  }

  getFeelState() {
    return {
      settings: { ...this.feelSettings },
      cameraOffset: [
        Number(this.cameraFeel.offset[0].toFixed(5)),
        Number(this.cameraFeel.offset[1].toFixed(5)),
        Number(this.cameraFeel.offset[2].toFixed(5)),
      ],
      cameraTargetOffset: [
        Number(this.cameraFeel.targetOffset[0].toFixed(5)),
        Number(this.cameraFeel.targetOffset[1].toFixed(5)),
        Number(this.cameraFeel.targetOffset[2].toFixed(5)),
      ],
      cameraFovDelta: Number(this.cameraFeel.fovDelta.toFixed(4)),
      cameraRollDelta: Number(this.cameraFeel.rollDelta.toFixed(5)),
      cameraTrauma: Number(this.cameraFeel.trauma.toFixed(4)),
      cameraShakePitch: Number(this.cameraFeel.shakePitch.toFixed(5)),
      cameraShakeYaw: Number(this.cameraFeel.shakeYaw.toFixed(5)),
      cameraShakeRoll: Number(this.cameraFeel.shakeRoll.toFixed(5)),
      lastKickMagnitude: Number(this.cameraFeel.lastKickMagnitude.toFixed(4)),
      hitStopRemainingMs: Number(this.hitStop.remainingMs.toFixed(2)),
      hitStopTriggers: this.hitStop.totalTriggers,
      hitStopHolding: Boolean(this._lastHoldActive),
      hitStopSeeking: this.hitStop.isSeekingPeak(),
      roomShockStrength: Number(this.roomShock.strength.toFixed(4)),
      impactLightIntensity: Number(this.roomShock.lightIntensity.toFixed(4)),
      vignetteOpacity: Number(this.vignette.opacity.toFixed(4)),
      vignetteIsTear: this.vignette.isTear,
      anticipationLevel: Number(this._anticipationOut.level.toFixed(4)),
      derivedComSpeed: Number(this.derivedComSpeed.toFixed(3)),
      hasReplayClip: Boolean(this.replayBuffer?.hasClip),
      replayPlaying: Boolean(this.replayBuffer?.playing),
    };
  }

  /**
   * Measure alignment between the drawn face anchors and the drawn head mesh vertices
   * (used by tests to prove face and head never separate during hit-stop holds).
   * @param {import("./state.js").ClientState} state
   * @param {number} [bodyId=0]
   */
  getFaceHeadAlignment(state, bodyId = 0) {
    if (!this.surfaceBuffers || !state || state.nVerts === 0 || !this._lastDrawnAnchors) {
      return null;
    }
    const parts = state.scene?.parts || ["head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r"];
    const headIdx = Math.max(0, parts.indexOf("head"));
    const bodiesMeta = state.scene?.bodies || [{ id: 0, kind: "buddy", anchor_first: 0 }];
    const meta = bodiesMeta.find((b) => b.id === bodyId) || bodiesMeta[0];
    const base = meta ? meta.anchor_first || 0 : 0;
    if (base + 10 > this._lastDrawnNAnchors) return null;

    const wp = this.surfaceBuffers.weldedPos;
    const anc = this._lastDrawnAnchors;
    // Compute drawn head vertex centroid & bounding box + nearest vertex distance to eye_l, eye_r, mouth
    let cx = 0;
    let cy = 0;
    let cz = 0;
    let minY = Infinity;
    let maxY = -Infinity;
    let count = 0;
    const eLx = anc[(base + 1) * 3];
    const eLy = anc[(base + 1) * 3 + 1];
    const eLz = anc[(base + 1) * 3 + 2];
    const eRx = anc[(base + 4) * 3];
    const eRy = anc[(base + 4) * 3 + 1];
    const eRz = anc[(base + 4) * 3 + 2];
    const mx = anc[(base + 7) * 3];
    const my = anc[(base + 7) * 3 + 1];
    const mz = anc[(base + 7) * 3 + 2];
    let minDistL = Infinity;
    let minDistR = Infinity;
    let minDistM = Infinity;

    for (let i = 0; i < state.nVerts; i++) {
      if (state.body[i] !== bodyId || state.piece[i] === 0xffff || state.part[i] !== headIdx) continue;
      const o = i * 3;
      const x = wp[o];
      const y = wp[o + 1];
      const z = wp[o + 2];
      cx += x;
      cy += y;
      cz += z;
      if (y < minY) minY = y;
      if (y > maxY) maxY = y;
      count++;
      const dL = (x - eLx) ** 2 + (y - eLy) ** 2 + (z - eLz) ** 2;
      if (dL < minDistL) minDistL = dL;
      const dR = (x - eRx) ** 2 + (y - eRy) ** 2 + (z - eRz) ** 2;
      if (dR < minDistR) minDistR = dR;
      const dM = (x - mx) ** 2 + (y - my) ** 2 + (z - mz) ** 2;
      if (dM < minDistM) minDistM = dM;
    }
    if (count === 0) return null;
    cx /= count;
    cy /= count;
    cz /= count;

    const hx = anc[base * 3];
    const hy = anc[base * 3 + 1];
    const hz = anc[base * 3 + 2];
    const headCenterDeltaMm = Math.hypot(hx - cx, hy - cy, hz - cz) * 1000;
    const maxFeatureSurfaceDistMm = Math.sqrt(Math.max(minDistL, minDistR, minDistM)) * 1000;

    const bb = this.surfaceBuffers.bodyBounds[bodyId];
    return {
      holdActive: Boolean(this._lastHoldActive),
      meshSnapshotFrame: this._lastDrawnMeshFrame,
      anchorSnapshotFrame: this._lastDrawnAnchorFrame,
      sameSnapshot: this._lastDrawnMeshFrame === this._lastDrawnAnchorFrame,
      headCenterDeltaMm: Number(headCenterDeltaMm.toFixed(3)),
      maxFeatureSurfaceDistMm: Number(maxFeatureSurfaceDistMm.toFixed(3)),
      headCentroidY: Number(cy.toFixed(4)),
      anchorHeadY: Number(hy.toFixed(4)),
      drawnBodyHeight: Number((bb ? bb.maxY - bb.minY : 0).toFixed(4)),
      drawnBodyWidth: Number((bb ? bb.maxX - bb.minX : 0).toFixed(4)),
    };
  }

  getRenderStats() {
    const vfx = this.vfx.getStats();
    return {
      drawCalls: this._lastDrawCalls,
      peakDrawCalls: this._peakDrawCalls,
      triangles: this.renderer.info.render.triangles,
      activeParticles: vfx.activeParticles,
      peakActiveParticles: vfx.peakActiveParticles,
      activeDecals: vfx.activeDecals,
      activeShockwaves: vfx.activeShockwaves,
      contactShadowsActive: vfx.contactShadowsActive,
      motionTrailPoints: vfx.motionTrailPoints,
    };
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
    this.keyLight = key;

    const rim = new THREE.DirectionalLight(0xd9e8ff, 0.65);
    rim.position.set(-1.1, 1.2, -0.6);
    this.scene.add(rim);

    const fill = new THREE.PointLight(0xfff4e8, 0.35, 4.0);
    fill.position.set(0.0, 1.38, 0.3);
    this.scene.add(fill);
    this.fillLight = fill;

    // Non-shadow dynamic impact bounce light (zero extra draw calls; flashes at contact point on slams)
    this.impactLight = new THREE.PointLight(0xfff0dd, 0.0, 2.2, 1.8);
    this.impactLight.position.set(0.0, 0.15, 0.0);
    this.scene.add(this.impactLight);
  }

  /**
   * Fit the key light's shadow box and the fill light to the room. The default
   * room keeps the tuned numbers of _setupLights(); another room (the web
   * preview picks one from the screen) gets a shadow box around its 8 corners.
   */
  _fitLightsToRoom() {
    const key = this.keyLight;
    const fill = this.fillLight;
    if (!key || !fill) return;
    // The lit box: the view window at the light anchor of the scroll, inside the live room.
    // In a room of the start size this is the room itself.
    const grown =
      this.roomMax[0] - this.roomMin[0] > this.viewMax[0] - this.viewMin[0] + 1e-6 ||
      this.roomMax[1] - this.roomMin[1] > this.viewMax[1] - this.viewMin[1] + 1e-6;
    let rMin = this.roomMin;
    let rMax = this.roomMax;
    if (grown) {
      const [ax, ay] = this._lightAnchor;
      const m = LIGHT_STEP_M;
      rMin = [
        Math.max(this.roomMin[0], this.viewMin[0] + ax - m),
        this.roomMin[1],
        this.roomMin[2],
      ];
      rMax = [
        Math.min(this.roomMax[0], this.viewMax[0] + ax + m),
        Math.min(this.roomMax[1], this.viewMax[1] + ay + m),
        this.roomMax[2],
      ];
    }
    const isDefault =
      rMin[0] === -1.2 && rMin[1] === 0 && rMin[2] === -0.8 && rMax[0] === 1.2 && rMax[1] === 1.5 && rMax[2] === 0.8;
    const cam = key.shadow.camera;
    if (isDefault) {
      key.position.set(0.95, 1.75, 1.25);
      key.target.position.set(0, 0, 0);
      cam.near = 0.2;
      cam.far = 4.5;
      cam.left = -1.45;
      cam.right = 1.45;
      cam.top = 1.35;
      cam.bottom = -1.0;
      fill.position.set(0.0, 1.38, 0.3);
      fill.distance = 4.0;
    } else {
      const cx = (rMin[0] + rMax[0]) * 0.5;
      const cz = (rMin[2] + rMax[2]) * 0.5;
      const k = Math.max(1, (rMax[1] - rMin[1]) / 1.5);
      const eye = [cx + 0.95 * k, rMin[1] + 1.75 * k, cz + 1.25 * k];
      const tgt = [cx, rMin[1], cz];
      key.position.set(eye[0], eye[1], eye[2]);
      key.target.position.set(tgt[0], tgt[1], tgt[2]);
      // Light view basis as Matrix4.lookAt builds it (z = eye - target, x = up x z, y = z x x).
      const zv = new THREE.Vector3(eye[0] - tgt[0], eye[1] - tgt[1], eye[2] - tgt[2]).normalize();
      const xv = new THREE.Vector3(0, 1, 0).cross(zv).normalize();
      const yv = new THREE.Vector3().crossVectors(zv, xv);
      let x0 = Infinity;
      let x1 = -Infinity;
      let y0 = Infinity;
      let y1 = -Infinity;
      let d0 = Infinity;
      let d1 = -Infinity;
      const q = new THREE.Vector3();
      for (let i = 0; i < 8; i++) {
        q.set(i & 1 ? rMax[0] : rMin[0], i & 2 ? rMax[1] : rMin[1], i & 4 ? rMax[2] : rMin[2]);
        q.sub(key.position);
        const xs = q.dot(xv);
        const ys = q.dot(yv);
        const ds = -q.dot(zv);
        x0 = Math.min(x0, xs);
        x1 = Math.max(x1, xs);
        y0 = Math.min(y0, ys);
        y1 = Math.max(y1, ys);
        d0 = Math.min(d0, ds);
        d1 = Math.max(d1, ds);
      }
      const m = 0.05;
      cam.left = x0 - m;
      cam.right = x1 + m;
      cam.bottom = y0 - m;
      cam.top = y1 + m;
      cam.near = Math.max(0.05, d0 - m);
      cam.far = d1 + m;
      fill.position.set(cx, Math.min(rMax[1], this.viewMax[1] + this._lightAnchor[1]) - 0.12, cz + 0.3);
      fill.distance = 4.0 * k;
    }
    cam.updateProjectionMatrix();
    key.target.updateMatrixWorld();
  }

  _injectRoomShockShader(mat, cacheKey) {
    const u = this.shaderUniforms;
    mat.customProgramCacheKey = () => cacheKey;
    mat.onBeforeCompile = (shader) => {
      shader.uniforms.uImpactPos = u.uImpactPos;
      shader.uniforms.uImpactAge = u.uImpactAge;
      shader.uniforms.uImpactDur = u.uImpactDur;
      shader.uniforms.uImpactStrength = u.uImpactStrength;
      shader.uniforms.uImpactColor = u.uImpactColor;
      shader.uniforms.uFeelIntensity = u.uFeelIntensity;
      shader.vertexShader = shader.vertexShader
        .replace(
          "#include <common>",
          `#include <common>
varying vec3 vRoomWorldPos;`
        )
        .replace(
          "#include <begin_vertex>",
          `#include <begin_vertex>
vRoomWorldPos = (modelMatrix * vec4(transformed, 1.0)).xyz;`
        );
      shader.fragmentShader = shader.fragmentShader
        .replace(
          "#include <common>",
          `#include <common>
varying vec3 vRoomWorldPos;
uniform vec3 uImpactPos;
uniform float uImpactAge;
uniform float uImpactDur;
uniform float uImpactStrength;
uniform vec3 uImpactColor;
uniform float uFeelIntensity;`
        )
        .replace(
          "#include <emissivemap_fragment>",
          `#include <emissivemap_fragment>
if (uFeelIntensity > 0.01 && uImpactStrength > 0.05 && uImpactAge < uImpactDur) {
  float t = uImpactAge / max(0.05, uImpactDur);
  float dist = length(vRoomWorldPos - uImpactPos);
  float waveR = 0.05 + uImpactAge * 2.95;
  float band = exp(-pow((dist - waveR) / (0.065 + t * 0.055), 2.0));
  float fade = pow(clamp(1.0 - t, 0.0, 1.0), 1.55);
  float coreGlow = exp(-dist * dist * 16.0) * pow(clamp(1.0 - t * 2.1, 0.0, 1.0), 1.4);
  vec3 tint = mix(vec3(0.95, 0.98, 1.0), uImpactColor, 0.58);
  totalEmissiveRadiance += tint * (band * 0.28 + coreGlow * 0.22) * fade * uImpactStrength * clamp(uFeelIntensity, 0.0, 1.3);
}`
        );
    };
  }

  _buildRoom() {
    // A rebuild (HELLO, or a new room size from the room builder) frees the old GPU objects.
    const gone = new Set();
    for (const child of this.roomGroup.children) {
      if (child.geometry) gone.add(child.geometry);
      const mats = Array.isArray(child.material) ? child.material : [child.material];
      for (const m of mats) {
        if (!m) continue;
        gone.add(m);
        if (m.map) gone.add(m.map);
      }
    }
    while (this.roomGroup.children.length) {
      this.roomGroup.remove(this.roomGroup.children[0]);
    }
    for (const obj of gone) obj.dispose?.();
    this.stickyMeshes.clear();

    const w = this.roomMax[0] - this.roomMin[0];
    const h = this.roomMax[1] - this.roomMin[1];
    const d = this.roomMax[2] - this.roomMin[2];
    const cx = (this.roomMin[0] + this.roomMax[0]) * 0.5;
    const cy = (this.roomMin[1] + this.roomMax[1]) * 0.5;
    const cz = (this.roomMin[2] + this.roomMax[2]) * 0.5;

    // A hall (the room builder) repeats the floor and the back wall in tiles of the view width.
    const tileW = Math.max(0.5, this.viewMax[0] - this.viewMin[0]);
    const tiles = Math.max(1, Math.round(w / tileW));
    const tiled = w > tileW + 1e-3;
    const floorTex = createFloorTexture(tiled ? tileW : w, d, { border: !tiled });
    if (tiled) {
      floorTex.wrapS = THREE.RepeatWrapping;
      floorTex.repeat.set(w / tileW, 1);
      // An even count of tiles: shift by half a tile, so a tile centre (its circles) stays at x = 0.
      floorTex.offset.set(tiles % 2 === 0 ? 0.5 : 0, 0);
    }
    const wallTex = createWallTexture();

    const floorMat = new THREE.MeshStandardMaterial({
      map: floorTex,
      roughness: 0.72,
      metalness: 0.02,
    });
    this._injectRoomShockShader(floorMat, "squishy_room_floor_shock_v1");
    const wallMat = new THREE.MeshStandardMaterial({
      map: wallTex,
      roughness: 0.85,
      metalness: 0.0,
    });
    this._injectRoomShockShader(wallMat, "squishy_room_wall_shock_v1");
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

    // Recessed studio ceiling softboxes (subtly rattle/flicker on extreme slams)
    const panelMat = new THREE.MeshBasicMaterial({ color: 0xffffff });
    this.ceilingPanelMat = panelMat;
    // A narrow room (the room follows the screen) gets narrower panels nearer the middle.
    const unitW = tiled ? tileW : w;
    const panelW = Math.min(0.62, unitW * 0.5 - 0.16);
    const panelX = Math.min(0.48, unitW * 0.25);
    const panelGeo = new THREE.PlaneGeometry(panelW, 0.42);
    for (let i = 0; i < (tiled ? tiles : 1); i++) {
      const tcx = tiled ? this.roomMin[0] + tileW * (i + 0.5) : cx;
      for (const sx of [-panelX, panelX]) {
        const panel = new THREE.Mesh(panelGeo, panelMat);
        panel.rotation.x = Math.PI / 2;
        panel.position.set(tcx + sx, this.roomMax[1] - 0.002, cz);
        this.roomGroup.add(panel);
      }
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
    this.roomRightWall = rightWall; // the Range opens this wall (client/src/range_view.js)

    // Plane 4: back wall z = roomMin[2]
    let backMat = wallMat;
    if (tiled) {
      const backTex = wallTex.clone();
      backTex.wrapS = THREE.RepeatWrapping;
      backTex.repeat.set(w / tileW, 1);
      backTex.needsUpdate = true;
      backMat = wallMat.clone();
      backMat.map = backTex;
      this._injectRoomShockShader(backMat, "squishy_room_wall_shock_v1");
    }
    const backWall = new THREE.Mesh(new THREE.PlaneGeometry(w, h), backMat);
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
    this._fitLightsToRoom();
  }

  /**
   * Toggle visual senses (C10 strain wrinkles & paper-01 impact skin waves).
   * When off, both skip CPU work and set shader uniforms to 0 (exact pre-senses behaviour).
   * @param {{ strainWrinkles?: boolean, skinWaves?: boolean }} eff
   */
  setSensesEnabled(eff) {
    if (!eff) return;
    if (eff.strainWrinkles !== undefined) {
      this.sensesEffective.strainWrinkles = Boolean(eff.strainWrinkles);
      if (this.shaderUniforms?.uWrinkleEnabled) {
        this.shaderUniforms.uWrinkleEnabled.value = this.sensesEffective.strainWrinkles ? 1.0 : 0.0;
      }
      if (!this.sensesEffective.strainWrinkles) {
        this._lastWrinkleMs = 0;
      }
    }
    if (eff.skinWaves !== undefined) {
      this.sensesEffective.skinWaves = Boolean(eff.skinWaves);
      if (this.skinWaves) {
        this.skinWaves.opts.enabled = this.sensesEffective.skinWaves;
        if (!this.sensesEffective.skinWaves) {
          this.skinWaves.clear();
          this.shaderUniforms.uWaveCount.value = 0;
          this._skinWaveMode = "off";
          this._lastSkinWaveMs = 0;
        }
      }
    }
    if (eff.phongSkin !== undefined) {
      this.sensesEffective.phongSkin = Boolean(eff.phongSkin);
      if (!this.sensesEffective.phongSkin) {
        this.phongActive = false;
        this._phongFallbackReason = "off";
        this._lastPhongCpuMs = 0;
        if (this.phongSkinMesh) this.phongSkinMesh.visible = false;
        if (this.skinMesh) this.skinMesh.visible = true;
      }
    }
  }

  _startPhongSkinLoad() {
    if (this._phongLoadStarted || typeof fetch !== "function" || typeof window === "undefined") {
      return;
    }
    this._phongLoadStarted = true;
    const url = new URL("../assets/boop_phong_skin.bin", import.meta.url).href;
    fetch(url)
      .then((resp) => {
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        return resp.arrayBuffer();
      })
      .then((buf) => {
        this._initPhongSkinFromAsset(parsePhongSkinBinary(buf));
      })
      .catch(() => {
        this.phongReady = false;
        this._phongFallbackReason = "load_failed";
      });
  }

  _initPhongSkinFromAsset(asset) {
    const def = new PhongSkinDeformer(asset);
    this.phongDeformer = def;

    const makeFloatTex = (data, w, h) => {
      const tex = new THREE.DataTexture(data, w, h, THREE.RGBAFormat, THREE.FloatType);
      tex.minFilter = THREE.NearestFilter;
      tex.magFilter = THREE.NearestFilter;
      tex.generateMipmaps = false;
      tex.flipY = false;
      tex.needsUpdate = true;
      return tex;
    };
    this.phongRestTex = makeFloatTex(def.restTexData, PHONG_TEX_W, PHONG_TEX_H);
    this.phongPosTex = makeFloatTex(def.posTexData, PHONG_TEX_W, PHONG_TEX_H);
    this.phongGradTex = makeFloatTex(def.gradTexData, PHONG_GRAD_TEX_W, PHONG_TEX_H);

    this.phongVAttrTex = new THREE.DataTexture(
      def.vattrTexData,
      PHONG_TEX_W,
      PHONG_TEX_H,
      THREE.RGBAFormat,
      THREE.UnsignedByteType
    );
    this.phongVAttrTex.minFilter = THREE.NearestFilter;
    this.phongVAttrTex.magFilter = THREE.NearestFilter;
    this.phongVAttrTex.generateMipmaps = false;
    this.phongVAttrTex.flipY = false;
    this.phongVAttrTex.needsUpdate = true;

    this.phongUniforms = {
      uPhongRestTex: { value: this.phongRestTex },
      uPhongPosTex: { value: this.phongPosTex },
      uPhongGradTex: { value: this.phongGradTex },
      uPhongVAttrTex: { value: this.phongVAttrTex },
      uPhongAlpha: { value: 0.5 },
    };

    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(asset.fineVerts, 3));
    geo.setAttribute("normal", new THREE.BufferAttribute(asset.fineNormals, 3));
    geo.setAttribute("aTetVerts", new THREE.BufferAttribute(def.fineTetVertsAttr, 4));
    geo.setAttribute("aTetBary", new THREE.BufferAttribute(def.fineTetBaryAttr, 4));
    geo.setIndex(new THREE.BufferAttribute(asset.fineTris, 1));
    geo.boundingSphere = new THREE.Sphere(new THREE.Vector3(0, 0.5, 0), 3.0);
    this.phongSkinGeo = geo;

    this.phongSkinMat = createPhongSkinMaterial(this.shaderUniforms, this.phongUniforms);
    this.phongDepthMat = createPhongDepthMaterial(this.shaderUniforms, this.phongUniforms);

    const mesh = new THREE.Mesh(geo, this.phongSkinMat);
    mesh.customDepthMaterial = this.phongDepthMat;
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    mesh.frustumCulled = false;
    mesh.visible = false;
    this.phongSkinMesh = mesh;
    this.scene.add(mesh);

    this.phongReady = true;
    this._phongFallbackReason = this.sensesEffective.phongSkin ? "ready" : "off";
    this._applyPresetStyle(this.currentPreset);
  }

  /**
   * Store the latest BoopMind output for body 0 (or `null` when mind sense is off).
   * @param {any} mindOut
   */
  applyMindOutput(mindOut) {
    this._pendingMindOut = mindOut || null;
  }

  /**
   * Return unit head forward direction [x, y, z] from body 0's eye basis (for BoopMind spin tracking).
   * @param {number} [bodyId=0]
   */
  getHeadForward(bodyId = 0) {
    const rig = this.faceRigByBodyId.get(bodyId) || this.faceRigs[bodyId];
    if (!rig || !rig._basisL) return null;
    const b = rig._basisL;
    const fx = b[9];
    const fy = b[10];
    const fz = b[11];
    if (!Number.isFinite(fx + fy + fz)) return null;
    return [fx, fy, fz];
  }

  getVisualSensesStats() {
    return {
      strainWrinklesEnabled: this.sensesEffective.strainWrinkles,
      wrinkleLastMs: Number(this._lastWrinkleMs.toFixed(4)),
      wrinkleStats: this.strainField ? { ...this.strainField.stats } : null,
      skinWavesEnabled: this.sensesEffective.skinWaves,
      skinWaveMode: this._skinWaveMode,
      skinWaveLastMs: Number(this._lastSkinWaveMs.toFixed(4)),
      skinWaveStats: this.skinWaves ? { ...this.skinWaves.stats } : null,
      phongSkinEnabled: Boolean(this.sensesEffective.phongSkin),
      phongSkinReady: Boolean(this.phongReady),
      phongSkinActive: Boolean(this.phongActive),
      phongSkinFallbackReason: this._phongFallbackReason,
      phongSkinCpuMs: Number(this._lastPhongCpuMs.toFixed(4)),
      phongSkinFineTris: this.phongDeformer ? this.phongDeformer.nFineTris : 0,
      phongSkinFineVerts: this.phongDeformer ? this.phongDeformer.nFineVerts : 0,
    };
  }

  /**
   * Allocate GPU buffers once to HELLO.limits (§2.1).
   * @param {any} hello
   */
  configureFromHello(hello) {
    if (hello.room && Array.isArray(hello.room.min) && Array.isArray(hello.room.max)) {
      this.roomMin = hello.room.min.slice(0, 3);
      this.roomMax = hello.room.max.slice(0, 3);
      this.viewMin = this.roomMin.slice();
      this.viewMax = this.roomMax.slice();
      this.scrollX = 0;
      this.scrollY = 0;
      this._lightAnchor = [0, 0];
      this._buildRoom();
      this.framing?.onRoomChanged();
    }

    if (typeof hello.impact_min === "number" && hello.impact_min > 0) {
      this.impactMin = hello.impact_min;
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
      this.strainField = new PrincipalStrainField(maxVerts, maxTris);
      this.skinWaves = new SkinWaves(maxVerts, { enabled: this.sensesEffective.skinWaves });
      this.skinWaves.setPreset(this.currentPreset);
      this._skinWavePos = new Float32Array(maxVerts * 3);
      this.skinColors = new Float32Array(maxVerts * 3).fill(1.0);
      this.interiorColors = new Float32Array(maxVerts * 3).fill(1.0);
      this.restPosBuf = new Float32Array(maxVerts * 3);

      const sharedPosAttr = new THREE.BufferAttribute(this.surfaceBuffers.weldedPos, 3);
      sharedPosAttr.setUsage(THREE.DynamicDrawUsage);
      const sharedRestAttr = new THREE.BufferAttribute(this.restPosBuf, 3);
      const sharedVAttr = new THREE.BufferAttribute(this.surfaceBuffers.weldedVAttr, 4);
      sharedVAttr.setUsage(THREE.DynamicDrawUsage);
      const skinStrainAttr = new THREE.BufferAttribute(this.surfaceBuffers.vertStrain, 2);
      skinStrainAttr.setUsage(THREE.DynamicDrawUsage);
      const skinWrinkleAttr = new THREE.BufferAttribute(this.strainField.vertexWrinkle, 4);
      skinWrinkleAttr.setUsage(THREE.DynamicDrawUsage);
      const skinPrincipalAttr = new THREE.BufferAttribute(this.strainField.vertexStrain, 4);
      skinPrincipalAttr.setUsage(THREE.DynamicDrawUsage);

      this.skinGeo = new THREE.BufferGeometry();
      this.skinGeo.setAttribute("position", sharedPosAttr);
      const skinNormAttr = new THREE.BufferAttribute(this.surfaceBuffers.skinNormals, 3);
      skinNormAttr.setUsage(THREE.DynamicDrawUsage);
      this.skinGeo.setAttribute("normal", skinNormAttr);
      this.skinGeo.setAttribute("color", new THREE.BufferAttribute(this.skinColors, 3));
      this.skinGeo.setAttribute("aRestPos", sharedRestAttr);
      this.skinGeo.setAttribute("aVAttr", sharedVAttr);
      this.skinGeo.setAttribute("aStrain", skinStrainAttr);
      this.skinGeo.setAttribute("aWrinkle", skinWrinkleAttr);
      this.skinGeo.setAttribute("aPrincipalStrain", skinPrincipalAttr);
      this.skinGeo.setIndex(new THREE.BufferAttribute(this.surfaceBuffers.skinIndices, 1));
      this.skinGeo.setDrawRange(0, 0);
      this.skinGeo.boundingSphere = new THREE.Sphere(new THREE.Vector3(0, 0.5, 0), 3.0);

      // Pre-allocated local slow-mo impact replay buffer (capped at 6144 verts -> ~3.5 MB max)
      const replayVertCap = Math.min(maxVerts, 6144);
      const replayAncCap = Math.max(20, maxBodies * ((hello.anchors || []).length || 10));
      this.replayBuffer = new ImpactReplayBuffer(MAX_REPLAY_FRAMES, replayVertCap, replayAncCap);
      this.poseHold.ensureCapacity(replayAncCap);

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
      const sz = Array.isArray(p.size) ? p.size : [0.06, 0.06, 0.06];
      const rad =
        p.shape === "sphere"
          ? Math.max(0.03, sz[0] || 0.06)
          : p.shape === "capsule"
            ? Math.max(0.04, (sz[0] || 0.03) + (sz[1] || 0.1) * 0.45)
            : Math.max(0.04, Math.hypot(sz[0] || 0.06, sz[2] || sz[0] || 0.06) * 0.78);
      this._propRadii.set(p.id, rad);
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
        this._propRadii.delete(id);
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
    if (this.phongSkinMat) {
      this.phongSkinMat.color.setHex(style.skin);
      this.phongSkinMat.roughness = style.roughness;
      this.phongSkinMat.metalness = style.metalness;
      this.phongSkinMat.clearcoat = style.clearcoat;
      this.phongSkinMat.clearcoatRoughness = style.clearcoatRoughness;
    }
    this.interiorMaterial.color.setHex(style.interior);
    this.skinWaves?.setPreset(presetId);
  }

  /**
   * Update STATUS busy transition shimmer (§1.6).
   * @param {boolean} busy
   */
  setBusyTransition(busy) {
    this.vfx.setBusy(busy);
  }

  /**
   * Route any protocol event to reactive face, impact feel layer, and pooled VFX.
   * @param {any} ev
   */
  handleProtocolEvent(ev, snap = null, state = null) {
    if (!ev) return;
    this.handleFaceEvent(ev);
    const style = PRESET_STYLES[this.currentPreset] || PRESET_STYLES[1];
    let propColorHex;
    if (ev.type === EVENT_TYPE.PROP_SPAWN || ev.type === EVENT_TYPE.PROP_REMOVE || ev.type === EVENT_TYPE.PROP_IMPACT) {
      const pid = ev.type === EVENT_TYPE.PROP_IMPACT ? (ev.a & 0x0fffffff) : ev.a;
      const pm = this.propMeshes.get(pid);
      if (pm) propColorHex = pm.userData.colorHex;
    }

    // Impact feel layer (directional camera spring, trauma shake, hit-stop, contact shadow pulse, vignette, replay capture)
    if (ev.type === EVENT_TYPE.IMPACT || ev.type === EVENT_TYPE.PROP_IMPACT) {
      const isProp = ev.type === EVENT_TYPE.PROP_IMPACT;
      const strength = classifyImpactStrength(ev.magnitude, ev.param, this.impactMin);
      this.cameraFeel.onImpact(ev.vec, strength, this.feelSettings, isProp);
      if (!isProp) {
        if (this.skinWaves && this.sensesEffective.skinWaves) {
          const wavePos = snap?.pos || state?.currSnap?.pos;
          const waveTime = snap?.sim_time ?? state?.currSnap?.sim_time ?? this._lastSimTime;
          if (wavePos && Number.isFinite(waveTime)) {
            this.skinWaves.addImpact(ev, waveTime, wavePos, state?.body || null, state?.piece || null);
          }
        }
        this.hitStop.trigger(
          strength,
          this.isPointerActing,
          this._lastAnyBodyGrabbed,
          this.feelSettings,
          ev.vec,
          ev.body
        );
        this.vignette.trigger(strength, false, this.feelSettings);
        this.roomShock.trigger(ev.pos || this._bodyCenter, strength, style.skin, this.feelSettings);
        const bid = ev.body < this._bodyImpactPulses.length ? ev.body : 0;
        if (strength > this._bodyImpactPulses[bid]) {
          this._bodyImpactPulses[bid] = strength;
        }
        if (this.replayBuffer && strength >= 0.55) {
          this.replayBuffer.markHeavyImpact(strength);
        }
      } else if (strength >= 0.35) {
        this.roomShock.trigger(ev.pos || this._bodyCenter, strength * 0.72, propColorHex ?? 0xfbbf24, this.feelSettings);
        if (strength >= 0.6) {
          this.vignette.trigger(strength * 0.72, false, this.feelSettings);
        }
      }
    } else if (ev.type === EVENT_TYPE.TEAR) {
      this.cameraFeel.onTear(ev.vec, ev.magnitude, this.feelSettings);
      this.hitStop.trigger(0.75, this.isPointerActing, this._lastAnyBodyGrabbed, this.feelSettings, ev.vec, ev.body);
      this.roomShock.trigger(ev.pos || this._bodyCenter, 0.75, style.interior, this.feelSettings);
      this.vignette.trigger(0.85, true, this.feelSettings);
      if (this.replayBuffer) this.replayBuffer.markHeavyImpact(0.8);
    }

    this.vfx.handleEvent(ev, {
      skinHex: style.skin,
      interiorHex: style.interior,
      bodyCenter: this._bodyCenter,
      propColorHex,
      presetId: this.currentPreset,
      feelIntensity: this.feelSettings.intensity,
      reducedMotion: this.feelSettings.reducedMotion,
      impactMin: this.impactMin,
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
    const uT = this.shaderUniforms.uTense;
    const tense = Math.max(this.bodyTense || 0, this.actBrace || 0); // TENSE, or a brace (the same red look)
    uT.value += (tense - uT.value) * (1 - Math.exp(-dt / TENSE_FACE.tauS));
    if (uT.value < 0.002 && !tense) uT.value = 0;
    this.shaderUniforms.uActGlow.value = this.actGlow || 0;
    this.shaderUniforms.uActFlash.value = this.actFlash || 0;

    // 1. Rebuild index buffers, restPos attribute, rest skin areas, and parked-head tracking on topology change
    if (state.topoDirty) {
      this.surfaceBuffers.rebuildIndices(state.tri, state.triMaterial, state.nTris, state.nVerts, state.restPos);
      this.skinGeo.index.needsUpdate = true;
      this.skinGeo.setDrawRange(0, this.surfaceBuffers.skinIndexCount);
      this.interiorGeo.index.needsUpdate = true;
      this.interiorGeo.setDrawRange(0, this.surfaceBuffers.interiorIndexCount);

      if (this.restPosBuf && state.restPos) {
        this.restPosBuf.set(state.restPos.subarray(0, state.nVerts * 3), 0);
        this.skinGeo.attributes.aRestPos.needsUpdate = true;
      }
      if (this.strainField && state.tri && state.restPos) {
        this.strainField.buildFromTopology({
          tri: state.tri,
          restPos: state.restPos,
          weld: state.weld,
          triMaterial: state.triMaterial,
          nVerts: state.nVerts,
          nTris: state.nTris,
        });
      }
      if (this.skinWaves && state.tri) {
        this.skinWaves.setSurface(state.nVerts, state.tri, state.nTris);
      }
      this._recomputeHeadParked(state);

      state.topoDirty = false;
      state.vattrDirty = true;
    }

    // 2. Update preset style & grabbed tracking from primary buddy records
    let anyGrabbed = false;
    let body0Grabbed = false;
    let body0Support = false;
    if (frame.bodies && frame.bodies.length > 0) {
      const p0 = frame.bodies[0].preset;
      if (p0 !== this.currentPreset) {
        this._applyPresetStyle(p0);
      }
      for (let i = 0; i < frame.bodies.length; i++) {
        const b = frame.bodies[i];
        const g = (b.flags & BODY_FLAG.GRABBED) !== 0;
        if (g) anyGrabbed = true;
        if (b.body === 0) {
          body0Grabbed = g;
          body0Support = (b.flags & BODY_FLAG.SUPPORT) !== 0;
        }
      }
    }
    this._lastAnyBodyGrabbed = anyGrabbed;

    // Cancel any active slow-mo impact replay immediately on pointer interaction
    if (this.replayBuffer?.playing && (this.isPointerActing || anyGrabbed)) {
      this.replayBuffer.stopPlayback();
      this._emitFeelState();
    }

    // 3. Update vertex colors & welded aVAttr (frost, soften, glue, damage)
    if (state.vattrDirty) {
      this.surfaceBuffers.updateWeldedVertexAttrs(state.vattr, state.weld, state.nVerts);
      this.skinGeo.attributes.aVAttr.needsUpdate = true;
      this._updateVertexColors(state);
      state.vattrDirty = false;
    }

    // 4. Weld positions, smooth normals, honest strain, AND face anchors atomically together
    //    so during a peak-squash hold the face stays mathematically glued to the held head.
    let drawPos = frame.pos;
    let drawAnchors = frame.anchors;
    let drawNAnchors = frame.nAnchors;
    let replayActive = false;
    let tSim = state.currSnap ? state.currSnap.sim_time : this._lastSimTime;
    if (state.prevSnap && state.currSnap) {
      const a = frame.alpha ?? 1.0;
      tSim = state.prevSnap.sim_time + a * (state.currSnap.sim_time - state.prevSnap.sim_time);
    }
    this._lastSimTime = tSim;

    if (this.replayBuffer?.playing) {
      const rp = this.replayBuffer.samplePlayback(dt, state.topoEpoch, state.nVerts);
      if (rp) {
        drawPos = rp.pos;
        drawAnchors = rp.anchors;
        drawNAnchors = rp.nAnchors;
        if (Number.isFinite(rp.simTime)) tSim = rp.simTime;
        replayActive = true;
      } else {
        this._emitFeelState();
      }
    } else if (this.replayBuffer) {
      this.replayBuffer.record(frame.pos, state.nVerts, frame.anchors, frame.nAnchors, state.topoEpoch, tSim);
      if (this.replayBuffer.hasClip !== this._lastHasReplayClip) {
        this._lastHasReplayClip = this.replayBuffer.hasClip;
        this._emitFeelState();
      }
    }

    let incomingSpan = null;
    if (!replayActive && this.hitStop.isSeekingPeak()) {
      incomingSpan = computeBodySpanAlongNormal(
        drawPos,
        state.body,
        state.piece,
        state.nVerts,
        this.hitStop.impactBody,
        this.hitStop.impactNormal
      );
    }

    // The Far Field in flight (``noMeshHold``, set by the Range): no hold of his mesh. The solver's
    // frame moves on at his speed, so a held mesh falls behind his gear and then jumps.
    const wantsHold =
      !replayActive &&
      this.hitStop.step(
        dt * 1000,
        this.isPointerActing,
        anyGrabbed,
        Boolean(frame.discontinuity),
        frame.alpha ?? 1.0,
        incomingSpan,
        frame.frame ?? null
      ) &&
      !this.noMeshHold;
    const pose = this.poseHold.resolve(wantsHold, drawAnchors, drawNAnchors, frame.frame ?? -1);
    const holdMesh = pose.holdActive;
    drawAnchors = pose.anchors;
    drawNAnchors = pose.nAnchors;
    this._lastHoldActive = holdMesh;
    this._lastDrawnAnchors = drawAnchors;
    this._lastDrawnNAnchors = drawNAnchors;
    this._lastDrawnMeshFrame = pose.meshSnapshotFrame;
    this._lastDrawnAnchorFrame = pose.anchorSnapshotFrame;

    if (frame.discontinuity && this.skinWaves) {
      this.skinWaves.clear();
      this.shaderUniforms.uWaveCount.value = 0;
    }

    if (pose.updateMesh) {
      // Decide whether Paper 17 GPU Phong fine skin renders intact single-body Boop this frame,
      // falling back seamlessly to the live coarse skin on tears (`TOPO_DIFF` / `n_pieces > 1`)
      // or multi-body scenes (`n_bodies > 1`).
      const b0Rec = frame.bodies && frame.bodies.length > 0 ? frame.bodies[0] : null;
      const bodyCount = frame.bodies ? frame.bodies.length : 1;
      let usePhong = false;
      if (!this.sensesEffective.phongSkin) {
        this._phongFallbackReason = "off";
      } else if (!this.phongReady || !this.phongDeformer || !this.phongSkinMesh) {
        this._phongFallbackReason = "loading";
      } else if (bodyCount > 1) {
        this._phongFallbackReason = "multi_body";
      } else if (
        state.nVerts !== this.phongDeformer.nSurf ||
        this.surfaceBuffers.interiorIndexCount > 0 ||
        (b0Rec && ((b0Rec.n_pieces || 1) > 1 || (b0Rec.flags & BODY_FLAG.TORN) !== 0))
      ) {
        this._phongFallbackReason = "torn_topology";
      } else {
        usePhong = true;
        this._phongFallbackReason = "active";
      }

      let meshPos = drawPos;
      // Paper 01 impact skin waves:
      // - When Phong fine skin is active, evaluate SKIN_WAVES_GLSL directly on the 48k fine skin
      //   in the GPU vertex shader with a sharper 1.2 cm regularisation radius (Card 17 twist!).
      // - Otherwise: CPU form (exact affine complement) for 1..4 active waves; GPU shader > 4 waves.
      if (this.sensesEffective.skinWaves && this.skinWaves) {
        const sw = this.skinWaves;
        let liveWaves = 0;
        for (let w = 0; w < sw.maxWaves; w++) {
          if (!sw.active[w]) continue;
          const wt = tSim - sw.t0[w];
          if (wt > sw.opts.maxLife || sw.beta * wt > sw.dMax[w] + sw.opts.cullK * sw.eps[w]) {
            sw.active[w] = 0;
            continue;
          }
          if (wt > 0) liveWaves++;
        }
        if (liveWaves > 4 || (usePhong && liveWaves > 0)) {
          // GPU shader path (Phong fine-skin resolution OR > 4 simultaneous waves)
          const t0 = performance.now();
          let outIdx = 0;
          const uC = this.shaderUniforms.uWaveC.value;
          const uF = this.shaderUniforms.uWaveF.value;
          const epsScale = usePhong ? 0.48 : 1.0; // 2.5 cm -> 1.2 cm sharper front on 48k fine skin!
          for (let w = 0; w < sw.maxWaves && outIdx < SKIN_WAVES_GLSL_MAX; w++) {
            if (!sw.active[w]) continue;
            uC[outIdx].set(sw.cx[3 * w], sw.cx[3 * w + 1], sw.cx[3 * w + 2], sw.t0[w]);
            uF[outIdx].set(sw.fx[3 * w], sw.fx[3 * w + 1], sw.fx[3 * w + 2], Math.max(0.01, sw.eps[w] * epsScale));
            outIdx++;
          }
          this.shaderUniforms.uWaveSpeed.value.set(sw.alpha, sw.beta);
          this.shaderUniforms.uWaveTime.value = tSim;
          this.shaderUniforms.uWaveCount.value = outIdx;
          this.shaderUniforms.uWaveBound.value.set(sw.opts.maxDisp, sw.opts.maxInward);
          sw.stats.active = outIdx;
          this._skinWaveMode = usePhong ? "phong_shader" : "shader";
          this._lastSkinWaveMs = performance.now() - t0;
        } else if (liveWaves > 0) {
          // CPU path (1..4 active waves, ~0.16 ms for 1 wave, includes affine complementary projection)
          this.shaderUniforms.uWaveCount.value = 0;
          const t0 = performance.now();
          const d = sw.update(tSim, this.surfaceBuffers.skinNormals);
          if (sw.stats.evaluated > 0 && this._skinWavePos) {
            const out = this._skinWavePos;
            const n3 = state.nVerts * 3;
            for (let k = 0; k < n3; k++) out[k] = drawPos[k] + d[k];
            meshPos = out;
          }
          this._skinWaveMode = "cpu";
          this._lastSkinWaveMs = performance.now() - t0;
        } else {
          this.shaderUniforms.uWaveCount.value = 0;
          sw.stats.active = 0;
          sw.stats.evaluated = 0;
          this._skinWaveMode = "idle";
          this._lastSkinWaveMs = 0;
        }
      } else {
        this.shaderUniforms.uWaveCount.value = 0;
        this._skinWaveMode = "off";
        this._lastSkinWaveMs = 0;
      }

      this.surfaceBuffers.updatePositionsAndNormals(
        meshPos,
        state.weld,
        state.nVerts,
        dt,
        Boolean(frame.discontinuity)
      );
      this.skinGeo.attributes.position.needsUpdate = true;
      this.skinGeo.attributes.normal.needsUpdate = true;
      if (this.skinGeo.attributes.aStrain) {
        this.skinGeo.attributes.aStrain.needsUpdate = true;
      }
      // C10 collision-safe principal-strain micro-wrinkles (~0.145 ms/frame)
      if (this.sensesEffective.strainWrinkles && this.strainField) {
        const rig0 = this.faceRigByBodyId.get(0) || this.faceRigs[0];
        const flinchLvl = rig0 ? Math.max(rig0.controller.impactPulse, rig0.controller.anticipationLevel) : 0;
        const tW0 = performance.now();
        this.strainField.update(drawPos, state.vattr, flinchLvl);
        this._lastWrinkleMs = performance.now() - tW0;
        this.skinGeo.attributes.aWrinkle.needsUpdate = true;
        this.skinGeo.attributes.aPrincipalStrain.needsUpdate = true;
      }
      if (this.surfaceBuffers.interiorIndexCount > 0) {
        this.interiorGeo.attributes.normal.needsUpdate = true;
      }

      // Paper 17 GPU Phong fine-skin texture update (~0.4 ms CPU, 196 KB upload)
      if (usePhong && this.phongDeformer && this.phongSkinMesh) {
        const tP0 = performance.now();
        this.phongDeformer.updateFromSurfacePositions(this.surfaceBuffers.weldedPos, {
          vattr: this.surfaceBuffers.weldedVAttr,
          strain: this.surfaceBuffers.vertStrain,
          wrinkle: this.sensesEffective.strainWrinkles && this.strainField ? this.strainField.vertexWrinkle : null,
        });
        this._lastPhongCpuMs = performance.now() - tP0;
        this.phongPosTex.needsUpdate = true;
        this.phongGradTex.needsUpdate = true;
        this.phongVAttrTex.needsUpdate = true;
        this.phongSkinMesh.visible = true;
        if (this.skinMesh) this.skinMesh.visible = false;
        this.phongActive = true;
      } else {
        this._lastPhongCpuMs = 0;
        if (this.phongSkinMesh) this.phongSkinMesh.visible = false;
        if (this.skinMesh) this.skinMesh.visible = true;
        this.phongActive = false;
      }
    }

    // Compute per-body bounding stats & derived COM velocity (zero allocation)
    const bodyBounds = this.surfaceBuffers.computeBodyBounds(state.body, state.piece, state.nVerts);
    const b0 = bodyBounds[0];
    if (b0 && b0.count > 0) {
      this._comPos[0] = b0.comX;
      this._comPos[1] = b0.comY;
      this._comPos[2] = b0.comZ;
      if (frame.discontinuity || !this._hasComPos) {
        this._prevComPos[0] = b0.comX;
        this._prevComPos[1] = b0.comY;
        this._prevComPos[2] = b0.comZ;
        this._comVel[0] = 0;
        this._comVel[1] = 0;
        this._comVel[2] = 0;
        this._hasComPos = true;
        this.derivedComSpeed = 0;
      } else if (!holdMesh && dt > 1e-4) {
        const vx = (b0.comX - this._prevComPos[0]) / dt;
        const vy = (b0.comY - this._prevComPos[1]) / dt;
        const vz = (b0.comZ - this._prevComPos[2]) / dt;
        // Clamp against teleports while keeping crisp throw response
        const rawSpd = Math.hypot(vx, vy, vz);
        if (rawSpd < 22.0) {
          const velAlpha = 1.0 - Math.exp(-dt / 0.032);
          this._comVel[0] += (vx - this._comVel[0]) * velAlpha;
          this._comVel[1] += (vy - this._comVel[1]) * velAlpha;
          this._comVel[2] += (vz - this._comVel[2]) * velAlpha;
        }
        this._prevComPos[0] = b0.comX;
        this._prevComPos[1] = b0.comY;
        this._prevComPos[2] = b0.comZ;
        this.derivedComSpeed = Math.hypot(this._comVel[0], this._comVel[1], this._comVel[2]);
      }
    }

    // Decay brief landing contact-shadow occlusion pulses
    const pulseDecay = Math.exp(-dt / 0.22);
    for (let i = 0; i < this._bodyImpactPulses.length; i++) {
      this._bodyImpactPulses[i] *= pulseDecay;
      if (this._bodyImpactPulses[i] < 0.01) this._bodyImpactPulses[i] = 0;
    }

    // Predict imminent room-plane impact for Boop's pre-impact anticipation face
    computeImpactAnticipation(
      this._comPos,
      this._comVel,
      this.roomMin,
      this.roomMax,
      body0Grabbed || this.isPointerActing,
      body0Support,
      b0 ? Math.max(0.11, b0.radiusXZ * 0.85) : 0.14,
      this._anticipationOut
    );

    // Estimate primary buddy center & head position from head anchor (zero allocation)
    if (drawNAnchors >= 1) {
      this._headPos[0] = drawAnchors[0];
      this._headPos[1] = drawAnchors[1];
      this._headPos[2] = drawAnchors[2];
      this._bodyCenter[0] = drawAnchors[0];
      this._bodyCenter[1] = Math.max(0.14, drawAnchors[1] - 0.11);
      this._bodyCenter[2] = drawAnchors[2];
    }

    // 5. Update anchor-driven face rig(s) (hides if head anchors' piece is parked)
    this._updateFaces(state, frame, drawAnchors, drawNAnchors);

    // 6. Step directional camera spring, throw lead-follow, room shock resonance, and vignette pulse
    if (frame.discontinuity) {
      this.vignette.reset();
      this.roomShock.reset();
    } else {
      this.vignette.step(dt, this.feelSettings);
      this.roomShock.step(dt, this.feelSettings);
    }
    // Sync room shock shader uniforms, dynamic bounce PointLight, and ceiling softbox rattle
    const rs = this.roomShock;
    this.shaderUniforms.uImpactPos.value.set(rs.pos[0], rs.pos[1], rs.pos[2]);
    this.shaderUniforms.uImpactAge.value = rs.age;
    this.shaderUniforms.uImpactDur.value = rs.duration;
    this.shaderUniforms.uImpactStrength.value = rs.strength;
    this.shaderUniforms.uImpactColor.value.setRGB(rs.color[0], rs.color[1], rs.color[2]);
    if (this.impactLight) {
      // Position behind/below contact so bounce light rims the silhouette & lights the floor/wall without bleaching Boop's front
      this.impactLight.position.set(rs.pos[0], Math.max(0.05, rs.pos[1] + 0.06), rs.pos[2] - 0.16);
      this.impactLight.color.setRGB(
        0.52 + 0.48 * rs.color[0],
        0.48 + 0.44 * rs.color[1],
        0.44 + 0.40 * rs.color[2]
      );
      this.impactLight.intensity = rs.lightIntensity;
    }
    if (this.ceilingPanelMat) {
      if (rs.ceilingFlicker > 0.01) {
        const dip = 1.0 - rs.ceilingFlicker * 0.24 * (0.5 + 0.5 * Math.sin(this.shaderUniforms.uTime.value * 75.0));
        this.ceilingPanelMat.color.setRGB(dip, dip * 0.98, dip * 0.95);
      } else if (this.ceilingPanelMat.color.r < 0.999) {
        this.ceilingPanelMat.color.setRGB(1, 1, 1);
      }
    }

    this.cameraFeel.step(
      dt,
      this._comPos,
      this._comVel,
      anyGrabbed,
      this.isPointerActing,
      this.feelSettings
    );
    this._applyCamera();

    // 7. Update props (distinct styled materials, pop-in, held highlight)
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

    // 8. Update animated snapshot markers (pin, grab, anchor, fan, vortex, ray hit)
    this.markerRig.update(frame.markers, dt, this.activeToolId, this.roomMin, this.roomMax);

    // 9. Animate local cursor gizmo continuously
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

    // 10. Update pooled VFX (particles, shockwaves, heal/busy, blade trail, decals, contact shadows, speed trail, starbursts, dizzy stars)
    const style = PRESET_STYLES[this.currentPreset] || PRESET_STYLES[1];
    const rig0 = this.faceRigByBodyId.get(0) || this.faceRigs[0];
    const dazedStr = rig0 && rig0.group.visible ? Math.max(rig0.controller.out.spiralMix, rig0.controller.dazedPulse) : 0;
    const fCtx = this._feelVfxCtx;
    this._drawnBounds(bodyBounds[0]); // after the centre's speed: a render transform is not motion
    fCtx.bodyBounds = bodyBounds;
    fCtx.props = frame.props;
    fCtx.dazedStrength = dazedStr;
    fCtx.skinHex = style.skin;
    fCtx.intensity = this.feelSettings.intensity;
    fCtx.reducedMotion = this.feelSettings.reducedMotion;
    fCtx.discontinuity = Boolean(frame.discontinuity);

    this.vfx.update(
      dt,
      frame.gravity,
      this.roomMin,
      this.roomMax,
      this._bodyCenter,
      this.camera,
      this.skinMaterial,
      fCtx
    );

    // 11. Edge arrow and "Find Boop" (no camera motion); not while the Range moves the camera
    if (!this.cameraOverride) this.framing?.update(state);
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

  _updateFaces(state, frame, anchorsOverride = null, nAnchorsOverride = null) {
    const anchors = anchorsOverride || frame.anchors;
    const nAnchors = nAnchorsOverride ?? frame.nAnchors;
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
    const ant = this._anticipationOut;

    this.faceRigByBodyId.clear();
    let rigIdx = 0;
    for (let i = 0; i < bodiesMeta.length; i++) {
      const bm = bodiesMeta[i];
      if (bm.kind !== "buddy" || rigIdx >= this.faceRigs.length) continue;
      const rig = this.faceRigs[rigIdx++];
      this.faceRigByBodyId.set(bm.id, rig);

      const base = bm.anchor_first || 0;
      const headParked = Boolean(this.headParkedByBodyId.get(bm.id));
      if (headParked || base + anchorCount > nAnchors || anchorCount < 10) {
        rig.group.visible = false;
        continue;
      }
      // Also guard against NaN anchors
      const a0x = anchors[base * 3];
      if (!Number.isFinite(a0x)) {
        rig.group.visible = false;
        continue;
      }
      rig.group.visible = true;

      const bSnap = bodySnapMap.get(bm.id) || null;
      const presetId = bSnap ? bSnap.preset : this.currentPreset;
      const style = PRESET_STYLES[presetId] || PRESET_STYLES[1];
      rig.setSkinColor(style.skin);
      rig.setFeelIntensity(this.feelSettings.intensity);
      if (bm.id === 0) {
        // The Range's pull braces his face like a coming hit (bodyBrace: {level, nx, ny}, render only)
        const br = this.bodyBrace;
        if (br && br.level > ant.level) rig.setAnticipation(br.level, br.nx, br.ny, 0);
        else rig.setAnticipation(ant.level, ant.nx, ant.ny, ant.nz);
        rig.applyMindOutput(this._pendingMindOut);
        rig.setTense(Math.max(this.bodyTense || 0, this.actBrace || 0)); // TENSE or a brace on his face (0..1, render only)
      } else {
        rig.setAnticipation(0, 0, 1, 0);
        rig.applyMindOutput(null);
        rig.setTense(0);
      }

      rig.update(dt, anchors, base, bSnap, discontinuity, rayOrigin, rayDir);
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
    this.isPointerActing = Boolean(acting);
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
    // The Range's cameras (client/src/range_mode.js) place the camera themselves.
    if (this.cameraOverride && this.cameraOverride.apply(this.camera)) {
      this.camera.updateMatrixWorld();
      return;
    }
    const off = this.cameraFeel ? this.cameraFeel.offset : null;
    const toff = this.cameraFeel ? this.cameraFeel.targetOffset : null;
    // The side scroll of a larger room: a pure shift of the whole view (no turn, no zoom).
    const sx = this.scrollX || 0;
    const sy = this.scrollY || 0;
    if (off && toff) {
      this.camera.position.set(
        this.camPos.x + off[0] + sx,
        this.camPos.y + off[1] + sy,
        this.camPos.z + off[2]
      );
      _vLook.set(
        this.camTarget.x + toff[0] + off[0] * 0.35 + sx,
        this.camTarget.y + toff[1] + off[1] * 0.35 + sy,
        this.camTarget.z + toff[2] + off[2] * 0.35
      );
      this.camera.lookAt(_vLook);
      if (Math.abs(this.cameraFeel.shakePitch) > 1e-5) {
        this.camera.rotateX(this.cameraFeel.shakePitch);
      }
      if (Math.abs(this.cameraFeel.shakeYaw) > 1e-5) {
        this.camera.rotateY(this.cameraFeel.shakeYaw);
      }
      const totalRoll = this.cameraFeel.rollDelta + this.cameraFeel.shakeRoll;
      if (Math.abs(totalRoll) > 1e-4) {
        this.camera.rotateZ(totalRoll);
      }
      const nextFov = this.baseFov + this.cameraFeel.fovDelta;
      if (Math.abs(nextFov - this.camera.fov) > 0.005) {
        this.camera.fov = nextFov;
        this.camera.updateProjectionMatrix();
      }
    } else {
      this.camera.position.set(this.camPos.x + sx, this.camPos.y + sy, this.camPos.z);
      _vLook.set(this.camTarget.x + sx, this.camTarget.y + sy, this.camTarget.z);
      this.camera.lookAt(_vLook);
    }
    this.camera.updateMatrixWorld();
  }

  /** The point the view looks at, in the world (with the side scroll). */
  viewTarget() {
    return [this.camTarget.x + (this.scrollX || 0), this.camTarget.y + (this.scrollY || 0), this.camTarget.z];
  }

  /**
   * Shift the view over a larger live room (client/src/side_scroll_logic.js eases it).
   * @param {number} x
   * @param {number} y
   */
  setScroll(x, y) {
    const nx = Number.isFinite(x) ? x : 0;
    const ny = Number.isFinite(y) ? y : 0;
    if (nx === this.scrollX && ny === this.scrollY) return;
    this.scrollX = nx;
    this.scrollY = ny;
    this._applyCamera();
    // The shadow box moves in steps (no shimmer of the shadow edges while the view glides).
    const ax = Math.round(nx / LIGHT_STEP_M) * LIGHT_STEP_M;
    const ay = Math.round(ny / LIGHT_STEP_M) * LIGHT_STEP_M;
    if (ax !== this._lightAnchor[0] || ay !== this._lightAnchor[1]) {
      this._lightAnchor = [ax, ay];
      this._fitLightsToRoom();
    }
  }

  /**
   * The live room box of the room builder (SCENE.room). The view window and the camera fit
   * stay as they are: the view scrolls over the larger room.
   * @param {number[]} min
   * @param {number[]} max
   * @returns {boolean} true if the room changed
   */
  setLiveRoom(min, max) {
    if (!Array.isArray(min) || !Array.isArray(max) || min.length < 3 || max.length < 3) return false;
    const same = (a, b) => a.every((v, i) => Math.abs(v - b[i]) < 1e-6);
    if (same(min.slice(0, 3), this.roomMin) && same(max.slice(0, 3), this.roomMax)) return false;
    this.roomMin = min.slice(0, 3);
    this.roomMax = max.slice(0, 3);
    this._buildRoom();
    return true;
  }

  orbitBy(deltaX, deltaY) {
    this.framing?.noteUserCamera();
    this.camSpherical.theta -= deltaX * 0.0065;
    this.camSpherical.phi = Math.max(
      0.18,
      Math.min(Math.PI * 0.48, this.camSpherical.phi - deltaY * 0.0065)
    );
    this._applyCamera();
  }

  panBy(deltaX, deltaY) {
    this.framing?.noteUserCamera();
    const speed = this.camSpherical.radius * 0.0012;
    const right = _vR.setFromMatrixColumn(this.camera.matrixWorld, 0);
    const up = _vU.setFromMatrixColumn(this.camera.matrixWorld, 1);
    this.camTarget.addScaledVector(right, -deltaX * speed);
    this.camTarget.addScaledVector(up, deltaY * speed);
    this.camTarget.x = Math.max(
      this.viewMin[0] * 0.7,
      Math.min(this.viewMax[0] * 0.7, this.camTarget.x)
    );
    this.camTarget.y = Math.max(0.05, Math.min(this.viewMax[1] - 0.15, this.camTarget.y));
    this.camTarget.z = Math.max(
      this.viewMin[2] * 0.7,
      Math.min(this.viewMax[2] * 0.7, this.camTarget.z)
    );
    this._applyCamera();
  }

  zoomBy(delta) {
    this.framing?.noteUserCamera();
    this.camSpherical.radius = Math.max(
      0.42,
      Math.min(this._zoomMax, this.camSpherical.radius * (1 + delta * 0.0012))
    );
    this._applyCamera();
  }

  /**
   * "default" (or an unknown name) is the still view fitted to the room
   * (client/src/view_framing.js). The other presets are fixed close views.
   */
  setCameraPreset(name) {
    if ((name === "default" || !CAMERA_PRESETS[name]) && this.framing) {
      this.framing.resetToFit("preset");
      return;
    }
    const preset = CAMERA_PRESETS[name] || CAMERA_PRESETS.default;
    this.setCamera(preset.pos, preset.target);
  }

  /** A fixed pose (presets, tests): leaves the room fit, lens of 40 degrees. */
  setCamera(pos, target) {
    this.framing?.setManual();
    this._useLens(40, null, 0.03, 20.0, 2.35);
    this._setPose(pos, target);
  }

  /** The fitted still view (client/src/camera_fit.js), in one cut. */
  applyFittedCamera(fit) {
    this._useLens(
      fit.fovDeg,
      [fit.width, fit.height, fit.viewOffset[0] * fit.width, fit.viewOffset[1] * fit.height],
      fit.near,
      fit.far,
      Math.max(2.35, fit.radius * 1.6)
    );
    this._setPose(fit.pos, fit.target);
  }

  /** Fallback if no fit exists (an empty safe area): the old default pose. */
  applyLegacyDefaultCamera() {
    this._useLens(40, null, 0.03, 20.0, 2.35);
    this._setPose(CAMERA_PRESETS.default.pos, CAMERA_PRESETS.default.target);
  }

  /**
   * @param {number} fovDeg
   * @param {null | number[]} view [fullWidth, fullHeight, offsetX, offsetY] in CSS px (lens shift)
   */
  _useLens(fovDeg, view, near, far, zoomMax) {
    this.baseFov = fovDeg;
    this.camera.fov = fovDeg;
    this.camera.near = near;
    this.camera.far = far;
    if (view) {
      // setViewOffset also sets the aspect to fullWidth / fullHeight (= the viewport).
      this.camera.setViewOffset(view[0], view[1], view[2], view[3], view[0], view[1]);
    } else {
      this.camera.clearViewOffset();
    }
    this.camera.updateProjectionMatrix();
    this._zoomMax = zoomMax;
  }

  _setPose(pos, target) {
    this.camPos.set(pos[0], pos[1], pos[2]);
    this.camTarget.set(target[0], target[1], target[2]);
    this.cameraFeel.reset();
    this._syncSphericalFromPos();
    this._applyCamera();
  }

  getCameraBasis() {
    _vA.set(1, 0, 0).applyQuaternion(this.camera.quaternion).normalize();
    _vF.set(0, 1, 0).applyQuaternion(this.camera.quaternion).normalize();
    return {
      right: [_vA.x, _vA.y, _vA.z],
      up: [_vF.x, _vF.y, _vF.z],
    };
  }

  /**
   * Show or hide a live 3D prop preview in hand during slingshot aiming (ball=0, crate=1, bowling=2).
   * @param {number} kind
   * @param {number[] | null} pos
   * @param {boolean} visible
   * @param {number} [size] the player's prop size (1: the prop of before)
   */
  setThrowPreview(kind, pos, visible, size = 1) {
    for (const [k, m] of this._throwPreviewMeshes) {
      if (!visible || k !== kind) m.visible = false;
    }
    if (!visible || !pos) return;
    let mesh = this._throwPreviewMeshes.get(kind);
    if (!mesh) {
      const specs = {
        0: { kind: 0, shape: "sphere", size: [0.065, 0.065, 0.065] },
        1: { kind: 1, shape: "box", size: [0.085, 0.085, 0.085] },
        2: { kind: 2, shape: "sphere", size: [0.095, 0.095, 0.095] },
      };
      const spec = specs[kind] || specs[0];
      mesh = createStyledPropMesh(spec);
      mesh.renderOrder = 5;
      this.propGroup.add(mesh);
      this._throwPreviewMeshes.set(kind, mesh);
    }
    mesh.position.set(pos[0], pos[1], pos[2]);
    // The player's prop size (the real radius on the server is the size of size 1 times this)
    mesh.scale.setScalar(Number.isFinite(size) && size > 0 ? size : 1);
    mesh.visible = true;
  }

  /**
   * Visible 3D boxing-glove / strike fist shown at the pointer while using Slap (tool 1).
   * Orbits/orients along swipe velocity so the strike direction and body are unmistakable.
   * @param {number[] | null} pos
   * @param {number[] | null} vel
   * @param {boolean} visible
   */
  setStrikePreview(pos, vel, visible) {
    if (!visible || !pos) {
      if (this._strikeMesh) this._strikeMesh.visible = false;
      return;
    }
    if (!this._strikeMesh) {
      const grp = new THREE.Group();
      const gloveMat = new THREE.MeshStandardMaterial({
        color: 0xf97316,
        roughness: 0.34,
        metalness: 0.08,
      });
      const cuffMat = new THREE.MeshStandardMaterial({
        color: 0xf8fafc,
        roughness: 0.48,
        metalness: 0.05,
      });
      const fist = new THREE.Mesh(new THREE.SphereGeometry(0.055, 20, 14), gloveMat);
      fist.scale.set(1.18, 0.95, 0.95);
      fist.position.set(0.02, 0, 0);
      grp.add(fist);
      const thumb = new THREE.Mesh(new THREE.SphereGeometry(0.026, 12, 10), gloveMat);
      thumb.position.set(0.015, 0.042, 0.028);
      grp.add(thumb);
      const cuff = new THREE.Mesh(new THREE.CylinderGeometry(0.036, 0.04, 0.045, 16), cuffMat);
      cuff.rotation.z = Math.PI * 0.5;
      cuff.position.set(-0.042, 0, 0);
      grp.add(cuff);
      grp.renderOrder = 6;
      this.propGroup.add(grp);
      this._strikeMesh = grp;
    }
    this._strikeMesh.position.set(pos[0], pos[1], pos[2]);
    const vx = vel?.[0] || 0;
    const vy = vel?.[1] || 0;
    const spd = Math.hypot(vx, vy);
    if (spd > 0.15) {
      this._strikeMesh.rotation.set(0, 0, Math.atan2(vy, vx));
    }
    const sc = 1.0 + Math.min(0.28, spd * 0.035);
    this._strikeMesh.scale.setScalar(sc);
    this._strikeMesh.visible = true;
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

  /** A render-only shift of Boop's body and faces. */
  setBodyRenderOffset(dx = 0, dy = 0) {
    this.setBodyRenderMatrix(dx || dy ? new THREE.Matrix4().makeTranslation(dx, dy, 0) : null);
  }

  /**
   * A render-only transform of Boop's body, faces and contact shadow (the Range: the hop into the
   * launcher, the seat and its squash), or null for none. The physics never sees it.
   * @param {THREE.Matrix4|null} m
   */
  setBodyRenderMatrix(m = null) {
    if (m) this._bodyRenderMatrix = (this._bodyRenderMatrix || new THREE.Matrix4()).copy(m);
    else this._bodyRenderMatrix = null;
    for (const o of [this.skinMesh, this.interiorMesh, this.phongSkinMesh, this.faceGroup]) {
      if (!o) continue;
      if (m) {
        o.matrixAutoUpdate = false;
        o.matrix.copy(m);
      } else {
        o.matrixAutoUpdate = true;
        o.position.set(0, 0, 0);
        o.quaternion.identity();
        o.scale.set(1, 1, 1);
        o.updateMatrix();
      }
      o.matrixWorldNeedsUpdate = true;
    }
  }

  /** Body 0's bounds as drawn (the render transform on its box and centre), for its contact shadow. */
  _drawnBounds(bb) {
    const m = this._bodyRenderMatrix;
    if (!m || !bb || bb.count <= 0) return;
    const e = m.elements;
    const tx = (x, y, z) => e[0] * x + e[4] * y + e[8] * z + e[12];
    const ty = (x, y, z) => e[1] * x + e[5] * y + e[9] * z + e[13];
    const tz = (x, y, z) => e[2] * x + e[6] * y + e[10] * z + e[14];
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity, z0 = Infinity, z1 = -Infinity;
    for (const x of [bb.minX, bb.maxX]) {
      for (const y of [bb.minY, bb.maxY]) {
        for (const z of [bb.minZ, bb.maxZ]) {
          const X = tx(x, y, z);
          const Y = ty(x, y, z);
          const Z = tz(x, y, z);
          if (X < x0) x0 = X;
          if (X > x1) x1 = X;
          if (Y < y0) y0 = Y;
          if (Y > y1) y1 = Y;
          if (Z < z0) z0 = Z;
          if (Z > z1) z1 = Z;
        }
      }
    }
    const cx = tx(bb.comX, bb.comY, bb.comZ);
    const cy = ty(bb.comX, bb.comY, bb.comZ);
    const cz = tz(bb.comX, bb.comY, bb.comZ);
    bb.minX = x0;
    bb.maxX = x1;
    bb.minY = y0;
    bb.maxY = y1;
    bb.minZ = z0;
    bb.maxZ = z1;
    bb.comX = cx;
    bb.comY = cy;
    bb.comZ = cz;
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
    // A resize is not play: fit the still view to the new viewport.
    this.framing?.onResize();
  }

  render() {
    // When the look comes on (the Range opens), its new shader programs build on the GPU's own
    // threads first (shader_warm.js): the screen keeps the last frame, and the page does not stop.
    if (this._warming && this.renderHook === this._warmHook) return;
    this._warming = null;
    if (this.renderHook !== this._warmHook) {
      const hook = (this._warmHook = this.renderHook);
      const wait = hook ? warmFrame(this.renderer, () => hook(this.renderer, this.scene, this.camera)) : null;
      if (wait) {
        const w = (this._warming = wait.then(() => {
          if (this._warming === w) this._warming = null;
        }));
        return;
      }
    }
    // The Range's look draws the frame through its grade while the Range shows (range_look/index.js)
    if (this.renderHook) this.renderHook(this.renderer, this.scene, this.camera);
    else this.renderer.render(this.scene, this.camera);
    const calls = this.renderer.info.render.calls;
    this._lastDrawCalls = calls;
    if (calls > this._peakDrawCalls) {
      this._peakDrawCalls = calls;
    }
  }
}
