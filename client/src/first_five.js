/**
 * The first five minutes of a new player (docs/worklog/first-five-1.md).
 *
 * The page opens on his track with Boop in the sling. The rest of the game comes one thing at a
 * time, each when he has done the thing before it, and each with one sign on the screen that shows
 * what to do. No tutorial screen, no wall of text.
 *
 * 1. Launch. A ghost pointer presses Boop, pulls him back and lets go (no words). The pull stops
 *    short of the pull that hurts him at the launch: a first launch never knocks him out.
 * 2. A power. The first gold flag gives a pick (client/src/track_picks.js: short cards).
 * 3. A piece. The tray shows one piece, the Bounce pad, and a gold ghost of it where he came down.
 * 4. A smash. The Glass wall comes, with its ghost in his way down. A smash pays: the money pill and
 *    the Shop come with it.
 * 5. Rooftown. The bar names the town and how far it is. When he gets there, or after many
 *    launches, the whole game opens: the room, the stages, the runs, the yards, the goals, the meters.
 *
 * A save from before this file has no first five: everything stays open for it. The state is one
 * small blob in the browser (KEY). No text or number goes over the play space.
 */

const KEY = "squishy_first_five_v1";

export const FIRST = Object.freeze({
  capPull: 0.8, // the pull cap when the server gives no hurt zone (the sling hurts him from about 0.87)
  capShare: 0.95, // with a zone: this share of the pull where the launch starts to hurt him
  shopRuns: 5, // the Shop comes after this many launches when he has smashed nothing
  openRuns: 16, // the whole game opens after this many launches when he has not reached the town
  townM: 190, // the first place when the layout gives none
  pad: "kicker", // the Bounce pad: his first piece
  glass: "w_glass", // the Glass wall: his first smash
  later: Object.freeze(["button"]), // pieces that wait for the whole game (the wires)
});

function storage() {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

function readState() {
  try {
    const v = JSON.parse(storage()?.getItem(KEY) || "null");
    return v && typeof v === "object" ? v : null;
  } catch {
    return null;
  }
}

function writeState(v) {
  try {
    storage()?.setItem(KEY, JSON.stringify(v));
  } catch {
    // no storage: the first five starts again on the next visit
  }
}

/**
 * The state of the first five. ``hasSave``: the browser has a Range save from before (an old player:
 * the first five is done for him at once).
 */
export class FirstFive {
  constructor(hasSave) {
    let v = readState();
    if (!v) v = hasSave ? { done: true, old: true } : { done: false, runs: 0, pieceRuns: 0, smashed: false };
    this.v = { runs: 0, pieceRuns: 0, smashed: false, ...v };
    this.powers = 0;
    this.pieces = [];
    this.best = 0;
    this.reached = false;
    this.openRun = false; // this session's run that opened the game (see calm)
    this.fresh = new Set(); // the controls that came now: each pulses until it is used
    writeState(this.v);
  }

  /** True while the new player is in his first five minutes. */
  get active() {
    return !this.v.done;
  }

  /** True for a player who came through the first five (he starts on his track). */
  get graduate() {
    return Boolean(this.v.done && !this.v.old);
  }

  _save() {
    writeState(this.v);
  }

  /** Each scene on his track: {powers, pieces: [keys], best, seen: [place ids], townM}. */
  sync(f) {
    this.powers = Number(f.powers) || 0;
    this.pieces = Array.isArray(f.pieces) ? f.pieces : [];
    this.best = Number(f.best) || 0;
    this.townM = Number(f.townM) || FIRST.townM;
    this.reached = (Array.isArray(f.seen) && f.seen.length > 0) || this.best >= this.townM;
  }

  /** A launch on his track came to its end: {pieces: [keys], smashed: bool, reached: bool}. */
  runEnd(f) {
    if (!this.active) return;
    const before = this.stage();
    this.v.runs += 1;
    if ((f.pieces || []).length) this.v.pieceRuns += 1;
    if (f.smashed) this.v.smashed = true;
    if (f.reached || this.v.runs >= FIRST.openRuns) this._finish();
    this._save();
    const after = this.stage();
    if (after !== before) this._news(before, after);
  }

  /**
   * True while the page stays calm: in the first five, and on the run that opened the game (the full
   * card and the meters come with his next launch, not all at once with the news).
   */
  get calm() {
    return !this.shows("all") || Boolean(this.openRun);
  }

  _finish() {
    if (this.v.done) return;
    const before = this.stage();
    this.openRun = true;
    this.v.done = true;
    this._save();
    this._news(before, "open");
  }

  /** The step now: "pull", "pad", "glass", "town", "open". */
  stage() {
    if (this.v.done) return "open";
    if (this.v.runs < 1) return "pull";
    if (this.v.pieceRuns < 1) return "pad";
    if (!this.v.smashed && this.v.runs < FIRST.shopRuns) return "glass";
    return "town";
  }

  _news(before, after) {
    const order = ["pull", "pad", "glass", "town", "open"];
    const a = order.indexOf(before);
    const b = order.indexOf(after);
    for (let i = a + 1; i <= b; i++) {
      if (order[i] === "town") this.fresh.add("shop");
      if (order[i] === "open") for (const k of ["room", "run", "stages", "goals"]) this.fresh.add(k);
    }
  }

  /** The control ``k`` was used: it stops its pulse. */
  used(k) {
    this.fresh.delete(k);
  }

  /**
   * What the page shows now. ``k``: "tray", "powers" (the powers in the bar), "shop" (the Shop and
   * the money), "town" (the town's line in the bar), "all" (everything else: the room, the stages,
   * the runs, the goals, the meters, the map, the log and the card's rows).
   */
  shows(k) {
    if (this.v.done) return k !== "town";
    const st = this.stage();
    switch (k) {
      case "tray":
        return st !== "pull";
      case "powers":
        return this.powers > 0;
      case "shop":
        return st === "town";
      case "town":
        return st === "glass" || st === "town";
      default:
        return false;
    }
  }

  /** The launch's pull cap now (1: none). ``zone``: SCENE.range.kit.launch_zone[launcher] or null. */
  cap(zone) {
    if (!this.active) return 1;
    const hurt = Number(zone?.hurt);
    if (zone && zone.whole) return 1;
    return Number.isFinite(hurt) && hurt > 0 ? Math.min(1, hurt * FIRST.capShare) : FIRST.capPull;
  }

  /**
   * The tray of now, or null for the whole tray: {only: [keys], focus: key or "", shop: bool}.
   * ``placed``: the keys on his track now.
   */
  tray(placed) {
    if (!this.active) return null;
    const st = this.stage();
    const has = (k) => (placed || []).includes(k);
    if (st === "pad") return { only: [FIRST.pad], focus: has(FIRST.pad) ? "" : FIRST.pad, shop: false };
    if (st === "glass") return { only: [FIRST.pad, "spring", FIRST.glass], focus: has(FIRST.glass) ? "" : FIRST.glass, shop: false };
    return { only: null, hide: FIRST.later, focus: "", shop: true };
  }

  /** For the checks and the pictures. */
  state() {
    return { ...this.v, stage: this.stage(), powers: this.powers, fresh: [...this.fresh] };
  }
}

/**
 * Where the gold ghost of a piece goes on his track, from the trace of his last flight (x in metres
 * from the launcher): the pad where he first came down; the glass wall where his way down passes
 * 1.4 m over the ground (he flies into it). With no trace (a reload: the trace is not saved), a
 * part of his best. Null when there is neither.
 */
export function hintSpot(key, trace, bestM = 0, last = false) {
  let land = Number(trace?.land);
  if (!Number.isFinite(land) || land <= 0) {
    if (!(bestM > 4)) return null;
    land = (last ? 0.85 : 0.6) * bestM; // (his first touch is about this part of the way on a bare flight)
    return key === FIRST.glass ? Math.max(3, land - 1.5) : land;
  }
  const pts = Array.isArray(trace?.pts) ? trace.pts : [];
  if (last && key !== FIRST.glass) {
    // His last way down: the next piece throws him on from there
    let x = null;
    for (let i = 1; i < pts.length; i++) {
      const [x0, y0] = pts[i - 1];
      const [x1, y1] = pts[i];
      if (y0 >= 0.5 && y1 < 0.5 && x1 > x0) x = x1;
    }
    return x == null ? land : Math.max(land, x);
  }
  if (key !== FIRST.glass) return land;
  let x = null;
  for (let i = 1; i < pts.length; i++) {
    const [x0, y0] = pts[i - 1];
    const [x1, y1] = pts[i];
    if (y0 >= 1.4 && y1 < 1.4 && x1 > x0) x = x0 + ((x1 - x0) * (y0 - 1.4)) / Math.max(1e-6, y0 - y1);
  }
  return x == null ? Math.max(2, land - 1.2) : x;
}

// ---- The ghost pointer of the first pull ----------------------------------------------------------

const CSS = `
.ff-hint{position:fixed;left:0;top:0;width:0;height:0;pointer-events:none;z-index:11;opacity:0;transition:opacity .3s ease}
.ff-hint.show{opacity:1}
.ff-hint svg{position:absolute;left:0;top:0;overflow:visible}
.ff-pulse{animation:ff-pulse 1.3s ease-in-out infinite}
@keyframes ff-pulse{0%,100%{box-shadow:0 0 0 0 rgba(246,185,59,.0),inset 0 0 0 2px #f6b93b}50%{box-shadow:0 0 0 6px rgba(246,185,59,.45),inset 0 0 0 2px #f6b93b}}
.mc-tile.ff-pulse{background:#fff3cf}
.ff-town{display:flex;align-items:center;gap:6px;padding:4px 10px;border-radius:999px;background:rgba(255,244,220,.12);
  color:#ffe3a3;font:700 13px/1.1 var(--rg-font,system-ui,sans-serif);white-space:nowrap}
.ff-town[hidden]{display:none}
.ff-town svg{width:18px;height:16px}
.ff-off{display:none!important}
body.ff-boot #hud-root{visibility:hidden}
`;

const CYCLE_S = 2.8; // one press, pull and let go of the ghost pointer
const POINTER =
  '<path d="M0,0 L0,23 L6,17.5 L10.5,27 L14.5,25 L10,15.5 L17.5,15.5 Z" fill="#fff8ea" stroke="#2b211c" stroke-width="1.8" stroke-linejoin="round"/>';

function ease(t) {
  const u = Math.max(0, Math.min(1, t));
  return u * u * (3 - 2 * u);
}

/**
 * The ghost pointer: it presses Boop, pulls back along the line of a good shot and lets go, and the
 * dotted path of the shot runs out ahead. It takes no pointer and no key.
 */
export class PullHint {
  constructor(doc = document) {
    if (!doc.getElementById("ff-css")) {
      const st = doc.createElement("style");
      st.id = "ff-css";
      st.textContent = CSS;
      doc.head.appendChild(st);
    }
    this.el = doc.createElement("div");
    this.el.className = "ff-hint";
    this.el.id = "ff-pull-hint";
    this.el.innerHTML =
      '<svg width="1" height="1"><line class="band" stroke="#fff8ea" stroke-width="3" stroke-linecap="round" stroke-dasharray="2 7"/>' +
      '<circle class="ring" r="22" fill="none" stroke="#f6b93b" stroke-width="3"/>' +
      '<g class="shot" fill="#fff8ea"></g><g class="ptr">' +
      POINTER +
      "</g></svg>";
    this.band = this.el.querySelector(".band");
    this.ring = this.el.querySelector(".ring");
    this.shot = this.el.querySelector(".shot");
    this.ptr = this.el.querySelector(".ptr");
    for (let i = 0; i < 9; i++) {
      const c = doc.createElementNS("http://www.w3.org/2000/svg", "circle");
      c.setAttribute("r", "3");
      this.shot.appendChild(c);
    }
    this.t = 0;
    this.on = false;
  }

  /**
   * Each frame. ``at``: Boop on the page ({x, y}) or null. ``dragPx``: the drag of the pull that it
   * shows (CSS px). ``angleDeg``: the shot's angle.
   */
  update(dt, show, at, dragPx, angleDeg = 32) {
    const on = Boolean(show && at);
    if (on !== this.on) {
      this.on = on;
      this.el.classList.toggle("show", on);
      if (on) this.t = 0;
    }
    if (!on) return;
    this.t = (this.t + dt) % CYCLE_S;
    const t = this.t;
    const a = (angleDeg * Math.PI) / 180;
    const back = [-Math.cos(a) * dragPx, Math.sin(a) * dragPx]; // the pull: down and back (page y down)
    // 0-0.4 s in to Boop, 0.4-0.55 press, 0.55-1.45 pull, 1.45-1.75 hold, 1.75 let go
    const k = t < 0.55 ? 0 : t < 1.75 ? ease((t - 0.55) / 0.9) : 1;
    const inK = ease(t / 0.4);
    const px = at.x + back[0] * k + (1 - inK) * 46;
    const py = at.y + back[1] * k + (1 - inK) * 34;
    const held = t >= 0.4 && t < 1.75;
    const gone = t >= 1.75;
    this.ptr.setAttribute("transform", `translate(${px.toFixed(1)},${py.toFixed(1)}) scale(${held ? 1.08 : 1.25})`);
    this.ptr.style.opacity = gone ? String(Math.max(0, 1 - (t - 1.75) / 0.25)) : "1";
    this.ring.setAttribute("cx", at.x.toFixed(1));
    this.ring.setAttribute("cy", at.y.toFixed(1));
    const press = t >= 0.4 && t < 0.7 ? 1 - (t - 0.4) / 0.3 : 0;
    this.ring.setAttribute("r", (18 + 10 * press).toFixed(1));
    this.ring.style.opacity = held ? "0.9" : "0";
    this.band.setAttribute("x1", at.x.toFixed(1));
    this.band.setAttribute("y1", at.y.toFixed(1));
    this.band.setAttribute("x2", px.toFixed(1));
    this.band.setAttribute("y2", py.toFixed(1));
    this.band.style.opacity = held && k > 0.02 ? "1" : "0";
    // The let go: the shot's dots run out ahead along a short arc
    const run = gone ? Math.min(1, (t - 1.75) / 0.6) : 0;
    const fade = gone ? Math.max(0, 1 - (t - 2.35) / 0.4) : 0;
    const v = dragPx * 1.6;
    [...this.shot.children].forEach((c, i) => {
      const u = (i + 1) / 9;
      const s = u * v;
      const x = at.x + Math.cos(a) * s;
      const y = at.y - Math.sin(a) * s + 0.0018 * s * s;
      c.setAttribute("cx", x.toFixed(1));
      c.setAttribute("cy", y.toFixed(1));
      c.style.opacity = u <= run ? String(fade) : "0";
    });
  }
}

/** The town's line in the bar: a house and "Rooftown 190 m" (the first place along his track). */
export function createTownChip(doc = document) {
  const e = doc.createElement("span");
  e.className = "ff-town";
  e.id = "range-ff-town";
  e.hidden = true;
  e.title = "The first place along your track";
  const txt = doc.createElement("span");
  e.innerHTML =
    '<svg viewBox="0 0 18 16"><path d="M1,15 L1,7 L5,3 L9,7 L9,15 Z M9,15 L9,5 L13,1 L17,5 L17,15 Z" fill="#e8705a" stroke="#ffe3a3" stroke-width="1.2" stroke-linejoin="round"/></svg>';
  e.append(txt);
  return {
    el: e,
    set(name, m, bestM) {
      const left = Math.max(0, Math.round(m - bestM));
      txt.textContent = `${name || "A town"} ${Math.round(m)} m${bestM > 0 && left > 0 ? ` · ${left} m to go` : ""}`;
    },
  };
}
