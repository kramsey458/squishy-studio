/**
 * The Range's look: three quality levels. The style is the same on each level (one sun, one fill,
 * the same palette, grade and grain, the same world): a level changes only how fine the picture is.
 *
 * - Low: for a laptop with no separate graphics card. A smaller shadow map, less ground cover,
 *   fewer set pieces, two paint layers less on the far plates, each far plate painted one time
 *   into a picture (far.js), no glow, the picture at the screen's own points (no more than 1
 *   pixel a point).
 * - Medium: the default.
 * - High: a finer shadow map, the full ground cover, up to 2 pixels a point.
 *
 * The player's choice is in Settings ("Range Graphics": Auto, Low, Medium, High) and is kept in
 * the browser. Auto is the default: the look draws a few frames of Medium when the Range first
 * shows, takes their true cost (with no wait for the screen) and picks the level from it
 * (``levelFor``). After that a guard steps one level down when the frames come too slowly for a
 * time. It never steps up by itself. A level from Settings stays as it is (no guard).
 * ``?look=low|medium|high`` in the page's address picks a level for that visit.
 * A page that draws on the CPU (no graphics driver) gets the level "soft" when the computer has
 * ``SOFT_CORES`` processor cores or more, and the old look when it has fewer: see index.js.
 */

export const LEVELS = Object.freeze({
  // A CPU renderer (no graphics driver): each pixel costs much, so fewer of them, no shadow map, no
  // multisampling, no ground cover. Not in Settings: Auto gives it on such a page.
  soft: { shadow: 0, grass: 0, density: 0.35, maxRatio: 1.0, scale: 0.6, samples: 0, bloom: false, paint: 2, bake: true, bakePx: 2048, tree: 256, grain: 0 },
  low: { shadow: 1024, grass: 3500, density: 0.55, maxRatio: 1.0, samples: 2, bloom: false, paint: 2, bake: true, tree: 256, grain: 0.014 },
  medium: { shadow: 2048, grass: 12000, density: 1, maxRatio: 1.5, samples: 4, bloom: true, paint: 4, tree: 512, grain: 0.018 },
  high: { shadow: 4096, grass: 30000, density: 1, maxRatio: 2.0, samples: 4, bloom: true, paint: 4, tree: 512, grain: 0.018 },
});

const ORDER = ["low", "medium", "high"];
export const CHOICES = Object.freeze(["auto", "low", "medium", "high"]);
const STORE_KEY = "squishy.range.look";
// The start's measure: the cost of one frame of Medium (ms) that still gives High, and the cost
// from which Low is the level. A screen shows a frame each 16.7 ms: Medium over 12 ms has no room,
// and High draws up to 1.8 times the pixels of Medium.
const HIGH_MS = 4;
const LOW_MS = 12;

/** The level for the measured cost of a frame of Medium (ms). */
export function levelFor(mediumMs) {
  if (!(mediumMs > 0)) return "medium";
  return mediumMs > LOW_MS ? "low" : mediumMs <= HIGH_MS ? "high" : "medium";
}

/** The player's choice kept in the browser ("auto" or a level), or null. */
export function storedChoice(store = globalThis.localStorage) {
  try {
    const v = store ? store.getItem(STORE_KEY) : null;
    return CHOICES.includes(v) ? v : null;
  } catch {
    return null;
  }
}

function storeChoice(v, store = globalThis.localStorage) {
  try {
    store?.setItem(STORE_KEY, v);
  } catch {
    // no storage (a private window): the choice lasts for the visit
  }
}
const SLOW_MS = 24; // a p95 frame over this for the whole window: one level down
const WINDOW = 240; // frames
const WINDOW_MS = 5000; // or this much time with MIN_FRAMES frames: a slow machine does not wait for 240
const MIN_FRAMES = 10;
const GAP_MS = 1500; // a longer interval: the page was hidden or stopped, no measure
const GAPS = 3; // but this many such intervals one after the other: the frames are that slow

// A CPU renderer draws on all the processor's cores. The lab's measure of the level "soft" is for
// 12 cores (see index.js). Under 8 cores the look's stops at a stage change can come near the 5 s
// after which the server closes a page that does not read, so the old look stays there.
export const SOFT_CORES = 8;

/** True when a CPU renderer on this computer can hold the level "soft". */
export function softCapable(cores = globalThis.navigator?.hardwareConcurrency) {
  return Number(cores) >= SOFT_CORES;
}

/** True when the page draws on the CPU (a software renderer). */
export function softRenderer(gl) {
  try {
    const ext = gl.getExtension("WEBGL_debug_renderer_info");
    const name = ext ? String(gl.getParameter(ext.UNMASKED_RENDERER_WEBGL)) : "";
    return /swiftshader|llvmpipe|softpipe|software|basic render/i.test(name);
  } catch {
    return false;
  }
}

/** The level that the page's address asks for, or null. */
export function askedLevel(search = globalThis.location?.search || "") {
  const m = /[?&]look=([a-z0-9]+)/i.exec(search);
  const v = m ? m[1].toLowerCase() : "";
  return LEVELS[v] ? v : v === "off" || v === "0" ? "off" : null;
}

export class LookQuality {
  /** @param {(name: string, level: object) => void} apply */
  constructor(apply, asked = askedLevel(), stored = storedChoice(), cpu = false) {
    this.apply = apply;
    this.cpu = Boolean(cpu); // a CPU renderer: Auto is the level "soft", with no measure
    const level = LEVELS[asked] ? asked : LEVELS[stored] ? stored : null;
    this.choice = CHOICES.includes(asked) ? asked : LEVELS[asked] ? "auto" : stored || "auto"; // what Settings shows
    this.fixed = Boolean(level);
    this.name = level || (this.cpu ? "soft" : "medium");
    this.startMs = null; // the start's measure: the cost of a frame of Medium (ms)
    this.onChange = null;
    this._dts = new Float32Array(WINDOW);
    this._n = 0;
    this._sum = 0;
    this._gaps = 0;
    this._last = 0;
    this.steps = 0;
    this.apply(this.name, LEVELS[this.name]);
  }

  set(name, fixed = true) {
    if (!LEVELS[name]) return false;
    this.name = name;
    this.fixed = fixed;
    this._n = 0;
    this._sum = 0;
    this._gaps = 0;
    this.apply(name, LEVELS[name]);
    this.onChange?.();
    return true;
  }

  /** The player's choice from Settings: "auto" or a level. It is kept in the browser. */
  choose(choice, store = globalThis.localStorage) {
    if (!CHOICES.includes(choice)) return false;
    this.choice = choice;
    storeChoice(choice, store);
    if (choice === "auto") {
      this.steps = 0;
      this.set(this.cpu ? "soft" : this.startMs != null ? levelFor(this.startMs) : "medium", false);
    } else this.set(choice, true);
    return true;
  }

  /** Auto has no measure yet: the look draws Medium and measures it (``measured``). */
  get wantsMeasure() {
    return !this.cpu && this.choice === "auto" && !this.fixed && this.startMs == null;
  }

  /** The start's measure: one frame of Medium costs ``ms``. Auto takes its level from it. */
  measured(ms) {
    this.startMs = Number(ms) || 0;
    if (this.choice === "auto" && !this.fixed) this.set(levelFor(this.startMs), false);
  }

  _down() {
    const i = ORDER.indexOf(this.name);
    if (i <= 0) return;
    this.steps += 1;
    this.set(ORDER[i - 1], false);
  }

  /** Each frame that the Range draws, with the clock (ms). */
  tick(now) {
    const dt = now - this._last;
    this._last = now;
    if (this.fixed || !(dt > 0)) return;
    if (dt > GAP_MS) {
      // The page was hidden or stopped (one long interval), or each frame takes this long
      this._n = 0;
      this._sum = 0;
      this._gaps += 1;
      if (this._gaps >= GAPS) this._down();
      return;
    }
    this._gaps = 0;
    this._dts[this._n++] = dt;
    this._sum += dt;
    if (this._n < WINDOW && !(this._sum >= WINDOW_MS && this._n >= MIN_FRAMES)) return;
    const n = this._n;
    const sorted = Array.from(this._dts.subarray(0, n)).sort((a, b) => a - b);
    this._n = 0;
    this._sum = 0;
    const p95 = sorted[Math.floor(0.95 * (n - 1))];
    this.p95 = p95;
    if (p95 > SLOW_MS) this._down();
  }
}
