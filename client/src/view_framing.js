/**
 * Still-camera framing in the browser (docs/FEEL.md section 6.1).
 *
 * - Measures the safe area: the part of the screen that the HUD does not cover
 *   (top bar, money card, tool bar, tool hint pill, controls hint line, web
 *   preview label, and the device's own safe-area insets). A HUD element that
 *   floats over the scene counts if it has data-safe-area="left", "right",
 *   "top" or "bottom" (the screen edge that it sits on).
 * - Fits the default camera to the room (client/src/camera_fit.js) at start,
 *   when HELLO gives the room, on resize and on orientation change. Also while
 *   the HUD settles before the first touch of the scene. Never during play.
 * - Edge arrow: if a part of Boop is outside the safe area (for example after
 *   the player turned the camera), a small arrow on the edge points to Boop.
 * - "Find Boop": after 3 s off-screen with no input, a small button resets the
 *   view to the fitted pose in one cut (no animation, no flash).
 * - Reset (button, Settings "Reset All", key R) also returns the view to the fit.
 *
 * Test hook: window.__squishyView (tests/e2e/README.md).
 */

import { FIT_SETTINGS, computeCameraFit, pickRoom } from "./camera_fit.js";
import { TOOL_LABELS, TOOL_SHORTCUTS } from "./hud.js";

/** Seconds off-screen with no input before the "Find Boop" button shows. */
export const FIND_BOOP_DELAY_MS = 3000;
/** A part may cross the safe-area edge by this much before the arrow shows (px). */
const EDGE_TOLERANCE_PX = 1;
/** Distance of the arrow centre from the safe-area edge (px). */
const ARROW_INSET_PX = 22;

const CSS = `
.view-edge-arrow{position:fixed;left:0;top:0;width:30px;height:30px;margin:-15px 0 0 -15px;z-index:12;
pointer-events:none;border-radius:999px;background:rgba(255,255,255,0.9);border:1px solid rgba(24,34,52,0.14);
box-shadow:0 2px 8px rgba(24,34,52,0.14);display:flex;align-items:center;justify-content:center}
.view-edge-arrow[hidden]{display:none}
.view-edge-arrow svg{width:16px;height:16px;display:block}
.find-boop-btn{position:fixed;left:50%;top:0;transform:translateX(-50%);z-index:13;pointer-events:auto;
min-height:44px;min-width:44px;padding:6px 16px;border-radius:999px;border:1px solid rgba(24,34,52,0.16);
background:rgba(255,255,255,0.94);color:#182234;font:600 13px/1.2 system-ui,-apple-system,"Segoe UI",sans-serif;
box-shadow:0 4px 14px rgba(24,34,52,0.16);cursor:pointer}
.find-boop-btn[hidden]{display:none}
`;

function isShown(el) {
  if (!el) return false;
  if (el.hidden || el.classList.contains("hidden")) return false;
  const style = window.getComputedStyle(el);
  if (style.display === "none" || style.visibility === "hidden") return false;
  const r = el.getBoundingClientRect();
  return r.width > 0 && r.height > 0;
}

/**
 * Text that the money card (client/src/economy_hud.js) can show during play.
 * Each part is measured with at least this much text, so a line that wraps
 * later never covers Boop (the camera does not move during play).
 */
const MONEY_CARD_RESERVE = Object.freeze({
  ".econ-money": "$9,999.99",
  ".econ-next": "Next: Bowling ball $40. Need $40.00 more.",
  ".econ-best": "Best: 17.0 kN · 18.0 m/s · combo 12",
  ".econ-more": "Ways 106/106 · Challenges 23/23",
});

/**
 * The tool hint pill (#tool-hint-pill, client/src/hud.js) is measured with at
 * least this much text: as long as its longest hint today (60 characters), so
 * it wraps the same way on a narrow phone. Make it longer if a longer hint comes.
 */
const PILL_RESERVE_TEXT = "Click Boop to nail in place — grab & yank hard to rip it out";

function longestHint() {
  return PILL_RESERVE_TEXT;
}

/** Tools in one tier of the tool bar (server/protocol.py ALL_TOOLS: 5, 5, 5, 4). */
const TOOLS_PER_TIER = 5;

/**
 * Before HELLO the tool bar is empty (HELLO gives the tools). For the room pick
 * the page fills it for one layout with stand-in buttons in the markup of
 * client/src/hud.js (labels and keys from there; tier 1 open, the rest locked).
 * Returns the function that removes them, or null if the bar has its tools.
 */
function reserveToolBar() {
  const bar = document.getElementById("tool-bar");
  if (!bar || bar.querySelector(".tool-btn")) return null;
  const names = Object.keys(TOOL_LABELS);
  const added = [];
  for (let i = 0; i < names.length; i += TOOLS_PER_TIER) {
    const tier = i / TOOLS_PER_TIER + 1;
    const group = document.createElement("div");
    group.className = "tier-group";
    group.dataset.tier = String(tier);
    const tag = document.createElement("span");
    tag.className = "tier-tag";
    tag.textContent = `T${tier}`;
    group.appendChild(tag);
    for (const name of names.slice(i, i + TOOLS_PER_TIER)) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "tool-btn";
      if (tier > 1) {
        btn.classList.add("locked");
        const lock = document.createElement("span");
        lock.className = "lock-glyph";
        lock.textContent = "🔒";
        btn.appendChild(lock);
      }
      const txt = document.createElement("span");
      txt.textContent = TOOL_LABELS[name] || name;
      btn.appendChild(txt);
      if (tier === 1 && TOOL_SHORTCUTS[name]) {
        const kh = document.createElement("span");
        kh.className = "key-hint";
        kh.textContent = TOOL_SHORTCUTS[name];
        btn.appendChild(kh);
      }
      group.appendChild(btn);
    }
    bar.appendChild(group);
    added.push(group);
  }
  return () => {
    for (const el of added) el.remove();
  };
}

/**
 * Pick the room for this session from the free space of the screen
 * (client/src/camera_fit.js pickRoom). The web preview calls this once, before
 * the in-browser server starts; the room is then fixed for the session.
 * @returns {null | object}  the pick (width, height, min, max, boopFrac, safe, viewport)
 */
export function pickRoomForScreen() {
  const safe = measureSafeArea({ reserveTools: true });
  const pick = pickRoom({ width: safe.width, height: safe.height, safe });
  if (!pick) return null;
  return {
    width: pick.width,
    height: pick.height,
    min: pick.min,
    max: pick.max,
    rule: pick.rule,
    boopFrac: pick.boopFrac,
    best: pick.best,
    safe,
    viewport: [safe.width, safe.height],
  };
}

/**
 * Measure the safe area (CSS px). The tool hint pill and the money card count
 * even while hidden: both appear during play, and the camera must not move then.
 * With `reserveTools`, an empty tool bar (before HELLO) counts with stand-in buttons.
 * @returns {{left:number, top:number, right:number, bottom:number, width:number, height:number}}
 */
export function measureSafeArea({ reserveTools = false } = {}) {
  const width = Math.max(1, window.innerWidth);
  const height = Math.max(1, window.innerHeight);
  let left = 0;
  let top = 0;
  let right = width;
  let bottom = height;

  // Device insets (notch, home bar): env(safe-area-inset-*) through a probe.
  let probe = document.getElementById("view-safe-probe");
  if (!probe) {
    probe = document.createElement("div");
    probe.id = "view-safe-probe";
    probe.setAttribute("aria-hidden", "true");
    probe.style.cssText =
      "position:fixed;visibility:hidden;pointer-events:none;" +
      "left:env(safe-area-inset-left,0px);right:env(safe-area-inset-right,0px);" +
      "top:env(safe-area-inset-top,0px);bottom:env(safe-area-inset-bottom,0px);";
    document.body.appendChild(probe);
  }
  const pr = probe.getBoundingClientRect();
  if (pr.width > 0 && pr.height > 0) {
    left = Math.max(left, pr.left);
    right = Math.min(right, pr.right);
    top = Math.max(top, pr.top);
    bottom = Math.min(bottom, pr.bottom);
  }

  const root = document.getElementById("hud-root");
  if (isShown(root)) {
    const topBar = root.querySelector(".hud-top");
    if (isShown(topBar)) top = Math.max(top, topBar.getBoundingClientRect().bottom);

    const unreserveTools = reserveTools ? reserveToolBar() : null;
    const dock = root.querySelector(".hud-bottom");
    if (isShown(dock)) {
      // Show the hidden parts for one synchronous layout (no paint happens in between).
      const pill = document.getElementById("tool-hint-pill");
      const card = root.querySelector(".econ-card");
      const pillWasHidden = Boolean(pill && pill.classList.contains("hidden"));
      const pillText = pill ? pill.textContent : "";
      const pillVis = pill ? pill.style.visibility : "";
      const cardWasHidden = Boolean(card && card.hidden);
      const cardVis = card ? card.style.visibility : "";
      if (pill && pillWasHidden) {
        pill.style.visibility = "hidden";
        pill.textContent = longestHint();
        pill.classList.remove("hidden");
      } else if (pill && pill.textContent.length < longestHint().length) {
        pill.textContent = longestHint();
      }
      if (card && cardWasHidden) {
        card.style.visibility = "hidden";
        card.hidden = false;
      }
      const cardTexts = [];
      // The "Next" button is bold (wider) when the player can buy: measure it so.
      const nextBtn = card ? card.querySelector(".econ-next") : null;
      const addedCan = Boolean(nextBtn && !nextBtn.classList.contains("econ-can"));
      if (addedCan) nextBtn.classList.add("econ-can");
      if (card) {
        for (const [sel, text] of Object.entries(MONEY_CARD_RESERVE)) {
          const el = card.querySelector(sel);
          if (el && el.textContent.length < text.length) {
            cardTexts.push([el, el.textContent]);
            el.textContent = text;
          }
        }
      }
      bottom = Math.min(bottom, dock.getBoundingClientRect().top);
      for (const [el, text] of cardTexts) el.textContent = text;
      if (addedCan) nextBtn.classList.remove("econ-can");
      if (card && cardWasHidden) {
        card.hidden = true;
        card.style.visibility = cardVis;
      }
      if (pill) {
        pill.textContent = pillText;
        if (pillWasHidden) {
          pill.classList.add("hidden");
          pill.style.visibility = pillVis;
        }
      }
    }
    if (unreserveTools) unreserveTools();
  }

  const label = document.getElementById("preview-standin");
  if (isShown(label)) bottom = Math.min(bottom, label.getBoundingClientRect().top);

  // Floating HUD controls marked with the screen edge that they sit on.
  // On upright phones (#cam-controls floats in the open upper-right corner), never steal a side column!
  const isUprightPhone = width < height && width <= 560;
  for (const el of document.querySelectorAll("[data-safe-area]")) {
    if (!isShown(el)) continue;
    if (isUprightPhone && el.id === "cam-controls") continue;
    const r = el.getBoundingClientRect();
    const side = el.getAttribute("data-safe-area");
    if (side === "left") left = Math.max(left, r.right);
    else if (side === "right") right = Math.min(right, r.left);
    else if (side === "top") top = Math.max(top, r.bottom);
    else if (side === "bottom") bottom = Math.min(bottom, r.top);
  }

  return { left, top, right, bottom, width, height };
}

/**
 * Screen box of one body (CSS px) from the camera matrices, without DOM reads.
 * @returns {null | {minX:number, maxX:number, minY:number, maxY:number, cx:number, cy:number, behind:boolean, n:number}}
 */
export function bodyScreenBox(camera, pos, bodyIds, pieceIds, nVerts, bodyId, width, height, out) {
  const vp = camera.projectionMatrix.elements;
  const vi = camera.matrixWorldInverse.elements;
  // m = projection * view (column-major)
  const m = out._m || (out._m = new Float64Array(16));
  for (let c = 0; c < 4; c++) {
    for (let r = 0; r < 4; r++) {
      m[c * 4 + r] =
        vp[r] * vi[c * 4] + vp[4 + r] * vi[c * 4 + 1] + vp[8 + r] * vi[c * 4 + 2] + vp[12 + r] * vi[c * 4 + 3];
    }
  }
  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;
  let sx = 0;
  let sy = 0;
  let n = 0;
  let behind = 0;
  let bx = 0;
  let by = 0;
  for (let i = 0; i < nVerts; i++) {
    if (bodyIds[i] !== bodyId || pieceIds[i] === 0xffff) continue;
    const x = pos[i * 3];
    const y = pos[i * 3 + 1];
    const z = pos[i * 3 + 2];
    const cw = m[3] * x + m[7] * y + m[11] * z + m[15];
    const cx = m[0] * x + m[4] * y + m[8] * z + m[12];
    const cy = m[1] * x + m[5] * y + m[9] * z + m[13];
    if (cw <= 1e-6) {
      behind++;
      bx += cx;
      by += cy;
      continue;
    }
    const px = (cx / cw * 0.5 + 0.5) * width;
    const py = (0.5 - cy / cw * 0.5) * height;
    if (px < minX) minX = px;
    if (px > maxX) maxX = px;
    if (py < minY) minY = py;
    if (py > maxY) maxY = py;
    sx += px;
    sy += py;
    n++;
  }
  if (n === 0 && behind === 0) return null;
  out.n = n;
  out.behind = behind > 0;
  // Screen direction to the part behind the camera: clip x is to the right, clip y is up.
  out.behindDir = behind > 0 ? [bx, -by] : null;
  if (n > 0) {
    out.minX = minX;
    out.maxX = maxX;
    out.minY = minY;
    out.maxY = maxY;
    out.cx = sx / n;
    out.cy = sy / n;
  } else {
    out.minX = out.maxX = out.minY = out.maxY = out.cx = out.cy = NaN;
  }
  return out;
}

export class ViewFraming {
  /**
   * @param {import("./scene.js").StudioScene} scene
   */
  constructor(scene) {
    this.scene = scene;
    /** "fit": the default fitted view; "manual": a preset or a pose set by a test. */
    this.mode = "fit";
    /** @type {ReturnType<typeof computeCameraFit>} */
    this.fit = null;
    this.safe = null;
    this.playStarted = false;
    this.userMoved = false;
    this.lastInputMs = performance.now();
    this.offscreenSinceMs = -1;
    this.boopHeight = FIT_SETTINGS.boopHeight;
    this.stats = {
      refits: 0,
      refitReasons: [],
      hudChangesInPlay: 0,
      arrowShows: 0,
      findShows: 0,
      findClicks: 0,
      resets: 0,
    };
    this._box = {};
    this._arrowVisible = false;
    this._findVisible = false;
    this._lastBox = null;
    this._mountDom();
    this._bindInput();
    this._observeHud();
    this._installHook();
  }

  // ---- DOM -----------------------------------------------------------------

  _mountDom() {
    if (typeof document === "undefined") return;
    const style = document.createElement("style");
    style.textContent = CSS;
    document.head.appendChild(style);

    const arrow = document.createElement("div");
    arrow.className = "view-edge-arrow";
    arrow.hidden = true;
    arrow.setAttribute("aria-hidden", "true");
    arrow.innerHTML =
      '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3 8h8M8 4l4 4-4 4" fill="none" ' +
      'stroke="#182234" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
    document.body.appendChild(arrow);
    this.arrowEl = arrow;

    const btn = document.createElement("button");
    btn.type = "button";
    btn.id = "btn-find-boop";
    btn.className = "find-boop-btn";
    btn.textContent = "Find Boop";
    btn.title = "Show the whole room again";
    btn.hidden = true;
    btn.addEventListener("click", () => {
      this.stats.findClicks++;
      this.resetToFit("find_boop");
    });
    document.body.appendChild(btn);
    this.findBtn = btn;
  }

  _bindInput() {
    if (typeof window === "undefined") return;
    const note = () => {
      this.lastInputMs = performance.now();
    };
    for (const name of ["pointerdown", "pointermove", "wheel", "keydown", "touchstart"]) {
      window.addEventListener(name, note, { capture: true, passive: true });
    }
    const canvas = this.scene.canvas;
    const startPlay = () => {
      this.playStarted = true;
    };
    canvas?.addEventListener("pointerdown", startPlay, { passive: true });
    canvas?.addEventListener("touchstart", startPlay, { passive: true });

    // Reset of the world returns the view to the fit as well.
    for (const id of ["btn-reset", "btn-set-reset"]) {
      document.getElementById(id)?.addEventListener("click", () => this.resetToFit("reset"));
    }
    window.addEventListener("keydown", (ev) => {
      if (ev.ctrlKey || ev.altKey || ev.metaKey) return;
      const t = ev.target;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA")) return;
      if (ev.key === "r" || ev.key === "R") this.resetToFit("reset");
    });
  }

  _observeHud() {
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => this._onHudChanged());
    for (const sel of ["#hud-root", ".hud-top", ".hud-bottom", "#preview-standin"]) {
      const el = document.querySelector(sel);
      if (el) ro.observe(el);
    }
    this._ro = ro;
  }

  _onHudChanged() {
    if (this.mode === "fit" && !this.playStarted && !this.userMoved) {
      this.refit("hud");
      return;
    }
    const prev = this.safe;
    const next = measureSafeArea();
    if (
      prev &&
      (next.top > prev.top + 0.5 ||
        next.bottom < prev.bottom - 0.5 ||
        next.left > prev.left + 0.5 ||
        next.right < prev.right - 0.5)
    ) {
      this.stats.hudChangesInPlay++;
    }
    this.safe = next;
  }

  // ---- Fit -----------------------------------------------------------------

  /** Compute the fit for the current viewport and HUD; apply it in "fit" mode. */
  refit(reason = "") {
    this.safe = measureSafeArea();
    const isNarrowPortrait = this.safe.width < this.safe.height && this.safe.width <= 420;
    // The fit holds the view window (the room of HELLO). A larger room of the room builder
    // scrolls under it (client/src/room_build.js).
    const fit = computeCameraFit({
      roomMin: this.scene.viewMin || this.scene.roomMin,
      roomMax: this.scene.viewMax || this.scene.roomMax,
      width: this.safe.width,
      height: this.safe.height,
      safe: this.safe,
      boopHeight: this.boopHeight,
      marginPx: isNarrowPortrait ? 4 : FIT_SETTINGS.marginPx,
    });
    this.fit = fit;
    this.stats.refits++;
    if (this.stats.refitReasons.length < 32) this.stats.refitReasons.push(reason);
    if (this.mode === "fit") this._applyFit();
    return fit;
  }

  _applyFit() {
    if (this.fit) {
      this.scene.applyFittedCamera(this.fit);
    } else {
      this.scene.applyLegacyDefaultCamera();
    }
    this.userMoved = false;
  }

  /** Back to the fitted pose in one cut. */
  resetToFit(reason = "reset") {
    this.mode = "fit";
    this.stats.resets++;
    this.refit(reason);
    this.offscreenSinceMs = -1;
    this._setFind(false);
  }

  /** A preset or a pose from a test: leave the fit. */
  setManual() {
    this.mode = "manual";
  }

  noteUserCamera() {
    this.userMoved = true;
  }

  onResize() {
    this.refit("resize");
  }

  onRoomChanged() {
    this.refit("room");
  }

  // ---- Per frame -------------------------------------------------------------

  /**
   * Edge arrow and "Find Boop" button. No camera motion here.
   * @param {any} state ClientState
   */
  update(state) {
    this._state = state;
    const sb = this.scene.surfaceBuffers;
    const pos = sb?.weldedPos || state.interpPos;
    if (!pos || !state.nVerts || !this.safe) return;
    const w = this.safe.width;
    const h = this.safe.height;
    const box = bodyScreenBox(this.scene.camera, pos, state.body, state.piece, state.nVerts, 0, w, h, this._box);
    this._lastBox = box;
    if (!box) {
      this._setArrow(null);
      return;
    }
    const s = this.safe;
    let dirX = 0;
    let dirY = 0;
    let show = false;
    const scx = (s.left + s.right) * 0.5;
    const scy = (s.top + s.bottom) * 0.5;
    if (box.n === 0) {
      // All of Boop is behind the camera.
      show = true;
      dirX = box.behindDir[0];
      dirY = box.behindDir[1];
      if (Math.abs(dirX) + Math.abs(dirY) < 1e-6) dirY = 1;
    } else {
      const out =
        box.minX < s.left - EDGE_TOLERANCE_PX ||
        box.maxX > s.right + EDGE_TOLERANCE_PX ||
        box.minY < s.top - EDGE_TOLERANCE_PX ||
        box.maxY > s.bottom + EDGE_TOLERANCE_PX ||
        box.behind;
      const centreOut = box.cx < s.left || box.cx > s.right || box.cy < s.top || box.cy > s.bottom;
      // Boop larger than the safe area with its centre in view (a close view): Boop fills the view, no arrow.
      const tooBig = box.maxX - box.minX > s.right - s.left || box.maxY - box.minY > s.bottom - s.top;
      if (out && (centreOut || !tooBig)) {
        show = true;
        if (centreOut) {
          dirX = box.cx - scx;
          dirY = box.cy - scy;
        } else {
          dirX = (box.maxX > s.right ? box.maxX - s.right : 0) - (box.minX < s.left ? s.left - box.minX : 0);
          dirY = (box.maxY > s.bottom ? box.maxY - s.bottom : 0) - (box.minY < s.top ? s.top - box.minY : 0);
        }
      }
    }
    this._setArrow(show ? [dirX, dirY] : null);

    const now = performance.now();
    if (show) {
      if (this.offscreenSinceMs < 0) this.offscreenSinceMs = now;
      const idle = now - this.lastInputMs;
      if (now - this.offscreenSinceMs >= FIND_BOOP_DELAY_MS && idle >= FIND_BOOP_DELAY_MS) {
        this._setFind(true);
      }
    } else {
      this.offscreenSinceMs = -1;
      this._setFind(false);
    }
  }

  _setArrow(dir) {
    const el = this.arrowEl;
    if (!el) return;
    if (!dir) {
      if (this._arrowVisible) {
        el.hidden = true;
        this._arrowVisible = false;
      }
      return;
    }
    const s = this.safe;
    const scx = (s.left + s.right) * 0.5;
    const scy = (s.top + s.bottom) * 0.5;
    const len = Math.hypot(dir[0], dir[1]) || 1;
    const ux = dir[0] / len;
    const uy = dir[1] / len;
    const hx = Math.max(1, (s.right - s.left) * 0.5 - ARROW_INSET_PX);
    const hy = Math.max(1, (s.bottom - s.top) * 0.5 - ARROW_INSET_PX);
    const t = Math.min(Math.abs(ux) > 1e-6 ? hx / Math.abs(ux) : Infinity, Math.abs(uy) > 1e-6 ? hy / Math.abs(uy) : Infinity);
    const x = scx + ux * t;
    const y = scy + uy * t;
    const deg = (Math.atan2(uy, ux) * 180) / Math.PI;
    el.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) rotate(${deg.toFixed(1)}deg)`;
    if (!this._arrowVisible) {
      el.hidden = false;
      this._arrowVisible = true;
      this.stats.arrowShows++;
    }
  }

  _setFind(on) {
    const btn = this.findBtn;
    if (!btn || on === this._findVisible) return;
    this._findVisible = on;
    if (on) {
      const top = (this.safe ? this.safe.top : 0) + 10;
      btn.style.top = `${top.toFixed(0)}px`;
      btn.hidden = false;
      this.stats.findShows++;
    } else {
      btn.hidden = true;
    }
  }

  // ---- Test hook -----------------------------------------------------------

  getState() {
    const f = this.fit;
    const b = this._lastBox;
    return {
      mode: this.mode,
      playStarted: this.playStarted,
      userMoved: this.userMoved,
      safe: this.safe ? { ...this.safe } : null,
      // The room of this session (HELLO.room; the web preview picked it from the screen at start).
      room: { min: (this.scene.viewMin || this.scene.roomMin).slice(), max: (this.scene.viewMax || this.scene.roomMax).slice() },
      // The live room of the room builder, and the side scroll of the view over it.
      liveRoom: { min: this.scene.roomMin.slice(), max: this.scene.roomMax.slice() },
      scroll: [this.scene.scrollX || 0, this.scene.scrollY || 0],
      fit: f
        ? {
            pos: f.pos.slice(),
            target: f.target.slice(),
            fovDeg: f.fovDeg,
            pitchDeg: f.pitchDeg,
            viewOffset: f.viewOffset.slice(),
            radius: f.radius,
            far: f.far,
            minMarginPx: f.minMarginPx,
            binding: f.binding,
            boopHeightPx: f.boopHeightPx,
            boopFrac: f.boopFrac,
            boopFracBound: f.boopFracBound,
            corners: f.corners.map((c) => ({ x: c.x, y: c.y, depth: c.depth })),
          }
        : null,
      boopHeight: this.boopHeight,
      orbitRadius: this.scene.camSpherical.radius,
      zoomMax: this.scene._zoomMax,
      boopBox: b && b.n > 0 ? { minX: b.minX, maxX: b.maxX, minY: b.minY, maxY: b.maxY, cx: b.cx, cy: b.cy } : null,
      arrowVisible: this._arrowVisible,
      findVisible: this._findVisible,
      stats: { ...this.stats, refitReasons: this.stats.refitReasons.slice() },
    };
  }

  _installHook() {
    if (typeof window === "undefined") return;
    const cam = this.scene.camera;
    window.__squishyView = {
      getState: () => this.getState(),
      measureSafeArea: () => measureSafeArea(),
      /** Camera world matrix and projection matrix (16 numbers each, column-major). */
      getCameraMatrices: () => ({
        world: Array.from(cam.matrixWorld.elements),
        projection: Array.from(cam.projectionMatrix.elements),
      }),
      /** Project room corners with the live camera (CSS px). */
      projectRoomCorners: () => {
        const out = [];
        // The view window at the present scroll (the fitted box).
        const sx = this.scene.scrollX || 0;
        const sy = this.scene.scrollY || 0;
        const vMin = this.scene.viewMin || this.scene.roomMin;
        const vMax = this.scene.viewMax || this.scene.roomMax;
        const mn = [vMin[0] + sx, vMin[1] + sy, vMin[2]];
        const mx = [vMax[0] + sx, vMax[1] + sy, vMax[2]];
        for (let i = 0; i < 8; i++) {
          const p = this.scene.projectToScreen(i & 1 ? mx[0] : mn[0], i & 2 ? mx[1] : mn[1], i & 4 ? mx[2] : mn[2]);
          out.push(p);
        }
        return out;
      },
      /** World box (m) of one body's drawn vertices. */
      getBodyWorldBox: (bodyId = 0) => {
        const st = this._state;
        const pos = this.scene.surfaceBuffers?.weldedPos || st?.interpPos;
        if (!st || !pos) return null;
        const mn = [Infinity, Infinity, Infinity];
        const mx = [-Infinity, -Infinity, -Infinity];
        let n = 0;
        for (let i = 0; i < st.nVerts; i++) {
          if (st.body[i] !== bodyId || st.piece[i] === 0xffff) continue;
          for (let k = 0; k < 3; k++) {
            const v = pos[i * 3 + k];
            if (v < mn[k]) mn[k] = v;
            if (v > mx[k]) mx[k] = v;
          }
          n++;
        }
        return n ? { min: mn, max: mx, n } : null;
      },
      refit: () => this.refit("hook"),
      resetToFit: () => this.resetToFit("hook"),
      orbitBy: (dx, dy) => this.scene.orbitBy(dx, dy),
      zoomBy: (d) => this.scene.zoomBy(d),
    };
  }
}
