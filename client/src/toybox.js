/**
 * The toy box on the Range: the Build step at the launcher (server/toybox.py, docs/worklog/toybox.md).
 *
 * Before a pull, a small tray at the bottom of the page holds the toys. The player:
 *
 * - clicks a toy in the tray: the toy follows the pointer on the course, in chalk where it may
 *   stand and in red where it may not; red strips on the lane show where no toy may stand;
 * - clicks the course: the toy stands there (a click where it may not stand does nothing; a press
 *   and a drag pan the view, as with no toy held);
 * - drags a placed toy: it moves; a drop on the tray (or a right click on it) takes it back;
 * - presses Escape or right-clicks: the held toy goes back to the tray;
 * - clicks a toy that Boop wears (the balloons, the rocket): it goes on him for the run (a green
 *   ring on its tile), and a second click takes it off. These toys take no spot on the course.
 *
 * The pan of the planning view works while a toy is held (a drag in open space pans, the keys and
 * the wheel too). The pull is as before: a press on Boop or the launcher aims, also with toys out.
 * The build stays for Again and for each return to the stage.
 *
 * The tray is interface: it carries the toys' names and how many are left. Nothing of this module
 * writes text over the play space.
 */

import { TOY_FALLBACK, toyAt, toySpot, trayModel } from "./toybox_logic.js";

const CSS = `
.tb-tray{position:fixed;left:16px;bottom:16px;z-index:8;display:flex;flex-direction:column;gap:8px;padding:10px 12px 12px;
  border-radius:16px;background:var(--rg-paper,#fbf1da);color:var(--rg-ink,#2b211c);box-shadow:var(--rg-shadow,0 10px 30px rgba(0,0,0,.3));
  font:600 13px/1.2 var(--rg-font,system-ui,sans-serif);user-select:none;-webkit-user-select:none}
.tb-tray[hidden]{display:none}
.tb-head{display:flex;align-items:center;gap:10px}
.tb-title{font-weight:800;font-size:14px;letter-spacing:.01em}
.tb-spots{display:flex;gap:4px}
.tb-spot{width:10px;height:10px;border-radius:50%;box-shadow:inset 0 0 0 2px var(--rg-ink3,#57463b)}
.tb-spot.used{background:var(--rg-gold,#f6b93b);box-shadow:inset 0 0 0 2px var(--rg-gold2,#c98613)}
.tb-hint{margin-left:auto;font-weight:600;font-size:12px;color:var(--rg-dim,#78685a)}
.tb-tiles{display:flex;gap:8px}
.tb-tile{position:relative;display:flex;flex-direction:column;align-items:center;gap:3px;width:96px;padding:8px 6px 7px;border:0;border-radius:12px;
  background:var(--rg-paper2,#f2e4c5);color:inherit;font:inherit;cursor:pointer;box-shadow:inset 0 0 0 1px var(--rg-line,rgba(43,33,28,.14))}
.tb-tile:hover:not(:disabled){background:#fff8e6}
.tb-tile.held{background:var(--rg-ink,#2b211c);color:var(--rg-chalk,#fff4dc)}
.tb-tile.packed{box-shadow:inset 0 0 0 2px var(--rg-go,#3f9d62)}
.tb-tile:disabled{opacity:.42;cursor:default}
.tb-tile svg{width:52px;height:38px}
.tb-name{font-weight:800;font-size:13px}
.tb-does{font-weight:600;font-size:11px;color:var(--rg-dim,#78685a)}
.tb-tile.held .tb-does{color:var(--rg-mute,#cfbd9d)}
.tb-left{position:absolute;top:5px;right:7px;font-weight:800;font-size:12px}
.tb-tray.drop{box-shadow:0 0 0 3px var(--rg-gold,#f6b93b),var(--rg-shadow,0 10px 30px rgba(0,0,0,.3))}
`;

// The toys' marks in the tray: the same shapes and colours as on the course (blue lifts, orange
// bounces, the foam's pink is soft)
export const TOY_ICONS = {
  fan: `<svg viewBox="0 0 52 38"><rect x="6" y="30" width="40" height="5" rx="2" fill="#343c47"/><rect x="4" y="33" width="44" height="3" rx="1.5" fill="#4aa3ea"/>
    <g fill="none" stroke="#4aa3ea" stroke-width="3" stroke-linecap="round"><path d="M16 27c-3-5 3-9 0-15"/><path d="M26 27c-3-5 3-9 0-17"/><path d="M36 27c-3-5 3-9 0-15"/></g>
    <g fill="#4aa3ea"><path d="M12 13l4-6 4 6z"/><path d="M22 11l4-6 4 6z"/><path d="M32 13l4-6 4 6z"/></g></svg>`,
  pad: `<svg viewBox="0 0 52 38"><path d="M8 34h34V31L8 17z" fill="#7d5230"/><path d="M7 15l37 15v4L7 19z" fill="#f47a1c"/>
    <g fill="none" stroke="#f47a1c" stroke-width="3" stroke-linecap="round"><path d="M28 18l8-12"/></g><path d="M31 6l8-2-1 8z" fill="#f47a1c"/></svg>`,
  mattress: `<svg viewBox="0 0 52 38"><rect x="3" y="31" width="46" height="4" rx="2" fill="#2b3038"/><rect x="5" y="17" width="20" height="15" rx="5" fill="#dba9bb"/>
    <rect x="27" y="17" width="20" height="15" rx="5" fill="#dba9bb"/><path d="M24 6c0 5 0 6 0 9" stroke="#78685a" stroke-width="2.5" stroke-linecap="round"/>
    <path d="M19 9l5 6 5-6" fill="none" stroke="#78685a" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
  spring: `<svg viewBox="0 0 52 38"><rect x="6" y="32" width="40" height="4" rx="2" fill="#2b3038"/>
    <path d="M13 31l8-3-8-3 8-3-8-3 8-3M31 31l8-3-8-3 8-3-8-3 8-3" fill="none" stroke="#596675" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>
    <rect x="7" y="11" width="38" height="5" rx="2" fill="#596675"/><rect x="9" y="8" width="34" height="4" rx="2" fill="#f47a1c"/>
    <path d="M26 6V1M23 3.5l3-3 3 3" fill="none" stroke="#f47a1c" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
  balloons: `<svg viewBox="0 0 52 38"><g fill="none" stroke="#9a917c" stroke-width="1.4"><path d="M26 37L17 20M26 37V17M26 37l9-17"/></g>
    <ellipse cx="17" cy="13" rx="7" ry="8.5" fill="#4aa3ea"/><ellipse cx="35" cy="13" rx="7" ry="8.5" fill="#2f6076"/>
    <ellipse cx="26" cy="9" rx="7.5" ry="9" fill="#7fb1c2"/><ellipse cx="23.5" cy="5.5" rx="2" ry="3" fill="#fff" opacity=".5"/></svg>`,
  rocket: `<svg viewBox="0 0 52 38"><path d="M14 29l-6 5 2-8z" fill="#596675"/><path d="M14 29l8 1-3 6z" fill="#596675"/>
    <rect x="13" y="10" width="11" height="26" rx="3" transform="rotate(45 26 19)" fill="#e4dcc6"/>
    <path d="M36 5l9-3-3 9z" fill="#9c4a36"/><path d="M31 13l5 5" stroke="#9c4a36" stroke-width="3"/>
    <path d="M12 30l-7 7M15 33l-5 5" stroke="#ffa13a" stroke-width="3" stroke-linecap="round"/></svg>`,
};

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

/**
 * The Build step's controller.
 * ``ctx``: {send(cmd), world(ev) -> [x, y] world point under the pointer in the view the player
 * sees, rigX(), rigY(), view: ToyboxView, canvas, onChange()}.
 */
export class ToyBox {
  constructor(ctx) {
    this.ctx = ctx;
    this.box = TOY_FALLBACK;
    this.build = null; // SCENE.range.toybox
    this.phase = "off";
    this.held = null; // {toy} from the tray, or {toy, id} a placed toy that the pointer moves
    this.spot = null; // {x, ok}: where the held toy would stand
    this.pointerId = null;
    this.pending = null; // {id, x}: a move sent, not yet seen in a scene
    this.shown = false;
    if (!document.getElementById("toybox-css")) {
      const st = document.createElement("style");
      st.id = "toybox-css";
      st.textContent = CSS;
      document.head.appendChild(st);
    }
    this.tray = el("div", "tb-tray");
    this.tray.id = "range-toybox";
    this.tray.hidden = true;
    const head = el("div", "tb-head");
    head.append(el("span", "tb-title", "Toy box"));
    this.spots = el("span", "tb-spots");
    head.append(this.spots);
    this.hint = el("span", "tb-hint", "");
    head.append(this.hint);
    this.tiles = el("div", "tb-tiles");
    this.tray.append(head, this.tiles);
    document.body.appendChild(this.tray);
    // The tray's own pointer events stay its own: the Range's canvas handlers see only the canvas
    this.tray.addEventListener("pointerdown", (ev) => ev.stopPropagation());
    this.tray.addEventListener("contextmenu", (ev) => ev.preventDefault());
  }

  setHello(box) {
    if (box && box.toys && box.order) this.box = box;
    this.ctx.view.setBox(this.box);
    this.render();
  }

  /** The scene's build of the stage that shows, and the phase. */
  sync(build, phase) {
    this.build = build || null;
    this.phase = phase;
    if (this.pending && build) {
      const p = (build.pieces || []).find((q) => q.id === this.pending.id);
      if (!p || Math.abs(p.x - this.pending.x) < 1e-6 || this.pending.t < performance.now() - 1500) this.pending = null;
    }
    if (phase !== "room" && this.held) this.cancel();
    this.render();
    this.draw();
  }

  get active() {
    return this.phase === "room" && Boolean(this.build) && Number(this.build.slots) > 0;
  }

  model() {
    return trayModel(this.box, this.build);
  }

  render() {
    const m = this.model();
    const show = this.active && this.shown;
    this.tray.hidden = !show;
    if (!show) return;
    this.spots.textContent = "";
    for (let i = 0; i < m.slots; i++) this.spots.append(el("span", `tb-spot${i < m.used ? " used" : ""}`));
    this.spots.title = `${m.used} of ${m.slots} spots used`;
    this.hint.textContent = this.held
      ? this.held.id != null
        ? "Drop it on the tray to take it back"
        : "Click the track to put it down · Esc to cancel"
      : m.free > 0
        ? "Pick a toy, put it on the track"
        : "Drag a toy to move it";
    const keys = m.tiles.map((t) => `${t.key}:${t.left}:${t.ok}:${t.packed}:${this.held?.toy === t.key && this.held.id == null}`).join("|");
    if (keys === this._tilesKey) return;
    this._tilesKey = keys;
    this.tiles.textContent = "";
    for (const t of m.tiles) {
      const b = el("button", "tb-tile");
      b.type = "button";
      b.id = `btn-toy-${t.key}`;
      b.dataset.toy = t.key;
      b.disabled = !t.ok && !(this.held?.toy === t.key);
      if (this.held?.toy === t.key && this.held.id == null) b.classList.add("held");
      if (t.packed) b.classList.add("packed");
      const icon = el("span");
      icon.innerHTML = TOY_ICONS[t.key] || "";
      b.append(icon, el("span", "tb-name", t.name), el("span", "tb-does", t.does), el("span", "tb-left", `×${t.left}`));
      b.addEventListener("click", (ev) => {
        ev.stopPropagation();
        this.pick(t.key);
      });
      this.tiles.append(b);
    }
  }

  /** Show or hide the tray (the Range's page shows it in the planning view, not in the intro). */
  setShown(on) {
    if (this.shown === on) return;
    this.shown = on;
    if (!on && this.held) this.cancel();
    this.render();
  }

  pick(toy) {
    if (!this.active) return;
    if (this.held && this.held.id == null && this.held.toy === toy) {
      this.cancel();
      return;
    }
    const t = this.model().tiles.find((q) => q.key === toy);
    if (!t || !t.ok) return;
    if (t.where === "body") {
      // A toy on Boop: on for the run, or off again (no spot on the course)
      if (this.held) this.cancel();
      this.ctx.send({ cmd: "toy_pack", toy, on: !t.packed });
      this.ctx.sound?.("place");
      return;
    }
    this.held = { toy };
    this.spot = null;
    this.render();
    this.draw();
  }

  cancel() {
    this.held = null;
    this.spot = null;
    this.pointerId = null;
    this.tray.classList.remove("drop");
    this.render();
    this.draw();
  }

  _others(exceptId = null) {
    return (this.build?.pieces || []).filter((p) => p.id !== exceptId).map((p) => (this.pending && p.id === this.pending.id ? { ...p, x: this.pending.x } : p));
  }

  _rigPoint(ev) {
    const w = this.ctx.world(ev);
    if (!w) return null;
    return [w[0] - this.ctx.rigX(), w[1] - this.ctx.rigY()];
  }

  _overTray(ev) {
    const r = this.tray.getBoundingClientRect();
    return !this.tray.hidden && ev.clientX >= r.left - 8 && ev.clientX <= r.right + 8 && ev.clientY >= r.top - 8 && ev.clientY <= r.bottom + 8;
  }

  /** The placed toy under the pointer, or null. */
  toyUnder(ev) {
    if (!this.active || !this.shown) return null;
    const p = this._rigPoint(ev);
    return p ? toyAt(this.box, this._others(), p[0], p[1]) : null;
  }

  /** A press on the canvas. True when the toy box takes it (place a held toy, or grab a placed one). */
  onDown(ev) {
    if (!this.active || !this.shown) return false;
    if (ev.button === 2) {
      if (this.held) {
        this.cancel();
        return true;
      }
      const t = this.toyUnder(ev);
      if (t) {
        this.ctx.send({ cmd: "toy_take", id: t.id });
        return true;
      }
      return false;
    }
    if (ev.button !== 0) return false;
    // A toy from the tray goes down on a click (clickPlace): a press and a drag pan the view
    if (this.held && this.held.id == null) return false;
    const t = this.toyUnder(ev);
    if (!t) return false;
    this.held = { toy: t.toy, id: t.id, x0: t.x };
    this.pointerId = ev.pointerId;
    this._aim(ev);
    this.render();
    this.draw();
    return true;
  }

  /** A click (a press with no drag) while a toy from the tray is held: the toy goes down there. */
  clickPlace(ev) {
    if (!this.held || this.held.id != null) return false;
    this._aim(ev);
    if (this.spot?.ok) {
      this.ctx.send({ cmd: "toy_place", toy: this.held.toy, x: this.spot.x });
      this.ctx.sound?.("place");
      this.held = null;
      this.spot = null;
      this.render();
      this.draw();
    }
    return true; // a click where the toy may not stand does nothing (it stays held, red)
  }

  /** The pointer moves. True when the toy box uses the move. */
  onMove(ev) {
    if (!this.held) return false;
    if (this.held.id != null && ev.pointerId !== this.pointerId) return false;
    this._aim(ev);
    this.tray.classList.toggle("drop", this.held.id != null && this._overTray(ev));
    this.draw();
    return this.held.id != null;
  }

  /** The press ends. True when it ended a move of a placed toy. */
  onUp(ev) {
    if (!this.held || this.held.id == null || ev.pointerId !== this.pointerId) return false;
    const h = this.held;
    if (this._overTray(ev)) {
      this.ctx.send({ cmd: "toy_take", id: h.id });
    } else if (this.spot?.ok && Math.abs(this.spot.x - h.x0) > 1e-3) {
      this.ctx.send({ cmd: "toy_move", id: h.id, x: this.spot.x });
      this.pending = { id: h.id, x: this.spot.x, t: performance.now() };
      this.ctx.sound?.("place");
    }
    this.cancel();
    return true;
  }

  _aim(ev) {
    const p = this._rigPoint(ev);
    if (!p || !this.held) return;
    const rules = this.build;
    this.spot = toySpot(this.box, rules, this.held.toy, p[0], this._others(this.held.id ?? null));
    if (this.held.id != null && this._overTray(ev)) this.spot = { x: this.spot.x, ok: false, tray: true };
  }

  /** The 3D view: the placed toys, the held one, the red strips. */
  draw() {
    const v = this.ctx.view;
    const rx = this.ctx.rigX();
    const ry = this.ctx.rigY();
    const pieces = this.active || this.phase !== "off" ? this._others() : [];
    v.setBuild(pieces, rx, ry, this.held?.id ?? null);
    v.setSpent?.(this.build?.spent || []);
    if (this.held && this.spot && this.active) {
      v.setGhost({ toy: this.held.toy, x: this.spot.x, ok: this.spot.ok }, rx, ry);
      v.setZones(this.build, rx, ry, -6, Number(this.build?.x_max || 30) + 12);
    } else {
      v.setGhost(null);
      v.setZones(null);
    }
  }

  cursor(ev) {
    if (this.held) return this.held.id != null ? "grabbing" : this.spot?.ok === false ? "not-allowed" : "copy";
    return this.toyUnder(ev) ? "grab" : "";
  }

  /** For the checks and the pictures (no control of the game beyond what a player can do). */
  state() {
    return {
      shown: !this.tray.hidden,
      held: this.held ? { ...this.held } : null,
      spot: this.spot ? { ...this.spot } : null,
      build: this.build ? JSON.parse(JSON.stringify(this.build)) : null,
      tray: this.model(),
      view: this.ctx.view.stats(),
    };
  }
}
