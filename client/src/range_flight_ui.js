/**
 * Quiet top-bar UI helpers for long flights (Brick Viaduct & endless Open Field).
 * Lives strictly inside `.rg-strip` (inside `.rg-band`, NEVER over the play space):
 *
 * - Side-view Course Map canvas for Brick Viaduct (165 m profile: pier, fan, brick wall + cap,
 *   backstop, last-run ghost arc, live Boop dot + trail).
 * - Rolling 180 m Ahead-Scanner canvas + Distance/Best readout for Open Field.
 * - Compact Free Loadout strip shown ONLY at the launcher (`phase === "room"`), hidden in flight.
 * - The same side map for a short stage whose start view hides its first goal (``stageRow``:
 *   range_logic START.capZoom, 2026-12-08), with each goal marked.
 */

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
    this.canvas.width = 220;
    this.canvas.height = 34;
    this.mapWrap.appendChild(this.canvas);
    this.ctx = this.canvas.getContext("2d");

    // 2. Open Field Distance & Best pill inside top bar
    this.distPill = el("div", "rg-dist");
    this.distPill.id = "range-field-dist";
    this.distPill.hidden = true;
    this.distNow = el("b", "", "0 m");
    this.distBest = el("span", "", "Best 0 m");
    this.distPill.append(this.distNow, this.distBest);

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
        { label: "T1", value: 1, id: "btn-loadout-pow-1" },
        { label: "T2", value: 2, id: "btn-loadout-pow-2" },
        { label: "T3", value: 3, id: "btn-loadout-pow-3" },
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
        { label: "0", value: 0, id: "btn-loadout-arm-0" },
        { label: "1", value: 1, id: "btn-loadout-arm-1" },
        { label: "2", value: 2, id: "btn-loadout-arm-2" },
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

  syncState({ freeKit, phase, launcher, kit, glide, courseRow, stageRow, bestM, lastDistM, hurt }) {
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
      this.distNow.textContent = `${Math.round(t.d)} m`;
      this.distBest.textContent = `Best ${Math.round(t.b)} m`;
    }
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
  drawFrame({ courseRow, rigX, rigY, com, phase, broken, met, bestM, lastDistM, hurt }) {
    const stage = courseRow?.course_map ? null : this.stageRow;
    if (stage) courseRow = stage;
    if (!courseRow || this.mapWrap.hidden) return;
    const rx = (Number(com?.[0]) || rigX) - rigX;
    const ry = Math.max(0, (Number(com?.[1]) || rigY) - rigY);
    if (courseRow.endless) {
      if (phase === "flight") this.runMax = Math.max(Number(this.runMax) || 0, rx);
      const t = fieldBar({ phase, runMax: this.runMax, lastDistM, bestM, hurt });
      this.distNow.textContent = `${Math.round(t.d)} m`;
      this.distBest.textContent = `Best ${Math.round(t.b)} m`;
      this._drawFieldScanner(courseRow, rx, ry, phase);
      return;
    }
    if (phase === "flight") {
      const last = this.trail[this.trail.length - 1];
      if (!last || Math.hypot(rx - last[0], ry - last[1]) > 1.2) this.trail.push([rx, ry]);
    }
    this._drawViaductMap(courseRow, rx, ry, broken || [], stage ? met || [] : null);
  }

  /** ``met``: a short stage's goals met in this run (its goals are marked), or null (a long course). */
  _drawViaductMap(row, bx, by, broken, met = null) {
    const g = this.ctx;
    const W = this.canvas.width;
    const H = this.canvas.height;
    const maxX = Number(row.size?.[0] || 165);
    const maxY = Number(row.size?.[1] || 26);
    const mx = (x) => 6 + (Math.max(0, Math.min(maxX, x)) / maxX) * (W - 12);
    const my = (y) => H - 4 - (Math.max(0, Math.min(maxY, y)) / maxY) * (H - 8);

    g.clearRect(0, 0, W, H);
    // Ground line
    g.strokeStyle = "rgba(24,34,52,0.22)";
    g.lineWidth = 1;
    g.beginPath();
    g.moveTo(4, H - 3.5);
    g.lineTo(W - 4, H - 3.5);
    g.stroke();

    // Updraft fan column
    for (const o of row.objects || []) {
      if (o.kind !== "fan") continue;
      const x0 = mx(o.x - (o.radius || 4.5));
      const x1 = mx(o.x + (o.radius || 4.5));
      const yTop = my(o.height || 20);
      g.fillStyle = "rgba(14,165,233,0.24)";
      g.fillRect(x0, yTop, Math.max(4, x1 - x0), my(0) - yTop);
    }

    // Pieces (pier, bricks, cap, backstop)
    for (const pc of row.pieces || []) {
      if (pc.kind === "barrier" && broken.includes(pc.key)) continue;
      const px = Number(pc.pos[0]);
      const py = Number(pc.pos[1]);
      const L = Number(pc.length) || 1;
      const a = Number(pc.angle) || 0;
      const dx = 0.5 * L * Math.cos(a);
      const dy = 0.5 * L * Math.sin(a);
      g.strokeStyle = pc.kind === "barrier" ? "#d9431f" : "#475569";
      g.lineWidth = pc.kind === "barrier" ? 3 : 2;
      g.beginPath();
      g.moveTo(mx(px - dx), my(py - dy));
      g.lineTo(mx(px + dx), my(py + dy));
      g.stroke();
      // A short stage's goal: a ring at its middle in its colour (filled when met in this run)
      if (met && Number(pc.params?.need_n) > 0) {
        const col = pc.kind === "barrier" ? "#d9431f" : "#d97706";
        g.strokeStyle = col;
        g.lineWidth = pc.kind === "barrier" ? 3 : 3.2;
        g.beginPath();
        g.moveTo(mx(px - dx), my(py - dy));
        g.lineTo(mx(px + dx), my(py + dy));
        g.stroke();
        g.lineWidth = 1.8;
        g.beginPath();
        g.arc(mx(px), my(py), 5, 0, Math.PI * 2);
        g.stroke();
        if (met.includes(pc.key)) {
          g.fillStyle = col;
          g.fill();
        }
      }
    }

    // Previous run ghost arc
    if (this.ghostTrail.length >= 2) {
      g.strokeStyle = this.ghostTone === "clear" ? "rgba(22,163,74,0.45)" : this.ghostTone === "hurt" ? "rgba(220,38,38,0.4)" : "rgba(100,116,139,0.45)";
      g.lineWidth = 1.4;
      g.beginPath();
      this.ghostTrail.forEach(([x, y], i) => (i === 0 ? g.moveTo(mx(x), my(y)) : g.lineTo(mx(x), my(y))));
      g.stroke();
    }

    // Live trail
    if (this.trail.length >= 2) {
      g.strokeStyle = "#1d4ed8";
      g.lineWidth = 1.8;
      g.beginPath();
      this.trail.forEach(([x, y], i) => (i === 0 ? g.moveTo(mx(x), my(y)) : g.lineTo(mx(x), my(y))));
      g.stroke();
    }

    // Boop live dot
    g.fillStyle = "#ec4899";
    g.beginPath();
    g.arc(mx(bx), my(by), 3.2, 0, Math.PI * 2);
    g.fill();
  }

  _drawFieldScanner(row, bx, by, phase) {
    const g = this.ctx;
    const W = this.canvas.width;
    const H = this.canvas.height;
    const spanX = 180;
    const xLeft = Math.max(-10, bx - 22);
    const maxY = 28;
    const mx = (x) => 4 + ((x - xLeft) / spanX) * (W - 8);
    const my = (y) => H - 4 - (Math.max(0, Math.min(maxY, y)) / maxY) * (H - 8);

    g.clearRect(0, 0, W, H);
    g.strokeStyle = "rgba(24,34,52,0.22)";
    g.lineWidth = 1;
    g.beginPath();
    g.moveTo(4, H - 3.5);
    g.lineTo(W - 4, H - 3.5);
    g.stroke();

    const startX = Number(row.field_start_x_m || 40);
    const secLen = Number(row.field_section_m || 120);
    const tpls = row.field_templates || [];
    if (tpls.length > 0) {
      const s0 = Math.max(0, Math.floor((xLeft - startX) / secLen));
      const s1 = Math.ceil((xLeft + spanX - startX) / secLen);
      for (let sec = s0; sec <= s1; sec++) {
        const baseX = startX + sec * secLen;
        const tpl = tpls[sec % tpls.length];
        for (const o of tpl.objects || []) {
          const ox = baseX + Number(o.x || 0);
          if (o.kind === "fan") {
            const r = Number(o.radius || 5.5);
            const x0 = mx(ox - r);
            const x1 = mx(ox + r);
            g.fillStyle = "rgba(14,165,233,0.28)";
            g.fillRect(x0, my(o.height || 26), Math.max(4, x1 - x0), my(0) - my(o.height || 26));
          } else if (o.kind === "bouncer") {
            const hx = Number(o.half_x || 3.5);
            g.fillStyle = "#14b8a6";
            g.fillRect(mx(ox - hx), H - 7, Math.max(4, mx(ox + hx) - mx(ox - hx)), 4);
          }
        }
        for (const pc of tpl.pieces || []) {
          const px = baseX + Number(pc.pos[0]);
          const L = Number(pc.length) || 4;
          g.fillStyle = pc.kind === "pad" ? "#f97316" : "#9a6a3e";
          g.fillRect(mx(px - 0.5 * L), H - 7, Math.max(3, (L / spanX) * (W - 8)), 4);
        }
      }
    }

    // Boop dot
    g.fillStyle = phase === "flight" ? "#ec4899" : "#1d4ed8";
    g.beginPath();
    g.arc(mx(bx), my(by), 3.4, 0, Math.PI * 2);
    g.fill();
  }
}
