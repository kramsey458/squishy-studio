/**
 * The player's look to the left and right (docs/RANGE.md section 8), 2026-12-08. The owner: "camera
 * needs to be able to pan left and right in circumstances where its appropriate".
 *
 * Where the player can look:
 * - Before the aim and during it: the planning view (range_logic PlanView). The keys (A/D, W/S, the
 *   arrows) and the edge tabs pan it during the aim too: the aim is a drag in page pixels from the
 *   press, so a pan does not change the pull or the angle.
 * - After the run (the tally: Boop has stopped, the run card shows): LookPan, an offset over the
 *   flight camera's last frame. The keys, the edge tabs and a drag in open space pan it.
 * - In flight the camera follows Boop: no pan.
 * The pan is the player's hand only: it eases (critically damped: no overshoot, no shake), it never
 * rolls or zooms, and it stays over the stage (PLAN.edgeM past its ends). "Back to Boop" (the top bar)
 * is the one way back. The edge tabs show only where there is more stage to see.
 *
 * Nothing here touches the page at import: the logic runs in node (tests/e2e/test_range_logic.mjs).
 */

import { PLAN, stepDamped } from "./range_logic.js";

const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
// The look on an endless track: the view's centre stays at most this share of its height over the
// floor, so the floor stays in the lowest part of the view (0.35: in its lowest 15 %)
const LOOK_GROUND_SHARE = 0.35;

/** The edge tabs: more stage than this (m, in the view's width share) past the view's edge shows one. */
export const PAN_TAB = Object.freeze({
  moreFrac: 0.01, // a share of the view's width: less is no more stage
  topFrac: 0.62, // the tab's middle at this share of the page's height (under the play, over the near ground)
  wPx: 38,
  hPx: 84,
  pulseS: 0.9, // one pulse of the tab on the goal's side when a stage opens with its goal past the view's edge
  tapS: 0.3, // a click counts as a hold this long: the view moves a step that the player sees
});

/**
 * The look after the run: an offset (m) over a base frame (the flight camera's frame where Boop
 * stopped). The base holds while the look is away; at home (no offset, none on its way) the follow
 * goes on.
 */
export class LookPan {
  constructor() {
    this.reset();
  }

  /** No look: the next frames are the follow's. */
  reset() {
    this.ox = 0;
    this.oy = 0;
    this.vx = 0;
    this.vy = 0;
    this.gx = 0;
    this.gy = 0;
    this.base = null;
  }

  /** The frame that the look starts from (the follow's frame now): it holds while the look is away. */
  setBase(frame) {
    if (!this.active) this.base = frame ? { ...frame } : null;
  }

  /** The look is away from the follow, or on its way (the follow waits). */
  get active() {
    return Boolean(this.base) && (Math.abs(this.ox) > 1e-4 || Math.abs(this.oy) > 1e-4 || Math.abs(this.gx) > 1e-4 || Math.abs(this.gy) > 1e-4 || Math.abs(this.vx) > 1e-3 || Math.abs(this.vy) > 1e-3);
  }

  /** Away from Boop's view, as PlanView.away (PLAN.awayM, wider views in proportion). */
  away(playW) {
    if (!this.base) return false;
    const tol = PLAN.awayM * Math.max(1, this.base.w / Math.max(1e-6, Number(playW) || this.base.w));
    return Math.abs(this.ox) > tol || Math.abs(this.oy) > tol || Math.abs(this.gx) > tol || Math.abs(this.gy) > tol;
  }

  /**
   * The limits of the offset: [x0, x1, y0, y1] (m). The view stays over the stage's box (PLAN.edgeM
   * past its ends and its top) and never under ``floorCy`` (the floor frame's centre); the base is
   * always inside.
   */
  limits(box, floorCy) {
    const b = this.base;
    if (!b || !box) return [0, 0, 0, 0];
    const x0 = Math.min(b.cx, box.x0 - PLAN.edgeM + 0.5 * b.w) - b.cx;
    const x1 = box.endless ? Infinity : Math.max(b.cx, box.x1 + PLAN.edgeM - 0.5 * b.w) - b.cx;
    const fy = Number.isFinite(Number(floorCy)) ? Number(floorCy) : b.cy;
    const y0 = Math.min(b.cy, fy) - b.cy;
    let y1 = Math.max(b.cy, box.y1 + PLAN.edgeM + (Number(b.topM) || 0) - 0.5 * b.h) - b.cy;
    if (box.endless) {
      // His track has no top: the view goes up only while the ground stays in its low part
      y1 = Math.min(y1, Math.max(b.cy, box.y0 + LOOK_GROUND_SHARE * b.h) - b.cy);
    }
    return [Math.min(0, x0), Math.max(0, x1), Math.min(0, y0), Math.max(0, y1)];
  }

  _clampGoal(box, floorCy) {
    const [x0, x1, y0, y1] = this.limits(box, floorCy);
    this.gx = clamp(this.gx, x0, x1);
    this.gy = clamp(this.gy, y0, y1);
  }

  /** Held keys (or an edge tab) for ``dt`` s: kx, ky each -1, 0 or 1 (1: right, up). As PlanView.keys. */
  keys(kx, ky, dt, box, floorCy) {
    if (!this.base || !(dt > 0) || (!kx && !ky)) return;
    const d = PLAN.keyPanFrac * this.base.w * Math.min(dt, 0.1);
    this.gx += kx * d;
    this.gy += ky * d;
    this._clampGoal(box, floorCy);
  }

  /** A drag in open space: the pointer moved (dxPx, dyPx) CSS px on a canvas ``pxW`` wide (the stage under it). */
  drag(dxPx, dyPx, pxW, box, floorCy) {
    if (!this.base) return;
    const m = this.base.w / Math.max(1, Number(pxW) || 1);
    const [x0, x1, y0, y1] = this.limits(box, floorCy);
    const ox = clamp(this.ox - dxPx * m, x0, x1);
    const oy = clamp(this.oy + dyPx * m, y0, y1);
    this.gx += ox - this.ox;
    this.gy += oy - this.oy;
    this.ox = ox;
    this.oy = oy;
    this._clampGoal(box, floorCy);
  }

  /** Back to Boop: the look eases back to the follow's frame. */
  home() {
    this.gx = 0;
    this.gy = 0;
  }

  /** One frame of ``dt`` s: the offset eases to its goal. Returns the frame to show. */
  step(dt) {
    const b = this.base;
    if (!b) return null;
    const h = Math.min(Number(dt) || 0, 0.1);
    [this.ox, this.vx] = stepDamped(this.ox, this.vx, this.gx, PLAN.omega, h);
    [this.oy, this.vy] = stepDamped(this.oy, this.vy, this.gy, PLAN.omega, h);
    // At home and at rest: no offset left (the follow goes on from the base, with no jump)
    if (Math.abs(this.gx) < 1e-9 && Math.abs(this.gy) < 1e-9 && Math.abs(this.ox) < 2e-4 && Math.abs(this.oy) < 2e-4 && Math.abs(this.vx) < 2e-3 && Math.abs(this.vy) < 2e-3) {
      this.ox = this.oy = this.vx = this.vy = 0;
    }
    return { cx: b.cx + this.ox, cy: b.cy + this.oy, w: b.w, h: b.h, topM: b.topM };
  }

  /** More stage to see past each side of the view shown now ({left, right}). */
  edges(box, floorCy) {
    if (!this.base) return { left: false, right: false };
    const [x0, x1] = this.limits(box, floorCy);
    const eps = PAN_TAB.moreFrac * this.base.w;
    return { left: this.ox > x0 + eps, right: this.ox < x1 - eps };
  }
}

/** More stage to see past each side of the planning view ({left, right}): its limits at its width. */
export function planEdges(plan) {
  if (!plan || !plan.f) return { left: false, right: false };
  const [x0, x1] = plan.limits(plan.w);
  const eps = PAN_TAB.moreFrac * plan.w;
  return { left: plan.cx > x0 + eps, right: plan.cx < x1 - eps };
}

const TAB_CSS = `
.rg-pantab{position:fixed;z-index:7;width:${PAN_TAB.wPx}px;height:${PAN_TAB.hPx}px;margin-top:-${PAN_TAB.hPx / 2}px;
  border:1.5px solid var(--rg-ink,#2b211c);padding:0;background:var(--rg-chalk,#fff4dc);box-shadow:0 2px 10px rgba(27,18,12,.28);cursor:pointer;
  display:flex;align-items:center;justify-content:center;opacity:0;pointer-events:none;
  transition:opacity .2s ease,background-color .12s ease;touch-action:none;-webkit-tap-highlight-color:transparent}
.rg-pantab.left{left:0;border-left:0;border-radius:0 14px 14px 0}
.rg-pantab.right{right:0;border-right:0;border-radius:14px 0 0 14px}
.rg-pantab.on{opacity:.92;pointer-events:auto}
.rg-pantab.on.hint{opacity:.4;pointer-events:none}
.rg-pantab.on:hover{background:#fffaf0;opacity:1}
.rg-pantab.held{background:var(--rg-gold,#f6b93b);opacity:1}
.rg-pantab svg{width:18px;height:30px;display:block;overflow:visible}
.rg-pantab path{fill:none;stroke:var(--rg-ink,#2b211c);stroke-width:3.4;stroke-linecap:round;stroke-linejoin:round}
.rg-pantab.on.pulse{animation:rg-pantab-pulse ${PAN_TAB.pulseS}s ease-in-out 1}
.rg-pantab.right.on.pulse{transform-origin:100% 50%}
.rg-pantab.left.on.pulse{transform-origin:0 50%}
@keyframes rg-pantab-pulse{0%,100%{transform:scale(1)}45%{transform:scale(1.22);opacity:1;background:var(--rg-gold,#f6b93b)}}
@media (prefers-reduced-motion:reduce){.rg-pantab.on.pulse{animation:none}}
`;

/**
 * The two edge tabs: a chevron on a soft tab at each side of the page (no text). A press and hold
 * pans that way (``onHold(-1 | 1)``, then ``onHold(0)``). ``update({left, right, hint})``: each shows
 * when there is more stage that way; ``hint`` (during the aim: the button is the aim's) shows them
 * dimmer and not pressable (the keys pan then).
 */
export function createPanTabs(doc, onHold) {
  const style = doc.createElement("style");
  style.textContent = TAB_CSS;
  doc.head.appendChild(style);
  const make = (side, dir) => {
    const b = doc.createElement("button");
    b.type = "button";
    b.className = `rg-pantab ${side}`;
    b.id = `range-pan-${side}`;
    b.setAttribute("aria-label", side === "left" ? "Look left" : "Look right");
    b.innerHTML = `<svg viewBox="-9 -15 18 30"><path d="${dir < 0 ? "M4,-11 L-4,0 L4,11" : "M-4,-11 L4,0 L-4,11"}"/></svg>`;
    let downAt = 0;
    let tap = 0; // the timer that ends a short click's step
    const end = () => {
      tap = 0;
      if (!b.classList.contains("held")) return; // the tab went away in the step: its hold ended there
      b.classList.remove("held");
      onHold(0);
    };
    const stop = (ev) => {
      if (!b.classList.contains("held") || tap) return;
      try {
        b.releasePointerCapture?.(ev.pointerId);
      } catch {
        // not captured
      }
      // A short click pans on for the rest of PAN_TAB.tapS (a click that moved nothing was a guess)
      const rest = PAN_TAB.tapS * 1000 - (performance.now() - downAt);
      if (rest > 0) tap = setTimeout(end, rest);
      else end();
    };
    b.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0) return;
      ev.preventDefault();
      ev.stopPropagation();
      if (tap) clearTimeout(tap);
      tap = 0;
      downAt = performance.now();
      b.classList.add("held");
      try {
        b.setPointerCapture?.(ev.pointerId);
      } catch {
        // fine without capture
      }
      onHold(dir);
    });
    b.addEventListener("pointerup", stop);
    b.addEventListener("pointercancel", stop);
    b.addEventListener("lostpointercapture", stop);
    // A key on the focused tab must not click it (Space and Enter are the run card's)
    b.addEventListener("click", (ev) => ev.preventDefault());
    b.tabIndex = -1;
    return b;
  };
  const left = make("left", -1);
  const right = make("right", 1);
  let topPx = -1;
  const api = {
    els: [left, right],
    /** ``show``: {left, right, hint}; ``top``: the tab's middle in CSS px from the page's top. */
    update(show, top) {
      const t = Math.round(Number(top) || 0);
      if (t !== topPx) {
        topPx = t;
        left.style.top = `${t}px`;
        right.style.top = `${t}px`;
      }
      for (const [b, on] of [
        [left, Boolean(show?.left)],
        [right, Boolean(show?.right)],
      ]) {
        b.classList.toggle("on", on);
        b.classList.toggle("hint", on && Boolean(show?.hint));
        if (!on && b.classList.contains("held")) {
          b.classList.remove("held");
          onHold(0);
        }
      }
    },
    get shown() {
      return { left: left.classList.contains("on"), right: right.classList.contains("on") };
    },
    /**
     * One pulse of the tab on ``side`` ("left" or "right"), shown now: the stage opened with its first
     * goal past that edge (range_logic START.capZoom). False when that tab is not shown.
     */
    pulse(side) {
      const b = side === "left" ? left : right;
      if (!b.classList.contains("on")) return false;
      b.classList.remove("pulse");
      void b.offsetWidth; // a new pulse starts from its first frame
      b.classList.add("pulse");
      this.pulses += 1;
      return true;
    },
    pulses: 0,
  };
  for (const b of [left, right]) b.addEventListener("animationend", () => b.classList.remove("pulse"));
  return api;
}
