/**
 * The Range's look: one palette, one sun and one grade for each stage (pure data).
 *
 * Rules (the look brief): at most five hue families in a stage (sky, far paint, near ground,
 * physical materials, the hero reserve). Each colour is a triad (shade, base, lit): the shade
 * leans to the sky, the lit tone to the sun, never to grey. The physical materials keep their own
 * base colour in every stage, so that a wall reads as brick at a glance. Strong colour belongs to
 * Boop, the goal and the bounce pads: each goal carries the signal paint (``signal``) and nothing
 * else does. The guide marks (the aim arrow, the ghost, the "Back to Boop" control) are chalk on
 * ink (``MARKS``).
 *
 * Colours are sRGB hex. A sun direction points from the scene to the sun: the camera looks along
 * -z, so a positive z is a sun in front of the scene (on the camera's side).
 */

/** A unit vector to the sun: ``azDeg`` to the left of the camera's axis, ``elDeg`` above the ground. */
export function sunVector(azDeg, elDeg) {
  const a = (azDeg * Math.PI) / 180;
  const e = (elDeg * Math.PI) / 180;
  return [-Math.sin(a) * Math.cos(e), Math.sin(e), Math.cos(a) * Math.cos(e)];
}

/**
 * The physical materials: base hues that no stage changes. ``rough``: the roughness of the guide
 * (glass 0.08, steel and brass 0.32 to 0.38, rubber 0.55, wood 0.72, foam 0.82, cardboard 0.85,
 * brick 0.88, concrete 0.90).
 */
export const MATERIALS = Object.freeze({
  cardboard: { shade: 0x8a6238, base: 0xc79a5e, lit: 0xe9c88f, rough: 0.85, metal: 0 },
  glass: { shade: 0x4d8f96, base: 0x9fd6d6, lit: 0xe6fbf6, rough: 0.08, metal: 0 },
  brick: { shade: 0x6e3226, base: 0xa9503a, lit: 0xd88a66, rough: 0.88, metal: 0 },
  wood: { shade: 0x5c3a20, base: 0x9a6a3c, lit: 0xcfa271, rough: 0.72, metal: 0 },
  timber: { shade: 0x4a2f1c, base: 0x7d5230, lit: 0xb98a58, rough: 0.7, metal: 0 }, // the launchers' oak
  concrete: { shade: 0x77787c, base: 0xb3b0a8, lit: 0xdedad0, rough: 0.9, metal: 0 },
  steel: { shade: 0x2a3340, base: 0x596675, lit: 0xa9b6c2, rough: 0.36, metal: 0.85 },
  iron: { shade: 0x1b2028, base: 0x343c47, lit: 0x66717e, rough: 0.5, metal: 0.6 }, // cast bases, painted
  brass: { shade: 0x7a5516, base: 0xc99a35, lit: 0xf5dc8c, rough: 0.3, metal: 1.0 },
  foam: { shade: 0x9c6f86, base: 0xdba9bb, lit: 0xf6d9de, rough: 0.82, metal: 0 },
  rubber: { shade: 0x15181d, base: 0x2b3038, lit: 0x565d68, rough: 0.55, metal: 0 },
  leather: { shade: 0x3a2314, base: 0x6b4226, lit: 0xa06e44, rough: 0.6, metal: 0 },
  pad: { shade: 0xb8480a, base: 0xf47a1c, lit: 0xffb866, rough: 0.4, metal: 0 }, // the bounce pad's top: hero reserve
  enamel: { shade: 0x1d3a4a, base: 0x2f6076, lit: 0x7fb1c2, rough: 0.34, metal: 0.25 }, // the cannon's painted barrel
  cream: { shade: 0x9a917c, base: 0xe4dcc6, lit: 0xfbf6e6, rough: 0.6, metal: 0 }, // painted poles, trims
  oxide: { shade: 0x5e2a20, base: 0x9c4a36, lit: 0xcf8566, rough: 0.7, metal: 0 }, // red-oxide paint: bands, barn
  signal: { shade: 0x8a2412, base: 0xd9431f, lit: 0xff9468, rough: 0.42, metal: 0.1 }, // the goal's paint: hero reserve
  cane: { shade: 0x5f5a40, base: 0x9a9370, lit: 0xc8c09a, rough: 0.7, metal: 0 }, // the height canes: quiet
});

/** The guide marks: one light and one dark, warm as the grade's light and its deepest shade. */
export const MARKS = Object.freeze({ chalk: 0xfff4dc, ink: 0x2b211c });

/**
 * The six places. ``sun``: [azimuth, elevation] (deg) and its colour and strength; ``sky``: zenith,
 * horizon and the glow round the sun's side; ``hemi``: the one fill (sky colour from above, ground
 * bounce from below); ``haze``: the horizon's colour again (the fog and the sky's horizon agree),
 * its density (1/m behind the lane) and its most; ``ground``: the triads of the grass, the soil
 * and the lane; ``far``: the painted ridges, from the nearest to the farthest; ``grade``: the one
 * film grade; ``land``: the shape of the midground; ``kit``: the set pieces of the place.
 */
export const STAGES = Object.freeze([
  {
    key: "meadow",
    name: "A stunt barn in a meadow, crisp morning",
    sun: { az: 52, el: 40, color: 0xfff1d6, power: 3.1 },
    sky: { zenith: 0x2f6fca, mid: 0x6fa9e6, horizon: 0xd6e8f2, glow: 0xfff3d8 },
    hemi: { sky: 0xb9d6ff, ground: 0x8fa36a, power: 1.15 },
    haze: { color: 0xd3e5ee, k: 0.0065, max: 0.9, start: 10 },
    ground: {
      grass: { shade: 0x3d6b34, base: 0x6fa544, lit: 0xb4cf62 },
      grass2: { shade: 0x4c7a3a, base: 0x8db44c, lit: 0xd5dc7a }, // the sunlit, drier patches
      soil: { shade: 0x5d4a37, base: 0x8d7355, lit: 0xbfa581 },
      lane: { shade: 0x7a5a3c, base: 0xb48d62, lit: 0xdcbb8e }, // a boardwalk of pale oak
      trim: { shade: 0x5e2a20, base: 0x9c4a36, lit: 0xcf8566 },
    },
    far: [
      { shade: 0x4f7a55, base: 0x7fa76a, lit: 0xb9cf8a }, // the near wooded ridge
      { shade: 0x5b8478, base: 0x8fb0a0, lit: 0xc2d6b8 },
      { shade: 0x7a9db0, base: 0xa6c2cf, lit: 0xd6e4e2 }, // the far range, almost the sky
    ],
    cloud: { shade: 0x9fb6d2, base: 0xeef3f6, lit: 0xfffaf0 },
    grade: { exposure: 1.0, contrast: 1.07, saturation: 1.06, shadowTint: 0x26365a, lightTint: 0xfff1dc, tint: 0.07, vignette: 0.1 },
    land: { rise: 0.02, roll: 1.7, ridge: 2.4 },
    kit: { trees: "round", landmark: "barn", props: ["fence", "bale"] },
  },
  {
    key: "conservatory",
    name: "A glass conservatory and gardens, bright noon",
    sun: { az: 34, el: 58, color: 0xfffbf0, power: 3.3 },
    sky: { zenith: 0x2f77d6, mid: 0x7fb6ee, horizon: 0xd9ecf6, glow: 0xffffff },
    hemi: { sky: 0xc4dcff, ground: 0x9aa878, power: 1.2 },
    haze: { color: 0xd2e7f2, k: 0.0059, max: 0.88, start: 10 },
    ground: {
      grass: { shade: 0x2f6a3c, base: 0x55a04e, lit: 0xa6d36c },
      grass2: { shade: 0x3d7a44, base: 0x74b458, lit: 0xc4e080 },
      soil: { shade: 0x6b5a48, base: 0xa58f73, lit: 0xd6c4a4 },
      lane: { shade: 0x8b8474, base: 0xc9c1ad, lit: 0xf0e9d6 }, // pale stone paving
      trim: { shade: 0x2f4f46, base: 0x4f7d6e, lit: 0x9cc4b2 },
    },
    far: [
      { shade: 0x2f5f4a, base: 0x4f8a60, lit: 0x9cc47e }, // cypress ridge
      { shade: 0x4f8078, base: 0x86ad9f, lit: 0xbfd6bb },
      { shade: 0x7ca2ba, base: 0xa9c7d8, lit: 0xd9e8ea },
    ],
    cloud: { shade: 0xa7bedb, base: 0xf2f6f8, lit: 0xffffff },
    grade: { exposure: 1.0, contrast: 1.06, saturation: 1.08, shadowTint: 0x223a66, lightTint: 0xfffaf0, tint: 0.06, vignette: 0.09 },
    land: { rise: 0.014, roll: 1.2, ridge: 2.0 },
    kit: { trees: "cypress", landmark: "glasshouse", props: ["hedge", "urn"] },
  },
  {
    key: "harbour",
    name: "A harbour pier with a swing bridge, golden afternoon",
    sun: { az: 58, el: 30, color: 0xffe2b0, power: 3.2 },
    sky: { zenith: 0x4a84c4, mid: 0x9cc0dc, horizon: 0xf2e3c8, glow: 0xffe9bd },
    hemi: { sky: 0xb4cdf0, ground: 0xa89a78, power: 1.05 },
    haze: { color: 0xe9dfcb, k: 0.0068, max: 0.9, start: 10 },
    ground: {
      grass: { shade: 0x55683a, base: 0x8a9a4c, lit: 0xcdc470 },
      grass2: { shade: 0x6a7440, base: 0xa6a858, lit: 0xe0d084 },
      soil: { shade: 0x6a5a48, base: 0xa08a6c, lit: 0xd8c39c },
      lane: { shade: 0x6b5a4a, base: 0xa08768, lit: 0xd6bc94 }, // weathered pier boards
      trim: { shade: 0x26445a, base: 0x3f6f8c, lit: 0x8fb8cc },
    },
    far: [
      { shade: 0x5a6f58, base: 0x8c9c72, lit: 0xcfc88e },
      { shade: 0x6f8a94, base: 0x9fb4b4, lit: 0xdcd8bc },
      { shade: 0x93a9bd, base: 0xbccad2, lit: 0xf0e6d0 },
    ],
    cloud: { shade: 0xa9b3cf, base: 0xf6ead6, lit: 0xfff4dc },
    grade: { exposure: 1.0, contrast: 1.08, saturation: 1.05, shadowTint: 0x2a3560, lightTint: 0xffe6c0, tint: 0.09, vignette: 0.1 },
    land: { rise: 0.008, roll: 0.8, ridge: 1.6 },
    kit: { trees: "round", landmark: "lighthouse", props: ["rope", "bollard", "crate"] },
  },
  {
    key: "brickworks",
    name: "An old brickworks with kiln chimneys, sunset",
    sun: { az: 64, el: 17, color: 0xffb877, power: 3.3 },
    sky: { zenith: 0x3d5aa0, mid: 0xa88fb4, horizon: 0xffc998, glow: 0xffd9a0 },
    hemi: { sky: 0xa9b4e6, ground: 0xa87f66, power: 1.0 },
    haze: { color: 0xf3c7a2, k: 0.0071, max: 0.9, start: 10 },
    ground: {
      grass: { shade: 0x4a5a3a, base: 0x808848, lit: 0xd0b060 },
      grass2: { shade: 0x62623c, base: 0x9c964c, lit: 0xe6c070 },
      soil: { shade: 0x5f4438, base: 0x94674e, lit: 0xd49a70 },
      lane: { shade: 0x5e4a40, base: 0x8f7260, lit: 0xcfa684 }, // brick-dust clay
      trim: { shade: 0x5e2a20, base: 0x9c4a36, lit: 0xcf8566 },
    },
    far: [
      { shade: 0x4f4a5a, base: 0x7d6a70, lit: 0xd09a78 },
      { shade: 0x6a6486, base: 0x9c8898, lit: 0xe6b494 },
      { shade: 0x8f8fb4, base: 0xc0a6b0, lit: 0xf6cfa8 },
    ],
    cloud: { shade: 0x8e7fb0, base: 0xf0b89a, lit: 0xffdcae },
    grade: { exposure: 1.0, contrast: 1.09, saturation: 1.06, shadowTint: 0x2c2c6a, lightTint: 0xffd4a0, tint: 0.11, vignette: 0.11 },
    land: { rise: 0.014, roll: 1.1, ridge: 2.0 },
    kit: { trees: "poplar", landmark: "kiln", props: ["brickpile", "fence"] },
  },
  {
    key: "alpine",
    name: "An alpine timber gorge in snow, blue-hour dawn",
    sun: { az: 60, el: 20, color: 0xffd9c2, power: 2.6 },
    sky: { zenith: 0x27448c, mid: 0x6f8fcc, horizon: 0xf0cfd0, glow: 0xffd8c8 },
    hemi: { sky: 0xb4c2ea, ground: 0xb7c3de, power: 1.3 }, // a soft sky fill: a shadow on the snow is not a hard blue shape
    haze: { color: 0xd9cfe0, k: 0.0065, max: 0.9, start: 10 },
    ground: {
      grass: { shade: 0x8f9fca, base: 0xdfe6f4, lit: 0xfff4ee }, // snow cover
      cover: false, // no blades on snow
      grass2: { shade: 0x9aa8d2, base: 0xeaeef8, lit: 0xfffaf2 },
      soil: { shade: 0x4a4a5c, base: 0x7c7a86, lit: 0xb9b2b4 },
      lane: { shade: 0x4a3a30, base: 0x7c5f48, lit: 0xb99872 }, // dark larch boards
      trim: { shade: 0x5e2a20, base: 0x9c4a36, lit: 0xcf8566 },
    },
    far: [
      { shade: 0x3a4c6e, base: 0x6f86a8, lit: 0xf0e2e2 }, // pine valley
      { shade: 0x5870a0, base: 0x93a8cc, lit: 0xfce6e0 },
      { shade: 0x7f92c2, base: 0xb6c2de, lit: 0xffe9de }, // the snow peak
    ],
    cloud: { shade: 0x7f8fc4, base: 0xe6d3e0, lit: 0xffe2d2 },
    grade: { exposure: 1.02, contrast: 1.07, saturation: 1.04, shadowTint: 0x1e2e72, lightTint: 0xffe2d0, tint: 0.1, vignette: 0.11 },
    land: { rise: 0.034, roll: 2.2, ridge: 3.6 },
    kit: { trees: "pine", landmark: "mill", props: ["logpile", "fence"] },
  },
  {
    key: "canyon",
    name: "A red-rock canyon proving ground, late sun",
    sun: { az: 56, el: 26, color: 0xffd09a, power: 3.3 },
    sky: { zenith: 0x3b72c0, mid: 0x8fb4dc, horizon: 0xf4dcc0, glow: 0xffe2b4 },
    hemi: { sky: 0xb0c8f0, ground: 0xc09070, power: 1.05 },
    haze: { color: 0xecd6bd, k: 0.0065, max: 0.88, start: 10 },
    ground: {
      grass: { shade: 0x7a6a44, base: 0xb09a58, lit: 0xe6cc80 }, // dry scrub
      grass2: { shade: 0x8a7248, base: 0xc4a662, lit: 0xf0d890 },
      soil: { shade: 0x7a4632, base: 0xb86e4a, lit: 0xe8a878 },
      lane: { shade: 0x6e4a38, base: 0xa87458, lit: 0xdcaa84 }, // packed red earth
      trim: { shade: 0x26445a, base: 0x3f6f8c, lit: 0x8fb8cc },
    },
    far: [
      { shade: 0x7a4034, base: 0xb86a4c, lit: 0xf0aa78 }, // mesas
      { shade: 0x8f6068, base: 0xc48c78, lit: 0xf4c49c },
      { shade: 0xa08ca8, base: 0xd0b0a8, lit: 0xf8dcc0 },
    ],
    cloud: { shade: 0xa8a2c8, base: 0xf8e6d0, lit: 0xfff2d8 },
    grade: { exposure: 1.0, contrast: 1.08, saturation: 1.06, shadowTint: 0x2a2f66, lightTint: 0xffdcb0, tint: 0.1, vignette: 0.1 },
    land: { rise: 0.018, roll: 1.4, ridge: 3.0 },
    kit: { trees: "scrub", landmark: "arch", props: ["rock", "cactus"] },
  },
]);

/**
 * The two long courses (server/range_flight.py LONG_COURSES), each with a place of its own. A
 * course's key is its level's key. ``kit.flora``: how the trees stand, when that is not the usual
 * way of their kind (world.js FLORA).
 */
export const COURSES = Object.freeze({
  viaduct: {
    key: "viaduct",
    name: "A brick viaduct across a green valley, a windy afternoon",
    sun: { az: 40, el: 33, color: 0xffe9c6, power: 3.2 },
    sky: { zenith: 0x2a66c2, mid: 0x74a9e2, horizon: 0xe0ebee, glow: 0xffefcf },
    hemi: { sky: 0xb4d0f8, ground: 0x93a070, power: 1.12 },
    haze: { color: 0xd9e6ea, k: 0.006, max: 0.88, start: 12 },
    ground: {
      grass: { shade: 0x35633a, base: 0x5f9a48, lit: 0xa9c866 },
      grass2: { shade: 0x4a7440, base: 0x86ab52, lit: 0xcfd87c },
      soil: { shade: 0x5a4636, base: 0x8a6f52, lit: 0xbca07c },
      lane: { shade: 0x6f6a62, base: 0xaaa397, lit: 0xd9d2c4 }, // a causeway of pale stone
      trim: { shade: 0x6e3226, base: 0xa9503a, lit: 0xd88a66 }, // a kerb of the viaduct's brick
    },
    far: [
      { shade: 0x3f6f58, base: 0x6f9e74, lit: 0xaccb8e }, // the wooded sides of the valley
      { shade: 0x55808a, base: 0x88aeb0, lit: 0xbfd6c8 },
      { shade: 0x7f9fb8, base: 0xabc4d4, lit: 0xd9e6e6 },
    ],
    cloud: { shade: 0x9db2cc, base: 0xf0f2f0, lit: 0xfff6e4 },
    grade: { exposure: 1.0, contrast: 1.07, saturation: 1.05, shadowTint: 0x243a5c, lightTint: 0xffeccf, tint: 0.08, vignette: 0.1 },
    land: { rise: 0.012, roll: 1.2, ridge: 2.0 },
    kit: { trees: "poplar", landmark: "tower", landmarkAt: 26, props: ["fence"] },
  },
  field: {
    key: "field",
    name: "A grass airfield in high summer, noon under tall clouds",
    sun: { az: 28, el: 60, color: 0xfffaee, power: 3.4 },
    sky: { zenith: 0x1f5fc4, mid: 0x5f9fe6, horizon: 0xcfe4f4, glow: 0xffffff },
    hemi: { sky: 0xbcd8ff, ground: 0xb0a870, power: 1.2 },
    haze: { color: 0xcfe2f0, k: 0.0052, max: 0.86, start: 14 },
    ground: {
      grass: { shade: 0x5f7a38, base: 0x97a94c, lit: 0xd9d47a }, // mown grass in a dry summer
      grass2: { shade: 0x7a8440, base: 0xbcb45a, lit: 0xeee08c },
      soil: { shade: 0x6a5638, base: 0xa08656, lit: 0xd2b884 },
      lane: { shade: 0x74777c, base: 0xa9aba8, lit: 0xd8d8cf }, // a strip of pale concrete
      trim: { shade: 0x77787c, base: 0xb9b6aa, lit: 0xe2ddd0 },
    },
    far: [
      { shade: 0x5f8250, base: 0x93a868, lit: 0xcdd088 }, // low rises, far away
      { shade: 0x6f9288, base: 0x9db8a6, lit: 0xcfdcc0 },
      { shade: 0x86a8c4, base: 0xb2cbdc, lit: 0xdfeaee },
    ],
    cloud: { shade: 0x9cb4d6, base: 0xf4f6f8, lit: 0xffffff },
    grade: { exposure: 1.0, contrast: 1.06, saturation: 1.08, shadowTint: 0x203a6a, lightTint: 0xfffbf0, tint: 0.06, vignette: 0.09 },
    land: { rise: 0.004, roll: 0.5, ridge: 1.2 },
    kit: { trees: "round", flora: "open", landmark: "hangar", landmarkAt: 34, props: ["wire", "bale"] },
  },
});

/** The tones of the flight pieces, the same in each place: a player learns a piece by its colour. */
export const FLIGHT_TONES = Object.freeze({
  air: { shade: 0x1d5a86, base: 0x2f8fcc, lit: 0x8fd0f4 }, // an updraft fan: the blue of lift
  cushion: { shade: 0x116a60, base: 0x1fa896, lit: 0x86e0cc }, // a skip cushion: teal
  sail: { shade: 0x2a6a9a, base: 0x48a6de, lit: 0xa8dcf8 }, // the glide suit, second tier
  canvas: { shade: 0x9a8c6c, base: 0xe2d4ae, lit: 0xfbf2d6 }, // the glide suit, first tier
  comet: { shade: 0x5b3fb0, base: 0x8b5cf6, lit: 0xd6c6fd }, // the glide suit, third tier (the Comet Wing)
});

/** The look of a level: a long course has its own place, a stage has the place of its number. */
export function lookOfLevel(level) {
  const key = String(level?.key || "");
  return COURSES[key] || stageLook(stageIndexOf(key));
}

/** The stage's look by its number (0 based); a number past the list takes the list round again. */
export function stageLook(index) {
  const n = STAGES.length;
  const i = ((Math.round(Number(index) || 0) % n) + n) % n;
  return STAGES[i];
}

/** The index of a level key ("s1" to "s6") in the stage list, or 0. */
export function stageIndexOf(levelKey) {
  const m = /(\d+)/.exec(String(levelKey || ""));
  return m ? Math.max(0, Number(m[1]) - 1) : 0;
}
