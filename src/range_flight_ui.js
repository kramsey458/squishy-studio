/**
 * Quiet top-bar UI helpers for long flights (Brick Viaduct & endless Open Field).
 * Lives strictly inside `.rg-strip` (inside `.rg-band`, NEVER over the play space):
 *
 * - The course map of the Brick Viaduct: a side view of the whole course in a dark strip. The
 *   ground, the launcher, the fan's lift (blue), the pier, the wall to break with the goal's mark
 *   over it, the backstop, his last flight as a dashed line in its result's colour, this flight's
 *   line, and Boop as a gold dot.
 * - The Open Field's strip: the next 180 m, with a mark each 50 m, the fans (blue), the bouncers
 *   (teal), the pads and kickers (orange), a gold flag at his best distance, and the distance pill.
 * - The free loadout (power, wings, armor): shown only at the launcher. client/src/range_look/ui.js
 *   puts it in the loadout panel, so the bar stays calm.
 * - The same side map for a short stage whose start view hides its first goal (``stageRow``:
 *   range_logic START.capZoom, 2026-12-08), with each goal marked: a ring in the goal's colour,
 *   full when he met it in this run.
 *
 * The colours are the family's (client/src/range_look/ui_css.js UI) and the flight pieces' own.
 */

import { UI } from "./range_look/ui_css.js";
import { fmtDistance } from "./range_far.js";

/** The Far Field's bands on the strip (docs/RANGE.md "The Far Field"). */
const FAR_COL = Object.freeze({ pond: "#3d9be9", meadow: "#22b3a6", ice: "#d6f1ff", hills: "#ff7fb0", catcher: "#e2433a" });

/** The map's marks in CSS px. */
const MAP = Object.freeze({ padX: 14, groundUp: 8, topDown: 5, dot: 4, font: '700 9px ui-rounded,"Segoe UI",system-ui,sans-serif' });
const alpha = (hex, a) => {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
};

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

/**
 * The Open Field's distance and best in the top bar: one truth with the card (2026-12-08: the bar
 * counted on to 88 m while the card said 28 m, and a knocked-out run set the best). In the flight the
 * run's farthest point so far (``runMax``, m from the launch); after the run the run's own distance
 * (``lastDistM``, SCENE last_run.measures.distance_m: where he came to rest); before the launch 0.
 * The best is the server's (``bestM``: whole runs only), with the flight's distance on top of it
 * unless this run is hurt (``hurt``: a part gave out).
 */
export function fieldBar({ phase, runMax, lastDistM, bestM, hurt }) {
  const best = Math.max(0, Number(bestM) || 0);
  if (phase !== "flight" && phase !== "tally") return { d: 0, b: best };
  let d = Math.max(0, Number(runMax) || 0);
  if (phase === "tally" && Number.isFinite(Number(lastDistM))) d = Math.max(0, Number(lastDistM));
  return { d, b: hurt ? best : Math.max(best, d) };
}

export class FlightTopBar {
  /**
   * @param {{send: (cmd: object) => void}} deps
   */
  constructor({ send }) {
    this.send = send;
    this.trail = [];
    this.ghostTrail = [];
    this.ghostTone = "soft";
    this.course = null;
    this.stageRow = null; // a short stage's row when its start hides its goal: the side map shows it
    this.runMax = 0; // the run's farthest point (m from the launch): fieldBar

    // 1. Quiet Course Map / Ahead-Scanner canvas inside top bar
    this.mapWrap = el("div", "rg-map-wrap");
    this.mapWrap.hidden = true;
    this.canvas = el("canvas", "rg-map-cv");
    this.mapWrap.appendChild(this.canvas);
    this.ctx = this.canvas.getContext("2d");
    this._cw = 0; // the canvas in CSS px (the bar gives it its width)
    this._ch = 0;

    // 2. Open Field Distance & Best pill inside top bar
    this.distPill = el("div", "rg-dist");
    this.distPill.id = "range-field-dist";
    this.distPill.hidden = true;
    this.distNow = el("b", "", "0 m");
    this.distBest = el("span", "", "Best 0 m");
    this.distHigh = el("span", "rg-dist-high", ""); // his height, only when he is high
    this.distHigh.hidden = true;
    this.distPill.append(this.distNow, this.distHigh, this.distBest);

    // 2b. The Far Field's two body moves: a calm chip for each key, lit while the key is down
    this.moves = el("div", "rg-moves");
    this.moves.id = "range-far-moves";
    this.moves.hidden = true;
    const chip = (key, word) => {
      const c = el("span", "rg-move");
      c.append(el("kbd", "", key), document.createTextNode(` ${word}`));
      this.moves.appendChild(c);
      return c;
    };
    this.moveSpread = chip("Space", "Spread");
    // The tip of the steered flight (server/range_pilot.py): Up and Down tip his nose. Each also spreads him.
    this.movePitch = chip("\u2191\u2193", "Tip");
    // The booster: F (or Right) held burns it. A small tank in the chip drains with the fuel.
    this.moveBoost = chip("F", "Boost");
    this.fuelBar = el("span", "rg-fuel");
    this.fuelFill = el("i", "");
    this.fuelBar.appendChild(this.fuelFill);
    this.moveBoost.appendChild(this.fuelBar);
    this.moveBoost.hidden = true;
    this._boostOwned = false;
    this._rocketNow = false;
    // A is the ball on a stage and on the Far Field (there it is the server's TENSE): he pops off each
    // surface while it is down. S is the brace, on a stage only (server/range_acts.py).
    this.moveTense = chip("A", "Ball");
    this.moveCurl = chip("A", "Ball");
    this.moveBrace = chip("S", "Brace");
    // The air key, on a stage and on the Far Field (server/body2_air.py): hold to puff him up,
    // release to blow the air out (input.js sends it)
    this.movePuff = chip("D", "Balloon");
    this.far = null; // the Far Field's layout (range_far.js makeFarLayout), or null

    // 3. Compact Free Loadout strip (shown ONLY at the launcher on free courses, hidden in flight)
    this.loadout = el("div", "rg-loadout");
    this.loadout.id = "range-free-loadout";
    this.loadout.hidden = true;

    this._powerBtns = [];
    this._wingBtns = [];
    this._armorBtns = [];

    const mkGrp = (lbl, items, store, onClick) => {
      const g = el("div", "rg-lgrp");
      g.appendChild(el("span", "rg-llbl", lbl));
      for (const it of items) {
        const b = el("button", "rg-lbtn", it.label);
        b.type = "button";
        b.id = it.id;
        b.addEventListener("click", () => onClick(it.value));
        g.appendChild(b);
        store.push({ btn: b, value: it.value });
      }
      this.loadout.appendChild(g);
    };

    mkGrp(
      "Power",
      [
        { label: "Low", value: 1, id: "btn-loadout-pow-1" },
        { label: "Mid", value: 2, id: "btn-loadout-pow-2" },
        { label: "High", value: 3, id: "btn-loadout-pow-3" },
      ],
      this._powerBtns,
      (v) => this._setPower(v)
    );
    mkGrp(
      "Wings",
      [
        { label: "Bare", value: 0, id: "btn-loadout-wing-0" },
        { label: "Paper", value: 1, id: "btn-loadout-wing-1" },
        { label: "Glider", value: 2, id: "btn-loadout-wing-2" },
      ],
      this._wingBtns,
      (v) => this.send({ cmd: "range_kit", glide: v })
    );
    mkGrp(
      "Armor",
      [
        { label: "None", value: 0, id: "btn-loadout-arm-0" },
        { label: "Light", value: 1, id: "btn-loadout-arm-1" },
        { label: "Heavy", value: 2, id: "btn-loadout-arm-2" },
      ],
      this._armorBtns,
      (v) => this.send({ cmd: "range_kit", helmet: v, kneepads: v, chestpad: v })
    );

    this._launcher = "cannon";
  }

  _setPower(tier) {
    if (this._launcher === "sling") {
      // Sling tiers: T1=1 (22 m/s), T2=2 (26 m/s), T3=3 (Long 30 m/s)
      this.send({ cmd: "range_kit", sling: tier });
    } else {
      this.send({ cmd: "range_kit", cannon: tier });
    }
  }

  setCourse(courseRow) {
    if (this.course?.key !== courseRow?.key) {
      this.course = courseRow || null;
      this.trail = [];
      this.ghostTrail = [];
    }
  }

  onFlightStart() {
    this.trail = [];
    this.runMax = 0;
  }

  onRunEnd(result) {
    if (this.trail.length >= 2) {
      this.ghostTrail = this.trail.slice();
      this.ghostTone = result === "clear" ? "clear" : result === "ko" || result === "pop" ? "hurt" : "soft";
    }
  }

  syncState({ freeKit, phase, launcher, kit, glide, courseRow, stageRow, bestM, goalM = 0, lastDistM, hurt }) {
    this._launcher = launcher || "cannon";
    this.stageRow = courseRow ? null : stageRow || null;
    this.setCourse(courseRow || this.stageRow);
    const isField = Boolean(courseRow?.endless);
    const showMap = Boolean(courseRow?.course_map || this.stageRow);
    this.mapWrap.hidden = !showMap;
    this.distPill.hidden = !isField;
    // Free loadout strip shown ONLY at launcher, hidden during flight & tally
    this.loadout.hidden = !(freeKit && phase === "room");
    if (isField) {
      const t = fieldBar({ phase, runMax: this.runMax, lastDistM, bestM, hurt });
      this.distNow.textContent = fmtDistance(t.d);
      // A run's distance challenge: its goal, not his track's best (a run lends a bare track)
      this.distBest.textContent = goalM > 0 ? `Goal ${fmtDistance(goalM)}` : `Best ${fmtDistance(t.b)}`;
    }
    // At the launcher too: a new player reads the keys before the first flight (a short one).
    // The Far Field shows its two moves. There the chips say "In flight" at the launcher, as its
    // keys work only in the air. A stage shows its three poses (a pose key works in the pull too).
    const farMoves = Boolean(isField && this.far);
    this.moves.hidden = !(phase === "flight" || phase === "room");
    this.moves.classList.toggle("ready", farMoves && phase !== "flight");
    // A chip shows only for a pose that he owns (the Moves shelf of the shop; the kit's tiers)
    const has = (k) => !kit?.tiers || kit.tiers[k] === undefined || Number(kit.tiers[k]) >= 1;
    this.moveSpread.hidden = !has("pose_spread");
    this.movePitch.hidden = !has("pose_spread");
    // The booster's chip: the kit's booster on the Far Field, or a rocket on his back (setPilot)
    this._boostOwned = Boolean(farMoves && Number(kit?.tiers?.booster ?? 0) >= 1);
    this.moveBoost.hidden = !this._boostOwned && !this._rocketNow;
    this.moveCurl.hidden = farMoves || !has("pose_ball");
    this.moveBrace.hidden = farMoves || !has("pose_brace");
    this.moveTense.hidden = !farMoves || !has("pose_ball");
    this.movePuff.hidden = !has("pose_air");
    // No move that he owns: no chips, and no "In flight" word with nothing after it
    if (![...this.moves.children].some((c) => !c.hidden)) this.moves.hidden = true;
    if (!this.loadout.hidden && kit) {
      const tiers = kit.tiers || {};
      const powNow = launcher === "sling" ? Number(kit.sling_level ?? tiers.sling ?? 0) : Number(tiers.cannon ?? 0);
      const armNow = Math.min(Number(tiers.helmet ?? 0), Number(tiers.chestpad ?? 0), Number(tiers.kneepads ?? 0));
      for (const b of this._powerBtns) b.btn.classList.toggle("on", b.value === powNow);
      for (const b of this._wingBtns) b.btn.classList.toggle("on", b.value === Number(glide ?? kit.glide ?? 0));
      for (const b of this._armorBtns) b.btn.classList.toggle("on", b.value === armNow);
    }
  }

  /** Record Boop position and redraw the quiet top-bar side map / ahead scanner. */
  /** The Far Field's layout (null: no Far Field), for the strip and the chips. */
  setFar(layout) {
    this.far = layout || null;
  }

  /** The body moves that the player holds now: the chips light. */
  setMoves(spread, tense) {
    this.moveSpread.classList.toggle("on", Boolean(spread));
    this.moveTense.classList.toggle("on", Boolean(tense));
  }

  /**
   * The steered flight of the drawn snapshot (protocol.js decodeRangePilotExt), or null: the tip
   * chip lights while a tip key is down and goes red in a stall. The tank drains with the fuel.
   */
  setPilot(p, phase) {
    const flying = phase === "flight";
    this.movePitch.classList.toggle("on", Boolean(p?.pitchKey) && flying);
    this.movePitch.classList.toggle("stall", Boolean(p && p.stall > 0.35) && flying);
    const rocket = Boolean(p?.booster);
    if (rocket !== Boolean(this._rocketNow)) {
      this._rocketNow = rocket;
      this.moveBoost.hidden = !this._boostOwned && !rocket;
    }
    const fuel = p ? Math.max(0, Math.min(1, p.fuel)) : this._boostOwned ? 1 : 0;
    this.fuelFill.style.transform = `scaleX(${fuel.toFixed(3)})`;
    this.moveBoost.classList.toggle("on", Boolean(p?.burn) && flying);
    this.moveBoost.classList.toggle("low", Boolean(p?.booster) && fuel > 0 && fuel < 0.25);
    this.moveBoost.classList.toggle("empty", Boolean(p) && flying && fuel <= 0);
  }

  /** The air key is down now: its chip lights. */
  setAir(on) {
    this.movePuff.classList.toggle("on", Boolean(on));
  }

  /** The poses that the player holds now on a stage: one chip lights (the spread wins, then the brace). */
  setActs(spread, curl, brace) {
    this.moveSpread.classList.toggle("on", Boolean(spread));
    this.moveBrace.classList.toggle("on", Boolean(brace) && !spread);
    this.moveCurl.classList.toggle("on", Boolean(curl) && !brace && !spread);
  }

  drawFrame({ courseRow, rigX, rigY, com, phase, broken, met, bestM, goalM = 0, lastDistM, hurt, zoom = 1, caught = null }) {
    const stage = courseRow?.course_map ? null : this.stageRow;
    if (stage) courseRow = stage;
    // (the distance runs on also with no map: the first five hides the map, not the metres)
    if (!courseRow || (this.mapWrap.hidden && !courseRow.endless)) return;
    const rx = (Number(com?.[0]) || rigX) - rigX;
    const ry = Math.max(0, (Number(com?.[1]) || rigY) - rigY);
    if (courseRow.endless) {
      if (phase === "flight") this.runMax = Math.max(Number(this.runMax) || 0, rx);
      const t = fieldBar({ phase, runMax: this.runMax, lastDistM, bestM, hurt });
      this.distNow.textContent = fmtDistance(t.d);
      // A run's distance challenge: its goal, not his track's best (a run lends a bare track)
      this.distBest.textContent = goalM > 0 ? `Goal ${fmtDistance(goalM)}` : `Best ${fmtDistance(t.b)}`;
      // His height shows only when the ground is out of the picture
      const high = phase === "flight" && this.far && ry > 40;
      if (this.distHigh.hidden === high) this.distHigh.hidden = !high;
      if (high) this.distHigh.textContent = `${fmtDistance(ry)} up`;
      if (!this.mapWrap.hidden) this._drawFieldScanner(courseRow, rx, ry, phase, t.b, Math.max(1, Number(zoom) || 1), caught);
      return;
    }
    if (phase === "flight") {
      const last = this.trail[this.trail.length - 1];
      if (!last || Math.hypot(rx - last[0], ry - last[1]) > 1.2) this.trail.push([rx, ry]);
    }
    this._drawViaductMap(courseRow, rx, ry, broken || [], stage ? met || [] : null);
  }

  /** Fit the canvas to its place in the bar (sharp on a dense screen). Returns its size in CSS px. */
  _fit() {
    const w = Math.round(this.canvas.clientWidth) || 220;
    const h = Math.round(this.canvas.clientHeight) || 34;
    const dpr = Math.min(3, Math.max(1, (typeof window !== "undefined" && window.devicePixelRatio) || 1));
    if (w !== this._cw || h !== this._ch || this._dpr !== dpr) {
      this._cw = w;
      this._ch = h;
      this._dpr = dpr;
      this.canvas.width = Math.round(w * dpr);
      this.canvas.height = Math.round(h * dpr);
    }
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.ctx.clearRect(0, 0, w, h);
    return [w, h];
  }

  /** The ground with a short mark each ``step`` m from ``m0`` to ``m1``. */
  _ground(g, mx, W, gy, m0, m1, step, label) {
    g.strokeStyle = alpha(UI.chalk, 0.34);
    g.lineWidth = 1.5;
    g.beginPath();
    g.moveTo(4, gy + 0.75);
    g.lineTo(W - 4, gy + 0.75);
    g.stroke();
    g.fillStyle = alpha(UI.chalk, 0.4);
    g.font = MAP.font;
    g.textBaseline = "top";
    for (let m = Math.ceil(m0 / step) * step; m <= m1; m += step) {
      if (m <= 0) continue;
      const x = Math.round(mx(m)) + 0.5;
      g.fillRect(x - 0.5, gy + 1.5, 1, 3);
      if (label && m % (2 * step) === 0 && x < W - 30) g.fillText(String(m), x + 3, 3);
    }
  }

  /** A fan: its lift as a column that fades with height, on a blue base. */
  _fan(g, x0, x1, yTop, gy) {
    const w = Math.max(5, x1 - x0);
    const grad = g.createLinearGradient(0, gy, 0, yTop);
    grad.addColorStop(0, alpha(UI.lift, 0.62));
    grad.addColorStop(1, alpha(UI.lift, 0.06));
    g.fillStyle = grad;
    g.fillRect(x0, yTop, w, gy - yTop);
    g.fillStyle = UI.lift;
    g.fillRect(x0, gy - 2.5, w, 3);
  }

  /** Boop: a gold dot with an ink edge. */
  _dot(g, x, y) {
    g.fillStyle = UI.ink;
    g.beginPath();
    g.arc(x, y, MAP.dot + 1.6, 0, Math.PI * 2);
    g.fill();
    g.fillStyle = UI.gold;
    g.beginPath();
    g.arc(x, y, MAP.dot, 0, Math.PI * 2);
    g.fill();
  }

  _line(g, pts, mx, my) {
    g.beginPath();
    pts.forEach(([x, y], i) => (i === 0 ? g.moveTo(mx(x), my(y)) : g.lineTo(mx(x), my(y))));
    g.stroke();
  }

  /** ``met``: a short stage's goals met in this run (its goals are marked), or null (a long course). */
  _drawViaductMap(row, bx, by, broken, met = null) {
    const g = this.ctx;
    const [W, H] = this._fit();
    const maxX = Number(row.size?.[0] || 165);
    const maxY = Number(row.size?.[1] || 26);
    const gy = H - MAP.groundUp;
    const mx = (x) => MAP.padX + (Math.max(0, Math.min(maxX, x)) / maxX) * (W - 2 * MAP.padX);
    const my = (y) => gy - (Math.max(0, Math.min(maxY, y)) / maxY) * (gy - MAP.topDown);

    for (const o of row.objects || []) {
      if (o.kind !== "fan") continue;
      const r = o.radius || 4.5;
      this._fan(g, mx(o.x - r), mx(o.x + r), my(o.height || 20), gy);
    }
    this._ground(g, mx, W, gy, 0, maxX, 25, false);
    // The launcher: a chalk post at the start
    g.fillStyle = alpha(UI.chalk, 0.8);
    g.fillRect(mx(0) - 1.5, gy - 7, 3, 7);

    // The pieces: the wall to break in brick red, a pad in orange, the rest (the pier, the cap, the backstop) quiet
    let goal = null;
    g.lineCap = "round";
    for (const pc of row.pieces || []) {
      const isWall = pc.kind === "barrier";
      if (isWall && broken.includes(pc.key)) continue;
      const px = Number(pc.pos[0]);
      const py = Number(pc.pos[1]);
      const L = Number(pc.length) || 1;
      const a = Number(pc.angle) || 0;
      const dx = 0.5 * L * Math.cos(a);
      const dy = 0.5 * L * Math.sin(a);
      g.strokeStyle = isWall ? UI.brick : pc.kind === "pad" ? UI.bounce : alpha(UI.mute, 0.75);
      g.lineWidth = isWall ? 5 : 3.2;
      g.beginPath();
      g.moveTo(mx(px - dx), my(py - dy));
      g.lineTo(mx(px + dx), my(py + dy));
      g.stroke();
      // A short stage's goal: a ring at its middle in its colour (full when met in this run)
      if (met && Number(pc.params?.need_n) > 0) {
        const col = isWall ? UI.goalWall : UI.goalMark;
        g.strokeStyle = col;
        g.lineWidth = 4;
        g.beginPath();
        g.moveTo(mx(px - dx), my(py - dy));
        g.lineTo(mx(px + dx), my(py + dy));
        g.stroke();
        g.fillStyle = met.includes(pc.key) ? col : UI.inkDeep;
        g.lineWidth = 2;
        g.beginPath();
        g.arc(mx(px), my(py), 5, 0, Math.PI * 2);
        g.fill();
        g.stroke();
      } else if (!met && isWall) {
        const top = Math.max(py - dy, py + dy);
        if (!goal || top > goal[1]) goal = [px, top];
      }
    }
    g.lineCap = "butt";
    // The goal's mark over the wall: a chalk ring with the goal's red in it
    if (goal) {
      const x = mx(goal[0]);
      const y = Math.max(MAP.topDown + 5.5, my(goal[1]) - 9);
      g.strokeStyle = UI.chalk;
      g.lineWidth = 1.8;
      g.beginPath();
      g.arc(x, y, 4.8, 0, Math.PI * 2);
      g.stroke();
      g.fillStyle = UI.hurt;
      g.beginPath();
      g.arc(x, y, 2.3, 0, Math.PI * 2);
      g.fill();
    }

    // His last flight: a dashed line in its result's colour
    if (this.ghostTrail.length >= 2) {
      g.strokeStyle = this.ghostTone === "clear" ? alpha(UI.go, 0.9) : this.ghostTone === "hurt" ? alpha(UI.hurt, 0.9) : alpha(UI.mute, 0.7);
      g.lineWidth = 1.5;
      g.setLineDash([3, 3]);
      this._line(g, this.ghostTrail, mx, my);
      g.setLineDash([]);
    }
    // This flight
    if (this.trail.length >= 2) {
      g.strokeStyle = UI.chalk;
      g.lineWidth = 2;
      g.lineJoin = "round";
      this._line(g, this.trail, mx, my);
    }
    this._dot(g, mx(bx), my(by));
  }

  _drawFieldScanner(row, bx, by, phase, bestM = 0, zoom = 1, caught = null) {
    const g = this.ctx;
    const [W, H] = this._fit();
    // The Far Field: the strip looks farther as the view grows with his speed
    const far = this.far;
    const k = far ? zoom : 1;
    const spanX = 180 * k;
    const xLeft = Math.max(-10, bx - 22 * k);
    const maxY = 28 * k;
    const gy = H - MAP.groundUp;
    const mx = (x) => MAP.padX + ((x - xLeft) / spanX) * (W - 2 * MAP.padX);
    const my = (y) => gy - (Math.max(0, Math.min(maxY, y)) / maxY) * (gy - MAP.topDown);
    const wOf = (m) => (m / spanX) * (W - 2 * MAP.padX);

    const startX = Number(row.field_start_x_m || 40);
    const secLen = Number(row.field_section_m || 120);
    const tpls = row.field_templates || [];
    const marks = [];
    const secMax = far && row.field_sections != null && Number(row.field_sections) >= 0 ? Number(row.field_sections) - 1 : Infinity; // the yard (none on his track)
    if (far) {
      // The ground's bands, the chimneys and the catchers that come
      for (const bd of far.bandsBetween(xLeft, xLeft + spanX)) {
        const col = FAR_COL[bd.kind];
        if (!col) continue;
        const x0 = Math.max(MAP.padX - 8, mx(Math.max(bd.x0, xLeft)));
        const x1 = Math.min(W - 4, mx(Math.min(bd.x1, xLeft + spanX)));
        if (x1 <= x0) continue;
        g.fillStyle = col;
        if (bd.kind === "hills") {
          // The jelly: a row of soft humps
          g.globalAlpha = 0.8;
          g.beginPath();
          g.moveTo(x0, gy);
          const n = Math.max(1, Math.round((x1 - x0) / 9));
          for (let i = 0; i < n; i++) {
            const a = x0 + ((x1 - x0) * i) / n;
            const b = x0 + ((x1 - x0) * (i + 1)) / n;
            g.quadraticCurveTo(0.5 * (a + b), gy - 9, b, gy);
          }
          g.closePath();
          g.fill();
          g.globalAlpha = 1;
        } else g.fillRect(x0, gy - (bd.kind === "pond" ? 1 : 3), x1 - x0, bd.kind === "pond" ? 4 : 3.5);
      }
      for (const ch of far.chimneysBetween(xLeft, xLeft + spanX)) this._fan(g, mx(ch.x0), mx(ch.x1), my(ch.top), gy);
      for (const c of far.catchersBetween(xLeft, xLeft + spanX)) {
        const used = Boolean(caught && caught.has(`${c.lap}:${c.idx}`));
        const x = mx(c.x);
        const y0 = my(c.y + c.r);
        const y1 = Math.max(y0 + 5, my(Math.max(0, c.y - c.r)));
        g.strokeStyle = used ? alpha(UI.chalk, 0.3) : FAR_COL.catcher;
        g.lineWidth = 2.5;
        g.beginPath();
        g.moveTo(x, y0);
        g.lineTo(x, y1);
        g.stroke();
        g.fillStyle = used ? alpha(UI.chalk, 0.3) : UI.gold;
        g.beginPath();
        g.arc(x, y0 - 2.5, 2.5, 0, Math.PI * 2);
        g.fill();
      }
      for (const lm of far.landmarksBetween(xLeft, xLeft + spanX)) {
        // A landmark: a gold diamond on the ground
        const x = mx(lm.d);
        g.fillStyle = UI.gold;
        g.beginPath();
        g.moveTo(x, gy - 9);
        g.lineTo(x + 4, gy - 5);
        g.lineTo(x, gy - 1);
        g.lineTo(x - 4, gy - 5);
        g.closePath();
        g.fill();
      }
    }
    if (tpls.length > 0) {
      const s0 = Math.max(0, Math.floor((xLeft - startX) / secLen));
      const s1 = Math.min(secMax, Math.ceil((xLeft + spanX - startX) / secLen));
      for (let sec = s0; sec <= s1; sec++) {
        const baseX = startX + sec * secLen;
        const tpl = tpls[sec % tpls.length];
        for (const o of tpl.objects || []) {
          const ox = baseX + Number(o.x || 0);
          if (o.kind === "fan") {
            const r = Number(o.radius || 5.5);
            this._fan(g, mx(ox - r), mx(ox + r), my(o.height || 26), gy);
          } else if (o.kind === "bouncer") {
            const hx = Number(o.half_x || 3.5);
            marks.push([UI.skip, mx(ox - hx), Math.max(5, wOf(2 * hx)), 0]);
          }
        }
        for (const pc of tpl.pieces || []) {
          const px = baseX + Number(pc.pos[0]);
          const L = Number(pc.length) || 4;
          marks.push([UI.bounce, mx(px - 0.5 * L), Math.max(4, wOf(L)), pc.kind === "pad" ? 0 : 1]);
        }
      }
    }
    // The marks under the strip: each 50 m, and wider as the strip looks farther
    const tick = [50, 100, 250, 500, 1000, 2500, 5000].find((v) => spanX / v <= 5) || 10000;
    this._ground(g, mx, W, gy, xLeft, xLeft + spanX, far ? tick : 50, !far);
    for (const [col, x, w, ramp] of marks) {
      g.fillStyle = col;
      if (ramp) {
        // A kicker: a small ramp
        g.beginPath();
        g.moveTo(x, gy);
        g.lineTo(x + w, gy);
        g.lineTo(x + w, gy - 6);
        g.closePath();
        g.fill();
      } else g.fillRect(x, gy - 3.5, w, 4);
    }
    // His best distance: a gold flag
    const best = Number(bestM) || 0;
    if (best > 5 && best > xLeft + 2 && best < xLeft + spanX) {
      const x = Math.round(mx(best)) + 0.5;
      g.strokeStyle = UI.gold;
      g.lineWidth = 1.5;
      g.beginPath();
      g.moveTo(x, gy);
      g.lineTo(x, MAP.topDown + 1);
      g.stroke();
      g.fillStyle = UI.gold;
      g.beginPath();
      g.moveTo(x, MAP.topDown + 1);
      g.lineTo(x + 7, MAP.topDown + 4);
      g.lineTo(x, MAP.topDown + 7);
      g.closePath();
      g.fill();
    }
    this._dot(g, mx(bx), my(by));
  }
}
