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
 * A guard steps one level down when the frames come too slowly for a time. It never steps up by
 * itself. ``?look=low|medium|high`` in the page's address picks a level and stops the guard.
 * A page that draws on the CPU (no graphics driver) gets no look at all: see index.js.
 */

export const LEVELS = Object.freeze({
  low: { shadow: 1024, grass: 3500, density: 0.55, maxRatio: 1.0, samples: 2, bloom: false, paint: 2, bake: true, tree: 256, grain: 0.014 },
  medium: { shadow: 2048, grass: 12000, density: 1, maxRatio: 1.5, samples: 4, bloom: true, paint: 4, tree: 512, grain: 0.018 },
  high: { shadow: 4096, grass: 30000, density: 1, maxRatio: 2.0, samples: 4, bloom: true, paint: 4, tree: 512, grain: 0.018 },
});

const ORDER = ["low", "medium", "high"];
const SLOW_MS = 24; // a p95 frame over this for the whole window: one level down
const WINDOW = 240; // frames
const WINDOW_MS = 5000; // or this much time with MIN_FRAMES frames: a slow machine does not wait for 240
const MIN_FRAMES = 10;
const GAP_MS = 1500; // a longer interval: the page was hidden or stopped, no measure
const GAPS = 3; // but this many such intervals one after the other: the frames are that slow

/** True when the page draws on the CPU (a software renderer): the look stays off there. */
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
  constructor(apply, asked = askedLevel()) {
    this.apply = apply;
    this.fixed = Boolean(asked && asked !== "off");
    this.name = this.fixed ? asked : "medium";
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
    return true;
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
