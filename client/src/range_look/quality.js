/**
 * The Range's look: three quality levels. The style is the same on each level (one sun, one fill,
 * the same palette, grade and grain, the same world): a level changes only how fine the picture is.
 *
 * - Low: for a laptop with no separate graphics card. A smaller shadow map, less ground cover,
 *   fewer set pieces, two paint layers less on the far plates, no glow, the picture at the
 *   screen's own points (no more than 1 pixel a point).
 * - Medium: the default.
 * - High: a finer shadow map, the full ground cover, up to 2 pixels a point.
 *
 * A guard steps one level down when the frames come too slowly for a time. It never steps up by
 * itself. ``?look=low|medium|high`` in the page's address picks a level and stops the guard.
 */

export const LEVELS = Object.freeze({
  low: { shadow: 1024, grass: 3500, density: 0.55, maxRatio: 1.0, samples: 2, bloom: false, paint: 2, tree: 256, grain: 0.014 },
  medium: { shadow: 2048, grass: 12000, density: 1, maxRatio: 1.5, samples: 4, bloom: true, paint: 4, tree: 512, grain: 0.018 },
  high: { shadow: 4096, grass: 30000, density: 1, maxRatio: 2.0, samples: 4, bloom: true, paint: 4, tree: 512, grain: 0.018 },
});

const ORDER = ["low", "medium", "high"];
const SLOW_MS = 24; // a p95 frame over this for the whole window: one level down
const WINDOW = 240; // frames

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
    this._last = 0;
    this.steps = 0;
    this.apply(this.name, LEVELS[this.name]);
  }

  set(name, fixed = true) {
    if (!LEVELS[name]) return false;
    this.name = name;
    this.fixed = fixed;
    this._n = 0;
    this.apply(name, LEVELS[name]);
    return true;
  }

  /** Each frame that the Range draws, with the clock (ms). */
  tick(now) {
    const dt = now - this._last;
    this._last = now;
    if (this.fixed || !(dt > 0) || dt > 250) {
      if (dt > 250) this._n = 0; // the page was hidden or stopped: no measure
      return;
    }
    this._dts[this._n++] = dt;
    if (this._n < WINDOW) return;
    const sorted = Array.from(this._dts).sort((a, b) => a - b);
    this._n = 0;
    const p95 = sorted[Math.floor(0.95 * (WINDOW - 1))];
    this.p95 = p95;
    const i = ORDER.indexOf(this.name);
    if (p95 > SLOW_MS && i > 0) {
      this.steps += 1;
      this.set(ORDER[i - 1], false);
    }
  }
}
