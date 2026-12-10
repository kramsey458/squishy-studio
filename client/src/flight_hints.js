/**
 * The first flight's key hints: keycaps beside Boop, with no words (docs/RANGE.md "The flight you steer").
 *
 * - He owns the Spread: in flight a [Space] cap sits over him until he spreads. While he is spread,
 *   an [Up] cap sits over him and a [Down] cap under him until each is used.
 * - He has a booster or a rocket on his back: an [F] cap sits behind him until the first burn.
 *
 * A cap fades out when its key works, and it does not come back (one flag for each cap in the
 * browser). The caps follow him but have no part in the play: they take no pointer and no key.
 */

const SAVE_KEY = "squishy_flight_hints_v1";
const CAPS = Object.freeze(["space", "up", "down", "boost"]);
const GLYPH = Object.freeze({ space: "Space", up: "↑", down: "↓", boost: "F" });
const USED_S = 0.35; // a key held this long in flight is learnt (a tap in the pull does not count)

const CSS = `
.rg-hints{position:fixed;inset:0;pointer-events:none;z-index:12}
.rg-hint{position:absolute;transform:translate(-50%,-50%);font:800 15px/1 var(--rg-font,system-ui,sans-serif);color:#fff8ea;
  background:rgba(43,33,28,0.72);border:1.5px solid rgba(255,244,220,0.55);border-bottom-width:3px;border-radius:8px;
  padding:6px 9px;min-width:18px;text-align:center;opacity:0;transition:opacity 0.35s ease}
.rg-hint.show{opacity:1}
.rg-hint.on{background:#ffcf5a;color:#2b211c;border-color:#ffcf5a}
.rg-hint.boost{color:#ffcf8a}
`;

function storage() {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

function readDone() {
  try {
    const v = JSON.parse(storage()?.getItem(SAVE_KEY) || "null");
    return v && typeof v === "object" ? v : {};
  } catch {
    return {};
  }
}

function writeDone(done) {
  try {
    storage()?.setItem(SAVE_KEY, JSON.stringify(done));
  } catch {
    // (no storage: the caps come back in the next visit)
  }
}

export class FlightHints {
  constructor() {
    const style = document.createElement("style");
    style.textContent = CSS;
    document.head.appendChild(style);
    this.el = document.createElement("div");
    this.el.className = "rg-hints";
    this.caps = {};
    for (const k of CAPS) {
      const c = document.createElement("kbd");
      c.className = `rg-hint ${k}`;
      c.textContent = GLYPH[k];
      this.el.appendChild(c);
      this.caps[k] = c;
    }
    this.done = readDone();
    this.held = { space: 0, up: 0, down: 0, boost: 0 }; // seconds of use in this flight
  }

  /** Forget the learnt caps (the save is reset). */
  reset() {
    this.done = {};
    writeDone(this.done);
  }

  /**
   * Each frame. ``at``: Boop's centre on the page ({x, y}) or null. ``radiusPx``: his drawn radius
   * on the page (the caps sit outside it). ``dir``: his flight direction
   * on the page (+1 right, -1 left). ``spreadOwned`` / ``boostOwned``: the keys he has.
   * ``spread``, ``pitch`` (-1..1, the key), ``burn``: what the keys do now.
   */
  update(dt, { at, radiusPx = 0, minY = 24, flying, dir = 1, spreadOwned, boostOwned, spread, pitch, burn }) {
    const d = Math.max(0, Math.min(0.1, dt || 0));
    const live = Boolean(at && flying);
    if (!live) for (const k of CAPS) this.held[k] = 0;
    const use = { space: spread, up: pitch > 0.2, down: pitch < -0.2, boost: burn };
    const want = {
      space: spreadOwned && !spread,
      up: spreadOwned && spread,
      down: spreadOwned && spread,
      boost: boostOwned,
    };
    let changed = false;
    for (const k of CAPS) {
      if (live && use[k]) {
        this.held[k] += d;
        if (this.held[k] >= USED_S && !this.done[k]) {
          this.done[k] = true;
          changed = true;
        }
      }
      const c = this.caps[k];
      const show = live && want[k] && !this.done[k];
      c.classList.toggle("show", show);
      c.classList.toggle("on", show && Boolean(use[k]));
    }
    if (changed) writeDone(this.done);
    if (!live) return;
    const off = Math.max(56, radiusPx + 30); // px from his centre: outside his drawn body
    const maxY = (window.innerHeight || 800) - 24;
    const place = (k, x, y) => {
      this.caps[k].style.left = `${(at.x + x).toFixed(1)}px`;
      this.caps[k].style.top = `${Math.max(minY, Math.min(maxY, at.y + y)).toFixed(1)}px`;
    };
    place("space", 0, -off);
    place("up", 0.5 * off * dir, -off);
    place("down", 0.5 * off * dir, off);
    place("boost", -1.1 * off * dir, 0); // behind him: where the flame comes out
  }

  /** Hide all caps (the Range closes). */
  hide() {
    for (const k of CAPS) this.caps[k].classList.remove("show", "on");
  }
}
