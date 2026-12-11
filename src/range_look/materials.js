/**
 * The Range's look: one material family for everything that the look draws.
 *
 * - ``lookPatch``: one shader patch for a three.js material. It gives the wrapped sun light of the
 *   style guide, the horizon haze by the distance behind the lane (the play plane stays crisp at
 *   every camera distance), a luminance texture that picks between the three tones of a palette
 *   triad (shade, base, lit), and a box projection of that texture in metres, so that every piece
 *   has the same texel size and no stretched picture.
 * - ``lumTexture``: the luminance and height pictures of the physical materials, painted in code
 *   with broad strokes (no photo textures and no outside pictures).
 * - ``roundedBox``: a box with real bevels that catch the light (no raw box on a rig).
 *
 * The uniforms in ``LOOK_U`` are shared by every patched material: the stage sets them once.
 */

import * as THREE from "../../vendor/three/three.module.min.js";
import { MATERIALS } from "./palette.js";

export const LOOK_U = {
  uLookWrap: { value: 0.3 },
  uLookHazeCol: { value: new THREE.Color(0xd3e5ee) },
  uLookHazeK: { value: 0.0105 },
  uLookHazeMax: { value: 0.9 },
  uLookHazeStart: { value: 6.0 },
  // How much colour the far world gives up (0 none): Boop and the lane keep all of theirs
  uLookQuiet: { value: 0.3 },
  uLookSunDir: { value: new THREE.Vector3(-0.57, 0.67, 0.48) },
  uLookSunCol: { value: new THREE.Color(0xfff1d6) },
  uLookSkyCol: { value: new THREE.Color(0xb9d6ff) },
  uLookTime: { value: 0 },
  // The great hit: a ring of air from the break (world x, y, z, radius) and its strength
  uLookShock: { value: new THREE.Vector4(0, 0, 0, 0) },
  uLookShockAmp: { value: 0 },
  // Boop's place (world), for the ground cover that he presses flat
  uLookBoop: { value: new THREE.Vector3(0, 0, 0) },
  uLookCamX: { value: 0 },
  uLookCloud: { value: 1 },
};

// The wrapped sun: on the diffuse term only. The gloss keeps the true angle: with a wrapped angle
// it has no bound at an edge on the shade side (round 1 showed white lines and a false glow there).
const WRAP_FROM = "float dotNL = saturate( dot( geometryNormal, directLight.direction ) );";
const WRAP_TO = "float dotNL = saturate( ( dot( geometryNormal, directLight.direction ) + uLookWrap ) / ( 1.0 + uLookWrap ) );";
const DIFFUSE_FROM = "reflectedLight.directDiffuse += irradiance * BRDF_Lambert( material.diffuseColor );";
const DIFFUSE_TO =
  "reflectedLight.directDiffuse += ( saturate( ( dot( geometryNormal, directLight.direction ) + uLookWrap ) / ( 1.0 + uLookWrap ) ) * directLight.color ) * BRDF_Lambert( material.diffuseColor );";
const IBL_FROM = "iblIrradiance += getIBLIrradiance( geometryNormal );";

const _chunks = new Map();
/** A shader chunk of three.js with one line changed (cached). A chunk without the line stays as it is. */
function chunk(name, from, to) {
  const key = `${name}|${from}`;
  if (!_chunks.has(key)) {
    const src = THREE.ShaderChunk[name] || "";
    if (!src.includes(from)) console.warn(`range look: the shader chunk ${name} has changed; the look runs without that part`);
    _chunks.set(key, src.replace(from, to));
  }
  return _chunks.get(key);
}

/** Value noise in three dimensions (cheap, for broad painted variation). */
export const LOOK_NOISE_GLSL = `
float lookHash(vec3 p) {
  p = fract(p * 0.3183099 + vec3(0.71, 0.113, 0.419));
  p *= 17.0;
  return fract(p.x * p.y * p.z * (p.x + p.y + p.z));
}
float lookNoise(vec3 x) {
  vec3 i = floor(x);
  vec3 f = fract(x);
  f = f * f * (3.0 - 2.0 * f);
  return mix(mix(mix(lookHash(i), lookHash(i + vec3(1, 0, 0)), f.x), mix(lookHash(i + vec3(0, 1, 0)), lookHash(i + vec3(1, 1, 0)), f.x), f.y),
             mix(mix(lookHash(i + vec3(0, 0, 1)), lookHash(i + vec3(1, 0, 1)), f.x), mix(lookHash(i + vec3(0, 1, 1)), lookHash(i + vec3(1, 1, 1)), f.x), f.y), f.z);
}
vec3 lookRamp(vec3 shade, vec3 base, vec3 lit, float l) {
  l = clamp(l, 0.0, 1.0);
  return l < 0.5 ? mix(shade, base, l * 2.0) : mix(base, lit, l * 2.0 - 1.0);
}`;

/** The shade of slow clouds on the land behind the lane (the lane itself stays in even light). */
export const LOOK_CLOUD_GLSL = `
vec3 lookCloudShade(vec3 wp) {
  float n = lookNoise(vec3(wp.x * 0.017 - uLookTime * 0.011, 5.0, wp.z * 0.034 + uLookTime * 0.004));
  float c = smoothstep(0.5, 0.68, n) * smoothstep(12.0, 34.0, -wp.z);
  return mix(vec3(1.0), vec3(0.66, 0.74, 0.9), c * uLookCloud);
}`;

export const LOOK_HAZE_PARS = `
uniform vec3 uLookHazeCol;
uniform float uLookHazeK;
uniform float uLookHazeMax;
uniform float uLookHazeStart;
uniform float uLookQuiet;
float lookHaze(vec3 wp) {
  float d = max(0.0, -wp.z - uLookHazeStart);
  return uLookHazeMax * (1.0 - exp(-d * uLookHazeK));
}
// The air between the lane and a thing behind it: less colour with the depth, then the haze. The
// play plane keeps all of its colour, so Boop and the rig are the most saturated things in view.
vec3 lookAir(vec3 c, vec3 wp) {
  float q = uLookQuiet * smoothstep(3.0, 60.0, -wp.z);
  c = mix(c, vec3(dot(c, vec3(0.2126, 0.7152, 0.0722))), q);
  return mix(c, uLookHazeCol, lookHaze(wp));
}`;

const col = (hex) => new THREE.Color(hex);

/**
 * Patch ``mat`` (MeshStandardMaterial, MeshPhysicalMaterial or MeshLambertMaterial) into the look.
 * ``tones``: a triad {shade, base, lit} (hex): the map is then a luminance picture that picks the
 * tone; ``texScale``: [1 / tile width, 1 / tile height] (1/m) of the box projection; ``space``:
 * "world" (a static piece: the pattern keeps its direction) or "object" (a piece that moves);
 * ``macro``: the strength of the broad painted variation (0 none); ``haze``: false for a thing
 * that the haze must not touch; ``wrap``: the light's wrap, or the stage's value.
 */
export function lookPatch(mat, { tones = null, texScale = [1, 1], space = "world", macro = 0.1, haze = true, extra = null, key = "" } = {}) {
  const lambert = Boolean(mat.isMeshLambertMaterial);
  const u = {
    uToneShade: { value: col(tones ? tones.shade : 0xffffff) },
    uToneBase: { value: col(tones ? tones.base : 0xffffff) },
    uToneLit: { value: col(tones ? tones.lit : 0xffffff) },
    uLookTexScale: { value: new THREE.Vector2(texScale[0], texScale[1]) },
    uLookMacro: { value: macro },
  };
  mat.userData.look = u;
  const flags = `${lambert ? "L" : "S"}${tones ? "T" : "t"}${space === "world" ? "W" : "O"}${haze ? "H" : "h"}${key}`;
  mat.customProgramCacheKey = () => `range_look_v1|${flags}`;
  mat.onBeforeCompile = (shader) => {
    for (const k of Object.keys(LOOK_U)) shader.uniforms[k] = LOOK_U[k];
    for (const k of Object.keys(u)) shader.uniforms[k] = u[k];
    shader.vertexShader = shader.vertexShader
      .replace("#include <common>", `#include <common>\nvarying vec3 vLookWp;\nvarying vec3 vLookOp;\nuniform vec2 uLookTexScale;`)
      .replace(
        "#include <project_vertex>",
        `#include <project_vertex>
{
  vec4 lookWp = vec4(transformed, 1.0);
  vec3 lookN = objectNormal;
  #ifdef USE_INSTANCING
  lookWp = instanceMatrix * lookWp;
  #endif
  vLookOp = lookWp.xyz;
  lookWp = modelMatrix * lookWp;
  vLookWp = lookWp.xyz;
  ${space === "world" ? "vec3 lookP = lookWp.xyz; lookN = normalize(mat3(modelMatrix) * lookN);" : "vec3 lookP = transformed;"}
  vec3 lookA = abs(lookN);
  vec2 lookUv = (lookA.x > lookA.y && lookA.x > lookA.z) ? lookP.zy : ((lookA.y > lookA.z) ? lookP.xz : lookP.xy);
  lookUv *= uLookTexScale;
  #ifdef USE_MAP
  vMapUv = lookUv;
  #endif
  #ifdef USE_BUMPMAP
  vBumpMapUv = lookUv;
  #endif
  #ifdef USE_ROUGHNESSMAP
  vRoughnessMapUv = lookUv;
  #endif
}`
      );
    let fs = shader.fragmentShader
      .replace(
        "#include <common>",
        `#include <common>
varying vec3 vLookWp;
varying vec3 vLookOp;
uniform float uLookWrap;
uniform vec3 uToneShade;
uniform vec3 uToneBase;
uniform vec3 uToneLit;
uniform float uLookMacro;
uniform vec3 uLookSunDir;
uniform vec3 uLookSunCol;
uniform vec3 uLookSkyCol;
uniform float uLookTime;
uniform float uLookCloud;
${LOOK_HAZE_PARS}
${LOOK_NOISE_GLSL}
${lambert ? LOOK_CLOUD_GLSL : ""}
${extra?.pars || ""}`
      )
      .replace(
        "#include <map_fragment>",
        tones
          ? `{
  #ifdef USE_MAP
  float lookL = texture2D(map, vMapUv).r;
  #else
  float lookL = 0.5;
  #endif
  vec3 lookQ = ${space === "world" ? "vLookWp" : "vLookOp"};
  lookL += (lookNoise(lookQ * 0.9) - 0.5) * uLookMacro + (lookNoise(lookQ * 3.7) - 0.5) * uLookMacro * 0.5;
  ${extra?.lum || ""}
  diffuseColor.rgb *= lookRamp(uToneShade, uToneBase, uToneLit, lookL);
  ${extra?.color || ""}
}`
          : `#include <map_fragment>\n${extra?.color || ""}`
      )
      .replace(
        "#include <fog_fragment>",
        haze
          ? `${extra?.final || ""}\n${lambert ? "gl_FragColor.rgb *= lookCloudShade(vLookWp);" : ""}\ngl_FragColor.rgb = lookAir(gl_FragColor.rgb, vLookWp);`
          : `${extra?.final || ""}`
      );
    if (lambert) {
      fs = fs.replace("#include <lights_lambert_pars_fragment>", chunk("lights_lambert_pars_fragment", WRAP_FROM, WRAP_TO));
    } else {
      fs = fs
        .replace("#include <lights_physical_pars_fragment>", chunk("lights_physical_pars_fragment", DIFFUSE_FROM, DIFFUSE_TO))
        .replace("#include <lights_fragment_maps>", chunk("lights_fragment_maps", IBL_FROM, ""));
    }
    shader.fragmentShader = fs;
    if (extra?.vertex) shader.vertexShader = extra.vertex(shader.vertexShader);
    if (extra?.uniforms) for (const k of Object.keys(extra.uniforms)) shader.uniforms[k] = extra.uniforms[k];
  };
  mat.needsUpdate = true;
  return mat;
}

/** Set a patched material's triad (a stage change). */
export function setTones(mat, tones) {
  const u = mat?.userData?.look;
  if (!u || !tones) return;
  u.uToneShade.value.setHex(tones.shade);
  u.uToneBase.value.setHex(tones.base);
  u.uToneLit.value.setHex(tones.lit);
}

// ---------------------------------------------------------------------------
// Painted luminance pictures
// ---------------------------------------------------------------------------

function rng(seed) {
  let s = seed >>> 0 || 1;
  return () => {
    s = (Math.imul(s ^ (s >>> 15), 0x2c1b3c6d) + 0x9e3779b9) >>> 0;
    s = Math.imul(s ^ (s >>> 12), 0x297a2d39) >>> 0;
    return ((s ^ (s >>> 15)) >>> 0) / 4294967296;
  };
}

function canvas(w, h) {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  return c;
}

const grey = (l, a = 1) => {
  const v = Math.max(0, Math.min(255, Math.round(l * 255)));
  return `rgba(${v},${v},${v},${a})`;
};

/** Draw ``fn`` nine times, shifted by the picture's size, so that the picture tiles. */
function tiled(g, W, H, fn) {
  for (let ox = -1; ox <= 1; ox++) {
    for (let oy = -1; oy <= 1; oy++) {
      g.save();
      g.translate(ox * W, oy * H);
      fn();
      g.restore();
    }
  }
}

/** Broad strokes: ``n`` lines of ``len`` and ``width`` px near ``angle``, in greys round ``l``. */
function strokes(g, W, H, R, { n, len, width, angle = 0, spread = 0.15, l = 0.5, dl = 0.15, alpha = 0.5 }) {
  g.lineCap = "round";
  for (let i = 0; i < n; i++) {
    const x = R() * W;
    const y = R() * H;
    const a = angle + (R() - 0.5) * 2 * spread;
    const L = len * (0.5 + R());
    const wd = width * (0.5 + R());
    const v = l + (R() - 0.5) * 2 * dl;
    tiled(g, W, H, () => {
      g.strokeStyle = grey(v, alpha);
      g.lineWidth = wd;
      g.beginPath();
      g.moveTo(x, y);
      g.lineTo(x + Math.cos(a) * L, y + Math.sin(a) * L);
      g.stroke();
    });
  }
}

const PAINTERS = {
  /** Kraft board: flat, a fine fibre, a few scuffs. Tile 1 m. */
  cardboard(g, h, W, H, R) {
    g.fillStyle = grey(0.52);
    g.fillRect(0, 0, W, H);
    strokes(g, W, H, R, { n: 260, len: 90, width: 10, angle: 0, spread: 0.08, l: 0.52, dl: 0.07, alpha: 0.35 });
    strokes(g, W, H, R, { n: 500, len: 14, width: 1.5, angle: 0, spread: 0.6, l: 0.45, dl: 0.12, alpha: 0.4 });
    strokes(g, W, H, R, { n: 10, len: 120, width: 26, angle: 0.4, spread: 1.2, l: 0.66, dl: 0.04, alpha: 0.22 });
    h.fillStyle = grey(0.5);
    h.fillRect(0, 0, W, H);
    // The flutes under the liner: faint ribs
    for (let x = 0; x < W; x += 16) {
      h.fillStyle = grey(0.56, 0.5);
      h.fillRect(x, 0, 6, H);
    }
  },
  /** Running bond: bricks of 215 x 65 mm with 10 mm joints. Tile 0.9 x 0.6 m (4 bricks, 8 courses). */
  brick(g, h, W, H, R) {
    g.fillStyle = grey(0.97); // the joint: the lit tone (pale mortar)
    g.fillRect(0, 0, W, H);
    h.fillStyle = grey(0.2);
    h.fillRect(0, 0, W, H);
    const bw = W / 4;
    const bh = H / 8;
    const jx = (bw * 10) / 225;
    const jy = (bh * 10) / 75;
    for (let row = 0; row < 8; row++) {
      for (let k = -1; k < 5; k++) {
        const x = k * bw + (row % 2) * bw * 0.5;
        const y = row * bh;
        const v = 0.3 + 0.32 * R();
        const draw = (ctx, style) => {
          ctx.fillStyle = style;
          ctx.beginPath();
          ctx.roundRect(x + jx / 2, y + jy / 2, bw - jx, bh - jy, 4);
          ctx.fill();
        };
        tiled(g, W, H, () => draw(g, grey(v)));
        tiled(h, W, H, () => draw(h, grey(0.72 + 0.12 * R())));
      }
    }
    strokes(g, W, H, R, { n: 220, len: 40, width: 7, angle: 0, spread: 0.3, l: 0.42, dl: 0.2, alpha: 0.16 });
  },
  /** Boards of 140 mm with the grain along y. Tile 0.84 x 1.2 m. */
  wood(g, h, W, H, R) {
    const n = 6;
    const bw = W / n;
    h.fillStyle = grey(0.7);
    h.fillRect(0, 0, W, H);
    for (let k = 0; k < n; k++) {
      g.fillStyle = grey(0.44 + 0.2 * R());
      g.fillRect(k * bw, 0, bw, H);
    }
    strokes(g, W, H, R, { n: 420, len: 220, width: 3.5, angle: Math.PI / 2, spread: 0.035, l: 0.42, dl: 0.2, alpha: 0.3 });
    strokes(g, W, H, R, { n: 70, len: 300, width: 9, angle: Math.PI / 2, spread: 0.02, l: 0.62, dl: 0.08, alpha: 0.2 });
    for (let k = 0; k < n; k++) {
      g.fillStyle = grey(0.08, 0.85);
      g.fillRect(k * bw - 2, 0, 4, H);
      h.fillStyle = grey(0.1);
      h.fillRect(k * bw - 3, 0, 6, H);
    }
  },
  /** A beam: long grain along x, with a few growth bands. Tile 0.6 m. */
  timber(g, h, W, H, R) {
    g.fillStyle = grey(0.5);
    g.fillRect(0, 0, W, H);
    strokes(g, W, H, R, { n: 300, len: 260, width: 5, angle: 0, spread: 0.03, l: 0.46, dl: 0.2, alpha: 0.3 });
    strokes(g, W, H, R, { n: 50, len: 320, width: 14, angle: 0, spread: 0.02, l: 0.64, dl: 0.07, alpha: 0.22 });
    strokes(g, W, H, R, { n: 60, len: 200, width: 2, angle: 0, spread: 0.03, l: 0.16, dl: 0.06, alpha: 0.4 });
    h.fillStyle = grey(0.6);
    h.fillRect(0, 0, W, H);
    strokes(h, W, H, R, { n: 80, len: 260, width: 2.5, angle: 0, spread: 0.03, l: 0.35, dl: 0.1, alpha: 0.5 });
  },
  /** Cast concrete: formwork panels of 1.2 m with tie holes and soft clouds. Tile 2.4 m. */
  concrete(g, h, W, H, R) {
    g.fillStyle = grey(0.54);
    g.fillRect(0, 0, W, H);
    strokes(g, W, H, R, { n: 60, len: 150, width: 70, angle: 0.3, spread: 1.5, l: 0.54, dl: 0.09, alpha: 0.18 });
    strokes(g, W, H, R, { n: 160, len: 60, width: 14, angle: Math.PI / 2, spread: 0.2, l: 0.5, dl: 0.1, alpha: 0.14 });
    h.fillStyle = grey(0.7);
    h.fillRect(0, 0, W, H);
    for (const p of [0, 0.5]) {
      g.fillStyle = grey(0.3, 0.55);
      g.fillRect(p * W - 1.5, 0, 3, H);
      g.fillRect(0, p * H - 1.5, W, 3);
      h.fillStyle = grey(0.35);
      h.fillRect(p * W - 2, 0, 4, H);
      h.fillRect(0, p * H - 2, W, 4);
    }
    for (const px of [0.1, 0.4, 0.6, 0.9]) {
      for (const py of [0.12, 0.38, 0.62, 0.88]) {
        g.fillStyle = grey(0.22, 0.7);
        g.beginPath();
        g.arc(px * W, py * H, 4.5, 0, 7);
        g.fill();
        h.fillStyle = grey(0.2);
        h.beginPath();
        h.arc(px * W, py * H, 5, 0, 7);
        h.fill();
      }
    }
  },
  /** Rolled steel: nearly flat, soft brushed streaks. Tile 0.5 m. */
  steel(g, h, W, H, R) {
    g.fillStyle = grey(0.5);
    g.fillRect(0, 0, W, H);
    strokes(g, W, H, R, { n: 120, len: 300, width: 16, angle: 0, spread: 0.04, l: 0.5, dl: 0.1, alpha: 0.16 });
    h.fillStyle = grey(0.5);
    h.fillRect(0, 0, W, H);
  },
  /** Crash-pad foam: a soft mottle, one pad of 1.5 m to a tile with a soft seam round it. */
  foam(g, h, W, H, R) {
    g.fillStyle = grey(0.52);
    g.fillRect(0, 0, W, H);
    strokes(g, W, H, R, { n: 120, len: 60, width: 46, angle: 0, spread: 3.1, l: 0.52, dl: 0.07, alpha: 0.2 });
    h.fillStyle = grey(0.75);
    h.fillRect(0, 0, W, H);
    for (const p of [0]) {
      g.fillStyle = grey(0.3, 0.16);
      g.fillRect(p * W - 4, 0, 8, H);
      g.fillRect(0, p * H - 4, W, 8);
      const grd = (x0, y0, x1, y1) => {
        const q = h.createLinearGradient(x0, y0, x1, y1);
        q.addColorStop(0, grey(0.75, 0));
        q.addColorStop(0.5, grey(0.35, 1));
        q.addColorStop(1, grey(0.75, 0));
        return q;
      };
      h.fillStyle = grd(p * W - 22, 0, p * W + 22, 0);
      tiled(h, W, H, () => h.fillRect(p * W - 22, 0, 44, H));
      h.fillStyle = grd(0, p * H - 22, 0, p * H + 22);
      tiled(h, W, H, () => h.fillRect(0, p * H - 22, W, 44));
    }
  },
  /** The lane: boards of 0.25 m across the lane, each metre a shade apart. Tile 2 m along x. */
  lane(g, h, W, H, R) {
    const n = 8;
    const bw = W / n;
    h.fillStyle = grey(0.7);
    h.fillRect(0, 0, W, H);
    for (let k = 0; k < n; k++) {
      const metre = k < n / 2 ? 0.6 : 0.46;
      g.fillStyle = grey(metre + (R() - 0.5) * 0.08);
      g.fillRect(k * bw, 0, bw, H);
    }
    strokes(g, W, H, R, { n: 380, len: 200, width: 3, angle: Math.PI / 2, spread: 0.03, l: 0.5, dl: 0.16, alpha: 0.22 });
    for (let k = 0; k < n; k++) {
      const strong = k % (n / 2) === 0;
      g.fillStyle = grey(0.1, strong ? 0.9 : 0.6);
      g.fillRect(k * bw - (strong ? 2.5 : 1.5), 0, strong ? 5 : 3, H);
      h.fillStyle = grey(0.1);
      h.fillRect(k * bw - 2.5, 0, 5, H);
    }
  },
  /** Plain: a soft broad mottle (rubber, leather, painted metal). */
  plain(g, h, W, H, R) {
    g.fillStyle = grey(0.5);
    g.fillRect(0, 0, W, H);
    strokes(g, W, H, R, { n: 90, len: 80, width: 40, angle: 0, spread: 3.1, l: 0.5, dl: 0.08, alpha: 0.2 });
    h.fillStyle = grey(0.5);
    h.fillRect(0, 0, W, H);
  },
  /** Brush strokes for painted land and foliage: broad, in one direction. */
  brush(g, h, W, H, R) {
    g.fillStyle = grey(0.5);
    g.fillRect(0, 0, W, H);
    strokes(g, W, H, R, { n: 240, len: 120, width: 34, angle: 0.25, spread: 0.5, l: 0.5, dl: 0.26, alpha: 0.4 });
    strokes(g, W, H, R, { n: 320, len: 70, width: 12, angle: 0.25, spread: 0.6, l: 0.5, dl: 0.3, alpha: 0.35 });
    h.fillStyle = grey(0.5);
    h.fillRect(0, 0, W, H);
  },
};

/** The tile of each picture in metres [x, y]. */
export const TILE_M = Object.freeze({
  cardboard: [1, 1],
  brick: [0.9, 0.6],
  wood: [0.84, 1.2],
  timber: [0.6, 0.6],
  concrete: [2.4, 2.4],
  steel: [0.5, 0.5],
  foam: [1.5, 1.5],
  lane: [2, 1.6],
  plain: [0.7, 0.7],
  brush: [6, 6],
});

const _tex = new Map();
/** The luminance picture {lum, height} of ``name`` (a painter above), made once. */
export function lumTexture(name, size = 512) {
  const key = `${name}|${size}`;
  if (_tex.has(key)) return _tex.get(key);
  const cl = canvas(size, size);
  const ch = canvas(size, size);
  const paint = PAINTERS[name] || PAINTERS.plain;
  paint(cl.getContext("2d"), ch.getContext("2d"), size, size, rng(name.length * 7919 + name.charCodeAt(0) * 131));
  const mk = (c) => {
    const t = new THREE.CanvasTexture(c);
    t.wrapS = THREE.RepeatWrapping;
    t.wrapT = THREE.RepeatWrapping;
    t.colorSpace = THREE.NoColorSpace;
    t.anisotropy = 8;
    t.generateMipmaps = true;
    t.minFilter = THREE.LinearMipmapLinearFilter;
    return t;
  };
  const out = { lum: mk(cl), height: mk(ch) };
  _tex.set(key, out);
  return out;
}

const PICTURE_OF = Object.freeze({
  cardboard: "cardboard",
  brick: "brick",
  wood: "wood",
  timber: "timber",
  concrete: "concrete",
  steel: "steel",
  iron: "plain",
  brass: "steel",
  foam: "foam",
  rubber: "plain",
  leather: "plain",
  pad: "plain",
  enamel: "steel",
  cream: "plain",
  oxide: "plain",
});

let _env = null;
const _made = new Set();
/** The sky reflection of the stage for every solid of the look (the stage sets it). */
export function setLookEnv(tex) {
  _env = tex;
  for (const m of _made) {
    if (m.isMeshStandardMaterial) {
      m.envMap = tex;
      m.needsUpdate = true;
    }
  }
}

/**
 * A solid of the near lane in the material ``name`` (palette MATERIALS): the painted picture, its
 * bump, the triad and the roughness of the guide. ``space``: "world" for a static piece.
 */
export function solid(name, { space = "world", bump = 1, tones = null, scale = 1, macro = 0.1, extra = null, key = "", picture = null } = {}) {
  const def = MATERIALS[name] || MATERIALS.concrete;
  const pic = picture || PICTURE_OF[name] || "plain";
  const tex = lumTexture(pic);
  const tile = TILE_M[pic];
  const mat = new THREE.MeshStandardMaterial({
    color: 0xffffff,
    roughness: def.rough,
    metalness: def.metal,
    map: tex.lum,
    bumpMap: bump ? tex.height : null,
    bumpScale: bump ? 1.6 * bump : 0,
    envMap: _env,
    envMapIntensity: def.metal > 0.5 ? 1.0 : 0.55,
  });
  lookPatch(mat, { tones: tones || def, texScale: [scale / tile[0], scale / tile[1]], space, macro, extra, key: `${key}` });
  _made.add(mat);
  return mat;
}

/** Glass: clear, glossy, with the sky in it, and brighter at a grazing angle. */
export function glass({ opacity = 0.34 } = {}) {
  const def = MATERIALS.glass;
  const mat = new THREE.MeshStandardMaterial({
    color: def.base,
    roughness: def.rough,
    metalness: 0,
    transparent: true,
    opacity,
    depthWrite: false,
    envMap: _env,
    envMapIntensity: 1.6,
  });
  lookPatch(mat, {
    key: "glass",
    extra: {
      color: `{
  vec3 lookV = normalize(cameraPosition - vLookWp);
  float lookFr = pow(1.0 - abs(dot(normalize(vNormal), normalize(vViewPosition))), 3.0);
  diffuseColor.a = mix(diffuseColor.a, 0.92, lookFr);
  diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.92, 1.0, 0.98), lookFr * 0.6);
}`,
    },
  });
  _made.add(mat);
  return mat;
}

/** A plain painted colour in the look's light (set pieces, trims): Lambert with the wrap and the haze. */
export function painted(tones, { macro = 0.16, scale = 1, picture = null, side = THREE.FrontSide, extra = null, key = "" } = {}) {
  const tex = picture ? lumTexture(picture) : null;
  const tile = picture ? TILE_M[picture] : [1, 1];
  const mat = new THREE.MeshLambertMaterial({ color: 0xffffff, map: tex ? tex.lum : null, side });
  lookPatch(mat, { tones, texScale: [scale / tile[0], scale / tile[1]], space: "world", macro, extra, key });
  _made.add(mat);
  return mat;
}

// ---------------------------------------------------------------------------
// Bevelled geometry
// ---------------------------------------------------------------------------

/**
 * A box of ``w`` x ``h`` x ``d`` with rounded edges of radius ``r`` (``k`` steps round each edge),
 * centred on the origin, with smooth normals on the bevels.
 */
export function roundedBox(w, h, d, r = 0.02, k = 2) {
  const rr = Math.max(0.0005, Math.min(r, 0.5 * Math.min(w, h, d) - 0.0005));
  const n = 2 * k + 1; // k steps of bevel at each end of an axis, one flat step between them
  const geo = new THREE.BoxGeometry(w, h, d, n, n, n);
  const pos = geo.attributes.position;
  const nor = geo.attributes.normal;
  const half = [w / 2, h / 2, d / 2];
  const p = [0, 0, 0];
  const q = [0, 0, 0];
  const v = [0, 0, 0];
  for (let i = 0; i < pos.count; i++) {
    p[0] = pos.getX(i);
    p[1] = pos.getY(i);
    p[2] = pos.getZ(i);
    const face = [nor.getX(i), nor.getY(i), nor.getZ(i)];
    for (let a = 0; a < 3; a++) {
      if (Math.abs(face[a]) > 0.5) {
        // The face's own axis
        q[a] = Math.sign(face[a]) * (half[a] - rr);
        v[a] = Math.sign(face[a]);
        continue;
      }
      // Across the face: the vertex sits on the inner box's edge; its step from the box's edge
      // turns the normal from the diagonal (step 0) to the face's own normal (step k)
      const j = Math.round(((p[a] + half[a]) / (2 * half[a])) * n);
      const sg = j <= k ? -1 : 1;
      const m = Math.min(k, j <= k ? j : n - j);
      q[a] = sg * (half[a] - rr);
      v[a] = sg * Math.tan(((1 - m / k) * Math.PI) / 4);
    }
    const len = Math.hypot(v[0], v[1], v[2]) || 1;
    pos.setXYZ(i, q[0] + (v[0] / len) * rr, q[1] + (v[1] / len) * rr, q[2] + (v[2] / len) * rr);
    nor.setXYZ(i, v[0] / len, v[1] / len, v[2] / len);
  }
  geo.computeBoundingBox();
  geo.computeBoundingSphere();
  return geo;
}

/** A capped cylinder along y with a bevel at each end. */
export function roundedCylinder(radius, height, r = 0.01, seg = 20) {
  const b = Math.min(r, radius * 0.5, height * 0.5);
  const pts = [
    new THREE.Vector2(0, -height / 2),
    new THREE.Vector2(radius - b, -height / 2),
    new THREE.Vector2(radius - b * 0.3, -height / 2 + b * 0.3),
    new THREE.Vector2(radius, -height / 2 + b),
    new THREE.Vector2(radius, height / 2 - b),
    new THREE.Vector2(radius - b * 0.3, height / 2 - b * 0.3),
    new THREE.Vector2(radius - b, height / 2),
    new THREE.Vector2(0, height / 2),
  ];
  return new THREE.LatheGeometry(pts, seg);
}

/** A mesh that casts and takes shadows. */
export function mesh(geo, mat, { cast = true, receive = true } = {}) {
  const m = new THREE.Mesh(geo, mat);
  m.castShadow = cast;
  m.receiveShadow = receive;
  return m;
}
